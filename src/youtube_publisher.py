#!/usr/bin/env python3
"""
YouTube Official Publisher, Multi-Channel Safety Registry & Chrome Extension Bridge (`youtube_publisher.py`)

Provides 100% first-party publishing, channel/video lifecycle management, and hard technical
guardrails against DUPLICATE uploads and WRONG-CHANNEL uploads across `D:\\social-video-pipeline`:

1. Channel Identity Binding & Operational Status (`channel_bindings` table):
   - Tracks each channel's operational state (`active`, `warming_up`, `paused`, `standby`),
     Chrome Profile label, notes, and locks its real YouTube `UC...` Channel ID (`UNIQUE` across all
     channels so two studio channels can NEVER map to the same YouTube account).
2. Video Ownership & Lifecycle Registry (`episode_publications` + fast `mp4_fingerprint` cache):
   - Maps every video stream (`long_16x9` / `short_9x16`) to its exact owner `channel_id`,
     tracks lifecycle (`building`, `ready`, `uploading`, `uploaded_private`, `uploaded_unlisted`,
     `scheduled`, `published`, `failed`), and syncs bidirectionally with `channel_manager.py`.
3. Hard Anti-Duplicate & Anti-Wrong-Channel Guards:
   - Blocks re-uploading an episode already in `uploaded_*` / `scheduled` / `published` (unless `--allow-reupload`).
   - Computes fast binary MP4 fingerprints (`size + sha256(head + mid + tail)`) to block identical
     MP4 files from ever being uploaded twice—even if renamed or moved to another channel!
   - Enforces unique `youtube_video_id` across the entire database.
   - Verifies live OAuth YouTube Channel `UC...` ID against `channel_bindings` before every API upload,
     and exposes real-time channel binding metadata to the Chrome Extension so `studio.youtube.com`
     autofill locks out immediately if the wrong YouTube channel tab is open.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import hmac
import html as html_lib
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from rich.console import Console
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_hub import _is_final_mp4  # noqa: E402
from channel_manager import get_conn as get_channel_db_conn, mark_run_published  # noqa: E402
from comment_hub import (  # noqa: E402
    ensure_comment_schema,
    post_comment_reply_oauth,
    promote_comment_to_channel_idea,
    query_viewer_comments,
    summarize_audience_insights,
    sync_video_comments_oauth,
    sync_video_comments_ytdlp,
    translate_text_Between_langs,
    upsert_viewer_comments,
    validate_outgoing_reply_safety,
)
from language_asset_guard import (  # noqa: E402
    extract_bilingual_vi_guide,
    read_image_dimensions,
    run_prepublish_parameter_verification,
)
from project_isolation import resolve_effective_ai_disclosure  # noqa: E402
from publish_review_queue import (  # noqa: E402
    ApprovalRequiredError,
    assert_upload_approved,
    build_review_queue,
    channel_requires_approval,
    get_global_approval_setting,
    get_review_state,
    get_stream_schedule,
    next_configured_slot_vn,
    record_review_decision,
    set_global_approval_setting,
    write_review_sheet,
)
from youtube_metadata import (  # noqa: E402
    _default_schedule_recommendation,
    audit_youtube_metadata,
    compute_youtube_tags_budget,
    extract_youtube_studio_elements,
    extract_youtube_tags,
    format_timestamp_mmss,
    format_youtube_tags_csv,
    resolve_youtube_category_spec,
)

CONFIG_CHANNELS_DIR = ROOT_DIR / "config" / "channels"
RUNS_DIR = ROOT_DIR / "runs"
CHANNELS_HUB_DIR = ROOT_DIR / "channels"
DEFAULT_PUBLISH_DB = ROOT_DIR / "data" / "publish_hub.db"
UPLOAD_TOKENS_DIR = ROOT_DIR / "data" / "oauth_upload_tokens"
DEFAULT_CLIENT_SECRETS = ROOT_DIR / "config" / "youtube_oauth_client_secret.json"

UPLOAD_SCOPES = (
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.force-ssl",
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
YT_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YT_PLAYLIST_ITEMS_URL = "https://www.googleapis.com/youtube/v3/playlistItems"
YT_VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
YT_UPLOAD_VIDEOS_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YT_UPLOAD_THUMBNAILS_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
YT_UPLOAD_CAPTIONS_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
YT_UPLOAD_WATERMARKS_URL = "https://www.googleapis.com/upload/youtube/v3/watermarks/set"

CHUNK_SIZE_BYTES = 8 * 1024 * 1024  # 8 MB
FINGERPRINT_SAMPLE_BYTES = 2 * 1024 * 1024  # 2 MB x 3 slices (head/mid/tail)
SHORT_THUMB_PROCESSING_TIMEOUT_S = 180.0
SHORT_THUMB_PROCESSING_POLL_S = 5.0

VALID_PUBLISH_STATUSES = frozenset(
    {
        "building",
        "ready",
        "uploading",
        "uploaded_private",
        "uploaded_unlisted",
        "scheduled",
        "published",
        "failed",
    }
)

LOCKED_UPLOADED_STATUSES = frozenset(
    {"uploaded_private", "uploaded_unlisted", "scheduled", "published"}
)

VALID_CHANNEL_OPERATIONAL_STATUSES = frozenset(
    {"active", "warming_up", "paused", "standby"}
)

ARCHETYPE_DEFAULT_CATEGORY_ID: dict[str, str] = {
    "editorial_commentary": "25",
    "map_motion_doc": "27",
    "explainer_motion_2d": "28",
    "illustrated_storytelling": "27",
    "documentary_broll": "27",
    "audio_first_ambient": "27",
}

THUMB_EXCLUDE_TOKENS = ("thumb_bg", "bg_thumb", "feed_preview", "squint", "contact_sheet", "verify_sheet")
IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp"})

console = Console()

_UPLOAD_JOBS_LOCK = threading.Lock()
_UPLOAD_JOBS: dict[str, dict[str, Any]] = {}
_OAUTH_PENDING_STATES: dict[str, dict[str, Any]] = {}
_BATCH_UPLOAD_JOBS: dict[str, dict[str, Any]] = {}


class DuplicateUploadError(RuntimeError):
    """Raised when attempting to upload an already-published video or duplicate MP4/Video ID."""


class WrongChannelError(RuntimeError):
    """Raised when channel ownership or YouTube UC... identity does not match the video's channel."""


class ChannelFeatureVerificationRequiredError(RuntimeError):
    """Raised when a channel lacks YouTube Intermediate features (phone verification) for >15-min uploads."""


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# SQLite Publish Hub Schema, Channel Bindings, Fingerprint Cache & Audit Log
# ---------------------------------------------------------------------------


