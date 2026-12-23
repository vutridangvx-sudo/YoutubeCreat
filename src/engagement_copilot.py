#!/usr/bin/env python3
"""
Channel Engagement, Batch-Schedule Planner & On-Demand Browser Autofill Co-Pilot (`src/engagement_copilot.py`).

Designed for irregular operator hours ("ngồi máy tính không đều về thời gian"):
  1. Scheduled-First Publishing (`Đã lên lịch / Scheduled` Runway):
     - Computes collision-free upcoming golden-hour `Scheduled` slots (in Vietnam PC time `UTC+7` +
       target market local time `JST`/`CET`) spaced cleanly for up to 3 ready videos per channel so
       the operator can batch-schedule several days of content in one 5-minute sitting at ANY hour.
     - Tracks each channel's `scheduled_count` (runway already queued on YouTube) vs `ready_count`
       (MP4s ready on disk waiting to be scheduled).
  2. Supervisor + Metadata Autofill Mode ("Agent giám sát & điền thông tin giúp; tải file nặng do người dùng làm"):
     - `open-studio --channel <id>`: Starts `Publish Hub (127.0.0.1:8787)` in background if needed,
       pre-pins the target episode with `privacy_mode='scheduled'` and exact `scheduled_publish_at`,
       copies the MP4 path into Windows Clipboard (so the user uploads the heavy file themselves in 1 second
       via `Ctrl+V` -> `Enter`), and opens logged-in Chrome/Brave to the exact `UC...` Studio upload page
       where the Extension autofills text/schedule & supervises the live form against wrong-channel,
       wrong-language, missing-thumbnail, or accidental immediate-Public mistakes.
     - `supervise --channel <id>`: Audits channel `UC...` locks, duplicate MP4 fingerprints, scheduled runway,
       and live YouTube uploads so the Agent acts as a strict safety supervisor before & after user uploads.
  3. Fast `SessionStart` Hook (`hook-session-start --cooldown-hours 4`):
     - Runs in < 0.2s when Antigravity opens, reminding the user of any low `Scheduled` runway or
       unanswered comments, and equipping the session with 1-command browser autofill instructions.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

DATA_DIR = ROOT_DIR / "data"
CONFIG_CHANNELS_DIR = ROOT_DIR / "config" / "channels"
RUNS_DIR = ROOT_DIR / "runs"
DEFAULT_PUBLISH_DB = DATA_DIR / "publish_hub.db"
DIGEST_MD_PATH = DATA_DIR / "engagement_digest_latest.md"
DIGEST_JSON_PATH = DATA_DIR / "engagement_digest_latest.json"
REMINDER_STATE_PATH = DATA_DIR / "engagement_reminder_state.json"
AUTOPILOT_QUOTA_PATH = DATA_DIR / "autopilot_quota_state.json"
PRODUCTION_QUEUE_PATH = DATA_DIR / "autopilot_production_queue.json"
HUB_URL = "http://127.0.0.1:8787"


from publish_coordinator import configure_utf8_stdio as _configure_utf8_stdio


def _load_reminder_state() -> dict[str, Any]:
    try:
        if REMINDER_STATE_PATH.is_file():
            data = json.loads(REMINDER_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _get_excluded_channels() -> set[str]:
    st = _load_reminder_state()
    raw = st.get("excluded_channels")
    if isinstance(raw, list):
        return {str(x).strip() for x in raw if str(x).strip()}
    return set()


def _save_reminder_state(state: dict[str, Any]) -> None:
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        REMINDER_STATE_PATH.write_text(
            json.dumps(state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"[engagement_copilot] warning: cannot save reminder state: {exc}", file=sys.stderr)


def _build_studio_links(binding: dict[str, Any], brand_tag: str) -> dict[str, str]:
    uc_id = str(binding.get("bound_yt_channel_id") or "").strip()
    handle = str(binding.get("bound_yt_handle") or brand_tag or "").strip()
    if handle and not handle.startswith("@"):
        handle = f"@{handle}"

    if uc_id.startswith("UC"):
        studio_upload = f"https://studio.youtube.com/channel/{uc_id}/videos/upload?d=ud"
        studio_comments = f"https://studio.youtube.com/channel/{uc_id}/comments/inbox"
        studio_posts = f"https://studio.youtube.com/channel/{uc_id}/content/posts"
    else:
        studio_upload = "https://studio.youtube.com"
        studio_comments = "https://studio.youtube.com/comments"
        studio_posts = "https://studio.youtube.com"

    community_url = (
        f"https://www.youtube.com/{quote(handle, safe='@_-~.')}/posts"
        if handle
        else "https://www.youtube.com"
    )
    channel_public_url = (
        f"https://www.youtube.com/{quote(handle, safe='@_-~.')}"
        if handle
        else (f"https://www.youtube.com/channel/{uc_id}" if uc_id.startswith("UC") else "https://www.youtube.com")
    )
    return {
        "channel_public_url": channel_public_url,
        "studio_upload_url": studio_upload,
        "studio_comments_url": studio_comments,
        "studio_posts_url": studio_posts,
        "public_posts_url": community_url,
        "local_publish_hub_url": HUB_URL,
    }


def _golden_hour_spec(channel_id: str, market: str, *, is_long: bool) -> dict[str, Any]:
    """
    Return golden-hour time in Vietnam local PC clock (`UTC+7`) so the operator can enter it
    directly into YouTube Studio's `Schedule` date/time picker without mental timezone math.
    """
    mkt = (market or "vi").strip().lower()
    if channel_id == "kosmos_nauka_pl":
        return {
            "vn_hour": 3,
            "vn_minute": 30,
            "market_tz_note": "21:30 tối hôm trước giờ Ba Lan (CET — khung nghe ngủ)",
            "cadence_days": 1,
        }
    if channel_id == "kosmos_wissen_de":
        return {
            "vn_hour": 3,
            "vn_minute": 30,
            "market_tz_note": "21:30 tối hôm trước giờ Đức (CET — khung nghe ngủ)",
            "cadence_days": 1,
        }
    if mkt == "ja":
        if is_long:
            if channel_id == "hokai_keizai_jp":
                return {
                    "vn_hour": 17,
                    "vn_minute": 0,
                    "market_tz_note": "19:00 JST (giờ vàng tối Thứ Tư & Thứ Bảy Nhật Bản)",
                    "cadence_days": 3,
                    "preferred_weekdays": [2, 5],
                }
            return {
                "vn_hour": 17,
                "vn_minute": 30,
                "market_tz_note": "19:30 JST (giờ vàng tối Nhật Bản)",
                "cadence_days": 1,
            }
        return {
            "vn_hour": 10,
            "vn_minute": 30,
            "market_tz_note": "12:30 JST (giờ nghỉ trưa Nhật Bản)",
            "cadence_days": 1,
        }
    if mkt == "pl":
        if is_long:
            return {
                "vn_hour": 23,
                "vn_minute": 30,
                "market_tz_note": "17:30 CET (giờ vàng chiều tối Ba Lan)",
                "cadence_days": 1,
            }
        return {
            "vn_hour": 22,
            "vn_minute": 30,
            "market_tz_note": "16:30 CET (khung tan tầm Ba Lan)",
            "cadence_days": 1,
        }
    if mkt == "de":
        if is_long:
            return {
                "vn_hour": 23,
                "vn_minute": 30,
                "market_tz_note": "17:30 CET (giờ vàng chiều tối Đức)",
                "cadence_days": 1,
            }
        return {
            "vn_hour": 22,
            "vn_minute": 30,
            "market_tz_note": "16:30 CET (khung tan tầm Đức)",
            "cadence_days": 1,
        }
    # Default: Vietnam (`vi`)
    if is_long:
        return {
            "vn_hour": 18,
            "vn_minute": 30,
            "market_tz_note": "18:30 giờ VN (đón trước sóng 19:00–21:00)",
            "cadence_days": 1,
        }
    return {
        "vn_hour": 12,
        "vn_minute": 0,
        "market_tz_note": "12:00 trưa giờ VN (khung lướt Shorts nghỉ trưa)",
        "cadence_days": 1,
    }


def _parse_existing_scheduled_dt(raw: str) -> dt.datetime | None:
    val = (raw or "").strip()
    if not val:
        return None
    iso_cand = val[:-1] + "+00:00" if val.endswith(("Z", "z")) else val
    try:
        parsed_iso = dt.datetime.fromisoformat(iso_cand)
        if parsed_iso.tzinfo is not None:
            return parsed_iso.astimezone(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)
        return parsed_iso.replace(second=0, microsecond=0)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(val[:19], fmt)
        except ValueError:
            continue
    return None


def _read_episode_priority(ep: dict[str, Any]) -> tuple[bool, float, str]:
    """
    Determine whether an episode is flagged as a Hot / Breaking Fast-Track topic (`priority_fast_track`)
    that must jump ahead of evergreen videos in the publishing queue.
    """
    pub = ep.get("publication") or {}
    chk = pub.get("checklist") if isinstance(pub.get("checklist"), dict) else {}
    if chk.get("priority_fast_track"):
        return True, float(chk.get("priority_score") or 99.0), str(chk.get("fast_track_reason") or "Hot topic fast-track")

    plan_p = Path(str(ep.get("plan_path") or ""))
    if plan_p.is_file():
        try:
            pdata = json.loads(plan_p.read_text(encoding="utf-8"))
            if pdata.get("priority_fast_track") or pdata.get("is_hot_topic"):
                return (
                    True,
                    float(pdata.get("priority_score") or 95.0),
                    str(pdata.get("fast_track_reason") or "Chủ đề nóng ưu tiên đăng trước"),
                )
            pscore = float(pdata.get("priority_score") or 0.0)
            if pscore >= 88.0:
                return True, pscore, f"Điểm xu hướng cao ({pscore})"
            return False, pscore, ""
        except Exception:
            pass
    return False, 0.0, ""


def mark_episode_fast_track(
    *,
    channel_id: str,
    episode_slug: str,
    stream_type: str = "long",
    reason: str = "Chủ đề nóng cần ưu tiên đăng trước hàng chờ",
    clear: bool = False,
) -> dict[str, Any]:
    """Flag (or unflag) an episode as `priority_fast_track` in `publish_hub.db` and `script_plan.json`."""
    from youtube_publisher import (
        get_publication_record,
        get_publish_db,
        make_episode_key,
        upsert_publication_record,
    )

    ep_key = make_episode_key(channel_id, episode_slug, stream_type)
    con = get_publish_db()
    try:
        existing = get_publication_record(con, ep_key)
        chk = dict(existing.get("checklist") or {}) if isinstance(existing.get("checklist"), dict) else {}
        if clear:
            chk.pop("priority_fast_track", None)
            chk.pop("priority_score", None)
            chk.pop("fast_track_reason", None)
        else:
            chk["priority_fast_track"] = True
            chk["priority_score"] = 99.0
            chk["fast_track_reason"] = reason
        rec = upsert_publication_record(
            con,
            episode_key=ep_key,
            channel_id=channel_id,
            episode_slug=episode_slug,
            stream_type=stream_type,
            updates={"checklist": chk},
        )
    finally:
        con.close()

    return {
        "ok": True,
        "episode_key": ep_key,
        "priority_fast_track": not clear,
        "reason": "" if clear else reason,
        "record_status": rec.get("publish_status", "ready"),
    }


def compute_batch_schedule_queue(
    *,
    channel_id: str,
    market: str,
    ready_longs: list[dict[str, Any]],
    ready_shorts: list[dict[str, Any]],
    existing_scheduled_eps: list[dict[str, Any]],
    now_dt: dt.datetime | None = None,
    max_items: int = 3,
) -> list[dict[str, Any]]:
    """
    Compute collision-free upcoming `Đã lên lịch (Scheduled)` timestamps (in Vietnam `UTC+7` PC time).
    Hot Fast-Track episodes (`priority_fast_track=True`) jump directly to Slot #1 and grab the
    VERY NEXT golden hour (`>= now + 2h`), flagging preemption if an evergreen video occupies that date!
    """
    now = now_dt or dt.datetime.now()
    min_start = now + dt.timedelta(hours=2)
    from publish_review_queue import VN_OFFSET, get_stream_schedule

    profile_path = CONFIG_CHANNELS_DIR / f"{channel_id}.json"
    ch_cfg: dict[str, Any] = {}
    if profile_path.is_file():
        ch_cfg = json.loads(profile_path.read_text(encoding="utf-8-sig"))

    # Sort ready lists so Fast-Track / Hot episodes ALWAYS jump ahead of evergreen backlog
    sorted_longs = sorted(
        ready_longs,
        key=lambda e: (0 if _read_episode_priority(e)[0] else 1, -_read_episode_priority(e)[1]),
    )
    sorted_shorts = sorted(
        ready_shorts,
        key=lambda e: (0 if _read_episode_priority(e)[0] else 1, -_read_episode_priority(e)[1]),
    )

    latest_by_stream: dict[str, dt.datetime | None] = {"long": None, "short": None}
    occupied_by_stream: dict[str, dict[str, dict[str, Any]]] = {"long": {}, "short": {}}
    occupied_exact_by_stream: dict[str, dict[str, dict[str, Any]]] = {"long": {}, "short": {}}
    long_dt_by_slug: dict[str, dt.datetime] = {}
    for se in existing_scheduled_eps:
        parsed = _parse_existing_scheduled_dt(str((se.get("publication") or {}).get("scheduled_publish_at") or ""))
        st_key = "short" if str(se.get("stream_type") or "").strip().lower() == "short" else "long"
        if parsed and st_key == "long":
            slug_key = str(se.get("episode_slug") or "").strip()
            if slug_key:
                long_dt_by_slug[slug_key] = parsed
        if parsed and parsed > now:
            occupied_by_stream[st_key][parsed.strftime("%Y-%m-%d")] = se
            occupied_exact_by_stream[st_key][parsed.strftime("%Y-%m-%d %H:%M")] = se
            if latest_by_stream[st_key] is None or parsed > latest_by_stream[st_key]:
                latest_by_stream[st_key] = parsed

    # Put any Fast-Track episodes at the absolute front before normal Long/Short interleaving
    fast_list = [e for e in (*sorted_longs, *sorted_shorts) if _read_episode_priority(e)[0]]
    normal_longs = [e for e in sorted_longs if not _read_episode_priority(e)[0]]
    normal_shorts = [e for e in sorted_shorts if not _read_episode_priority(e)[0]]

    ordered_candidates: list[dict[str, Any]] = list(fast_list)
    max_len = max(len(normal_longs), len(normal_shorts))
    for i in range(max_len):
        if len(ordered_candidates) >= max_items:
            break
        if i < len(normal_longs):
            ordered_candidates.append(normal_longs[i])
        if len(ordered_candidates) < max_items and i < len(normal_shorts):
            ordered_candidates.append(normal_shorts[i])
    ordered_candidates = ordered_candidates[:max_items]

    cursor_by_stream: dict[str, dt.date] = {
        st_k: ((latest_by_stream[st_k].date() + dt.timedelta(days=1)) if latest_by_stream[st_k] else now.date())
        for st_k in ("long", "short")
    }
    assigned_by_stream: dict[str, set[str]] = {"long": set(), "short": set()}
    assigned_exact_by_stream: dict[str, set[str]] = {"long": set(), "short": set()}
    plan_slots: list[dict[str, Any]] = []

    for idx, ep in enumerate(ordered_candidates):
        is_long = bool(ep.get("is_long_16x9"))
        st_key = "long" if is_long else "short"
        is_fast, prio_score, fast_reason = _read_episode_priority(ep)
        spec = _golden_hour_spec(channel_id, market, is_long=is_long)
        configured_sched = get_stream_schedule(ch_cfg, st_key)
        vn_times: list[tuple[int, int]] = []
        if configured_sched:
            shift_to_vn = VN_OFFSET - configured_sched["offset"]
            for loc_h, loc_m in configured_sched["times"]:
                vn_sample = dt.datetime(2026, 1, 5, loc_h, loc_m) + shift_to_vn
                vn_times.append((vn_sample.hour, vn_sample.minute))
            vn_times = sorted(set(vn_times))
            spec = dict(
                spec,
                vn_hour=vn_times[0][0],
                vn_minute=vn_times[0][1],
                preferred_weekdays=sorted(configured_sched["weekdays"]),
                cadence_days=1,
                market_tz_note=spec["market_tz_note"].split(" (")[0],
            )
        else:
            vn_times = [(int(spec["vn_hour"]), int(spec["vn_minute"]))]
        multi_daily_slots = len(vn_times) > 1
        cadence_step = max(1, int(spec.get("cadence_days") or 1))

        # Fast-track hot videos start searching right from TODAY (`now.date()`), preempting evergreen queue!
        search_date = now.date() if (is_fast or multi_daily_slots) else cursor_by_stream[st_key]
        if not is_fast and multi_daily_slots and latest_by_stream[st_key]:
            search_date = max(search_date, latest_by_stream[st_key].date())
        effective_min_start = min_start
        ep_slug = str(ep.get("episode_slug") or "").strip()
        parent_slug = ep_slug.split("__short")[0] if "__short" in ep_slug else ep_slug
        ref_long_dt = long_dt_by_slug.get(ep_slug) or long_dt_by_slug.get(parent_slug)
        if not is_long and ref_long_dt is not None:
            # Never schedule a teaser Short before its parent Long video (+12h buffer)
            after_long_dt = ref_long_dt + dt.timedelta(hours=12)
            if after_long_dt > effective_min_start:
                effective_min_start = after_long_dt
            if after_long_dt.date() > search_date:
                search_date = after_long_dt.date()
        preferred_weekdays = set(spec.get("preferred_weekdays") or []) if not is_fast else set()

        def _can_preempt(occ_ep: dict[str, Any] | None) -> bool:
            if not is_fast or occ_ep is None:
                return False
            occ_fast, occ_score, _ = _read_episode_priority(occ_ep)
            return (not occ_fast) or (prio_score > occ_score)

        cand_dt: dt.datetime | None = None
        guard_days = 0
        while cand_dt is None:
            weekday_ok = not preferred_weekdays or guard_days >= 14 or (search_date.weekday() in preferred_weekdays)
            if weekday_ok:
                for cand_h, cand_m in vn_times:
                    trial_dt = dt.datetime(search_date.year, search_date.month, search_date.day, cand_h, cand_m)
                    if trial_dt < effective_min_start:
                        continue
                    t_day = trial_dt.strftime("%Y-%m-%d")
                    t_exact = trial_dt.strftime("%Y-%m-%d %H:%M")
                    if multi_daily_slots:
                        if t_exact in assigned_exact_by_stream[st_key]:
                            continue
                        occ = occupied_exact_by_stream[st_key].get(t_exact)
                        if occ is not None and not _can_preempt(occ):
                            continue
                    else:
                        if t_day in assigned_by_stream[st_key]:
                            continue
                        occ = occupied_by_stream[st_key].get(t_day)
                        if occ is not None and not _can_preempt(occ):
                            continue
                    cand_dt = trial_dt
                    break
            if cand_dt is None:
                search_date = search_date + dt.timedelta(days=1)
                guard_days += 1

        if is_long and ep_slug:
            long_dt_by_slug[ep_slug] = cand_dt

        d_key = cand_dt.strftime("%Y-%m-%d")
        exact_key = cand_dt.strftime("%Y-%m-%d %H:%M")
        assigned_by_stream[st_key].add(d_key)
        assigned_exact_by_stream[st_key].add(exact_key)
        occ_target = (
            occupied_exact_by_stream[st_key].get(exact_key)
            if multi_daily_slots
            else occupied_by_stream[st_key].get(d_key)
        )
        preempt_ep = occ_target if _can_preempt(occ_target) else None
        if not is_fast and not multi_daily_slots:
            cursor_by_stream[st_key] = search_date + dt.timedelta(days=cadence_step)

        poll_dt = cand_dt + dt.timedelta(hours=18 if is_long else 12)
        plan_slots.append(
            {
                "slot_order": idx + 1,
                "episode_key": ep["episode_key"],
                "episode_slug": ep["episode_slug"],
                "stream_type": ep["stream_type"],
                "selected_title": ep["selected_title"],
                "mp4_path": ep["mp4_path"],
                "selected_thumb_path": ep["selected_thumb_path"],
                "srt_path": ep["srt_path"],
                "priority_fast_track": is_fast,
                "priority_score": prio_score,
                "fast_track_reason": fast_reason,
                "preempts_scheduled_episode_key": preempt_ep["episode_key"] if preempt_ep else "",
                "preempts_youtube_video_id": (preempt_ep.get("publication") or {}).get("youtube_video_id", "") if preempt_ep else "",
                "scheduled_vn_str": cand_dt.strftime("%Y-%m-%d %H:%M"),
                "scheduled_date_input": d_key,
                "scheduled_time_input": cand_dt.strftime("%H:%M"),
                "scheduled_display_vn": cand_dt.strftime("%d/%m/%Y %H:%M"),
                "market_tz_note": spec["market_tz_note"],
                "poll_schedule_vn_str": poll_dt.strftime("%d/%m/%Y %H:%M"),
            }
        )

    return plan_slots


def _extract_or_synthesize_posts(ep: dict[str, Any], dna: dict[str, Any]) -> dict[str, Any]:
    """Return validated Community Text Post, Community Poll (<=65 chars), and short social post."""
    from companion_kit import synthesize_default_companion_posts

    cp = ep.get("companion_posts") if isinstance(ep.get("companion_posts"), dict) else {}
    plan_data: dict[str, Any] = {}
    plan_path = Path(str(ep.get("plan_path") or ""))
    if plan_path.is_file():
        try:
            plan_data = json.loads(plan_path.read_text(encoding="utf-8"))
        except Exception:
            plan_data = {}

    fallback = synthesize_default_companion_posts(plan_data or ep, dna)

    raw_text = cp.get("youtube_community_text")
    yt_text = str(raw_text.get("body") if isinstance(raw_text, dict) else raw_text or "").strip()
    if not yt_text:
        fb_t = fallback.get("youtube_community_text") or {}
        yt_text = str(fb_t.get("body") if isinstance(fb_t, dict) else fb_t or "").strip()

    raw_poll = cp.get("youtube_community_poll")
    fb_poll = fallback.get("youtube_community_poll") if isinstance(fallback.get("youtube_community_poll"), dict) else {}
    if isinstance(raw_poll, dict) and raw_poll.get("question") and raw_poll.get("options"):
        poll_q = str(raw_poll.get("question") or "").strip()
        poll_opts = [str(o).strip()[:65] for o in (raw_poll.get("options") or []) if str(o).strip()][:4]
        poll_follow = str(raw_poll.get("follow_up_comment") or fb_poll.get("follow_up_comment") or "").strip()
    else:
        poll_q = str(fb_poll.get("question") or "").strip()
        poll_opts = [str(o).strip()[:65] for o in (fb_poll.get("options") or []) if str(o).strip()][:4]
        poll_follow = str(fb_poll.get("follow_up_comment") or "").strip()

    short_social: dict[str, str] = {}
    for key in ("x_post", "threads", "facebook_short"):
        val = cp.get(key)
        val_str = str(val.get("body") if isinstance(val, dict) else val or "").strip()
        if not val_str and key in fallback:
            fb_v = fallback[key]
            val_str = str(fb_v.get("body") if isinstance(fb_v, dict) else fb_v or "").strip()
        if val_str:
            short_social[key] = val_str

    ep_dir = Path(str(ep.get("episode_dir") or ""))
    social_md_path = ep_dir / "social_posts.md"
    return {
        "social_posts_md": str(social_md_path) if social_md_path.is_file() else "",
        "youtube_community_text": yt_text,
        "attached_image_path": str(ep.get("selected_thumb_path") or ""),
        "youtube_community_poll": {
            "question": poll_q,
            "options": poll_opts,
            "follow_up_comment": poll_follow,
        },
        "short_social": short_social,
    }


def run_engagement_cycle(
    *,
    channel_filter: str = "",
    only_active: bool = True,
    sync_comments: bool = False,
    max_comments: int = 30,
    write_report: bool = True,
    mark_reminded: bool = True,
) -> dict[str, Any]:
    """Full engagement & batch-schedule planning cycle across active channels."""
    from comment_hub import (
        ensure_comment_schema,
        query_viewer_comments,
        summarize_audience_insights,
        sync_video_comments_ytdlp,
        validate_outgoing_reply_safety,
    )
    from youtube_publisher import (
        build_channels_overview,
        get_publish_db,
        load_all_channel_configs,
        scan_all_episodes,
    )

    now_dt = dt.datetime.now()
    now_iso = now_dt.isoformat(timespec="seconds")
    configs = load_all_channel_configs()
    ch_langs = {cid: str(c.get("language") or c.get("target_market") or "vi") for cid, c in configs.items()}

    con = get_publish_db()
    sync_results: list[dict[str, Any]] = []
    try:
        ensure_comment_schema(con)
        overview = build_channels_overview(con)
        target_channels: list[dict[str, Any]] = []
        excluded_cids = set() if channel_filter else _get_excluded_channels()
        for ch in overview:
            cid = ch["channel_id"]
            if cid in excluded_cids:
                continue
            if channel_filter and cid != channel_filter:
                continue
            op_status = str((ch.get("binding") or {}).get("operational_status") or "active")
            if only_active and not channel_filter and op_status != "active":
                continue
            target_channels.append(ch)

        target_cids = {c["channel_id"] for c in target_channels}

        # 1. Optional live comment sync across published videos + live UC channel tabs (/videos & /shorts)
        if sync_comments and target_cids:
            placeholders = ",".join("?" for _ in target_cids)
            rows = con.execute(
                f"""
                SELECT episode_key, channel_id, youtube_video_id
                FROM episode_publications
                WHERE youtube_video_id != '' AND channel_id IN ({placeholders})
                """,
                tuple(sorted(target_cids)),
            ).fetchall()

            videos_to_sync: dict[str, tuple[str, str]] = {}
            for r in rows:
                rcid = str(r["channel_id"])
                vid = str(r["youtube_video_id"]).strip()
                if vid:
                    videos_to_sync[vid] = (rcid, str(r["episode_key"]))

            try:
                import yt_dlp

                flat_ydl = yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "extract_flat": True, "ignoreerrors": True})
                for ch in target_channels:
                    cid = ch["channel_id"]
                    uc_id = str((ch.get("binding") or {}).get("bound_yt_channel_id") or "").strip()
                    if not uc_id.startswith("UC"):
                        continue
                    for tab in ("videos", "shorts"):
                        tab_url = f"https://www.youtube.com/channel/{uc_id}/{tab}"
                        info = flat_ydl.extract_info(tab_url, download=False) or {}
                        for ent in (info.get("entries") or [])[:15]:
                            if ent and ent.get("id"):
                                lvid = str(ent["id"]).strip()
                                if lvid and lvid not in videos_to_sync:
                                    videos_to_sync[lvid] = (cid, "")
            except Exception:
                pass

            for vid, (rcid, ep_key) in videos_to_sync.items():
                try:
                    res = sync_video_comments_ytdlp(
                        con,
                        channel_id=rcid,
                        channel_lang=ch_langs.get(rcid, "vi"),
                        youtube_video_id=vid,
                        episode_key=ep_key,
                        max_comments=max_comments,
                    )
                    sync_results.append({"channel_id": rcid, "youtube_video_id": vid, "ok": True, "result": res})
                except Exception as exc:
                    sync_results.append({"channel_id": rcid, "youtube_video_id": vid, "ok": False, "error": str(exc)})

        all_eps = scan_all_episodes(con, channel_filter=channel_filter, only_with_mp4=True)
        eps_by_channel: dict[str, list[dict[str, Any]]] = {}
        for e in all_eps:
            if e["channel_id"] in target_cids:
                eps_by_channel.setdefault(e["channel_id"], []).append(e)

        overall_insights = summarize_audience_insights(con, channel_id=channel_filter)
        pending_comments_raw = query_viewer_comments(
            con,
            channel_id=channel_filter,
            reply_status_filter="needs_reply",
            channel_langs=ch_langs,
            limit=25,
        )
    finally:
        con.close()

    pending_comments: list[dict[str, Any]] = []
    for c in pending_comments_raw:
        if c["channel_id"] not in target_cids:
            continue
        suggestions = c.get("reply_suggestions") or []
        best_reply = ""
        best_reply_vi = ""
        if suggestions:
            first = suggestions[0]
            cand = str(first.get("reply_text") or "").strip()
            errs = validate_outgoing_reply_safety(cand, c.get("channel_language") or "vi")
            if not errs:
                best_reply = cand
                best_reply_vi = str(first.get("vi_meaning") or first.get("meaning_vi") or "").strip()
        pending_comments.append(
            {
                "comment_id": c["comment_id"],
                "channel_id": c["channel_id"],
                "channel_language": c.get("channel_language") or "vi",
                "youtube_video_id": c["youtube_video_id"],
                "video_url": f"https://www.youtube.com/watch?v={c['youtube_video_id']}",
                "studio_comment_url": f"https://www.youtube.com/watch?v={c['youtube_video_id']}&lc={c['comment_id']}",
                "author": c["author"],
                "likes": c["likes"],
                "intent_category": c["intent_category"],
                "text_original": c["text_original"],
                "text_vi_translated": c.get("text_vi_translated") or c["text_original"],
                "suggested_reply_native": best_reply,
                "suggested_reply_meaning_vi": best_reply_vi,
            }
        )

    channel_cards: list[dict[str, Any]] = []
    total_ready_videos = 0
    total_scheduled_videos = 0
    total_published_videos = 0

    for ch in target_channels:
        cid = ch["channel_id"]
        dna = configs.get(cid) or {}
        binding = ch.get("binding") or {}
        market = str(ch.get("target_market") or "vi")
        ch_eps = eps_by_channel.get(cid) or []

        ready_longs = [
            e
            for e in ch_eps
            if e["publication"]["publish_status"] == "ready"
            and e["is_long_16x9"]
            and e["safety_guard"]["can_publish_fresh"]
        ]
        ready_shorts = [
            e
            for e in ch_eps
            if e["publication"]["publish_status"] == "ready"
            and not e["is_long_16x9"]
            and e["safety_guard"]["can_publish_fresh"]
        ]
        scheduled_eps = [e for e in ch_eps if e["publication"]["publish_status"] == "scheduled"]
        published_eps = [e for e in ch_eps if e["publication"]["publish_status"] == "published"]

        ready_cnt = len(ready_longs) + len(ready_shorts)
        sched_cnt = len(scheduled_eps)
        pub_cnt = len(published_eps)
        total_ready_videos += ready_cnt
        total_scheduled_videos += sched_cnt
        total_published_videos += pub_cnt

        max_preview_slots = max(3, int(((dna.get("publish_policy") or {}).get("target_runway")) or 3))
        batch_slots = compute_batch_schedule_queue(
            channel_id=cid,
            market=market,
            ready_longs=ready_longs,
            ready_shorts=ready_shorts,
            existing_scheduled_eps=scheduled_eps,
            now_dt=now_dt,
            max_items=max_preview_slots,
        )

        ep_by_key = {e["episode_key"]: e for e in (*ready_longs, *ready_shorts)}
        first_slot = batch_slots[0] if batch_slots else None
        primary_ep = (
            ep_by_key.get(first_slot["episode_key"])
            if first_slot and first_slot["episode_key"] in ep_by_key
            else (ready_longs[0] if ready_longs else (ready_shorts[0] if ready_shorts else (published_eps[0] if published_eps else None)))
        )
        engagement_pack = _extract_or_synthesize_posts(primary_ep, dna) if primary_ep else None
        links = _build_studio_links(binding, str(ch.get("brand_tag") or ""))

        channel_cards.append(
            {
                "channel_id": cid,
                "channel_name": ch.get("channel_name") or cid,
                "brand_tag": ch.get("brand_tag") or "",
                "target_market": market,
                "bound_yt_channel_id": binding.get("bound_yt_channel_id") or "",
                "bound_yt_handle": binding.get("bound_yt_handle") or ch.get("brand_tag") or "",
                "chrome_profile_label": binding.get("chrome_profile_label") or "",
                "ready_long_count": len(ready_longs),
                "ready_short_count": len(ready_shorts),
                "scheduled_count": sched_cnt,
                "published_count": pub_cnt,
                "links": links,
                "recommended_batch_schedule": batch_slots,
                "next_episode": (
                    {
                        "episode_key": primary_ep["episode_key"],
                        "episode_slug": primary_ep["episode_slug"],
                        "stream_type": primary_ep["stream_type"],
                        "publish_status": primary_ep["publication"]["publish_status"],
                        "selected_title": primary_ep["selected_title"],
                        "mp4_path": primary_ep["mp4_path"],
                        "selected_thumb_path": primary_ep["selected_thumb_path"],
                        "srt_path": primary_ep["srt_path"],
                        "recommended_schedule_vn": first_slot["scheduled_vn_str"] if first_slot else "",
                        "recommended_schedule_display": first_slot["scheduled_display_vn"] if first_slot else "",
                        "market_tz_note": first_slot["market_tz_note"] if first_slot else "",
                    }
                    if primary_ep
                    else None
                ),
                "engagement_pack": engagement_pack,
            }
        )

    channel_cards.sort(
        key=lambda c: (
            0 if str(c.get("bound_yt_channel_id") or "").startswith("UC") else 1,
            -int(c.get("published_count") or 0),
            c["channel_id"],
        )
    )

    digest: dict[str, Any] = {
        "generated_at": now_iso,
        "timezone": "Asia/Ho_Chi_Minh",
        "publishing_mode": "scheduled_runway",
        "summary": {
            "active_channels_scanned": len(channel_cards),
            "total_ready_videos": total_ready_videos,
            "total_scheduled_videos": total_scheduled_videos,
            "total_published_videos": total_published_videos,
            "comments_needing_reply": len(pending_comments),
            "topic_requests_count": int((overall_insights.get("intent_breakdown") or {}).get("topic_request", 0)),
            "sync_runs": len(sync_results),
        },
        "comment_sync_results": sync_results,
        "priority_comments_to_reply": pending_comments[:15],
        "channels": channel_cards,
    }

    if write_report:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        DIGEST_JSON_PATH.write_text(json.dumps(digest, ensure_ascii=False, indent=2), encoding="utf-8")
        DIGEST_MD_PATH.write_text(render_digest_markdown(digest), encoding="utf-8")

    if mark_reminded:
        st = _load_reminder_state()
        now_ts = int(time.time())
        st["last_reminded_ts"] = now_ts
        st["last_cycle_ts"] = now_ts
        st["last_cycle_iso"] = now_iso
        st["last_summary"] = digest["summary"]
        _save_reminder_state(st)

    return digest


def render_digest_markdown(digest: dict[str, Any]) -> str:
    s = digest["summary"]
    lines: list[str] = [
        f"# Bảng Xếp Lịch Hẹn Giờ Chờ Phát (`Scheduled`), Bình Luận & Khảo Sát (`{digest['generated_at']}`)",
        "",
        f"- **Chế độ vận hành:** **100% Hẹn giờ chờ phát (`Đã lên lịch / Scheduled`)** — phù hợp ngồi máy linh hoạt bất kỳ giờ nào trong ngày.",
        f"- **Tổng quan:** `{s['active_channels_scanned']}` kênh Active · **`{s['total_scheduled_videos']}` video đang hẹn giờ chờ phát** · "
        f"**`{s['total_ready_videos']}` video sẵn MP4 chờ xếp lịch** · `{s['total_published_videos']}` đã công khai · "
        f"**`{s['comments_needing_reply']}` bình luận cần trả lời**",
        "- **Lệnh bảo Agent mở trình duyệt & chuẩn bị điền ngay:** Gõ `lên lịch video kênh <tên_kênh>` (ví dụ: `lên lịch video kênh Nhật`, `lên lịch video kênh Vũ`, `lên lịch video kênh Ba Lan`).",
        "",
        "---",
        "",
        "## PHẦN 1: BÌNH LUẬN KHÁN GIẢ CẦN TRẢ LỜI (Đã dịch Tiếng Việt & Soạn sẵn câu trả lời bản xứ)",
        "",
    ]

    comments = digest.get("priority_comments_to_reply") or []
    if not comments:
        lines.append("- Hiện chưa có bình luận mới nào tồn đọng (`needs_reply`) trên các video đã đăng.")
        lines.append("")
    else:
        for idx, c in enumerate(comments, 1):
            lines.append(
                f"### {idx}. [{c['channel_id']}] `{c['author']}` ({c['likes']} likes · nhóm `{c['intent_category']}`)"
            )
            lines.append(f"- **Mở thẳng bình luận:** {c['studio_comment_url']}")
            lines.append(f"- **Bình luận gốc (`{c['channel_language']}`):** {c['text_original']}")
            if c["channel_language"] != "vi":
                lines.append(f"- **Nghĩa Tiếng Việt:** {c['text_vi_translated']}")
            if c["suggested_reply_native"]:
                lines.append("- **Câu trả lời bản xứ gợi ý (Copy dán ngay):**")
                lines.append("```text")
                lines.append(c["suggested_reply_native"])
                lines.append("```")
                if c["suggested_reply_meaning_vi"] and c["channel_language"] != "vi":
                    lines.append(f"  *(Nghĩa TV: {c['suggested_reply_meaning_vi']})*")
            lines.append("")

    lines.extend(
        [
            "---",
            "",
            "## PHẦN 2: ĐƯỜNG BĂNG HẸN GIỜ CHỜ PHÁT (`ĐÃ LÊN LỊCH`) + BÀI ĐĂNG & KHẢO SÁT (POLL) THEO KÊNH",
            "",
        ]
    )

    for ch in digest.get("channels") or []:
        cid = ch["channel_id"]
        ep = ch.get("next_episode")
        pack = ch.get("engagement_pack")
        slots = ch.get("recommended_batch_schedule") or []
        links = ch["links"]
        profile_note = f" | Chrome Profile: `{ch['chrome_profile_label']}`" if ch.get("chrome_profile_label") else ""
        uc_note = f" | UC Lock: `{ch['bound_yt_channel_id']}`" if ch.get("bound_yt_channel_id") else " | *(Chưa khóa UC ID)*"

        lines.append(
            f"### Kênh `{ch['channel_name']}` (`{cid}` · `{ch['target_market'].upper()}`{profile_note}{uc_note})"
        )
        lines.append(
            f"- **Đường băng hiện tại:** Đang hẹn giờ chờ phát (`Scheduled`): **`{ch['scheduled_count']}`** · "
            f"Sẵn sàng xếp lịch tiếp: **`{ch['ready_long_count']}` Long + `{ch['ready_short_count']}` Short** · Đã công khai: `{ch['published_count']}`"
        )
        lines.append(
            f"- **Lối tắt:** [Tải lên & Hẹn giờ]({links['studio_upload_url']}) · [Hẹn giờ Bài đăng / Poll]({links['public_posts_url']}) · [Hộp thư Bình luận]({links['studio_comments_url']})"
        )

        if not ep:
            lines.append("- *Hiện chưa có tập MP4 nào trong kho của kênh này.*")
            lines.append("")
            continue

        if slots:
            lines.append("- **Lịch xếp hàng chờ (`Đã lên lịch / Scheduled`) gợi ý nếu bạn tranh thủ đăng gộp hôm nay (giờ máy tính VN `UTC+7`):**")
            for sl in slots:
                lines.append(
                    f"  {sl['slot_order']}. **`{sl['scheduled_display_vn']}`** *({sl['market_tz_note']})* → "
                    f"[{sl['stream_type'].upper()}] **{sl['selected_title']}** (`{sl['episode_slug']}`)"
                )

        lines.append(f"- **Tập kế tiếp cần lên lịch ngay:** **{ep['selected_title']}** (`{ep['episode_slug']}`)")
        if ep.get("recommended_schedule_vn"):
            lines.append(f"  - Mốc điền vào ô `Lên lịch (Schedule)`: **`{ep['recommended_schedule_display']}`** (`{ep['recommended_schedule_vn']}` giờ VN · {ep['market_tz_note']})")
        lines.append(f"  - File MP4: `{ep['mp4_path']}`")
        if ep.get("selected_thumb_path"):
            lines.append(f"  - Ảnh Thumbnail / Đính kèm bài đăng: `{ep['selected_thumb_path']}`")

        if pack:
            poll = pack["youtube_community_poll"]
            poll_time_hint = f" *(Gợi ý bấm biểu tượng đồng hồ hẹn giờ đăng Poll lúc `{slots[0]['poll_schedule_vn_str']}`)*" if slots else ""
            lines.append("- **1) Bài đăng chữ Tab Cộng đồng (`Community Text Post` — có nút hẹn giờ trên YouTube):**")
            lines.append("```text")
            lines.append(pack["youtube_community_text"])
            lines.append("```")
            lines.append(f"- **2) Bài Khảo sát Bình chọn (`Community Poll` ≤ 65 ký tự){poll_time_hint}:**")
            lines.append(f"  - **Câu hỏi:** `{poll['question']}`")
            for o_idx, opt in enumerate(poll.get("options") or [], 1):
                lines.append(f"  - **Đáp án {o_idx} (`{len(opt)}/65`):** `{opt}`")
            if poll.get("follow_up_comment"):
                lines.append(f"  - **Bình luận ghim dưới Poll:** `{poll['follow_up_comment']}`")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


def _is_hub_running(url: str = HUB_URL) -> bool:
    try:
        req = urllib.request.Request(f"{url}/api/health", method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            return resp.status == 200
    except Exception:
        return False


def _ensure_hub_server_background() -> bool:
    if _is_hub_running():
        return True
    py_exe = ROOT_DIR / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
    pub_script = SRC_DIR / "youtube_publisher.py"
    if not py_exe.is_file():
        py_exe = Path(sys.executable)
    creationflags = 0
    if os.name == "nt":
        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)
    try:
        subprocess.Popen(
            [str(py_exe), str(pub_script), "serve", "--host", "127.0.0.1", "--port", "8787"],
            cwd=str(ROOT_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception:
        return False

    for _ in range(15):
        time.sleep(0.25)
        if _is_hub_running():
            return True
    return False


def _copy_to_windows_clipboard(text: str) -> bool:
    if not text:
        return False
    if os.name == "nt":
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd().TrimEnd())"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
            )
            return True
        except Exception:
            return False
    if sys.platform == "darwin":
        try:
            res = subprocess.run(
                ["pbcopy"],
                input=text.encode("utf-8"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            return False
    return False


def _open_url_in_preferred_browser(url: str) -> str:
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LocalAppData", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
        ]
        for exe in candidates:
            if exe.is_file():
                subprocess.Popen([str(exe), url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return exe.name
    elif sys.platform == "darwin":
        for app_name in ("Google Chrome", "Brave Browser"):
            if Path(f"/Applications/{app_name}.app").exists():
                subprocess.Popen(["open", "-a", app_name, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return app_name
    import webbrowser

    webbrowser.open(url)
    return "default_browser"


def _select_target_episode_for_channel(
    channel_id: str,
    *,
    episode_slug: str = "",
    stream_type: str = "",
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Return `(episode, schedule_slot, channel_binding)` for the requested or next ready episode."""
    from youtube_publisher import (
        get_channel_binding,
        get_publish_db,
        load_all_channel_configs,
        scan_all_episodes,
    )

    cfgs = load_all_channel_configs()
    if channel_id not in cfgs:
        raise ValueError(f"Không tìm thấy kênh `{channel_id}`. Các kênh hợp lệ: {', '.join(sorted(cfgs))}")

    con = get_publish_db()
    try:
        binding = get_channel_binding(con, channel_id, cfg=cfgs[channel_id])
        eps = scan_all_episodes(con, channel_filter=channel_id, only_with_mp4=True)
    finally:
        con.close()

    scheduled_eps = [e for e in eps if e["publication"]["publish_status"] == "scheduled"]
    ready_eps = [
        e
        for e in eps
        if e["publication"]["publish_status"] == "ready" and e["safety_guard"]["can_publish_fresh"]
    ]

    chosen: dict[str, Any] | None = None
    if episode_slug:
        matches = [
            e
            for e in eps
            if e["episode_slug"] == episode_slug and (not stream_type or e["stream_type"] == stream_type)
        ]
        if matches:
            chosen = matches[0]
    if chosen is None:
        pool = [e for e in ready_eps if (not stream_type or e["stream_type"] == stream_type)]
        longs = [e for e in pool if e["is_long_16x9"]]
        shorts = [e for e in pool if not e["is_long_16x9"]]
        chosen = longs[0] if longs else (shorts[0] if shorts else None)

    if chosen is None:
        raise RuntimeError(f"Kênh `{channel_id}` hiện không còn tập MP4 `ready` nào chưa đăng!")

    slots = compute_batch_schedule_queue(
        channel_id=channel_id,
        market=str(cfgs[channel_id].get("target_market") or "vi"),
        ready_longs=[chosen] if chosen["is_long_16x9"] else [],
        ready_shorts=[chosen] if not chosen["is_long_16x9"] else [],
        existing_scheduled_eps=scheduled_eps,
        max_items=1,
    )
    slot = slots[0]
    return chosen, slot, binding


