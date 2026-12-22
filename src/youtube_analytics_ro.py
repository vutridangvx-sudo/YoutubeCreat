#!/usr/bin/env python3
"""
Lightweight Read-Only YouTube Analytics & Studio CSV Module (`youtube_analytics_ro.py`)

Provides deep owner-only YouTube metrics (`Impressions`, `CTR %`, `AVD (s)`, `Avg View %`)
for `D:\\social-video-pipeline` and Notion Video Studio Control Center with ZERO heavy SDKs
(uses Python stdlib + `httpx` only) and ZERO upload/write risk:

1. Per-channel isolated Read-Only OAuth2 (`oauth-login`):
   - Scopes strictly restricted to:
     * `https://www.googleapis.com/auth/yt-analytics.readonly`
     * `https://www.googleapis.com/auth/youtube.readonly`
   - Tokens stored per channel in `data/oauth_tokens/<channel_id>.json` (gitignored).
2. Official API Sync (`sync-api`):
   - Queries YouTube Analytics API v2 (`youtubeanalytics.googleapis.com/v2/reports`) for
     `averageViewDuration` (seconds), `averageViewPercentage` (%), `estimatedMinutesWatched`,
     `views`, `likes`, `comments`, `shares`, `subscribersGained`.
   - Manages & pulls YouTube Reporting API (`youtubereporting.googleapis.com/v1/jobs`,
     `channel_reach_basic_a1`) daily bulk CSVs for organic Thumbnail `Impressions` & `CTR (%)`.
3. Zero-OAuth Instant Fallback (`import-csv`):
   - Parses YouTube Studio exported `Table data.csv` or `.zip` (supports EN / VI / JA / PL headers)
     directly into `data/view_metrics.db` (`video_studio_analytics` table).
"""

from __future__ import annotations

import argparse
import base64
import csv
import datetime as dt
import hashlib
import io
import json
import secrets
import sqlite3
import sys
import time
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import httpx
from rich.console import Console
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
ROOT_DIR = SRC_DIR.parent
DEFAULT_DB_PATH = ROOT_DIR / "data" / "view_metrics.db"
TOKENS_DIR = ROOT_DIR / "data" / "oauth_tokens"
DEFAULT_CLIENT_SECRETS = ROOT_DIR / "config" / "youtube_oauth_client_secret.json"

READONLY_SCOPES = (
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
)

YT_ANALYTICS_REPORTS_URL = "https://youtubeanalytics.googleapis.com/v2/reports"
YT_REPORTING_JOBS_URL = "https://youtubereporting.googleapis.com/v1/jobs"
YT_CHANNELS_MINE_URL = "https://www.googleapis.com/youtube/v3/channels"
GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

