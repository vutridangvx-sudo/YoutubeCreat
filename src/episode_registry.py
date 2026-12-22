"""Unified EpisodeRegistry facade consolidating episode lifecycle state across
per-channel SQLite DBs (`data/<channel_id>.db`) and the central Publish Hub DB
(`data/publish_hub.db`).

Deepening #3 (SSOT):
- Centralizes canonical episode identity (`episode_key` <-> `run_slug` mapping).
- Eliminates split-brain state collapse (`scheduled` overwritten as `published`).
- Provides injectable paths (`data_dir`, `publish_db_path`, `runs_dir`) so unit
  tests can exercise the full registry against isolated temp/in-memory SQLite DBs.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = ROOT_DIR / "data"
DEFAULT_RUNS_DIR = ROOT_DIR / "runs"
DEFAULT_PUBLISH_DB = DEFAULT_DATA_DIR / "publish_hub.db"

_PUBLISH_HUB_AUTHORITATIVE_STATES = frozenset(
    {
        "published",
        "scheduled",
        "uploaded_private",
        "uploaded_unlisted",
        "uploading",
        "failed",
    }
)
_PUBLISH_HUB_PROTECTED_FROM_IMPORT = frozenset(
    {
        "published",
        "scheduled",
        "uploaded_private",
        "uploaded_unlisted",
        "uploading",
    }
)


# ---------------------------------------------------------------------------
# Canonical Episode Identity & Slug Normalization (SSOT)
# ---------------------------------------------------------------------------


def make_episode_key(channel_id: str, episode_slug: str, stream_type: str) -> str:
    return f"{channel_id}::{episode_slug}::{stream_type}"


def candidate_run_slugs(episode_slug: str, stream_type: str) -> tuple[str, ...]:
    """Return ordered candidate `productions.run_slug` values for a stream."""
    slug = str(episode_slug or "").strip()
    stream = str(stream_type or "long").strip() or "long"
    if not slug:
        return ()
    if stream == "short" and not slug.endswith("_short") and not slug.endswith("__short"):
        return (f"{slug}__{stream}", f"{slug}_{stream}")
    cands: list[str] = [f"{slug}__{stream}", f"{slug}_{stream}", slug]
    # Deduplicate while preserving priority order
    seen: set[str] = set()
    ordered: list[str] = []
    for c in cands:
        if c not in seen:
            seen.add(c)
            ordered.append(c)
    return tuple(ordered)


def parse_run_slug(
    run_slug: str,
    *,
    channel_runs_dir: Path | None = None,
) -> tuple[str, str]:
    """Parse a `productions.run_slug` into `(episode_slug, stream_type)`."""
    rslug = str(run_slug or "").strip()
    if not rslug:
        return "", "long"
    if rslug.endswith("__long"):
        return rslug[:-6], "long"
    if rslug.endswith("__short"):
        return rslug[:-7], "short"
    if channel_runs_dir is not None and (channel_runs_dir / rslug).is_dir():
        return rslug, ("short" if rslug.endswith("_short") else "long")
    if rslug.endswith("_long"):
        return rslug[:-5], "long"
    if rslug.endswith("_short"):
        return rslug[:-6], "short"
    return rslug, "long"


def match_production_record(
    episode_slug: str,
    productions: dict[str, dict[str, Any]],
    *,
    stream_type: str = "",
) -> dict[str, Any] | None:
    """Match an episode (and optional stream) against a `productions` map without
    false prefix collisions (e.g. `ep01` will NOT match `ep01_bonus`)."""
    slug = str(episode_slug or "").strip()
    if not slug or not productions:
        return None
    if stream_type:
        for cand in candidate_run_slugs(slug, stream_type):
            if cand in productions:
                return productions[cand]
        if stream_type == "short" and slug in productions:
            return productions[slug]
        return None

    for cand in (
        slug,
        f"{slug}__long",
        f"{slug}_long",
        f"{slug}__short",
        f"{slug}_short",
    ):
        if cand in productions:
            return productions[cand]

    # Allow variant shorts like `<slug>__short_b` belonging to the same episode
    for key, info in productions.items():
        if key.startswith(f"{slug}__"):
            return info
    return None


def is_production_published(prod_info: dict[str, Any] | None) -> bool:
    """True when an episode record represents a live/published (or legacy URL-bound) video.

    Preserves safety for `_cache` reclamation: `draft_ready`, `ready`, `building`,
    `failed`, `uploading` are NEVER considered published.
    """
    if not prod_info:
        return False
    status = str(prod_info.get("publish_status") or "").strip().lower()
    url = str(prod_info.get("youtube_url") or "").strip()
    if status == "published":
        return True
    if status in ("draft_ready", "ready", "building", "failed", "uploading"):
        return False
    return bool(url)


# ---------------------------------------------------------------------------
# EpisodeRegistry Deep Facade
# ---------------------------------------------------------------------------


class EpisodeRegistry:
    """Single-interface registry bridging `data/<cid>.db` and `data/publish_hub.db`."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        publish_db_path: Path | None = None,
        runs_dir: Path | None = None,
    ) -> None:
        self.data_dir = Path(data_dir) if data_dir is not None else DEFAULT_DATA_DIR
        self.publish_db_path = (
            Path(publish_db_path)
            if publish_db_path is not None
            else (self.data_dir / "publish_hub.db")
        )
        self.runs_dir = Path(runs_dir) if runs_dir is not None else DEFAULT_RUNS_DIR

    def channel_db_path(self, channel_id: str) -> Path:
        cid = str(channel_id or "").strip()
        if not cid:
            return self.data_dir / "channel_registry.db"
        return self.data_dir / f"{cid}.db"

    def load_channel_productions(
        self,
        channel_id: str,
        *,
        include_publish_hub: bool = True,
    ) -> dict[str, dict[str, Any]]:
        """Load unified production status map for `channel_id`.

        Reads `data/<channel_id>.db` (`productions` table, tolerant of minimal
        3-column test schemas) and overlays authoritative lifecycle records from
        `publish_hub.db` (`episode_publications`) when present.
        """
        out: dict[str, dict[str, Any]] = {}
        ch_db = self.channel_db_path(channel_id)
        if ch_db.is_file():
            conn = sqlite3.connect(str(ch_db), timeout=10.0)
            conn.row_factory = sqlite3.Row
            try:
                cols = {
                    str(r[1])
                    for r in conn.execute("PRAGMA table_info(productions)").fetchall()
                }
                if "run_slug" in cols:
                    sel_cols = ["run_slug"]
                    for optional_col in ("publish_status", "youtube_url", "published_at"):
                        if optional_col in cols:
                            sel_cols.append(optional_col)
                    rows = conn.execute(
                        f"SELECT {', '.join(sel_cols)} FROM productions"
                    ).fetchall()
                    for r in rows:
                        rslug = str(r["run_slug"] or "").strip()
                        if not rslug:
                            continue
                        out[rslug] = {
                            "publish_status": str(r["publish_status"] or "") if "publish_status" in cols else "",
                            "youtube_url": str(r["youtube_url"] or "") if "youtube_url" in cols else "",
                            "published_at": str(r["published_at"] or "") if "published_at" in cols else "",
                            "source": "channel_db",
                        }
            except sqlite3.Error:
                return out
            finally:
                conn.close()

        if include_publish_hub and self.publish_db_path.is_file():
            pcon = sqlite3.connect(str(self.publish_db_path), timeout=10.0)
            pcon.row_factory = sqlite3.Row
            try:
                has_tbl = pcon.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='episode_publications'"
                ).fetchone()
                if has_tbl:
                    prows = pcon.execute(
                        """
                        SELECT episode_slug, stream_type, publish_status, youtube_url,
                               youtube_video_id, scheduled_publish_at, uploaded_at
                        FROM episode_publications
                        WHERE channel_id = ?
                        """,
                        (channel_id,),
                    ).fetchall()
                    for pr in prows:
                        ep_slug = str(pr["episode_slug"] or "").strip()
                        st = str(pr["stream_type"] or "long").strip() or "long"
                        p_status = str(pr["publish_status"] or "").strip()
                        p_url = str(pr["youtube_url"] or "").strip()
                        if not ep_slug:
                            continue
                        if p_status not in _PUBLISH_HUB_AUTHORITATIVE_STATES and not p_url:
                            continue
                        # Find existing matching key or use canonical `<ep_slug>__<stream>`
                        target_key = f"{ep_slug}__{st}"
                        for cand in candidate_run_slugs(ep_slug, st):
                            if cand in out:
                                target_key = cand
                                break
                        existing = out.get(target_key) or {}
                        out[target_key] = {
                            **existing,
                            "publish_status": p_status or existing.get("publish_status", ""),
                            "youtube_url": p_url or existing.get("youtube_url", ""),
                            "youtube_video_id": str(pr["youtube_video_id"] or ""),
                            "scheduled_publish_at": str(pr["scheduled_publish_at"] or ""),
                            "uploaded_at": str(pr["uploaded_at"] or ""),
                            "source": "publish_hub",
                        }
            except sqlite3.Error:
                return out
            finally:
                pcon.close()

        return out

    def sync_publication_to_channel_db(
        self,
        con: sqlite3.Connection,
        *,
        channel_id: str,
        episode_slug: str,
        stream_type: str,
        episode_key: str,
        publish_status: str,
        youtube_url: str,
        scheduled_publish_at: str = "",
        uploaded_at: str = "",
        now_iso: str = "",
        mark_published_fn: Callable[[str, str, str, str], dict[str, Any]] | None = None,
        audit_fn: Callable[..., Any] | None = None,
    ) -> bool:
        """Mirror a confirmed `published`/`scheduled` URL back into `data/<cid>.db`."""
        if publish_status not in ("published", "scheduled") or not youtube_url:
            return False
        eff_now = now_iso or dt.datetime.now().isoformat(timespec="seconds")
        ts = scheduled_publish_at or uploaded_at or eff_now
        if mark_published_fn is None:
            from channel_manager import mark_run_published as _default_mark

            mark_published_fn = _default_mark

        for cand_slug in candidate_run_slugs(episode_slug, stream_type):
            try:
                res = mark_published_fn(channel_id, cand_slug, youtube_url, ts)
                if isinstance(res, dict) and res.get("updated"):
                    return True
            except Exception as sync_exc:
                if audit_fn is not None:
                    audit_fn(
                        con,
                        "channel_db_sync_warning",
                        f"mark_run_published failed for {cand_slug}: {sync_exc}",
                        channel_id=channel_id,
                        episode_key=episode_key,
                    )
        return False

    def import_published_from_channel_dbs(
        self,
        con: sqlite3.Connection,
        channel_ids: list[str],
        *,
        get_channel_conn_fn: Callable[[str], sqlite3.Connection] | None = None,
        get_pub_fn: Callable[[sqlite3.Connection, str], dict[str, Any]] | None = None,
        upsert_pub_fn: Callable[..., dict[str, Any]] | None = None,
        audit_fn: Callable[..., Any] | None = None,
    ) -> int:
        """Import episodes marked `published` in `data/<cid>.db` into `publish_hub.db`
        WITHOUT overwriting richer hub states (`scheduled`, `uploaded_private`, etc.)."""
        if get_channel_conn_fn is None:
            from channel_manager import get_conn as _default_ch_conn

            get_channel_conn_fn = _default_ch_conn
        if get_pub_fn is None or upsert_pub_fn is None:
            from youtube_publisher import (
                get_publication_record as _default_get_pub,
                upsert_publication_record as _default_upsert_pub,
            )

            get_pub_fn = get_pub_fn or _default_get_pub
            upsert_pub_fn = upsert_pub_fn or _default_upsert_pub

        imported = 0
        for cid in channel_ids:
            db_file = self.channel_db_path(cid)
            if not db_file.is_file():
                continue
            try:
                ch_con = get_channel_conn_fn(cid)
                try:
                    rows = ch_con.execute(
                        """
                        SELECT run_slug, publish_status, youtube_url, published_at
                        FROM productions
                        WHERE publish_status = 'published' OR COALESCE(youtube_url, '') != ''
                        """
                    ).fetchall()
                finally:
                    ch_con.close()
            except sqlite3.Error as db_exc:
                if audit_fn is not None:
                    audit_fn(
                        con,
                        "channel_db_import_warning",
                        f"failed reading {db_file.name}: {db_exc}",
                        channel_id=cid,
                    )
                continue

            ch_runs_dir = self.runs_dir / cid
            for r in rows:
                rslug = str(r["run_slug"] or "").strip()
                yt_url = str(r["youtube_url"] or "").strip()
                pub_at = str(r["published_at"] or "").strip()
                if not rslug:
                    continue
                ep_slug, st = parse_run_slug(rslug, channel_runs_dir=ch_runs_dir)
                ep_key = make_episode_key(cid, ep_slug, st)
                existing = get_pub_fn(con, ep_key)
                ex_status = str((existing or {}).get("publish_status") or "").strip()
                ex_url = str((existing or {}).get("youtube_url") or "").strip()

                # Never collapse a richer publish_hub state (e.g. `scheduled`) into `published`
                if existing and ex_status in _PUBLISH_HUB_PROTECTED_FROM_IMPORT and ex_url:
                    continue
                if not existing or ((ex_status == "ready" or not ex_url) and yt_url):
                    try:
                        upsert_pub_fn(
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
                        imported += 1
                    except Exception as sync_exc:
                        if audit_fn is not None:
                            audit_fn(
                                con,
                                "channel_db_import_warning",
                                f"import failed for {rslug}: {sync_exc}",
                                channel_id=cid,
                                episode_key=ep_key,
                            )
        return imported

    def reset_episode_publication(
        self,
        con: sqlite3.Connection,
        *,
        channel_id: str,
        episode_key: str,
        episode_slug: str,
        stream_type: str,
        youtube_video_id: str = "",
        db_status: str = "",
        detail: str = "",
        note_msg: str = "",
        now_iso: str = "",
        audit_fn: Callable[..., Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically reset a deleted/removed YouTube upload back to `ready` in
        `publish_hub.db` and `draft_ready` across matching slugs in `data/<cid>.db`."""
        eff_now = now_iso or dt.datetime.now().isoformat(timespec="seconds")
        eff_note = note_msg or f"Auto-reset ({eff_now}): YouTube video {youtube_video_id} removed by uploader"
        con.execute(
            """
            UPDATE episode_publications
            SET publish_status = 'ready',
                youtube_video_id = '',
                youtube_url = '',
                studio_url = '',
                scheduled_publish_at = '',
                uploaded_at = '',
                mp4_fingerprint = '',
                last_error = ?,
                updated_at = ?
            WHERE episode_key = ?
            """,
            (eff_note, eff_now, episode_key),
        )
        if audit_fn is not None:
            audit_fn(
                con,
                "LIVE_RECONCILE_RESET",
                f"Reset {episode_key} from {db_status or 'unknown'} -> ready (YouTube {youtube_video_id}: {detail})",
                channel_id=channel_id,
                episode_key=episode_key,
            )

        ch_rows_reset = 0
        ch_db = self.channel_db_path(channel_id)
        if ch_db.is_file():
            cands = candidate_run_slugs(episode_slug, stream_type)
            c_con = sqlite3.connect(str(ch_db), timeout=5.0)
            try:
                placeholders = ", ".join("?" for _ in cands)
                params: list[Any] = list(cands)
                where_parts: list[str] = []
                if placeholders:
                    where_parts.append(f"run_slug IN ({placeholders})")
                if youtube_video_id:
                    where_parts.append("youtube_url LIKE ?")
                    params.append(f"%{youtube_video_id}%")
                if where_parts:
                    cur = c_con.execute(
                        f"""
                        UPDATE productions
                        SET publish_status = 'draft_ready',
                            youtube_url = '',
                            published_at = ''
                        WHERE {' OR '.join(where_parts)}
                        """,
                        params,
                    )
                    ch_rows_reset = int(cur.rowcount or 0)
                    c_con.commit()
            finally:
                c_con.close()

        return {
            "episode_key": episode_key,
            "channel_id": channel_id,
            "action_taken": "reset_to_ready",
            "channel_db_rows_reset": ch_rows_reset,
        }

    def list_runway(
        self,
        con: sqlite3.Connection,
        *,
        channel_id: str = "",
    ) -> dict[str, list[dict[str, Any]]]:
        """Return grouped episode runway (`scheduled`, `ready`, `published`, `other`)
        directly from a `publish_hub` SQLite connection (works with `:memory:`)."""
        buckets: dict[str, list[dict[str, Any]]] = {
            "scheduled": [],
            "ready": [],
            "published": [],
            "other": [],
        }
        q = """
            SELECT episode_key, channel_id, episode_slug, stream_type,
                   publish_status, youtube_video_id, youtube_url,
                   scheduled_publish_at, uploaded_at, updated_at
            FROM episode_publications
        """
        params: tuple[Any, ...] = ()
        if channel_id:
            q += " WHERE channel_id = ?"
            params = (channel_id,)
        q += " ORDER BY COALESCE(NULLIF(scheduled_publish_at, ''), updated_at) ASC"
        rows = con.execute(q, params).fetchall()
        for r in rows:
            rec = dict(r)
            st = str(rec.get("publish_status") or "").strip()
            if st in ("scheduled", "ready", "published"):
                buckets[st].append(rec)
            else:
                buckets["other"].append(rec)
        return buckets
