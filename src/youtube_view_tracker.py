#!/usr/bin/env python3
"""
Daily Multi-Channel & Video View Tracker (`youtube_view_tracker.py`)

Zero-API-key daily view/engagement scanner for Notion Video Studio Control Center:
- Scans published video URLs (YouTube Long/Shorts, TikTok, Reels via `yt_dlp`)
- Scans YouTube channel handles/URLs (`/videos` + `/shorts`) to capture channel-wide
  video counts, total views, and newly uploaded videos (even before manual link entry)
- Persists daily snapshots in `data/view_metrics.db` to compute:
  * `current_views`
  * `delta_24h` (gain vs previous day snapshot)
  * `views_24h_first` (first 24-48h benchmark)
  * `views_7d` (7-day benchmark)
  * `daily_history_str` (compact 7-day trend string for Notion table column)
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import yt_dlp
from rich.console import Console
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
DEFAULT_DB_PATH = ROOT_DIR / "data" / "view_metrics.db"

from youtube_analytics_ro import (  # noqa: E402
    ensure_analytics_schema,
    get_stored_analytics_map,
    list_authorized_channels,
    sync_channel_analytics_api,
)

console = Console()


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def extract_video_key(url: str) -> str:
    s = (url or "").strip()
    if not s:
        return ""
    parsed = urlparse(s)
    host = (parsed.netloc or "").lower()
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        if vid:
            return f"yt:{vid}"
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return f"yt:{qs['v'][0]}"
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            return f"yt:{parts[1]}"
    if "tiktok.com" in host:
        m = re.search(r"/video/(\d+)", parsed.path)
        if m:
            return f"tt:{m.group(1)}"
    return f"url:{s}"


def normalize_channel_url(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://")):
        return s.rstrip("/")
    if s.startswith("UC") and len(s) >= 22:
        return f"https://www.youtube.com/channel/{s}"
    handle = s if s.startswith("@") else f"@{s}"
    return f"https://www.youtube.com/{handle}"


def get_db(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS video_daily_views (
            video_key TEXT NOT NULL,
            snapshot_date TEXT NOT NULL,
            scanned_at TEXT NOT NULL,
            channel_id TEXT DEFAULT '',
            notion_page_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            url TEXT NOT NULL,
            upload_date TEXT DEFAULT '',
            duration_sec REAL DEFAULT 0.0,
            view_count INTEGER DEFAULT 0,
            like_count INTEGER DEFAULT 0,
            comment_count INTEGER DEFAULT 0,
            PRIMARY KEY (video_key, snapshot_date)
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS channel_daily_views (
            channel_id TEXT NOT NULL,
            snapshot_date TEXT NOT NULL,
            scanned_at TEXT NOT NULL,
            channel_url TEXT NOT NULL,
            video_count INTEGER DEFAULT 0,
            total_views INTEGER DEFAULT 0,
            subscriber_count INTEGER DEFAULT 0,
            PRIMARY KEY (channel_id, snapshot_date)
        )
        """
    )
    con.commit()
    return con


def _fmt_int(val: int | None) -> str:
    if val is None:
        return "0"
    return f"{int(val):,}".replace(",", ".")


