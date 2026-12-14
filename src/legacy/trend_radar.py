#!/usr/bin/env python3
"""
Stage 1: Trend Research & Viral Video Discovery
- Fetches real-time Google Trends RSS (Vietnam & Global)
- Searches YouTube / Shorts via yt-dlp and computes Viral Velocity & Engagement scores
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

import feedparser
import httpx
import yt_dlp
from rich.console import Console
from rich.table import Table

console = Console()


def parse_traffic(traffic_str: str) -> int:
    if not traffic_str:
        return 0
    cleaned = traffic_str.upper().replace(",", "").replace("+", "").strip()
    multiplier = 1
    if cleaned.endswith("K"):
        multiplier = 1_000
        cleaned = cleaned[:-1]
    elif cleaned.endswith("M"):
        multiplier = 1_000_000
        cleaned = cleaned[:-1]
    try:
        return int(float(cleaned) * multiplier)
    except ValueError:
        return 0


def fetch_google_trends(geo: str = "VN", limit: int = 12) -> list[dict[str, Any]]:
    url = f"https://trends.google.com/trending/rss?geo={geo.upper()}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        )
    }
    try:
        resp = httpx.get(url, headers=headers, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
        feed = feedparser.parse(resp.text)
    except Exception as exc:
        console.print(f"[yellow]Warning: Google Trends RSS ({geo}) error: {exc}[/yellow]")
        return []

    trends: list[dict[str, Any]] = []
    for entry in feed.entries[:limit]:
        traffic_raw = getattr(entry, "ht_approx_traffic", "") or ""
        news_title = getattr(entry, "ht_news_item_title", "") or ""
        news_url = getattr(entry, "ht_news_item_url", "") or ""
        trends.append(
            {
                "keyword": entry.get("title", ""),
                "approx_traffic": traffic_raw,
                "traffic_score": parse_traffic(traffic_raw),
                "published": entry.get("published", ""),
                "sample_headline": news_title,
                "sample_url": news_url,
                "geo": geo.upper(),
            }
        )
    trends.sort(key=lambda x: x["traffic_score"], reverse=True)
    return trends


def search_viral_videos(
    query: str,
    max_results: int = 8,
    max_duration: int = 240,
) -> list[dict[str, Any]]:
    """Search YouTube/Shorts for high-velocity videos matching query."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": False,
        "ignoreerrors": True,
        "noplaylist": True,
    }
    search_spec = f"ytsearch{max_results}:{query}"
    today = dt.date.today()
    candidates: list[dict[str, Any]] = []

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(search_spec, download=False)
        entries = (info or {}).get("entries") or []
        for item in entries:
            if not item:
                continue
            duration = item.get("duration") or 0
            if max_duration and duration > max_duration:
                continue
            if duration < 8:
                continue

            views = int(item.get("view_count") or 0)
            likes = int(item.get("like_count") or 0)
            comments = int(item.get("comment_count") or 0)
            upload_str = item.get("upload_date") or ""
            days_old = 30
            if len(upload_str) == 8 and upload_str.isdigit():
                try:
                    up_date = dt.date(
                        int(upload_str[:4]), int(upload_str[4:6]), int(upload_str[6:8])
                    )
                    days_old = max((today - up_date).days, 1)
                except ValueError:
                    days_old = 30

            views_per_day = round(views / max(days_old, 1), 1)
            engagement_rate = round(((likes + comments * 3) / max(views, 1)) * 100, 3)
            # Composite viral score favoring recent velocity + strong engagement
            viral_score = round((views_per_day * (1.0 + engagement_rate / 5.0)), 1)

            candidates.append(
                {
                    "id": item.get("id"),
                    "title": item.get("title"),
                    "url": item.get("webpage_url") or f"https://www.youtube.com/watch?v={item.get('id')}",
                    "channel": item.get("uploader") or item.get("channel"),
                    "duration_sec": duration,
                    "view_count": views,
                    "like_count": likes,
                    "comment_count": comments,
                    "upload_date": upload_str,
                    "days_old": days_old,
                    "views_per_day": views_per_day,
                    "engagement_pct": engagement_rate,
                    "viral_score": viral_score,
                    "description_snippet": (item.get("description") or "")[:300],
                }
            )

    candidates.sort(key=lambda x: x["viral_score"], reverse=True)
    return candidates


def main() -> None:
    parser = argparse.ArgumentParser(description="Trend Radar & Viral Video Finder")
    parser.add_argument("--geo", default="VN", help="Google Trends country code (e.g. VN, US)")
    parser.add_argument("--query", default="", help="Niche/topic keyword to find viral videos")
    parser.add_argument("--max-results", type=int, default=8, help="Max video candidates to inspect")
    parser.add_argument("--max-duration", type=int, default=240, help="Max video length in seconds")
    parser.add_argument("--out", default="runs/latest_trends.json", help="Output JSON report path")
    args = parser.parse_args()

    console.print(f"[bold cyan]1. Scanning Google Trends ({args.geo})...[/bold cyan]")
    trends_vn = fetch_google_trends(args.geo, limit=10)
    trends_us = fetch_google_trends("US", limit=6) if args.geo.upper() != "US" else []

    if trends_vn:
        t_table = Table(title=f"Google Trends ({args.geo.upper()})")
        t_table.add_column("Keyword", style="bold yellow")
        t_table.add_column("Traffic", justify="right")
        t_table.add_column("Sample Headline")
        for t in trends_vn[:8]:
            t_table.add_row(t["keyword"], t["approx_traffic"], (t["sample_headline"] or "")[:70])
        console.print(t_table)

    search_query = args.query.strip()
    if not search_query and trends_vn:
        search_query = f"{trends_vn[0]['keyword']} shorts"

    videos: list[dict[str, Any]] = []
    if search_query:
        console.print(f"[bold cyan]2. Hunting viral videos for:[/bold cyan] '{search_query}'...")
        videos = search_viral_videos(
            search_query,
            max_results=args.max_results,
            max_duration=args.max_duration,
        )
        if videos:
            v_table = Table(title=f"Top Viral Video Candidates ('{search_query}')")
            v_table.add_column("#", justify="right")
            v_table.add_column("Title", max_width=46)
            v_table.add_column("Dur", justify="right")
            v_table.add_column("Views", justify="right")
            v_table.add_column("Views/Day", justify="right", style="green")
            v_table.add_column("Viral Score", justify="right", style="bold magenta")
            for idx, v in enumerate(videos[:6], 1):
                v_table.add_row(
                    str(idx),
                    v["title"] or "",
                    f"{v['duration_sec']}s",
                    f"{v['view_count']:,}",
                    f"{v['views_per_day']:,.0f}",
                    f"{v['viral_score']:,.0f}",
                )
            console.print(v_table)

    report = {
        "generated_at": dt.datetime.now().isoformat(),
        "geo": args.geo.upper(),
        "search_query": search_query,
        "google_trends_primary": trends_vn,
        "google_trends_global": trends_us,
        "viral_video_candidates": videos,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold green]Saved trend intelligence report -> {out_path.resolve()}[/bold green]")


if __name__ == "__main__":
    main()