def launch_studio_assisted_publish(
    *,
    channel_id: str,
    episode_slug: str = "",
    stream_type: str = "",
    target_page: str = "upload",
    open_browser: bool = True,
) -> dict[str, Any]:
    """
    1-Command Assisted Launch on the user's logged-in Chrome/Brave:
      1. Starts `Publish Hub` (`http://127.0.0.1:8787`) in background if needed.
      2. Pre-pins the chosen episode as `active_studio_episode` + sets `privacy_mode='scheduled'`
         and `scheduled_publish_at='<YYYY-MM-DD HH:MM>'` in `publish_hub.db`.
      3. Copies `mp4_path` to Windows Clipboard (`Ctrl+V` -> `Enter` in Studio file dialog).
      4. Opens `studio.youtube.com/channel/<UC_ID>/videos/upload?d=ud` (or `/posts`, `/comments`).
    """
    from youtube_publisher import (
        get_publish_db,
        load_all_channel_configs,
        set_active_studio_episode,
        upsert_publication_record,
    )

    ep, slot, binding = _select_target_episode_for_channel(
        channel_id,
        episode_slug=episode_slug,
        stream_type=stream_type,
    )
    cfgs = load_all_channel_configs()
    dna = cfgs.get(channel_id) or {}
    pack = _extract_or_synthesize_posts(ep, dna)

    con = get_publish_db()
    try:
        set_active_studio_episode(con, ep["episode_key"])
        # Save recommended scheduled time into draft publication record while keeping status 'ready' until uploaded
        upsert_publication_record(
            con,
            episode_key=ep["episode_key"],
            channel_id=ep["channel_id"],
            episode_slug=ep["episode_slug"],
            stream_type=ep["stream_type"],
            updates={
                "privacy_mode": "scheduled",
                "scheduled_publish_at": slot["scheduled_vn_str"],
            },
        )
    finally:
        con.close()

    hub_online = _ensure_hub_server_background()
    links = _build_studio_links(binding, str(dna.get("brand_tag") or ""))
    url_map = {
        "upload": links["studio_upload_url"],
        "posts": links["public_posts_url"],
        "comments": links["studio_comments_url"],
        "hub": HUB_URL,
    }
    target_url = url_map.get(target_page, links["studio_upload_url"])

    clip_val = ep["mp4_path"] if target_page == "upload" else pack["youtube_community_text"]
    copied = _copy_to_windows_clipboard(clip_val)
    browser_used = _open_url_in_preferred_browser(target_url) if open_browser else "skipped (--no-open)"

    return {
        "ok": True,
        "channel_id": channel_id,
        "channel_name": ep["channel_name"],
        "bound_yt_channel_id": binding.get("bound_yt_channel_id") or "",
        "bound_yt_handle": binding.get("bound_yt_handle") or "",
        "chrome_profile_label": binding.get("chrome_profile_label") or "",
        "episode_key": ep["episode_key"],
        "episode_slug": ep["episode_slug"],
        "stream_type": ep["stream_type"],
        "selected_title": ep["selected_title"],
        "mp4_path": ep["mp4_path"],
        "selected_thumb_path": ep["selected_thumb_path"],
        "srt_path": ep["srt_path"],
        "recommended_schedule_vn": slot["scheduled_vn_str"],
        "recommended_schedule_display": slot["scheduled_display_vn"],
        "market_tz_note": slot["market_tz_note"],
        "hub_online": hub_online,
        "hub_url": HUB_URL,
        "opened_url": target_url,
        "browser_used": browser_used,
        "clipboard_copied": copied,
        "clipboard_content_type": "mp4_path" if target_page == "upload" else "community_post_text",
        "community_poll": pack["youtube_community_poll"],
    }