def _parse_upload_date(raw: str | None) -> str:
    s = str(raw or "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return ""


class _SilentLogger:
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        pass

    def error(self, msg: str) -> None:
        pass


def fetch_single_video_metrics(url: str) -> dict[str, Any]:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "logger": _SilentLogger(),
        "skip_download": True,
        "extract_flat": False,
        "socket_timeout": 20,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError(f"Empty metadata for {url}")
    vid = info.get("id") or ""
    webpage_url = info.get("webpage_url") or url
    return {
        "video_key": extract_video_key(webpage_url) or (f"yt:{vid}" if vid else f"url:{url}"),
        "url": webpage_url,
        "title": info.get("title") or "",
        "upload_date": _parse_upload_date(info.get("upload_date")),
        "duration_sec": float(info.get("duration") or 0.0),
        "view_count": int(info.get("view_count") or 0),
        "like_count": int(info.get("like_count") or 0),
        "comment_count": int(info.get("comment_count") or 0),
        "channel_url": info.get("channel_url") or info.get("uploader_url") or "",
    }


def fetch_channel_public_videos(channel_input: str, max_per_tab: int = 50) -> dict[str, Any]:
    base_url = normalize_channel_url(channel_input)
    if not base_url:
        return {"channel_url": "", "subscriber_count": 0, "videos": [], "error": "empty_url"}

    seen: dict[str, dict[str, Any]] = {}
    sub_count = 0
    errors: list[str] = []

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "logger": _SilentLogger(),
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": max_per_tab,
        "socket_timeout": 20,
        "ignoreerrors": True,
    }

    for tab in ("videos", "shorts"):
        tab_url = f"{base_url}/{tab}"
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(tab_url, download=False)
            if not info:
                continue
            if info.get("channel_follower_count"):
                sub_count = max(sub_count, int(info["channel_follower_count"]))
            for entry in info.get("entries") or []:
                if not entry or not entry.get("id"):
                    continue
                vid = str(entry["id"])
                vkey = f"yt:{vid}"
                is_short = tab == "shorts" or "/shorts/" in str(entry.get("url") or "")
                v_url = (
                    f"https://www.youtube.com/shorts/{vid}"
                    if is_short
                    else f"https://www.youtube.com/watch?v={vid}"
                )
                seen[vkey] = {
                    "video_key": vkey,
                    "video_id": vid,
                    "url": v_url,
                    "format_guess": "Short 9:16" if is_short else "Long 16:9",
                    "title": entry.get("title") or "",
                    "duration_sec": float(entry.get("duration") or 0.0),
                    "view_count": int(entry.get("view_count") or 0),
                    "upload_date": _parse_upload_date(entry.get("upload_date")),
                }
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{tab}: {exc}")

    videos = list(seen.values())
    total_views = sum(v["view_count"] for v in videos)
    return {
        "channel_url": base_url,
        "subscriber_count": sub_count,
        "video_count": len(videos),
        "total_views": total_views,
        "videos": videos,
        "errors": errors,
    }


