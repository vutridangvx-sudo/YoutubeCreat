#!/usr/bin/env python3
"""
Post-Publish 48-72h CTR & Packaging A/B Title Refresher (`src/ctr_title_refresher.py`).

Rescues high-retention videos whose initial packaging underperformed on YouTube Browse/Search:
  1. Signal Fusion (Zero-Hallucination Metrics):
     - Reads Thumbnail `Impressions`, `CTR (%)`, `AVD (s)`, and `Avg View (%)` from
       `data/view_metrics.db` (`video_studio_analytics` populated by `youtube_analytics_ro.py`
       API/Reporting/Studio CSV or Playwright CDP Studio Reach probe), enriched with
       `data/growth/<channel_id>.json` and live YouTube Data API v3 `videos.list` statistics.
  2. Strict Statistical & Editorial Safety Gates:
     - Only evaluates public Long-form (`long` / `16:9`) videos aged `48h..336h` (2 to 14 days).
     - Primary Trigger (`exact_ctr`): `impressions >= min_impressions` (default 250),
       `ctr_pct < target_ctr_pct` (default 3.8% or channel target), while retention is healthy
       (`avg_view_pct is None` or `avg_view_pct >= min_avg_view_pct`, default 28.0%).
     - Secondary Fallback (`cohort_velocity_stall`, opt-in default True for established channels):
       When CTR is unavailable, triggers ONLY if the channel has `>= 3` public long videos with
       `median_views >= 150`, the video is `>= 72h` old, and `views < 0.35 * median_views`.
     - Never invents unreviewed titles at runtime: rotates strictly among pre-authored
       `title_options` in `script_plan.json` after verifying:
         * `language_asset_guard` purity & zero copy-paste artifacts,
         * `youtube_metadata` policy safety (<= 100 chars, no `<` `>`, no rival platform names,
           no NĐ 147/2024 press-impersonation terms),
         * `packaging_guard` Title <-> Thumbnail synergy (`overlap < 0.35`),
         * Zero duplicate-title collision across the channel's published/scheduled inventory.
  3. Experiment Ledger, 72h Cooldown & Hard Rotation Cap (`ctr_title_experiments` in `publish_hub.db`):
     - Enforces a `>= 72h` cooldown after every title rotation before re-evaluating.
     - Caps rotations at `max_rotations_per_video = 2` (Title A -> Title B -> Title C max).
     - Evaluates active experiments after cooldown (`improved`, `reverted` if CTR dropped notably
       and `auto_revert_worse=True`, or `exhausted`).
  4. 2-Tier Zero-Touch Execution:
     - Tier 1 (`youtube_api`): Verifies OAuth `UC...` channel lock, preserves all live `snippet`
       fields (`description`, `tags`, `categoryId`, `defaultLanguage`, `defaultAudioLanguage`),
       and updates `snippet.title` via `PUT /youtube/v3/videos?part=snippet` (51 quota units).
     - Tier 2 (`playwright_cdp`): Falls back to `studio_cdp_uploader.update_video_title_cdp`
       (0 API quota) for non-OAuth or quota-capped channels.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import statistics
import sys
from pathlib import Path
from typing import Any

import httpx

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from language_asset_guard import (  # noqa: E402
    audit_text_language_purity,
    detect_copy_paste_artifacts,
)
from packaging_guard import (  # noqa: E402
    BORING_OPENER_RE,
    CURIOSITY_SIGNALS_RE,
    _extract_content_tokens,
    _has_cjk,
    _jaccard,
)
from youtube_metadata import (  # noqa: E402
    ANGLE_BRACKET_RE,
    RIVAL_PLATFORM_WORDS,
)
from youtube_publisher import (  # noqa: E402
    DEFAULT_CLIENT_SECRETS,
    DEFAULT_PUBLISH_DB,
    WrongChannelError,
    YT_VIDEOS_URL,
    _fetch_authenticated_yt_channel,
    build_channels_overview,
    build_publish_payload,
    get_channel_binding,
    get_publish_db,
    get_publication_record,
    get_valid_upload_token,
    load_all_channel_configs,
    log_audit_event,
    scan_all_episodes,
    upsert_publication_record,
    verify_oauth_matches_channel_binding,
)

DATA_DIR = ROOT_DIR / "data"
DEFAULT_VIEW_METRICS_DB = DATA_DIR / "view_metrics.db"
GROWTH_REPORTS_DIR = DATA_DIR / "growth"

PRESS_IMPERSONATION_VI_RE = re.compile(
    r"\b(?:bản\s+tin|thời\s+sự|phóng\s+viên|thông\s+tấn)\b",
    flags=re.IGNORECASE | re.UNICODE,
)


def _configure_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _norm_title(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).casefold()


def _parse_any_iso_utc(raw: str) -> dt.datetime | None:
    val = (raw or "").strip()
    if not val:
        return None
    try:
        cleaned = val.replace("Z", "+00:00")
        parsed = dt.datetime.fromisoformat(cleaned)
        if parsed.tzinfo is None:
            # Local timestamps in publish_hub without tz are Vietnam local UTC+7
            parsed = parsed.replace(tzinfo=dt.timezone(dt.timedelta(hours=7)))
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            p = dt.datetime.strptime(val[:19], fmt)
            return p.replace(tzinfo=dt.timezone(dt.timedelta(hours=7))).astimezone(dt.timezone.utc)
        except ValueError:
            continue
    return None


# ---------------------------------------------------------------------------
# SQLite Schema & Experiment Ledger (`publish_hub.db`)
# ---------------------------------------------------------------------------


def ensure_ctr_refresh_schema(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS ctr_title_experiments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            episode_key TEXT NOT NULL,
            channel_id TEXT NOT NULL,
            youtube_video_id TEXT NOT NULL,
            previous_title_index INTEGER NOT NULL,
            new_title_index INTEGER NOT NULL,
            previous_title TEXT NOT NULL,
            new_title TEXT NOT NULL,
            trigger_mode TEXT NOT NULL,
            trigger_reason TEXT NOT NULL,
            baseline_impressions INTEGER,
            baseline_ctr_pct REAL,
            baseline_avg_view_pct REAL,
            baseline_views INTEGER,
            post_impressions INTEGER,
            post_ctr_pct REAL,
            post_views INTEGER,
            outcome_status TEXT NOT NULL DEFAULT 'active_experiment',
            update_method TEXT NOT NULL,
            rotated_at TEXT NOT NULL,
            evaluated_at TEXT DEFAULT ''
        )
        """
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_ctr_exp_episode ON ctr_title_experiments(episode_key, rotated_at)"
    )
    con.execute(
        "CREATE INDEX IF NOT EXISTS idx_ctr_exp_video ON ctr_title_experiments(youtube_video_id)"
    )
    con.commit()