console = Console()


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def ensure_analytics_schema(con: sqlite3.Connection) -> None:
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS video_studio_analytics (
            video_key TEXT PRIMARY KEY,
            channel_id TEXT DEFAULT '',
            title TEXT DEFAULT '',
            impressions INTEGER,
            ctr_pct REAL,
            avd_sec REAL,
            avg_view_pct REAL,
            watch_minutes REAL,
            subs_gained INTEGER,
            source TEXT DEFAULT 'api',
            updated_at TEXT NOT NULL
        )
        """
    )
    con.commit()


def get_db(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_path), timeout=30.0)
    con.row_factory = sqlite3.Row
    ensure_analytics_schema(con)
    return con


def upsert_video_analytics(
    con: sqlite3.Connection,
    *,
    video_key: str,
    channel_id: str = "",
    title: str = "",
    impressions: int | None = None,
    ctr_pct: float | None = None,
    avd_sec: float | None = None,
    avg_view_pct: float | None = None,
    watch_minutes: float | None = None,
    subs_gained: int | None = None,
    source: str = "api",
) -> None:
    ensure_analytics_schema(con)
    now_iso = dt.datetime.now().isoformat(timespec="seconds")
    con.execute(
        """
        INSERT INTO video_studio_analytics
        (video_key, channel_id, title, impressions, ctr_pct, avd_sec, avg_view_pct, watch_minutes, subs_gained, source, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(video_key) DO UPDATE SET
            channel_id = CASE WHEN excluded.channel_id != '' THEN excluded.channel_id ELSE video_studio_analytics.channel_id END,
            title = CASE WHEN excluded.title != '' THEN excluded.title ELSE video_studio_analytics.title END,
            impressions = COALESCE(excluded.impressions, video_studio_analytics.impressions),
            ctr_pct = COALESCE(excluded.ctr_pct, video_studio_analytics.ctr_pct),
            avd_sec = COALESCE(excluded.avd_sec, video_studio_analytics.avd_sec),
            avg_view_pct = COALESCE(excluded.avg_view_pct, video_studio_analytics.avg_view_pct),
            watch_minutes = COALESCE(excluded.watch_minutes, video_studio_analytics.watch_minutes),
            subs_gained = COALESCE(excluded.subs_gained, video_studio_analytics.subs_gained),
            source = excluded.source,
            updated_at = excluded.updated_at
        """,
        (
            video_key,
            channel_id,
            title,
            impressions,
            round(ctr_pct, 2) if ctr_pct is not None else None,
            round(avd_sec, 1) if avd_sec is not None else None,
            round(avg_view_pct, 2) if avg_view_pct is not None else None,
            round(watch_minutes, 2) if watch_minutes is not None else None,
            subs_gained,
            source,
            now_iso,
        ),
    )


def get_stored_analytics_map(con: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    ensure_analytics_schema(con)
    rows = con.execute("SELECT * FROM video_studio_analytics").fetchall()
    return {r["video_key"]: dict(r) for r in rows}


# ---------------------------------------------------------------------------
# OAuth2 PKCE Desktop Loopback (Read-Only Scopes Only)
# ---------------------------------------------------------------------------


def _load_client_config(secrets_path: Path) -> dict[str, Any]:
    if not secrets_path.is_file():
        raise FileNotFoundError(
            f"Missing Google OAuth Desktop client JSON at: {secrets_path}\n"
            "Tạo trên Google Cloud Console -> APIs & Services -> Enable 'YouTube Analytics API', "
            "'YouTube Reporting API', 'YouTube Data API v3' -> Credentials -> OAuth Client ID (Desktop app) "
            f"rồi lưu về {DEFAULT_CLIENT_SECRETS}."
        )
    raw = json.loads(secrets_path.read_text(encoding="utf-8"))
    cfg = raw.get("installed") or raw.get("web")
    if not cfg or not cfg.get("client_id") or not cfg.get("client_secret"):
        raise ValueError(f"Invalid OAuth client secrets file: {secrets_path}")
    return cfg


def token_path_for_channel(channel_id: str) -> Path:
    TOKENS_DIR.mkdir(parents=True, exist_ok=True)
    return TOKENS_DIR / f"{channel_id}.json"


def list_authorized_channels() -> list[str]:
    if not TOKENS_DIR.is_dir():
        return []
    return sorted(p.stem for p in TOKENS_DIR.glob("*.json") if p.is_file())


def run_oauth_login(channel_id: str, client_secrets_path: Path = DEFAULT_CLIENT_SECRETS, port: int = 8765) -> dict[str, Any]:
    client = _load_client_config(client_secrets_path)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    state_expected = secrets.token_urlsafe(24)
    redirect_uri = f"http://127.0.0.1:{port}/callback"

    captured: dict[str, str] = {}

    class _CallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            if parsed.path != "/callback" or qs.get("state") != [state_expected]:
                self.send_error(404)
                return
            if "error" in qs:
                captured["error"] = qs["error"][0]
            if "code" in qs:
                captured["code"] = qs["code"][0]
            if "state" in qs:
                captured["state"] = qs["state"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            msg = "Đã nhận phản hồi Google. Pipeline đang kiểm tra mã kênh. Bạn có thể đóng tab này."
            if "error" in captured:
                msg = "Google chưa cấp quyền."
            self.wfile.write(f"<html><body style='font-family:sans-serif;padding:2rem'><h2>{msg}</h2></body></html>".encode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    auth_params = {
        "client_id": client["client_id"],
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(READONLY_SCOPES),
        "access_type": "offline",
        "prompt": "consent select_account",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state_expected,
    }
    auth_url = f"{GOOGLE_AUTH_URL}?{urlencode(auth_params)}"

    server = HTTPServer(("127.0.0.1", port), _CallbackHandler)
    with server:
        console.print(f"Mở trình duyệt đăng nhập Read-Only cho kênh '{channel_id}'")
        webbrowser.open(auth_url)
        deadline = time.monotonic() + 300
        while not captured and time.monotonic() < deadline:
            server.timeout = max(0.1, deadline - time.monotonic())
            server.handle_request()

    if "error" in captured:
        raise RuntimeError(f"OAuth denied: {captured['error']}")
    if captured.get("state") != state_expected or not captured.get("code"):
        raise RuntimeError("Did not receive valid OAuth authorization code within timeout.")

    with httpx.Client(timeout=25.0) as http:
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

    now_ts = int(time.time())
    payload: dict[str, Any] = {
        "channel_id": channel_id,
        "client_id": client["client_id"],
        "client_secret": client["client_secret"],
        "token_uri": client.get("token_uri") or GOOGLE_TOKEN_URL,
        "access_token": tok["access_token"],
        "refresh_token": tok.get("refresh_token") or "",
        "scopes": tok.get("scope", " ".join(READONLY_SCOPES)).split(),
        "expires_at": now_ts + int(tok.get("expires_in", 3500)),
        "authorized_at": dt.datetime.now().isoformat(timespec="seconds"),
    }

    # Verify which YouTube channel was authenticated
    with httpx.Client(timeout=20.0) as http:
        ch_resp = http.get(
            YT_CHANNELS_MINE_URL,
            params={"part": "snippet,statistics", "mine": "true"},
            headers={"Authorization": f"Bearer {payload['access_token']}"},
        )
        if ch_resp.status_code == 200:
            items = ch_resp.json().get("items") or []
            if items:
                payload["youtube_channel_id"] = items[0].get("id") or ""
                payload["youtube_channel_title"] = (items[0].get("snippet") or {}).get("title") or ""
                payload["youtube_custom_url"] = (items[0].get("snippet") or {}).get("customUrl") or ""

    cfg = ROOT_DIR / "config" / "channels" / f"{channel_id}.json"
    if cfg.is_file():
        expected = json.loads(cfg.read_text(encoding="utf-8-sig")).get("growth_review", {}).get("youtube_id")
        if expected and payload.get("youtube_channel_id") != expected:
            actual = payload.get("youtube_channel_title") or f"HTTP {ch_resp.status_code}"
            raise RuntimeError(f"Kênh trả về {actual} không khớp {expected}. Không lưu kết nối.")
    out_p = token_path_for_channel(channel_id)
    out_p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def get_valid_access_token(channel_id: str) -> str:
    tp = token_path_for_channel(channel_id)
    if not tp.is_file():
        raise FileNotFoundError(f"No OAuth token found for channel '{channel_id}' at {tp}")
    data = json.loads(tp.read_text(encoding="utf-8"))
    now_ts = int(time.time())
    if data.get("access_token") and int(data.get("expires_at") or 0) > now_ts + 90:
        return str(data["access_token"])

    if not data.get("refresh_token"):
        raise RuntimeError(f"Token for '{channel_id}' expired and has no refresh_token; re-run oauth-login.")

    with httpx.Client(timeout=25.0) as http:
        resp = http.post(
            data.get("token_uri") or GOOGLE_TOKEN_URL,
            data={
                "client_id": data["client_id"],
                "client_secret": data["client_secret"],
                "refresh_token": data["refresh_token"],
                "grant_type": "refresh_token",
            },
        )
        resp.raise_for_status()
        refreshed = resp.json()

    data["access_token"] = refreshed["access_token"]
    data["expires_at"] = now_ts + int(refreshed.get("expires_in", 3500))
    tp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return str(data["access_token"])


# ---------------------------------------------------------------------------
# YouTube Analytics API v2 + YouTube Reporting API (Read-Only)
# ---------------------------------------------------------------------------


def sync_channel_analytics_api(
    channel_id: str,
    days_back: int = 90,
    con: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    owns_con = con is None
    if con is None:
        con = get_db()
    try:
        return _sync_channel_analytics_api_with_con(channel_id, days_back, con)
    finally:
        if owns_con:
            con.close()


def _sync_channel_analytics_api_with_con(
    channel_id: str,
    days_back: int,
    con: sqlite3.Connection,
) -> dict[str, Any]:
    token = get_valid_access_token(channel_id)
    headers = {"Authorization": f"Bearer {token}"}
    end_date = dt.date.today().isoformat()
    start_date = (dt.date.today() - dt.timedelta(days=max(7, days_back))).isoformat()

    updated_videos = 0
    reach_rows_merged = 0
    reach_job_status = "none"
    errors: list[str] = []

    with httpx.Client(timeout=30.0, follow_redirects=True) as http:
        # 1. Core Watch-Time & Retention Metrics via YouTube Analytics API v2
        params = {
            "ids": "channel==MINE",
            "startDate": start_date,
            "endDate": end_date,
            "dimensions": "video",
            "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments,shares,subscribersGained",
            "maxResults": "200",
            "sort": "-views",
        }
        resp = http.get(YT_ANALYTICS_REPORTS_URL, params=params, headers=headers)
        if resp.status_code != 200:
            errors.append(f"Analytics v2 HTTP {resp.status_code}: {resp.text[:240]}")
        else:
            body = resp.json()
            col_names = [h["name"] for h in (body.get("columnHeaders") or [])]
            for row in body.get("rows") or []:
                rec = dict(zip(col_names, row))
                vid = str(rec.get("video") or "").strip()
                if not vid:
                    continue
                upsert_video_analytics(
                    con,
                    video_key=f"yt:{vid}",
                    channel_id=channel_id,
                    avd_sec=float(rec.get("averageViewDuration") or 0.0),
                    avg_view_pct=float(rec.get("averageViewPercentage") or 0.0),
                    watch_minutes=float(rec.get("estimatedMinutesWatched") or 0.0),
                    subs_gained=int(rec.get("subscribersGained") or 0),
                    source="yt_analytics_v2",
                )
                updated_videos += 1

        # 2. Thumbnail Impressions & CTR via YouTube Reporting API (`channel_reach_basic_a1`)
        jobs_resp = http.get(YT_REPORTING_JOBS_URL, headers=headers)
        if jobs_resp.status_code == 200:
            jobs = jobs_resp.json().get("jobs") or []
            reach_job = next((j for j in jobs if j.get("reportTypeId") == "channel_reach_basic_a1"), None)
            if not reach_job:
                create_resp = http.post(
                    YT_REPORTING_JOBS_URL,
                    headers=headers,
                    json={"reportTypeId": "channel_reach_basic_a1", "name": f"svp_reach_{channel_id}"},
                )
                if create_resp.status_code == 200:
                    reach_job = create_resp.json()
                    reach_job_status = "created_waiting_first_24h_csv"
                else:
                    reach_job_status = f"create_failed_{create_resp.status_code}"
            else:
                job_id = reach_job["id"]
                rep_resp = http.get(f"{YT_REPORTING_JOBS_URL}/{job_id}/reports", headers=headers)
                if rep_resp.status_code == 200:
                    reports = sorted(
                        rep_resp.json().get("reports") or [],
                        key=lambda r: r.get("endTime") or "",
                        reverse=True,
                    )
                    if not reports:
                        reach_job_status = "scheduled_waiting_first_csv"
                    else:
                        reach_job_status = "ready"
                        # Aggregate up to latest 14 daily reach CSVs
                        agg_imp: dict[str, int] = {}
                        agg_weighted_clicks: dict[str, float] = {}
                        for rep in reports[:14]:
                            dl_url = rep.get("downloadUrl")
                            if not dl_url:
                                continue
                            csv_resp = http.get(dl_url, headers=headers)
                            if csv_resp.status_code != 200:
                                continue
                            reader = csv.DictReader(io.StringIO(csv_resp.text))
                            for r in reader:
                                vid = (r.get("video_id") or "").strip()
                                if not vid:
                                    continue
                                imp = int(float(r.get("video_thumbnail_impressions") or 0))
                                ctr_ratio = float(r.get("video_thumbnail_impressions_ctr") or 0.0)
                                agg_imp[vid] = agg_imp.get(vid, 0) + imp
                                agg_weighted_clicks[vid] = agg_weighted_clicks.get(vid, 0.0) + (imp * ctr_ratio)
                        for vid, total_imp in agg_imp.items():
                            ctr_pct = ((agg_weighted_clicks[vid] / total_imp) * 100.0) if total_imp > 0 else 0.0
                            upsert_video_analytics(
                                con,
                                video_key=f"yt:{vid}",
                                channel_id=channel_id,
                                impressions=total_imp,
                                ctr_pct=ctr_pct,
                                source="yt_reporting_api",
                            )
                            reach_rows_merged += 1
        else:
            reach_job_status = f"reporting_api_http_{jobs_resp.status_code}"

    con.commit()

    return {
        "channel_id": channel_id,
        "window": f"{start_date}..{end_date}",
        "analytics_videos_updated": updated_videos,
        "reach_job_status": reach_job_status,
        "reach_videos_updated": reach_rows_merged,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# Instant YouTube Studio CSV / ZIP Importer (EN / VI / JA / PL)
# ---------------------------------------------------------------------------

_COL_ALIASES: dict[str, tuple[str, ...]] = {
    "video_id": ("content", "video", "nội dung", "コンテンツ", "treść", "id video"),
    "title": ("video title", "tiêu đề video", "動画のタイトル", "tytuł filmu"),
    "impressions": (
        "impressions",
        "số lần hiển thị",
        "インプレッション数",
        "wyświetlenia",
        "liczba wyświetleń miniatur",
    ),
    "ctr_pct": (
        "impressions click-through rate (%)",
        "tỷ lệ nhấp của số lần hiển thị (%)",
        "インプレッションのクリック率 (%)",
        "współczynnik klikalności wyświetleń (%)",
        "ctr (%)",
    ),
    "avd": (
        "average view duration",
        "thời lượng xem trung bình",
        "平均視聴時間",
        "średni czas oglądania",
    ),
    "avg_pct": (
        "average percentage viewed (%)",
        "tỷ lệ phần trăm xem trung bình (%)",
        "平均視聴率 (%)",
        "średni procent obejrzenia (%)",
    ),
    "watch_hours": (
        "watch time (hours)",
        "thời gian xem (giờ)",
        "総再生時間（単位: 時間）",
        "czas oglądania (godziny)",
    ),
    "subs": ("subscribers", "người đăng ký", "チャンネル登録者", "subskrybenci"),
}


def _parse_duration_to_sec(raw: str) -> float | None:
    s = (raw or "").strip()
    if not s or s == "-":
        return None
    if ":" in s:
        parts = [float(p) for p in s.split(":")]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
    try:
        return float(s.replace(",", "."))
    except ValueError:
        return None


def _parse_float(raw: str | None) -> float | None:
    s = (raw or "").strip().rstrip("%").strip()
    if not s or s in ("-", "—"):
        return None
    # Handle comma decimal in VI/PL (e.g. "6,42") vs thousand separator
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return float(s)
    except ValueError:
        return None


def _resolve_col(headers: list[str], key: str) -> str | None:
    norm_map = {h.strip().lower().lstrip("\ufeff"): h for h in headers if h}
    for alias in _COL_ALIASES[key]:
        if alias in norm_map:
            return norm_map[alias]
    return None


def import_youtube_studio_export(file_path: Path, channel_id: str = "") -> dict[str, Any]:
    if not file_path.is_file():
        raise FileNotFoundError(f"File not found: {file_path}")

    csv_text = ""
    if file_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(file_path, "r") as zf:
            cand = next(
                (n for n in zf.namelist() if "table data" in n.lower() or "dữ liệu bảng" in n.lower() or n.lower().endswith(".csv")),
                None,
            )
            if not cand:
                raise ValueError(f"No CSV found inside ZIP: {file_path}")
            csv_text = zf.read(cand).decode("utf-8-sig", errors="replace")
    else:
        csv_text = file_path.read_text(encoding="utf-8-sig", errors="replace")

    reader = csv.DictReader(io.StringIO(csv_text))
    headers = list(reader.fieldnames or [])
    c_vid = _resolve_col(headers, "video_id")
    if not c_vid:
        raise ValueError(f"Cannot locate Video ID ('Content'/'Video') column in headers: {headers}")

    c_title = _resolve_col(headers, "title")
    c_imp = _resolve_col(headers, "impressions")
    c_ctr = _resolve_col(headers, "ctr_pct")
    c_avd = _resolve_col(headers, "avd")
    c_pct = _resolve_col(headers, "avg_pct")
    c_wh = _resolve_col(headers, "watch_hours")
    c_subs = _resolve_col(headers, "subs")

    con = get_db()
    try:
        return _import_studio_rows(con, reader, file_path, channel_id, c_vid, c_title, c_imp, c_ctr, c_avd, c_pct, c_wh, c_subs)
    finally:
        con.close()


def _import_studio_rows(
    con: sqlite3.Connection,
    reader: Any,
    file_path: Path,
    channel_id: str,
    c_vid: str | None,
    c_title: str | None,
    c_imp: str | None,
    c_ctr: str | None,
    c_avd: str | None,
    c_pct: str | None,
    c_wh: str | None,
    c_subs: str | None,
) -> dict[str, Any]:
    imported = 0
    items: list[dict[str, Any]] = []

    for row in reader:
        vid = (row.get(c_vid) or "").strip()
        if not vid or vid.lower() in ("total", "tổng", "合計", "suma"):
            continue
        if len(vid) != 11:
            continue
        imp_f = _parse_float(row.get(c_imp)) if c_imp else None
        imp = int(round(imp_f)) if imp_f is not None else None
        ctr = _parse_float(row.get(c_ctr)) if c_ctr else None
        avd = _parse_duration_to_sec(row.get(c_avd) or "") if c_avd else None
        avg_pct = _parse_float(row.get(c_pct)) if c_pct else None
        wh = _parse_float(row.get(c_wh)) if c_wh else None
        watch_min = (wh * 60.0) if wh is not None else None
        subs_f = _parse_float(row.get(c_subs)) if c_subs else None
        subs = int(round(subs_f)) if subs_f is not None else None
        title = (row.get(c_title) or "").strip() if c_title else ""

        vkey = f"yt:{vid}"
        upsert_video_analytics(
            con,
            video_key=vkey,
            channel_id=channel_id,
            title=title,
            impressions=imp,
            ctr_pct=ctr,
            avd_sec=avd,
            avg_view_pct=avg_pct,
            watch_minutes=watch_min,
            subs_gained=subs,
            source="studio_csv",
        )
        imported += 1
        items.append(
            {
                "video_key": vkey,
                "title": title,
                "impressions": imp,
                "ctr_pct": ctr,
                "avd_sec": avd,
                "avg_view_pct": avg_pct,
            }
        )

    con.commit()
    return {"file": str(file_path), "channel_id": channel_id, "imported_count": imported, "items": items}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Read-Only YouTube Analytics & Studio CSV Importer")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_login = sub.add_parser("oauth-login", help="Authorize Read-Only OAuth token for one channel")
    p_login.add_argument("--channel-id", required=True, help="e.g. hokai_keizai_jp, goc_nhin_vu")
    p_login.add_argument("--client-secrets", default=str(DEFAULT_CLIENT_SECRETS))
    p_login.add_argument("--port", type=int, default=8765)

    p_sync = sub.add_parser("sync-api", help="Pull Analytics v2 + Reporting API reach metrics for authorized channels")
    p_sync.add_argument("--channel-id", default="", help="Specific channel_id, or omit to sync all authorized channels")
    p_sync.add_argument("--days", type=int, default=90)
    p_sync.add_argument("--json", action="store_true")

    p_csv = sub.add_parser("import-csv", help="Import YouTube Studio Table data.csv or .zip export")
    p_csv.add_argument("--channel-id", default="")
    p_csv.add_argument("--file", required=True, help="Path to Table data.csv or exported .zip")
    p_csv.add_argument("--json", action="store_true")

    p_status = sub.add_parser("status", help="Show authorized channels and stored CTR/AVD records")
    p_status.add_argument("--json", action="store_true")
    return p


def main() -> int:
    configure_stdio()
    args = build_parser().parse_args()

    if args.cmd == "oauth-login":
        info = run_oauth_login(args.channel_id, Path(args.client_secrets), args.port)
        console.print(
            f"[bold green]✓ Đã lưu Read-Only token cho '{args.channel_id}'[/bold green] -> "
            f"YouTube Channel: {info.get('youtube_channel_title')} ({info.get('youtube_custom_url') or info.get('youtube_channel_id')})"
        )
        return 0

    if args.cmd == "sync-api":
        targets = [args.channel_id] if args.channel_id else list_authorized_channels()
        results = [sync_channel_analytics_api(cid, days_back=args.days) for cid in targets]
        if args.json:
            print(json.dumps({"synced": results}, ensure_ascii=False, indent=2))
        else:
            console.print_json(data={"synced": results})
        return 0

    if args.cmd == "import-csv":
        res = import_youtube_studio_export(Path(args.file), channel_id=args.channel_id)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            console.print(f"[green]✓ Đã nạp {res['imported_count']} video từ {res['file']}[/green]")
        return 0

    if args.cmd == "status":
        con = get_db()
        stored = list(get_stored_analytics_map(con).values())
        con.close()
        auth_channels = list_authorized_channels()
        if args.json:
            print(json.dumps({"authorized_channels": auth_channels, "stored_videos": stored}, ensure_ascii=False, indent=2))
        else:
            console.print(f"[cyan]Authorized Read-Only Channels ({len(auth_channels)}):[/cyan] {', '.join(auth_channels) or '(chưa đăng nhập OAuth)'}")
            tbl = Table(title=f"Stored CTR / AVD Metrics ({len(stored)} videos)")
            for c in ("Video Key", "Channel", "Impressions", "CTR (%)", "AVD (s)", "Avg %", "Source", "Updated"):
                tbl.add_column(c)
            for r in stored[:30]:
                tbl.add_row(
                    r["video_key"],
                    r["channel_id"] or "-",
                    str(r["impressions"]) if r["impressions"] is not None else "-",
                    f"{r['ctr_pct']}%" if r["ctr_pct"] is not None else "-",
                    f"{r['avd_sec']}s" if r["avd_sec"] is not None else "-",
                    f"{r['avg_view_pct']}%" if r["avg_view_pct"] is not None else "-",
                    r["source"],
                    r["updated_at"][:16],
                )
            console.print(tbl)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