def ensure_publish_schema(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS channel_bindings (
            channel_id TEXT PRIMARY KEY,
            operational_status TEXT NOT NULL DEFAULT 'active',
            bound_yt_channel_id TEXT DEFAULT '',
            bound_yt_handle TEXT DEFAULT '',
            bound_yt_title TEXT DEFAULT '',
            chrome_profile_label TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS episode_publications (
            episode_key TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL,
            episode_slug TEXT NOT NULL,
            stream_type TEXT NOT NULL,
            publish_status TEXT NOT NULL DEFAULT 'ready',
            selected_title_index INTEGER NOT NULL DEFAULT 0,
            selected_thumb_name TEXT DEFAULT '',
            privacy_mode TEXT NOT NULL DEFAULT 'scheduled',
            scheduled_publish_at TEXT DEFAULT '',
            category_id TEXT DEFAULT '',
            contains_synthetic_media INTEGER NOT NULL DEFAULT 0,
            youtube_video_id TEXT DEFAULT '',
            youtube_url TEXT DEFAULT '',
            studio_url TEXT DEFAULT '',
            uploaded_yt_channel_id TEXT DEFAULT '',
            mp4_fingerprint TEXT DEFAULT '',
            checklist_json TEXT DEFAULT '{}',
            notes TEXT DEFAULT '',
            last_error TEXT DEFAULT '',
            uploaded_at TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        )
        """
    )
    # Safe forward migration for existing DBs created before `uploaded_yt_channel_id` / `mp4_fingerprint`
    existing_cols = {
        r[1] for r in con.execute("PRAGMA table_info(episode_publications)").fetchall()
    }
    if "uploaded_yt_channel_id" not in existing_cols:
        con.execute("ALTER TABLE episode_publications ADD COLUMN uploaded_yt_channel_id TEXT DEFAULT ''")
    if "mp4_fingerprint" not in existing_cols:
        con.execute("ALTER TABLE episode_publications ADD COLUMN mp4_fingerprint TEXT DEFAULT ''")

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS mp4_fingerprint_cache (
            file_path TEXT PRIMARY KEY,
            file_size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            fingerprint TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS publish_audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            event_type TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            episode_key TEXT DEFAULT '',
            detail TEXT NOT NULL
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


def get_publish_db(db_path: Path | None = None) -> sqlite3.Connection:
    target = db_path or DEFAULT_PUBLISH_DB
    target.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(target), timeout=30.0)
    con.row_factory = sqlite3.Row
    ensure_publish_schema(con)
    return con


def log_audit_event(
    con: sqlite3.Connection,
    event_type: str,
    detail: str,
    *,
    channel_id: str = "",
    episode_key: str = "",
) -> None:
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    con.execute(
        """
        INSERT INTO publish_audit_log (created_at, event_type, channel_id, episode_key, detail)
        VALUES (?, ?, ?, ?, ?)
        """,
        (now_iso, event_type, channel_id, episode_key, detail),
    )
    con.commit()


def get_recent_audit_logs(con: sqlite3.Connection, limit: int = 80) -> list[dict[str, Any]]:
    rows = con.execute(
        "SELECT * FROM publish_audit_log ORDER BY id DESC LIMIT ?",
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


# ---------------------------------------------------------------------------
# Fast MP4 Content Fingerprinting (Anti-Duplicate Video File Across Channels)
# ---------------------------------------------------------------------------


def compute_fast_mp4_fingerprint(mp4_path: Path, con: sqlite3.Connection | None = None) -> str:
    """
    Compute a deterministic binary content fingerprint `sz:<bytes>:sha256:<hex16>`
    sampling up to 6 MB (2 MB head + 2 MB middle + 2 MB tail) in < 10 ms.
    Cached by `(resolved_path, size, mtime_ns)` in SQLite.
    """
    if not mp4_path or not mp4_path.is_file():
        return ""
    resolved = str(mp4_path.resolve())
    st = mp4_path.stat()
    size = st.st_size
    mtime_ns = st.st_mtime_ns
    if size <= 0:
        return ""

    if con is not None:
        row = con.execute(
            "SELECT file_size, mtime_ns, fingerprint FROM mp4_fingerprint_cache WHERE file_path = ?",
            (resolved,),
        ).fetchone()
        if row and int(row["file_size"]) == size and int(row["mtime_ns"]) == mtime_ns:
            return str(row["fingerprint"])

    h = hashlib.sha256()
    h.update(f"size:{size}:".encode("ascii"))
    with mp4_path.open("rb") as fh:
        if size <= FINGERPRINT_SAMPLE_BYTES * 3:
            h.update(fh.read())
        else:
            h.update(fh.read(FINGERPRINT_SAMPLE_BYTES))
            fh.seek(size // 2 - FINGERPRINT_SAMPLE_BYTES // 2)
            h.update(fh.read(FINGERPRINT_SAMPLE_BYTES))
            fh.seek(max(0, size - FINGERPRINT_SAMPLE_BYTES))
            h.update(fh.read(FINGERPRINT_SAMPLE_BYTES))

    fp = f"sz:{size}:h:{h.hexdigest()[:20]}"
    if con is not None:
        now_iso = dt.datetime.now().isoformat(timespec="seconds")
        con.execute(
            """
            INSERT INTO mp4_fingerprint_cache (file_path, file_size, mtime_ns, fingerprint, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(file_path) DO UPDATE SET
                file_size = excluded.file_size,
                mtime_ns = excluded.mtime_ns,
                fingerprint = excluded.fingerprint,
                updated_at = excluded.updated_at
            """,
            (resolved, size, mtime_ns, fp, now_iso),
        )
        con.commit()
    return fp


# ---------------------------------------------------------------------------
# Channel Identity Binding & Cross-Channel Uniqueness Enforcement
# ---------------------------------------------------------------------------


def normalize_yt_handle(handle: str) -> str:
    h = (handle or "").strip()
    if not h:
        return ""
    return h if h.startswith("@") else f"@{h}"


def get_channel_binding(con: sqlite3.Connection, channel_id: str, cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    row = con.execute(
        "SELECT * FROM channel_bindings WHERE channel_id = ?",
        (channel_id,),
    ).fetchone()
    cfg = cfg or {}
    default_status = str(((cfg.get("pipeline_profile") or {}).get("status")) or "active").strip()
    default_handle = normalize_yt_handle(str(cfg.get("brand_tag") or ""))
    default_title = str(cfg.get("channel_name") or channel_id)

    if not row:
        return {
            "channel_id": channel_id,
            "operational_status": default_status if default_status in VALID_CHANNEL_OPERATIONAL_STATUSES else "active",
            "bound_yt_channel_id": "",
            "bound_yt_handle": default_handle,
            "bound_yt_title": default_title,
            "chrome_profile_label": "",
            "notes": "",
            "is_uc_locked": False,
        }
    d = dict(row)
    if not d.get("bound_yt_handle") and default_handle:
        d["bound_yt_handle"] = default_handle
    if not d.get("bound_yt_title") and default_title:
        d["bound_yt_title"] = default_title
    d["is_uc_locked"] = bool((d.get("bound_yt_channel_id") or "").strip())
    return d


def upsert_channel_binding(
    con: sqlite3.Connection,
    channel_id: str,
    updates: dict[str, Any],
    *,
    cfg: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_publish_schema(con)
    existing = get_channel_binding(con, channel_id, cfg=cfg)

    new_uc = str(updates.get("bound_yt_channel_id", existing.get("bound_yt_channel_id", ""))).strip()
    if new_uc:
        if not new_uc.startswith("UC") or len(new_uc) < 20:
            raise WrongChannelError(
                f"Mã YouTube Channel ID không hợp lệ ('{new_uc}') — phải bắt đầu bằng 'UC' (ví dụ UCxxxxxxxxxxxxxx)."
            )
        conflict = con.execute(
            "SELECT channel_id, bound_yt_title FROM channel_bindings WHERE bound_yt_channel_id = ? AND channel_id != ?",
            (new_uc, channel_id),
        ).fetchone()
        if conflict:
            raise WrongChannelError(
                f"CHẶN TRÙNG KÊNH YOUTUBE: Mã kênh `{new_uc}` đã được khóa cho kênh nội bộ "
                f"`{conflict['channel_id']}` ({conflict['bound_yt_title']})! Không thể gán chung 1 kênh YouTube cho 2 kênh."
            )

    new_handle = normalize_yt_handle(
        str(updates.get("bound_yt_handle", existing.get("bound_yt_handle", "")))
    )
    if new_handle:
        h_conflict = con.execute(
            "SELECT channel_id FROM channel_bindings WHERE lower(bound_yt_handle) = lower(?) AND channel_id != ? AND bound_yt_handle != ''",
            (new_handle, channel_id),
        ).fetchone()
        if h_conflict:
            raise WrongChannelError(
                f"CHẶN TRÙNG HANDLE YOUTUBE: Handle `{new_handle}` đã thuộc về kênh `{h_conflict['channel_id']}`!"
            )

    op_status = str(updates.get("operational_status", existing.get("operational_status", "active"))).strip()
    if op_status not in VALID_CHANNEL_OPERATIONAL_STATUSES:
        op_status = "active"

    merged = {
        "operational_status": op_status,
        "bound_yt_channel_id": new_uc,
        "bound_yt_handle": new_handle,
        "bound_yt_title": str(updates.get("bound_yt_title", existing.get("bound_yt_title", ""))).strip(),
        "chrome_profile_label": str(updates.get("chrome_profile_label", existing.get("chrome_profile_label", ""))).strip(),
        "notes": str(updates.get("notes", existing.get("notes", ""))).strip(),
    }
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    con.execute(
        """
        INSERT INTO channel_bindings (
            channel_id, operational_status, bound_yt_channel_id, bound_yt_handle,
            bound_yt_title, chrome_profile_label, notes, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id) DO UPDATE SET
            operational_status = excluded.operational_status,
            bound_yt_channel_id = excluded.bound_yt_channel_id,
            bound_yt_handle = excluded.bound_yt_handle,
            bound_yt_title = excluded.bound_yt_title,
            chrome_profile_label = excluded.chrome_profile_label,
            notes = excluded.notes,
            updated_at = excluded.updated_at
        """,
        (
            channel_id,
            merged["operational_status"],
            merged["bound_yt_channel_id"],
            merged["bound_yt_handle"],
            merged["bound_yt_title"],
            merged["chrome_profile_label"],
            merged["notes"],
            now_iso,
        ),
    )
    con.commit()
    log_audit_event(
        con,
        "channel_binding_updated",
        f"status={merged['operational_status']}, uc={merged['bound_yt_channel_id'] or '-'}, "
        f"handle={merged['bound_yt_handle'] or '-'}, profile={merged['chrome_profile_label'] or '-'}",
        channel_id=channel_id,
    )
    return get_channel_binding(con, channel_id, cfg=cfg)


# ---------------------------------------------------------------------------
# Episode Publication Records & Bidirectional Sync with `channel_manager.py`
# ---------------------------------------------------------------------------


def make_episode_key(channel_id: str, episode_slug: str, stream_type: str) -> str:
    return f"{channel_id}::{episode_slug}::{stream_type}"


def extract_youtube_video_id(url_or_id: str) -> str:
    raw = (url_or_id or "").strip()
    if not raw:
        return ""
    if len(raw) == 11 and all(c.isalnum() or c in "-_" for c in raw):
        return raw
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    path_parts = [p for p in (parsed.path or "").split("/") if p]
    if "youtu.be" in host and path_parts:
        cand = path_parts[0]
        return cand if len(cand) == 11 else ""
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and len(qs["v"][0]) == 11:
            return qs["v"][0]
        for idx, seg in enumerate(path_parts):
            if seg in ("shorts", "video", "embed", "live") and idx + 1 < len(path_parts):
                cand = path_parts[idx + 1]
                if len(cand) == 11:
                    return cand
    return ""


def get_publication_record(con: sqlite3.Connection, episode_key: str) -> dict[str, Any]:
    row = con.execute(
        "SELECT * FROM episode_publications WHERE episode_key = ?",
        (episode_key,),
    ).fetchone()
    if not row:
        return {}
    rec = dict(row)
    try:
        rec["checklist"] = json.loads(rec.get("checklist_json") or "{}")
    except Exception:
        rec["checklist"] = {}
    return rec


def upsert_publication_record(
    con: sqlite3.Connection,
    *,
    episode_key: str,
    channel_id: str,
    episode_slug: str,
    stream_type: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    ensure_publish_schema(con)
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    existing = get_publication_record(con, episode_key)

    checklist = existing.get("checklist", {})
    if "checklist" in updates and isinstance(updates["checklist"], dict):
        checklist = {**checklist, **updates["checklist"]}

    raw_vid = str(updates.get("youtube_video_id", existing.get("youtube_video_id", ""))).strip()
    raw_url = str(updates.get("youtube_url", existing.get("youtube_url", ""))).strip()
    vid = raw_vid or extract_youtube_video_id(raw_url)

    # HARD GUARD: Prevent assigning the same YouTube Video ID to two different episodes!
    if vid:
        dup_vid = con.execute(
            "SELECT episode_key, channel_id FROM episode_publications WHERE youtube_video_id = ? AND episode_key != ?",
            (vid, episode_key),
        ).fetchone()
        if dup_vid:
            raise DuplicateUploadError(
                f"CHẶN TRÙNG VIDEO ID: Mã video YouTube `{vid}` đã thuộc về tập `{dup_vid['episode_key']}` "
                f"(kênh `{dup_vid['channel_id']}`). Không thể gắn trùng cho `{episode_key}`!"
            )

    studio_url = str(updates.get("studio_url", existing.get("studio_url", ""))).strip()
    if vid:
        if not raw_url:
            raw_url = f"https://www.youtube.com/shorts/{vid}" if stream_type == "short" else f"https://youtu.be/{vid}"
        studio_url = f"https://studio.youtube.com/video/{vid}/edit"

    merged = {
        "publish_status": str(updates.get("publish_status", existing.get("publish_status", "ready"))),
        "selected_title_index": int(updates.get("selected_title_index", existing.get("selected_title_index", 0))),
        "selected_thumb_name": str(updates.get("selected_thumb_name", existing.get("selected_thumb_name", ""))),
        "privacy_mode": str(updates.get("privacy_mode", existing.get("privacy_mode", "scheduled"))),
        "scheduled_publish_at": str(updates.get("scheduled_publish_at", existing.get("scheduled_publish_at", ""))),
        "category_id": str(updates.get("category_id", existing.get("category_id", ""))),
        "contains_synthetic_media": int(
            bool(updates.get("contains_synthetic_media", existing.get("contains_synthetic_media", 0)))
        ),
        "youtube_video_id": vid,
        "youtube_url": raw_url,
        "studio_url": studio_url,
        "uploaded_yt_channel_id": str(
            updates.get("uploaded_yt_channel_id", existing.get("uploaded_yt_channel_id", ""))
        ).strip(),
        "mp4_fingerprint": str(updates.get("mp4_fingerprint", existing.get("mp4_fingerprint", ""))).strip(),
        "checklist_json": json.dumps(checklist, ensure_ascii=False),
        "notes": str(updates.get("notes", existing.get("notes", ""))),
        "last_error": str(updates.get("last_error", existing.get("last_error", ""))),
        "uploaded_at": str(updates.get("uploaded_at", existing.get("uploaded_at", ""))),
    }

    con.execute(
        """
        INSERT INTO episode_publications (
            episode_key, channel_id, episode_slug, stream_type,
            publish_status, selected_title_index, selected_thumb_name,
            privacy_mode, scheduled_publish_at, category_id, contains_synthetic_media,
            youtube_video_id, youtube_url, studio_url, uploaded_yt_channel_id, mp4_fingerprint,
            checklist_json, notes, last_error, uploaded_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(episode_key) DO UPDATE SET
            publish_status = excluded.publish_status,
            selected_title_index = excluded.selected_title_index,
            selected_thumb_name = excluded.selected_thumb_name,
            privacy_mode = excluded.privacy_mode,
            scheduled_publish_at = excluded.scheduled_publish_at,
            category_id = excluded.category_id,
            contains_synthetic_media = excluded.contains_synthetic_media,
            youtube_video_id = excluded.youtube_video_id,
            youtube_url = excluded.youtube_url,
            studio_url = excluded.studio_url,
            uploaded_yt_channel_id = excluded.uploaded_yt_channel_id,
            mp4_fingerprint = CASE WHEN excluded.mp4_fingerprint != '' THEN excluded.mp4_fingerprint ELSE episode_publications.mp4_fingerprint END,
            checklist_json = excluded.checklist_json,
            notes = excluded.notes,
            last_error = excluded.last_error,
            uploaded_at = excluded.uploaded_at,
            updated_at = excluded.updated_at
        """,
        (
            episode_key,
            channel_id,
            episode_slug,
            stream_type,
            merged["publish_status"],
            merged["selected_title_index"],
            merged["selected_thumb_name"],
            merged["privacy_mode"],
            merged["scheduled_publish_at"],
            merged["category_id"],
            merged["contains_synthetic_media"],
            merged["youtube_video_id"],
            merged["youtube_url"],
            merged["studio_url"],
            merged["uploaded_yt_channel_id"],
            merged["mp4_fingerprint"],
            merged["checklist_json"],
            merged["notes"],
            merged["last_error"],
            merged["uploaded_at"],
            now_iso,
        ),
    )
    con.commit()

    prev_status = existing.get("publish_status", "")
    if prev_status != merged["publish_status"] or (vid and vid != existing.get("youtube_video_id", "")):
        log_audit_event(
            con,
            "episode_status_updated",
            f"status={merged['publish_status']}, video_id={vid or '-'}, url={raw_url or '-'}",
            channel_id=channel_id,
            episode_key=episode_key,
        )

    if merged["publish_status"] in ("published", "scheduled") and merged["youtube_url"]:
        cand_slugs = (
            (f"{episode_slug}__{stream_type}", f"{episode_slug}_{stream_type}")
            if stream_type == "short" and not episode_slug.endswith("_short")
            else (f"{episode_slug}__{stream_type}", f"{episode_slug}_{stream_type}", episode_slug)
        )
        for cand_slug in cand_slugs:
            try:
                res = mark_run_published(
                    channel_id,
                    cand_slug,
                    merged["youtube_url"],
                    merged["scheduled_publish_at"] or merged["uploaded_at"] or now_iso,
                )
                if res.get("updated"):
                    break
            except Exception as sync_exc:
                log_audit_event(
                    con,
                    "channel_db_sync_warning",
                    f"mark_run_published failed for {cand_slug}: {sync_exc}",
                    channel_id=channel_id,
                    episode_key=episode_key,
                )

    return get_publication_record(con, episode_key)


def _sync_published_from_channel_dbs(con: sqlite3.Connection, channel_ids: list[str]) -> None:
    """Import any episodes previously marked `published` in `data/<channel_id>.db` into `publish_hub.db`."""
    for cid in channel_ids:
        db_file = ROOT_DIR / "data" / f"{cid}.db"
        if not db_file.is_file():
            continue
        try:
            ch_con = get_channel_db_conn(cid)
            try:
                rows = ch_con.execute(
                    "SELECT run_slug, publish_status, youtube_url, published_at FROM productions WHERE publish_status = 'published' OR COALESCE(youtube_url, '') != ''"
                ).fetchall()
            finally:
                ch_con.close()
        except Exception:
            continue

        for r in rows:
            rslug = str(r["run_slug"] or "").strip()
            yt_url = str(r["youtube_url"] or "").strip()
            pub_at = str(r["published_at"] or "").strip()
            if not rslug:
                continue
            if rslug.endswith("__long"):
                ep_slug, st = rslug[:-6], "long"
            elif rslug.endswith("__short"):
                ep_slug, st = rslug[:-7], "short"
            elif (RUNS_DIR / cid / rslug).is_dir():
                ep_slug = rslug
                st = "short" if rslug.endswith("_short") else "long"
            elif rslug.endswith("_long"):
                ep_slug, st = rslug[:-5], "long"
            elif rslug.endswith("_short"):
                ep_slug, st = rslug[:-6], "short"
            else:
                ep_slug, st = rslug, "long"
            ep_key = make_episode_key(cid, ep_slug, st)
            existing = get_publication_record(con, ep_key)
            if not existing or ((existing.get("publish_status") == "ready" or not existing.get("youtube_url")) and yt_url):
                try:
                    upsert_publication_record(
                        con,
                        episode_key=ep_key,
                        channel_id=cid,
                        episode_slug=ep_slug,
                        stream_type=st,
                        updates={
                            "publish_status": "published",
                            "youtube_url": yt_url,
                            "uploaded_at": pub_at,
                        },
                    )
                except Exception as sync_exc:
                    log_audit_event(
                        con,
                        "channel_db_import_warning",
                        f"import failed for {rslug}: {sync_exc}",
                        channel_id=cid,
                        episode_key=ep_key,
                    )


def set_active_studio_episode(con: sqlite3.Connection, episode_key: str) -> None:
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    con.execute(
        """
        INSERT INTO publish_settings (setting_key, setting_value, updated_at)
        VALUES ('active_studio_episode', ?, ?)
        ON CONFLICT(setting_key) DO UPDATE SET
            setting_value = excluded.setting_value,
            updated_at = excluded.updated_at
        """,
        (episode_key, now_iso),
    )
    con.commit()


def get_active_studio_episode(con: sqlite3.Connection) -> str:
    row = con.execute(
        "SELECT setting_value FROM publish_settings WHERE setting_key = 'active_studio_episode'"
    ).fetchone()
    return str(row["setting_value"]) if row else ""


# ---------------------------------------------------------------------------
# Episode Discovery + Anti-Duplicate & Anti-Wrong-Channel Safety Engine
# ---------------------------------------------------------------------------


def load_all_channel_configs() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not CONFIG_CHANNELS_DIR.is_dir():
        return out
    for p in sorted(CONFIG_CHANNELS_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            cid = str(data.get("channel_id") or p.stem).strip()
            out[cid] = data
        except Exception:
            continue
    return out


def _find_stream_thumbnails(stream_dir: Path, hub_stream_dir: Path | None = None) -> list[Path]:
    seen_names: set[str] = set()
    thumbs: list[Path] = []
    search_dirs = [d for d in (hub_stream_dir, stream_dir) if d and d.is_dir()]
    for d in search_dirs:
        for p in sorted(d.iterdir()):
            if not p.is_file() or p.suffix.lower() not in IMAGE_EXTS:
                continue
            low = p.name.lower()
            if not (low.startswith("thumbnail_") or low.startswith("thumb_ab")):
                continue
            if any(tok in low for tok in THUMB_EXCLUDE_TOKENS):
                continue
            if p.name not in seen_names:
                seen_names.add(p.name)
                thumbs.append(p)
    thumbs.sort(key=lambda x: (0 if x.name.lower().startswith("thumbnail_") else 1, x.name.lower()))
    return thumbs


def _find_stream_mp4(stream_dir: Path, hub_stream_dir: Path | None = None) -> Path | None:
    for d in (hub_stream_dir, stream_dir):
        if not d or not d.is_dir():
            continue
        cands = [p for p in sorted(d.iterdir()) if _is_final_mp4(p)]
        if cands:
            cands.sort(key=lambda p: (0 if p.name.lower().startswith("final") else 1, -p.stat().st_size))
            return cands[0]
    return None


def _find_stream_srt(stream_dir: Path, hub_stream_dir: Path | None = None) -> Path | None:
    for d in (hub_stream_dir, stream_dir):
        if not d or not d.is_dir():
            continue
        exact = d / "subtitles.srt"
        if exact.is_file() and exact.stat().st_size > 0:
            return exact
        for p in sorted(d.glob("*.srt")):
            if p.name.lower() != "voiceover.srt" and p.stat().st_size > 0:
                return p
    return None


def _estimate_duration_sec(stream_dir: Path, plan: dict[str, Any]) -> float:
    for fname, keys in (
        ("build_report.json", ("duration_s", "duration_sec")),
        ("build_result.json", ("duration_s", "duration_sec")),
        ("post_render_qa.json", ("duration_sec", "duration_s")),
        ("qa_report.json", ("duration_sec", "duration_s")),
    ):
        f = stream_dir / fname
        if f.is_file():
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                for k in keys:
                    if float(data.get(k) or 0.0) > 0:
                        return round(float(data[k]), 2)
            except Exception as sync_exc:
                log_audit_event(
                    con,
                    "channel_db_sync_warning",
                    f"mark_run_published failed for {cand_slug}: {sync_exc}",
                    channel_id=channel_id,
                    episode_key=episode_key,
                )
    return float(plan.get("target_duration_sec") or 0.0)


def _extract_pinned_comment_fallback(stream_dir: Path) -> str:
    pkg = stream_dir / "post_package.md"
    if not pkg.is_file():
        return ""
    try:
        txt = pkg.read_text(encoding="utf-8", errors="ignore")
        idx = txt.find("Pinned Comment")
        if idx < 0:
            idx = txt.find("Bình Luận Ghim")
        if idx < 0:
            return ""
        tail = txt[idx:]
        fence_start = tail.find("```")
        if fence_start < 0:
            return ""
        newline_after = tail.find("\n", fence_start)
        fence_end = tail.find("```", newline_after + 1)
        if newline_after > 0 and fence_end > newline_after:
            return tail[newline_after + 1 : fence_end].strip()
    except Exception:
        pass
    return ""


def _compose_short_description(plan: dict[str, Any]) -> str:
    desc = str(plan.get("video_description") or "").strip()
    if desc:
        return desc
    caption = str(plan.get("caption") or "").strip()
    raw_ht = [str(h).strip().lstrip("#") for h in (plan.get("hashtags") or []) if str(h).strip()]
    if "Shorts" not in raw_ht and "shorts" not in [h.lower() for h in raw_ht]:
        raw_ht = ["Shorts", *raw_ht[:4]]
    ht_line = " ".join(f"#{h}" for h in raw_ht[:5])
    return "\n\n".join(part for part in (caption, ht_line) if part).strip()


def normalize_rfc3339_publish_at(raw_dt: str, default_tz_offset: str = "+07:00") -> str:
    val = (raw_dt or "").strip().replace(" ", "T")
    if not val:
        return ""
    if len(val) == 16 and val[10] == "T":
        val = f"{val}:00{default_tz_offset}"
    elif len(val) == 19 and val[10] == "T":
        val = f"{val}{default_tz_offset}"
    parsed = dt.datetime.fromisoformat(val.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone(dt.timedelta(hours=7)))
    return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_publish_payload(
    plan_path: Path,
    *,
    channel_cfg: dict[str, Any] | None = None,
    pub_record: dict[str, Any] | None = None,
    channel_binding: dict[str, Any] | None = None,
    db_con: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    plan_path = plan_path.resolve()
    stream_dir = plan_path.parent
    _sname = stream_dir.name.lower()
    _is_named_substream = _sname.startswith(("short_", "long_"))
    _is_substream = _sname in ("long", "short") or _is_named_substream
    episode_dir = stream_dir.parent if _is_substream else stream_dir
    episode_slug = f"{episode_dir.name}__{stream_dir.name}" if _is_named_substream else episode_dir.name
    folder_channel_id = episode_dir.parent.name

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    if _sname in ("long", "short"):
        stream_type = _sname
    elif _sname.startswith("short_"):
        stream_type = "short"
    elif _sname.startswith("long_"):
        stream_type = "long"
    else:
        fmt_hint = str(plan.get("video_format") or "").strip().lower()
        stream_type = "short" if (fmt_hint == "short_9x16" or episode_slug.endswith("_short")) else "long"
    declared_channel_id = str(plan.get("channel_id") or "").strip()
    channel_id = declared_channel_id or folder_channel_id
    folder_channel_mismatch = bool(
        declared_channel_id
        and folder_channel_id
        and folder_channel_id != "runs"
        and declared_channel_id != folder_channel_id
    )

    if channel_cfg is None:
        cfg_file = CONFIG_CHANNELS_DIR / f"{channel_id}.json"
        channel_cfg = json.loads(cfg_file.read_text(encoding="utf-8")) if cfg_file.is_file() else {}

    if channel_binding is None and db_con is not None:
        channel_binding = get_channel_binding(db_con, channel_id, cfg=channel_cfg)
    elif channel_binding is None:
        channel_binding = {
            "channel_id": channel_id,
            "operational_status": str(((channel_cfg.get("pipeline_profile") or {}).get("status")) or "active"),
            "bound_yt_channel_id": "",
            "bound_yt_handle": normalize_yt_handle(str(channel_cfg.get("brand_tag") or "")),
            "bound_yt_title": str(channel_cfg.get("channel_name") or channel_id),
            "chrome_profile_label": "",
            "is_uc_locked": False,
        }

    hub_stream_dir = CHANNELS_HUB_DIR / channel_id / episode_slug / stream_type
    mp4_path = _find_stream_mp4(stream_dir, hub_stream_dir)
    mp4_exists = bool(mp4_path and mp4_path.is_file())
    mp4_fingerprint = compute_fast_mp4_fingerprint(mp4_path, con=db_con) if mp4_exists and mp4_path else ""

    srt_path = _find_stream_srt(stream_dir, hub_stream_dir)
    thumbs = _find_stream_thumbnails(stream_dir, hub_stream_dir)
    duration_sec = _estimate_duration_sec(stream_dir, plan)

    video_format = str(
        plan.get("video_format") or ("short_9x16" if stream_type == "short" else "long_16x9")
    ).strip()
    is_long = video_format == "long_16x9"

    raw_titles = plan.get("title_options") or ([plan["title"]] if plan.get("title") else [])
    title_options = [str(t).strip() for t in raw_titles if str(t).strip()]
    if not title_options and plan.get("project_name"):
        title_options = [str(plan["project_name"]).strip()]

    rec = pub_record or {}
    sel_idx = int(rec.get("selected_title_index") or 0)
    if not (0 <= sel_idx < max(1, len(title_options))):
        sel_idx = 0
    selected_title = title_options[sel_idx] if title_options else episode_slug

    description = str(plan.get("video_description") or "").strip() if is_long else _compose_short_description(plan)
    caption = str(plan.get("caption") or "").strip()
    hashtags = [str(h).strip().lstrip("#") for h in (plan.get("hashtags") or []) if str(h).strip()]
    tags = extract_youtube_tags(plan)
    tags_csv = format_youtube_tags_csv(tags)
    tags_budget = compute_youtube_tags_budget(tags)
    pinned_comment = str(plan.get("pinned_comment") or "").strip() or _extract_pinned_comment_fallback(stream_dir)

    market = str(plan.get("target_market") or channel_cfg.get("target_market") or "vi").strip().lower()
    language = str(plan.get("language") or channel_cfg.get("language") or market or "vi").strip().lower()
    archetype = str(
        ((channel_cfg.get("compliance_policy") or {}).get("production_archetype")) or "editorial_commentary"
    ).strip()
    cat_spec = resolve_youtube_category_spec(plan, dna=channel_cfg)
    default_cat = str(cat_spec.get("id") or ARCHETYPE_DEFAULT_CATEGORY_ID.get(archetype, "27")).strip()
    rec_cat = str(rec.get("category_id") or "").strip()
    # If channel config explicitly declares entertainment (24), override stale fallback '27'
    if default_cat == "24" and rec_cat == "27" and not plan.get("youtube_category_id"):
        rec_cat = "24"
    category_id = str(rec_cat or plan.get("youtube_category_id") or default_cat).strip()

    ck_pol = ((channel_cfg.get("pipeline_profile") or {}).get("companion_kit") or {})
    is_sleep = str(ck_pol.get("companion_short_policy") or "") == "optional_sleep_safe" or channel_id in ("kosmos_nauka_pl", "kosmos_wissen_de")
    sched_rec = _default_schedule_recommendation(market, is_long_16x9=is_long, is_sleep_channel=is_sleep)

    studio_elems = extract_youtube_studio_elements(plan)
    end_cfg = dict(studio_elems.get("end_screen") or {})
    if is_long and duration_sec >= 25.0:
        default_end_dur = 10 if duration_sec < 90 else (12 if is_sleep else 15)
        end_dur = max(5, min(20, int(round(float(end_cfg.get("duration_sec") or default_end_dur)))))
        start_es = max(0.0, duration_sec - end_dur)
        end_cfg["computed_window"] = f"{format_timestamp_mmss(start_es)} – {format_timestamp_mmss(duration_sec)}"
        end_cfg["duration_sec"] = end_dur

    raw_cp = plan.get("companion_posts") if isinstance(plan.get("companion_posts"), dict) else {}
    if not raw_cp and stream_type == "short":
        long_plan_p = (
            (episode_dir / "long" / "script_plan.json")
            if (episode_dir / "long" / "script_plan.json").is_file()
            else (episode_dir / "script_plan.json")
        )
        if long_plan_p.is_file() and long_plan_p.resolve() != plan_path:
            try:
                lplan = json.loads(long_plan_p.read_text(encoding="utf-8"))
                if isinstance(lplan.get("companion_posts"), dict):
                    raw_cp = lplan["companion_posts"]
            except Exception as sync_exc:
                log_audit_event(
                    con,
                    "channel_db_sync_warning",
                    f"mark_run_published failed for {cand_slug}: {sync_exc}",
                    channel_id=channel_id,
                    episode_key=episode_key,
                )
    companion_posts: dict[str, Any] = {}
    for cp_k, cp_v in raw_cp.items():
        if cp_k == "youtube_community_poll" and isinstance(cp_v, dict):
            companion_posts[cp_k] = {
                "question": str(cp_v.get("question") or "").strip(),
                "options": [str(o).strip() for o in (cp_v.get("options") or []) if str(o).strip()],
            }
        elif isinstance(cp_v, dict) and "body" in cp_v:
            companion_posts[cp_k] = str(cp_v.get("body") or "").strip()
        elif isinstance(cp_v, str):
            companion_posts[cp_k] = cp_v.strip()

    selected_thumb_name = str(rec.get("selected_thumb_name") or (thumbs[0].name if thumbs else ""))
    selected_thumb_path = ""
    for tp in thumbs:
        if tp.name == selected_thumb_name:
            selected_thumb_path = str(tp.resolve())
            break
    if not selected_thumb_path and thumbs:
        selected_thumb_path = str(thumbs[0].resolve())
        selected_thumb_name = thumbs[0].name

    meta_audit = audit_youtube_metadata(plan)
    bilingual_vi_guide = extract_bilingual_vi_guide(episode_dir, stream_dir, plan)
    param_verification = run_prepublish_parameter_verification(
        plan=plan,
        expected_lang=language,
        is_long_16x9=is_long,
        title_options=title_options,
        description=description,
        caption=caption,
        youtube_tags=tags,
        hashtags=hashtags,
        pinned_comment=pinned_comment,
        studio_elements={
            "publish_schedule": studio_elems["publish_schedule"],
            "end_screen": end_cfg,
            "info_cards": studio_elems["info_cards"],
            "video_quizzes": studio_elems["video_quizzes"],
        },
        companion_posts=companion_posts,
        selected_thumb_path=Path(selected_thumb_path) if selected_thumb_path else None,
        allowed_thumb_dirs=[episode_dir, CHANNELS_HUB_DIR / channel_id / episode_slug],
    )
    ep_key = make_episode_key(channel_id, episode_slug, stream_type)

    raw_pub_status = str(rec.get("publish_status") or ("ready" if mp4_exists else "building"))
    if raw_pub_status == "ready" and not mp4_exists:
        raw_pub_status = "building"

    eff_ai_disc = resolve_effective_ai_disclosure(plan, plan_path)
    thumbs_info = []
    for tp in thumbs:
        tw, th = read_image_dimensions(tp)
        thumbs_info.append(
            {
                "name": tp.name,
                "path": str(tp.resolve()),
                "size_kb": round(tp.stat().st_size / 1024.0, 1),
                "width": tw,
                "height": th,
            }
        )

    return {
        "episode_key": ep_key,
        "channel_id": channel_id,
        "folder_channel_id": folder_channel_id,
        "folder_channel_mismatch": folder_channel_mismatch,
        "channel_name": str(channel_cfg.get("channel_name") or channel_id),
        "brand_tag": str(channel_cfg.get("brand_tag") or ""),
        "channel_binding": channel_binding,
        "target_market": market,
        "language": language,
        "production_archetype": archetype,
        "episode_slug": episode_slug,
        "stream_type": stream_type,
        "video_format": video_format,
        "is_long_16x9": is_long,
        "plan_path": str(plan_path),
        "episode_dir": str(episode_dir.resolve()),
        "stream_dir": str(stream_dir.resolve()),
        "mp4_path": str(mp4_path.resolve()) if mp4_path else "",
        "mp4_exists": mp4_exists,
        "mp4_size_mb": round(mp4_path.stat().st_size / (1024 * 1024), 2) if mp4_exists and mp4_path else 0.0,
        "mp4_fingerprint": mp4_fingerprint,
        "duration_sec": duration_sec,
        "duration_mmss": format_timestamp_mmss(duration_sec) if duration_sec > 0 else "00:00",
        "srt_path": str(srt_path.resolve()) if srt_path else "",
        "srt_exists": bool(srt_path and srt_path.is_file()),
        "thumbnails": thumbs_info,
        "selected_thumb_name": selected_thumb_name,
        "selected_thumb_path": selected_thumb_path,
        "title_options": title_options,
        "selected_title_index": sel_idx,
        "selected_title": selected_title,
        "description": description,
        "caption": caption,
        "hashtags": hashtags,
        "youtube_tags": tags,
        "youtube_tags_csv": tags_csv,
        "youtube_tags_budget": tags_budget,
        "pinned_comment": pinned_comment,
        "category_id": category_id,
        "made_for_kids": bool(plan.get("made_for_kids", False)),
        "contains_synthetic_media": bool(
            eff_ai_disc["has_realistic_synthetic_media"]
            or rec.get("contains_synthetic_media", False)
        ),
        "ai_disclosure": eff_ai_disc,
        "schedule_recommendation": sched_rec,
        "studio_elements": {
            "publish_schedule": studio_elems["publish_schedule"],
            "end_screen": end_cfg,
            "info_cards": studio_elems["info_cards"],
            "video_quizzes": studio_elems["video_quizzes"],
        },
        "companion_posts": companion_posts,
        "metadata_audit": meta_audit,
        "param_verification": param_verification,
        "bilingual_vi_guide": bilingual_vi_guide,
        "publication": {
            "publish_status": raw_pub_status,
            "privacy_mode": str(rec.get("privacy_mode") or "scheduled"),
            "scheduled_publish_at": str(rec.get("scheduled_publish_at") or ""),
            "youtube_video_id": str(rec.get("youtube_video_id") or ""),
            "youtube_url": str(rec.get("youtube_url") or ""),
            "studio_url": str(rec.get("studio_url") or ""),
            "uploaded_yt_channel_id": str(rec.get("uploaded_yt_channel_id") or ""),
            "checklist": rec.get("checklist") if isinstance(rec.get("checklist"), dict) else {},
            "notes": str(rec.get("notes") or ""),
            "last_error": str(rec.get("last_error") or ""),
            "uploaded_at": str(rec.get("uploaded_at") or ""),
            "updated_at": str(rec.get("updated_at") or ""),
        },
        "safety_guard": {
            "can_publish_fresh": True,
            "already_uploaded": False,
            "duplicate_mp4_of": [],
            "duplicate_title_of": [],
            "channel_mismatch_reasons": [],
            "block_reasons": [],
        },
    }


def _attach_cross_episode_safety_guards(episodes: list[dict[str, Any]]) -> None:
    """
    Cross-check all episodes across every channel to detect:
      1. Already-uploaded / published episodes (prevents accidental re-upload).
      2. Identical MP4 binary fingerprints across episodes OR across channels!
      3. Duplicate titles against already scheduled/published videos.
      4. Folder <-> `script_plan.json` channel_id mismatches or paused channels.
    """
    by_fp: dict[str, list[dict[str, Any]]] = {}
    published_titles: dict[str, list[dict[str, Any]]] = {}

    for e in episodes:
        fp = e.get("mp4_fingerprint") or ""
        if fp:
            by_fp.setdefault(fp, []).append(e)
        pub_st = e["publication"]["publish_status"]
        if pub_st in LOCKED_UPLOADED_STATUSES or e["publication"]["youtube_video_id"]:
            norm_t = (e["selected_title"] or "").strip().casefold()
            if norm_t:
                published_titles.setdefault(norm_t, []).append(e)

    for e in episodes:
        pub = e["publication"]
        pub_st = pub["publish_status"]
        already_up = pub_st in LOCKED_UPLOADED_STATUSES or bool(pub["youtube_video_id"])

        dup_mp4_list: list[str] = []
        fp = e.get("mp4_fingerprint") or ""
        if fp and len(by_fp.get(fp, [])) > 1:
            for other in by_fp[fp]:
                if other["episode_key"] != e["episode_key"]:
                    dup_mp4_list.append(
                        f"{other['episode_key']} ({other['publication']['publish_status']})"
                    )

        dup_title_list: list[str] = []
        norm_t = (e["selected_title"] or "").strip().casefold()
        if norm_t and norm_t in published_titles:
            for other in published_titles[norm_t]:
                if other["episode_key"] != e["episode_key"]:
                    dup_title_list.append(
                        f"{other['episode_key']} ({other['publication']['youtube_url'] or other['publication']['publish_status']})"
                    )

        ch_mismatch: list[str] = []
        if e.get("folder_channel_mismatch"):
            ch_mismatch.append(
                f"LỆCH THƯ MỤC KÊNH: script_plan.json khai báo `{e['channel_id']}` nhưng đang nằm trong thư mục của kênh `{e['folder_channel_id']}`!"
            )
        op_st = (e.get("channel_binding") or {}).get("operational_status", "active")
        if op_st == "paused":
            ch_mismatch.append(f"Kênh `{e['channel_id']}` đang đặt ở chế độ TẠM DỪNG (paused).")

        blocks: list[str] = []
        if already_up:
            blocks.append(
                f"ĐÃ ĐĂNG / ĐÃ TẢI LÊN ({pub_st}"
                + (f" · {pub['youtube_url']}" if pub["youtube_url"] else "")
                + ") — Khóa chống đăng trùng!"
            )
        if dup_mp4_list:
            blocks.append(f"TRÙNG FILE VIDEO MP4 (cùng mã vân tay nhị phân) với: {', '.join(dup_mp4_list)}")
        if dup_title_list:
            blocks.append(f"TRÙNG TIÊU ĐỀ với video đã đăng: {', '.join(dup_title_list)}")
        blocks.extend(ch_mismatch)
        if not e["mp4_exists"]:
            blocks.append("Chưa có file MP4 hoàn chỉnh.")

        e["safety_guard"] = {
            "can_publish_fresh": (
                len(blocks) == 0
                and len(e["metadata_audit"]["hard_errors"]) == 0
                and len((e.get("param_verification") or {}).get("errors") or []) == 0
            ),
            "already_uploaded": already_up,
            "duplicate_mp4_of": dup_mp4_list,
            "duplicate_title_of": dup_title_list,
            "channel_mismatch_reasons": ch_mismatch,
            "block_reasons": blocks,
        }


def scan_all_episodes(
    con: sqlite3.Connection,
    *,
    channel_filter: str = "",
    only_with_mp4: bool = False,
) -> list[dict[str, Any]]:
    configs = load_all_channel_configs()
    _sync_published_from_channel_dbs(con, list(configs.keys()))

    stored_rows = con.execute("SELECT * FROM episode_publications").fetchall()
    stored_map: dict[str, dict[str, Any]] = {}
    for r in stored_rows:
        d = dict(r)
        try:
            d["checklist"] = json.loads(d.get("checklist_json") or "{}")
        except Exception:
            d["checklist"] = {}
        stored_map[d["episode_key"]] = d

    bindings_map = {cid: get_channel_binding(con, cid, cfg=cdata) for cid, cdata in configs.items()}

    episodes: list[dict[str, Any]] = []
    if not RUNS_DIR.is_dir():
        return episodes

    channel_dirs = sorted(p for p in RUNS_DIR.iterdir() if p.is_dir() and not p.name.startswith("_"))
    for ch_dir in channel_dirs:
        cid = ch_dir.name
        cfg = configs.get(cid, {"channel_id": cid, "channel_name": cid})
        binding = bindings_map.get(cid) or get_channel_binding(con, cid, cfg=cfg)
        ep_dirs = sorted(
            (p for p in ch_dir.iterdir() if p.is_dir() and not p.name.startswith("_")),
            key=lambda p: p.name,
            reverse=True,
        )
        for ep_dir in ep_dirs:
            found_stream_types: set[str] = set()
            for st in ("long", "short"):
                plan_p = ep_dir / st / "script_plan.json"
                if plan_p.is_file():
                    found_stream_types.add(st)
                    tmp_plan = json.loads(plan_p.read_text(encoding="utf-8"))
                    real_cid = str(tmp_plan.get("channel_id") or cid).strip()
                    ep_key = make_episode_key(real_cid, ep_dir.name, st)
                    payload = build_publish_payload(
                        plan_p,
                        channel_cfg=configs.get(real_cid, cfg),
                        pub_record=stored_map.get(ep_key),
                        channel_binding=bindings_map.get(real_cid, binding),
                        db_con=con,
                    )
                    episodes.append(payload)
            root_plan = ep_dir / "script_plan.json"
            if root_plan.is_file():
                tmp_plan = json.loads(root_plan.read_text(encoding="utf-8"))
                fmt_hint = str(tmp_plan.get("video_format") or "").strip().lower()
                root_st = "short" if (fmt_hint == "short_9x16" or ep_dir.name.endswith("_short")) else "long"
                if root_st not in found_stream_types:
                    real_cid = str(tmp_plan.get("channel_id") or cid).strip()
                    ep_key = make_episode_key(real_cid, ep_dir.name, root_st)
                    payload = build_publish_payload(
                        root_plan,
                        channel_cfg=configs.get(real_cid, cfg),
                        pub_record=stored_map.get(ep_key),
                        channel_binding=bindings_map.get(real_cid, binding),
                        db_con=con,
                    )
                    episodes.append(payload)
            for sub_st in sorted(
                p for p in ep_dir.iterdir() if p.is_dir() and p.name.lower().startswith(("short_", "long_"))
            ):
                sub_plan = sub_st / "script_plan.json"
                if sub_plan.is_file():
                    tmp_plan = json.loads(sub_plan.read_text(encoding="utf-8"))
                    real_cid = str(tmp_plan.get("channel_id") or cid).strip()
                    st_sub = "short" if sub_st.name.lower().startswith("short_") else "long"
                    ep_slug_sub = f"{ep_dir.name}__{sub_st.name}"
                    ep_key = make_episode_key(real_cid, ep_slug_sub, st_sub)
                    payload = build_publish_payload(
                        sub_plan,
                        channel_cfg=configs.get(real_cid, cfg),
                        pub_record=stored_map.get(ep_key),
                        channel_binding=bindings_map.get(real_cid, binding),
                        db_con=con,
                    )
                    episodes.append(payload)

    # Always compute safety guards across the ENTIRE multi-channel inventory BEFORE filtering!
    _attach_cross_episode_safety_guards(episodes)

    by_ep_long: dict[tuple[str, str], dict[str, Any]] = {
        (e["channel_id"], e["episode_slug"]): e for e in episodes if e["stream_type"] == "long"
    }
    for e in episodes:
        if e["stream_type"] == "short":
            parent = by_ep_long.get((e["channel_id"], e["episode_slug"])) or by_ep_long.get(
                (e["channel_id"], e["episode_slug"].split("__")[0])
            )
            e["related_long_video"] = {
                "title": parent["selected_title"] if parent else "",
                "youtube_url": parent["publication"]["youtube_url"] if parent else "",
                "youtube_video_id": parent["publication"]["youtube_video_id"] if parent else "",
            }
        else:
            e["related_long_video"] = None

    filtered = episodes
    if channel_filter:
        filtered = [e for e in filtered if e["channel_id"] == channel_filter]
    if only_with_mp4:
        filtered = [e for e in filtered if e["mp4_exists"]]
    return filtered


def build_channels_overview(con: sqlite3.Connection, episodes: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    cfgs = load_all_channel_configs()
    if episodes is None:
        episodes = scan_all_episodes(con)

    by_ch: dict[str, list[dict[str, Any]]] = {cid: [] for cid in cfgs}
    for e in episodes:
        by_ch.setdefault(e["channel_id"], []).append(e)

    out: list[dict[str, Any]] = []
    for cid in sorted(by_ch.keys()):
        cdata = cfgs.get(cid, {"channel_id": cid, "channel_name": cid})
        binding = get_channel_binding(con, cid, cfg=cdata)
        oauth = get_oauth_channel_status(cid)
        ch_eps = by_ch[cid]

        counts = {
            "total": len(ch_eps),
            "building": 0,
            "ready": 0,
            "uploaded_draft": 0,
            "scheduled": 0,
            "published": 0,
            "failed": 0,
            "duplicate_or_mismatch": 0,
        }
        last_pub_at = ""
        for e in ch_eps:
            st = e["publication"]["publish_status"]
            if st == "building" or not e["mp4_exists"]:
                counts["building"] += 1
            elif st == "ready":
                counts["ready"] += 1
            elif st in ("uploaded_private", "uploaded_unlisted", "uploading"):
                counts["uploaded_draft"] += 1
            elif st == "scheduled":
                counts["scheduled"] += 1
            elif st == "published":
                counts["published"] += 1
            elif st == "failed":
                counts["failed"] += 1

            sg = e.get("safety_guard") or {}
            if sg.get("duplicate_mp4_of") or sg.get("channel_mismatch_reasons"):
                counts["duplicate_or_mismatch"] += 1

            ts = e["publication"].get("scheduled_publish_at") or e["publication"].get("uploaded_at") or ""
            if ts and ts > last_pub_at:
                last_pub_at = ts

        # Cross-verify OAuth token channel vs bound_yt_channel_id
        oauth_mismatch = bool(
            oauth.get("authorized")
            and oauth.get("yt_channel_id")
            and binding.get("bound_yt_channel_id")
            and oauth["yt_channel_id"] != binding["bound_yt_channel_id"]
        )

        out.append(
            {
                "channel_id": cid,
                "channel_name": cdata.get("channel_name", cid),
                "brand_tag": cdata.get("brand_tag", ""),
                "target_market": cdata.get("target_market", "vi"),
                "production_archetype": ((cdata.get("compliance_policy") or {}).get("production_archetype") or ""),
                "binding": binding,
                "oauth": oauth,
                "oauth_mismatch": oauth_mismatch,
                "counts": counts,
                "last_activity_at": last_pub_at,
            }
        )
    return out


def export_publish_bundle(plan_path: Path, out_path: Path | None = None) -> Path:
    con = get_publish_db()
    try:
        all_eps = scan_all_episodes(con)
        resolved_str = str(plan_path.resolve())
        payload = next((e for e in all_eps if e["plan_path"] == resolved_str), None)
        if payload is None:
            tmp = build_publish_payload(plan_path, db_con=con)
            rec = get_publication_record(con, tmp["episode_key"])
            payload = build_publish_payload(plan_path, pub_record=rec, db_con=con)
    finally:
        con.close()
    target = out_path or (plan_path.resolve().parent / "publish_bundle.json")
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# Per-Channel OAuth2 Upload Credentials + Anti-Wrong-Channel Verification
# ---------------------------------------------------------------------------


def _load_client_config(secrets_path: Path) -> dict[str, Any]:
    if not secrets_path.is_file():
        raise FileNotFoundError(
            f"Chưa có file OAuth Client JSON tại: {secrets_path}\n"
            "Hướng dẫn tạo 1 lần trên Google Cloud Console:\n"
            "  1. Vào APIs & Services -> Library -> Bật 'YouTube Data API v3'.\n"
            "  2. Vào Credentials -> Create Credentials -> OAuth client ID -> Chọn 'Desktop app'.\n"
            f"  3. Tải file JSON về lưu đúng tên: {DEFAULT_CLIENT_SECRETS}"
        )
    raw = json.loads(secrets_path.read_text(encoding="utf-8"))
    cfg = raw.get("installed") or raw.get("web")
    if not cfg or not cfg.get("client_id") or not cfg.get("client_secret"):
        raise ValueError(f"File OAuth client secrets không hợp lệ: {secrets_path}")
    return cfg


def upload_token_path(channel_id: str) -> Path:
    UPLOAD_TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    return UPLOAD_TOKENS_DIR / f"{channel_id}.json"


def get_oauth_channel_status(channel_id: str) -> dict[str, Any]:
    tp = upload_token_path(channel_id)
    if not tp.is_file():
        return {"authorized": False, "channel_id": channel_id}
    try:
        data = json.loads(tp.read_text(encoding="utf-8"))
        return {
            "authorized": bool(data.get("refresh_token") or data.get("access_token")),
            "channel_id": channel_id,
            "yt_channel_id": str(data.get("yt_channel_id") or ""),
            "yt_channel_title": str(data.get("yt_channel_title") or ""),
            "yt_custom_url": str(data.get("yt_custom_url") or ""),
            "authorized_at": str(data.get("authorized_at") or ""),
        }
    except Exception:
        return {"authorized": False, "channel_id": channel_id}


def _fetch_authenticated_yt_channel(http: httpx.Client, access_token: str) -> dict[str, str]:
    resp = http.get(
        YT_CHANNELS_URL,
        params={"part": "snippet,status", "mine": "true"},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Không thể xác minh danh tính kênh YouTube (HTTP {resp.status_code}): {resp.text[:300]}")
    items = resp.json().get("items") or []
    if not items:
        raise WrongChannelError("Tài khoản Google này chưa tạo kênh YouTube nào (`items` trống)!")
    snip = items[0].get("snippet") or {}
    st = items[0].get("status") or {}
    return {
        "yt_channel_id": str(items[0].get("id") or "").strip(),
        "yt_channel_title": str(snip.get("title") or "").strip(),
        "yt_custom_url": normalize_yt_handle(str(snip.get("customUrl") or "")),
        "long_uploads_status": str(st.get("longUploadsStatus") or "").strip().lower(),
    }


def assert_channel_long_upload_capable(live_yt_info: dict[str, str], duration_sec: float) -> None:
    """Block uploading >15-minute MP4s when YouTube Intermediate features (phone verification) are not yet enabled."""
    dur = float(duration_sec or 0.0)
    long_st = str(live_yt_info.get("long_uploads_status") or "").strip().lower()
    if dur > 900.0 and long_st in ("eligible", "disallowed"):
        uc = live_yt_info.get("yt_channel_id") or ""
        title = live_yt_info.get("yt_channel_title") or uc
        raise ChannelFeatureVerificationRequiredError(
            f"⛔ CHẶN UPLOAD VIDEO > 15 PHÚT ({dur / 60.0:.1f}p): Kênh `{title}` ({uc}) đang ở trạng thái "
            f"`longUploadsStatus='{long_st}'` (chưa xác minh số điện thoại / Intermediate features trên YouTube Studio). "
            f"YouTube sẽ tự động xóa video > 15 phút và chặn gắn Thumbnail tùy chỉnh (HTTP 403). "
            f"Hãy mở https://studio.youtube.com/channel/{uc} -> Settings -> Channel -> Feature eligibility -> "
            f"Intermediate features (Verify phone number) 1 lần rồi chạy lại."
        )


def _language_matches(actual: str, expected: str) -> bool:
    exp = (expected or "").strip().lower().replace("_", "-")
    act = (actual or "").strip().lower().replace("_", "-")
    if not exp:
        return True
    if not act:
        return False
    return act == exp or act.split("-")[0] == exp.split("-")[0]


def _parse_iso_utc_ts(raw: str) -> float | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.timestamp()
    except ValueError:
        return None


def check_live_channel_duplicates(
    http: httpx.Client,
    access_token: str,
    *,
    target_title: str,
    target_publish_at: str = "",
    max_recent: int = 15,
) -> list[dict[str, str]]:
    """
    Live YouTube API pre-upload guard: detects duplicate title or colliding scheduled
    publishAt slot already sitting on the authenticated channel (e.g., from a previous
    partial failure or manual Studio upload not recorded in local publish_hub.db).
    """
    headers = {"Authorization": f"Bearer {access_token}"}
    ch_resp = http.get(
        YT_CHANNELS_URL,
        params={"part": "contentDetails", "mine": "true"},
        headers=headers,
    )
    if ch_resp.status_code != 200:
        return []
    ch_items = ch_resp.json().get("items") or []
    if not ch_items:
        return []
    uploads_pl = (
        (ch_items[0].get("contentDetails") or {})
        .get("relatedPlaylists", {})
        .get("uploads", "")
    )
    if not uploads_pl:
        return []

    pl_resp = http.get(
        YT_PLAYLIST_ITEMS_URL,
        params={"part": "contentDetails", "playlistId": uploads_pl, "maxResults": max(1, min(50, max_recent))},
        headers=headers,
    )
    if pl_resp.status_code != 200:
        return []
    vid_ids = [
        str((it.get("contentDetails") or {}).get("videoId") or "").strip()
        for it in (pl_resp.json().get("items") or [])
    ]
    vid_ids = [v for v in vid_ids if v]
    if not vid_ids:
        return []

    v_resp = http.get(
        YT_VIDEOS_URL,
        params={"part": "snippet,status", "id": ",".join(vid_ids)},
        headers=headers,
    )
    if v_resp.status_code != 200:
        return []

    norm_target_title = (target_title or "").strip().casefold()
    target_ts = _parse_iso_utc_ts(target_publish_at)
    conflicts: list[dict[str, str]] = []
    for item in v_resp.json().get("items") or []:
        vid = str(item.get("id") or "").strip()
        snip = item.get("snippet") or {}
        st = item.get("status") or {}
        if str(st.get("uploadStatus") or "").lower() == "deleted":
            continue
        live_title = str(snip.get("title") or "").strip()
        live_pub_at = str(st.get("publishAt") or "").strip()

        if norm_target_title and live_title.casefold() == norm_target_title:
            conflicts.append(
                {
                    "reason": "duplicate_title",
                    "video_id": vid,
                    "title": live_title,
                    "privacy": str(st.get("privacyStatus") or ""),
                    "publish_at": live_pub_at,
                }
            )
            continue

        if target_ts is not None and live_pub_at:
            live_ts = _parse_iso_utc_ts(live_pub_at)
            if live_ts is not None and abs(live_ts - target_ts) <= 300.0:
                conflicts.append(
                    {
                        "reason": "duplicate_publish_slot",
                        "video_id": vid,
                        "title": live_title,
                        "privacy": str(st.get("privacyStatus") or ""),
                        "publish_at": live_pub_at,
                    }
                )
    return conflicts


def verify_and_fix_live_video_language(
    http: httpx.Client,
    access_token: str,
    video_id: str,
    expected_lang: str,
) -> dict[str, Any]:
    """
    Post-upload guard: verify live `defaultLanguage` and `defaultAudioLanguage` on YouTube
    and immediately patch them if YouTube/Studio defaulted to `en-US` or another locale.
    """
    exp = (expected_lang or "").strip()
    if not video_id or not exp:
        return {"checked": False, "fixed": False}
    headers = {"Authorization": f"Bearer {access_token}"}
    resp = http.get(
        YT_VIDEOS_URL,
        params={"part": "snippet", "id": video_id},
        headers=headers,
    )
    if resp.status_code != 200:
        return {"checked": False, "fixed": False, "warning": f"HTTP {resp.status_code} khi kiểm tra ngôn ngữ live."}
    items = resp.json().get("items") or []
    if not items:
        return {"checked": False, "fixed": False, "warning": f"Không tìm thấy video `{video_id}` khi kiểm tra ngôn ngữ."}

    snip = items[0].get("snippet") or {}
    cur_lang = str(snip.get("defaultLanguage") or "")
    cur_audio = str(snip.get("defaultAudioLanguage") or "")
    if _language_matches(cur_lang, exp) and _language_matches(cur_audio, exp):
        return {
            "checked": True,
            "fixed": False,
            "defaultLanguage": cur_lang,
            "defaultAudioLanguage": cur_audio,
        }

    keep_keys = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")
    patched_snip = {k: snip[k] for k in keep_keys if k in snip}
    patched_snip["defaultLanguage"] = exp
    patched_snip["defaultAudioLanguage"] = exp
    put_resp = http.put(
        YT_VIDEOS_URL,
        params={"part": "snippet"},
        headers=headers,
        json={"id": video_id, "snippet": patched_snip},
    )
    if put_resp.status_code == 200:
        out_snip = put_resp.json().get("snippet") or {}
        return {
            "checked": True,
            "fixed": True,
            "previous_defaultLanguage": cur_lang,
            "previous_defaultAudioLanguage": cur_audio,
            "defaultLanguage": str(out_snip.get("defaultLanguage") or exp),
            "defaultAudioLanguage": str(out_snip.get("defaultAudioLanguage") or exp),
        }
    return {
        "checked": True,
        "fixed": False,
        "defaultLanguage": cur_lang,
        "defaultAudioLanguage": cur_audio,
        "warning": f"Không thể tự vá ngôn ngữ `{cur_audio or '-'}` -> `{exp}` (HTTP {put_resp.status_code}).",
    }


def verify_oauth_matches_channel_binding(
    con: sqlite3.Connection,
    channel_id: str,
    live_yt_info: dict[str, str],
) -> None:
    """
    HARD GUARD against uploading to the wrong YouTube channel:
      1. If `live_yt_info['yt_channel_id']` is already locked to a DIFFERENT `channel_id`, abort immediately!
      2. If `channel_id` already has a `bound_yt_channel_id` and it differs from `live_yt_info`, abort immediately!
      3. If `channel_id` has not locked a `UC...` ID yet, auto-lock it now so future uploads are permanently protected.
    """
    live_uc = live_yt_info.get("yt_channel_id") or ""
    live_title = live_yt_info.get("yt_channel_title") or ""
    live_handle = live_yt_info.get("yt_custom_url") or ""
    if not live_uc:
        raise WrongChannelError("Không đọc được mã kênh UC... từ tài khoản YouTube đang kết nối!")

    other = con.execute(
        "SELECT channel_id, bound_yt_title FROM channel_bindings WHERE bound_yt_channel_id = ? AND channel_id != ?",
        (live_uc, channel_id),
    ).fetchone()
    if other:
        log_audit_event(
            con,
            "blocked_wrong_channel",
            f"OAuth UC `{live_uc}` ({live_title}) thuộc kênh `{other['channel_id']}`, chặn dùng cho `{channel_id}`!",
            channel_id=channel_id,
        )
        raise WrongChannelError(
            f"⛔ CHẶN ĐĂNG SAI KÊNH: Tài khoản YouTube đang đăng nhập là `{live_title}` ({live_uc}), "
            f"vốn thuộc về kênh `{other['channel_id']}` — KHÔNG PHẢI kênh `{channel_id}`!"
        )

    cfgs = load_all_channel_configs()
    binding = get_channel_binding(con, channel_id, cfg=cfgs.get(channel_id))
    expected_uc = (binding.get("bound_yt_channel_id") or "").strip()
    if expected_uc and expected_uc != live_uc:
        log_audit_event(
            con,
            "blocked_wrong_channel",
            f"Kênh `{channel_id}` yêu cầu UC `{expected_uc}`, nhưng token đang trỏ tới `{live_uc}` ({live_title})!",
            channel_id=channel_id,
        )
        raise WrongChannelError(
            f"⛔ CHẶN ĐĂNG SAI KÊNH: Kênh `{channel_id}` đã khóa cứng với mã `{expected_uc}` "
            f"({binding.get('bound_yt_title')}), nhưng token hiện tại lại thuộc kênh `{live_title}` ({live_uc})!"
        )

    if not expected_uc:
        upsert_channel_binding(
            con,
            channel_id,
            {
                "bound_yt_channel_id": live_uc,
                "bound_yt_title": live_title or binding.get("bound_yt_title", ""),
                "bound_yt_handle": live_handle or binding.get("bound_yt_handle", ""),
            },
            cfg=cfgs.get(channel_id),
        )


def open_url_in_bound_browser(url: str, channel_id: str, db_path: Path = DEFAULT_PUBLISH_DB) -> dict[str, str]:
    """
    Launch `url` directly inside the browser (Brave vs Chrome + optional profile directory)
    bound to `channel_id` in `channel_bindings`, avoiding Windows default-browser misrouting.
    """
    label = ""
    try:
        con = get_publish_db(db_path)
        try:
            cfgs = load_all_channel_configs()
            b = get_channel_binding(con, channel_id, cfg=cfgs.get(channel_id))
            label = str(b.get("chrome_profile_label") or "").strip()
        finally:
            con.close()
    except Exception:
        pass

    low = label.lower()
    prof_match = re.search(r"\[([^\]]+)\]", label)
    prof_dir = prof_match.group(1).strip() if prof_match else ""

    if "brave" in low:
        brave_cands = [
            Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
            Path(r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "BraveSoftware" / "Brave-Browser" / "Application" / "brave.exe",
        ]
        for exe in brave_cands:
            if exe.is_file():
                cmd = [str(exe)]
                if prof_dir:
                    cmd.append(f"--profile-directory={prof_dir}")
                cmd.append(url)
                subprocess.Popen(cmd)
                return {"browser": "Brave", "exe": str(exe), "label": label}

    if "chrome" in low or prof_dir:
        chrome_cands = [
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
            Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for exe in chrome_cands:
            if exe.is_file():
                cmd = [str(exe)]
                if prof_dir:
                    cmd.append(f"--profile-directory={prof_dir}")
                cmd.append(url)
                subprocess.Popen(cmd)
                return {"browser": "Chrome", "exe": str(exe), "label": label}

    webbrowser.open(url)
    return {"browser": "SystemDefault", "exe": "", "label": label}


def extract_bound_email_hint(channel_id: str, db_path: Path = DEFAULT_PUBLISH_DB) -> str:
    try:
        con = get_publish_db(db_path)
        try:
            cfgs = load_all_channel_configs()
            b = get_channel_binding(con, channel_id, cfg=cfgs.get(channel_id))
            label = str(b.get("chrome_profile_label") or "")
            m = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", label)
            return m.group(0) if m else ""
        finally:
            con.close()
    except Exception:
        return ""


def run_upload_oauth_login(
    channel_id: str,
    client_secrets_path: Path = DEFAULT_CLIENT_SECRETS,
    port: int = 8766,
) -> dict[str, Any]:
    client = _load_client_config(client_secrets_path)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    state_expected = secrets.token_urlsafe(24)
    redirect_uri = f"http://127.0.0.1:{port}/callback"
    captured: dict[str, str] = {}

    class _OAuthCallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(204)
                self.end_headers()
                return
            qs = parse_qs(parsed.query)
            req_state = (qs.get("state") or [""])[0]
            if "error" in qs:
                captured["error"] = qs["error"][0]
                if req_state:
                    captured["state"] = req_state
            elif "code" in qs and req_state == state_expected:
                captured["code"] = qs["code"][0]
                captured["state"] = req_state
            else:
                # Ignore stale/reloaded /callback tabs from previous runs
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    "<html><body style='background:#0D1117;color:#F0F6FC;font-family:sans-serif;padding:2.5rem'>"
                    "<h2>Tab OAuth cũ đã hết hạn — vui lòng tiếp tục ở tab mới vừa mở.</h2></body></html>".encode("utf-8")
                )
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = (
                f"Đã nhận mã ủy quyền cho kênh '{channel_id}'! Hệ thống đang đối chiếu chống nhầm kênh..."
                if "error" not in captured
                else f"Lỗi xác thực OAuth: {captured['error']}"
            )
            html = (
                "<html><body style='background:#0D1117;color:#F0F6FC;font-family:sans-serif;padding:2.5rem'>"
                f"<h2>{msg}</h2></body></html>"
            )
            self.wfile.write(html.encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    auth_params = {
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(UPLOAD_SCOPES),
        "access_type": "offline",
        "prompt": "consent select_account",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state_expected,
    }
    email_hint = extract_bound_email_hint(channel_id)
    if email_hint:
        auth_params["login_hint"] = email_hint
    auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(auth_params)}"

    server = ThreadingHTTPServer(("127.0.0.1", port), _OAuthCallbackHandler)
    launched = open_url_in_bound_browser(auth_url, channel_id)
    console.print(
        f"[bold cyan]Mở trình duyệt `{launched['browser']}` ({launched['label'] or 'default'}) cấp quyền Upload cho kênh '{channel_id}':[/bold cyan]\n{auth_url}"
    )
    deadline = time.monotonic() + 180.0
    try:
        while "code" not in captured and "error" not in captured:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            server.timeout = min(2.0, remaining)
            server.handle_request()
    finally:
        server.server_close()

    if "error" in captured:
        raise RuntimeError(f"OAuth bị từ chối: {captured['error']}")
    if captured.get("state") != state_expected or not captured.get("code"):
        raise RuntimeError("Không nhận được mã ủy quyền OAuth hợp lệ trong thời gian chờ.")

    with httpx.Client(timeout=30.0) as http:
        resp = http.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "code": captured["code"],
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )
        resp.raise_for_status()
        tok = resp.json()
        live_yt = _fetch_authenticated_yt_channel(http, tok["access_token"])

    # Verify against channel_bindings BEFORE saving token so wrong-account login is rejected!
    con = get_publish_db()
    try:
        verify_oauth_matches_channel_binding(con, channel_id, live_yt)
    finally:
        con.close()

    now_ts = int(time.time())
    saved = {
        "channel_id": channel_id,
        "yt_channel_id": live_yt["yt_channel_id"],
        "yt_channel_title": live_yt["yt_channel_title"],
        "yt_custom_url": live_yt["yt_custom_url"],
        "access_token": tok["access_token"],
        "refresh_token": tok.get("refresh_token", ""),
        "token_type": tok.get("token_type", "Bearer"),
        "scope": tok.get("scope", " ".join(UPLOAD_SCOPES)),
        "expires_at": now_ts + int(tok.get("expires_in", 3500)) - 60,
        "authorized_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    tp = upload_token_path(channel_id)
    tp.write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
    return saved


def get_valid_upload_token(
    channel_id: str,
    client_secrets_path: Path = DEFAULT_CLIENT_SECRETS,
) -> tuple[str, dict[str, Any]]:
    tp = upload_token_path(channel_id)
    if not tp.is_file():
        raise FileNotFoundError(
            f"Kênh '{channel_id}' chưa đăng nhập OAuth Upload.\n"
            f"Hãy chạy: python src/studio_pipeline.py publish-hub oauth-login --channel {channel_id}"
        )
    tok = json.loads(tp.read_text(encoding="utf-8"))
    now_ts = int(time.time())
    if tok.get("access_token") and int(tok.get("expires_at", 0)) > now_ts:
        return str(tok["access_token"]), tok

    refresh_tok = tok.get("refresh_token")
    if not refresh_tok:
        raise RuntimeError(f"Token OAuth của kênh '{channel_id}' thiếu refresh_token. Hãy chạy lại oauth-login.")

    client = _load_client_config(client_secrets_path)
    with httpx.Client(timeout=25.0) as http:
        resp = http.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": client["client_id"],
                "client_secret": client["client_secret"],
                "refresh_token": refresh_tok,
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        refreshed = resp.json()

    tok["access_token"] = refreshed["access_token"]
    tok["expires_at"] = now_ts + int(refreshed.get("expires_in", 3500)) - 60
    if refreshed.get("refresh_token"):
        tok["refresh_token"] = refreshed["refresh_token"]
    tp.write_text(json.dumps(tok, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(tok["access_token"]), tok


# ---------------------------------------------------------------------------
# YouTube Data API v3 Resumable Video + Thumbnail + SRT Captions Uploader
# ---------------------------------------------------------------------------


def build_youtube_api_video_resource(
    payload: dict[str, Any],
    *,
    privacy_mode: str = "private",
    publish_at_raw: str = "",
    title_index: int | None = None,
    category_id: str = "",
    contains_synthetic_media: bool | None = None,
) -> dict[str, Any]:
    titles = payload["title_options"]
    idx = payload["selected_title_index"] if title_index is None else title_index
    if not (0 <= idx < len(titles)):
        idx = 0
    title = titles[idx] if titles else payload["selected_title"]
    description = payload["description"]
    tags = payload["youtube_tags"]
    lang = payload["language"] or "vi"
    cat = (category_id or payload["category_id"] or "27").strip()
    synth = payload["contains_synthetic_media"] if contains_synthetic_media is None else bool(contains_synthetic_media)

    mode = (privacy_mode or "private").strip().lower()
    rfc_publish_at = ""
    if mode == "scheduled":
        if not publish_at_raw:
            raise ValueError("Chế độ 'scheduled' yêu cầu truyền mốc thời gian hẹn giờ (`publish_at`).")
        rfc_publish_at = normalize_rfc3339_publish_at(publish_at_raw)
        api_privacy = "private"
    elif mode in ("private", "unlisted", "public"):
        api_privacy = mode
    else:
        raise ValueError(f"Chế độ hiển thị không hợp lệ: {privacy_mode}")

    snippet: dict[str, Any] = {
        "title": title,
        "description": description,
        "categoryId": cat,
        "defaultLanguage": lang,
        "defaultAudioLanguage": lang,
    }
    if tags:
        snippet["tags"] = tags

    status_obj: dict[str, Any] = {
        "privacyStatus": api_privacy,
        "selfDeclaredMadeForKids": bool(payload.get("made_for_kids", False)),
        "containsSyntheticMedia": synth,
    }
    if rfc_publish_at:
        status_obj["publishAt"] = rfc_publish_at

    return {"snippet": snippet, "status": status_obj}


def _upload_resumable_mp4(
    http: httpx.Client,
    access_token: str,
    mp4_path: Path,
    video_resource: dict[str, Any],
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    total_bytes = mp4_path.stat().st_size
    if total_bytes <= 0:
        raise ValueError(f"File MP4 rỗng (0 bytes): {mp4_path}")

    init_headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(total_bytes),
        "X-Upload-Content-Type": "video/mp4",
    }
    init_resp = http.post(
        YT_UPLOAD_VIDEOS_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers=init_headers,
        content=json.dumps(video_resource, ensure_ascii=False).encode("utf-8"),
    )
    if init_resp.status_code not in (200, 201):
        raise RuntimeError(
            f"Khởi tạo phiên upload YouTube thất bại (HTTP {init_resp.status_code}): {init_resp.text[:500]}"
        )
    upload_url = init_resp.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube Data API không trả về header Location cho resumable upload.")

    offset = 0
    with mp4_path.open("rb") as fh:
        while offset < total_bytes:
            fh.seek(offset)
            chunk = fh.read(CHUNK_SIZE_BYTES)
            if not chunk:
                break
            end_byte = offset + len(chunk) - 1
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Content-Length": str(len(chunk)),
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {offset}-{end_byte}/{total_bytes}",
            }

            resp: httpx.Response | None = None
            for attempt in range(4):
                try:
                    resp = http.put(upload_url, headers=headers, content=chunk, timeout=180.0)
                    if resp.status_code in (200, 201, 308):
                        break
                    if resp.status_code in (500, 502, 503, 504) and attempt < 3:
                        time.sleep(2 ** attempt)
                        continue
                    raise RuntimeError(
                        f"Lỗi đẩy chunk {offset}-{end_byte} (HTTP {resp.status_code}): {resp.text[:450]}"
                    )
                except httpx.TransportError as exc:
                    if attempt >= 3:
                        raise RuntimeError(f"Mất kết nối khi upload chunk {offset}: {exc}") from exc
                    time.sleep(2 ** attempt)

            assert resp is not None
            if resp.status_code in (200, 201):
                if progress_cb:
                    progress_cb(total_bytes, total_bytes, "Đã tải xong MP4 lên máy chủ YouTube")
                return resp.json()

            range_hdr = resp.headers.get("Range") or ""
            offset = (int(range_hdr.split("-")[-1]) + 1) if "-" in range_hdr else (end_byte + 1)
            if progress_cb:
                pct = int(round(offset * 100 / total_bytes))
                progress_cb(offset, total_bytes, f"Đang tải MP4 ({pct}%)")

    raise RuntimeError("Upload kết thúc nhưng không nhận được phản hồi hoàn tất (HTTP 200/201) từ YouTube.")


def _wait_for_video_processing(
    http: httpx.Client,
    access_token: str,
    video_id: str,
    *,
    timeout_s: float = SHORT_THUMB_PROCESSING_TIMEOUT_S,
    poll_interval_s: float = SHORT_THUMB_PROCESSING_POLL_S,
    progress_cb: Any = None,
) -> tuple[bool, str]:
    """Wait until YouTube finishes processing a Short before calling thumbnails.set.

    For YouTube Shorts, calling thumbnails.set while processingStatus != 'succeeded'
    can return HTTP 200 OK yet silently fail to apply the custom thumbnail.
    """
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    started = time.monotonic()
    last_status = "unknown"

    while True:
        try:
            resp = http.get(
                YT_VIDEOS_URL,
                params={"part": "processingDetails", "id": video_id},
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=30.0,
            )
            if resp.status_code == 200:
                items = resp.json().get("items") or []
                if items:
                    proc = items[0].get("processingDetails") or {}
                    status = str(proc.get("processingStatus") or "").strip().lower()
                    if status:
                        last_status = status
                    if status == "succeeded":
                        return True, "succeeded"
                    if status in ("failed", "terminated"):
                        return False, status
        except Exception:
            pass

        now = time.monotonic()
        if now >= deadline:
            return False, last_status

        elapsed = int(round(now - started))
        if progress_cb:
            progress_cb(
                100,
                100,
                f"Đang đợi YouTube xử lý xong Short trước khi gắn ảnh bìa ({elapsed}s, trạng thái: {last_status})...",
            )
        time.sleep(min(float(poll_interval_s), max(0.1, deadline - now)))


def _upload_custom_thumbnail(http: httpx.Client, access_token: str, video_id: str, thumb_path: Path) -> dict[str, Any]:
    mime, _ = mimetypes.guess_type(str(thumb_path))
    img_bytes = thumb_path.read_bytes()
    resp = http.post(
        YT_UPLOAD_THUMBNAILS_URL,
        params={"videoId": video_id, "uploadType": "media"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": mime or "image/jpeg",
            "Content-Length": str(len(img_bytes)),
        },
        content=img_bytes,
        timeout=60.0,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Gắn thumbnail thất bại (HTTP {resp.status_code}): {resp.text[:350]}")
    return resp.json()


def _upload_srt_caption(
    http: httpx.Client,
    access_token: str,
    video_id: str,
    srt_path: Path,
    language: str,
) -> dict[str, Any]:
    boundary = f"svp_caption_{uuid.uuid4().hex}"
    meta_json = json.dumps(
        {"snippet": {"videoId": video_id, "language": language or "vi", "name": "", "isDraft": False}},
        ensure_ascii=False,
    ).encode("utf-8")
    srt_bytes = srt_path.read_bytes()
    body = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode("utf-8")
        + meta_json
        + f"\r\n--{boundary}\r\nContent-Type: application/x-subrip; charset=UTF-8\r\n\r\n".encode("utf-8")
        + srt_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    resp = http.post(
        YT_UPLOAD_CAPTIONS_URL,
        params={"part": "snippet", "uploadType": "multipart"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
            "Content-Length": str(len(body)),
        },
        content=body,
        timeout=60.0,
    )
    if resp.status_code not in (200, 201):
        raise RuntimeError(f"Tải phụ đề .srt thất bại (HTTP {resp.status_code}): {resp.text[:350]}")
    return resp.json()


def set_channel_branding_watermark(
    channel_id: str,
    watermark_png: Path | None = None,
    *,
    offset_ms: int = 0,
) -> dict[str, Any]:
    """
    Upload the channel's standout 150x150 circular logo PNG (`assets/<channel_id>/watermark_150x150.png`)
    to YouTube Data API v3 `watermarks.set`, activating the clickable floating corner Subscribe button
    across all videos on the live YouTube channel.
    """
    from subscribe_badge import render_youtube_watermark_150_png, resolve_subscribe_badge_config

    cfgs = load_all_channel_configs()
    dna = cfgs.get(channel_id) or {}
    bcfg = resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=channel_id)

    if watermark_png is None:
        wm_rel = str(((dna.get("visual_and_editing_rules") or {}).get("subscribe_corner_badge") or {}).get("watermark_path") or "")
        watermark_png = (ROOT_DIR / wm_rel) if wm_rel else (ROOT_DIR / "assets" / channel_id / "watermark_150x150.png")

    if not watermark_png.is_file():
        render_youtube_watermark_150_png(watermark_png, channel_id, accent_color=str(bcfg.get("accent_color") or "#F59E0B"))

    access_token, _ = get_valid_upload_token(channel_id)
    with httpx.Client(timeout=60.0) as http:
        live_yt = _fetch_authenticated_yt_channel(http, access_token)
        con = get_publish_db()
        try:
            verify_oauth_matches_channel_binding(con, channel_id, live_yt)
        finally:
            con.close()

        live_uc = live_yt["yt_channel_id"]
        boundary = f"svp_wm_{uuid.uuid4().hex}"
        meta_json = json.dumps(
            {
                "timing": {"type": "offsetFromStart", "offsetMs": max(0, int(offset_ms))},
                "position": {"type": "corner", "cornerPosition": "bottomRight"},
                "targetChannelId": live_uc,
            },
            ensure_ascii=False,
        ).encode("utf-8")
        png_bytes = watermark_png.read_bytes()
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode("utf-8")
            + meta_json
            + f"\r\n--{boundary}\r\nContent-Type: image/png\r\n\r\n".encode("utf-8")
            + png_bytes
            + f"\r\n--{boundary}--\r\n".encode("utf-8")
        )
        resp = http.post(
            YT_UPLOAD_WATERMARKS_URL,
            params={"channelId": live_uc, "uploadType": "multipart"},
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": f"multipart/related; boundary={boundary}",
                "Content-Length": str(len(body)),
            },
            content=body,
        )
        if resp.status_code not in (200, 201, 204):
            raise RuntimeError(f"Cập nhật YouTube Branding Watermark thất bại (HTTP {resp.status_code}): {resp.text[:350]}")

    return {
        "ok": True,
        "channel_id": channel_id,
        "yt_channel_id": live_yt["yt_channel_id"],
        "yt_channel_title": live_yt["yt_channel_title"],
        "watermark_path": str(watermark_png.resolve()),
        "status_code": resp.status_code,
    }


def retry_missing_custom_thumbnails(
    channel_id: str,
    *,
    video_id_override: str = "",
    thumb_path_override: Path | None = None,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Retry setting custom thumbnails via YouTube Data API v3 for uploaded/scheduled videos missing them."""
    access_token, _ = get_valid_upload_token(channel_id)
    con = get_publish_db(db_path)
    try:
        all_eps = scan_all_episodes(con, channel_filter=channel_id, only_with_mp4=False)
    finally:
        con.close()

    attempts: list[dict[str, Any]] = []
    with httpx.Client(timeout=60.0) as http:
        live_yt = _fetch_authenticated_yt_channel(http, access_token)
        con = get_publish_db(db_path)
        try:
            verify_oauth_matches_channel_binding(con, channel_id, live_yt)
        finally:
            con.close()

        if video_id_override and thumb_path_override:
            if not thumb_path_override.is_file():
                raise FileNotFoundError(f"Không tìm thấy file thumbnail: {thumb_path_override}")
            try:
                _upload_custom_thumbnail(http, access_token, video_id_override, thumb_path_override)
                attempts.append({"video_id": video_id_override, "thumb": str(thumb_path_override), "ok": True})
            except Exception as exc:
                attempts.append({"video_id": video_id_override, "thumb": str(thumb_path_override), "ok": False, "error": str(exc)})
            return {"ok": all(a["ok"] for a in attempts), "channel_id": channel_id, "attempts": attempts}

        for ep in all_eps:
            pub = ep.get("publication") or {}
            vid = str(pub.get("youtube_video_id") or "").strip()
            chk = pub.get("checklist") if isinstance(pub.get("checklist"), dict) else {}
            tpath_str = str(ep.get("selected_thumb_path") or "").strip()
            if not vid or not tpath_str or chk.get("thumbnail_uploaded"):
                continue
            tpath = Path(tpath_str)
            if not tpath.is_file():
                continue
            try:
                _upload_custom_thumbnail(http, access_token, vid, tpath)
                con = get_publish_db(db_path)
                try:
                    upsert_publication_record(
                        con,
                        episode_key=ep["episode_key"],
                        channel_id=channel_id,
                        episode_slug=ep["episode_slug"],
                        stream_type=ep["stream_type"],
                        updates={"checklist": {"thumbnail_uploaded": True}, "last_error": ""},
                    )
                finally:
                    con.close()
                attempts.append({"episode_key": ep["episode_key"], "video_id": vid, "thumb": tpath.name, "ok": True})
            except Exception as exc:
                attempts.append({"episode_key": ep["episode_key"], "video_id": vid, "thumb": tpath.name, "ok": False, "error": str(exc)})

    return {
        "ok": all(a["ok"] for a in attempts),
        "channel_id": channel_id,
        "yt_channel_id": live_yt["yt_channel_id"],
        "long_uploads_status": live_yt.get("long_uploads_status", ""),
        "attempted_count": len(attempts),
        "attempts": attempts,
    }


def cmd_retry_thumbnails(args: argparse.Namespace) -> int:
    t_override = Path(args.thumb).resolve() if getattr(args, "thumb", "") else None
    res = retry_missing_custom_thumbnails(
        args.channel,
        video_id_override=str(getattr(args, "video_id", "") or "").strip(),
        thumb_path_override=t_override,
    )
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        console.print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res.get("ok") else 1


def cmd_set_watermark(args: argparse.Namespace) -> int:
    targets: list[str] = []
    if getattr(args, "all_oauth", False):
        if UPLOAD_TOKENS_DIR.is_dir():
            for tp in sorted(UPLOAD_TOKENS_DIR.glob("*.json")):
                cid = tp.stem
                if cid not in {"kosmos_nauka_pl", "kosmos_wissen_de"}:
                    targets.append(cid)
    elif args.channel:
        targets.append(args.channel.strip())
    else:
        console.print("[red]Hãy truyền `--channel <id>` hoặc `--all-oauth`.[/red]")
        return 2

    results: list[dict[str, Any]] = []
    rc = 0
    for cid in targets:
        try:
            res = set_channel_branding_watermark(
                cid,
                watermark_png=Path(args.png).resolve() if getattr(args, "png", "") else None,
            )
            results.append(res)
            if not getattr(args, "json", False):
                console.print(
                    f"[green]✔ Đã cài Logo Đăng Ký Nổi (YouTube Branding Watermark) cho `{cid}` "
                    f"→ {res['yt_channel_title']} ({res['yt_channel_id']}) [{Path(res['watermark_path']).name}][/green]"
                )
        except Exception as exc:
            rc = 1
            results.append({"ok": False, "channel_id": cid, "error": str(exc)})
            if not getattr(args, "json", False):
                console.print(f"[yellow]⚠ `{cid}`: {exc}[/yellow]")

    if getattr(args, "json", False):
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return rc


def find_episode_payload(con: sqlite3.Connection, plan_path: Path) -> dict[str, Any]:
    """Payload for one plan, with cross-episode safety guards computed against the whole inventory."""
    resolved_plan = str(plan_path.resolve())
    all_eps = scan_all_episodes(con)
    payload = next((e for e in all_eps if e["plan_path"] == resolved_plan), None)
    if payload is None:
        tmp = build_publish_payload(plan_path, db_con=con)
        rec = get_publication_record(con, tmp["episode_key"])
        payload = build_publish_payload(plan_path, pub_record=rec, db_con=con)
        _attach_cross_episode_safety_guards([payload, *all_eps])
    return payload


def check_upload_approval(plan_path: Path, *, db_path: Path | None = None) -> dict[str, Any]:
    """Read-only: review state of the stream behind `plan_path` (never uploads)."""
    con = get_publish_db(db_path)
    try:
        payload = find_episode_payload(con, plan_path)
        cfg = load_all_channel_configs().get(payload["channel_id"])
        state = get_review_state(con, payload, cfg)
    finally:
        con.close()
    return {"episode_key": payload["episode_key"], "channel_id": payload["channel_id"], **state}


def prepare_validated_upload_context(
    plan_path: Path,
    *,
    privacy_mode: str = "private",
    publish_at_raw: str = "",
    title_index: int | None = None,
    thumb_name: str = "",
    category_id: str = "",
    contains_synthetic_media: bool | None = None,
    force_despite_audit_errors: bool = False,
    allow_reupload: bool = False,
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Run all hard safety, anti-duplicate, language/thumbnail & metadata guards before uploading."""
    resolved_plan = str(plan_path.resolve())
    con = get_publish_db(db_path)
    try:
        all_eps = scan_all_episodes(con)
        payload = next((e for e in all_eps if e["plan_path"] == resolved_plan), None)
        if payload is None:
            tmp = build_publish_payload(plan_path, db_con=con)
            rec = get_publication_record(con, tmp["episode_key"])
            payload = build_publish_payload(plan_path, pub_record=rec, db_con=con)
            _attach_cross_episode_safety_guards([payload, *all_eps])

        ep_key = payload["episode_key"]
        cid = payload["channel_id"]
        ep_slug = payload["episode_slug"]
        st = payload["stream_type"]
        sg = payload["safety_guard"]

        # 1. HARD GUARD: Folder vs script_plan channel mismatch or paused channel
        if sg["channel_mismatch_reasons"]:
            reason = "; ".join(sg["channel_mismatch_reasons"])
            log_audit_event(con, "blocked_wrong_channel", reason, channel_id=cid, episode_key=ep_key)
            raise WrongChannelError(f"⛔ CHẶN ĐĂNG SAI KÊNH: {reason}")

        # 2. HARD GUARD: Already uploaded/published or duplicate MP4 binary fingerprint!
        if sg["already_uploaded"] and not allow_reupload:
            msg = (
                f"⛔ CHẶN ĐĂNG TRÙNG: Tập `{ep_key}` đã ở trạng thái `{payload['publication']['publish_status']}` "
                f"({payload['publication']['youtube_url'] or 'đã tải lên'}). Truyền `--allow-reupload` nếu thực sự muốn tải lại."
            )
            log_audit_event(con, "blocked_duplicate", msg, channel_id=cid, episode_key=ep_key)
            raise DuplicateUploadError(msg)

        if sg["duplicate_mp4_of"] and not allow_reupload:
            dup_str = ", ".join(sg["duplicate_mp4_of"])
            msg = f"⛔ CHẶN ĐĂNG TRÙNG FILE VIDEO MP4: Nội dung nhị phân file MP4 trùng khít với `{dup_str}`!"
            log_audit_event(con, "blocked_duplicate_mp4", msg, channel_id=cid, episode_key=ep_key)
            raise DuplicateUploadError(msg)

        if sg["duplicate_title_of"] and not allow_reupload:
            dup_t = ", ".join(sg["duplicate_title_of"])
            msg = f"⛔ CHẶN TRÙNG TIÊU ĐỀ ĐÃ ĐĂNG: Tiêu đề đang chọn trùng khít với `{dup_t}`!"
            log_audit_event(con, "blocked_duplicate_title", msg, channel_id=cid, episode_key=ep_key)
            raise DuplicateUploadError(msg)

        # 3. HARD GUARD: Language Purity, Copy-Paste Garbage, Thumbnail Dimensions & SEO Metadata
        param_errs = (payload.get("param_verification") or {}).get("errors") or []
        hard_errs = [*param_errs, *(payload["metadata_audit"]["hard_errors"] or [])]
        if hard_errs and not force_despite_audit_errors:
            log_audit_event(
                con,
                "blocked_param_or_language_error",
                "; ".join(hard_errs[:3]),
                channel_id=cid,
                episode_key=ep_key,
            )
            raise ValueError(
                "⛔ CHẶN UPLOAD DO LỖI NGÔN NGỮ / THUMBNAIL / THÔNG SỐ:\n  - "
                + "\n  - ".join(hard_errs)
            )

        cfgs = load_all_channel_configs()

        # 4. HARD GUARD: Human review gate (opt-in per channel / global). Approval is bound to the
        #    exact MP4 fingerprint + metadata digest (including effective category & synthetic-media overrides),
        #    so a re-render or post-approval metadata override needs re-approval.
        approval_payload = dict(payload)
        if category_id:
            approval_payload["category_id"] = str(category_id).strip()
        if contains_synthetic_media is not None:
            approval_payload["contains_synthetic_media"] = bool(contains_synthetic_media)
        try:
            assert_upload_approved(con, approval_payload, cfgs.get(cid), title_index=title_index, thumb_name=thumb_name)
        except ApprovalRequiredError as exc:
            log_audit_event(con, "blocked_awaiting_approval", str(exc), channel_id=cid, episode_key=ep_key)
            raise

        binding = get_channel_binding(con, cid, cfg=cfgs.get(cid))
    finally:
        con.close()

    if not payload["mp4_exists"]:
        raise FileNotFoundError(f"Chưa có file MP4 hoàn chỉnh cho tập `{ep_key}` tại {payload['stream_dir']}.")

    video_resource = build_youtube_api_video_resource(
        payload,
        privacy_mode=privacy_mode,
        publish_at_raw=publish_at_raw,
        title_index=title_index,
        category_id=category_id,
        contains_synthetic_media=contains_synthetic_media,
    )

    chosen_thumb_path: Path | None = None
    target_tname = thumb_name or payload["selected_thumb_name"]
    for t in payload["thumbnails"]:
        if t["name"] == target_tname:
            chosen_thumb_path = Path(t["path"])
            break
    if chosen_thumb_path is None and payload["selected_thumb_path"]:
        chosen_thumb_path = Path(payload["selected_thumb_path"])

    srt_file = Path(payload["srt_path"]) if payload["srt_exists"] else None

    return {
        "payload": payload,
        "binding": binding,
        "episode_key": ep_key,
        "channel_id": cid,
        "episode_slug": ep_slug,
        "stream_type": st,
        "video_resource": video_resource,
        "privacy_mode": (privacy_mode or "private").strip().lower(),
        "selected_title_index": payload["selected_title_index"] if title_index is None else title_index,
        "selected_thumb_name": thumb_name or payload["selected_thumb_name"],
        "mp4_file": Path(payload["mp4_path"]),
        "chosen_thumb_path": chosen_thumb_path if (chosen_thumb_path and chosen_thumb_path.is_file()) else None,
        "srt_file": srt_file if (srt_file and srt_file.is_file()) else None,
    }


def finalize_uploaded_episode_record(
    *,
    context: dict[str, Any],
    video_id: str,
    live_yt_channel_id: str,
    live_yt_channel_title: str,
    privacy_mode: str,
    scheduled_publish_at: str = "",
    thumb_uploaded: bool = False,
    srt_uploaded: bool = False,
    warnings: list[str] | None = None,
    upload_method: str = "youtube_api",
    db_path: Path | None = None,
) -> dict[str, Any]:
    """Persist final upload metadata, audit trail, and bidirectional channel DB sync."""
    payload = context["payload"]
    ep_key = context["episode_key"]
    cid = context["channel_id"]
    ep_slug = context["episode_slug"]
    st = context["stream_type"]

    mode_low = (privacy_mode or "private").strip().lower()
    final_status = {
        "scheduled": "scheduled",
        "public": "published",
        "unlisted": "uploaded_unlisted",
        "private": "uploaded_private",
    }.get(mode_low, "uploaded_private")

    yt_url = f"https://www.youtube.com/shorts/{video_id}" if st == "short" else f"https://youtu.be/{video_id}"
    studio_url = f"https://studio.youtube.com/video/{video_id}/edit"
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    sched_val = scheduled_publish_at or context["video_resource"]["status"].get("publishAt", "")

    con = get_publish_db(db_path)
    try:
        updated_rec = upsert_publication_record(
            con,
            episode_key=ep_key,
            channel_id=cid,
            episode_slug=ep_slug,
            stream_type=st,
            updates={
                "publish_status": final_status,
                "privacy_mode": mode_low,
                "scheduled_publish_at": sched_val,
                "selected_title_index": context["selected_title_index"],
                "selected_thumb_name": context["selected_thumb_name"],
                "category_id": context["video_resource"]["snippet"]["categoryId"],
                "contains_synthetic_media": context["video_resource"]["status"]["containsSyntheticMedia"],
                "youtube_video_id": video_id,
                "youtube_url": yt_url,
                "studio_url": studio_url,
                "uploaded_yt_channel_id": live_yt_channel_id,
                "mp4_fingerprint": payload["mp4_fingerprint"],
                "uploaded_at": now_iso,
                "checklist": {
                    "mp4_uploaded": True,
                    "thumbnail_uploaded": bool(thumb_uploaded),
                    "srt_uploaded": bool(srt_uploaded),
                    "upload_method": upload_method,
                },
                "last_error": "; ".join(w for w in (warnings or []) if w),
            },
        )
        log_audit_event(
            con,
            f"upload_completed_{upload_method}",
            f"method={upload_method}, status={final_status}, video_id={video_id}, uc={live_yt_channel_id or '-'}",
            channel_id=cid,
            episode_key=ep_key,
        )
        set_active_studio_episode(con, ep_key)
    finally:
        con.close()

    return {
        "youtube_video_id": video_id,
        "youtube_url": yt_url,
        "studio_url": studio_url,
        "publish_status": final_status,
        "yt_channel_id": live_yt_channel_id,
        "yt_channel_title": live_yt_channel_title,
        "upload_method": upload_method,
        "record": updated_rec,
    }


def execute_youtube_upload(
    plan_path: Path,
    *,
    privacy_mode: str = "private",
    publish_at_raw: str = "",
    title_index: int | None = None,
    thumb_name: str = "",
    category_id: str = "",
    contains_synthetic_media: bool | None = None,
    upload_thumbnail: bool = True,
    upload_captions: bool = True,
    force_despite_audit_errors: bool = False,
    allow_reupload: bool = False,
    client_secrets_path: Path = DEFAULT_CLIENT_SECRETS,
    db_path: Path | None = None,
    progress_cb: Callable[[int, int, str], None] | None = None,
) -> dict[str, Any]:
    ctx = prepare_validated_upload_context(
        plan_path,
        privacy_mode=privacy_mode,
        publish_at_raw=publish_at_raw,
        title_index=title_index,
        thumb_name=thumb_name,
        category_id=category_id,
        contains_synthetic_media=contains_synthetic_media,
        force_despite_audit_errors=force_despite_audit_errors,
        allow_reupload=allow_reupload,
        db_path=db_path,
    )
    payload = ctx["payload"]
    ep_key = ctx["episode_key"]
    cid = ctx["channel_id"]
    ep_slug = ctx["episode_slug"]
    st = ctx["stream_type"]
    video_resource = ctx["video_resource"]

    access_token, _tok_info = get_valid_upload_token(cid, client_secrets_path=client_secrets_path)

    try:
        with httpx.Client(timeout=120.0) as http:
            # 4. LIVE CHANNEL IDENTITY CHECK right before uploading bytes!
            live_yt = _fetch_authenticated_yt_channel(http, access_token)
            con = get_publish_db(db_path)
            try:
                verify_oauth_matches_channel_binding(con, cid, live_yt)
                try:
                    assert_channel_long_upload_capable(live_yt, float(payload.get("duration_sec") or 0.0))
                except ChannelFeatureVerificationRequiredError as feat_exc:
                    log_audit_event(
                        con,
                        "blocked_unverified_long_uploads",
                        str(feat_exc)[:400],
                        channel_id=cid,
                        episode_key=ep_key,
                    )
                    raise
                if not allow_reupload:
                    live_dups = check_live_channel_duplicates(
                        http,
                        access_token,
                        target_title=str(video_resource["snippet"].get("title") or ""),
                        target_publish_at=str(video_resource["status"].get("publishAt") or ""),
                    )
                    if live_dups:
                        first = live_dups[0]
                        msg = (
                            f"⛔ CHẶN ĐĂNG TRÙNG TRỰC TIẾP TRÊN YOUTUBE ({first['reason']}): "
                            f"Video `{first['video_id']}` (https://youtu.be/{first['video_id']}) đã tồn tại trên kênh "
                            f"với tiêu đề/khung giờ trùng (`{first['title'][:60]}` | publishAt={first['publish_at'] or '-'})."
                        )
                        log_audit_event(con, "blocked_live_duplicate", msg, channel_id=cid, episode_key=ep_key)
                        raise DuplicateUploadError(msg)
                upsert_publication_record(
                    con,
                    episode_key=ep_key,
                    channel_id=cid,
                    episode_slug=ep_slug,
                    stream_type=st,
                    updates={
                        "publish_status": "uploading",
                        "privacy_mode": privacy_mode,
                        "scheduled_publish_at": video_resource["status"].get("publishAt", ""),
                        "selected_title_index": ctx["selected_title_index"],
                        "selected_thumb_name": ctx["selected_thumb_name"],
                        "category_id": video_resource["snippet"]["categoryId"],
                        "contains_synthetic_media": video_resource["status"]["containsSyntheticMedia"],
                        "mp4_fingerprint": payload["mp4_fingerprint"],
                        "last_error": "",
                    },
                )
            finally:
                con.close()

            mp4_file = ctx["mp4_file"]
            yt_video = _upload_resumable_mp4(http, access_token, mp4_file, video_resource, progress_cb=progress_cb)
            video_id = str(yt_video.get("id") or "").strip()
            if not video_id:
                raise RuntimeError(f"YouTube API không trả về video id: {yt_video}")

            # Immediately persist youtube_video_id so a failure during thumbnail/caption upload
            # never leaves the episode looking un-uploaded and triggering a duplicate re-upload.
            con = get_publish_db(db_path)
            try:
                early_status = {
                    "scheduled": "scheduled",
                    "public": "published",
                    "unlisted": "uploaded_unlisted",
                    "private": "uploaded_private",
                }.get((privacy_mode or "private").strip().lower(), "uploaded_private")
                upsert_publication_record(
                    con,
                    episode_key=ep_key,
                    channel_id=cid,
                    episode_slug=ep_slug,
                    stream_type=st,
                    updates={
                        "publish_status": early_status,
                        "youtube_video_id": video_id,
                        "youtube_url": f"https://www.youtube.com/shorts/{video_id}" if st == "short" else f"https://youtu.be/{video_id}",
                        "studio_url": f"https://studio.youtube.com/video/{video_id}/edit",
                        "uploaded_yt_channel_id": live_yt["yt_channel_id"],
                    },
                )
            finally:
                con.close()

            thumb_result: dict[str, Any] = {"uploaded": False}
            chosen_thumb_path = ctx["chosen_thumb_path"]
            if upload_thumbnail and chosen_thumb_path and chosen_thumb_path.is_file():
                short_proc_status = ""
                short_proc_ready = True
                if not payload["is_long_16x9"]:
                    if progress_cb:
                        progress_cb(100, 100, "Đang đợi YouTube xử lý xong Short trước khi gắn ảnh bìa...")
                    short_proc_ready, short_proc_status = _wait_for_video_processing(
                        http, access_token, video_id, progress_cb=progress_cb
                    )

                if not payload["is_long_16x9"] and short_proc_status in ("failed", "terminated"):
                    thumb_result = {
                        "uploaded": False,
                        "processing_status": short_proc_status,
                        "warning": f"YouTube báo xử lý Short thất bại ({short_proc_status}), bỏ qua gắn thumbnail.",
                    }
                else:
                    if progress_cb:
                        progress_cb(100, 100, f"Đang gắn ảnh bìa {chosen_thumb_path.name}...")
                    try:
                        _upload_custom_thumbnail(http, access_token, video_id, chosen_thumb_path)
                        thumb_result = {"uploaded": True, "file": chosen_thumb_path.name}
                        if short_proc_status:
                            thumb_result["processing_status"] = short_proc_status
                        if not payload["is_long_16x9"] and not short_proc_ready:
                            thumb_result["warning"] = (
                                f"Đã gửi ảnh bìa Short khi YouTube chưa báo processingStatus=succeeded "
                                f"(trạng thái: {short_proc_status}); kiểm tra lại trên YouTube Studio nếu chưa hiển thị."
                            )
                    except Exception as t_exc:
                        thumb_result = {"uploaded": False, "warning": str(t_exc)}

            caption_result: dict[str, Any] = {"uploaded": False}
            srt_file = ctx["srt_file"]
            if upload_captions and srt_file and srt_file.is_file():
                if progress_cb:
                    progress_cb(100, 100, "Đang tải phụ đề sạch subtitles.srt...")
                try:
                    _upload_srt_caption(http, access_token, video_id, srt_file, payload["language"])
                    caption_result = {"uploaded": True, "file": srt_file.name}
                except Exception as c_exc:
                    caption_result = {"uploaded": False, "warning": str(c_exc)}

            lang_check: dict[str, Any] = {"checked": False, "fixed": False}
            try:
                lang_check = verify_and_fix_live_video_language(
                    http, access_token, video_id, payload["language"]
                )
            except Exception as l_exc:
                lang_check = {"checked": False, "fixed": False, "warning": str(l_exc)}

        fin = finalize_uploaded_episode_record(
            context=ctx,
            video_id=video_id,
            live_yt_channel_id=live_yt["yt_channel_id"],
            live_yt_channel_title=live_yt["yt_channel_title"],
            privacy_mode=privacy_mode,
            scheduled_publish_at=video_resource["status"].get("publishAt", ""),
            thumb_uploaded=bool(thumb_result.get("uploaded")),
            srt_uploaded=bool(caption_result.get("uploaded")),
            warnings=[
                str(w)
                for w in (
                    thumb_result.get("warning", ""),
                    caption_result.get("warning", ""),
                    lang_check.get("warning", ""),
                )
                if w
            ],
            upload_method="youtube_api",
            db_path=db_path,
        )

        return {
            "ok": True,
            "episode_key": ep_key,
            "channel_id": cid,
            "yt_channel_id": fin["yt_channel_id"],
            "yt_channel_title": fin["yt_channel_title"],
            "youtube_video_id": fin["youtube_video_id"],
            "youtube_url": fin["youtube_url"],
            "studio_url": fin["studio_url"],
            "publish_status": fin["publish_status"],
            "upload_method": "youtube_api",
            "thumbnail": thumb_result,
            "captions": caption_result,
            "language_verification": lang_check,
            "record": fin["record"],
        }
    except (DuplicateUploadError, WrongChannelError, ChannelFeatureVerificationRequiredError):
        raise
    except Exception as exc:
        con = get_publish_db(db_path)
        try:
            upsert_publication_record(
                con,
                episode_key=ep_key,
                channel_id=cid,
                episode_slug=ep_slug,
                stream_type=st,
                updates={"publish_status": "failed", "last_error": str(exc)[:600]},
            )
        finally:
            con.close()
        raise


# ---------------------------------------------------------------------------
# Local Management Web Dashboard & Chrome Extension Bridge Server
# ---------------------------------------------------------------------------


def _start_background_upload_job(params: dict[str, Any]) -> str:
    job_id = uuid.uuid4().hex[:12]
    plan_path = Path(str(params["plan_path"]))
    with _UPLOAD_JOBS_LOCK:
        _UPLOAD_JOBS[job_id] = {
            "job_id": job_id,
            "plan_path": str(plan_path),
            "state": "running",
            "bytes_sent": 0,
            "total_bytes": 1,
            "percent": 0,
            "message": "Đang đối chiếu an toàn kênh & khởi tạo upload...",
            "result": None,
            "error": "",
        }

    def _progress(sent: int, total: int, msg: str) -> None:
        pct = int(round(sent * 100 / max(1, total)))
        with _UPLOAD_JOBS_LOCK:
            job = _UPLOAD_JOBS.get(job_id)
            if job:
                job["bytes_sent"] = sent
                job["total_bytes"] = total
                job["percent"] = pct
                job["message"] = msg

    def _worker() -> None:
        try:
            res = execute_youtube_upload(
                plan_path,
                privacy_mode=str(params.get("privacy_mode") or "private"),
                publish_at_raw=str(params.get("scheduled_publish_at") or ""),
                title_index=int(params.get("selected_title_index", 0)),
                thumb_name=str(params.get("selected_thumb_name") or ""),
                category_id=str(params.get("category_id") or ""),
                contains_synthetic_media=bool(params.get("contains_synthetic_media", False)),
                upload_thumbnail=bool(params.get("upload_thumbnail", True)),
                upload_captions=bool(params.get("upload_captions", True)),
                force_despite_audit_errors=bool(params.get("force", False)),
                allow_reupload=bool(params.get("allow_reupload", False)),
                progress_cb=_progress,
            )
            with _UPLOAD_JOBS_LOCK:
                job = _UPLOAD_JOBS[job_id]
                job["state"] = "done"
                job["percent"] = 100
                job["message"] = "Hoàn tất upload!"
                job["result"] = res
        except Exception as exc:
            with _UPLOAD_JOBS_LOCK:
                job = _UPLOAD_JOBS[job_id]
                job["state"] = "error"
                job["error"] = str(exc)
                job["message"] = f"Bị chặn / Lỗi: {exc}"

    threading.Thread(target=_worker, daemon=True).start()
    return job_id


def _golden_vn_hour_minute(channel_cfg: dict[str, Any], stream_type: str = "long") -> tuple[int, int]:
    """Return golden-hour (hour, minute) in Vietnam time (UTC+7) matching market & stream_type."""
    mkt = str(channel_cfg.get("target_market") or "vi").strip().lower()
    pp = channel_cfg.get("pipeline_profile") or {}
    ck = pp.get("companion_kit") or {}
    is_sleep = str(ck.get("companion_short_policy") or "") == "optional_sleep_safe"
    is_short = stream_type == "short"

    if mkt in ("ja", "ko"):
        return (16, 30) if is_short else (17, 30)  # 18:30 / 19:30 JST & KST (UTC+9)
    if mkt in ("pl", "de"):
        if is_sleep and not is_short:
            return (3, 30)  # 21:30 CET (sleep window)
        return (22, 30) if is_short else (0, 30)  # 16:30 / 18:30 CET
    # Default Vietnam (`vi`, UTC+7)
    return (11, 30) if is_short else (19, 30)


def _parse_vn_naive_datetime(raw: str) -> dt.datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    s_clean = s.replace(" ", "T")
    if s_clean.endswith("Z"):
        s_clean = s_clean[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(s_clean)
        if parsed.tzinfo is not None:
            vn_tz = dt.timezone(dt.timedelta(hours=7))
            return parsed.astimezone(vn_tz).replace(tzinfo=None)
        return parsed
    except Exception:
        return None


def compute_next_golden_schedule_slot(
    channel_id: str,
    *,
    stream_type: str = "long",
    min_buffer_hours: int = 2,
    min_gap_hours: int = 24,
    now: dt.datetime | None = None,
    db_path: Path | None = None,
) -> str:
    """
    Compute the next conflict-free golden-hour publish timestamp (`YYYY-MM-DDTHH:MM`, VN time UTC+7):
      - Strictly >= `now + min_buffer_hours` (default 2h, enough for YouTube HD processing & copyright checks).
      - Strictly >= `min_gap_hours` away from any already-scheduled / reserved slot on the same channel & stream.
    """
    cfgs = load_all_channel_configs()
    ch_cfg = cfgs.get(channel_id) or {}
    target_h, target_m = _golden_vn_hour_minute(ch_cfg, stream_type=stream_type)

    base_now = now or dt.datetime.now()
    if base_now.tzinfo is not None:
        base_now = base_now.astimezone(dt.timezone(dt.timedelta(hours=7))).replace(tzinfo=None)

    earliest = base_now + dt.timedelta(hours=max(1, int(min_buffer_hours)))
    gap_td = dt.timedelta(hours=max(1, int(min_gap_hours)))

    existing_slots: list[dt.datetime] = []
    con = get_publish_db(db_path)
    try:
        rows = con.execute(
            """
            SELECT scheduled_publish_at, publish_status
            FROM episode_publications
            WHERE channel_id = ?
              AND stream_type = ?
              AND scheduled_publish_at != ''
              AND publish_status IN ('scheduled', 'uploaded_private', 'uploading')
            """,
            (channel_id, stream_type),
        ).fetchall()
        for r in rows:
            parsed = _parse_vn_naive_datetime(str(r["scheduled_publish_at"] or ""))
            if parsed is not None:
                existing_slots.append(parsed)
    finally:
        con.close()

    # Per-channel schedule (`publish_policy.schedule.<stream>` in config/channels/<id>.json) wins over
    # the built-in market golden hour.
    configured = get_stream_schedule(ch_cfg, stream_type)
    if configured:
        slot = next_configured_slot_vn(configured, earliest_vn=earliest, existing_vn=existing_slots, min_gap=gap_td)
        if slot is not None:
            return slot.strftime("%Y-%m-%dT%H:%M")

    candidate = earliest.replace(hour=target_h, minute=target_m, second=0, microsecond=0)
    if candidate < earliest:
        candidate += dt.timedelta(days=1)

    for _ in range(365):
        conflict = any(abs(candidate - ex) < gap_td for ex in existing_slots)
        if not conflict:
            return candidate.strftime("%Y-%m-%dT%H:%M")
        candidate += dt.timedelta(days=1)

    return candidate.strftime("%Y-%m-%dT%H:%M")


def auto_publish_episode(
    plan_path: Path,
    *,
    privacy_mode: str = "private",
    min_buffer_hours: int = 36,
    min_gap_hours: int = 24,
    dry_run: bool = False,
    fallback_cdp: bool = False,
    cdp_url: str = "",
    db_path: Path | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """
    Autopilot Stage 7 Publisher (2-Tier Router):
      1. Verifies `qa_report.json` (if present, blocks upload when `passed is False`).
      2. Computes the next conflict-free golden-hour `scheduled_publish_at` with safety buffer (>= 24-48h).
      3. Tier 1 (OAuth API) & Tier 2 (Playwright CDP Fallback when `fallback_cdp=True`):
         - Missing OAuth & `fallback_cdp=False` -> exports `publish_bundle.json`, returns `oauth_required`.
         - Missing OAuth & `fallback_cdp=True` -> routes automatically to `studio_cdp_uploader` on Chrome/Brave.
         - OAuth API hits `quotaExceeded` / `uploadLimitExceeded` & `fallback_cdp=True` -> falls back to `studio_cdp_uploader`.
    """
    plan_p = plan_path.resolve()
    if not plan_p.is_file():
        raise FileNotFoundError(f"Không tìm thấy script_plan.json: {plan_p}")

    plan = json.loads(plan_p.read_text(encoding="utf-8"))
    run_dir = plan_p.parent
    channel_id = str(plan.get("channel_id") or "").strip()
    if not channel_id:
        raise ValueError(f"Thiếu `channel_id` trong {plan_p}")

    qa_path = run_dir / "qa_report.json"
    if qa_path.is_file():
        try:
            qa_data = json.loads(qa_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise RuntimeError(
                f"[auto_publish] BỊ CHẶN (fail-closed): Không đọc được qa_report.json ({exc}). "
                f"Không được upload video khi chưa xác minh QA!"
            ) from exc
        if not isinstance(qa_data, dict) or qa_data.get("passed") is False:
            raise RuntimeError(
                f"[auto_publish] BỊ CHẶN: qa_report.json báo FAILED "
                f"(black={qa_data.get('black_frames_count') if isinstance(qa_data, dict) else 'invalid'}, "
                f"freeze={qa_data.get('freeze_gt_limit_count') if isinstance(qa_data, dict) else 'invalid'}). "
                f"Không được upload video lỗi lên YouTube!"
            )

    fmt_raw = str(plan.get("video_format") or "").strip().lower()
    stream_type = "short" if (fmt_raw == "short_9x16" or run_dir.name.lower() == "short") else "long"

    mode = (privacy_mode or "scheduled").strip().lower()
    if mode not in ("scheduled", "private", "unlisted"):
        raise ValueError(f"Chế độ autopilot privacy không hợp lệ: '{mode}' (chỉ hỗ trợ scheduled | private | unlisted).")

    approval = check_upload_approval(plan_p, db_path=db_path)
    if not approval["upload_allowed"]:
        return {
            "ok": True,
            "status": "awaiting_approval",
            "channel_id": channel_id,
            "stream_type": stream_type,
            "privacy_mode": mode,
            "review_state": approval["state"],
            "message": (
                f"`{approval['episode_key']}` chưa được duyệt ({approval['state']}): "
                + " ".join(approval["reasons"])
                + f" Duyệt bằng: youtube_publisher.py approve --plan \"{plan_p}\""
            ),
        }

    sched_slot = ""
    if mode == "scheduled":
        sched_slot = compute_next_golden_schedule_slot(
            channel_id,
            stream_type=stream_type,
            min_buffer_hours=min_buffer_hours,
            min_gap_hours=min_gap_hours,
            now=now,
            db_path=db_path,
        )

    oauth_st = get_oauth_channel_status(channel_id)
    py_exe = str(ROOT_DIR / ".venv" / "Scripts" / "python.exe")
    oauth_cmd = f'& "{py_exe}" "{SRC_DIR / "youtube_publisher.py"}" oauth-login --channel {channel_id}'

    if not oauth_st.get("authorized"):
        if not fallback_cdp:
            bundle_p = export_publish_bundle(plan_p)
            return {
                "ok": True,
                "status": "oauth_required",
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": mode,
                "scheduled_publish_at": sched_slot,
                "oauth_authorized": False,
                "bundle_path": str(bundle_p),
                "oauth_login_cmd": oauth_cmd,
                "message": (
                    f"Kênh `{channel_id}` chưa cấp OAuth token nên chưa gọi YouTube API. "
                    f"Đã xuất sẵn publish_bundle.json và đề xuất lịch vàng `{sched_slot or mode}`. "
                    f"Chạy 1 lần: {oauth_cmd}"
                ),
            }

        import studio_cdp_uploader

        if dry_run:
            b_st = studio_cdp_uploader.get_channel_browser_auth_status(channel_id, cdp_url=cdp_url, db_path=db_path)
            ready_cdp = bool(b_st.get("cdp_live") or b_st.get("has_profile_session"))
            return {
                "ok": True,
                "status": "dry_run_cdp_ready" if ready_cdp else "browser_login_required",
                "upload_method": "playwright_cdp",
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": mode,
                "scheduled_publish_at": sched_slot,
                "oauth_authorized": False,
                "browser_status": b_st,
                "login_cmd": b_st.get("login_cmd", ""),
                "message": (
                    f"[DRY-RUN CDP] Sẵn sàng tự động upload qua Chrome/Brave profile của `{channel_id}` ({mode}"
                    + (f" lúc `{sched_slot}`" if sched_slot else "")
                    + ")."
                    if ready_cdp
                    else f"Kênh `{channel_id}` chưa đăng nhập lần đầu ở cả OAuth lẫn Chrome/Brave Profile. Chạy 1 lần: {b_st.get('login_cmd', '')}"
                ),
            }

        cdp_res = studio_cdp_uploader.execute_cdp_studio_upload(
            plan_p,
            privacy_mode=mode,
            publish_at_raw=sched_slot,
            upload_thumbnail=True,
            upload_captions=True,
            cdp_url=cdp_url,
            db_path=db_path,
        )
        if cdp_res.get("status") == "browser_login_required":
            return {
                "ok": False,
                "status": "browser_login_required",
                "upload_method": "playwright_cdp",
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": mode,
                "scheduled_publish_at": sched_slot,
                "oauth_authorized": False,
                "login_cmd": cdp_res.get("login_cmd", ""),
                "message": cdp_res.get("message", "Trình duyệt Studio yêu cầu đăng nhập lần đầu."),
            }
        return {
            "ok": True,
            "status": "uploaded",
            "upload_method": "playwright_cdp",
            "channel_id": channel_id,
            "stream_type": stream_type,
            "privacy_mode": mode,
            "scheduled_publish_at": sched_slot,
            "oauth_authorized": False,
            "youtube_url": cdp_res.get("youtube_url", ""),
            "studio_url": cdp_res.get("studio_url", ""),
            "publish_status": cdp_res.get("publish_status", ""),
            "yt_channel_title": cdp_res.get("yt_channel_title", ""),
            "message": cdp_res.get("message", f"Autopilot CDP đã upload thành công: {cdp_res.get('youtube_url', '')}"),
        }

    if dry_run:
        return {
            "ok": True,
            "status": "dry_run_ready",
            "upload_method": "youtube_api",
            "channel_id": channel_id,
            "stream_type": stream_type,
            "privacy_mode": mode,
            "scheduled_publish_at": sched_slot,
            "oauth_authorized": True,
            "yt_channel_id": oauth_st.get("yt_channel_id", ""),
            "yt_channel_title": oauth_st.get("yt_channel_title", ""),
            "message": (
                f"[DRY-RUN] Sẵn sàng upload tự động lên `{oauth_st.get('yt_channel_title') or channel_id}` "
                f"({oauth_st.get('yt_channel_id', '')}) ở chế độ `{mode}`"
                + (f" lúc `{sched_slot}` (giờ VN)" if sched_slot else "")
            ),
        }

    try:
        res = execute_youtube_upload(
            plan_p,
            privacy_mode=mode,
            publish_at_raw=sched_slot,
            upload_thumbnail=True,
            upload_captions=True,
            db_path=db_path,
        )
    except Exception as exc:
        err_txt = str(exc)
        if fallback_cdp and ("quotaExceeded" in err_txt or "uploadLimitExceeded" in err_txt):
            import studio_cdp_uploader

            cdp_res = studio_cdp_uploader.execute_cdp_studio_upload(
                plan_p,
                privacy_mode=mode,
                publish_at_raw=sched_slot,
                upload_thumbnail=True,
                upload_captions=True,
                cdp_url=cdp_url,
                db_path=db_path,
            )
            if cdp_res.get("status") == "browser_login_required":
                return {
                    "ok": False,
                    "status": "browser_login_required",
                    "upload_method": "playwright_cdp",
                    "channel_id": channel_id,
                    "stream_type": stream_type,
                    "privacy_mode": mode,
                    "scheduled_publish_at": sched_slot,
                    "oauth_authorized": True,
                    "login_cmd": cdp_res.get("login_cmd", ""),
                    "message": cdp_res.get("message", "API hết quota & trình duyệt cần đăng nhập lần đầu."),
                }
            return {
                "ok": True,
                "status": "uploaded",
                "upload_method": "playwright_cdp",
                "fallback_reason": "api_quota_exceeded",
                "channel_id": channel_id,
                "stream_type": stream_type,
                "privacy_mode": mode,
                "scheduled_publish_at": sched_slot,
                "oauth_authorized": True,
                "youtube_url": cdp_res.get("youtube_url", ""),
                "studio_url": cdp_res.get("studio_url", ""),
                "publish_status": cdp_res.get("publish_status", ""),
                "yt_channel_title": cdp_res.get("yt_channel_title", ""),
                "message": cdp_res.get("message", f"API hết quota -> đã fallback Playwright CDP: {cdp_res.get('youtube_url', '')}"),
            }
        raise

    return {
        "ok": True,
        "status": "uploaded",
        "upload_method": "youtube_api",
        "channel_id": channel_id,
        "stream_type": stream_type,
        "privacy_mode": mode,
        "scheduled_publish_at": sched_slot,
        "oauth_authorized": True,
        "youtube_url": res.get("youtube_url", ""),
        "studio_url": res.get("studio_url", ""),
        "publish_status": res.get("publish_status", ""),
        "yt_channel_title": res.get("yt_channel_title", ""),
        "message": (
            f"Autopilot đã upload & hẹn giờ thành công trên `{res.get('yt_channel_title')}`: "
            f"{res.get('youtube_url')} ({sched_slot or mode})"
        ),
    }


def run_batch_scheduled_uploads_sync(
    channel_id: str,
    *,
    max_videos: int = 12,
    db_path: Path = DEFAULT_PUBLISH_DB,
    progress_hook: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    awaiting_review: list[dict[str, Any]] = []
    con = get_publish_db(db_path)
    try:
        eps = scan_all_episodes(con, channel_filter=channel_id, only_with_mp4=True)
        ch_cfg = load_all_channel_configs().get(channel_id)
        ready_eps = []
        for e in eps:
            if e["publication"]["publish_status"] not in ("ready", "failed") or not e["safety_guard"]["can_publish_fresh"]:
                continue
            rv = get_review_state(con, e, ch_cfg)
            if not rv["upload_allowed"]:
                awaiting_review.append({"episode_key": e["episode_key"], "review_state": rv["state"], "reasons": rv["reasons"]})
                continue
            ready_eps.append(e)
    finally:
        con.close()

    ready_eps.sort(
        key=lambda e: (
            e["publication"]["scheduled_publish_at"] or "9999-12-31T23:59",
            0 if e["stream_type"] == "long" else 1,
            e["episode_slug"],
        )
    )
    targets = ready_eps[: max(1, int(max_videos))]
    uploaded: list[dict[str, Any]] = []
    skipped_or_failed: list[dict[str, Any]] = []
    quota_stopped = False

    for idx, ep in enumerate(targets, start=1):
        plan_p = Path(ep["plan_path"])
        sched_at = (ep["publication"]["scheduled_publish_at"] or "").strip()
        priv = "scheduled" if sched_at else "private"
        state_snap = {
            "channel_id": channel_id,
            "state": "running",
            "current_index": idx,
            "total_targets": len(targets),
            "current_episode": ep["episode_key"],
            "current_percent": 0,
            "message": f"[{idx}/{len(targets)}] Đang tải lên {ep['episode_slug']} ({ep['stream_type']}) -> {sched_at or 'private'}...",
            "uploaded": uploaded,
            "failed": skipped_or_failed,
            "quota_stopped": False,
        }
        if progress_hook:
            progress_hook(state_snap)

        def _ep_prog(sent: int, total: int, msg: str) -> None:
            pct = int(round(sent * 100 / max(1, total)))
            state_snap["current_percent"] = pct
            state_snap["message"] = f"[{idx}/{len(targets)}] {ep['episode_slug']} ({ep['stream_type']}): {pct}% — {msg}"
            if progress_hook:
                progress_hook(dict(state_snap))

        try:
            res = execute_youtube_upload(
                plan_p,
                privacy_mode=priv,
                publish_at_raw=sched_at,
                title_index=int(ep.get("selected_title_index") or 0),
                thumb_name=str(ep.get("selected_thumb_name") or ""),
                category_id=str(ep.get("category_id") or "27"),
                upload_thumbnail=True,
                upload_captions=True,
                progress_cb=_ep_prog,
            )
            uploaded.append(
                {
                    "episode_key": ep["episode_key"],
                    "youtube_url": res["youtube_url"],
                    "studio_url": res["studio_url"],
                    "scheduled_publish_at": sched_at,
                    "publish_status": res["publish_status"],
                }
            )
        except Exception as exc:
            err_txt = str(exc)
            skipped_or_failed.append({"episode_key": ep["episode_key"], "error": err_txt})
            if "quotaExceeded" in err_txt or "uploadLimitExceeded" in err_txt:
                quota_stopped = True
                break

    summary = {
        "ok": True,
        "channel_id": channel_id,
        "state": "done",
        "total_targets": len(targets),
        "uploaded_count": len(uploaded),
        "uploaded": uploaded,
        "failed": skipped_or_failed,
        "awaiting_review": awaiting_review,
        "quota_stopped": quota_stopped,
        "message": (
            f"Đã tải lên & hẹn giờ {len(uploaded)}/{len(targets)} video"
            + (" (tạm dừng do chạm trần quota ngày của YouTube API — phần còn lại tự động giữ trạng thái ready cho ngày mai)." if quota_stopped else " thành công!")
            + (f" {len(awaiting_review)} video đang chờ duyệt nên bị bỏ qua." if awaiting_review else "")
        ),
    }
    if progress_hook:
        progress_hook(summary)
    return summary


def start_background_batch_upload(channel_id: str, *, max_videos: int = 12, db_path: Path = DEFAULT_PUBLISH_DB) -> dict[str, Any]:
    with _UPLOAD_JOBS_LOCK:
        cur = _BATCH_UPLOAD_JOBS.get(channel_id)
        if cur and cur.get("state") == "running":
            return dict(cur)
        init_state = {
            "channel_id": channel_id,
            "state": "running",
            "current_index": 0,
            "total_targets": 0,
            "current_episode": "",
            "current_percent": 0,
            "message": f"Đang khởi tạo hàng đợi tự động đăng cho kênh `{channel_id}`...",
            "uploaded": [],
            "failed": [],
            "quota_stopped": False,
        }
        _BATCH_UPLOAD_JOBS[channel_id] = init_state

    def _hook(snap: dict[str, Any]) -> None:
        with _UPLOAD_JOBS_LOCK:
            _BATCH_UPLOAD_JOBS[channel_id] = dict(snap)

    def _bg() -> None:
        try:
            run_batch_scheduled_uploads_sync(channel_id, max_videos=max_videos, db_path=db_path, progress_hook=_hook)
        except Exception as exc:
            with _UPLOAD_JOBS_LOCK:
                _BATCH_UPLOAD_JOBS[channel_id] = {
                    "channel_id": channel_id,
                    "state": "error",
                    "message": f"Lỗi hàng đợi: {exc}",
                    "uploaded": [],
                    "failed": [{"episode_key": channel_id, "error": str(exc)}],
                }

    threading.Thread(target=_bg, daemon=True).start()
    return init_state


def create_publish_hub_server(
    host: str = "127.0.0.1",
    port: int = 8787,
    db_path: Path = DEFAULT_PUBLISH_DB,
) -> ThreadingHTTPServer:
    from publish_dashboard_ui import render_dashboard_html

    csrf_token = secrets.token_urlsafe(32)
    allowed_ext_ids = {
        tok.strip()
        for tok in (os.environ.get("SVP_ALLOWED_EXTENSION_IDS") or "").split(",")
        if tok.strip()
    }
    local_origins: set[str] = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"} if port else set()

    def _is_allowed_origin(origin: str) -> bool:
        if not origin:
            return False
        if origin in local_origins or origin == "https://studio.youtube.com":
            return True
        if origin.startswith("chrome-extension://"):
            ext_id = origin[len("chrome-extension://"):].split("/", 1)[0].strip()
            return bool(ext_id and ext_id in allowed_ext_ids)
        return False

    class _HubHandler(BaseHTTPRequestHandler):
        def _send_cors_headers(self) -> None:
            origin = self.headers.get("Origin") or ""
            if origin and _is_allowed_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Private-Network", "true")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, X-SVP-Hub-Token")

        def _send_json(self, payload: Any, status: int = 200) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_cors_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_OPTIONS(self) -> None:  # noqa: N802
            origin = self.headers.get("Origin") or ""
            if origin and not _is_allowed_origin(origin):
                self.send_response(403)
                self.end_headers()
                return
            self.send_response(204)
            self._send_cors_headers()
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)

            if path in ("/", "/dashboard"):
                html = render_dashboard_html(csrf_token=csrf_token).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if path == "/api/health":
                self._send_json(
                    {
                        "ok": True,
                        "service": "svp-youtube-publish-hub",
                        "root_dir": str(ROOT_DIR),
                        "client_secrets_present": DEFAULT_CLIENT_SECRETS.is_file(),
                    }
                )
                return

            if path == "/api/channels":
                con = get_publish_db(db_path)
                try:
                    overview = build_channels_overview(con)
                finally:
                    con.close()
                self._send_json(
                    {
                        "ok": True,
                        "channels": overview,
                        "client_secrets_present": DEFAULT_CLIENT_SECRETS.is_file(),
                    }
                )
                return

            if path == "/api/episodes":
                ch_filter = (qs.get("channel") or [""])[0].strip()
                only_mp4 = (qs.get("only_mp4") or ["0"])[0] == "1"
                con = get_publish_db(db_path)
                try:
                    eps = scan_all_episodes(con, channel_filter=ch_filter, only_with_mp4=only_mp4)
                    active_key = get_active_studio_episode(con)
                finally:
                    con.close()
                self._send_json({"ok": True, "active_episode_key": active_key, "episodes": eps})
                return

            if path == "/api/audit-logs":
                con = get_publish_db(db_path)
                try:
                    logs = get_recent_audit_logs(con, limit=100)
                finally:
                    con.close()
                self._send_json({"ok": True, "logs": logs})
                return

            if path == "/api/comments":
                ch_filter = (qs.get("channel") or [""])[0].strip()
                vid_filter = (qs.get("video_id") or [""])[0].strip()
                intent_filter = (qs.get("intent") or [""])[0].strip()
                reply_filter = (qs.get("reply_status") or [""])[0].strip()
                cfgs = load_all_channel_configs()
                ch_langs = {cid: str(c.get("language") or c.get("target_market") or "vi") for cid, c in cfgs.items()}
                con = get_publish_db(db_path)
                try:
                    ensure_comment_schema(con)
                    insights = summarize_audience_insights(con, channel_id=ch_filter)
                    comments = query_viewer_comments(
                        con,
                        channel_id=ch_filter,
                        youtube_video_id=vid_filter,
                        intent_filter=intent_filter,
                        reply_status_filter=reply_filter,
                        channel_langs=ch_langs,
                    )
                finally:
                    con.close()
                self._send_json({"ok": True, "insights": insights, "comments": comments})
                return

            if path == "/api/thumb":
                raw_p = (qs.get("path") or [""])[0]
                if not raw_p:
                    self._send_json({"ok": False, "error": "Missing path"}, status=400)
                    return
                tp = Path(raw_p).resolve()
                allowed_roots = (RUNS_DIR.resolve(), CHANNELS_HUB_DIR.resolve())
                if (
                    not tp.is_file()
                    or tp.suffix.lower() not in IMAGE_EXTS
                    or not any(tp.is_relative_to(r) for r in allowed_roots)
                ):
                    self._send_json({"ok": False, "error": "Forbidden or missing thumbnail path"}, status=403)
                    return
                mime, _ = mimetypes.guess_type(str(tp))
                img = tp.read_bytes()
                self.send_response(200)
                self._send_cors_headers()
                self.send_header("Content-Type", mime or "image/jpeg")
                self.send_header("Content-Length", str(len(img)))
                self.end_headers()
                self.wfile.write(img)
                return

            if path == "/api/upload-job":
                job_id = (qs.get("job_id") or [""])[0]
                with _UPLOAD_JOBS_LOCK:
                    job = dict(_UPLOAD_JOBS.get(job_id) or {})
                if not job:
                    self._send_json({"ok": False, "error": "Job not found"}, status=404)
                    return
                self._send_json({"ok": True, "job": job})
                return

            if path == "/api/batch-status":
                cid = (qs.get("channel") or ["hokai_keizai_jp"])[0].strip()
                with _UPLOAD_JOBS_LOCK:
                    st_job = dict(_BATCH_UPLOAD_JOBS.get(cid) or {"channel_id": cid, "state": "idle", "uploaded": [], "failed": []})
                self._send_json({"ok": True, "oauth": get_oauth_channel_status(cid), "batch": st_job})
                return

            if path == "/oauth/start":
                cid = (qs.get("channel") or ["hokai_keizai_jp"])[0].strip()
                auto_up = (qs.get("auto_upload") or ["1"])[0].strip() in ("1", "true", "yes")
                max_v = int((qs.get("max_videos") or ["12"])[0])
                client = _load_client_config(DEFAULT_CLIENT_SECRETS)
                verifier = secrets.token_urlsafe(48)
                challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
                state_tok = secrets.token_urlsafe(24)
                redirect_uri = f"http://127.0.0.1:{port}/oauth/callback"
                with _UPLOAD_JOBS_LOCK:
                    _OAUTH_PENDING_STATES[state_tok] = {
                        "channel_id": cid,
                        "verifier": verifier,
                        "redirect_uri": redirect_uri,
                        "auto_upload": auto_up,
                        "max_videos": max_v,
                        "created_at": time.time(),
                    }
                auth_params = {
                    "client_id": client["client_id"],
                    "redirect_uri": redirect_uri,
                    "response_type": "code",
                    "scope": " ".join(UPLOAD_SCOPES),
                    "access_type": "offline",
                    "prompt": "consent select_account",
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "state": state_tok,
                }
                email_hint = extract_bound_email_hint(cid, db_path=db_path)
                if email_hint:
                    auth_params["login_hint"] = email_hint
                auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(auth_params)}"
                self.send_response(302)
                self.send_header("Location", auth_url)
                self.end_headers()
                return

            if path == "/oauth/callback":
                err = (qs.get("error") or [""])[0]
                code = (qs.get("code") or [""])[0]
                state_tok = (qs.get("state") or [""])[0]
                with _UPLOAD_JOBS_LOCK:
                    pend = _OAUTH_PENDING_STATES.pop(state_tok, None)
                if err or not code or not pend:
                    err_esc = html_lib.escape(err or "State không hợp lệ / hết hạn", quote=True)
                    msg_html = f"<html><body style='background:#0D1117;color:#F85149;font-family:sans-serif;padding:2.5rem'><h2>❌ Xác thực OAuth chưa hoàn tất: {err_esc}</h2><p><a href='/oauth/start?channel=hokai_keizai_jp&auto_upload=1' style='color:#58A6FF'>Thử lại tại đây</a></p></body></html>"
                    raw_h = msg_html.encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw_h)))
                    self.end_headers()
                    self.wfile.write(raw_h)
                    return
                cid = str(pend["channel_id"])
                try:
                    client = _load_client_config(DEFAULT_CLIENT_SECRETS)
                    with httpx.Client(timeout=30.0) as http:
                        resp = http.post(
                            GOOGLE_TOKEN_URL,
                            data={
                                "client_id": client["client_id"],
                                "client_secret": client["client_secret"],
                                "code": code,
                                "code_verifier": pend["verifier"],
                                "grant_type": "authorization_code",
                                "redirect_uri": pend["redirect_uri"],
                            },
                        )
                        resp.raise_for_status()
                        tok = resp.json()
                        live_yt = _fetch_authenticated_yt_channel(http, tok["access_token"])
                    con = get_publish_db(db_path)
                    try:
                        verify_oauth_matches_channel_binding(con, cid, live_yt)
                    finally:
                        con.close()
                    now_ts = int(time.time())
                    saved = {
                        "channel_id": cid,
                        "yt_channel_id": live_yt["yt_channel_id"],
                        "yt_channel_title": live_yt["yt_channel_title"],
                        "yt_custom_url": live_yt["yt_custom_url"],
                        "access_token": tok["access_token"],
                        "refresh_token": tok.get("refresh_token", ""),
                        "token_type": tok.get("token_type", "Bearer"),
                        "scope": tok.get("scope", " ".join(UPLOAD_SCOPES)),
                        "expires_at": now_ts + int(tok.get("expires_in", 3500)) - 60,
                        "authorized_at": dt.datetime.now().isoformat(timespec="seconds"),
                    }
                    upload_token_path(cid).write_text(json.dumps(saved, ensure_ascii=False, indent=2), encoding="utf-8")
                    if pend.get("auto_upload"):
                        start_background_batch_upload(cid, max_videos=int(pend.get("max_videos") or 12), db_path=db_path)
                        redir = f"/batch-progress?channel={cid}"
                    else:
                        redir = "/"
                    self.send_response(302)
                    self.send_header("Location", redir)
                    self.end_headers()
                    return
                except Exception as exc:
                    exc_esc = html_lib.escape(str(exc), quote=True)
                    cid_esc = html_lib.escape(cid, quote=True)
                    cid_qs = urlencode({"channel": cid, "auto_upload": "1"})
                    err_html = f"<html><body style='background:#0D1117;color:#F85149;font-family:sans-serif;padding:2.5rem'><h2>⛔ Chặn an toàn / Lỗi OAuth:</h2><pre style='white-space:pre-wrap;color:#F0F6FC'>{exc_esc}</pre><p><a href='/oauth/start?{cid_qs}' style='color:#58A6FF'>Chọn lại đúng tài khoản kênh {cid_esc}</a></p></body></html>".encode("utf-8")
                    self.send_response(409)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(err_html)))
                    self.end_headers()
                    self.wfile.write(err_html)
                    return

            if path == "/batch-progress":
                cid = (qs.get("channel") or ["hokai_keizai_jp"])[0].strip()
                cid_html = html_lib.escape(cid, quote=True)
                cid_js = json.dumps(cid).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
                tok_js = json.dumps(csrf_token).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
                page_html = f"""<!doctype html><html><head><meta charset="utf-8"><title>Auto-Upload Queue — {cid_html}</title></head>
<body style="background:#0D1117;color:#F0F6FC;font-family:system-ui,sans-serif;padding:2rem;max-width:860px;margin:auto">
<h2 style="color:#58A6FF">🚀 Hàng Đợi Tự Động Tải Lên & Hẹn Giờ YouTube API — <code>{cid_html}</code></h2>
<div id="oauth_banner" style="margin:1rem 0"></div>
<div id="box" style="background:#161B22;border:1px solid #30363D;border-radius:8px;padding:1.25rem;margin-top:1rem">Đang tải trạng thái...</div>
<p style="margin-top:1.25rem"><a href="/" style="color:#58A6FF">← Quay về Bảng Điều Khiển Publish Hub</a></p>
<script>
const CHANNEL_ID = {cid_js};
const SVP_HUB_TOKEN = {tok_js};
function escHtml(s) {{
  return String(s ?? '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}}
function safeHref(u) {{
  const s = String(u ?? '').trim();
  return (s.startsWith('https://') || s.startsWith('http://')) ? escHtml(s) : '#';
}}
async function triggerBatch() {{
  await fetch('/api/start-batch-upload', {{method:'POST', headers:{{'Content-Type':'application/json','X-SVP-Hub-Token':SVP_HUB_TOKEN}}, body:JSON.stringify({{channel_id:CHANNEL_ID, max_videos:12}})}});
  poll();
}}
async function openBoundOAuth() {{
  const r = await fetch('/api/open-bound-oauth', {{method:'POST', headers:{{'Content-Type':'application/json','X-SVP-Hub-Token':SVP_HUB_TOKEN}}, body:JSON.stringify({{channel_id:CHANNEL_ID, auto_upload:true}})}});
  const d = await r.json();
  alert('Đã mở trực tiếp trên trình duyệt ' + (d.browser || 'đã khóa') + ' (' + (d.label || '') + ')! Hãy chuyển sang cửa sổ trình duyệt đã khóa để bấm Allow.');
}}
async function poll() {{
  const r = await fetch('/api/batch-status?channel=' + encodeURIComponent(CHANNEL_ID));
  const d = await r.json();
  const b = d.batch || {{}};
  const oa = d.oauth || {{}};
  const ob = document.getElementById('oauth_banner');
  if (!oa.authorized) {{
    ob.innerHTML = '<div style="background:#1F2937;border:1px solid #F59E0B;border-radius:8px;padding:1rem"><p style="margin:0 0 0.75rem 0;color:#FCD34D"><b>Chưa cấp token OAuth API cho kênh <code>' + escHtml(CHANNEL_ID) + '</code>:</b> Bấm nút dưới đây để mở trình duyệt đã khóa theo cấu hình kênh.</p><button onclick="openBoundOAuth()" style="background:#238636;color:#fff;border:0;padding:0.65rem 1.2rem;border-radius:6px;font-weight:700;cursor:pointer">Mở Trình Duyệt Đã Khóa &amp; Tự Động Đăng</button></div>';
  }} else {{
    ob.innerHTML = '<div style="background:#0D2818;border:1px solid #238636;border-radius:8px;padding:1rem;display:flex;justify-content:space-between;align-items:center"><span>✅ Đã kết nối OAuth kênh <b>' + escHtml(oa.yt_channel_title || '') + '</b> (<code>' + escHtml(oa.yt_channel_id || '') + '</code>)</span>' + (b.state !== 'running' ? '<button onclick="triggerBatch()" style="background:#238636;color:#fff;border:0;padding:0.55rem 1.1rem;border-radius:6px;font-weight:700;cursor:pointer">▶ Chạy Tự Động Đăng Loạt Tiếp Theo</button>' : '') + '</div>';
  }}
  const pct = Math.max(0, Math.min(100, Number(b.current_percent || 0)));
  let html = '<p><b>Trạng thái:</b> ' + escHtml(b.state || 'idle') + '</p>';
  html += '<p>' + escHtml(b.message || '') + '</p>';
  if (b.state === 'running') {{
    html += '<div style="background:#21262D;height:18px;border-radius:9px;overflow:hidden"><div style="background:#238636;height:100%;width:' + pct + '%"></div></div>';
  }}
  if ((b.uploaded || []).length) {{
    html += '<h3 style="color:#3FB950">✓ Đã tải lên &amp; hẹn giờ (' + b.uploaded.length + '):</h3><ul>';
    for (const u of b.uploaded) html += '<li><code>' + escHtml(u.episode_key) + '</code> → <a href="' + safeHref(u.youtube_url) + '" target="_blank" style="color:#58A6FF">' + escHtml(u.youtube_url) + '</a> (Hẹn: ' + escHtml(u.scheduled_publish_at || '-') + ')</li>';
    html += '</ul>';
  }}
  if ((b.failed || []).length) {{
    html += '<h3 style="color:#D29922">⚠ Cảnh báo / Chạm trần Quota API ngày:</h3><ul>';
    for (const f of b.failed) html += '<li><code>' + escHtml(f.episode_key) + '</code>: ' + escHtml(f.error) + '</li>';
    html += '</ul>';
  }}
  document.getElementById('box').innerHTML = html;
  if (b.state === 'running') setTimeout(poll, 2000);
}}
poll();
</script></body></html>""".encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(page_html)))
                self.end_headers()
                self.wfile.write(page_html)
                return

            self._send_json({"ok": False, "error": f"Not found: {path}"}, status=404)

        def do_POST(self) -> None:  # noqa: N802
            origin = (self.headers.get("Origin") or "").strip()
            sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if origin and not _is_allowed_origin(origin):
                self._send_json({"ok": False, "error": "Origin forbidden"}, status=403)
                return
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                self._send_json({"ok": False, "error": "Cross-site request forbidden"}, status=403)
                return
            if origin in local_origins or sec_fetch_site == "same-origin":
                supplied_tok = (self.headers.get("X-SVP-Hub-Token") or "").strip()
                if not supplied_tok or not hmac.compare_digest(supplied_tok, csrf_token):
                    self._send_json({"ok": False, "error": "Invalid CSRF token"}, status=403)
                    return

            parsed = urlparse(self.path)
            path = parsed.path
            length = int(self.headers.get("Content-Length") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except Exception:
                self._send_json({"ok": False, "error": "Invalid JSON body"}, status=400)
                return

            if path == "/api/set-active":
                ep_key = str(body.get("episode_key") or "").strip()
                if not ep_key:
                    self._send_json({"ok": False, "error": "Missing episode_key"}, status=400)
                    return
                con = get_publish_db(db_path)
                try:
                    set_active_studio_episode(con, ep_key)
                finally:
                    con.close()
                self._send_json({"ok": True, "active_episode_key": ep_key})
                return

            if path == "/api/update-channel-binding":
                cid = str(body.get("channel_id") or "").strip()
                if not cid:
                    self._send_json({"ok": False, "error": "Missing channel_id"}, status=400)
                    return
                updates = body.get("updates") if isinstance(body.get("updates"), dict) else body
                cfgs = load_all_channel_configs()
                con = get_publish_db(db_path)
                try:
                    binding = upsert_channel_binding(con, cid, updates, cfg=cfgs.get(cid))
                except WrongChannelError as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=409)
                    return
                finally:
                    con.close()
                self._send_json({"ok": True, "binding": binding})
                return

            if path == "/api/update-record":
                ep_key = str(body.get("episode_key") or "").strip()
                parts = ep_key.split("::")
                if len(parts) != 3:
                    self._send_json({"ok": False, "error": "Invalid episode_key format"}, status=400)
                    return
                cid, ep_slug, st = parts
                updates = body.get("updates") if isinstance(body.get("updates"), dict) else body

                # Verify studio_uc_id if passed by Chrome Extension when marking published!
                studio_uc = str(updates.get("uploaded_yt_channel_id") or "").strip()
                con = get_publish_db(db_path)
                try:
                    if studio_uc:
                        cfgs = load_all_channel_configs()
                        b = get_channel_binding(con, cid, cfg=cfgs.get(cid))
                        if b.get("bound_yt_channel_id") and b["bound_yt_channel_id"] != studio_uc:
                            msg = (
                                f"⛔ SAI KÊNH STUDIO: Video thuộc `{cid}` ({b['bound_yt_channel_id']}), "
                                f"nhưng Tab Studio đang ở kênh `{studio_uc}`!"
                            )
                            log_audit_event(con, "blocked_wrong_channel", msg, channel_id=cid, episode_key=ep_key)
                            self._send_json({"ok": False, "error": msg}, status=409)
                            return
                    rec = upsert_publication_record(
                        con,
                        episode_key=ep_key,
                        channel_id=cid,
                        episode_slug=ep_slug,
                        stream_type=st,
                        updates=updates,
                    )
                except (DuplicateUploadError, WrongChannelError) as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=409)
                    return
                finally:
                    con.close()
                self._send_json({"ok": True, "record": rec})
                return

            if path == "/api/export-bundle":
                plan_p = Path(str(body.get("plan_path") or ""))
                if not plan_p.is_file():
                    self._send_json({"ok": False, "error": "Missing plan_path"}, status=400)
                    return
                out = export_publish_bundle(plan_p)
                self._send_json({"ok": True, "bundle_path": str(out)})
                return

            if path == "/api/start-upload":
                plan_p = Path(str(body.get("plan_path") or ""))
                if not plan_p.is_file():
                    self._send_json({"ok": False, "error": "Không tìm thấy script_plan.json"}, status=400)
                    return
                job_id = _start_background_upload_job(body)
                self._send_json({"ok": True, "job_id": job_id})
                return

            if path == "/api/start-batch-upload":
                cid = str(body.get("channel_id") or "hokai_keizai_jp").strip()
                max_v = int(body.get("max_videos") or 12)
                st_job = start_background_batch_upload(cid, max_videos=max_v, db_path=db_path)
                self._send_json({"ok": True, "batch": st_job})
                return

            if path == "/api/open-bound-oauth":
                cid = str(body.get("channel_id") or "hokai_keizai_jp").strip()
                auto_flag = "1" if body.get("auto_upload", True) else "0"
                target_url = f"http://127.0.0.1:{port}/oauth/start?channel={cid}&auto_upload={auto_flag}"
                info = open_url_in_bound_browser(target_url, cid, db_path=db_path)
                self._send_json({"ok": True, **info, "url": target_url})
                return

            if path == "/api/comments/sync":
                cid = str(body.get("channel_id") or "").strip()
                raw_url = str(body.get("video_url") or body.get("youtube_video_id") or "").strip()
                max_c = int(body.get("max_comments") or 40)
                cfgs = load_all_channel_configs()
                con = get_publish_db(db_path)
                synced_results: list[dict[str, Any]] = []
                try:
                    targets: list[tuple[str, str, str]] = []
                    if raw_url:
                        vid = extract_youtube_video_id(raw_url)
                        if not vid:
                            self._send_json({"ok": False, "error": f"Link/ID YouTube không hợp lệ: {raw_url}"}, status=400)
                            return
                        targets.append((cid or "goc_nhin_vu", vid, ""))
                    else:
                        sql = "SELECT episode_key, channel_id, youtube_video_id FROM episode_publications WHERE youtube_video_id != ''"
                        params: list[Any] = []
                        if cid:
                            sql += " AND channel_id = ?"
                            params.append(cid)
                        for r in con.execute(sql, params).fetchall():
                            targets.append((str(r["channel_id"]), str(r["youtube_video_id"]), str(r["episode_key"])))

                    for t_cid, t_vid, t_ep in targets:
                        c_cfg = cfgs.get(t_cid, {})
                        c_lang = str(c_cfg.get("language") or c_cfg.get("target_market") or "vi")
                        oauth_st = get_oauth_channel_status(t_cid)
                        if oauth_st.get("authorized"):
                            try:
                                tok, tok_info = get_valid_upload_token(t_cid)
                                res = sync_video_comments_oauth(
                                    con,
                                    access_token=tok,
                                    channel_id=t_cid,
                                    channel_lang=c_lang,
                                    youtube_video_id=t_vid,
                                    yt_channel_uc_id=str(tok_info.get("yt_channel_id") or ""),
                                    episode_key=t_ep,
                                    max_comments=max_c,
                                )
                                synced_results.append(res)
                                continue
                            except Exception:
                                pass
                        res = sync_video_comments_ytdlp(
                            con,
                            channel_id=t_cid,
                            channel_lang=c_lang,
                            youtube_video_id=t_vid,
                            episode_key=t_ep,
                            max_comments=max_c,
                        )
                        synced_results.append(res)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
                    return
                finally:
                    con.close()
                self._send_json({"ok": True, "synced_videos": len(synced_results), "results": synced_results})
                return

            if path == "/api/comments/ingest-studio":
                studio_uc = str(body.get("studio_uc_id") or "").strip()
                cid = str(body.get("channel_id") or "").strip()
                raw_items = body.get("comments") if isinstance(body.get("comments"), list) else []
                cfgs = load_all_channel_configs()
                con = get_publish_db(db_path)
                try:
                    if not cid and studio_uc:
                        row = con.execute(
                            "SELECT channel_id FROM channel_bindings WHERE bound_yt_channel_id = ?",
                            (studio_uc,),
                        ).fetchone()
                        if row:
                            cid = str(row["channel_id"])
                    cid = cid or "goc_nhin_vu"
                    c_cfg = cfgs.get(cid, {})
                    c_lang = str(c_cfg.get("language") or c_cfg.get("target_market") or "vi")
                    saved = 0
                    for item in raw_items:
                        vid = extract_youtube_video_id(str(item.get("video_url") or item.get("video_id") or "")) or "studio_inbox"
                        saved += upsert_viewer_comments(
                            con,
                            channel_id=cid,
                            channel_lang=c_lang,
                            youtube_video_id=vid,
                            raw_items=[item],
                            source_mode="studio_ext",
                        )
                finally:
                    con.close()
                self._send_json({"ok": True, "channel_id": cid, "saved": saved})
                return

            if path == "/api/comments/draft-translate":
                cid = str(body.get("channel_id") or "goc_nhin_vu").strip()
                vi_idea = str(body.get("vi_idea") or "").strip()
                cfgs = load_all_channel_configs()
                c_cfg = cfgs.get(cid, {})
                c_lang = str(c_cfg.get("language") or c_cfg.get("target_market") or "vi").strip().lower()
                con = get_publish_db(db_path)
                try:
                    if c_lang == "vi":
                        draft_native = vi_idea
                        back_vi = vi_idea
                    else:
                        draft_native = translate_text_Between_langs(vi_idea, source_lang="vi", target_lang=c_lang, con=con)
                        back_vi = (
                            translate_text_Between_langs(draft_native, source_lang=c_lang, target_lang="vi", con=con)
                            if draft_native
                            else ""
                        )
                    errs = validate_outgoing_reply_safety(draft_native, c_lang) if draft_native else ["Chưa dịch được câu trả lời."]
                finally:
                    con.close()
                self._send_json(
                    {
                        "ok": len(errs) == 0,
                        "channel_language": c_lang,
                        "reply_text": draft_native,
                        "back_translation_vi": back_vi,
                        "safety_errors": errs,
                    }
                )
                return

            if path == "/api/comments/reply":
                comment_id = str(body.get("comment_id") or "").strip()
                reply_text = str(body.get("reply_text") or "").strip()
                mode = str(body.get("mode") or "mark_replied").strip()  # "api" | "mark_replied" | "ignore"
                cfgs = load_all_channel_configs()
                con = get_publish_db(db_path)
                try:
                    ensure_comment_schema(con)
                    row = con.execute("SELECT * FROM viewer_comments WHERE comment_id = ?", (comment_id,)).fetchone()
                    if not row:
                        self._send_json({"ok": False, "error": "Không tìm thấy bình luận"}, status=404)
                        return
                    cid = str(row["channel_id"])
                    c_lang = str((cfgs.get(cid) or {}).get("language") or (cfgs.get(cid) or {}).get("target_market") or "vi")

                    if mode == "ignore":
                        now_iso = dt.datetime.now().isoformat(timespec="seconds")
                        con.execute(
                            "UPDATE viewer_comments SET reply_status = 'ignored', updated_at = ? WHERE comment_id = ?",
                            (now_iso, comment_id),
                        )
                        con.commit()
                        self._send_json({"ok": True, "reply_status": "ignored"})
                        return

                    safety_errs = validate_outgoing_reply_safety(reply_text, c_lang)
                    if safety_errs:
                        self._send_json({"ok": False, "error": " | ".join(safety_errs)}, status=409)
                        return

                    if mode == "api":
                        tok, _ = get_valid_upload_token(cid)
                        res = post_comment_reply_oauth(
                            con,
                            access_token=tok,
                            comment_id=comment_id,
                            reply_text=reply_text,
                            channel_lang=c_lang,
                        )
                        self._send_json(res)
                        return

                    now_iso = dt.datetime.now().isoformat(timespec="seconds")
                    con.execute(
                        """
                        UPDATE viewer_comments
                        SET reply_status = 'replied', our_reply_text = ?, replied_at = ?, updated_at = ?
                        WHERE comment_id = ?
                        """,
                        (reply_text, now_iso, now_iso, comment_id),
                    )
                    con.commit()
                    self._send_json({"ok": True, "reply_status": "replied", "replied_at": now_iso})
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=409)
                finally:
                    con.close()
                return

            if path == "/api/comments/promote-idea":
                comment_id = str(body.get("comment_id") or "").strip()
                headline = str(body.get("headline") or "").strip()
                con = get_publish_db(db_path)
                try:
                    res = promote_comment_to_channel_idea(con, comment_id=comment_id, custom_headline=headline)
                except Exception as exc:
                    self._send_json({"ok": False, "error": str(exc)}, status=400)
                    return
                finally:
                    con.close()
                self._send_json(res)
                return

            self._send_json({"ok": False, "error": f"Unknown POST endpoint: {path}"}, status=404)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    srv = ThreadingHTTPServer((host, port), _HubHandler)
    bound_port = srv.server_address[1]
    local_origins.clear()
    local_origins.update({f"http://127.0.0.1:{bound_port}", f"http://localhost:{bound_port}"})
    port = bound_port
    return srv


# ---------------------------------------------------------------------------
# CLI Interface
# ---------------------------------------------------------------------------


def cmd_channels(args: argparse.Namespace) -> int:
    con = get_publish_db()
    try:
        overview = build_channels_overview(con)
    finally:
        con.close()

    if args.json:
        print(json.dumps({"channels": overview}, ensure_ascii=False, indent=2))
        return 0

    tbl = Table(title="Quản Lý Trạng Thái Kênh, Định Danh Khóa Chống Nhầm Kênh & Tồn Kho Video")
    tbl.add_column("Channel ID", style="bold cyan")
    tbl.add_column("Mkt", justify="center")
    tbl.add_column("Tình trạng", justify="center")
    tbl.add_column("YouTube Handle / UC Khóa Cứng", style="white")
    tbl.add_column("Chrome Profile", style="dim")
    tbl.add_column("Chờ đăng (MP4)", justify="right", style="bold yellow")
    tbl.add_column("Nháp / Hẹn giờ", justify="right", style="magenta")
    tbl.add_column("Đã công khai", justify="right", style="bold green")
    tbl.add_column("Cảnh báo", justify="center")

    for ch in overview:
        if args.channel and ch["channel_id"] != args.channel:
            continue
        b = ch["binding"]
        c = ch["counts"]
        op = b["operational_status"]
        op_str = {
            "active": "[green]active[/green]",
            "warming_up": "[yellow]warming_up[/yellow]",
            "paused": "[red]paused[/red]",
            "standby": "[dim]standby[/dim]",
        }.get(op, op)

        uc_str = (
            f"{b['bound_yt_handle'] or ''} [green]({b['bound_yt_channel_id'][:10]}...)[/green]"
            if b["is_uc_locked"]
            else f"{b['bound_yt_handle'] or '-'} [yellow](Chưa khóa UC)[/yellow]"
        )
        warn_str = "[green]OK[/green]"
        if ch["oauth_mismatch"]:
            warn_str = "[bold red]LỆCH OAUTH![/bold red]"
        elif c["duplicate_or_mismatch"] > 0:
            warn_str = f"[red]{c['duplicate_or_mismatch']} trùng/lệch[/red]"

        tbl.add_row(
            ch["channel_id"],
            str(ch["target_market"]).upper(),
            op_str,
            uc_str.strip(),
            b["chrome_profile_label"] or "-",
            str(c["ready"]),
            f"{c['uploaded_draft']} / {c['scheduled']}",
            str(c["published"]),
            warn_str,
        )
    console.print(tbl)
    return 0


def cmd_bind_channel(args: argparse.Namespace) -> int:
    cfgs = load_all_channel_configs()
    if args.channel not in cfgs:
        raise ValueError(f"Không tìm thấy kênh `{args.channel}` trong config/channels/*.json")

    updates: dict[str, Any] = {}
    if args.yt_channel_id is not None:
        updates["bound_yt_channel_id"] = args.yt_channel_id
    if args.handle is not None:
        updates["bound_yt_handle"] = args.handle
    if args.yt_title is not None:
        updates["bound_yt_title"] = args.yt_title
    if args.chrome_profile is not None:
        updates["chrome_profile_label"] = args.chrome_profile
    if args.operational_status:
        updates["operational_status"] = args.operational_status
    if args.notes is not None:
        updates["notes"] = args.notes

    con = get_publish_db()
    try:
        binding = upsert_channel_binding(con, args.channel, updates, cfg=cfgs[args.channel])
    finally:
        con.close()

    if args.json:
        print(json.dumps({"ok": True, "binding": binding}, ensure_ascii=False, indent=2))
    else:
        console.print(
            f"[bold green]Đã lưu khóa định danh kênh `{args.channel}`:[/bold green] "
            f"UC=`{binding['bound_yt_channel_id'] or '(chưa gán)'}` · Handle=`{binding['bound_yt_handle']}` · "
            f"Profile=`{binding['chrome_profile_label'] or '-'}` · Status=`{binding['operational_status']}`"
        )
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    con = get_publish_db()
    try:
        eps = scan_all_episodes(con, channel_filter=args.channel)
        overview = build_channels_overview(con, episodes=eps if not args.channel else None)
    finally:
        con.close()

    issues: list[dict[str, Any]] = []
    for ch in overview:
        if args.channel and ch["channel_id"] != args.channel:
            continue
        if ch["oauth_mismatch"]:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "OAUTH_CHANNEL_MISMATCH",
                    "target": ch["channel_id"],
                    "detail": f"Token OAuth đang trỏ tới {ch['oauth'].get('yt_channel_id')} khác với UC đã khóa {ch['binding'].get('bound_yt_channel_id')}",
                }
            )

    for e in eps:
        sg = e["safety_guard"]
        if sg["duplicate_mp4_of"]:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "DUPLICATE_MP4_FINGERPRINT",
                    "target": e["episode_key"],
                    "detail": f"Trùng nội dung file MP4 với: {', '.join(sg['duplicate_mp4_of'])}",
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
        if sg["duplicate_title_of"]:
            issues.append(
                {
                    "severity": "HIGH",
                    "type": "DUPLICATE_PUBLISHED_TITLE",
                    "target": e["episode_key"],
                    "detail": f"Trùng tiêu đề với video đã đăng: {', '.join(sg['duplicate_title_of'])}",
                }
            )
        pv_errs = (e.get("param_verification") or {}).get("errors") or []
        for perr in pv_errs:
            issues.append(
                {
                    "severity": "CRITICAL",
                    "type": "LANGUAGE_OR_THUMBNAIL_ERROR",
                    "target": e["episode_key"],
                    "detail": perr,
                }
            )
        if e["mp4_exists"] and e["metadata_audit"]["hard_errors"]:
            issues.append(
                {
                    "severity": "MEDIUM",
                    "type": "SEO_METADATA_HARD_ERROR",
                    "target": e["episode_key"],
                    "detail": e["metadata_audit"]["hard_errors"][0],
                }
            )

    if args.json:
        print(json.dumps({"total_checked": len(eps), "issues_count": len(issues), "issues": issues}, ensure_ascii=False, indent=2))
        return 0

    console.print(f"[bold]Đã kiểm toán {len(eps)} luồng video trên toàn hệ thống -> Phát hiện {len(issues)} vấn đề:[/bold]")
    if not issues:
        console.print("[bold green]✓ SẠCH 100%: Không có file MP4 trùng lặp, không lệch kênh, không trùng tiêu đề đã đăng![/bold green]")
        return 0

    tbl = Table(title="Báo Cáo Kiểm Toán Chống Đăng Trùng & Sai Kênh")
    tbl.add_column("Mức độ", style="bold")
    tbl.add_column("Loại cảnh báo", style="cyan")
    tbl.add_column("Kênh / Tập", style="white")
    tbl.add_column("Chi tiết")
    for it in issues:
        sev = f"[red]{it['severity']}[/red]" if it["severity"] in ("CRITICAL", "HIGH") else f"[yellow]{it['severity']}[/yellow]"
        tbl.add_row(sev, it["type"], it["target"], it["detail"])
    console.print(tbl)
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    con = get_publish_db()
    try:
        eps = scan_all_episodes(con, channel_filter=args.channel, only_with_mp4=args.only_mp4)
    finally:
        con.close()

    if args.json:
        print(json.dumps({"count": len(eps), "episodes": eps}, ensure_ascii=False, indent=2))
        return 0

    tbl = Table(title="Ma Trận Sở Hữu Video, Trạng Thái Xuất Bản & Cờ Chống Trùng / Sai Kênh")
    tbl.add_column("Kênh Sở Hữu", style="bold cyan")
    tbl.add_column("Tập (Slug)", style="white")
    tbl.add_column("Luồng", style="magenta")
    tbl.add_column("MP4", justify="right")
    tbl.add_column("Trạng thái Video", style="bold")
    tbl.add_column("Cờ An Toàn (Anti-Dup / Channel)", justify="center")
    tbl.add_column("YouTube URL", style="green")

    for e in eps:
        mp4_str = f"{e['mp4_size_mb']:.1f} MB" if e["mp4_exists"] else "[dim]building[/dim]"
        st_val = e["publication"]["publish_status"]
        st_fmt = {
            "published": "[bold green]published[/bold green]",
            "scheduled": "[bold yellow]scheduled[/bold yellow]",
            "ready": "[cyan]ready (chưa đăng)[/cyan]",
            "building": "[dim]building[/dim]",
        }.get(st_val, st_val)

        sg = e["safety_guard"]
        if sg["duplicate_mp4_of"] or sg["channel_mismatch_reasons"]:
            guard_str = "[bold red]⛔ CHẶN TRÙNG/SAI KÊNH[/bold red]"
        elif sg["already_uploaded"]:
            guard_str = "[yellow]🔒 ĐÃ ĐĂNG (Locked)[/yellow]"
        elif (e.get("param_verification") or {}).get("errors"):
            guard_str = f"[bold red]⛔ LỖI NGÔN NGỮ/THUMB ({len(e['param_verification']['errors'])})[/bold red]"
        elif e["metadata_audit"]["hard_errors"]:
            guard_str = f"[red]SEO ({len(e['metadata_audit']['hard_errors'])} lỗi)[/red]"
        elif e["mp4_exists"]:
            guard_str = "[green]✓ SẴN SÀNG ĐĂNG[/green]"
        else:
            guard_str = "[dim]Chờ render[/dim]"

        tbl.add_row(
            f"{e['channel_id']} ({e['target_market'].upper()})",
            e["episode_slug"][:34],
            e["stream_type"],
            mp4_str,
            st_fmt,
            guard_str,
            e["publication"]["youtube_url"] or "-",
        )
    console.print(tbl)
    return 0


def cmd_oauth_status(args: argparse.Namespace) -> int:
    con = get_publish_db()
    try:
        overview = build_channels_overview(con)
    finally:
        con.close()

    rows = [c for c in overview if not args.channel or c["channel_id"] == args.channel]
    if args.json:
        print(json.dumps({"client_secrets_present": DEFAULT_CLIENT_SECRETS.is_file(), "channels": rows}, ensure_ascii=False, indent=2))
        return 0

    tbl = Table(title="Trạng Thái Ủy Quyền OAuth Upload & Đối Chiếu Khóa Kênh")
    tbl.add_column("Channel ID", style="cyan")
    tbl.add_column("OAuth API", justify="center")
    tbl.add_column("Kênh YouTube Đang Kết Nối", style="white")
    tbl.add_column("Mã UC Khóa Cứng", style="dim")
    tbl.add_column("Khớp Kênh", justify="center")
    for r in rows:
        oa = r["oauth"]
        b = r["binding"]
        match_str = "[red]SAI KÊNH![/red]" if r["oauth_mismatch"] else ("[green]KHỚP[/green]" if oa.get("authorized") else "-")
        tbl.add_row(
            r["channel_id"],
            "[green]YES[/green]" if oa.get("authorized") else "[yellow]NO[/yellow]",
            oa.get("yt_channel_title") or "-",
            b.get("bound_yt_channel_id") or "(chưa khóa)",
            match_str,
        )
    console.print(tbl)
    return 0


def cmd_oauth_login(args: argparse.Namespace) -> int:
    saved = run_upload_oauth_login(
        args.channel,
        client_secrets_path=Path(args.client_secrets) if args.client_secrets else DEFAULT_CLIENT_SECRETS,
        port=args.port,
    )
    console.print(
        f"[bold green]Thành công & Đã khóa cứng định danh kênh![/bold green] `{args.channel}` <-> "
        f"YouTube: [bold]{saved.get('yt_channel_title')}[/bold] ({saved.get('yt_channel_id')})"
    )
    return 0


def cmd_export_bundle(args: argparse.Namespace) -> int:
    plan_p = Path(args.plan).resolve()
    out_p = Path(args.out).resolve() if args.out else None
    written = export_publish_bundle(plan_p, out_p)
    if args.json:
        print(json.dumps({"ok": True, "bundle_path": str(written)}, ensure_ascii=False))
    else:
        console.print(f"[green]Đã xuất gói xuất bản cho Chrome Extension:[/green] {written}")
    return 0


def cmd_upload(args: argparse.Namespace) -> int:
    plan_p = Path(args.plan).resolve()

    def _cli_prog(sent: int, total: int, msg: str) -> None:
        pct = int(round(sent * 100 / max(1, total)))
        console.print(f"[cyan][{pct:3d}%][/cyan] {msg}")

    res = execute_youtube_upload(
        plan_p,
        privacy_mode=args.privacy,
        publish_at_raw=args.publish_at,
        title_index=args.title_index,
        thumb_name=args.thumb_name,
        category_id=args.category_id,
        contains_synthetic_media=True if args.synthetic_media else None,
        upload_thumbnail=not args.no_thumbnail,
        upload_captions=not args.no_captions,
        force_despite_audit_errors=args.force,
        allow_reupload=args.allow_reupload,
        progress_cb=_cli_prog,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        console.print(f"[bold green]Upload hoàn tất đúng kênh `{res['yt_channel_title']}`![/bold green] URL: {res['youtube_url']}")
        console.print(f"Mở YouTube Studio hoàn thiện thẻ/quiz: {res['studio_url']}")
    return 0


def cmd_comments(args: argparse.Namespace) -> int:
    cfgs = load_all_channel_configs()
    ch_langs = {cid: str(c.get("language") or c.get("target_market") or "vi") for cid, c in cfgs.items()}
    con = get_publish_db()
    try:
        ensure_comment_schema(con)
        if args.video_url:
            vid = extract_youtube_video_id(args.video_url)
            if not vid:
                raise ValueError(f"Link/ID YouTube không hợp lệ: {args.video_url}")
            cid = args.channel or "goc_nhin_vu"
            sync_video_comments_ytdlp(
                con,
                channel_id=cid,
                channel_lang=ch_langs.get(cid, "vi"),
                youtube_video_id=vid,
                max_comments=args.max_comments,
            )
        elif args.sync:
            sql = "SELECT episode_key, channel_id, youtube_video_id FROM episode_publications WHERE youtube_video_id != ''"
            params: list[Any] = []
            if args.channel:
                sql += " AND channel_id = ?"
                params.append(args.channel)
            for r in con.execute(sql, params).fetchall():
                rcid = str(r["channel_id"])
                sync_video_comments_ytdlp(
                    con,
                    channel_id=rcid,
                    channel_lang=ch_langs.get(rcid, "vi"),
                    youtube_video_id=str(r["youtube_video_id"]),
                    episode_key=str(r["episode_key"]),
                    max_comments=args.max_comments,
                )

        insights = summarize_audience_insights(con, channel_id=args.channel)
        comments = query_viewer_comments(con, channel_id=args.channel, channel_langs=ch_langs, limit=30)
    finally:
        con.close()

    if args.json:
        print(json.dumps({"insights": insights, "comments": comments}, ensure_ascii=False, indent=2))
        return 0

    console.print(
        f"[bold cyan]Tổng quan tâm lý khán giả ({args.channel or 'Tất cả kênh'}):[/bold cyan] "
        f"Tổng {insights['total_genuine_comments']} bình luận thật · "
        f"[bold yellow]{insights['needs_reply_count']} cần trả lời[/bold yellow] · "
        f"[green]{insights['replied_count']} đã trả lời[/green] · "
        f"Yêu cầu chủ đề mới: [bold magenta]{insights['intent_breakdown'].get('topic_request', 0)}[/bold magenta] · "
        f"Góp ý kỹ thuật: [red]{insights['intent_breakdown'].get('feedback_critique', 0)}[/red]"
    )
    if comments:
        tbl = Table(title="Bình Luận Ưu Tiên Của Người Xem (Đã Dịch Nghĩa Tiếng Việt & Phân Loại)")
        tbl.add_column("Kênh", style="cyan")
        tbl.add_column("Phân loại", style="magenta")
        tbl.add_column("Likes", justify="right")
        tbl.add_column("Bình luận gốc & Nghĩa Tiếng Việt")
        tbl.add_column("Trạng thái", justify="center")
        for c in comments[:15]:
            txt_show = c["text_original"][:70]
            if c["text_vi_translated"] and c["channel_language"] != "vi":
                txt_show += f"\n[dim cyan]🇻🇳 {c['text_vi_translated'][:85]}[/dim cyan]"
            tbl.add_row(
                c["channel_id"],
                c["intent_category"],
                str(c["likes"]),
                txt_show,
                c["reply_status"],
            )
        console.print(tbl)
    return 0


def cmd_auto_publish(args: argparse.Namespace) -> int:
    res = auto_publish_episode(
        Path(args.plan).resolve(),
        privacy_mode=args.privacy,
        min_buffer_hours=args.min_buffer_hours,
        min_gap_hours=args.min_gap_hours,
        dry_run=bool(args.dry_run),
        fallback_cdp=bool(getattr(args, "fallback_cdp", False)),
        cdp_url=str(getattr(args, "cdp_url", "") or ""),
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        st = res.get("status")
        if st == "uploaded":
            console.print(f"[bold green]✓ {res['message']}[/bold green]")
            console.print(f"  Studio URL: {res.get('studio_url')}")
        elif st in ("dry_run_ready", "dry_run_cdp_ready"):
            console.print(f"[bold cyan]{res['message']}[/bold cyan]")
        else:
            console.print(f"[bold yellow]⚠ {res['message']}[/bold yellow]")
    return 0


def cmd_batch_upload(args: argparse.Namespace) -> int:
    def _cli_hook(snap: dict[str, Any]) -> None:
        if snap.get("state") == "running" and snap.get("current_percent") in (0, 25, 50, 75, 100):
            console.print(f"[cyan]{snap.get('message')}[/cyan]")

    res = run_batch_scheduled_uploads_sync(args.channel, max_videos=args.max_videos, progress_hook=_cli_hook)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        console.print(f"[bold green]{res['message']}[/bold green]")
        for u in res["uploaded"]:
            console.print(f"  ✓ {u['episode_key']} -> {u['youtube_url']} (Schedule: {u['scheduled_publish_at']})")
        for f in res["failed"]:
            console.print(f"  ⚠ {f['episode_key']} -> {f['error'][:200]}")
        for a in res.get("awaiting_review") or []:
            console.print(f"  ⏸ {a['episode_key']} -> chờ duyệt ({a['review_state']})")
    return 0


# ---------------------------------------------------------------------------
# Human review queue CLI (review-queue / approve / reject / review-policy)
# ---------------------------------------------------------------------------


def _suggest_slot_safe(channel_id: str, stream_type: str) -> str:
    try:
        return compute_next_golden_schedule_slot(channel_id, stream_type=stream_type)
    except Exception:
        return ""


def cmd_review_queue(args: argparse.Namespace) -> int:
    cfgs = load_all_channel_configs()
    con = get_publish_db()
    try:
        eps = scan_all_episodes(con, channel_filter=args.channel, only_with_mp4=True)
        queue = build_review_queue(con, eps, cfgs, include_not_required=not args.only_required)
        sheets: list[str] = []
        if args.write_sheets:
            by_key = {e["episode_key"]: e for e in eps}
            for q in queue:
                ep = by_key[q["episode_key"]]
                slot = _suggest_slot_safe(ep["channel_id"], ep["stream_type"])
                sheets.append(str(write_review_sheet(ep, q["review"], suggested_slot=slot)))
        global_on = get_global_approval_setting(con)
    finally:
        con.close()

    if args.json:
        print(json.dumps({"global_require_approval": global_on, "count": len(queue), "queue": queue, "review_sheets": sheets}, ensure_ascii=False, indent=2))
        return 0

    tbl = Table(title=f"Hàng Chờ Duyệt Trước Khi Đăng (bắt buộc duyệt toàn cục: {'BẬT' if global_on else 'tắt'})")
    tbl.add_column("Kênh", style="cyan")
    tbl.add_column("Tập", style="white")
    tbl.add_column("Luồng", style="magenta")
    tbl.add_column("Duyệt", justify="center")
    tbl.add_column("Tiêu đề đang chọn")
    tbl.add_column("Lịch", style="dim")
    tbl.add_column("Lỗi chặn", justify="right")
    styles = {"approved": "green", "pending": "yellow", "stale": "bold red", "rejected": "red", "not_required": "dim"}
    for q in queue:
        st = q["review"]["state"]
        tbl.add_row(
            q["channel_id"],
            q["episode_slug"][:34],
            q["stream_type"],
            f"[{styles.get(st, 'white')}]{st}[/{styles.get(st, 'white')}]",
            (q["selected_title"] or "")[:60],
            q["scheduled_publish_at"] or "-",
            str(len(q["guard_blocks"]) + len(q["hard_errors"])),
        )
    console.print(tbl)
    for s in sheets:
        console.print(f"  📝 {s}")
    return 0


def _apply_review_decision(args: argparse.Namespace, decision: str) -> int:
    plan_p = Path(args.plan).resolve()
    con = get_publish_db()
    try:
        payload = find_episode_payload(con, plan_p)
        sg = payload["safety_guard"]
        if decision == "approved":
            pv_errs = list((payload.get("param_verification") or {}).get("errors") or [])
            ma_errs = list((payload.get("metadata_audit") or {}).get("hard_errors") or [])
            blocks = [*(sg.get("block_reasons") or []), *pv_errs, *ma_errs]
            if blocks:
                raise ValueError("Không duyệt được vì còn lỗi chặn:\n  - " + "\n  - ".join(blocks))
            updates: dict[str, Any] = {}
            if args.title_index is not None:
                if not (0 <= args.title_index < len(payload["title_options"])):
                    raise ValueError(f"--title-index ngoài phạm vi 0..{len(payload['title_options']) - 1}")
                updates["selected_title_index"] = args.title_index
            if args.thumb_name:
                if args.thumb_name not in {t["name"] for t in payload["thumbnails"]}:
                    raise ValueError(f"Không tìm thấy thumbnail `{args.thumb_name}` trong tập.")
                updates["selected_thumb_name"] = args.thumb_name
            publish_at = args.publish_at
            if args.auto_slot and not publish_at:
                publish_at = compute_next_golden_schedule_slot(payload["channel_id"], stream_type=payload["stream_type"])
            if publish_at:
                normalize_rfc3339_publish_at(publish_at)  # validate format early
                updates["scheduled_publish_at"] = publish_at
                updates["privacy_mode"] = "scheduled"
            if updates:
                rec = upsert_publication_record(
                    con,
                    episode_key=payload["episode_key"],
                    channel_id=payload["channel_id"],
                    episode_slug=payload["episode_slug"],
                    stream_type=payload["stream_type"],
                    updates=updates,
                )
                payload = build_publish_payload(plan_p, pub_record=rec, db_con=con)
        record_review_decision(con, payload, decision=decision, reviewer=args.reviewer, note=args.note)
        log_audit_event(
            con,
            f"review_{decision}",
            f"reviewer={args.reviewer or '-'}; note={args.note or '-'}",
            channel_id=payload["channel_id"],
            episode_key=payload["episode_key"],
        )
        state = get_review_state(con, payload, load_all_channel_configs().get(payload["channel_id"]))
    finally:
        con.close()

    out = {
        "ok": True,
        "episode_key": payload["episode_key"],
        "decision": decision,
        "selected_title": payload["selected_title"],
        "scheduled_publish_at": payload["publication"]["scheduled_publish_at"],
        "review": state,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        color = "green" if decision == "approved" else "yellow"
        console.print(f"[bold {color}]{decision.upper()}[/bold {color}] {payload['episode_key']} — {payload['selected_title']}")
        if out["scheduled_publish_at"]:
            console.print(f"  Lịch đăng (giờ VN): {out['scheduled_publish_at']}")
    return 0


def cmd_approve(args: argparse.Namespace) -> int:
    return _apply_review_decision(args, "approved")


def cmd_reject(args: argparse.Namespace) -> int:
    return _apply_review_decision(args, "rejected")


def cmd_review_policy(args: argparse.Namespace) -> int:
    cfgs = load_all_channel_configs()
    con = get_publish_db()
    try:
        if args.set_global is not None:
            set_global_approval_setting(con, args.set_global == "on")
            log_audit_event(con, "review_policy_updated", f"global_require_approval={args.set_global}")
        global_on = get_global_approval_setting(con)
    finally:
        con.close()
    rows = []
    for cid, cfg in sorted(cfgs.items()):
        policy = cfg.get("publish_policy") or {}
        rows.append(
            {
                "channel_id": cid,
                "require_approval": channel_requires_approval(cfg, global_default=global_on),
                "source": "channel_config" if "require_human_approval" in policy else "global",
                "has_custom_schedule": bool(get_stream_schedule(cfg, "long") or get_stream_schedule(cfg, "short")),
            }
        )
    if args.json:
        print(json.dumps({"global_require_approval": global_on, "channels": rows}, ensure_ascii=False, indent=2))
        return 0
    tbl = Table(title=f"Chính Sách Duyệt & Lịch Đăng (toàn cục: {'BẬT' if global_on else 'tắt'})")
    tbl.add_column("Kênh", style="cyan")
    tbl.add_column("Bắt buộc duyệt", justify="center")
    tbl.add_column("Nguồn", style="dim")
    tbl.add_column("Lịch riêng", justify="center")
    for r in rows:
        tbl.add_row(
            r["channel_id"],
            "[green]CÓ[/green]" if r["require_approval"] else "không",
            r["source"],
            "✓" if r["has_custom_schedule"] else "-",
        )
    console.print(tbl)
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    srv = create_publish_hub_server(host=args.host, port=args.port)
    url = f"http://{args.host}:{args.port}"
    console.print(
        f"[bold green]SVP YouTube Publish Hub & Safety Control Center đang chạy tại:[/bold green] {url}\n"
        f"  - Quản lý trạng thái kênh, tồn kho video, khóa chống đăng trùng & chống sai kênh.\n"
        f"  - Nhấn Ctrl+C để dừng server."
    )
    if args.open_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[yellow]Đã dừng Publish Hub Server.[/yellow]")
    finally:
        srv.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="YouTube Official Publisher, Channel/Video Safety Registry & Studio Bridge")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ch = sub.add_parser("channels", help="Show all channels operational status, UC binding locks & video inventory")
    p_ch.add_argument("--channel", default="")
    p_ch.add_argument("--json", action="store_true")

    p_bc = sub.add_parser("bind-channel", help="Lock a studio channel_id to a real YouTube UC... ID, @handle & Chrome profile")
    p_bc.add_argument("--channel", required=True)
    p_bc.add_argument("--yt-channel-id", default=None, help="Real YouTube Channel ID starting with UC...")
    p_bc.add_argument("--handle", default=None, help="YouTube @handle (e.g. @GocNhinCuaVu)")
    p_bc.add_argument("--yt-title", default=None, help="Real YouTube Channel display title")
    p_bc.add_argument("--chrome-profile", default=None, help="Browser/Chrome Profile label for this channel")
    p_bc.add_argument("--operational-status", choices=["active", "warming_up", "paused", "standby"], default="")
    p_bc.add_argument("--notes", default=None)
    p_bc.add_argument("--json", action="store_true")

    p_au = sub.add_parser("audit", help="Scan all channels & videos for duplicate MP4s, duplicate titles, or wrong-channel leaks")
    p_au.add_argument("--channel", default="")
    p_au.add_argument("--json", action="store_true")

    p_ls = sub.add_parser("list", help="List all channel episodes, ownership, publish status & anti-duplicate safety flags")
    p_ls.add_argument("--channel", default="")
    p_ls.add_argument("--only-mp4", action="store_true")
    p_ls.add_argument("--json", action="store_true")

    p_os = sub.add_parser("oauth-status", help="Check per-channel isolated YouTube Upload OAuth status & UC match")
    p_os.add_argument("--channel", default="")
    p_os.add_argument("--json", action="store_true")

    p_ol = sub.add_parser("oauth-login", help="Authorize YouTube Data API v3 upload token & lock channel UC... identity")
    p_ol.add_argument("--channel", required=True)
    p_ol.add_argument("--client-secrets", default="")
    p_ol.add_argument("--port", type=int, default=8766)

    p_eb = sub.add_parser("export-bundle", help="Export publish_bundle.json for offline Chrome Extension autofill")
    p_eb.add_argument("--plan", required=True)
    p_eb.add_argument("--out", default="")
    p_eb.add_argument("--json", action="store_true")

    p_up = sub.add_parser("upload", help="Upload MP4 + Thumbnail + SRT with anti-duplicate & anti-wrong-channel guards")
    p_up.add_argument("--plan", required=True)
    p_up.add_argument("--privacy", choices=["private", "unlisted", "public", "scheduled"], default="private")
    p_up.add_argument("--publish-at", default="")
    p_up.add_argument("--title-index", type=int, default=None, help="Default: the title selected in the publish hub / approval")
    p_up.add_argument("--thumb-name", default="")
    p_up.add_argument("--category-id", default="")
    p_up.add_argument("--synthetic-media", action="store_true")
    p_up.add_argument("--no-thumbnail", action="store_true")
    p_up.add_argument("--no-captions", action="store_true")
    p_up.add_argument("--force", action="store_true", help="Bypass SEO metadata hard errors")
    p_up.add_argument("--allow-reupload", action="store_true", help="Explicitly override duplicate upload lock")
    p_up.add_argument("--json", action="store_true")

    p_cm = sub.add_parser("comments", help="Sync, translate, analyze viewer comments & extract next-video requests")
    p_cm.add_argument("--channel", default="")
    p_cm.add_argument("--video-url", default="", help="Sync comments from a specific YouTube video URL/ID")
    p_cm.add_argument("--sync", action="store_true", help="Sync comments across all published episodes with YouTube URLs")
    p_cm.add_argument("--max-comments", type=int, default=40)
    p_cm.add_argument("--json", action="store_true")

    p_ap = sub.add_parser(
        "auto-publish",
        help="Autopilot Stage 7: Upload MP4+Thumb+SRT via YouTube API (with optional Playwright CDP fallback)",
    )
    p_ap.add_argument("--plan", required=True, help="Path to script_plan.json")
    p_ap.add_argument("--privacy", choices=["private", "scheduled", "unlisted"], default="private")
    p_ap.add_argument("--min-buffer-hours", type=int, default=2, help="Minimum hours from now before scheduled publish (default: 2)")
    p_ap.add_argument("--min-gap-hours", type=int, default=24, help="Minimum hours between two scheduled videos on the same channel (default: 24)")
    p_ap.add_argument("--fallback-cdp", action="store_true", help="Automatically fall back to Playwright CDP / Persistent Channel Profile when OAuth is missing or API quota is exceeded")
    p_ap.add_argument("--cdp-url", default="", help="Optional running Chrome/Brave remote debugging URL (e.g. http://127.0.0.1:9222)")
    p_ap.add_argument("--dry-run", action="store_true", help="Compute schedule & verify OAuth/QA without uploading")
    p_ap.add_argument("--json", action="store_true")

    p_bu = sub.add_parser("batch-upload", help="Sequentially upload & schedule all ready episodes for a channel via YouTube API")
    p_bu.add_argument("--channel", required=True)
    p_bu.add_argument("--max-videos", type=int, default=5)
    p_bu.add_argument("--json", action="store_true")

    p_rq = sub.add_parser("review-queue", help="List finished, not-yet-uploaded videos with their human review state")
    p_rq.add_argument("--channel", default="")
    p_rq.add_argument("--only-required", action="store_true", help="Only channels where approval is required")
    p_rq.add_argument("--write-sheets", action="store_true", help="Write review_sheet.md next to each script_plan.json")
    p_rq.add_argument("--json", action="store_true")

    for name, help_txt in (
        ("approve", "Approve one video (binds MP4 fingerprint + metadata); optionally pick title/thumb/schedule"),
        ("reject", "Reject one video with a reason (blocks upload until approved again)"),
    ):
        p_rv = sub.add_parser(name, help=help_txt)
        p_rv.add_argument("--plan", required=True, help="Path to script_plan.json of the stream")
        p_rv.add_argument("--reviewer", default="")
        p_rv.add_argument("--note", default="")
        p_rv.add_argument("--json", action="store_true")
        if name == "approve":
            p_rv.add_argument("--title-index", type=int, default=None)
            p_rv.add_argument("--thumb-name", default="")
            p_rv.add_argument("--publish-at", default="", help="Schedule in VN time, e.g. 2026-12-20T19:30")
            p_rv.add_argument("--auto-slot", action="store_true", help="Pick the next free slot from the channel schedule")

    p_rp = sub.add_parser("review-policy", help="Show / set which channels require human approval before upload")
    p_rp.add_argument("--set-global", choices=["on", "off"], default=None)
    p_rp.add_argument("--json", action="store_true")

    p_wm = sub.add_parser(
        "set-watermark",
        help="Push standout channel logo watermark (150x150 PNG) to YouTube Branding Watermark API",
    )
    p_wm.add_argument("--channel", default="", help="Target channel_id")
    p_wm.add_argument("--all-oauth", action="store_true", help="Update all OAuth-connected non-sleep channels")
    p_wm.add_argument("--png", default="", help="Optional custom 150x150 PNG path")
    p_wm.add_argument("--json", action="store_true")

    p_rt = sub.add_parser(
        "retry-thumbnails",
        help="Retry uploading custom thumbnails via API for live/scheduled videos missing custom thumbnails",
    )
    p_rt.add_argument("--channel", required=True, help="Target channel_id")
    p_rt.add_argument("--video-id", default="", help="Optional specific YouTube video ID")
    p_rt.add_argument("--thumb", default="", help="Optional explicit thumbnail image path (when --video-id is used)")
    p_rt.add_argument("--json", action="store_true")

    p_sv = sub.add_parser("serve", help="Launch Multi-Channel Safety Control Center & Chrome Extension Bridge")
    p_sv.add_argument("--host", default="127.0.0.1")
    p_sv.add_argument("--port", type=int, default=8787)
    p_sv.add_argument("--open-browser", action="store_true")

    return p


def main() -> int:
    configure_stdio()
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {
        "channels": cmd_channels,
        "bind-channel": cmd_bind_channel,
        "audit": cmd_audit,
        "list": cmd_list,
        "oauth-status": cmd_oauth_status,
        "oauth-login": cmd_oauth_login,
        "export-bundle": cmd_export_bundle,
        "upload": cmd_upload,
        "auto-publish": cmd_auto_publish,
        "batch-upload": cmd_batch_upload,
        "comments": cmd_comments,
        "review-queue": cmd_review_queue,
        "approve": cmd_approve,
        "reject": cmd_reject,
        "review-policy": cmd_review_policy,
        "set-watermark": cmd_set_watermark,
        "retry-thumbnails": cmd_retry_thumbnails,
        "serve": cmd_serve,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
