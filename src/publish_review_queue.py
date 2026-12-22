#!/usr/bin/env python3
"""
Human Review Queue & Per-Channel Publish Schedule (`publish_review_queue.py`)

Two additions on top of `youtube_publisher.py`, kept in their own module so the publisher stays the
single upload choke point:

1. Human approval gate (`publish_reviews` table in `data/publish_hub.db`):
   - A reviewer approves / rejects one stream (`<channel>::<slug>::long|short`).
   - Approval is bound to the exact MP4 fingerprint AND a digest of the metadata that will be sent
     (selected title, description, tags, thumbnail, category, made-for-kids, synthetic flag).
     Re-rendering the MP4 or editing the metadata after approval turns the state into `stale`,
     so nothing reaches YouTube that a human did not see.
   - Opt-in: per channel via `config/channels/<id>.json` -> `publish_policy.require_human_approval`,
     or globally via the `require_human_approval_all` publish setting (CLI `review-policy`).
     An explicit per-channel value wins over the global setting.

2. Per-channel publish schedule (`publish_policy.schedule` in the channel JSON):

       "publish_policy": {
         "require_human_approval": true,
         "schedule": {
           "utc_offset": "+09:00",
           "long":  {"times": ["19:30"], "weekdays": ["tue", "fri"]},
           "short": {"times": ["12:00"]}
         }
       }

   Times are local to the channel's audience (`utc_offset`); results are returned in Vietnam time
   (UTC+7, naive `YYYY-MM-DDTHH:MM`) to stay compatible with the rest of the publish hub.

This module never talks to YouTube; it only reads/writes the local SQLite hub and plan files.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

VN_OFFSET = dt.timedelta(hours=7)
GLOBAL_APPROVAL_SETTING_KEY = "require_human_approval_all"
VALID_DECISIONS = frozenset({"approved", "rejected"})
REVIEW_STATES = ("not_required", "pending", "approved", "stale", "rejected")
WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_OFFSET_RE = re.compile(r"^([+-])(\d{2}):?(\d{2})$")


class ApprovalRequiredError(RuntimeError):
    """Raised when a channel requires human approval and the stream is not (or no longer) approved."""


# ---------------------------------------------------------------------------
# Schema & settings
# ---------------------------------------------------------------------------


def ensure_review_schema(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS publish_reviews (
            episode_key TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            decision TEXT NOT NULL,
            mp4_fingerprint TEXT NOT NULL DEFAULT '',
            metadata_digest TEXT NOT NULL DEFAULT '',
            reviewer TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            decided_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS publish_settings (
            setting_key TEXT PRIMARY KEY,
            setting_value TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.commit()


def get_global_approval_setting(con: sqlite3.Connection) -> bool:
    ensure_review_schema(con)
    row = con.execute(
        "SELECT setting_value FROM publish_settings WHERE setting_key = ?",
        (GLOBAL_APPROVAL_SETTING_KEY,),
    ).fetchone()
    return bool(row) and str(row[0]).strip() == "1"


def set_global_approval_setting(con: sqlite3.Connection, required: bool) -> None:
    ensure_review_schema(con)
    con.execute(
        """
        INSERT INTO publish_settings (setting_key, setting_value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(setting_key) DO UPDATE SET
            setting_value = excluded.setting_value,
            updated_at = excluded.updated_at
        """,
        (GLOBAL_APPROVAL_SETTING_KEY, "1" if required else "0", _now_iso()),
    )
    con.commit()


def channel_requires_approval(channel_cfg: dict[str, Any] | None, *, global_default: bool = False) -> bool:
    """Per-channel `publish_policy.require_human_approval` wins; otherwise fall back to the global setting."""
    policy = (channel_cfg or {}).get("publish_policy") or {}
    if isinstance(policy, dict) and "require_human_approval" in policy:
        return bool(policy.get("require_human_approval"))
    return bool(global_default)


# ---------------------------------------------------------------------------
# Metadata digest & approval state
# ---------------------------------------------------------------------------


def _resolve_title(payload: dict[str, Any], title_index: int | None) -> str:
    titles = list(payload.get("title_options") or [])
    if title_index is not None and 0 <= int(title_index) < len(titles):
        return str(titles[int(title_index)])
    return str(payload.get("selected_title") or "")


def _resolve_thumbnail_sha256(payload: dict[str, Any], thumb_name: str) -> str:
    chosen = str(thumb_name or payload.get("selected_thumb_name") or "").strip()
    cand_path = ""
    for item in payload.get("thumbnails") or []:
        if isinstance(item, dict) and str(item.get("name") or "").strip() == chosen and item.get("path"):
            cand_path = str(item["path"])
            break
    if not cand_path and payload.get("selected_thumb_path"):
        cand_path = str(payload["selected_thumb_path"])
    if not cand_path:
        return ""
    p = Path(cand_path)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:24]


def compute_metadata_digest(
    payload: dict[str, Any],
    *,
    title_index: int | None = None,
    thumb_name: str = "",
) -> str:
    """Stable digest of everything a reviewer signs off on, except the MP4 bytes (fingerprinted separately)."""
    resolved_thumb = str(thumb_name or payload.get("selected_thumb_name") or "")
    material = {
        "title": _resolve_title(payload, title_index).strip(),
        "description": str(payload.get("description") or "").strip(),
        "tags": [str(t).strip() for t in (payload.get("youtube_tags") or [])],
        "thumbnail": resolved_thumb,
        "thumbnail_sha256": _resolve_thumbnail_sha256(payload, resolved_thumb),
        "category_id": str(payload.get("category_id") or ""),
        "made_for_kids": bool(payload.get("made_for_kids", False)),
        "contains_synthetic_media": bool(payload.get("contains_synthetic_media", False)),
    }
    blob = json.dumps(material, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def get_review_record(con: sqlite3.Connection, episode_key: str) -> dict[str, Any]:
    ensure_review_schema(con)
    row = con.execute(
        "SELECT episode_key, channel_id, decision, mp4_fingerprint, metadata_digest, reviewer, note, decided_at "
        "FROM publish_reviews WHERE episode_key = ?",
        (episode_key,),
    ).fetchone()
    if not row:
        return {}
    keys = ("episode_key", "channel_id", "decision", "mp4_fingerprint", "metadata_digest", "reviewer", "note", "decided_at")
    return dict(zip(keys, tuple(row)))


def evaluate_review_state(
    record: dict[str, Any],
    payload: dict[str, Any],
    *,
    required: bool,
    title_index: int | None = None,
    thumb_name: str = "",
) -> dict[str, Any]:
    """Pure function: compare a stored decision with the payload that would be uploaded now."""
    digest_now = compute_metadata_digest(payload, title_index=title_index, thumb_name=thumb_name)
    fp_now = str(payload.get("mp4_fingerprint") or "")
    base = {
        "required": required,
        "metadata_digest": digest_now,
        "mp4_fingerprint": fp_now,
        "reviewer": str(record.get("reviewer") or ""),
        "note": str(record.get("note") or ""),
        "decided_at": str(record.get("decided_at") or ""),
        "reasons": [],
    }
    decision = str(record.get("decision") or "")

    if decision == "rejected":
        base["state"] = "rejected"
        base["reasons"] = [f"Bị từ chối: {base['note'] or '(không ghi chú)'}"]
    elif decision == "approved":
        reasons: list[str] = []
        if str(record.get("mp4_fingerprint") or "") != fp_now:
            reasons.append("File MP4 đã thay đổi sau khi duyệt (render lại / thay file).")
        if str(record.get("metadata_digest") or "") != digest_now:
            reasons.append("Tiêu đề / mô tả / tag / thumbnail / danh mục đã thay đổi sau khi duyệt.")
        base["state"] = "stale" if reasons else "approved"
        base["reasons"] = reasons
    else:
        base["state"] = "pending"
        base["reasons"] = ["Chưa có người duyệt."]

    if not required and base["state"] != "rejected":
        base["state_if_required"] = base["state"]
        base["state"] = "not_required"
    base["upload_allowed"] = base["state"] in ("approved", "not_required")
    return base


def get_review_state(
    con: sqlite3.Connection,
    payload: dict[str, Any],
    channel_cfg: dict[str, Any] | None,
    *,
    title_index: int | None = None,
    thumb_name: str = "",
) -> dict[str, Any]:
    required = channel_requires_approval(channel_cfg, global_default=get_global_approval_setting(con))
    record = get_review_record(con, str(payload.get("episode_key") or ""))
    return evaluate_review_state(record, payload, required=required, title_index=title_index, thumb_name=thumb_name)


def assert_upload_approved(
    con: sqlite3.Connection,
    payload: dict[str, Any],
    channel_cfg: dict[str, Any] | None,
    *,
    title_index: int | None = None,
    thumb_name: str = "",
) -> dict[str, Any]:
    state = get_review_state(con, payload, channel_cfg, title_index=title_index, thumb_name=thumb_name)
    if not state["upload_allowed"]:
        raise ApprovalRequiredError(
            f"⛔ CHỜ DUYỆT: `{payload.get('episode_key')}` đang ở trạng thái `{state['state']}` — "
            + " ".join(state["reasons"])
            + " Duyệt bằng: youtube_publisher.py approve --plan <script_plan.json>"
        )
    return state


def record_review_decision(
    con: sqlite3.Connection,
    payload: dict[str, Any],
    *,
    decision: str,
    reviewer: str = "",
    note: str = "",
    title_index: int | None = None,
    thumb_name: str = "",
) -> dict[str, Any]:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"decision phải là một trong {sorted(VALID_DECISIONS)}, nhận '{decision}'.")
    if decision == "approved" and not payload.get("mp4_exists"):
        raise FileNotFoundError(f"Không thể duyệt `{payload.get('episode_key')}`: chưa có file MP4 hoàn chỉnh.")
    if decision == "rejected" and not note.strip():
        raise ValueError("Từ chối cần ghi chú lý do (--note) để người dựng biết phải sửa gì.")
    ensure_review_schema(con)
    con.execute(
        """
        INSERT INTO publish_reviews (
            episode_key, channel_id, decision, mp4_fingerprint, metadata_digest, reviewer, note, decided_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(episode_key) DO UPDATE SET
            channel_id = excluded.channel_id,
            decision = excluded.decision,
            mp4_fingerprint = excluded.mp4_fingerprint,
            metadata_digest = excluded.metadata_digest,
            reviewer = excluded.reviewer,
            note = excluded.note,
            decided_at = excluded.decided_at
        """,
        (
            str(payload.get("episode_key") or ""),
            str(payload.get("channel_id") or ""),
            decision,
            str(payload.get("mp4_fingerprint") or ""),
            compute_metadata_digest(payload, title_index=title_index, thumb_name=thumb_name),
            reviewer.strip(),
            note.strip(),
            _now_iso(),
        ),
    )
    con.commit()
    return get_review_record(con, str(payload.get("episode_key") or ""))


def clear_review_decision(con: sqlite3.Connection, episode_key: str) -> bool:
    ensure_review_schema(con)
    cur = con.execute("DELETE FROM publish_reviews WHERE episode_key = ?", (episode_key,))
    con.commit()
    return cur.rowcount > 0


# ---------------------------------------------------------------------------
# Review queue & review sheet
# ---------------------------------------------------------------------------


def build_review_queue(
    con: sqlite3.Connection,
    episodes: list[dict[str, Any]],
    channel_cfgs: dict[str, dict[str, Any]],
    *,
    include_not_required: bool = True,
) -> list[dict[str, Any]]:
    """Episodes with a finished MP4 that are not uploaded yet, annotated with their review state."""
    global_default = get_global_approval_setting(con)
    queue: list[dict[str, Any]] = []
    for e in episodes:
        if not e.get("mp4_exists"):
            continue
        sg = e.get("safety_guard") or {}
        if sg.get("already_uploaded"):
            continue
        cfg = channel_cfgs.get(str(e.get("channel_id") or "")) or {}
        required = channel_requires_approval(cfg, global_default=global_default)
        if not required and not include_not_required:
            continue
        state = evaluate_review_state(
            get_review_record(con, str(e.get("episode_key") or "")),
            e,
            required=required,
        )
        hard_errors = [
            *((e.get("param_verification") or {}).get("errors") or []),
            *((e.get("metadata_audit") or {}).get("hard_errors") or []),
        ]
        queue.append(
            {
                "episode_key": e["episode_key"],
                "channel_id": e["channel_id"],
                "episode_slug": e["episode_slug"],
                "stream_type": e["stream_type"],
                "plan_path": e["plan_path"],
                "selected_title": e.get("selected_title", ""),
                "scheduled_publish_at": (e.get("publication") or {}).get("scheduled_publish_at", ""),
                "review": state,
                "guard_blocks": list(sg.get("block_reasons") or []),
                "hard_errors": hard_errors,
            }
        )
    order = {"stale": 0, "pending": 1, "rejected": 2, "approved": 3, "not_required": 4}
    queue.sort(key=lambda q: (order.get(q["review"]["state"], 9), q["channel_id"], q["episode_slug"], q["stream_type"]))
    return queue


def render_review_sheet(payload: dict[str, Any], review_state: dict[str, Any] | None = None, *, suggested_slot: str = "") -> str:
    """Markdown sheet a human (or Claude) reads before approving. Pure: no file IO."""
    pub = payload.get("publication") or {}
    sg = payload.get("safety_guard") or {}
    lines = [
        f"# Review: {payload.get('episode_key', '')}",
        "",
        f"- Kênh: `{payload.get('channel_id', '')}` ({payload.get('channel_name', '')}) · thị trường `{payload.get('target_market', '')}`",
        f"- Luồng: `{payload.get('stream_type', '')}` · thời lượng {payload.get('duration_mmss', '')} · MP4 {payload.get('mp4_size_mb', 0)} MB",
        f"- MP4: `{payload.get('mp4_path', '')}`",
        f"- Thumbnail đang chọn: `{payload.get('selected_thumb_path', '') or '(chưa có)'}`",
        f"- Phụ đề: `{payload.get('srt_path', '') or '(không có)'}`",
        f"- Lịch đăng đã đặt: `{pub.get('scheduled_publish_at') or '(chưa đặt)'}`"
        + (f" · gợi ý slot kế tiếp: `{suggested_slot}` (giờ VN)" if suggested_slot else ""),
        "",
    ]
    if review_state:
        lines += [
            f"**Trạng thái duyệt:** `{review_state.get('state')}`"
            + (f" — {' '.join(review_state.get('reasons') or [])}" if review_state.get("reasons") else ""),
            "",
        ]
    lines.append("## Tiêu đề")
    for idx, t in enumerate(payload.get("title_options") or []):
        mark = " ← đang chọn" if idx == payload.get("selected_title_index", 0) else ""
        lines.append(f"{idx}. {t} ({len(str(t))} ký tự){mark}")
    lines += ["", "## Mô tả", "```", str(payload.get("description") or "").strip(), "```", ""]
    tags = payload.get("youtube_tags") or []
    lines += [f"## Tags ({len(tags)})", ", ".join(str(t) for t in tags) or "(trống)", ""]
    if payload.get("pinned_comment"):
        lines += ["## Bình luận ghim", str(payload["pinned_comment"]).strip(), ""]
    lines += [
        "## Thông số",
        f"- Danh mục: `{payload.get('category_id', '')}` · Made for kids: `{payload.get('made_for_kids', False)}`"
        f" · Nội dung tổng hợp giống thật: `{payload.get('contains_synthetic_media', False)}`",
        "",
    ]
    issues = [
        *(sg.get("block_reasons") or []),
        *((payload.get("param_verification") or {}).get("errors") or []),
        *((payload.get("metadata_audit") or {}).get("hard_errors") or []),
    ]
    warns = [
        *((payload.get("param_verification") or {}).get("warnings") or []),
        *((payload.get("metadata_audit") or {}).get("warnings") or []),
    ]
    lines.append("## Cổng an toàn")
    lines += [f"- ⛔ {i}" for i in issues] or ["- ✓ Không có lỗi chặn."]
    lines += [f"- ⚠ {w}" for w in warns[:15]]
    lines += [
        "",
        "## Quyết định",
        f"- Duyệt: `python src/youtube_publisher.py approve --plan \"{payload.get('plan_path', '')}\" --reviewer <tên>`",
        f"- Từ chối: `python src/youtube_publisher.py reject --plan \"{payload.get('plan_path', '')}\" --note \"lý do\"`",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Per-channel publish schedule
# ---------------------------------------------------------------------------


def parse_utc_offset(raw: str | None, default: dt.timedelta = VN_OFFSET) -> dt.timedelta:
    s = str(raw or "").strip().upper().replace("UTC", "")
    if not s:
        return default
    if s in ("Z", "+0", "0"):
        return dt.timedelta(0)
    m = _OFFSET_RE.match(s)
    if not m:
        raise ValueError(f"utc_offset không hợp lệ: '{raw}' (ví dụ '+09:00', '+01:00').")
    sign = 1 if m.group(1) == "+" else -1
    return sign * dt.timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))


_MARKET_DEFAULT_SCHEDULE: dict[str, dict[str, Any]] = {
    "ja": {"offset": "+09:00", "long": (19, 30), "short": (18, 30)},
    "ko": {"offset": "+09:00", "long": (19, 30), "short": (18, 30)},
    "pl": {"offset": "+01:00", "long": (18, 30), "short": (16, 30), "sleep_long": (21, 30)},
    "de": {"offset": "+01:00", "long": (18, 30), "short": (16, 30), "sleep_long": (21, 30)},
    "vi": {"offset": "+07:00", "long": (19, 30), "short": (11, 30)},
}


def get_stream_schedule(channel_cfg: dict[str, Any] | None, stream_type: str) -> dict[str, Any] | None:
    """Return normalized `{offset, times[(h,m)], weekdays{0..6}, source}` or None.

    Prefers `publish_policy.schedule` (canonical spec) and falls back cleanly to legacy
    `growth_review.weekly.<stream_type>` integer weekday arrays (`0=mon..6=sun`).
    """
    cfg = channel_cfg or {}
    sched = (cfg.get("publish_policy") or {}).get("schedule")
    if isinstance(sched, dict):
        stream_cfg = sched.get(stream_type)
        if isinstance(stream_cfg, dict):
            times: list[tuple[int, int]] = []
            for raw_t in stream_cfg.get("times") or []:
                m = _TIME_RE.match(str(raw_t).strip())
                if not m:
                    raise ValueError(
                        f"publish_policy.schedule.{stream_type}.times chứa giờ không hợp lệ: '{raw_t}' (dạng HH:MM)."
                    )
                times.append((int(m.group(1)), int(m.group(2))))
            if not times:
                return None
            weekdays: set[int] = set()
            for raw_d in stream_cfg.get("weekdays") or []:
                d = str(raw_d).strip().lower()[:3]
                if d not in WEEKDAY_NAMES:
                    raise ValueError(
                        f"publish_policy.schedule.{stream_type}.weekdays chứa ngày không hợp lệ: '{raw_d}'."
                    )
                weekdays.add(WEEKDAY_NAMES.index(d))
            return {
                "offset": parse_utc_offset(stream_cfg.get("utc_offset") or sched.get("utc_offset")),
                "times": sorted(set(times)),
                "weekdays": weekdays or set(range(7)),
                "source": "publish_policy.schedule",
            }

    weekly = (cfg.get("growth_review") or {}).get("weekly")
    if isinstance(weekly, dict) and isinstance(weekly.get(stream_type), list) and weekly[stream_type]:
        mkt = str(cfg.get("target_market") or "vi").strip().lower()
        defaults = _MARKET_DEFAULT_SCHEDULE.get(mkt, _MARKET_DEFAULT_SCHEDULE["vi"])
        ck = ((cfg.get("pipeline_profile") or {}).get("companion_kit") or {})
        is_sleep = str(ck.get("companion_short_policy") or "") == "optional_sleep_safe"
        t_key = "sleep_long" if (stream_type == "long" and is_sleep and "sleep_long" in defaults) else stream_type
        hh_mm = defaults.get(t_key, defaults["long"])
        w_days: set[int] = set()
        for d_raw in weekly[stream_type]:
            if isinstance(d_raw, int) and 0 <= d_raw <= 6:
                w_days.add(d_raw)
            else:
                d_tok = str(d_raw).strip().lower()[:3]
                if d_tok in WEEKDAY_NAMES:
                    w_days.add(WEEKDAY_NAMES.index(d_tok))
        if w_days:
            return {
                "offset": parse_utc_offset(str(defaults["offset"])),
                "times": [hh_mm],
                "weekdays": w_days,
                "source": "growth_review.weekly",
            }
    return None


def next_configured_slot_vn(
    schedule: dict[str, Any],
    *,
    earliest_vn: dt.datetime,
    existing_vn: list[dt.datetime],
    min_gap: dt.timedelta,
    horizon_days: int = 366,
) -> dt.datetime | None:
    """First configured local slot (converted to naive VN time) >= earliest and >= min_gap from existing slots."""
    offset: dt.timedelta = schedule["offset"]
    shift_to_vn = VN_OFFSET - offset
    local_start = (earliest_vn - shift_to_vn).date()
    for day_i in range(horizon_days):
        day = local_start + dt.timedelta(days=day_i)
        if day.weekday() not in schedule["weekdays"]:
            continue
        for h, m in schedule["times"]:
            cand_vn = dt.datetime(day.year, day.month, day.day, h, m) + shift_to_vn
            if cand_vn < earliest_vn:
                continue
            if any(abs(cand_vn - ex) < min_gap for ex in existing_vn):
                continue
            return cand_vn
    return None


def _now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def write_review_sheet(payload: dict[str, Any], review_state: dict[str, Any] | None, *, suggested_slot: str = "") -> Path:
    out = Path(str(payload.get("stream_dir") or ".")) / "review_sheet.md"
    out.write_text(render_review_sheet(payload, review_state, suggested_slot=suggested_slot), encoding="utf-8")
    return out