def record_and_compute_video_series(
    con: sqlite3.Connection,
    *,
    video_key: str,
    url: str,
    channel_id: str = "",
    notion_page_id: str = "",
    title: str = "",
    upload_date: str = "",
    duration_sec: float = 0.0,
    view_count: int = 0,
    like_count: int = 0,
    comment_count: int = 0,
    today_iso: str | None = None,
) -> dict[str, Any]:
    now = dt.datetime.now()
    snap_date = today_iso or now.strftime("%Y-%m-%d")
    scanned_at = now.isoformat(timespec="seconds")

    # Preserve non-zero upload_date / likes / comments if flat scan omitted them
    prev_meta = con.execute(
        """
        SELECT upload_date, like_count, comment_count, title
        FROM video_daily_views
        WHERE video_key = ?
        ORDER BY snapshot_date DESC LIMIT 1
        """,
        (video_key,),
    ).fetchone()
    if prev_meta:
        upload_date = upload_date or prev_meta["upload_date"] or ""
        if like_count == 0 and prev_meta["like_count"]:
            like_count = int(prev_meta["like_count"])
        if comment_count == 0 and prev_meta["comment_count"]:
            comment_count = int(prev_meta["comment_count"])
        title = title or prev_meta["title"] or ""

    con.execute(
        """
        INSERT INTO video_daily_views
        (video_key, snapshot_date, scanned_at, channel_id, notion_page_id, title, url,
         upload_date, duration_sec, view_count, like_count, comment_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(video_key, snapshot_date) DO UPDATE SET
            scanned_at = excluded.scanned_at,
            channel_id = CASE WHEN excluded.channel_id != '' THEN excluded.channel_id ELSE video_daily_views.channel_id END,
            notion_page_id = CASE WHEN excluded.notion_page_id != '' THEN excluded.notion_page_id ELSE video_daily_views.notion_page_id END,
            title = CASE WHEN excluded.title != '' THEN excluded.title ELSE video_daily_views.title END,
            url = excluded.url,
            upload_date = CASE WHEN excluded.upload_date != '' THEN excluded.upload_date ELSE video_daily_views.upload_date END,
            duration_sec = CASE WHEN excluded.duration_sec > 0 THEN excluded.duration_sec ELSE video_daily_views.duration_sec END,
            view_count = excluded.view_count,
            like_count = excluded.like_count,
            comment_count = excluded.comment_count
        """,
        (
            video_key,
            snap_date,
            scanned_at,
            channel_id,
            notion_page_id,
            title,
            url,
            upload_date,
            duration_sec,
            view_count,
            like_count,
            comment_count,
        ),
    )
    con.commit()

    rows = [
        dict(r)
        for r in con.execute(
            """
            SELECT snapshot_date, view_count, like_count, comment_count, upload_date
            FROM video_daily_views
            WHERE video_key = ?
            ORDER BY snapshot_date ASC
            """,
            (video_key,),
        ).fetchall()
    ]

    prior_rows = [r for r in rows if r["snapshot_date"] < snap_date]
    delta_24h = (view_count - int(prior_rows[-1]["view_count"])) if prior_rows else 0

    # First 24h benchmark: earliest snapshot (within first 2 days if upload_date known, else first snapshot)
    views_24h_first = int(rows[0]["view_count"]) if rows else view_count

    # 7-day benchmark: snapshot closest to upload_date + 7d (or 7th day of tracking, or current if <=7d)
    views_7d: int | None = None
    eff_upload = upload_date or (rows[0]["snapshot_date"] if rows else snap_date)
    try:
        up_dt = dt.date.fromisoformat(eff_upload[:10])
        target_7d = (up_dt + dt.timedelta(days=7)).isoformat()
        le_7d = [r for r in rows if r["snapshot_date"] <= target_7d]
        if le_7d:
            views_7d = int(le_7d[-1]["view_count"])
        else:
            views_7d = int(rows[0]["view_count"])
    except ValueError:
        views_7d = view_count

    # Build compact 7-day daily history string (newest first)
    hist_parts: list[str] = []
    tail = rows[-7:]
    for idx in range(len(tail) - 1, -1, -1):
        cur_r = tail[idx]
        d_short = f"{cur_r['snapshot_date'][8:10]}/{cur_r['snapshot_date'][5:7]}"
        v_cur = int(cur_r["view_count"])
        if idx > 0:
            diff = v_cur - int(tail[idx - 1]["view_count"])
            sign = f"+{_fmt_int(diff)}" if diff >= 0 else f"-{_fmt_int(abs(diff))}"
            hist_parts.append(f"{d_short}: {_fmt_int(v_cur)} ({sign})")
        else:
            # Check if there is an older row right before tail[0]
            full_idx = rows.index(cur_r)
            if full_idx > 0:
                diff = v_cur - int(rows[full_idx - 1]["view_count"])
                sign = f"+{_fmt_int(diff)}" if diff >= 0 else f"-{_fmt_int(abs(diff))}"
                hist_parts.append(f"{d_short}: {_fmt_int(v_cur)} ({sign})")
            else:
                hist_parts.append(f"{d_short}: {_fmt_int(v_cur)}")

    return {
        "video_key": video_key,
        "url": url,
        "channel_id": channel_id,
        "notion_page_id": notion_page_id,
        "title": title,
        "upload_date": upload_date,
        "snapshot_date": snap_date,
        "scanned_at": scanned_at,
        "current_views": view_count,
        "delta_24h": delta_24h,
        "views_24h_first": views_24h_first,
        "views_7d": views_7d,
        "like_count": like_count,
        "comment_count": comment_count,
        "daily_history_str": " | ".join(hist_parts),
    }