def reschedule_youtube_video_api(
    *,
    channel_id: str,
    episode_key: str,
    youtube_video_id: str,
    new_publish_at_rfc3339: str,
) -> dict[str, Any]:
    """
    Push an already-scheduled evergreen YouTube video to a later date via `PUT /youtube/v3/videos?part=status`
    so a Hot / Breaking Fast-Track video can take its prime golden-hour slot without collision.
    """
    import httpx
    from youtube_publisher import (
        get_publish_db,
        get_valid_upload_token,
        log_audit_event,
        normalize_rfc3339_publish_at,
        upsert_publication_record,
    )

    rfc_ts = normalize_rfc3339_publish_at(new_publish_at_rfc3339)
    access_token, _ = get_valid_upload_token(channel_id)
    videos_api = "https://www.googleapis.com/youtube/v3/videos"

    with httpx.Client(timeout=30.0) as http:
        get_r = http.get(
            videos_api,
            params={"part": "status", "id": youtube_video_id},
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if get_r.status_code != 200:
            raise RuntimeError(f"Không đọc được trạng thái video `{youtube_video_id}` (HTTP {get_r.status_code}): {get_r.text[:300]}")
        items = get_r.json().get("items") or []
        if not items:
            raise ValueError(f"Không tìm thấy video `{youtube_video_id}` trên YouTube.")
        cur_status = items[0].get("status") or {}
        if cur_status.get("privacyStatus") == "public":
            raise RuntimeError(f"Video `{youtube_video_id}` đã lên sóng Public nên không thể dời lịch chờ phát.")

        new_status: dict[str, Any] = {
            "privacyStatus": "private",
            "publishAt": rfc_ts,
            "selfDeclaredMadeForKids": bool(cur_status.get("selfDeclaredMadeForKids", False)),
        }
        if "containsSyntheticMedia" in cur_status:
            new_status["containsSyntheticMedia"] = bool(cur_status["containsSyntheticMedia"])

        put_r = http.put(
            videos_api,
            params={"part": "status"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            content=json.dumps({"id": youtube_video_id, "status": new_status}, ensure_ascii=False).encode("utf-8"),
        )
        if put_r.status_code != 200:
            raise RuntimeError(f"Dời lịch video `{youtube_video_id}` thất bại (HTTP {put_r.status_code}): {put_r.text[:300]}")

    parts = episode_key.split("::")
    con = get_publish_db()
    try:
        if len(parts) == 3:
            upsert_publication_record(
                con,
                episode_key=episode_key,
                channel_id=parts[0],
                episode_slug=parts[1],
                stream_type=parts[2],
                updates={"publish_status": "scheduled", "privacy_mode": "scheduled", "scheduled_publish_at": rfc_ts},
            )
        log_audit_event(
            con,
            "fast_track_rescheduled_evergreen",
            f"Đã lùi lịch video `{youtube_video_id}` sang `{rfc_ts}` để nhường chỗ cho chủ đề Hot.",
            channel_id=channel_id,
            episode_key=episode_key,
        )
    finally:
        con.close()

    return {"ok": True, "youtube_video_id": youtube_video_id, "episode_key": episode_key, "new_publish_at": rfc_ts}


def decide_autonomous_production(
    *,
    channel_filter: str = "",
    min_long_runway: int = 1,
    hot_outlier_threshold: float = 8.0,
    hot_score_threshold: float = 82.0,
) -> dict[str, Any]:
    """
    Autonomous Production & Hot-Topic Fast-Track Decision Engine (`decide-production`):
      1. Detects channels whose Long video runway (`ready_long + scheduled_long`) is `<= min_long_runway`
         (e.g. `rozsadny_portfel_pl` at 0 Longs -> triggers immediate `REPLENISH_INVENTORY` build).
      2. Scans cached outlier/trend radars (`runs/arbitrage/daily_ja/*.json`, `runs/latest_forecast.json`,
         plus high-like viewer `topic_request` comments) for breakout hot topics (`>= hot_outlier_threshold`
         or `>= hot_score_threshold`) not yet produced -> triggers `HOT_TOPIC_FAST_TRACK` build with
         `priority_fast_track=True` so it jumps ahead of the queue!
    """
    from channel_manager import get_conn as get_channel_db_conn
    from youtube_publisher import (
        build_channels_overview,
        get_publish_db,
        load_all_channel_configs,
        scan_all_episodes,
    )

    configs = load_all_channel_configs()
    con = get_publish_db()
    try:
        overview = build_channels_overview(con)
        all_eps = scan_all_episodes(con, channel_filter=channel_filter, only_with_mp4=True)
        try:
            req_comments = con.execute(
                """
                SELECT comment_id, channel_id, author, likes, text_original, text_vi_translated
                FROM viewer_comments
                WHERE intent_category = 'topic_request' AND COALESCE(promoted_idea_id, 0) = 0
                ORDER BY likes DESC, priority_score DESC
                LIMIT 10
                """
            ).fetchall()
            viewer_requests = [dict(r) for r in req_comments]
        except Exception:
            viewer_requests = []
    finally:
        con.close()

    eps_by_ch: dict[str, list[dict[str, Any]]] = {}
    for e in all_eps:
        eps_by_ch.setdefault(e["channel_id"], []).append(e)

    decisions: list[dict[str, Any]] = []

    # 1. Check Low/Depleted Runway across active channels (prioritizing live UC-locked channels first!)
    excluded_cids = set() if channel_filter else _get_excluded_channels()
    active_channels = [
        c
        for c in overview
        if c["channel_id"] not in excluded_cids
        and (not channel_filter or c["channel_id"] == channel_filter)
        and str((c.get("binding") or {}).get("operational_status") or "active") == "active"
    ]
    active_channels.sort(
        key=lambda c: (0 if str((c.get("binding") or {}).get("bound_yt_channel_id") or "").startswith("UC") else 1, c["channel_id"])
    )

    for ch in active_channels:
        cid = ch["channel_id"]
        dna = configs.get(cid) or {}
        binding = ch.get("binding") or {}
        ch_eps = eps_by_ch.get(cid) or []

        ready_longs = [
            e
            for e in ch_eps
            if e["publication"]["publish_status"] == "ready"
            and e["is_long_16x9"]
            and e["safety_guard"]["can_publish_fresh"]
        ]
        sched_longs = [e for e in ch_eps if e["publication"]["publish_status"] == "scheduled" and e["is_long_16x9"]]
        long_runway = len(ready_longs) + len(sched_longs)

        comp = dna.get("compliance_policy") or {}
        dual = dna.get("dual_output_spec") or {}
        pp = dna.get("pipeline_profile") or {}
        needs_human_brief = bool(
            comp.get("require_user_approval_before_render", False) or dual.get("workflow_mode") == "two_stage_approval"
        )

        # Pick best pillar & any approved idea from channel SQLite DB
        approved_ideas: list[dict[str, Any]] = []
        recommended_pillar = ""
        pillars = list((dna.get("content_pillars") or {}).keys())
        if pillars:
            recommended_pillar = pillars[0]
        try:
            ch_con = get_channel_db_conn(cid)
            try:
                i_rows = ch_con.execute(
                    "SELECT id, pillar, headline, thesis, forecast_score FROM ideas WHERE status = 'approved' ORDER BY forecast_score DESC, id DESC LIMIT 3"
                ).fetchall()
                approved_ideas = [dict(r) for r in i_rows]
                if pillars:
                    p_counts = {
                        str(r["pillar"]): int(r["cnt"])
                        for r in ch_con.execute("SELECT pillar, COUNT(*) AS cnt FROM productions GROUP BY pillar").fetchall()
                    }
                    recommended_pillar = min(pillars, key=lambda p: p_counts.get(p, 0))
            finally:
                ch_con.close()
        except Exception:
            pass

        if long_runway <= min_long_runway:
            is_uc_live = str(binding.get("bound_yt_channel_id") or "").startswith("UC")
            urgency = "CRITICAL_DEPLETED" if (long_runway == 0 and is_uc_live) else ("HIGH_LOW_RUNWAY" if is_uc_live else "MEDIUM_INCUBATING_LOW")
            decisions.append(
                {
                    "decision_type": "REPLENISH_INVENTORY",
                    "urgency": urgency,
                    "channel_id": cid,
                    "channel_name": ch["channel_name"],
                    "is_live_youtube_channel": is_uc_live,
                    "channel_skill": pp.get("channel_skill") or "",
                    "current_long_runway": long_runway,
                    "min_long_runway": min_long_runway,
                    "recommended_pillar": recommended_pillar,
                    "approved_ideas_ready_in_db": approved_ideas,
                    "requires_human_brief_approval": needs_human_brief,
                    "fast_track_preempt": long_runway == 0,
                    "reason": (
                        f"Kênh `{cid}` chỉ còn {long_runway} tập Long trong đường băng chờ đăng (ngưỡng tối thiểu: > {min_long_runway}). "
                        f"Tự động lên kịch bản & dựng tập mới thuộc trụ cột `{recommended_pillar}`."
                    ),
                }
            )

    # 2. Scan Hot / Breakout Signals (Forecast + Arbitrage Radars + Viewer Requests) for Fast-Track Preemption
    existing_titles_cf = {
        str(t).strip().casefold()
        for e in all_eps
        for t in (e.get("title_options") or [e.get("selected_title") or ""])
        if str(t).strip()
    }

    hot_candidates: list[dict[str, Any]] = []
    forecast_file = RUNS_DIR / "latest_forecast.json"
    if forecast_file.is_file():
        try:
            fdata = json.loads(forecast_file.read_text(encoding="utf-8"))
            raw_topics = fdata.get("top_opportunities") or fdata.get("opportunities") or fdata.get("topics") or []
            for item in raw_topics[:8]:
                if not isinstance(item, dict):
                    continue
                sc = float(item.get("score") or item.get("forecast_score") or item.get("trend_score") or 0.0)
                title_cand = str(item.get("headline") or item.get("topic") or item.get("title") or "").strip()
                if sc >= hot_score_threshold and title_cand and title_cand.casefold() not in existing_titles_cf:
                    hot_candidates.append(
                        {
                            "source": "trend_forecaster",
                            "target_channel_id": str(item.get("channel_id") or "goc_nhin_vu"),
                            "topic": title_cand,
                            "score": sc,
                            "outlier_ratio": float(item.get("outlier_ratio") or 0.0),
                            "reference_url": str(item.get("url") or item.get("reference_url") or ""),
                        }
                    )
        except Exception:
            pass

    for ja_radar in (
        RUNS_DIR / "arbitrage" / "daily_ja" / "jp_matchmake_latest.json",
        RUNS_DIR / "arbitrage" / "daily_ja" / "jp_market_radar_latest.json",
    ):
        if ja_radar.is_file():
            try:
                jdata = json.loads(ja_radar.read_text(encoding="utf-8"))
                cand_list = (
                    jdata.get("candidates")
                    or jdata.get("outliers")
                    or jdata.get("matches")
                    or jdata.get("top_outliers")
                    or []
                )
                for item in cand_list[:10]:
                    if not isinstance(item, dict):
                        continue
                    if item.get("has_foreign_autodub") or item.get("ja_autodub_detected"):
                        continue
                    sc = float(item.get("score") or item.get("arbitrage_score") or 0.0)
                    out_r = float(item.get("outlier_ratio") or item.get("outlier_multiplier") or 0.0)
                    t_cand = str(item.get("title") or item.get("topic") or "").strip()
                    if (out_r >= hot_outlier_threshold or sc >= hot_score_threshold) and t_cand and t_cand.casefold() not in existing_titles_cf:
                        routed_ch = str(item.get("recommended_channel_id") or "hokai_keizai_jp")
                        if routed_ch not in configs:
                            routed_ch = "hokai_keizai_jp"
                        hot_candidates.append(
                            {
                                "source": ja_radar.name,
                                "target_channel_id": routed_ch,
                                "topic": t_cand,
                                "score": sc,
                                "outlier_ratio": out_r,
                                "reference_url": str(item.get("url") or item.get("video_url") or ""),
                            }
                        )
            except Exception:
                pass

    for vr in viewer_requests:
        if int(vr.get("likes") or 0) >= 3:
            rcid = str(vr["channel_id"])
            if not channel_filter or rcid == channel_filter:
                hot_candidates.append(
                    {
                        "source": "viewer_comment_request",
                        "target_channel_id": rcid,
                        "topic": str(vr.get("text_vi_translated") or vr.get("text_original") or "")[:120],
                        "score": 88.0 + min(10.0, float(vr.get("likes") or 0)),
                        "outlier_ratio": 0.0,
                        "reference_url": "",
                        "comment_id": vr["comment_id"],
                    }
                )

    seen_hot_ch: set[str] = set()
    hot_candidates.sort(key=lambda x: (x["outlier_ratio"], x["score"]), reverse=True)
    for hc in hot_candidates:
        tcid = hc["target_channel_id"]
        if tcid in excluded_cids:
            continue
        if channel_filter and tcid != channel_filter:
            continue
        if tcid in seen_hot_ch or tcid not in configs:
            continue
        seen_hot_ch.add(tcid)
        dna = configs[tcid]
        comp = dna.get("compliance_policy") or {}
        dual = dna.get("dual_output_spec") or {}
        pp = dna.get("pipeline_profile") or {}
        decisions.append(
            {
                "decision_type": "HOT_TOPIC_FAST_TRACK",
                "urgency": "CRITICAL_HOT_TREND",
                "channel_id": tcid,
                "channel_name": dna.get("channel_name") or tcid,
                "channel_skill": pp.get("channel_skill") or "",
                "hot_signal": hc,
                "requires_human_brief_approval": bool(
                    comp.get("require_user_approval_before_render", False) or dual.get("workflow_mode") == "two_stage_approval"
                ),
                "fast_track_preempt": True,
                "reason": (
                    f"Phát hiện chủ đề NÓNG cho `{tcid}` từ `{hc['source']}` "
                    f"(score={hc['score']}, outlier={hc['outlier_ratio']}x): '{hc['topic']}'. "
                    f"Cần tạo kịch bản ngay, gắn `mark-fast-track` và đẩy lên đầu lịch phát sóng!"
                ),
            }
        )

    # Sort decisions: CRITICAL_HOT_TREND & CRITICAL_DEPLETED on live YouTube channels first!
    prio_rank = {
        "CRITICAL_HOT_TREND": 0,
        "CRITICAL_DEPLETED": 1,
        "HIGH_LOW_RUNWAY": 2,
        "MEDIUM_INCUBATING_LOW": 3,
    }
    from growth_review import feedback
    for decision in decisions:
        cid = decision["channel_id"]
        brief = feedback(cid, configs.get(cid, {}))
        if brief:
            decision["growth_review"] = brief
            if decision["decision_type"] == "REPLENISH_INVENTORY":
                previous = decision["recommended_pillar"]
                decision["recommended_pillar"] = brief["pillar"]
                decision["reason"] = decision["reason"].replace(f"`{previous}`", f"`{brief['pillar']}`")
    decisions.sort(key=lambda d: (prio_rank.get(d["urgency"], 9),
                                  configs.get(d["channel_id"], {}).get("growth_review", {}).get("priority", 99)))

    return {
        "checked_at": dt.datetime.now().isoformat(timespec="seconds"),
        "decisions_count": len(decisions),
        "top_recommended_action": decisions[0] if decisions else None,
        "decisions": decisions,
    }


def import_oauth_client_secret(from_path: str = "") -> dict[str, Any]:
    """
    Locate a downloaded Google OAuth 2.0 `Desktop app` JSON file (`client_secret*.json`)
    from `from_path`, `~/Downloads`, or Antigravity's browser downloads, validate it,
    and install it into `D:\\social-video-pipeline\\config\\youtube_oauth_client_secret.json`.
    """
    from youtube_publisher import DEFAULT_CLIENT_SECRETS

    candidates: list[Path] = []
    if from_path:
        p = Path(from_path).expanduser().resolve()
        if p.is_file():
            candidates.append(p)
        elif p.is_dir():
            candidates.extend(sorted(p.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True))
    else:
        home = Path.home()
        search_dirs = [
            home / "Downloads",
            ROOT_DIR / "config",
        ]
        brain_dir = home / ".gemini" / "antigravity" / "brain"
        if brain_dir.is_dir():
            for d in brain_dir.glob("*/browser_sandbox/downloads"):
                if d.is_dir():
                    search_dirs.append(d)
            for d in brain_dir.glob("*"):
                if d.is_dir():
                    for jf in d.rglob("*client_secret*.json"):
                        candidates.append(jf)

        for sdir in search_dirs:
            if sdir.is_dir():
                for jf in sorted(sdir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
                    if jf.resolve() != DEFAULT_CLIENT_SECRETS.resolve():
                        candidates.append(jf)

    chosen_file: Path | None = None
    client_type = ""
    client_id = ""
    for cand in candidates:
        try:
            raw = json.loads(cand.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            if isinstance(raw.get("installed"), dict) and raw["installed"].get("client_id") and raw["installed"].get("client_secret"):
                chosen_file = cand
                client_type = "installed (Desktop app)"
                client_id = str(raw["installed"]["client_id"])
                break
            if isinstance(raw.get("web"), dict) and raw["web"].get("client_id") and raw["web"].get("client_secret"):
                chosen_file = cand
                client_type = "web"
                client_id = str(raw["web"]["client_id"])
                break
        except Exception:
            continue

    if chosen_file is None:
        return {
            "ok": False,
            "target_path": str(DEFAULT_CLIENT_SECRETS),
            "error": "Chưa tìm thấy file JSON khóa OAuth (`client_secret_*.json`) nào trong Downloads hoặc trình duyệt.",
        }

    DEFAULT_CLIENT_SECRETS.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(chosen_file, DEFAULT_CLIENT_SECRETS)
    return {
        "ok": True,
        "source_path": str(chosen_file),
        "installed_path": str(DEFAULT_CLIENT_SECRETS),
        "client_type": client_type,
        "client_id_preview": f"{client_id[:18]}...",
    }


def _load_quota_state(today_str: str) -> dict[str, Any]:
    if not AUTOPILOT_QUOTA_PATH.is_file():
        return {"date": today_str, "uploads_today": 0, "replies_today": 0, "events": []}
    try:
        data = json.loads(AUTOPILOT_QUOTA_PATH.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError(
            f"[autopilot_quota] Fail-closed: không đọc được {AUTOPILOT_QUOTA_PATH}: {exc}"
        ) from exc
    if not isinstance(data, dict):
        raise RuntimeError(
            f"[autopilot_quota] Fail-closed: nội dung {AUTOPILOT_QUOTA_PATH} không phải JSON object."
        )
    if data.get("date") == today_str:
        return data
    return {"date": today_str, "uploads_today": 0, "replies_today": 0, "events": []}


def _save_quota_state(data: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    fd, tmp_name = tempfile.mkstemp(prefix=".autopilot_quota_", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, AUTOPILOT_QUOTA_PATH)
    except Exception as exc:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise RuntimeError(f"[autopilot_quota] Fail-closed: không ghi được {AUTOPILOT_QUOTA_PATH}: {exc}") from exc


def run_full_api_autopilot(
    *,
    channel_filter: str = "",
    target_runway: int = 3,
    max_uploads_per_day: int = 3,
    auto_reply_comments: bool = True,
    max_replies_per_run: int = 8,
    dry_run: bool = False,
    enable_cdp_fallback: bool = True,
    cdp_url: str = "",
    promote_comment_ideas: bool = True,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """
    2-Tier Smart Autopilot (`autopilot`):
      - Tier 1 (OAuth API): Keeps up to `target_runway` (default 3) videos in `Scheduled` state on YouTube
        via YouTube Data API v3 (`max_uploads_per_day` default 3/day), syncs comments & replies in native language.
      - Tier 2 (Playwright CDP / Persistent Profile Fallback): For channels without OAuth tokens OR when
        API daily quota is exceeded, automatically syncs comments via `yt-dlp`, promotes viewer `topic_request`
        comments to `ideas` DB, uploads MP4+Thumb+SRT via `studio_cdp_uploader`, and replies via Studio Inbox.
    """
    from comment_hub import (
        build_reply_suggestions,
        ensure_comment_schema,
        post_comment_reply_oauth,
        promote_comment_to_channel_idea,
        query_viewer_comments,
        sync_video_comments_oauth,
        sync_video_comments_ytdlp,
        validate_outgoing_reply_safety,
    )
    from youtube_publisher import (
        DEFAULT_CLIENT_SECRETS,
        DEFAULT_PUBLISH_DB,
        build_channels_overview,
        execute_youtube_upload,
        get_oauth_channel_status,
        get_publish_db,
        get_valid_upload_token,
        load_all_channel_configs,
        scan_all_episodes,
    )

    eff_db = db_path
    now_dt = dt.datetime.now()
    today_str = now_dt.strftime("%Y-%m-%d")
    quota = _load_quota_state(today_str)

    has_client_secret = DEFAULT_CLIENT_SECRETS.is_file()
    if not has_client_secret and not enable_cdp_fallback:
        digest = run_engagement_cycle(channel_filter=channel_filter, sync_comments=not dry_run, write_report=(db_path is None))
        return {
            "ok": True,
            "autopilot_active": False,
            "oauth_setup_status": "missing_client_secret",
            "expected_secret_path": str(DEFAULT_CLIENT_SECRETS),
            "message": f"Chưa có file `{DEFAULT_CLIENT_SECRETS}` — đã cập nhật bảng lịch chờ & bình luận qua yt-dlp.",
            "digest_summary": digest["summary"],
        }

    configs = load_all_channel_configs()
    ch_langs = {cid: str(c.get("language") or c.get("target_market") or "vi") for cid, c in configs.items()}

    con = get_publish_db(eff_db)
    try:
        ensure_comment_schema(con)
        overview = build_channels_overview(con)
        all_eps = scan_all_episodes(con, channel_filter=channel_filter, only_with_mp4=True)
    finally:
        con.close()

    excluded_cids = set() if channel_filter else _get_excluded_channels()
    authorized_channels: list[dict[str, Any]] = []
    cdp_ready_channels: list[dict[str, Any]] = []
    unauthorized_active_channels: list[str] = []
    non_oauth_active_channels: list[dict[str, Any]] = []

    cdp_mod: Any = None
    if enable_cdp_fallback:
        import studio_cdp_uploader as _cdp_mod

        cdp_mod = _cdp_mod

    for ch in overview:
        cid = ch["channel_id"]
        if cid in excluded_cids:
            continue
        if channel_filter and cid != channel_filter:
            continue
        if str((ch.get("binding") or {}).get("operational_status") or "active") != "active":
            continue
        oa = get_oauth_channel_status(cid)
        if has_client_secret and oa.get("authorized") and not ch.get("oauth_mismatch"):
            authorized_channels.append(ch)
        else:
            non_oauth_active_channels.append(ch)
            b_ready = False
            if cdp_mod is not None:
                try:
                    b_st = cdp_mod.get_channel_browser_auth_status(cid, cdp_url=cdp_url, db_path=eff_db)
                    b_ready = bool(b_st.get("ready_for_cdp_autopilot"))
                except Exception:
                    b_ready = False
            if b_ready:
                cdp_ready_channels.append(ch)
            else:
                unauthorized_active_channels.append(cid)

    uploaded_actions: list[dict[str, Any]] = []
    upload_errors: list[dict[str, Any]] = []
    replied_actions: list[dict[str, Any]] = []
    promoted_ideas: list[dict[str, Any]] = []

    # Step A: Top up Scheduled Runway across Tier-1 (OAuth) & Tier-2 (Playwright CDP) channels
    eps_by_ch: dict[str, list[dict[str, Any]]] = {}
    for e in all_eps:
        eps_by_ch.setdefault(e["channel_id"], []).append(e)

    oauth_cids = {c["channel_id"] for c in authorized_channels}
    upload_capable_channels = [*authorized_channels, *cdp_ready_channels]
    per_ch_pending_slots: list[list[tuple[dict[str, Any], dict[str, Any]]]] = []
    for ch in upload_capable_channels:
        cid = ch["channel_id"]
        ch_eps = eps_by_ch.get(cid) or []
        scheduled_eps = [e for e in ch_eps if e["publication"]["publish_status"] == "scheduled"]

        from youtube_publisher import check_upload_approval

        def _is_autopilot_upload_eligible(ep_item: dict[str, Any]) -> bool:
            if (
                ep_item["publication"]["publish_status"] != "ready"
                or not ep_item["safety_guard"]["can_publish_fresh"]
                or bool((ep_item.get("param_verification") or {}).get("errors"))
            ):
                return False
            pp = Path(str(ep_item.get("plan_path") or ""))
            if not pp.is_file():
                return False
            return bool(check_upload_approval(pp, db_path=eff_db).get("upload_allowed"))

        clean_longs = [e for e in ch_eps if e["is_long_16x9"] and _is_autopilot_upload_eligible(e)]
        clean_shorts = [e for e in ch_eps if not e["is_long_16x9"] and _is_autopilot_upload_eligible(e)]
        ch_pub_policy = (configs.get(cid) or {}).get("publish_policy") or {}
        eff_target_runway = max(int(target_runway), int(ch_pub_policy.get("target_runway") or 0))
        fast_count = sum(1 for e in (*clean_longs, *clean_shorts) if _read_episode_priority(e)[0])
        deficit = max(fast_count, eff_target_runway - len(scheduled_eps))
        if deficit <= 0:
            continue

        slots = compute_batch_schedule_queue(
            channel_id=cid,
            market=str(ch.get("target_market") or "vi"),
            ready_longs=clean_longs,
            ready_shorts=clean_shorts,
            existing_scheduled_eps=scheduled_eps,
            now_dt=now_dt,
            max_items=deficit,
        )
        ep_lookup = {e["episode_key"]: e for e in (*clean_longs, *clean_shorts)}
        paired = [(ep_lookup[sl["episode_key"]], sl) for sl in slots if sl["episode_key"] in ep_lookup]
        if paired:
            per_ch_pending_slots.append(paired)

    # Put any `priority_fast_track` items ahead of normal round-robin items!
    rr_queue: list[tuple[dict[str, Any], dict[str, Any]]] = []
    max_depth = max((len(lst) for lst in per_ch_pending_slots), default=0)
    for depth in range(max_depth):
        for lst in per_ch_pending_slots:
            if depth < len(lst):
                rr_queue.append(lst[depth])
    rr_queue.sort(key=lambda pair: 0 if pair[1].get("priority_fast_track") else 1)

    rescheduled_evergreens: list[dict[str, Any]] = []
    rate_limited_cids: set[str] = set()
    cdp_uploads_this_run = 0
    for ep, slot in rr_queue:
        cid = ep["channel_id"]
        if cid in rate_limited_cids:
            continue
        ch_pub_policy = (configs.get(cid) or {}).get("publish_policy") or {}
        eff_cdp_cap = max(1, int(max_uploads_per_day), int(ch_pub_policy.get("max_uploads_per_run") or 0))
        is_tier1 = cid in oauth_cids and int(quota.get("uploads_today", 0)) < int(max_uploads_per_day)
        if not is_tier1 and (cdp_mod is None or cdp_uploads_this_run >= eff_cdp_cap):
            continue

        rfc_publish_at = f"{slot['scheduled_date_input']}T{slot['scheduled_time_input']}:00+07:00"
        preempt_vid = str(slot.get("preempts_youtube_video_id") or "").strip()
        preempt_key = str(slot.get("preempts_scheduled_episode_key") or "").strip()

        if dry_run:
            uploaded_actions.append(
                {
                    "dry_run": True,
                    "channel_id": cid,
                    "episode_key": ep["episode_key"],
                    "title": ep["selected_title"],
                    "upload_method": "youtube_api" if is_tier1 else "playwright_cdp",
                    "priority_fast_track": bool(slot.get("priority_fast_track")),
                    "preempts_youtube_video_id": preempt_vid,
                    "scheduled_publish_at": rfc_publish_at,
                }
            )
            continue

        if is_tier1:
            try:
                if slot.get("priority_fast_track") and preempt_vid and preempt_key:
                    from youtube_publisher import check_upload_approval

                    appr_now = check_upload_approval(Path(ep["plan_path"]), db_path=eff_db)
                    if not appr_now.get("upload_allowed"):
                        upload_errors.append(
                            {
                                "channel_id": cid,
                                "episode_key": ep["episode_key"],
                                "error": f"awaiting_approval trước khi lùi lịch evergreen ({appr_now.get('state')})",
                            }
                        )
                        continue
                    base_dt = dt.datetime.strptime(slot["scheduled_vn_str"], "%Y-%m-%d %H:%M")
                    shifted_dt = base_dt + dt.timedelta(days=2)
                    shifted_rfc = shifted_dt.strftime("%Y-%m-%dT%H:%M:00+07:00")
                    rs_info = reschedule_youtube_video_api(
                        channel_id=cid,
                        episode_key=preempt_key,
                        youtube_video_id=preempt_vid,
                        new_publish_at_rfc3339=shifted_rfc,
                    )
                    rescheduled_evergreens.append(rs_info)
                res = execute_youtube_upload(
                    Path(ep["plan_path"]),
                    privacy_mode="scheduled",
                    publish_at_raw=rfc_publish_at,
                    upload_thumbnail=True,
                    upload_captions=True,
                    db_path=eff_db,
                )
                quota["uploads_today"] = int(quota.get("uploads_today", 0)) + 1
                ev = {
                    "channel_id": cid,
                    "episode_key": ep["episode_key"],
                    "upload_method": "youtube_api",
                    "youtube_url": res.get("youtube_url", ""),
                    "scheduled_publish_at": rfc_publish_at,
                    "uploaded_at": dt.datetime.now().isoformat(timespec="seconds"),
                }
                quota.setdefault("events", []).append(ev)
                _save_quota_state(quota)
                uploaded_actions.append(ev)
                continue
            except Exception as exc:
                err_txt = str(exc)
                if "uploadLimitExceeded" in err_txt:
                    rate_limited_cids.add(cid)
                    upload_errors.append({"channel_id": cid, "episode_key": ep["episode_key"], "error": err_txt})
                    continue
                if cdp_mod is not None and "quotaExceeded" in err_txt:
                    pass  # Fall through to Tier 2 Playwright CDP!
                else:
                    upload_errors.append({"channel_id": cid, "episode_key": ep["episode_key"], "error": err_txt})
                    continue

        # Tier 2: Playwright CDP / Persistent Browser Profile
        if cid in unauthorized_active_channels:
            continue
        try:
            cdp_res = cdp_mod.execute_cdp_studio_upload(
                Path(ep["plan_path"]),
                privacy_mode="scheduled",
                publish_at_raw=rfc_publish_at,
                upload_thumbnail=True,
                upload_captions=True,
                cdp_url=cdp_url,
                db_path=eff_db,
            )
            if cdp_res.get("status") == "browser_login_required":
                if cid not in unauthorized_active_channels:
                    unauthorized_active_channels.append(cid)
                upload_errors.append(
                    {
                        "channel_id": cid,
                        "episode_key": ep["episode_key"],
                        "error": cdp_res.get("message", "browser_login_required"),
                    }
                )
            else:
                cdp_uploads_this_run += 1
                uploaded_actions.append(
                    {
                        "channel_id": cid,
                        "episode_key": ep["episode_key"],
                        "upload_method": "playwright_cdp",
                        "youtube_url": cdp_res.get("youtube_url", ""),
                        "scheduled_publish_at": rfc_publish_at,
                        "uploaded_at": dt.datetime.now().isoformat(timespec="seconds"),
                    }
                )
        except Exception as exc:
            upload_errors.append({"channel_id": cid, "episode_key": ep["episode_key"], "error": str(exc)})

    # Step B: Sync Comments (OAuth for Tier 1 + Zero-API yt-dlp for Tier 2), Promote Topic Requests & Auto-Reply
    if not dry_run:
        con = get_publish_db(eff_db)
        try:
            for ch in authorized_channels:
                cid = ch["channel_id"]
                c_lang = ch_langs.get(cid, "vi")
                try:
                    tok, tok_info = get_valid_upload_token(cid)
                except Exception:
                    if ch not in non_oauth_active_channels:
                        non_oauth_active_channels.append(ch)
                    continue
                # Auto-retry any missing custom thumbnails once channel phone verification is enabled
                try:
                    missing_th = con.execute(
                        "SELECT 1 FROM episode_publications WHERE channel_id = ? AND youtube_video_id != '' AND checklist_json LIKE '%\"thumbnail_uploaded\": false%' LIMIT 1",
                        (cid,),
                    ).fetchone()
                    if missing_th:
                        from youtube_publisher import retry_missing_custom_thumbnails

                        retry_missing_custom_thumbnails(cid, only_when_allowed=True, db_path=eff_db)
                except Exception:
                    pass
                pub_rows = con.execute(
                    "SELECT episode_key, youtube_video_id FROM episode_publications WHERE channel_id = ? AND youtube_video_id != ''",
                    (cid,),
                ).fetchall()
                for pr in pub_rows:
                    try:
                        sync_video_comments_oauth(
                            con,
                            access_token=tok,
                            channel_id=cid,
                            channel_lang=c_lang,
                            youtube_video_id=str(pr["youtube_video_id"]),
                            yt_channel_uc_id=str(tok_info.get("yt_channel_id") or ""),
                            episode_key=str(pr["episode_key"]),
                            max_comments=30,
                        )
                    except Exception:
                        pass

                if auto_reply_comments:
                    pending = query_viewer_comments(
                        con,
                        channel_id=cid,
                        reply_status_filter="needs_reply",
                        channel_langs=ch_langs,
                        limit=max_replies_per_run,
                    )
                    for cm in pending:
                        if len(replied_actions) >= max_replies_per_run:
                            break
                        if cm.get("intent_category") == "spam_or_toxic":
                            continue
                        sugs = cm.get("reply_suggestions") or build_reply_suggestions(
                            channel_id=cid,
                            language=c_lang,
                            intent_category=str(cm.get("intent_category") or "praise"),
                            author=str(cm.get("author") or ""),
                        )
                        if not sugs:
                            continue
                        reply_txt = str(sugs[0].get("reply_text") or "").strip()
                        if not reply_txt or validate_outgoing_reply_safety(reply_txt, c_lang):
                            continue
                        try:
                            r_res = post_comment_reply_oauth(
                                con,
                                access_token=tok,
                                comment_id=str(cm["comment_id"]),
                                reply_text=reply_txt,
                                channel_lang=c_lang,
                            )
                            quota["replies_today"] = int(quota.get("replies_today", 0)) + 1
                            _save_quota_state(quota)
                            replied_actions.append(
                                {
                                    "channel_id": cid,
                                    "youtube_video_id": cm["youtube_video_id"],
                                    "comment_id": cm["comment_id"],
                                    "author": cm["author"],
                                    "reply_text": r_res["reply_text"],
                                    "method": "oauth_api",
                                }
                            )
                        except Exception:
                            continue

            # Zero-API yt-dlp comment sync for non-OAuth (or expired-OAuth) active channels
            for ch in non_oauth_active_channels:
                cid = ch["channel_id"]
                c_lang = ch_langs.get(cid, "vi")
                pub_rows = con.execute(
                    "SELECT episode_key, youtube_video_id FROM episode_publications WHERE channel_id = ? AND publish_status = 'published' AND youtube_video_id != '' ORDER BY updated_at DESC",
                    (cid,),
                ).fetchall()
                for pr in pub_rows[:20]:
                    try:
                        sync_video_comments_ytdlp(
                            con,
                            channel_id=cid,
                            channel_lang=c_lang,
                            youtube_video_id=str(pr["youtube_video_id"]),
                            episode_key=str(pr["episode_key"]),
                            max_comments=30,
                        )
                    except Exception:
                        pass

            # Promote high-signal viewer topic_request comments into channel `ideas` DB
            if promote_comment_ideas:
                req_rows = con.execute(
                    """
                    SELECT comment_id, channel_id, likes, priority_score
                    FROM viewer_comments
                    WHERE intent_category = 'topic_request'
                      AND COALESCE(promoted_idea_id, 0) = 0
                      AND (likes >= 2 OR priority_score >= 5.0)
                    ORDER BY likes DESC, priority_score DESC
                    LIMIT 6
                    """
                ).fetchall()
                for rr in req_rows:
                    rcid = str(rr["channel_id"])
                    if channel_filter and rcid != channel_filter:
                        continue
                    try:
                        prom = promote_comment_to_channel_idea(con, comment_id=str(rr["comment_id"]))
                        promoted_ideas.append(prom)
                    except Exception:
                        pass
        finally:
            con.close()

        # Tier-2 CDP comment replies for non-OAuth channels with browser profile ready
        if auto_reply_comments and cdp_mod is not None:
            for ch in cdp_ready_channels:
                if len(replied_actions) >= max_replies_per_run:
                    break
                cid = ch["channel_id"]
                try:
                    rem = max(1, max_replies_per_run - len(replied_actions))
                    cdp_rep = cdp_mod.reply_studio_comments_cdp(
                        cid,
                        max_replies=rem,
                        cdp_url=cdp_url,
                        db_path=eff_db,
                    )
                    replied_actions.extend(cdp_rep.get("replied") or [])
                except Exception:
                    continue

    digest_summary: dict[str, Any] = {}
    if db_path is None:
        digest = run_engagement_cycle(channel_filter=channel_filter, sync_comments=False, write_report=True)
        digest_summary = digest["summary"]

    has_any_tier = len(authorized_channels) > 0 or len(cdp_ready_channels) > 0
    return {
        "ok": len(upload_errors) == 0,
        "autopilot_active": has_any_tier,
        "oauth_setup_status": (
            "ready"
            if authorized_channels
            else ("cdp_fallback_ready" if cdp_ready_channels else "awaiting_one_time_auth")
        ),
        "authorized_channels": [c["channel_id"] for c in authorized_channels],
        "cdp_ready_channels": [c["channel_id"] for c in cdp_ready_channels],
        "awaiting_oauth_login_channels": unauthorized_active_channels,
        "awaiting_one_time_auth_channels": unauthorized_active_channels,
        "quota_today": {
            "date": quota["date"],
            "uploads_today": quota.get("uploads_today", 0),
            "max_uploads_per_day": max_uploads_per_day,
            "cdp_uploads_this_run": cdp_uploads_this_run,
            "replies_today": quota.get("replies_today", 0),
        },
        "uploaded_scheduled_videos": uploaded_actions,
        "rescheduled_evergreen_videos": rescheduled_evergreens,
        "upload_errors": upload_errors,
        "auto_replied_comments": replied_actions,
        "promoted_comment_ideas": promoted_ideas,
        "digest_summary": digest_summary,
    }


def run_full_autopilot_cycle(
    *,
    channel_filter: str = "",
    target_runway: int = 3,
    max_uploads_per_day: int = 3,
    min_long_runway: int = 1,
    auto_reply_comments: bool = True,
    max_replies_per_run: int = 8,
    enable_cdp_fallback: bool = True,
    cdp_url: str = "",
    dry_run: bool = False,
    skip_reconcile: bool = False,
    skip_ctr_refresh: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """
    End-to-End 1-Command Closed-Loop Studio Orchestrator (`full-cycle`):
      1. Reconciles live YouTube status (`reconcile-live`).
      2. Runs 2-Tier Autopilot (`run_full_api_autopilot`: OAuth API + Playwright CDP fallback + yt-dlp comment sync + idea promotion + replies).
      3. Runs 48-72h Post-Publish CTR Title A/B Refresh (`ctr_title_refresher.run_ctr_title_refresh_cycle`).
      4. Evaluates production replenishment / hot-topic fast-track queue (`decide-production`) and saves `data/autopilot_production_queue.json`.
      5. Syncs Notion/local studio snapshot (`sync_studio_status.py`) if available.
    """
    reconcile_res: dict[str, Any] = {"skipped": True}
    if not skip_reconcile:
        try:
            reconcile_res = reconcile_live_youtube_status(
                channel_id=channel_filter,
                apply_reset=not dry_run,
                include_standby=False,
            )
        except Exception as exc:
            reconcile_res = {"ok": False, "error": str(exc)}

    autopilot_res = run_full_api_autopilot(
        channel_filter=channel_filter,
        target_runway=target_runway,
        max_uploads_per_day=max_uploads_per_day,
        auto_reply_comments=auto_reply_comments,
        max_replies_per_run=max_replies_per_run,
        dry_run=dry_run,
        enable_cdp_fallback=enable_cdp_fallback,
        cdp_url=cdp_url,
        db_path=db_path,
    )

    ctr_refresh_res: dict[str, Any] = {"skipped": True}
    if not skip_ctr_refresh:
        try:
            from ctr_title_refresher import run_ctr_title_refresh_cycle

            ctr_refresh_res = run_ctr_title_refresh_cycle(
                channel_filter=channel_filter,
                enable_cdp_fallback=enable_cdp_fallback,
                cdp_url=cdp_url,
                dry_run=dry_run,
                db_path=db_path,
            )
        except Exception as exc:
            ctr_refresh_res = {"ok": False, "error": str(exc)}

    prod_decisions = decide_autonomous_production(
        channel_filter=channel_filter,
        min_long_runway=min_long_runway,
    )
    if db_path is None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        PRODUCTION_QUEUE_PATH.write_text(
            json.dumps(prod_decisions, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    sync_script = Path(r"D:\IAgent\ai-brain\scripts\sync_studio_status.py")
    sync_status = "skipped"
    if not dry_run and db_path is None and sync_script.is_file():
        try:
            proc = subprocess.run(
                [sys.executable, str(sync_script)],
                cwd=str(ROOT_DIR),
                capture_output=True,
                timeout=30,
                check=False,
            )
            sync_status = "ok" if proc.returncode == 0 else f"exit_{proc.returncode}"
        except Exception as exc:
            sync_status = f"error:{exc}"

    return {
        "ok": bool(autopilot_res.get("ok", True)),
        "ran_at": dt.datetime.now().isoformat(timespec="seconds"),
        "dry_run": dry_run,
        "reconcile": reconcile_res,
        "autopilot": autopilot_res,
        "ctr_refresh": {
            "skipped": bool(ctr_refresh_res.get("skipped", False)),
            "ok": bool(ctr_refresh_res.get("ok", True)),
            "videos_scanned": ctr_refresh_res.get("videos_scanned", 0),
            "rotated_count": ctr_refresh_res.get("rotated_count", 0),
            "reverted_count": ctr_refresh_res.get("reverted_count", 0),
            "awaiting_auth_count": ctr_refresh_res.get("awaiting_auth_count", 0),
            "rotated_videos": ctr_refresh_res.get("rotated_videos", []),
            "reverted_videos": ctr_refresh_res.get("reverted_videos", []),
            "awaiting_auth_videos": ctr_refresh_res.get("awaiting_auth_videos", []),
            "errors": ctr_refresh_res.get("errors", []),
        },
        "production_queue": {
            "decisions_count": prod_decisions.get("decisions_count", 0),
            "top_recommended_action": prod_decisions.get("top_recommended_action"),
            "queue_path": str(PRODUCTION_QUEUE_PATH),
        },
        "studio_sync": sync_status,
    }


def supervise_channel_safety(*, channel_id: str = "") -> dict[str, Any]:
    """
    Lightweight Supervisor Audit (`supervise`):
    Checks channel UC binding locks, duplicate MP4 fingerprints, SEO/language parameter errors,
    and current Scheduled Runway (`scheduled` vs `ready` vs `published`) without touching heavy files.
    """
    from youtube_publisher import (
        build_channels_overview,
        get_publish_db,
        get_recent_audit_logs,
        scan_all_episodes,
    )

    con = get_publish_db()
    try:
        overview = build_channels_overview(con)
        eps = scan_all_episodes(con, channel_filter=channel_id, only_with_mp4=True)
        recent_logs = get_recent_audit_logs(con, limit=12)
    finally:
        con.close()

    active_cids = {
        c["channel_id"]
        for c in overview
        if (not channel_id or c["channel_id"] == channel_id)
        and str((c.get("binding") or {}).get("operational_status") or "active") == "active"
    }

    issues: list[dict[str, str]] = []
    for e in eps:
        if e["channel_id"] not in active_cids:
            continue
        sg = e["safety_guard"]
        if sg["duplicate_mp4_of"]:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "DUPLICATE_MP4_FINGERPRINT",
                    "target": e["episode_key"],
                    "detail": f"Trùng file MP4 với: {', '.join(sg['duplicate_mp4_of'])}",
                }
            )
        if sg["channel_mismatch_reasons"]:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "WRONG_CHANNEL_FOLDER_OR_PAUSED",
                    "target": e["episode_key"],
                    "detail": "; ".join(sg["channel_mismatch_reasons"]),
                }
            )
        if sg["duplicate_title_of"] and not sg["already_uploaded"]:
            issues.append(
                {
                    "severity": "HIGH",
                    "type": "DUPLICATE_PUBLISHED_TITLE",
                    "target": e["episode_key"],
                    "detail": f"Trùng tiêu đề đã đăng: {', '.join(sg['duplicate_title_of'])}",
                }
            )
        for perr in (e.get("param_verification") or {}).get("errors") or []:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "LANGUAGE_OR_THUMBNAIL_ERROR",
                    "target": e["episode_key"],
                    "detail": perr,
                }
            )

    channels = [
        {
            "channel_id": c["channel_id"],
            "channel_name": c["channel_name"],
            "bound_yt_channel_id": (c.get("binding") or {}).get("bound_yt_channel_id") or "",
            "bound_yt_handle": (c.get("binding") or {}).get("bound_yt_handle") or "",
            "is_uc_locked": bool((c.get("binding") or {}).get("is_uc_locked")),
            "counts": c.get("counts") or {},
        }
        for c in overview
        if c["channel_id"] in active_cids
    ]
    return {
        "ok": len(issues) == 0,
        "checked_at": dt.datetime.now().isoformat(timespec="seconds"),
        "issues_count": len(issues),
        "issues": issues,
        "channels": channels,
        "recent_audit_logs": recent_logs[:6],
    }


def _find_ytdlp_exe() -> str:
    venv_exe = Path(sys.executable).resolve().parent / ("yt-dlp.exe" if os.name == "nt" else "yt-dlp")
    if venv_exe.is_file():
        return str(venv_exe)
    found = shutil.which("yt-dlp")
    return found or "yt-dlp"


def _probe_youtube_video_live(video_id: str, *, ytdlp_exe: str, timeout_sec: int = 12) -> dict[str, Any]:
    """Probe a single YouTube video ID via yt-dlp to distinguish public, private/scheduled, vs deleted."""
    vid = str(video_id or "").strip()
    if not vid:
        return {"video_id": vid, "live_state": "missing_id", "detail": "empty video_id"}
    cmd = [
        ytdlp_exe,
        "--skip-download",
        "--no-playlist",
        "--no-warnings",
        "--print",
        "%(availability)s",
        f"https://www.youtube.com/watch?v={vid}",
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
    except subprocess.TimeoutExpired:
        return {"video_id": vid, "live_state": "probe_error", "detail": f"timeout>{timeout_sec}s"}
    except Exception as exc:
        return {"video_id": vid, "live_state": "probe_error", "detail": str(exc)[:180]}

    out_line = (proc.stdout or "").strip().splitlines()
    err_lines = [ln.strip() for ln in (proc.stderr or "").splitlines() if ln.strip()]
    err_msg = err_lines[-1] if err_lines else ""

    if proc.returncode == 0:
        avail = out_line[-1].strip() if out_line else "public"
        return {"video_id": vid, "live_state": "live_public", "detail": avail}

    low = err_msg.lower()
    if "private video" in low or "premieres in" in low or "members-only" in low:
        return {"video_id": vid, "live_state": "private_or_scheduled", "detail": err_msg[:180]}
    if (
        "removed by the uploader" in low
        or "removed for violating" in low
        or "has been removed" in low
        or "account associated with this video has been terminated" in low
        or "rejected by youtube" in low
        or "video unavailable" in low
        or "is no longer available" in low
        or "isn't available anymore" in low
    ):
        return {"video_id": vid, "live_state": "removed_or_deleted", "detail": err_msg[:180]}
    return {"video_id": vid, "live_state": "probe_error", "detail": err_msg[:180] or f"rc={proc.returncode}"}


def reconcile_live_youtube_status(
    *,
    channel_id: str = "",
    apply_reset: bool = False,
    include_standby: bool = False,
    max_workers: int = 4,
    timeout_sec: int = 12,
) -> dict[str, Any]:
    """
    Reconcile local `publish_hub.db` (and `data/<channel_id>.db`) against live YouTube via `yt-dlp`.
    - Detects videos deleted in YouTube Studio (`removed_or_deleted`) while local DB still marks them `scheduled`/`published`.
    - Detects `scheduled` rows that have already gone `live_public` on YouTube.
    - When `apply_reset=True`, resets deleted rows back to `ready` (`draft_ready` in channel DB) and promotes
      already-public scheduled rows to `published`, writing audit entries in `publish_audit_log`.
    """
    from concurrent.futures import ThreadPoolExecutor

    from youtube_publisher import build_channels_overview, get_publish_db, log_audit_event

    con = get_publish_db()
    try:
        overview = build_channels_overview(con)
        allowed_cids = {
            c["channel_id"]
            for c in overview
            if (not channel_id or c["channel_id"] == channel_id)
            and (include_standby or str((c.get("binding") or {}).get("operational_status") or "active") == "active")
        }
        rows = con.execute(
            """
            SELECT episode_key, channel_id, episode_slug, stream_type, publish_status,
                   scheduled_publish_at, youtube_video_id, youtube_url
            FROM episode_publications
            WHERE publish_status IN ('scheduled', 'published')
              AND COALESCE(youtube_video_id, '') != ''
            ORDER BY channel_id, episode_slug, stream_type
            """
        ).fetchall()
        targets = [dict(r) for r in rows if r["channel_id"] in allowed_cids]
    finally:
        con.close()

    ytdlp_exe = _find_ytdlp_exe()
    results: list[dict[str, Any]] = []
    if targets:
        with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(targets)))) as pool:
            futs = [
                (t, pool.submit(_probe_youtube_video_live, t["youtube_video_id"], ytdlp_exe=ytdlp_exe, timeout_sec=timeout_sec))
                for t in targets
            ]
            for t, fut in futs:
                probe = fut.result()
                results.append(
                    {
                        "episode_key": t["episode_key"],
                        "channel_id": t["channel_id"],
                        "episode_slug": t["episode_slug"],
                        "stream_type": t["stream_type"],
                        "db_status": t["publish_status"],
                        "scheduled_publish_at": t["scheduled_publish_at"],
                        "youtube_video_id": t["youtube_video_id"],
                        "live_state": probe["live_state"],
                        "detail": probe["detail"],
                        "action_taken": "none",
                    }
                )

    removed_items = [r for r in results if r["live_state"] == "removed_or_deleted"]
    promoted_items = [r for r in results if r["live_state"] == "live_public" and r["db_status"] == "scheduled"]
    probe_errors = [r for r in results if r["live_state"] == "probe_error"]

    reset_count = 0
    promoted_count = 0
    if apply_reset and (removed_items or promoted_items):
        now_iso = dt.datetime.now().isoformat(timespec="seconds")
        con = get_publish_db()
        try:
            for item in removed_items:
                vid = item["youtube_video_id"]
                cid = item["channel_id"]
                ep_key = item["episode_key"]
                slug = item["episode_slug"]
                stream = item["stream_type"]
                note_msg = f"Auto-reset ({now_iso}): YouTube video {vid} removed by uploader"
                from episode_registry import EpisodeRegistry

                EpisodeRegistry(data_dir=DATA_DIR).reset_episode_publication(
                    con,
                    channel_id=cid,
                    episode_key=ep_key,
                    episode_slug=slug,
                    stream_type=stream,
                    youtube_video_id=vid,
                    db_status=str(item.get("db_status") or ""),
                    detail=str(item.get("detail") or ""),
                    note_msg=note_msg,
                    now_iso=now_iso,
                    audit_fn=log_audit_event,
                )
                item["action_taken"] = "reset_to_ready"
                reset_count += 1

            for item in promoted_items:
                ep_key = item["episode_key"]
                cid = item["channel_id"]
                vid = item["youtube_video_id"]
                con.execute(
                    """
                    UPDATE episode_publications
                    SET publish_status = 'published',
                        updated_at = ?
                    WHERE episode_key = ?
                    """,
                    (now_iso, ep_key),
                )
                log_audit_event(
                    con,
                    "LIVE_RECONCILE_PROMOTED_PUBLIC",
                    f"Promoted {ep_key} from scheduled -> published (confirmed live_public on YouTube {vid})",
                    channel_id=cid,
                    episode_key=ep_key,
                )
                item["action_taken"] = "promoted_to_published"
                promoted_count += 1

            con.commit()
        finally:
            con.close()

    return {
        "ok": len(probe_errors) == 0,
        "checked_at": dt.datetime.now().isoformat(timespec="seconds"),
        "channel_filter": channel_id or "all_active",
        "apply_reset": apply_reset,
        "probed_count": len(results),
        "live_public_count": sum(1 for r in results if r["live_state"] == "live_public"),
        "private_or_scheduled_count": sum(1 for r in results if r["live_state"] == "private_or_scheduled"),
        "removed_or_deleted_count": len(removed_items),
        "stale_scheduled_now_public_count": len(promoted_items),
        "probe_error_count": len(probe_errors),
        "reset_count": reset_count,
        "promoted_count": promoted_count,
        "removed_items": removed_items,
        "promoted_items": promoted_items,
        "probe_errors": probe_errors,
        "items": results,
    }


def quick_counts_for_hook() -> dict[str, Any]:
    """Ultra-fast (<0.2s) local snapshot of Scheduled Runway + Ready Queue + Comments for `SessionStart`."""
    ready_count = 0
    scheduled_count = 0
    published_count = 0
    needs_reply_count = 0
    live_channel_runway: list[str] = []

    if DEFAULT_PUBLISH_DB.is_file():
        try:
            con = sqlite3.connect(str(DEFAULT_PUBLISH_DB), timeout=2.0)
            con.row_factory = sqlite3.Row
            try:
                row = con.execute(
                    "SELECT COUNT(*) AS cnt FROM viewer_comments WHERE reply_status = 'needs_reply' AND intent_category != 'spam_or_toxic'"
                ).fetchone()
                if row:
                    needs_reply_count = int(row["cnt"] or 0)
            except sqlite3.OperationalError:
                pass
            try:
                for st_row in con.execute(
                    "SELECT publish_status, COUNT(*) AS cnt FROM episode_publications GROUP BY publish_status"
                ).fetchall():
                    pst = str(st_row["publish_status"] or "")
                    cnt = int(st_row["cnt"] or 0)
                    if pst == "scheduled":
                        scheduled_count += cnt
                    elif pst == "published":
                        published_count += cnt
            except sqlite3.OperationalError:
                pass
            con.close()
        except Exception:
            pass

    if DIGEST_JSON_PATH.is_file():
        try:
            cached = json.loads(DIGEST_JSON_PATH.read_text(encoding="utf-8"))
            ready_count = int((cached.get("summary") or {}).get("total_ready_videos") or 0)
            for ch in cached.get("channels") or []:
                c_ready = int(ch.get("ready_long_count") or 0) + int(ch.get("ready_short_count") or 0)
                c_sched = int(ch.get("scheduled_count") or 0)
                if str(ch.get("bound_yt_channel_id") or "").startswith("UC") or c_ready > 0:
                    slots = ch.get("recommended_batch_schedule") or []
                    next_t = f" → mốc kế: {slots[0]['scheduled_display_vn']}" if slots else ""
                    live_channel_runway.append(
                        f"`{ch['channel_id']}` (hẹn chờ: {c_sched}, sẵn MP4: {c_ready}{next_t})"
                    )
        except Exception:
            pass

    return {
        "ready_videos": ready_count,
        "scheduled_videos": scheduled_count,
        "published_videos": published_count,
        "needs_reply_comments": needs_reply_count,
        "channel_runway": live_channel_runway[:4],
        "has_digest_md": DIGEST_MD_PATH.is_file(),
    }


def _normalize_hook_workspace_path(raw: str) -> str:
    txt = str(raw or "").strip()
    if not txt:
        return ""
    if txt.lower().startswith("file://"):
        txt = unquote(txt[7:])
        if len(txt) >= 3 and txt[0] == "/" and txt[2] == ":":
            txt = txt[1:]
    try:
        return os.path.normcase(os.path.abspath(txt)).rstrip("\\/")
    except Exception:
        return os.path.normcase(txt).rstrip("\\/")


def _is_pipeline_workspace_payload(payload: dict[str, Any], root_dir: Path = ROOT_DIR) -> bool:
    """Return True if hook payload targets `root_dir` (or carries no workspace metadata, e.g. CLI/tests)."""
    raw_candidates: list[str] = []
    for key in ("workspacePaths", "workspace_paths", "workspaceUris"):
        val = payload.get(key)
        if isinstance(val, list):
            raw_candidates.extend(str(x) for x in val if str(x or "").strip())
    cwd_val = payload.get("cwd")
    if isinstance(cwd_val, str) and cwd_val.strip():
        raw_candidates.append(cwd_val)

    if not raw_candidates:
        return True

    root_norm = os.path.normcase(os.path.abspath(str(root_dir))).rstrip("\\/")
    for raw in raw_candidates:
        cand = _normalize_hook_workspace_path(raw)
        if not cand:
            continue
        if cand == root_norm or cand.startswith(root_norm + os.sep):
            return True
    return False


def run_hook_session_start(*, cooldown_hours: float = 4.0, force: bool = False) -> int:
    """Antigravity `SessionStart` hook tailored for irregular operator hours & `Scheduled` publishing."""
    try:
        raw_in = sys.stdin.read()
        payload = json.loads(raw_in) if raw_in.strip() else {}
        if not isinstance(payload, dict):
            payload = {}
    except Exception:
        payload = {}

    if not _is_pipeline_workspace_payload(payload):
        print("{}")
        return 0

    last_input = str(payload.get("lastUserInput") or "")
    if "engagement_copilot.py" in last_input:
        print("{}")
        return 0

    now_ts = int(time.time())
    state = _load_reminder_state()
    last_ts = int(state.get("last_reminded_ts") or 0)
    cooldown_sec = max(60, int(round(cooldown_hours * 3600)))

    snap = quick_counts_for_hook()
    if snap["ready_videos"] == 0 and snap["needs_reply_comments"] == 0:
        print("{}")
        return 0

    show_banner = force or last_ts == 0 or (now_ts - last_ts) >= cooldown_sec
    if show_banner:
        state["last_reminded_ts"] = now_ts
        state["last_hook_conversation_id"] = str(payload.get("conversationId") or "")
        state["last_hook_iso"] = dt.datetime.now().isoformat(timespec="seconds")
        _save_reminder_state(state)

    runway_str = " · ".join(snap["channel_runway"][:3]) if snap["channel_runway"] else f"{snap['ready_videos']} MP4 sẵn sàng"

    # Always inject lightweight capability knowledge so ANY session defaults to Zero-Touch Autopilot;
    # only display visible `user_markdown` reminder banner once every `cooldown_hours`!
    sys_msg = (
        f"[STUDIO_ZERO_TOUCH_AUTOPILOT] CHẾ ĐỘ MẶC ĐỊNH ZERO-TOUCH AUTOPILOT (0 THAO TÁC TAY): "
        f"Hệ thống đã tự động khép kín từ nghiên cứu thị trường -> kịch bản -> dựng MP4 -> upload hẹn giờ vàng (`Scheduled`) -> đọc & trả lời bình luận -> rút đề tài từ phản hồi khán giả. "
        f"Trạng thái hiện tại: {snap['scheduled_videos']} video đang hẹn giờ chờ phát, {snap['ready_videos']} video sẵn MP4 chờ xếp lịch ({runway_str}), "
        f"{snap['needs_reply_comments']} bình luận cần trả lời. Bản nháp chi tiết tại `{DIGEST_MD_PATH}`. "
        f"KHI NGƯỜI DÙNG YÊU CẦU vận hành kênh, đăng/lên lịch video, xử lý bình luận hoặc làm tập mới: "
        f"(1) TỰ ĐỘNG chạy `D:\\social-video-pipeline\\.venv\\Scripts\\python.exe D:\\social-video-pipeline\\src\\studio_pipeline.py autopilot` "
        f"(hoặc `engagement_copilot.py full-cycle`) để đối soát live, đẩy lịch phát & trả lời bình luận (kênh có OAuth tự chạy API; kênh chưa có OAuth hoặc hết quota tự động chạy Playwright CDP qua `src\\studio_cdp_uploader.py`). "
        f"(2) Khi cần sản xuất tập mới, chạy thẳng luồng khép kín `run_workflow` với `workflow.py` (`privacy='scheduled'`), KHÔNG dừng hỏi duyệt từng bước trừ khi người dùng chủ động yêu cầu xem nháp hoặc cổng QA trượt sau 2 vòng tự vá. "
        f"(3) Chỉ hướng dẫn chạy 1 lần `tools\\login_studio_browser.cmd` hoặc `tools\\connect_youtube_oauth.cmd` nếu kênh mới chưa đăng nhập lần nào ở cả 2 luồng."
    )

    step_obj: dict[str, Any] = {"systemMessage": sys_msg}
    if show_banner:
        step_obj["metadata"] = {
            "user_markdown": (
                f"> **Zero-Touch Autopilot (`Scheduled`):** "
                f"Đang hẹn chờ: **`{snap['scheduled_videos']}`** · Sẵn MP4 chờ xếp lịch: **`{snap['ready_videos']}`** ({runway_str}) · "
                f"Bình luận chờ xử lý: **`{snap['needs_reply_comments']}`**. "
                f"Chỉ cần gõ **`chạy autopilot`** (hoặc chạy `tools\\run_full_autopilot.cmd`) để tự động đẩy lịch qua API / Playwright CDP và xử lý bình luận."
            )
        }

    print(json.dumps({"injectSteps": [{"systemMessage": step_obj}]}, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Batch-Schedule Planner, Engagement & Browser Autofill Co-Pilot")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run-cycle", help="Sync comments, compute Scheduled slots, and prepare Community Posts & Polls")
    p_run.add_argument("--channel", default="")
    p_run.add_argument("--include-standby", action="store_true")
    p_run.add_argument("--sync-comments", action="store_true")
    p_run.add_argument("--reconcile-live", action="store_true", help="Probe live YouTube via yt-dlp & reset deleted videos before computing runway")
    p_run.add_argument("--max-comments", type=int, default=30)
    p_run.add_argument("--write-report", action="store_true", default=True)
    p_run.add_argument("--no-mark-reminded", action="store_true")
    p_run.add_argument("--json", action="store_true")

    p_op = sub.add_parser("open-studio", help="Start Publish Hub, pre-pin episode + Scheduled time, copy MP4 path & open Chrome Studio")
    p_op.add_argument("--channel", required=True, help="Channel ID (e.g. goc_nhin_vu, hokai_keizai_jp, rozsadny_portfel_pl)")
    p_op.add_argument("--episode", default="", help="Optional specific episode_slug (defaults to next ready episode)")
    p_op.add_argument("--stream", choices=["", "long", "short"], default="")
    p_op.add_argument("--page", choices=["upload", "posts", "comments", "hub"], default="upload")
    p_op.add_argument("--no-open", action="store_true", help="Prepare Hub, pin episode & copy clipboard without spawning browser window")
    p_op.add_argument("--json", action="store_true")

    p_sv = sub.add_parser("supervise", help="Supervisor safety check across channel UC locks, duplicates & scheduled runway")
    p_sv.add_argument("--channel", default="")
    p_sv.add_argument("--strict-exit", action="store_true")
    p_sv.add_argument("--json", action="store_true")

    p_rc = sub.add_parser("reconcile-live", help="Probe YouTube via yt-dlp to detect deleted videos & stale scheduled rows")
    p_rc.add_argument("--channel", default="")
    p_rc.add_argument("--apply", action="store_true", help="Reset deleted videos back to ready/draft_ready & promote live scheduled rows to published")
    p_rc.add_argument("--include-standby", action="store_true")
    p_rc.add_argument("--json", action="store_true")

    p_im = sub.add_parser("import-oauth-secret", help="Auto-detect and install Google OAuth client_secret JSON into config/")
    p_im.add_argument("--from-path", default="", help="Optional path to downloaded client_secret_*.json or folder")

    p_ap = sub.add_parser("autopilot", help="2-Tier Smart Autopilot: YouTube API + Playwright CDP Fallback + Comment Sync/Reply")
    p_ap.add_argument("--channel", default="")
    p_ap.add_argument("--target-runway", type=int, default=3, help="Keep N scheduled videos queued per channel (default: 3)")
    p_ap.add_argument("--max-uploads-per-day", type=int, default=3, help="Daily API upload cap under 10k Google quota (default: 3)")
    p_ap.add_argument("--no-auto-reply", action="store_true")
    p_ap.add_argument("--max-replies", type=int, default=8)
    p_ap.add_argument("--no-cdp-fallback", action="store_true", help="Disable Playwright CDP fallback for non-OAuth or quota-exhausted channels")
    p_ap.add_argument("--cdp-url", default="", help="Optional running Chrome/Brave remote debugging URL")
    p_ap.add_argument("--dry-run", action="store_true")

    p_fc = sub.add_parser("full-cycle", help="1-Command Closed-Loop: reconcile-live -> 2-Tier autopilot -> 48-72h CTR refresh -> decide-production -> sync")
    p_fc.add_argument("--channel", default="")
    p_fc.add_argument("--target-runway", type=int, default=3)
    p_fc.add_argument("--max-uploads-per-day", type=int, default=3)
    p_fc.add_argument("--min-long-runway", type=int, default=1)
    p_fc.add_argument("--no-auto-reply", action="store_true")
    p_fc.add_argument("--max-replies", type=int, default=8)
    p_fc.add_argument("--no-cdp-fallback", action="store_true")
    p_fc.add_argument("--cdp-url", default="")
    p_fc.add_argument("--skip-reconcile", action="store_true")
    p_fc.add_argument("--skip-ctr-refresh", action="store_true")
    p_fc.add_argument("--dry-run", action="store_true")
    p_fc.add_argument("--json", action="store_true")

    p_ctr = sub.add_parser("ctr-refresh", help="48-72h Post-Publish CTR & Packaging A/B Title Rotation (API + CDP)")
    p_ctr.add_argument("--channel", default="")
    p_ctr.add_argument("--min-age-hours", type=float, default=48.0)
    p_ctr.add_argument("--max-age-hours", type=float, default=336.0)
    p_ctr.add_argument("--cooldown-hours", type=float, default=72.0)
    p_ctr.add_argument("--min-impressions", type=int, default=250)
    p_ctr.add_argument("--target-ctr", type=float, default=3.8)
    p_ctr.add_argument("--min-avg-view-pct", type=float, default=28.0)
    p_ctr.add_argument("--max-rotations", type=int, default=2)
    p_ctr.add_argument("--max-updates", type=int, default=4)
    p_ctr.add_argument("--no-velocity-fallback", action="store_true")
    p_ctr.add_argument("--no-auto-revert", action="store_true")
    p_ctr.add_argument("--no-cdp-fallback", action="store_true")
    p_ctr.add_argument("--probe-studio-cdp", action="store_true")
    p_ctr.add_argument("--cdp-url", default="")
    p_ctr.add_argument("--dry-run", action="store_true")
    p_ctr.add_argument("--json", action="store_true")

    p_dp = sub.add_parser("decide-production", help="Detect depleted inventory or breakout hot topics that need autonomous scripting & fast-track")
    p_dp.add_argument("--channel", default="")
    p_dp.add_argument("--min-long-runway", type=int, default=1)
    p_dp.add_argument("--hot-outlier", type=float, default=8.0)
    p_dp.add_argument("--hot-score", type=float, default=82.0)

    p_ft = sub.add_parser("mark-fast-track", help="Flag a hot episode to jump ahead of evergreen videos & preempt YouTube schedule")
    p_ft.add_argument("--channel", required=True)
    p_ft.add_argument("--episode", required=True)
    p_ft.add_argument("--stream", choices=["long", "short"], default="long")
    p_ft.add_argument("--reason", default="Chủ đề nóng cần ưu tiên đăng trước hàng chờ")
    p_ft.add_argument("--clear", action="store_true")

    p_hk = sub.add_parser("hook-session-start", help="Fast SessionStart hook handler with cooldown")
    p_hk.add_argument("--cooldown-hours", type=float, default=4.0)
    p_hk.add_argument("--force", action="store_true")

    p_rs = sub.add_parser("reset-cooldown", help="Reset the 4-hour SessionStart reminder cooldown")

    p_ex = sub.add_parser("set-excluded", help="Temporarily exclude specific channels from autopilot & reminders")
    p_ex.add_argument("--channels", nargs="*", default=[], help="Channel IDs to exclude (pass empty to clear)")
    return p


def main() -> int:
    _configure_utf8_stdio()
    args = build_parser().parse_args()

    if args.cmd == "run-cycle":
        if getattr(args, "reconcile_live", False):
            reconcile_live_youtube_status(
                channel_id=args.channel,
                apply_reset=True,
                include_standby=args.include_standby,
            )
        digest = run_engagement_cycle(
            channel_filter=args.channel,
            only_active=not args.include_standby,
            sync_comments=args.sync_comments,
            max_comments=args.max_comments,
            write_report=args.write_report,
            mark_reminded=not args.no_mark_reminded,
        )
        if args.json:
            print(json.dumps(digest, ensure_ascii=False, indent=2))
        else:
            s = digest["summary"]
            print(
                f"[OK] Đã tính xong Lịch Hẹn Giờ Chờ Phát ({digest['generated_at']}): "
                f"{s['active_channels_scanned']} kênh active | "
                f"Đang hẹn giờ: {s['total_scheduled_videos']} | "
                f"Sẵn MP4 chờ lên lịch: {s['total_ready_videos']} | "
                f"Bình luận cần trả lời: {s['comments_needing_reply']}.\n"
                f" -> Bảng lịch chi tiết: {DIGEST_MD_PATH}"
            )
        return 0

    if args.cmd == "open-studio":
        res = launch_studio_assisted_publish(
            channel_id=args.channel,
            episode_slug=args.episode,
            stream_type=args.stream,
            target_page=args.page,
            open_browser=not args.no_open,
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(
                f"[OK] Đã ghim tập `{res['episode_slug']}` ({res['stream_type']}) cho kênh `{res['channel_name']}`!\n"
                f"  - Tiêu đề: {res['selected_title']}\n"
                f"  - Mốc Hẹn Giờ Chờ Phát (Scheduled): {res['recommended_schedule_display']} ({res['market_tz_note']})\n"
                f"  - Clipboard đã chép sẵn: {res['mp4_path']} (Chỉ cần Ctrl+V -> Enter vào ô Chọn tệp!)\n"
                f"  - Trình duyệt ({res['browser_used']}): {res['opened_url']}"
            )
        return 0

    if args.cmd == "supervise":
        rep = supervise_channel_safety(channel_id=args.channel)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        return 1 if (args.strict_exit and not rep["ok"]) else 0

    if args.cmd == "reconcile-live":
        rep = reconcile_live_youtube_status(
            channel_id=args.channel,
            apply_reset=args.apply,
            include_standby=args.include_standby,
        )
        if args.json:
            print(json.dumps(rep, ensure_ascii=False, indent=2))
        else:
            print(
                f"[RECONCILE-LIVE] channel={rep['channel_filter']} | probed={rep['probed_count']} | "
                f"public={rep['live_public_count']} | private/scheduled={rep['private_or_scheduled_count']} | "
                f"removed={rep['removed_or_deleted_count']} (reset={rep['reset_count']}) | "
                f"scheduled->public={rep['stale_scheduled_now_public_count']} (promoted={rep['promoted_count']}) | "
                f"errors={rep['probe_error_count']}"
            )
            for it in rep["removed_items"]:
                print(f"  - [REMOVED] {it['episode_key']} ({it['youtube_video_id']}) -> {it['action_taken']} | {it['detail']}")
            for it in rep["promoted_items"]:
                print(f"  - [PUBLIC]  {it['episode_key']} ({it['youtube_video_id']}) -> {it['action_taken']}")
        return 0 if rep["ok"] else 1

    if args.cmd == "import-oauth-secret":
        res = import_oauth_client_secret(from_path=args.from_path)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "autopilot":
        res = run_full_api_autopilot(
            channel_filter=args.channel,
            target_runway=args.target_runway,
            max_uploads_per_day=args.max_uploads_per_day,
            auto_reply_comments=not args.no_auto_reply,
            max_replies_per_run=args.max_replies,
            dry_run=args.dry_run,
            enable_cdp_fallback=not args.no_cdp_fallback,
            cdp_url=args.cdp_url,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "full-cycle":
        res = run_full_autopilot_cycle(
            channel_filter=args.channel,
            target_runway=args.target_runway,
            max_uploads_per_day=args.max_uploads_per_day,
            min_long_runway=args.min_long_runway,
            auto_reply_comments=not args.no_auto_reply,
            max_replies_per_run=args.max_replies,
            enable_cdp_fallback=not args.no_cdp_fallback,
            cdp_url=args.cdp_url,
            dry_run=args.dry_run,
            skip_reconcile=args.skip_reconcile,
            skip_ctr_refresh=args.skip_ctr_refresh,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "ctr-refresh":
        from ctr_title_refresher import run_ctr_title_refresh_cycle

        res = run_ctr_title_refresh_cycle(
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
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1

    if args.cmd == "decide-production":
        res = decide_autonomous_production(
            channel_filter=args.channel,
            min_long_runway=args.min_long_runway,
            hot_outlier_threshold=args.hot_outlier,
            hot_score_threshold=args.hot_score,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "mark-fast-track":
        res = mark_episode_fast_track(
            channel_id=args.channel,
            episode_slug=args.episode,
            stream_type=args.stream,
            reason=args.reason,
            clear=args.clear,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "hook-session-start":
        return run_hook_session_start(cooldown_hours=args.cooldown_hours, force=args.force)

    if args.cmd == "reset-cooldown":
        st = _load_reminder_state()
        st["last_reminded_ts"] = 0
        _save_reminder_state(st)
        print(f"[OK] Đã đặt lại bộ đếm giãn cách tại {REMINDER_STATE_PATH} — phiên mở Agent kế tiếp sẽ hiện thẻ nhắc ngay.")
        return 0

    if args.cmd == "set-excluded":
        st = _load_reminder_state()
        excl = sorted({str(c).strip() for c in (args.channels or []) if str(c).strip()})
        st["excluded_channels"] = excl
        _save_reminder_state(st)
        print(json.dumps({"ok": True, "excluded_channels": excl}, ensure_ascii=False))
        return 0

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        if len(sys.argv) > 1 and sys.argv[1] == "hook-session-start":
            print("{}")
            raise SystemExit(0)
        raise exc