def get_episode_experiment_history(
    con: sqlite3.Connection,
    episode_key: str,
) -> list[dict[str, Any]]:
    ensure_ctr_refresh_schema(con)
    rows = con.execute(
        """
        SELECT * FROM ctr_title_experiments
        WHERE episode_key = ?
        ORDER BY id ASC
        """,
        (episode_key,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Candidate Title Safety Validation & Packaging CTR Scoring
# ---------------------------------------------------------------------------


def validate_and_score_candidate_title(
    title: str,
    *,
    expected_lang: str,
    thumb_core_text: str,
    existing_other_titles_norm: set[str],
    max_thumb_overlap: float = 0.35,
) -> dict[str, Any]:
    """
    Validate a single `title_options[idx]` candidate against hard policy, language purity,
    duplicate collision, and Title-Thumbnail overlap rules, returning `{valid, score, overlap, reasons}`.
    """
    clean = (title or "").strip()
    reasons: list[str] = []
    if not clean:
        return {"valid": False, "score": 0.0, "overlap": 1.0, "reasons": ["empty_title"]}

    is_cjk = _has_cjk(clean) or (expected_lang or "").strip().lower() == "ja"
    char_len = len(clean)
    if char_len > 100:
        reasons.append(f"exceeds_100_chars({char_len})")
    if char_len < (8 if is_cjk else 15):
        reasons.append(f"too_short({char_len})")

    if ANGLE_BRACKET_RE.search(clean):
        reasons.append("contains_forbidden_angle_brackets")

    low = clean.lower()
    for rival in RIVAL_PLATFORM_WORDS:
        if re.search(rf"\b{re.escape(rival.lower())}\b", low):
            reasons.append(f"contains_rival_platform({rival})")
            break

    if (expected_lang or "vi").strip().lower() == "vi" and PRESS_IMPERSONATION_VI_RE.search(clean):
        reasons.append("contains_nd147_press_impersonation_term")

    cp_issues = detect_copy_paste_artifacts("title_option", clean, is_title=True)
    if cp_issues:
        reasons.extend(f"copy_paste:{x}" for x in cp_issues)

    lang_issues = audit_text_language_purity(
        "title_option",
        clean,
        expected_lang or "vi",
        require_primary_script=True,
    )
    if lang_issues:
        reasons.extend(f"lang_purity:{x}" for x in lang_issues)

    if _norm_title(clean) in existing_other_titles_norm:
        reasons.append("collides_with_other_episode_title")

    title_tokens = _extract_content_tokens(clean)
    thumb_tokens = _extract_content_tokens(thumb_core_text)
    overlap = round(_jaccard(title_tokens, thumb_tokens), 3) if thumb_tokens else 0.0
    if thumb_tokens and overlap >= max_thumb_overlap:
        reasons.append(f"high_thumbnail_overlap({overlap:.2f}>={max_thumb_overlap:.2f})")

    if reasons:
        return {"valid": False, "score": 0.0, "overlap": overlap, "reasons": reasons}

    # Packaging CTR Heuristic Score (0..100) to rank multiple valid untried variants
    score = 50.0
    if is_cjk:
        if 22 <= char_len <= 38:
            score += 20.0
        elif 18 <= char_len <= 44:
            score += 10.0
    else:
        if 48 <= char_len <= 68:
            score += 20.0
        elif 40 <= char_len <= 76:
            score += 10.0

    if CURIOSITY_SIGNALS_RE.search(clean):
        score += 12.0
    if BORING_OPENER_RE.search(clean):
        score -= 18.0
    if re.search(r"\d", clean[:45]):
        score += 8.0
    if overlap < 0.35:
        score += round((0.35 - overlap) * 30.0, 2)
    else:
        score -= round((overlap - 0.35) * 40.0, 2)

    return {
        "valid": True,
        "score": round(max(1.0, min(100.0, score)), 2),
        "overlap": overlap,
        "reasons": [],
    }


def select_best_untried_title_variant(
    payload: dict[str, Any],
    *,
    live_title: str,
    history: list[dict[str, Any]],
    existing_other_titles_norm: set[str],
    plan_data: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Pick the highest-scoring valid untried title variant from `payload['title_options']`.
    Returns `{index, title, score, overlap}` or `None` if all valid options were already tried.
    """
    titles: list[str] = [str(t).strip() for t in (payload.get("title_options") or []) if str(t).strip()]
    if len(titles) < 2:
        return None

    tried_indices: set[int] = {int(payload.get("selected_title_index") or 0)}
    tried_norms: set[str] = set()
    if live_title:
        tried_norms.add(_norm_title(live_title))
    if payload.get("selected_title"):
        tried_norms.add(_norm_title(str(payload["selected_title"])))

    for idx, t in enumerate(titles):
        if _norm_title(t) in tried_norms:
            tried_indices.add(idx)

    for exp in history:
        if exp.get("previous_title_index") is not None:
            tried_indices.add(int(exp["previous_title_index"]))
        if exp.get("new_title_index") is not None:
            tried_indices.add(int(exp["new_title_index"]))
        if exp.get("previous_title"):
            tried_norms.add(_norm_title(str(exp["previous_title"])))
        if exp.get("new_title"):
            tried_norms.add(_norm_title(str(exp["new_title"])))

    pdata = plan_data or {}
    if not pdata and payload.get("plan_path") and Path(str(payload["plan_path"])).is_file():
        try:
            pdata = json.loads(Path(str(payload["plan_path"])).read_text(encoding="utf-8"))
        except Exception:
            pdata = {}

    thumb_cfg = pdata.get("thumbnail") if isinstance(pdata.get("thumbnail"), dict) else {}
    thumb_core_text = " ".join(
        str(thumb_cfg.get(k) or "").strip() for k in ("highlight_metric", "headline")
    ).strip()
    expected_lang = str(payload.get("language") or "vi").strip().lower()

    candidates: list[dict[str, Any]] = []
    for idx, cand in enumerate(titles):
        if idx in tried_indices or _norm_title(cand) in tried_norms:
            continue
        ev = validate_and_score_candidate_title(
            cand,
            expected_lang=expected_lang,
            thumb_core_text=thumb_core_text,
            existing_other_titles_norm=existing_other_titles_norm,
        )
        if ev["valid"]:
            candidates.append(
                {
                    "index": idx,
                    "title": cand,
                    "score": ev["score"],
                    "overlap": ev["overlap"],
                }
            )

    if not candidates:
        return None
    # Deterministic sort: highest score first, then lowest index (so option #1 wins ties)
    candidates.sort(key=lambda x: (-x["score"], x["index"]))
    return candidates[0]


# ---------------------------------------------------------------------------
# Multi-Source Analytics & Live YouTube Metrics Reader
# ---------------------------------------------------------------------------


def _load_analytics_metrics_map(
    *,
    view_metrics_db: Path | None = None,
    growth_dir: Path | None = None,
) -> dict[str, dict[str, Any]]:
    """
    Merge owner analytics (`impressions`, `ctr_pct`, `avd_sec`, `avg_view_pct`) keyed by bare 11-char
    `youtube_video_id` from `data/view_metrics.db` (`video_studio_analytics`) and `data/growth/*.json`.
    """
    merged: dict[str, dict[str, Any]] = {}

    g_dir = growth_dir or GROWTH_REPORTS_DIR
    if g_dir.is_dir():
        for gp in sorted(g_dir.glob("*.json")):
            try:
                gdata = json.loads(gp.read_text(encoding="utf-8"))
            except Exception:
                continue
            for v in gdata.get("videos") or []:
                vid = str(v.get("id") or "").strip()
                if not vid:
                    continue
                st = v.get("studio") if isinstance(v.get("studio"), dict) else {}
                entry = merged.setdefault(vid, {})
                if st.get("impressions") is not None:
                    entry["impressions"] = int(round(float(st["impressions"])))
                if st.get("ctr") is not None:
                    entry["ctr_pct"] = float(st["ctr"])
                avg_pct = st.get("avg") if st.get("avg") is not None else v.get("avg")
                if avg_pct is not None:
                    entry["avg_view_pct"] = float(avg_pct)
                if v.get("views") is not None:
                    entry["views"] = int(v["views"])
                if v.get("published"):
                    entry["published_at"] = str(v["published"])
                entry["analytics_source"] = "growth_report"

    vdb = view_metrics_db or DEFAULT_VIEW_METRICS_DB
    if vdb.is_file():
        try:
            con = sqlite3.connect(str(vdb), timeout=5.0)
            con.row_factory = sqlite3.Row
            try:
                rows = con.execute(
                    """
                    SELECT video_key, impressions, ctr_pct, avd_sec, avg_view_pct, source, updated_at
                    FROM video_studio_analytics
                    """
                ).fetchall()
                for r in rows:
                    vkey = str(r["video_key"] or "").strip()
                    vid = vkey.removeprefix("yt:")
                    if not vid:
                        continue
                    entry = merged.setdefault(vid, {})
                    if r["impressions"] is not None:
                        entry["impressions"] = int(r["impressions"])
                    if r["ctr_pct"] is not None:
                        entry["ctr_pct"] = float(r["ctr_pct"])
                    if r["avd_sec"] is not None:
                        entry["avd_sec"] = float(r["avd_sec"])
                    if r["avg_view_pct"] is not None:
                        entry["avg_view_pct"] = float(r["avg_view_pct"])
                    entry["analytics_source"] = f"view_metrics_db:{r['source'] or 'api'}"
                    entry["analytics_updated_at"] = str(r["updated_at"] or "")
            except sqlite3.OperationalError:
                pass
            finally:
                con.close()
        except Exception:
            pass

    return merged


def _fetch_live_videos_batch_oauth(
    channel_id: str,
    video_ids: list[str],
    *,
    client_secrets_path: Path = DEFAULT_CLIENT_SECRETS,
) -> dict[str, dict[str, Any]]:
    """
    Fetch live `snippet`, `status`, and `statistics` for up to N videos on `channel_id`
    in 50-ID batches (costs only 1 YouTube Data API quota unit per 50 videos).
    """
    if not video_ids:
        return {}
    access_token, _ = get_valid_upload_token(channel_id, client_secrets_path=client_secrets_path)
    out: dict[str, dict[str, Any]] = {}
    with httpx.Client(timeout=25.0) as http:
        for start in range(0, len(video_ids), 50):
            chunk = [v for v in video_ids[start : start + 50] if v]
            if not chunk:
                continue
            resp = http.get(
                YT_VIDEOS_URL,
                params={
                    "part": "snippet,status,statistics",
                    "id": ",".join(chunk),
                },
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code != 200:
                continue
            for item in resp.json().get("items") or []:
                vid = str(item.get("id") or "").strip()
                if not vid:
                    continue
                snip = item.get("snippet") or {}
                st = item.get("status") or {}
                stats = item.get("statistics") or {}
                out[vid] = {
                    "video_id": vid,
                    "yt_channel_id": str(snip.get("channelId") or ""),
                    "live_title": str(snip.get("title") or ""),
                    "published_at": str(snip.get("publishedAt") or ""),
                    "privacy_status": str(st.get("privacyStatus") or ""),
                    "publish_at": str(st.get("publishAt") or ""),
                    "views": int(stats["viewCount"]) if "viewCount" in stats else None,
                    "likes": int(stats["likeCount"]) if "likeCount" in stats else None,
                    "comments": int(stats["commentCount"]) if "commentCount" in stats else None,
                }
    return out


# ---------------------------------------------------------------------------
# Live Title Update Executors (Tier 1 OAuth API + Tier 2 Playwright CDP)
# ---------------------------------------------------------------------------


def update_youtube_video_title_oauth(
    channel_id: str,
    video_id: str,
    new_title: str,
    *,
    db_path: Path | None = None,
    client_secrets_path: Path = DEFAULT_CLIENT_SECRETS,
) -> dict[str, Any]:
    """
    Safely update ONLY `snippet.title` of a live YouTube video via YouTube Data API v3 (`videos.update`),
    verifying channel `UC...` ownership and preserving 100% of existing `description`, `tags`,
    `categoryId`, `defaultLanguage`, and `defaultAudioLanguage`.
    """
    clean_title = (new_title or "").strip()
    if not clean_title or len(clean_title) > 100:
        raise ValueError(f"Tiêu đề mới không hợp lệ hoặc vượt 100 ký tự: `{clean_title}`")

    access_token, _ = get_valid_upload_token(channel_id, client_secrets_path=client_secrets_path)
    headers = {"Authorization": f"Bearer {access_token}"}

    with httpx.Client(timeout=30.0) as http:
        live_yt = _fetch_authenticated_yt_channel(http, access_token)
        con = get_publish_db(db_path)
        try:
            verify_oauth_matches_channel_binding(con, channel_id, live_yt)
        finally:
            con.close()

        get_resp = http.get(
            YT_VIDEOS_URL,
            params={"part": "snippet,status", "id": video_id},
            headers=headers,
        )
        if get_resp.status_code != 200:
            raise RuntimeError(
                f"Không đọc được snippet hiện tại của video `{video_id}` (HTTP {get_resp.status_code}): {get_resp.text[:300]}"
            )
        items = get_resp.json().get("items") or []
        if not items:
            raise LookupError(f"Không tìm thấy video `{video_id}` trên kênh `{channel_id}`.")

        item = items[0]
        snip = item.get("snippet") or {}
        owner_uc = str(snip.get("channelId") or "")
        if owner_uc and owner_uc != live_yt["yt_channel_id"]:
            raise WrongChannelError(
                f"⛔ CHẶN SỬA SAI KÊNH: Video `{video_id}` thuộc `{owner_uc}` nhưng OAuth đang mở `{live_yt['yt_channel_id']}`!"
            )

        previous_live_title = str(snip.get("title") or "")
        keep_keys = (
            "title",
            "description",
            "tags",
            "categoryId",
            "defaultLanguage",
            "defaultAudioLanguage",
        )
        patched_snip: dict[str, Any] = {k: snip[k] for k in keep_keys if k in snip}
        patched_snip["title"] = clean_title
        if not patched_snip.get("categoryId"):
            patched_snip["categoryId"] = "27"

        put_resp = http.put(
            YT_VIDEOS_URL,
            params={"part": "snippet"},
            headers=headers,
            json={"id": video_id, "snippet": patched_snip},
        )
        if put_resp.status_code != 200:
            raise RuntimeError(
                f"Cập nhật tiêu đề YouTube API thất bại cho `{video_id}` (HTTP {put_resp.status_code}): {put_resp.text[:350]}"
            )
        updated_snip = put_resp.json().get("snippet") or {}

    return {
        "ok": True,
        "method": "youtube_api",
        "channel_id": channel_id,
        "youtube_video_id": video_id,
        "previous_title": previous_live_title,
        "new_title": str(updated_snip.get("title") or clean_title),
    }


# ---------------------------------------------------------------------------
# Core Decision Engine & Orchestrator
# ---------------------------------------------------------------------------


def evaluate_video_ctr_decision(
    *,
    episode_key: str,
    channel_id: str,
    video_id: str,
    age_hours: float,
    live_title: str,
    current_title_index: int,
    impressions: int | None,
    ctr_pct: float | None,
    avg_view_pct: float | None,
    views: int | None,
    channel_median_views: float | None,
    channel_cohort_size: int,
    history: list[dict[str, Any]],
    next_variant: dict[str, Any] | None,
    now_utc: dt.datetime,
    min_age_hours: float = 48.0,
    max_age_hours: float = 336.0,
    cooldown_hours: float = 72.0,
    min_impressions: int = 250,
    target_ctr_pct: float = 3.8,
    min_avg_view_pct: float = 28.0,
    max_rotations_per_video: int = 2,
    allow_velocity_fallback: bool = True,
    auto_revert_worse: bool = True,
) -> dict[str, Any]:
    """
    Pure, deterministic decision function for a single public Long-form video.
    Returns an action dict:
      - `action`: `'rotate'` | `'revert'` | `'mark_improved'` | `'mark_exhausted'` | `'cooldown_wait'` | `'skip'`
    """
    rotations_done = len(history)
    active_exp = next((e for e in reversed(history) if e.get("outcome_status") == "active_experiment"), None)

    # 1. Evaluate active in-flight experiment first
    if active_exp is not None:
        rot_dt = _parse_any_iso_utc(str(active_exp.get("rotated_at") or ""))
        hours_since_rot = ((now_utc - rot_dt).total_seconds() / 3600.0) if rot_dt else 999.0
        if hours_since_rot < cooldown_hours:
            return {
                "action": "cooldown_wait",
                "reason": f"Đang thử nghiệm tiêu đề #{active_exp['new_title_index'] + 1} ({hours_since_rot:.1f}h/{cooldown_hours:.0f}h cooldown)",
                "experiment_id": active_exp["id"],
            }

        base_ctr = active_exp.get("baseline_ctr_pct")
        base_imp = active_exp.get("baseline_impressions")
        new_imp_delta = (
            (impressions - int(base_imp))
            if (impressions is not None and base_imp is not None)
            else None
        )

        # Did CTR recover to target or improve meaningfully?
        if ctr_pct is not None and (
            ctr_pct >= target_ctr_pct
            or (base_ctr is not None and ctr_pct >= float(base_ctr) + 0.4)
        ):
            return {
                "action": "mark_improved",
                "reason": f"CTR đạt {ctr_pct:.2f}% (mục tiêu {target_ctr_pct:.1f}%, trước đó {base_ctr if base_ctr is not None else 'N/A'}%)",
                "experiment_id": active_exp["id"],
            }

        # When CTR is unavailable (e.g. opened via cohort_velocity_stall), re-verify view velocity
        # before rotating again so a breakout title is NEVER overwritten blindly.
        if ctr_pct is None:
            if views is not None and channel_median_views is not None and channel_median_views > 0:
                if float(views) >= 0.35 * float(channel_median_views):
                    return {
                        "action": "mark_improved",
                        "reason": (
                            f"Tốc độ view đã phục hồi ({views} >= 35% trung vị kênh {channel_median_views:.0f}), "
                            f"giữ nguyên tiêu đề đang chạy"
                        ),
                        "experiment_id": active_exp["id"],
                    }
            else:
                return {
                    "action": "cooldown_wait",
                    "reason": "Chưa đủ dữ liệu CTR hoặc trung vị view kênh để đánh giá thí nghiệm — chờ thêm mẫu",
                    "experiment_id": active_exp["id"],
                }

        # Still underperforming after cooldown
        has_enough_post_sample = (
            new_imp_delta is None or new_imp_delta >= 120 or (impressions or 0) >= min_impressions + 120
        )
        if ctr_pct is not None and ctr_pct < target_ctr_pct and not has_enough_post_sample:
            return {
                "action": "cooldown_wait",
                "reason": f"Sau {hours_since_rot:.0f}h mới có thêm {new_imp_delta} lượt hiển thị (< 120), chờ thêm mẫu trước khi kết luận",
                "experiment_id": active_exp["id"],
            }

        # Can we try Title C (rotation #2)?
        if rotations_done < max_rotations_per_video and next_variant is not None and age_hours <= max_age_hours:
            if avg_view_pct is not None and avg_view_pct < min_avg_view_pct:
                return {
                    "action": "mark_exhausted",
                    "reason": f"Avg View % thấp ({avg_view_pct:.1f}% < {min_avg_view_pct:.1f}%), dừng xoay tiêu đề",
                    "experiment_id": active_exp["id"],
                }
            reason_msg = (
                f"Sau {hours_since_rot:.0f}h thử phương án #{active_exp['new_title_index'] + 1}, "
                f"CTR vẫn thấp ({ctr_pct:.2f}% < {target_ctr_pct:.1f}%)"
                if ctr_pct is not None
                else f"Sau {hours_since_rot:.0f}h thử phương án #{active_exp['new_title_index'] + 1}, tốc độ view vẫn nghẽn"
            )
            return {
                "action": "rotate",
                "trigger_mode": "followup_ab_rotation",
                "reason": reason_msg,
                "close_experiment_id": active_exp["id"],
                "close_outcome": "underperformed_rotated_next",
                "target_index": next_variant["index"],
                "target_title": next_variant["title"],
                "candidate_score": next_variant["score"],
                "candidate_overlap": next_variant["overlap"],
            }

        # No more rotations left — check if new title performed significantly worse than baseline -> revert!
        if (
            auto_revert_worse
            and ctr_pct is not None
            and base_ctr is not None
            and ctr_pct <= float(base_ctr) - 0.8
            and str(active_exp.get("previous_title") or "").strip()
        ):
            return {
                "action": "revert",
                "trigger_mode": "auto_revert_worse_ctr",
                "reason": f"Tiêu đề thử nghiệm có CTR giảm ({ctr_pct:.2f}% vs gốc {float(base_ctr):.2f}%), khôi phục tiêu đề tốt hơn",
                "experiment_id": active_exp["id"],
                "target_index": int(active_exp["previous_title_index"]),
                "target_title": str(active_exp["previous_title"]),
            }

        return {
            "action": "mark_exhausted",
            "reason": "Đã hết lượt xoay tiêu đề A/B cho phép hoặc không còn phương án chưa thử",
            "experiment_id": active_exp["id"],
        }

    # 2. No active experiment: check eligibility for starting a rotation
    if age_hours < min_age_hours:
        return {
            "action": "skip",
            "reason": f"Video mới lên sóng {age_hours:.1f}h (< {min_age_hours:.0f}h), giữ nguyên để YouTube phân phối tệp hạt giống",
        }
    if age_hours > max_age_hours:
        return {
            "action": "skip",
            "reason": f"Video đã qua cửa sổ tối ưu đầu ({age_hours:.0f}h > {max_age_hours:.0f}h)",
        }
    if rotations_done >= max_rotations_per_video:
        return {
            "action": "skip",
            "reason": f"Đã dùng tối đa {rotations_done}/{max_rotations_per_video} lần xoay tiêu đề",
        }
    if next_variant is None:
        return {
            "action": "skip",
            "reason": "Không còn phương án tiêu đề A/B hợp lệ chưa thử trong script_plan.json",
        }
    if avg_view_pct is not None and avg_view_pct < min_avg_view_pct:
        return {
            "action": "skip",
            "reason": f"Tỷ lệ giữ chân thấp ({avg_view_pct:.1f}% < {min_avg_view_pct:.1f}%) — nguyên nhân ở nội dung, không xoay vỏ tiêu đề",
        }

    # Trigger Path 1: Exact Thumbnail Impressions + CTR (%)
    if impressions is not None and ctr_pct is not None:
        if impressions < min_impressions:
            return {
                "action": "skip",
                "reason": f"Chưa đủ mẫu hiển thị ({impressions} < {min_impressions} impressions)",
            }
        if ctr_pct >= target_ctr_pct:
            return {
                "action": "skip",
                "reason": f"CTR đang khỏe ({ctr_pct:.2f}% >= {target_ctr_pct:.1f}%)",
            }
        avd_note = f", giữ chân tốt ({avg_view_pct:.1f}%)" if avg_view_pct is not None else ""
        return {
            "action": "rotate",
            "trigger_mode": "exact_ctr_underperforming",
            "reason": (
                f"Sau {age_hours:.0f}h có {impressions:,} impressions nhưng CTR đạt {ctr_pct:.2f}% "
                f"(< {target_ctr_pct:.1f}%){avd_note} -> đổi sang phương án #{next_variant['index'] + 1}"
            ),
            "target_index": next_variant["index"],
            "target_title": next_variant["title"],
            "candidate_score": next_variant["score"],
            "candidate_overlap": next_variant["overlap"],
        }

    # Trigger Path 2: Established Channel Cohort View-Velocity Stall Fallback (when CTR is absent)
    if (
        allow_velocity_fallback
        and age_hours >= max(72.0, min_age_hours)
        and views is not None
        and channel_cohort_size >= 3
        and channel_median_views is not None
        and channel_median_views >= 150.0
    ):
        ratio = views / max(1.0, channel_median_views)
        if ratio < 0.35:
            return {
                "action": "rotate",
                "trigger_mode": "cohort_velocity_stall",
                "reason": (
                    f"Sau {age_hours:.0f}h mới đạt {views:,} views ({ratio:.0%} trung vị kênh "
                    f"{int(round(channel_median_views)):,} views) -> đổi sang phương án #{next_variant['index'] + 1}"
                ),
                "target_index": next_variant["index"],
                "target_title": next_variant["title"],
                "candidate_score": next_variant["score"],
                "candidate_overlap": next_variant["overlap"],
            }
        return {
            "action": "skip",
            "reason": f"Chưa có dữ liệu CTR; tốc độ view đạt {ratio:.0%} trung vị kênh (ổn định)",
        }

    return {
        "action": "skip",
        "reason": "Chưa có dữ liệu Impressions/CTR (chạy `youtube_analytics_ro.py` hoặc bật `--probe-studio-cdp`)",
    }


def run_ctr_title_refresh_cycle(
    *,
    channel_filter: str = "",
    min_age_hours: float = 48.0,
    max_age_hours: float = 336.0,
    cooldown_hours: float = 72.0,
    min_impressions: int = 250,
    default_target_ctr_pct: float = 3.8,
    min_avg_view_pct: float = 28.0,
    max_rotations_per_video: int = 2,
    max_updates_per_run: int = 4,
    allow_velocity_fallback: bool = True,
    auto_revert_worse: bool = True,
    enable_cdp_fallback: bool = True,
    probe_studio_cdp_analytics: bool = False,
    cdp_url: str = "",
    dry_run: bool = False,
    db_path: Path | None = None,
    view_metrics_db: Path | None = None,
    growth_dir: Path | None = None,
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """
    Scan public Long-form videos across active channels in the 48h..14d window, evaluate CTR &
    retention signals, and automatically rotate underperforming titles to the best untried
    `title_options` variant via YouTube Data API v3 (Tier 1) or Playwright CDP Studio (Tier 2).
    """
    eff_now = now_utc or dt.datetime.now(dt.timezone.utc)
    cfgs = load_all_channel_configs()
    analytics_map = _load_analytics_metrics_map(
        view_metrics_db=view_metrics_db,
        growth_dir=growth_dir,
    )

    cdp_mod: Any = None
    if enable_cdp_fallback or probe_studio_cdp_analytics:
        try:
            import studio_cdp_uploader as _cdp_mod

            cdp_mod = _cdp_mod
        except Exception:
            cdp_mod = None

    con = get_publish_db(db_path)
    try:
        ensure_ctr_refresh_schema(con)
        overview = build_channels_overview(con)
        all_eps = scan_all_episodes(con, channel_filter=channel_filter, only_with_mp4=False)
    finally:
        con.close()

    active_channels: dict[str, dict[str, Any]] = {}
    for ch in overview:
        cid = ch["channel_id"]
        if channel_filter and cid != channel_filter:
            continue
        op_status = str((ch.get("binding") or {}).get("operational_status") or "active")
        if op_status != "active":
            continue
        active_channels[cid] = ch

    # Index payloads by episode_key and collect existing titles per channel to prevent collisions
    payload_by_key: dict[str, dict[str, Any]] = {}
    titles_by_channel: dict[str, dict[str, str]] = {}
    for ep in all_eps:
        cid = ep["channel_id"]
        if cid not in active_channels:
            continue
        payload_by_key[ep["episode_key"]] = ep
        pub = ep.get("publication") or {}
        if pub.get("publish_status") in ("scheduled", "published", "uploaded_private", "uploaded_unlisted"):
            sel_t = str(ep.get("selected_title") or "").strip()
            if sel_t:
                titles_by_channel.setdefault(cid, {})[ep["episode_key"]] = _norm_title(sel_t)

    # Query candidate uploaded long episodes from publish_hub.db
    con = get_publish_db(db_path)
    try:
        pub_rows = [
            dict(r)
            for r in con.execute(
                """
                SELECT * FROM episode_publications
                WHERE publish_status IN ('published', 'scheduled')
                  AND stream_type IN ('long', 'long_16x9')
                  AND COALESCE(youtube_video_id, '') != ''
                ORDER BY channel_id, uploaded_at DESC
                """
            ).fetchall()
            if r["channel_id"] in active_channels
        ]
    finally:
        con.close()

    # Batch-fetch live YouTube video details for OAuth-authorized channels
    live_by_vid: dict[str, dict[str, Any]] = {}
    vids_by_cid: dict[str, list[str]] = {}
    for pr in pub_rows:
        vids_by_cid.setdefault(pr["channel_id"], []).append(str(pr["youtube_video_id"]))

    for cid, vids in vids_by_cid.items():
        ch_meta = active_channels[cid]
        if bool((ch_meta.get("oauth") or {}).get("authorized")):
            try:
                live_by_vid.update(_fetch_live_videos_batch_oauth(cid, vids))
            except Exception:
                pass

    # Optional CDP Studio Reach analytics probe for channels lacking CTR in view_metrics.db
    if probe_studio_cdp_analytics and not dry_run and cdp_mod is not None:
        for pr in pub_rows:
            vid = str(pr["youtube_video_id"])
            cid = str(pr["channel_id"])
            if analytics_map.get(vid, {}).get("ctr_pct") is not None:
                continue
            b_st = cdp_mod.get_channel_browser_auth_status(cid, cdp_url=cdp_url)
            if not b_st.get("ready_for_cdp_autopilot"):
                continue
            try:
                probed = cdp_mod.probe_studio_video_reach_cdp(
                    cid,
                    vid,
                    cdp_url=cdp_url,
                    db_path=db_path,
                    view_metrics_db=view_metrics_db,
                )
                if probed.get("ok") and probed.get("ctr_pct") is not None:
                    analytics_map.setdefault(vid, {}).update(
                        impressions=probed.get("impressions"),
                        ctr_pct=probed.get("ctr_pct"),
                        analytics_source="studio_cdp_reach",
                    )
            except Exception:
                continue

    # Compute per-channel public long-form median views for cohort velocity fallback
    channel_cohort_views: dict[str, list[int]] = {}
    for pr in pub_rows:
        vid = str(pr["youtube_video_id"])
        cid = str(pr["channel_id"])
        live = live_by_vid.get(vid) or {}
        am = analytics_map.get(vid) or {}
        v_cnt = live.get("views") if live.get("views") is not None else am.get("views")
        priv = live.get("privacy_status") or ("public" if pr["publish_status"] == "published" else "private")
        if priv == "public" and v_cnt is not None:
            channel_cohort_views.setdefault(cid, []).append(int(v_cnt))

    rotated_actions: list[dict[str, Any]] = []
    reverted_actions: list[dict[str, Any]] = []
    awaiting_auth_updates: list[dict[str, Any]] = []
    evaluated_experiments: list[dict[str, Any]] = []
    evaluated_items: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    for pr in pub_rows:
        ep_key = str(pr["episode_key"])
        cid = str(pr["channel_id"])
        vid = str(pr["youtube_video_id"])
        live = live_by_vid.get(vid) or {}
        am = analytics_map.get(vid) or {}

        # Determine if actually public and compute public age_hours
        priv = live.get("privacy_status") or ("public" if pr["publish_status"] == "published" else "scheduled")
        pub_raw = (
            live.get("published_at")
            or am.get("published_at")
            or (pr["scheduled_publish_at"] if pr["publish_status"] == "published" else "")
            or pr["uploaded_at"]
        )
        pub_dt = _parse_any_iso_utc(str(pub_raw or ""))
        if priv != "public":
            # Check if scheduled time already passed and status is published
            sched_dt = _parse_any_iso_utc(str(pr.get("scheduled_publish_at") or ""))
            if pr["publish_status"] != "published" and (sched_dt is None or sched_dt > eff_now):
                continue
        if pub_dt is None:
            continue

        age_hours = round((eff_now - pub_dt).total_seconds() / 3600.0, 2)
        if age_hours < 0:
            continue

        payload = payload_by_key.get(ep_key)
        if payload is None:
            plan_candidate = ROOT_DIR / "runs" / cid / str(pr["episode_slug"]) / "long" / "script_plan.json"
            if not plan_candidate.is_file():
                plan_candidate = ROOT_DIR / "runs" / cid / str(pr["episode_slug"]) / "script_plan.json"
            if not plan_candidate.is_file():
                continue
            con = get_publish_db(db_path)
            try:
                rec = get_publication_record(con, ep_key)
                payload = build_publish_payload(plan_candidate, pub_record=rec, db_con=con)
            finally:
                con.close()

        con = get_publish_db(db_path)
        try:
            history = get_episode_experiment_history(con, ep_key)
        finally:
            con.close()

        cur_idx = int(pr.get("selected_title_index") or 0)
        live_title = str(live.get("live_title") or payload.get("selected_title") or "").strip()
        other_norms = {
            norm_t
            for k, norm_t in (titles_by_channel.get(cid) or {}).items()
            if k != ep_key and norm_t
        }
        next_variant = select_best_untried_title_variant(
            payload,
            live_title=live_title,
            history=history,
            existing_other_titles_norm=other_norms,
        )

        dna = cfgs.get(cid) or {}
        from publish_review_queue import channel_requires_approval

        title_opts_norm = {
            _norm_title(str(t)) for t in (payload.get("title_options") or []) if str(t).strip()
        }
        manual_live_override = bool(live_title and title_opts_norm and _norm_title(live_title) not in title_opts_norm)
        if channel_requires_approval(dna):
            decision = {
                "action": "skip",
                "reason": "Kênh bật require_human_approval — không tự động xoay tiêu đề live",
            }
        elif manual_live_override:
            decision = {
                "action": "skip",
                "reason": "Tiêu đề live nằm ngoài `title_options` (người dùng đã sửa tay) — dừng xoay tự động",
            }
        else:
            gr_targets = ((dna.get("growth_review") or {}).get("targets") or {})
            ch_target_ctr = float(gr_targets.get("ctr") or default_target_ctr_pct)
            # Keep realistic bounds (3.2% .. 5.0%) so an aspirational target never causes unnecessary churn
            ch_target_ctr = max(3.0, min(5.0, ch_target_ctr))

            c_views = channel_cohort_views.get(cid) or []
            c_median = float(statistics.median(c_views)) if len(c_views) >= 3 else None

            impressions = am.get("impressions")
            ctr_pct = am.get("ctr_pct")
            avg_view_pct = am.get("avg_view_pct")
            views = live.get("views") if live.get("views") is not None else am.get("views")

            decision = evaluate_video_ctr_decision(
                episode_key=ep_key,
                channel_id=cid,
                video_id=vid,
                age_hours=age_hours,
                live_title=live_title,
                current_title_index=cur_idx,
                impressions=impressions,
                ctr_pct=ctr_pct,
                avg_view_pct=avg_view_pct,
                views=views,
                channel_median_views=c_median,
                channel_cohort_size=len(c_views),
                history=history,
                next_variant=next_variant,
                now_utc=eff_now,
                min_age_hours=min_age_hours,
                max_age_hours=max_age_hours,
                cooldown_hours=cooldown_hours,
                min_impressions=min_impressions,
                target_ctr_pct=ch_target_ctr,
                min_avg_view_pct=min_avg_view_pct,
                max_rotations_per_video=max_rotations_per_video,
                allow_velocity_fallback=allow_velocity_fallback,
                auto_revert_worse=auto_revert_worse,
            )

        impressions = am.get("impressions")
        ctr_pct = am.get("ctr_pct")
        avg_view_pct = am.get("avg_view_pct")
        views = live.get("views") if live.get("views") is not None else am.get("views")

        item_summary = {
            "episode_key": ep_key,
            "channel_id": cid,
            "youtube_video_id": vid,
            "age_hours": age_hours,
            "current_title_index": cur_idx,
            "current_title": live_title,
            "impressions": impressions,
            "ctr_pct": ctr_pct,
            "avg_view_pct": avg_view_pct,
            "views": views,
            "analytics_source": am.get("analytics_source", "youtube_data_api_only"),
            "rotations_done": len(history),
            "decision": decision,
        }
        evaluated_items.append(item_summary)

        act = decision["action"]
        now_iso = eff_now.astimezone(dt.timezone(dt.timedelta(hours=7))).isoformat(timespec="seconds")

        if act in ("mark_improved", "mark_exhausted"):
            outcome = "improved" if act == "mark_improved" else "exhausted"
            if not dry_run:
                con = get_publish_db(db_path)
                try:
                    con.execute(
                        """
                        UPDATE ctr_title_experiments
                        SET outcome_status = ?,
                            post_impressions = ?,
                            post_ctr_pct = ?,
                            post_views = ?,
                            evaluated_at = ?
                        WHERE id = ?
                        """,
                        (outcome, impressions, ctr_pct, views, now_iso, decision["experiment_id"]),
                    )
                    log_audit_event(
                        con,
                        f"ctr_experiment_{outcome}",
                        f"{vid}: {decision['reason']}",
                        channel_id=cid,
                        episode_key=ep_key,
                    )
                    con.commit()
                finally:
                    con.close()
            evaluated_experiments.append(
                {
                    "episode_key": ep_key,
                    "youtube_video_id": vid,
                    "outcome": outcome,
                    "reason": decision["reason"],
                }
            )
            continue

        if act not in ("rotate", "revert"):
            continue

        if len(rotated_actions) + len(reverted_actions) >= max_updates_per_run:
            item_summary["decision"]["deferred"] = "reached_max_updates_per_run"
            continue

        target_title = str(decision["target_title"])
        target_idx = int(decision["target_index"])

        if dry_run:
            rec_obj = {
                "dry_run": True,
                "action": act,
                "channel_id": cid,
                "episode_key": ep_key,
                "youtube_video_id": vid,
                "previous_title_index": cur_idx,
                "new_title_index": target_idx,
                "previous_title": live_title,
                "new_title": target_title,
                "reason": decision["reason"],
            }
            if act == "rotate":
                rotated_actions.append(rec_obj)
            else:
                reverted_actions.append(rec_obj)
            continue

        # Execute live title change: Tier 1 OAuth API -> Tier 2 Playwright CDP fallback
        ch_meta = active_channels[cid]
        has_oauth = bool((ch_meta.get("oauth") or {}).get("authorized"))
        upd_res: dict[str, Any] | None = None
        last_err = ""
        oauth_token_expired = False
        cdp_ready = False

        if has_oauth:
            try:
                upd_res = update_youtube_video_title_oauth(
                    cid,
                    vid,
                    target_title,
                    db_path=db_path,
                )
            except Exception as exc:
                last_err = str(exc)
                if "oauth2.googleapis.com/token" in last_err or "chưa đăng nhập OAuth" in last_err:
                    oauth_token_expired = True
                upd_res = None

        if upd_res is None and enable_cdp_fallback and cdp_mod is not None:
            try:
                b_st = cdp_mod.get_channel_browser_auth_status(cid, cdp_url=cdp_url)
                cdp_ready = bool(b_st.get("ready_for_cdp_autopilot"))
                if cdp_ready:
                    cdp_upd = cdp_mod.update_video_title_cdp(
                        cid,
                        vid,
                        target_title,
                        cdp_url=cdp_url,
                        db_path=db_path,
                    )
                    if cdp_upd.get("ok"):
                        upd_res = cdp_upd
                    elif cdp_upd.get("status") == "browser_login_required":
                        cdp_ready = False
                        last_err = "browser_login_required"
                    else:
                        last_err = str(cdp_upd.get("error") or cdp_upd.get("status") or "cdp_update_failed")
            except Exception as exc:
                last_err = str(exc)

        if upd_res is None or not upd_res.get("ok"):
            if (not has_oauth or oauth_token_expired) and not cdp_ready:
                awaiting_auth_updates.append(
                    {
                        "action": act,
                        "channel_id": cid,
                        "episode_key": ep_key,
                        "youtube_video_id": vid,
                        "previous_title_index": cur_idx,
                        "new_title_index": target_idx,
                        "previous_title": live_title,
                        "new_title": target_title,
                        "reason": decision["reason"],
                        "auth_hint": f"python src/studio_pipeline.py publish-hub oauth-login --channel {cid}",
                    }
                )
            else:
                errors.append(
                    {
                        "channel_id": cid,
                        "episode_key": ep_key,
                        "youtube_video_id": vid,
                        "error": last_err or "title_update_failed",
                    }
                )
            continue

        # Persist state into publish_hub.db
        method_used = str(upd_res.get("method") or "youtube_api")
        con = get_publish_db(db_path)
        try:
            ensure_ctr_refresh_schema(con)
            if decision.get("close_experiment_id"):
                con.execute(
                    """
                    UPDATE ctr_title_experiments
                    SET outcome_status = ?,
                        post_impressions = ?,
                        post_ctr_pct = ?,
                        post_views = ?,
                        evaluated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(decision.get("close_outcome") or "rotated_next"),
                        impressions,
                        ctr_pct,
                        views,
                        now_iso,
                        int(decision["close_experiment_id"]),
                    ),
                )

            if act == "revert":
                con.execute(
                    """
                    UPDATE ctr_title_experiments
                    SET outcome_status = 'reverted',
                        post_impressions = ?,
                        post_ctr_pct = ?,
                        post_views = ?,
                        evaluated_at = ?
                    WHERE id = ?
                    """,
                    (impressions, ctr_pct, views, now_iso, int(decision["experiment_id"])),
                )
            else:
                con.execute(
                    """
                    INSERT INTO ctr_title_experiments (
                        episode_key, channel_id, youtube_video_id,
                        previous_title_index, new_title_index,
                        previous_title, new_title,
                        trigger_mode, trigger_reason,
                        baseline_impressions, baseline_ctr_pct, baseline_avg_view_pct, baseline_views,
                        outcome_status, update_method, rotated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active_experiment', ?, ?)
                    """,
                    (
                        ep_key,
                        cid,
                        vid,
                        cur_idx,
                        target_idx,
                        live_title,
                        target_title,
                        str(decision.get("trigger_mode") or "exact_ctr_underperforming"),
                        decision["reason"],
                        impressions,
                        ctr_pct,
                        avg_view_pct,
                        views,
                        method_used,
                        now_iso,
                    ),
                )

            upsert_publication_record(
                con,
                episode_key=ep_key,
                channel_id=cid,
                episode_slug=str(pr["episode_slug"]),
                stream_type=str(pr["stream_type"]),
                updates={"selected_title_index": target_idx},
            )
            log_audit_event(
                con,
                "ctr_title_rotated" if act == "rotate" else "ctr_title_reverted",
                f"[{method_used}] {vid}: #{cur_idx + 1} -> #{target_idx + 1} (`{target_title[:65]}`) | {decision['reason']}",
                channel_id=cid,
                episode_key=ep_key,
            )
            con.commit()
        finally:
            con.close()

        titles_by_channel.setdefault(cid, {})[ep_key] = _norm_title(target_title)
        done_entry = {
            "dry_run": False,
            "action": act,
            "method": method_used,
            "channel_id": cid,
            "episode_key": ep_key,
            "youtube_video_id": vid,
            "previous_title_index": cur_idx,
            "new_title_index": target_idx,
            "previous_title": live_title,
            "new_title": target_title,
            "impressions": impressions,
            "ctr_pct": ctr_pct,
            "avg_view_pct": avg_view_pct,
            "views": views,
            "reason": decision["reason"],
            "rotated_at": now_iso,
        }
        if act == "rotate":
            rotated_actions.append(done_entry)
        else:
            reverted_actions.append(done_entry)

    return {
        "ok": len(errors) == 0,
        "checked_at": eff_now.isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "channel_filter": channel_filter or "all_active",
        "videos_scanned": len(evaluated_items),
        "rotated_count": len(rotated_actions),
        "reverted_count": len(reverted_actions),
        "awaiting_auth_count": len(awaiting_auth_updates),
        "experiments_closed_count": len(evaluated_experiments),
        "rotated_videos": rotated_actions,
        "reverted_videos": reverted_actions,
        "awaiting_auth_videos": awaiting_auth_updates,
        "closed_experiments": evaluated_experiments,
        "errors": errors,
        "items": evaluated_items,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Post-Publish 48-72h CTR & Packaging A/B Title Refresher (YouTube API + Playwright CDP)"
    )
    p.add_argument("--channel", default="", help="Optional channel_id filter (default: all active channels)")
    p.add_argument("--min-age-hours", type=float, default=48.0, help="Minimum public hours before checking CTR (default: 48)")
    p.add_argument("--max-age-hours", type=float, default=336.0, help="Maximum public hours window (default: 336 = 14 days)")
    p.add_argument("--cooldown-hours", type=float, default=72.0, help="Hours to wait after rotating a title (default: 72)")
    p.add_argument("--min-impressions", type=int, default=250, help="Minimum thumbnail impressions required (default: 250)")
    p.add_argument("--target-ctr", type=float, default=3.8, help="Minimum healthy CTR %% threshold (default: 3.8)")
    p.add_argument("--min-avg-view-pct", type=float, default=28.0, help="Minimum Avg View %% retention guard (default: 28.0)")
    p.add_argument("--max-rotations", type=int, default=2, help="Hard cap on title rotations per video (default: 2)")
    p.add_argument("--max-updates", type=int, default=4, help="Max live title updates per cycle run (default: 4)")
    p.add_argument("--no-velocity-fallback", action="store_true", help="Disable cohort view-velocity fallback when CTR is absent")
    p.add_argument("--no-auto-revert", action="store_true", help="Disable reverting when rotated title CTR drops notably")
    p.add_argument("--no-cdp-fallback", action="store_true", help="Disable Playwright CDP Studio fallback")
    p.add_argument("--probe-studio-cdp", action="store_true", help="Probe Studio Analytics Reach tab via CDP when CTR is missing")
    p.add_argument("--cdp-url", default="", help="Optional running Chrome/Brave CDP endpoint")
    p.add_argument("--dry-run", action="store_true", help="Preview rotation decisions without modifying YouTube")
    p.add_argument("--json", action="store_true", help="Print full JSON output")
    return p


def main() -> int:
    _configure_utf8_stdio()
    args = build_parser().parse_args()
    rep = run_ctr_title_refresh_cycle(
        channel_filter=args.channel,
        min_age_hours=args.min_age_hours,
        max_age_hours=args.max_age_hours,
        cooldown_hours=args.cooldown_hours,
        min_impressions=args.min_impressions,
        default_target_ctr_pct=args.target_ctr,
        min_avg_view_pct=args.min_avg_view_pct,
        max_rotations_per_video=args.max_rotations,
        max_updates_per_run=args.max_updates,
        allow_velocity_fallback=not args.no_velocity_fallback,
        auto_revert_worse=not args.no_auto_revert,
        enable_cdp_fallback=not args.no_cdp_fallback,
        probe_studio_cdp_analytics=args.probe_studio_cdp,
        cdp_url=args.cdp_url,
        dry_run=args.dry_run,
    )
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        mode_tag = "DRY-RUN" if rep["dry_run"] else "LIVE"
        print(
            f"[CTR-REFRESH:{mode_tag}] scanned={rep['videos_scanned']} | "
            f"rotated={rep['rotated_count']} | reverted={rep['reverted_count']} | "
            f"awaiting_auth={rep['awaiting_auth_count']} | "
            f"closed={rep['experiments_closed_count']} | errors={len(rep['errors'])}"
        )
        for r in rep["rotated_videos"]:
            print(
                f"  + [ROTATE] {r['episode_key']} ({r['youtube_video_id']}): "
                f"#{r['previous_title_index'] + 1} -> #{r['new_title_index'] + 1} `{r['new_title']}` | {r['reason']}"
            )
        for rv in rep["reverted_videos"]:
            print(
                f"  ~ [REVERT] {rv['episode_key']} ({rv['youtube_video_id']}): "
                f"-> #{rv['new_title_index'] + 1} `{rv['new_title']}` | {rv['reason']}"
            )
        for aw in rep["awaiting_auth_videos"]:
            print(
                f"  ! [QUEUED_AWAITING_AUTH] {aw['episode_key']} ({aw['youtube_video_id']}): "
                f"Sẵn sàng đổi -> #{aw['new_title_index'] + 1} `{aw['new_title']}` ({aw['reason']}) | "
                f"Cấp lại token OAuth/CDP: `{aw['auth_hint']}`"
            )
        for er in rep["errors"]:
            print(f"  x [ERROR] {er['episode_key']} ({er['youtube_video_id']}): {er['error']}")
        for it in rep["items"]:
            dec = it["decision"]
            if dec["action"] not in ("rotate", "revert"):
                ctr_s = f"{it['ctr_pct']:.2f}%" if it["ctr_pct"] is not None else "N/A"
                imp_s = str(it["impressions"]) if it["impressions"] is not None else "N/A"
                print(
                    f"  - [{dec['action'].upper()}] {it['episode_key']} ({it['age_hours']:.0f}h, imp={imp_s}, ctr={ctr_s}): {dec['reason']}"
                )
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