def record_and_compute_channel_series(
    con: sqlite3.Connection,
    *,
    channel_id: str,
    channel_url: str,
    video_count: int,
    total_views: int,
    subscriber_count: int = 0,
    today_iso: str | None = None,
) -> dict[str, Any]:
    now = dt.datetime.now()
    snap_date = today_iso or now.strftime("%Y-%m-%d")
    scanned_at = now.isoformat(timespec="seconds")

    con.execute(
        """
        INSERT INTO channel_daily_views
        (channel_id, snapshot_date, scanned_at, channel_url, video_count, total_views, subscriber_count)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_id, snapshot_date) DO UPDATE SET
            scanned_at = excluded.scanned_at,
            channel_url = excluded.channel_url,
            video_count = excluded.video_count,
            total_views = excluded.total_views,
            subscriber_count = CASE WHEN excluded.subscriber_count > 0 THEN excluded.subscriber_count ELSE channel_daily_views.subscriber_count END
        """,
        (channel_id, snap_date, scanned_at, channel_url, video_count, total_views, subscriber_count),
    )
    con.commit()

    prior = con.execute(
        """
        SELECT total_views FROM channel_daily_views
        WHERE channel_id = ? AND snapshot_date < ?
        ORDER BY snapshot_date DESC LIMIT 1
        """,
        (channel_id, snap_date),
    ).fetchone()
    delta_24h = (total_views - int(prior["total_views"])) if prior else 0

    return {
        "channel_id": channel_id,
        "channel_url": channel_url,
        "snapshot_date": snap_date,
        "scanned_at": scanned_at,
        "video_count": video_count,
        "total_views": total_views,
        "delta_24h": delta_24h,
        "subscriber_count": subscriber_count,
    }


