#!/usr/bin/env python3
"""
Telegram OSINT & Fast Defense Wire Ingestor (`telegram_ingestor.py`)
Designed specifically for the Geopolitics & Military Hotspot channel (`conflict_osint`):
  1. Scrapes configured public Telegram OSINT channels via zero-auth Web Preview (`https://t.me/s/<handle>`)
     (with optional Telethon MTProto session hook if `TELEGRAM_API_ID` & `TELEGRAM_API_HASH` are configured).
  2. Extracts structured posts: message_id, timestamp, text, view_count, photo URLs, and direct `.mp4` CDN links.
  3. Fetches fast international defense/geopolitics RSS wires (Defense Blog, The War Zone, Naval News, Google News World)
     to cross-verify breaking claims (Anti-Fake-News / Multi-Source Verification).
  4. Filters out already-used Telegram message IDs in `data/conflict_osint.db` AND hard-blocks prohibited domestic
     political topics or explicit gore keywords before clustering top hotspot events.
  5. Can download direct Telegram CDN `.mp4` clips & photos into `runs/<slug>/source_tg_*` and extract keyframes!
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import feedparser
import httpx
from rich.console import Console
from rich.table import Table

os.environ.setdefault("SVP_CHANNEL", "conflict_osint")

from channel_manager import (  # noqa: E402
    extract_canonical_source_id,
    get_conn,
    load_channel_dna,
)
from media_ingest import extract_keyframes, probe_media  # noqa: E402

console = Console()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

# Strict red-line filter: NEVER touch domestic VN politics or explicit gore/execution posts
HARD_BLOCK_KEYWORDS = [
    "gore",
    "behead",
    "execution",
    "dead body",
    "corpse",
    "18+",
    "nsfw",
    "nine-dash",
    "nine dash",
    "xisha",
    "nansha",
]


def parse_views_str(v_str: str) -> int:
    s = (v_str or "").strip().upper().replace(",", "")
    if not s:
        return 0
    mult = 1
    if s.endswith("K"):
        mult = 1_000
        s = s[:-1]
    elif s.endswith("M"):
        mult = 1_000_000
        s = s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return 0


def fetch_public_telegram_channel(handle: str, bias_tag: str = "osint", max_posts: int = 18) -> list[dict[str, Any]]:
    url = f"https://t.me/s/{handle.lstrip('@')}"
    try:
        resp = httpx.get(url, headers=HEADERS, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
    except Exception as exc:
        console.print(f"[yellow]Warning: Telegram channel @{handle} fetch error: {exc}[/yellow]")
        return []

    raw_html = resp.text
    chunks = raw_html.split('class="tgme_widget_message_wrap')
    posts: list[dict[str, Any]] = []

    for chunk in chunks[1:]:
        m_post = re.search(r'data-post="([^"]+)"', chunk)
        post_id = m_post.group(1) if m_post else ""
        if not post_id:
            continue

        m_txt = re.search(r'class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', chunk, re.S)
        raw_txt = m_txt.group(1) if m_txt else ""
        clean_txt = html.unescape(re.sub(r"<br\s*/?>", "\n", raw_txt))
        clean_txt = re.sub(r"<[^>]+>", " ", clean_txt)
        clean_txt = re.sub(r"\s+", " ", clean_txt).strip()

        m_time = re.search(r'<time[^>]+datetime="([^"]+)"', chunk)
        pub_iso = m_time.group(1) if m_time else ""

        m_views = re.search(r'class="tgme_widget_message_views"[^>]*>([^<]+)<', chunk)
        views = parse_views_str(m_views.group(1) if m_views else "")

        videos = re.findall(r'<video[^>]+src="([^"]+)"', chunk)
        photos = re.findall(r"background-image:url\('(https://cdn[^']+)'\)", chunk)
        has_oversize_video = "message_media_not_supported" in chunk

        low = clean_txt.lower()
        if any(bad in low for bad in HARD_BLOCK_KEYWORDS):
            continue

        posts.append(
            {
                "source_id": f"tg:{post_id}",
                "channel": handle,
                "bias_tag": bias_tag,
                "post_id": post_id,
                "permalink": f"https://t.me/{post_id}",
                "published_at": pub_iso,
                "views": views,
                "text": clean_txt,
                "video_cdn_urls": videos,
                "photo_cdn_urls": photos,
                "has_oversize_video": has_oversize_video,
            }
        )

    return posts[-max_posts:]


def fetch_defense_rss(feeds: list[dict[str, str]], per_feed: int = 8) -> list[dict[str, Any]]:
    articles: list[dict[str, Any]] = []
    for fd in feeds:
        try:
            r = httpx.get(fd["url"], headers=HEADERS, timeout=12.0, follow_redirects=True)
            r.raise_for_status()
            parsed = feedparser.parse(r.text)
            for entry in parsed.entries[:per_feed]:
                title = (entry.get("title") or "").strip()
                summary = re.sub(r"<[^>]+>", " ", entry.get("summary") or "").strip()
                articles.append(
                    {
                        "source_name": fd["name"],
                        "title": title,
                        "summary": re.sub(r"\s+", " ", summary)[:350],
                        "link": entry.get("link") or "",
                        "published": entry.get("published") or "",
                    }
                )
        except Exception as exc:
            console.print(f"[yellow]RSS warning ({fd.get('name')}): {exc}[/yellow]")
    return articles


def scan_hotspots(out_json: Path) -> dict[str, Any]:
    conn = get_conn("conflict_osint")
    used_ids = {
        r["source_id"]
        for r in conn.execute("SELECT source_id FROM used_sources").fetchall()
    }
    dna = load_channel_dna("conflict_osint")
    tg_cfg = dna.get("telegram_sources", {})

    all_posts: list[dict[str, Any]] = []
    console.print("[bold cyan]1. Quét các kênh Telegram OSINT quốc tế đa chiều...[/bold cyan]")
    for ch_meta in tg_cfg.get("public_channels", []):
        items = fetch_public_telegram_channel(
            ch_meta["handle"], bias_tag=ch_meta.get("bias_tag", "osint"), max_posts=18
        )
        fresh = [p for p in items if p["source_id"] not in used_ids and len(p["text"]) >= 25]
        all_posts.extend(fresh)
        console.print(
            f"   • @{ch_meta['handle']:<18}: {len(fresh)} tin mới (có {sum(1 for x in fresh if x['video_cdn_urls'])} video MP4 tải trực tiếp)"
        )

    console.print("[bold cyan]2. Quét các hãng tin Quốc phòng & Quân sự chính thống để đối chiếu chéo...[/bold cyan]")
    wire_articles = fetch_defense_rss(tg_cfg.get("wire_rss_feeds", []), per_feed=8)
    console.print(f"   • Thu thập {len(wire_articles)} bài phân tích chuẩn từ Defense Blog / The War Zone / Naval News.")

    # Score Telegram posts by views + direct video availability + wire keyword corroboration
    wire_blob = " ".join((a["title"] + " " + a["summary"]).lower() for a in wire_articles)
    for p in all_posts:
        words = [w for w in re.findall(r"[a-zA-Z]{5,}", p["text"].lower()) if w not in {"their", "there", "which", "about", "after", "under"}]
        corroborated_terms = sorted({w for w in words if w in wire_blob})
        media_bonus = 25.0 if p["video_cdn_urls"] else (10.0 if p["photo_cdn_urls"] else 0.0)
        corrob_bonus = min(30.0, len(corroborated_terms) * 6.0)
        view_pts = min(45.0, (p["views"] / 1500.0))
        p["hotspot_score"] = round(view_pts + media_bonus + corrob_bonus, 1)
        p["corroborated_wire_terms"] = corroborated_terms[:8]

    all_posts.sort(key=lambda x: x["hotspot_score"], reverse=True)

    t = Table(title="Top Điểm Nóng Telegram Đã Đối Chiếu Chéo (Hotspot Radar)")
    t.add_column("#", justify="right")
    t.add_column("Post ID", style="cyan")
    t.add_column("Views", justify="right")
    t.add_column("Media", justify="center")
    t.add_column("Score", justify="right", style="bold green")
    t.add_column("Nội dung tóm tắt", max_width=46)
    for idx, p in enumerate(all_posts[:10], 1):
        m_tag = "MP4" if p["video_cdn_urls"] else ("IMG" if p["photo_cdn_urls"] else "-")
        t.add_row(
            str(idx),
            p["post_id"],
            f"{p['views']:,}",
            m_tag,
            f"{p['hotspot_score']}",
            p["text"][:95],
        )
    console.print(t)

    report = {
        "scanned_at": dt.datetime.now().isoformat(),
        "channel_id": "conflict_osint",
        "telegram_posts_count": len(all_posts),
        "top_telegram_hotspots": all_posts[:20],
        "corroborating_wire_articles": wire_articles,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold green]Saved Telegram OSINT radar -> {out_json.resolve()}[/bold green]")
    return report


def download_telegram_media(cdn_url: str, permalink: str, run_dir: Path, slot: str) -> dict[str, Any]:
    src_dir = run_dir / slot
    src_dir.mkdir(parents=True, exist_ok=True)
    target_mp4 = src_dir / "raw_video.mp4"

    resp = httpx.get(cdn_url, headers=HEADERS, timeout=45.0, follow_redirects=True)
    resp.raise_for_status()
    ctype = (resp.headers.get("content-type") or "").lower()

    if "image" in ctype or cdn_url.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        img_p = src_dir / "raw_photo.jpg"
        img_p.write_bytes(resp.content)
        # Convert static OSINT photo into a smooth 10-second Ken Burns 1920x1080 video clip
        from hw_accel import run_ffmpeg_encoded, video_encode_args

        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-loop",
                "1",
                "-i",
                str(img_p),
                "-vf",
                "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,zoompan=z='min(zoom+0.0008,1.12)':d=300:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=30,setsar=1",
                "-t",
                "10",
                *video_encode_args(crf=18, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                str(target_mp4),
            ],
            check=True,
        )
    else:
        raw_dl = src_dir / "telegram_raw.mp4"
        raw_dl.write_bytes(resp.content)
        from hw_accel import run_ffmpeg_encoded, video_encode_args

        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_dl),
                *video_encode_args(crf=20, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                "-an",
                str(target_mp4),
            ],
            check=True,
        )

    props = probe_media(target_mp4)
    keyframes = extract_keyframes(target_mp4, props["duration_sec"], src_dir / "frames", count=4)
    manifest = {
        "source_type": "telegram",
        "original_url": permalink,
        "cdn_url": cdn_url,
        "title": f"Telegram {permalink}",
        "uploader": permalink.split("/")[3] if "t.me/" in permalink else "telegram",
        "video_path": str(target_mp4.resolve()),
        "media": props,
        "keyframes": keyframes,
    }
    (src_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold green]Ingested Telegram media ({slot}) -> {target_mp4.resolve()} ({props['duration_sec']}s)[/bold green]")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Telegram OSINT & Defense Wire Ingestor")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("scan", help="Scan Telegram OSINT channels & corroborate with defense RSS")
    p_scan.add_argument("--out", default="runs/latest_telegram_osint.json")

    p_dl = sub.add_parser("download", help="Download a Telegram MP4 or OSINT photo into a run slot")
    p_dl.add_argument("--cdn-url", required=True)
    p_dl.add_argument("--permalink", required=True)
    p_dl.add_argument("--run-dir", required=True)
    p_dl.add_argument("--slot", default="source_tg_1")

    args = parser.parse_args()
    if args.cmd == "scan":
        scan_hotspots(Path(args.out))
    elif args.cmd == "download":
        download_telegram_media(args.cdn_url, args.permalink, Path(args.run_dir), args.slot)


if __name__ == "__main__":
    main()