def run_batch_scan(targets_data: dict[str, Any], enrich_video_details: bool = True) -> dict[str, Any]:
    """
    `targets_data` format:
    {
      "channels": [{"channel_id": "hokai_keizai_jp", "notion_page_id": "...", "channel_url": "https://www.youtube.com/@HokaiKozoJP"}],
      "videos": [{"notion_page_id": "...", "channel_id": "...", "url": "https://www.youtube.com/watch?v=..."}]
    }
    """
    con = get_db()
    ensure_analytics_schema(con)
    channel_results: list[dict[str, Any]] = []
    video_results_by_key: dict[str, dict[str, Any]] = {}
    analytics_sync_summary: list[dict[str, Any]] = []
    errors: list[str] = []

    # 0. Auto-pull Read-Only YouTube Analytics / Reporting API for any channel with an OAuth token
    for auth_cid in list_authorized_channels():
        try:
            a_res = sync_channel_analytics_api(auth_cid, con=con)
            analytics_sync_summary.append(a_res)
            for e in a_res.get("errors") or []:
                errors.append(f"[analytics:{auth_cid}] {e}")
        except Exception as exc:  # noqa: BLE001
            errors.append(f"[analytics:{auth_cid}] {exc}")

    analytics_map = get_stored_analytics_map(con)

    known_video_keys = {
        extract_video_key(v.get("url") or ""): v
        for v in (targets_data.get("videos") or [])
        if (v.get("url") or "").strip()
    }
    unlinked_channel_videos: list[dict[str, Any]] = []

    # 1. Scan channels
    for ch in targets_data.get("channels") or []:
        cid = (ch.get("channel_id") or "").strip()
        c_url = (ch.get("channel_url") or "").strip()
        if not cid or not c_url:
            continue
        ch_scan = fetch_channel_public_videos(c_url)
        if ch_scan.get("errors"):
            for e in ch_scan["errors"]:
                errors.append(f"[{cid}] {e}")
        ch_series = record_and_compute_channel_series(
            con,
            channel_id=cid,
            channel_url=ch_scan["channel_url"],
            video_count=ch_scan["video_count"],
            total_views=ch_scan["total_views"],
            subscriber_count=ch_scan["subscriber_count"],
        )
        ch_series["notion_page_id"] = ch.get("notion_page_id") or ""
        channel_results.append(ch_series)

        for cv in ch_scan.get("videos") or []:
            vkey = cv["video_key"]
            linked = known_video_keys.get(vkey)
            if linked:
                # Will be enriched or recorded below
                v_meta = cv
                if enrich_video_details:
                    try:
                        v_meta = fetch_single_video_metrics(cv["url"])
                    except Exception:
                        pass
                video_results_by_key[vkey] = record_and_compute_video_series(
                    con,
                    video_key=vkey,
                    url=v_meta["url"],
                    channel_id=cid,
                    notion_page_id=linked.get("notion_page_id") or "",
                    title=v_meta.get("title") or "",
                    upload_date=v_meta.get("upload_date") or "",
                    duration_sec=float(v_meta.get("duration_sec") or 0.0),
                    view_count=int(v_meta.get("view_count") or 0),
                    like_count=int(v_meta.get("like_count") or 0),
                    comment_count=int(v_meta.get("comment_count") or 0),
                )
            else:
                # Newly uploaded public video on channel not yet linked in Notion!
                v_meta = cv
                if enrich_video_details and len(ch_scan.get("videos") or []) <= 20:
                    try:
                        v_meta = fetch_single_video_metrics(cv["url"])
                    except Exception:
                        pass
                series = record_and_compute_video_series(
                    con,
                    video_key=vkey,
                    url=v_meta["url"],
                    channel_id=cid,
                    title=v_meta.get("title") or "",
                    upload_date=v_meta.get("upload_date") or "",
                    duration_sec=float(v_meta.get("duration_sec") or 0.0),
                    view_count=int(v_meta.get("view_count") or 0),
                    like_count=int(v_meta.get("like_count") or 0),
                    comment_count=int(v_meta.get("comment_count") or 0),
                )
                series["format_guess"] = cv.get("format_guess") or "Long 16:9"
                unlinked_channel_videos.append(series)

    # 2. Scan explicitly linked videos not yet covered by channel scan
    for v in targets_data.get("videos") or []:
        raw_url = (v.get("url") or "").strip()
        if not raw_url:
            continue
        vkey = extract_video_key(raw_url)
        if vkey in video_results_by_key:
            continue
        try:
            v_meta = fetch_single_video_metrics(raw_url)
            actual_key = v_meta["video_key"]
            video_results_by_key[actual_key] = record_and_compute_video_series(
                con,
                video_key=actual_key,
                url=v_meta["url"],
                channel_id=v.get("channel_id") or "",
                notion_page_id=v.get("notion_page_id") or "",
                title=v_meta.get("title") or "",
                upload_date=v_meta.get("upload_date") or "",
                duration_sec=float(v_meta.get("duration_sec") or 0.0),
                view_count=int(v_meta.get("view_count") or 0),
                like_count=int(v_meta.get("like_count") or 0),
                comment_count=int(v_meta.get("comment_count") or 0),
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"[{raw_url}] {exc}")

    # 3. Merge owner-only analytics (Impressions, CTR %, AVD s, Avg View %) where available
    for item in [*video_results_by_key.values(), *unlinked_channel_videos]:
        a_row = analytics_map.get(item["video_key"])
        item["impressions"] = a_row["impressions"] if a_row else None
        item["ctr_pct"] = a_row["ctr_pct"] if a_row else None
        item["avd_sec"] = a_row["avd_sec"] if a_row else None
        item["avg_view_pct"] = a_row["avg_view_pct"] if a_row else None
        item["analytics_source"] = a_row["source"] if a_row else None

    con.close()
    return {
        "scanned_at": dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "analytics_oauth_sync": analytics_sync_summary,
        "channels": channel_results,
        "videos": list(video_results_by_key.values()),
        "unlinked_channel_videos": unlinked_channel_videos,
        "errors": errors,
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Daily Multi-Channel & Video View Tracker for Notion")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_ch = sub.add_parser("scan-channel", help="Scan a YouTube channel URL or @handle")
    p_ch.add_argument("--channel-id", required=True)
    p_ch.add_argument("--url", required=True, help="Channel URL or @handle")
    p_ch.add_argument("--json", action="store_true")

    p_vid = sub.add_parser("scan-video", help="Scan one or more published video URLs")
    p_vid.add_argument("--channel-id", default="")
    p_vid.add_argument("--urls", nargs="+", required=True)
    p_vid.add_argument("--json", action="store_true")

    p_batch = sub.add_parser("scan-batch", help="Scan batch JSON of Notion channels & published videos")
    p_batch.add_argument("--input", required=True, help="Path to targets JSON file")
    p_batch.add_argument("--out", default="", help="Optional output JSON report path")

    p_hist = sub.add_parser("history", help="Show stored view history from view_metrics.db")
    p_hist.add_argument("--channel-id", default="")
    p_hist.add_argument("--json", action="store_true")
    return p


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    if args.cmd == "scan-channel":
        res = run_batch_scan(
            {"channels": [{"channel_id": args.channel_id, "channel_url": args.url}], "videos": []}
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            for ch in res["channels"]:
                console.print(
                    f"[bold cyan]{ch['channel_id']}[/bold cyan] ({ch['channel_url']}): "
                    f"videos={ch['video_count']} | total_views={_fmt_int(ch['total_views'])} "
                    f"(24h: +{_fmt_int(ch['delta_24h'])})"
                )
            for uv in res["unlinked_channel_videos"]:
                console.print(f"  • {uv['title']} -> {_fmt_int(uv['current_views'])} views | {uv['url']}")
        return 0

    if args.cmd == "scan-video":
        res = run_batch_scan(
            {
                "channels": [],
                "videos": [{"channel_id": args.channel_id, "url": u} for u in args.urls],
            }
        )
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            tbl = Table(title="Published Video View Scan")
            for c in ("Title", "Views", "+24h", "7d", "Likes", "History", "URL"):
                tbl.add_column(c)
            for v in res["videos"]:
                tbl.add_row(
                    v["title"][:45],
                    _fmt_int(v["current_views"]),
                    f"+{_fmt_int(v['delta_24h'])}",
                    _fmt_int(v["views_7d"]),
                    _fmt_int(v["like_count"]),
                    v["daily_history_str"],
                    v["url"],
                )
            console.print(tbl)
        return 0

    if args.cmd == "scan-batch":
        inp = json.loads(Path(args.input).read_text(encoding="utf-8"))
        res = run_batch_scan(inp)
        out_txt = json.dumps(res, ensure_ascii=False, indent=2)
        if args.out:
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(out_txt + "\n", encoding="utf-8")
            console.print(f"[green]✓ Saved view scan report -> {out_p}[/green]")
        else:
            print(out_txt)
        return 0

    if args.cmd == "history":
        con = get_db()
        q = "SELECT * FROM video_daily_views"
        params: tuple[Any, ...] = ()
        if args.channel_id:
            q += " WHERE channel_id = ?"
            params = (args.channel_id,)
        q += " ORDER BY snapshot_date DESC, view_count DESC LIMIT 50"
        rows = [dict(r) for r in con.execute(q, params).fetchall()]
        con.close()
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            tbl = Table(title="Stored Daily View Snapshots (data/view_metrics.db)")
            for c in ("Date", "Channel", "Video Key", "Views", "Likes", "Title"):
                tbl.add_column(c)
            for r in rows:
                tbl.add_row(
                    r["snapshot_date"],
                    r["channel_id"],
                    r["video_key"],
                    _fmt_int(r["view_count"]),
                    _fmt_int(r["like_count"]),
                    (r["title"] or "")[:50],
                )
            console.print(tbl)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
