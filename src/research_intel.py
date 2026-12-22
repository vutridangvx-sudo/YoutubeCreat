#!/usr/bin/env python3
r"""
Zero-API-Key YouTube & Short-Form Research Intelligence (`research_intel.py`)

Shared Core research utilities adapted cleanly for `D:\social-video-pipeline`
from the highest-value patterns in `Mohcen56/ytb-research-skills`, upgraded to:
  - Require ZERO YouTube Data API keys (uses `yt_dlp`, `httpx`, `ffmpeg`, `PIL`).
  - Stay 100% isolated from episode `sources/` directories (outputs to `runs/research_intel/`).
  - Support multi-channel & multi-language workflows (`vi`, `ja`, `pl`, `en`, `id`).

Subcommands:
  1. `breakout` — Detect exact channel breakout videos via rolling median of previous N uploads,
                  measure sustained post-breakout baseline lift, and render a trajectory chart.
  2. `hooks`    — Extract first 15-20s spoken hooks (anti-429 single-track json3) + optional 0-4s
                  opening frame strips from winning videos to power `hook-machine` rubrics.
  3. `thumbs`   — Batch-download highest-res YouTube thumbnails + index.csv + optional visual grid.
  4. `reels`    — Batch-harvest Instagram Reels / TikTok / YouTube Shorts (video, audio, 1fps frames,
                  6x5 contact sheet, meta.json, and batch ideas.csv scaffold).
  5. `comments` — Zero-API-key Audience Psychology & Comment Pulse: query YouTube Autocomplete,
                  find top high-view videos on a topic (or explicit URLs), extract 0-20s hooks AND
                  spam-filtered top-liked viewer comments to ground hooks in real viewer emotions.
  6. `web-read` — (alias: `crawl`) Local Crawl4AI reader for primary sources (articles, filings,
                  official reports, JS-rendered pages) exporting clean LLM-ready Markdown + JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import httpx
import yt_dlp
from PIL import Image, ImageDraw, ImageFont
from rich.console import Console
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_manager import load_channel_dna  # noqa: E402
from channel_skill_extractor import (  # noqa: E402
    fetch_channel_uploads_detailed,
    fetch_single_json3_transcript,
)
from niche_arbitrage_scanner import (  # noqa: E402
    _configure_stdio,
    _extract_youtube_id,
    _utcnow_iso,
    slugify,
)

DEFAULT_RESEARCH_DIR = REPO_ROOT / "runs" / "research_intel"
DEFAULT_RUBRICS_DIR = DEFAULT_RESEARCH_DIR / "rubrics"
console = Console()

# Multi-language weak openers aligned with AGENTS.md First-30s Retention Hook rule
WEAK_OPENERS: dict[str, tuple[str, ...]] = {
    "en": (
        "hey guys", "hi guys", "welcome back", "in this video", "today we're going to",
        "today i'm going to", "have you ever wondered", "hello everyone", "what's up",
        "in today's world",
    ),
    "vi": (
        "xin chào các bạn", "chào mừng các bạn", "chào mừng trở lại", "trong video hôm nay",
        "hôm nay chúng ta sẽ", "trong thế giới ngày nay", "các bạn thân mến", "chào mọi người",
    ),
    "ja": (
        "こんにちは", "皆さんこんにちは", "みなさんこんにちは", "今回は", "今日の動画では",
        "ご視聴ありがとうございます", "ようこそ",
    ),
    "pl": (
        "cześć wszystkim", "witam serdecznie", "witajcie w", "w dzisiejszym odcinku",
        "w tym filmie", "dzisiaj porozmawiamy", "w dzisiejszym świecie",
    ),
    "de": (
        "hallo zusammen", "herzlich willkommen", "in diesem video", "heute sprechen wir",
        "vergiss nicht zu abonnieren", "in der heutigen schnelllebigen welt",
    ),
}


def _today_tag() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d")


def _normalize_channel_input(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://")):
        return s.rstrip("/")
    if s.startswith("UC") and len(s) >= 22:
        return f"https://www.youtube.com/channel/{s}"
    handle = s if s.startswith("@") else f"@{s}"
    return f"https://www.youtube.com/{handle}"


def _clean_media_url(url: str) -> str:
    """Strip tracking query params while preserving essential YouTube `v` or `list` params."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    host = (parsed.netloc or "").lower()
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        keep = {k: qs[k][0] for k in ("v", "list") if k in qs and qs[k]}
        return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", urlencode(keep), ""))
    return urlunparse((parsed.scheme, parsed.netloc, parsed.path, "", "", ""))


def _fmt_dur(sec: int | float) -> str:
    s = max(0, int(round(sec or 0)))
    if s >= 3600:
        return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"
    return f"{s // 60}:{s % 60:02d}"


def _fmt_views(n: int | float) -> str:
    v = int(n or 0)
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if v >= 1_000:
        return f"{v / 1_000:.1f}K"
    return str(v)


def _load_font(size: int = 16) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        REPO_ROOT / "assets" / "fonts" / "BeVietnamPro-Bold.ttf",
        REPO_ROOT / "assets" / "fonts" / "BeVietnamPro-SemiBold.ttf",
        Path("C:/Windows/Fonts/arialbd.ttf"),
        Path("C:/Windows/Fonts/arial.ttf"),
    ]
    for path in candidates:
        if path.is_file():
            try:
                return ImageFont.truetype(str(path), size)
            except Exception:
                continue
    return ImageFont.load_default()


def _fetch_video_metadata(video_url: str) -> dict[str, Any]:
    """Fetch exact publish date, views, likes, comments, duration for one video (zero API key)."""
    vid = _extract_youtube_id(video_url)
    url = f"https://www.youtube.com/watch?v={vid}" if vid and not video_url.startswith("http") else video_url
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True, "ignoreerrors": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
    except Exception as exc:
        return {"id": vid, "url": url, "error": str(exc)}
    raw_date = str(info.get("upload_date") or "")
    pub_iso = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 else ""
    return {
        "id": info.get("id") or vid,
        "url": f"https://www.youtube.com/watch?v={info.get('id') or vid}",
        "title": info.get("title") or "",
        "channel": info.get("channel") or info.get("uploader") or "",
        "upload_date": pub_iso,
        "duration_sec": int(info.get("duration") or 0),
        "view_count": int(info.get("view_count") or 0),
        "like_count": int(info.get("like_count") or 0),
        "comment_count": int(info.get("comment_count") or 0),
    }


# ---------------------------------------------------------------------------
# 1. Breakout Detector (Rolling Median Spike + Sustained Post-Breakout Lift)
# ---------------------------------------------------------------------------


def compute_breakout_timeline(
    uploads_newest_first: list[dict[str, Any]],
    *,
    window: int = 7,
    min_ratio: float = 3.0,
    post_window: int = 5,
    max_breakouts: int = 3,
) -> dict[str, Any]:
    """
    Analyze chronological uploads (oldest -> newest) to pinpoint breakout videos.

    Because YouTube channel tabs return newest uploads first, reversing the list
    reconstructs chronological order even when flat extraction omits `upload_date`.
    """
    valid = [dict(u) for u in (uploads_newest_first or []) if int(u.get("view_count") or 0) > 0]
    if not valid:
        return {
            "sample_size": 0,
            "channel_median_views": 0,
            "timeline": [],
            "breakouts": [],
        }

    # If upload_date exists on all items, sort explicitly; otherwise reverse newest-first order
    if all(u.get("upload_date") for u in valid):
        chron = sorted(valid, key=lambda u: str(u["upload_date"]))
    else:
        chron = list(reversed(valid))

    all_views = [int(u["view_count"]) for u in chron]
    overall_median = int(statistics.median(all_views))
    min_prev = max(3, min(5, window))

    timeline: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []

    for idx, item in enumerate(chron):
        views = int(item["view_count"])
        prev_slice = chron[max(0, idx - window) : idx]
        next_slice = chron[idx + 1 : idx + 1 + post_window]

        prev_med = statistics.median([int(x["view_count"]) for x in prev_slice]) if len(prev_slice) >= min_prev else 0.0
        next_med = statistics.median([int(x["view_count"]) for x in next_slice]) if next_slice else 0.0
        ratio = round(views / prev_med, 2) if prev_med > 0 else None
        post_lift = round(next_med / prev_med, 2) if (prev_med > 0 and next_med > 0) else None
        sustained = bool(post_lift is not None and post_lift >= 1.5)

        rec = {
            "chrono_index": idx + 1,
            "id": item.get("id", ""),
            "url": item.get("url", ""),
            "title": item.get("title", ""),
            "upload_date": item.get("upload_date", ""),
            "view_count": views,
            "duration_sec": int(item.get("duration_sec") or 0),
            "rolling_prev_median": round(prev_med, 1) if prev_med else None,
            "rolling_ratio": ratio,
            "post_median": round(next_med, 1) if next_med else None,
            "post_baseline_lift": post_lift,
            "sustained_new_baseline": sustained,
            "is_breakout": False,
        }
        timeline.append(rec)

        if ratio is not None and ratio >= min_ratio:
            candidates.append(rec)

    # Select distinct breakout peaks (avoid picking two adjacent videos from the same wave)
    ranked_candidates = sorted(
        candidates,
        key=lambda c: (1 if c["sustained_new_baseline"] else 0, c["rolling_ratio"] or 0.0, c["view_count"]),
        reverse=True,
    )
    selected: list[dict[str, Any]] = []
    used_indices: list[int] = []
    for cand in ranked_candidates:
        c_idx = cand["chrono_index"]
        if any(abs(c_idx - u) <= 2 for u in used_indices):
            continue
        cand["is_breakout"] = True
        used_indices.append(c_idx)
        # Attach before/after slices for comparison table
        zero_idx = c_idx - 1
        before_rows = timeline[max(0, zero_idx - 5) : zero_idx]
        after_rows = timeline[zero_idx + 1 : zero_idx + 1 + post_window]
        selected.append(
            {
                **cand,
                "before_videos": [
                    {
                        "id": b["id"],
                        "title": b["title"],
                        "view_count": b["view_count"],
                        "duration_sec": b["duration_sec"],
                        "upload_date": b["upload_date"],
                        "url": b["url"],
                    }
                    for b in before_rows
                ],
                "after_videos": [
                    {
                        "id": a["id"],
                        "title": a["title"],
                        "view_count": a["view_count"],
                        "duration_sec": a["duration_sec"],
                        "upload_date": a["upload_date"],
                        "url": a["url"],
                    }
                    for a in after_rows
                ],
            }
        )
        if len(selected) >= max_breakouts:
            break

    return {
        "sample_size": len(timeline),
        "window": window,
        "min_ratio": min_ratio,
        "channel_median_views": overall_median,
        "timeline": timeline,
        "breakouts": selected,
    }


def render_breakout_chart(
    timeline: list[dict[str, Any]],
    out_path: Path,
    *,
    channel_title: str = "",
) -> Path:
    """Render a clean chronological view trajectory PNG highlighting breakout spikes."""
    w, h = 1400, 720
    pad_l, pad_r, pad_t, pad_b = 110, 60, 100, 95
    img = Image.new("RGB", (w, h), (15, 20, 30))
    draw = ImageDraw.Draw(img)

    font_title = _load_font(26)
    font_sub = _load_font(16)
    font_axis = _load_font(14)

    title_txt = f"Channel Breakout Trajectory: {channel_title or 'YouTube Channel'}"
    draw.text((pad_l, 26), title_txt, fill=(242, 246, 252), font=font_title)
    draw.text(
        (pad_l, 60),
        "Chronological uploads (oldest -> newest) · Coral bars = Breakout >= threshold · Gold line = Rolling median",
        fill=(155, 170, 192),
        font=font_sub,
    )

    if not timeline:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(out_path)
        return out_path

    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    max_views = max(max(int(x["view_count"]) for x in timeline), 1)
    y_ceil = max_views * 1.12

    # Horizontal gridlines
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = int(pad_t + plot_h * (1.0 - frac))
        draw.line([(pad_l, y), (w - pad_r, y)], fill=(34, 44, 62), width=1)
        val = int(y_ceil * frac)
        draw.text((16, y - 8), _fmt_views(val), fill=(155, 170, 192), font=font_axis)

    n = len(timeline)
    step_x = plot_w / max(n, 1)
    bar_w = max(4, min(26, int(step_x * 0.68)))

    med_points: list[tuple[int, int]] = []
    for i, item in enumerate(timeline):
        cx = int(pad_l + (i + 0.5) * step_x)
        v = int(item["view_count"])
        bar_h = int((v / y_ceil) * plot_h)
        y_top = pad_t + plot_h - bar_h
        is_b = bool(item.get("is_breakout"))
        color = (239, 83, 80) if is_b else (66, 133, 244)
        draw.rectangle([cx - bar_w // 2, y_top, cx + bar_w // 2, pad_t + plot_h], fill=color)

        if item.get("rolling_prev_median"):
            my = int(pad_t + plot_h - (float(item["rolling_prev_median"]) / y_ceil) * plot_h)
            med_points.append((cx, my))

        if is_b:
            label = f"#{item['chrono_index']} {item.get('rolling_ratio')}x ({_fmt_views(v)})"
            lx = max(pad_l, min(cx - 60, w - pad_r - 220))
            ly = max(pad_t - 4, y_top - 26)
            draw.text((lx, ly), label, fill=(255, 204, 128), font=font_axis)

    if len(med_points) >= 2:
        draw.line(med_points, fill=(250, 204, 21), width=3)

    # X-axis markers
    tick_every = max(1, n // 10)
    for i in range(0, n, tick_every):
        cx = int(pad_l + (i + 0.5) * step_x)
        tag = timeline[i].get("upload_date") or f"#{timeline[i]['chrono_index']}"
        draw.text((cx - 18, pad_t + plot_h + 14), str(tag), fill=(155, 170, 192), font=font_axis)

    draw.text(
        (pad_l, h - 36),
        "Note: View counts reflect current cumulative totals (older uploads had more time to accumulate views).",
        fill=(120, 136, 160),
        font=font_axis,
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path)
    return out_path


def run_breakout_analysis(
    channel_input: str,
    *,
    max_videos: int = 80,
    window: int = 7,
    min_ratio: float = 3.0,
    fmt: str = "all",
    enrich_neighbors: bool = True,
    extract_hooks: bool = False,
    preferred_langs: list[str] | None = None,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    channel_url = _normalize_channel_input(channel_input)
    if fmt == "shorts" and not channel_url.endswith("/shorts"):
        fetch_url = f"{channel_url}/shorts"
    else:
        fetch_url = channel_url

    raw = fetch_channel_uploads_detailed(fetch_url, max_videos=max_videos)
    uploads = raw.get("uploads") or []
    if fmt == "long":
        uploads = [u for u in uploads if int(u.get("duration_sec") or 0) > 180 or int(u.get("duration_sec") or 0) == 0]
    elif fmt == "shorts":
        uploads = [u for u in uploads if 0 < int(u.get("duration_sec") or 0) <= 180]

    result = compute_breakout_timeline(uploads, window=window, min_ratio=min_ratio)
    slug = slugify(raw.get("channel_title") or channel_input.split("/")[-1]) or "channel"
    target_dir = out_dir or (DEFAULT_RESEARCH_DIR / f"breakout_{slug}_{_today_tag()}")
    target_dir.mkdir(parents=True, exist_ok=True)

    # Enrich primary breakout(s) with exact publish date + optional 20s hook transcript
    if enrich_neighbors and result["breakouts"]:
        for br in result["breakouts"]:
            meta = _fetch_video_metadata(br["url"])
            if meta.get("upload_date"):
                br["upload_date"] = meta["upload_date"]
            br["like_count"] = meta.get("like_count", 0)
            br["comment_count"] = meta.get("comment_count", 0)
            if extract_hooks:
                tr = fetch_single_json3_transcript(br["url"], preferred_langs=preferred_langs)
                br["hook_20s"] = extract_hook_window_text(tr, max_sec=20.0) if tr.get("available") else ""

    chart_path = render_breakout_chart(
        result["timeline"],
        target_dir / "breakout_chart.png",
        channel_title=raw.get("channel_title") or channel_input,
    )

    payload = {
        "generated_at": _utcnow_iso(),
        "channel_title": raw.get("channel_title") or channel_input,
        "channel_url": channel_url,
        "subs": raw.get("subs", 0),
        "format_filter": fmt,
        "chart_path": str(chart_path),
        **result,
    }
    json_path = target_dir / "breakout_report.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        f"# Breakout Analysis: {payload['channel_title']}",
        "",
        f"- **Channel:** {channel_url} ({payload['subs']:,} subs)",
        f"- **Sample:** {payload['sample_size']} uploads · Median: {payload['channel_median_views']:,} views · Rolling window: {window} · Threshold: >= {min_ratio}x",
        f"- **Chart:** `{chart_path.name}`",
        "- *Caveat:* View counts reflect current totals; older uploads had more time to accumulate views.",
        "",
    ]
    if not payload["breakouts"]:
        md_lines.append("No video exceeded the breakout threshold in the scanned window. Try lowering `--min-ratio` or increasing `--max-videos`.")
    else:
        md_lines.append("## Detected Breakout Videos")
        md_lines.append("")
        md_lines.append("| # | Upload Date | Views | Rolling Ratio | Post-5 Baseline Lift | Sustained? | Duration | Title |")
        md_lines.append("|---:|---|---:|---:|---:|:---:|---:|---|")
        for br in payload["breakouts"]:
            sust = "YES" if br["sustained_new_baseline"] else "One-off"
            lift_str = f"{br['post_baseline_lift']}x" if br["post_baseline_lift"] is not None else "n/a"
            md_lines.append(
                f"| #{br['chrono_index']} | {br.get('upload_date') or '-'} | {br['view_count']:,} | **{br['rolling_ratio']}x** | {lift_str} | {sust} | {_fmt_dur(br['duration_sec'])} | [{br['title']}]({br['url']}) |"
            )

        for idx, br in enumerate(payload["breakouts"], 1):
            md_lines.extend(
                [
                    "",
                    f"### Breakout #{idx}: {br['title']}",
                    f"- **URL:** {br['url']}",
                    f"- **Prev-{window} Median:** {int(br['rolling_prev_median'] or 0):,} -> **Breakout:** {br['view_count']:,} ({br['rolling_ratio']}x) -> **Post-5 Median:** {int(br['post_median'] or 0):,}",
                ]
            )
            if br.get("hook_20s"):
                md_lines.append(f"- **Hook (0-20s):** {br['hook_20s']}")
            md_lines.append("")
            md_lines.append("| Phase | Views | Duration | Title |")
            md_lines.append("|---|---:|---:|---|")
            for b in br.get("before_videos") or []:
                md_lines.append(f"| Before | {b['view_count']:,} | {_fmt_dur(b['duration_sec'])} | [{b['title']}]({b['url']}) |")
            md_lines.append(f"| **BREAKOUT** | **{br['view_count']:,}** | **{_fmt_dur(br['duration_sec'])}** | **[{br['title']}]({br['url']})** |")
            for a in br.get("after_videos") or []:
                md_lines.append(f"| After | {a['view_count']:,} | {_fmt_dur(a['duration_sec'])} | [{a['title']}]({a['url']}) |")

    md_path = target_dir / "breakout_report.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    payload["report_md"] = str(md_path)
    payload["report_json"] = str(json_path)
    return payload


# ---------------------------------------------------------------------------
# 2. Hook Corpus Harvester (First 15-20s Spoken Hook + 0-4s Frame Strip)
# ---------------------------------------------------------------------------


def extract_hook_window_text(transcript_result: dict[str, Any], max_sec: float = 20.0) -> str:
    """Slice exact opening `max_sec` seconds from a `fetch_single_json3_transcript` result."""
    if not transcript_result or not transcript_result.get("available"):
        return ""
    segments = transcript_result.get("segments") or []
    timed = [s for s in segments if float(s.get("start_sec") or 0.0) > 0.0]
    if timed:
        kept = [str(s.get("text") or "").strip() for s in segments if float(s.get("start_sec") or 0.0) <= max_sec]
        text = " ".join(k for k in kept if k).strip()
        if text:
            return re.sub(r"\s+", " ", text)
    # Fallback when VTT lacked timestamps: estimate ~2.5 words/sec (~50 words for 20s)
    full = str(transcript_result.get("full_text") or "").strip()
    if not full:
        return ""
    # Handle CJK (no spaces) vs space-delimited languages
    if len(full.split()) < 10 and len(full) > 60:
        char_budget = int(max_sec * 6.5)
        return full[:char_budget].strip()
    word_budget = max(20, int(max_sec * 2.6))
    return " ".join(full.split()[:word_budget]).strip()


def classify_hook_signals(hook_text: str, lang: str = "vi") -> dict[str, Any]:
    """Deterministic multi-language telemetry for an opening hook (no LLM hallucination)."""
    clean = re.sub(r"\s+", " ", (hook_text or "").strip())
    low = clean.lower()
    is_cjk = (lang or "").lower().startswith("ja") or bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", clean[:60]))

    first_sentence = re.split(r"[.!?。！？]+", clean, maxsplit=1)[0].strip() if clean else ""
    unit_count = len(clean) if is_cjk else len(clean.split())
    first_unit_count = len(first_sentence) if is_cjk else len(first_sentence.split())

    # Weak opener scan across target lang + English fallback
    lang_key = (lang or "en").lower()[:2]
    check_list = list(WEAK_OPENERS.get(lang_key, ())) + (list(WEAK_OPENERS["en"]) if lang_key != "en" else [])
    weak_hits = [w for w in check_list if low.startswith(w)]

    patterns: list[str] = []
    if re.search(r"(\d[\d.,]*\s*(%|x|tỷ|triệu|nghìn|万|億|%|mln|mld|billion|million|k\b)|[$€£¥]\s*\d)", low):
        patterns.append("number_or_stat_first")
    if "?" in clean or "？" in clean or re.search(r"\b(tại sao|vì sao|why|dlaczego|なぜ|どうして)\b", low):
        patterns.append("open_question")
    if re.search(r"\b(nhưng|tuy nhiên|nhầm|ngược lại|thực tế là|but|actually|wrong|myth|jednak|ale|しかし|実は|なぜ)\b", low):
        patterns.append("contrarian_or_paradox")
    if re.search(r"\b(trước đây|từng|năm \d{4}|used to|years ago|kiedyś|かつて|以前は)\b", low):
        patterns.append("then_vs_now")
    if re.search(r"\b(sụp đổ|phá sản|mất|nguy cơ|cảnh báo|collapse|bankrupt|crash|upadek|崩壊|破綻)\b", low):
        patterns.append("high_stakes_tension")
    if not patterns and clean:
        patterns.append("scene_or_story_in_motion")

    return {
        "unit_type": "chars" if is_cjk else "words",
        "hook_units": unit_count,
        "first_sentence_units": first_unit_count,
        "patterns": patterns,
        "weak_opener_hits": weak_hits,
    }


def _extract_opening_frame_strip(video_url: str, out_jpg: Path) -> bool:
    """Download only the first 8s (<=480p) and tile frames at 0s, 2s, 4s into one 3-frame strip."""
    if not shutil.which("ffmpeg"):
        return False
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="hook_clip_") as td:
        clip_path = Path(td) / "open.mp4"
        cmd = [
            sys.executable,
            "-m",
            "yt_dlp",
            "--no-warnings",
            "--quiet",
            "--download-sections",
            "*0:00-0:08",
            "-f",
            "bv*[height<=480][ext=mp4]/b[height<=480]/b",
            "-o",
            str(clip_path),
            video_url,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode != 0 or not clip_path.is_file():
            return False
        ff = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(clip_path),
                "-vf",
                "fps=0.5,scale=426:-2,tile=3x1:padding=6:margin=6",
                "-frames:v",
                "1",
                "-q:v",
                "3",
                str(out_jpg),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return ff.returncode == 0 and out_jpg.is_file()


def run_hooks_harvest(
    targets: list[str],
    *,
    channel_id: str = "",
    max_videos: int = 40,
    top_n: int = 10,
    min_outlier: float = 2.0,
    hook_sec: float = 20.0,
    capture_frames: bool = False,
    lang: str = "",
    out_dir: Path | None = None,
) -> dict[str, Any]:
    pref_langs: list[str] = []
    if lang:
        pref_langs.append(lang)
    if channel_id:
        try:
            dna = load_channel_dna(channel_id)
            ch_lang = str(dna.get("language") or "").strip().lower()
            if ch_lang and ch_lang not in pref_langs:
                pref_langs.append(ch_lang)
        except Exception:
            pass
    detected_lang = pref_langs[0] if pref_langs else "en"

    videos_to_inspect: list[dict[str, Any]] = []
    source_label = channel_id or "custom"

    for raw_t in targets:
        t = (raw_t or "").strip()
        if not t:
            continue
        vid = _extract_youtube_id(t)
        is_single_video = bool(vid) and ("watch?v=" in t or "youtu.be/" in t or "/shorts/" in t or re.fullmatch(r"[\w-]{11}", t))
        if is_single_video:
            meta = _fetch_video_metadata(t)
            videos_to_inspect.append(
                {
                    "id": meta.get("id") or vid,
                    "url": meta.get("url") or f"https://www.youtube.com/watch?v={vid}",
                    "title": meta.get("title") or "",
                    "view_count": int(meta.get("view_count") or 0),
                    "duration_sec": int(meta.get("duration_sec") or 0),
                    "outlier_ratio": None,
                }
            )
        else:
            ch_url = _normalize_channel_input(t)
            ch_data = fetch_channel_uploads_detailed(ch_url, max_videos=max_videos)
            if ch_data.get("channel_title"):
                source_label = slugify(ch_data["channel_title"])
            ups = [u for u in (ch_data.get("uploads") or []) if int(u.get("view_count") or 0) > 0]
            if not ups:
                continue
            med = statistics.median([int(u["view_count"]) for u in ups])
            for u in ups:
                u["outlier_ratio"] = round(int(u["view_count"]) / med, 2) if med > 0 else 1.0
            ups.sort(key=lambda x: x["outlier_ratio"], reverse=True)
            winners = [u for u in ups if u["outlier_ratio"] >= min_outlier][:top_n]
            if len(winners) < min(top_n, len(ups)):
                winners = ups[:top_n]
            videos_to_inspect.extend(winners)

    # Deduplicate by video id
    seen_ids: set[str] = set()
    unique_vids: list[dict[str, Any]] = []
    for v in videos_to_inspect:
        vid = v.get("id") or _extract_youtube_id(v.get("url", ""))
        if not vid or vid in seen_ids:
            continue
        seen_ids.add(vid)
        unique_vids.append(v)

    target_dir = out_dir or (DEFAULT_RESEARCH_DIR / f"hooks_{slugify(source_label)}_{_today_tag()}")
    target_dir.mkdir(parents=True, exist_ok=True)
    frames_dir = target_dir / "hook_frames"

    corpus: list[dict[str, Any]] = []
    for v in unique_vids:
        tr = fetch_single_json3_transcript(v["url"], preferred_langs=pref_langs or None)
        hook_txt = extract_hook_window_text(tr, max_sec=hook_sec)
        tr_lang = str(tr.get("language") or detected_lang).split("-")[0]
        signals = classify_hook_signals(hook_txt, lang=tr_lang)

        frame_strip = ""
        if capture_frames:
            strip_p = frames_dir / f"{v['id']}_open3.jpg"
            if _extract_opening_frame_strip(v["url"], strip_p):
                frame_strip = str(strip_p)

        corpus.append(
            {
                "id": v["id"],
                "url": v["url"],
                "title": v.get("title") or "",
                "view_count": int(v.get("view_count") or 0),
                "duration_sec": int(v.get("duration_sec") or tr.get("duration_sec") or 0),
                "outlier_ratio": v.get("outlier_ratio"),
                "transcript_available": bool(tr.get("available")),
                "transcript_lang": tr.get("language") or "",
                "hook_sec": hook_sec,
                "hook_text": hook_txt,
                "signals": signals,
                "opening_frame_strip": frame_strip,
            }
        )

    # Pattern frequency tally
    pat_counts: dict[str, int] = {}
    for item in corpus:
        for pat in item["signals"].get("patterns") or []:
            pat_counts[pat] = pat_counts.get(pat, 0) + 1

    payload = {
        "generated_at": _utcnow_iso(),
        "channel_id": channel_id,
        "source_label": source_label,
        "hook_sec": hook_sec,
        "count": len(corpus),
        "pattern_distribution": dict(sorted(pat_counts.items(), key=lambda kv: kv[1], reverse=True)),
        "hooks": corpus,
    }
    json_path = target_dir / "hooks_corpus.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        f"# Hook Corpus ({source_label}) — First {int(hook_sec)}s",
        "",
        f"- **Videos extracted:** {len(corpus)} · **Channel target:** `{channel_id or 'general'}`",
        f"- **Pattern distribution:** {', '.join(f'`{k}` ({v})' for k, v in payload['pattern_distribution'].items()) or 'none'}",
        "",
    ]
    for idx, item in enumerate(corpus, 1):
        out_str = f"{item['outlier_ratio']}x" if item.get("outlier_ratio") is not None else "-"
        pats = ", ".join(item["signals"]["patterns"])
        weak = f" · WEAK OPENER: {item['signals']['weak_opener_hits']}" if item["signals"]["weak_opener_hits"] else ""
        md_lines.extend(
            [
                f"## {idx}. {item['title'] or item['id']}",
                f"- **Stats:** {item['view_count']:,} views · Outlier: {out_str} · Duration: {_fmt_dur(item['duration_sec'])} · [Link]({item['url']})",
                f"- **Signals:** `{pats}` ({item['signals']['hook_units']} {item['signals']['unit_type']}){weak}",
            ]
        )
        if item.get("opening_frame_strip"):
            md_lines.append(f"- **Opening 0-4s Strip:** `{item['opening_frame_strip']}`")
        md_lines.append(f"> {item['hook_text'] or '[No transcript track available]'}")
        md_lines.append("")

    md_path = target_dir / "hooks_report.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    payload["report_md"] = str(md_path)
    payload["report_json"] = str(json_path)
    return payload


# ---------------------------------------------------------------------------
# 3. Batch Thumbnail Harvester & Visual Packaging Grid
# ---------------------------------------------------------------------------


def build_thumbs_grid(rows: list[dict[str, Any]], out_path: Path, cols: int = 4) -> Path | None:
    """Stitch downloaded thumbnails with views + short title badges into a visual comparison grid."""
    valid_imgs = [r for r in rows if r.get("file") and Path(r["file"]).is_file()]
    if not valid_imgs:
        return None
    tile_w, tile_h = 360, 202
    label_h = 46
    pad = 12
    grid_rows = math.ceil(len(valid_imgs) / cols)
    canvas = Image.new("RGB", (cols * (tile_w + pad) + pad, grid_rows * (tile_h + label_h + pad) + pad), (16, 20, 28))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(13)

    for idx, r in enumerate(valid_imgs):
        gx = idx % cols
        gy = idx // cols
        x0 = pad + gx * (tile_w + pad)
        y0 = pad + gy * (tile_h + label_h + pad)
        try:
            with Image.open(r["file"]) as im:
                im_rgb = im.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
                canvas.paste(im_rgb, (x0, y0))
        except Exception:
            continue
        views_txt = _fmt_views(r.get("view_count") or 0) if r.get("view_count") else r["id"]
        title_txt = (r.get("title") or r["id"])[:44]
        draw.text((x0 + 2, y0 + tile_h + 4), f"{views_txt} · {r['id']}", fill=(250, 204, 21), font=font)
        draw.text((x0 + 2, y0 + tile_h + 22), title_txt, fill=(230, 236, 245), font=font)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, quality=88)
    return out_path


def run_thumbs_harvest(
    links: list[str],
    *,
    max_items: int = 30,
    make_grid: bool = True,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    for raw_link in links:
        s = (raw_link or "").strip()
        if not s:
            continue
        vid = _extract_youtube_id(s)
        is_single = bool(vid) and ("list=" not in s) and ("@" not in s) and ("/channel/" not in s) and ("/videos" not in s)
        if is_single:
            entries.append({"id": vid, "title": "", "view_count": 0})
            continue
        target = _normalize_channel_input(s) if not s.startswith("http") else s
        if ("/@" in target or "/channel/" in target) and not target.endswith(("/videos", "/shorts", "/streams")) and "list=" not in target:
            target = f"{target}/videos"
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "ignoreerrors": True,
            "playlistend": max_items,
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target, download=False) or {}
            for e in info.get("entries") or []:
                if e and e.get("id") and len(str(e["id"])) == 11:
                    entries.append(
                        {
                            "id": str(e["id"]),
                            "title": e.get("title") or "",
                            "view_count": int(e.get("view_count") or 0),
                        }
                    )

    # Deduplicate
    seen: set[str] = set()
    uniq: list[dict[str, Any]] = []
    for e in entries:
        if e["id"] not in seen:
            seen.add(e["id"])
            uniq.append(e)

    target_dir = out_dir or (DEFAULT_RESEARCH_DIR / f"thumbs_{_today_tag()}")
    target_dir.mkdir(parents=True, exist_ok=True)

    saved: list[dict[str, Any]] = []
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for e in uniq:
            vid = e["id"]
            dest = target_dir / f"{vid}.jpg"
            chosen_size = ""
            for size in ("maxresdefault", "sddefault", "hqdefault"):
                try:
                    resp = client.get(f"https://i.ytimg.com/vi/{vid}/{size}.jpg")
                    if resp.status_code == 200 and len(resp.content) > 2000:
                        dest.write_bytes(resp.content)
                        chosen_size = size
                        break
                except Exception:
                    continue
            if chosen_size:
                saved.append(
                    {
                        "id": vid,
                        "title": e["title"],
                        "view_count": e["view_count"],
                        "url": f"https://youtu.be/{vid}",
                        "size": chosen_size,
                        "file": str(dest),
                    }
                )

    csv_path = target_dir / "index.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "title", "view_count", "url", "size", "file"])
        for r in saved:
            w.writerow([r["id"], r["title"], r["view_count"], r["url"], r["size"], r["file"]])

    grid_path = build_thumbs_grid(saved, target_dir / "thumbs_grid.jpg") if (make_grid and saved) else None
    return {
        "count": len(saved),
        "out_dir": str(target_dir),
        "index_csv": str(csv_path),
        "grid_jpg": str(grid_path) if grid_path else "",
        "items": saved,
    }


# ---------------------------------------------------------------------------
# 4. Short-Form Batch Harvester (Instagram Reels / TikTok / YouTube Shorts)
# ---------------------------------------------------------------------------


def run_reels_harvest(
    links: list[str],
    *,
    fps: float = 1.0,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg not found on PATH; required to extract audio & contact sheets.")

    batch_dir = out_dir or (DEFAULT_RESEARCH_DIR / f"reels_{_today_tag()}")
    batch_dir.mkdir(parents=True, exist_ok=True)

    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []

    for raw_link in links:
        clean_url = _clean_media_url(raw_link)
        if not clean_url or clean_url in seen_urls:
            continue
        seen_urls.add(clean_url)

        try:
            with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
                info = ydl.extract_info(clean_url, download=False) or {}
        except Exception as exc:
            failed.append({"url": clean_url, "error": str(exc)})
            continue

        item_id = slugify(str(info.get("id") or "clip"))
        item_dir = batch_dir / item_id
        frames_dir = item_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

        meta = {
            "id": str(info.get("id") or item_id),
            "platform": info.get("extractor_key") or "",
            "uploader": info.get("uploader") or info.get("channel") or "",
            "upload_date": info.get("upload_date") or "",
            "duration_sec": int(info.get("duration") or 0),
            "view_count": info.get("view_count"),
            "like_count": info.get("like_count"),
            "comment_count": info.get("comment_count"),
            "description": info.get("description") or "",
            "url": clean_url,
        }
        (item_dir / "meta.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")

        video_path = item_dir / "video.mp4"
        if not video_path.is_file():
            dl_cmd = [
                sys.executable,
                "-m",
                "yt_dlp",
                "--quiet",
                "--no-warnings",
                "-f",
                "mp4/best[height<=720]/best",
                "--merge-output-format",
                "mp4",
                "-o",
                str(video_path),
                clean_url,
            ]
            dl = subprocess.run(dl_cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if dl.returncode != 0 or not video_path.is_file():
                failed.append({"url": clean_url, "error": dl.stderr.strip()[-300:] or "download failed"})
                continue

        audio_path = item_dir / "audio.mp3"
        contact_path = item_dir / "contact.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vn", str(audio_path)], check=False)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vf", f"fps={fps},scale=360:-2", str(frames_dir / "%03d.jpg")],
            check=False,
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(video_path),
                "-vf",
                f"fps={fps},scale=180:-2,tile=6x5:padding=4:margin=4",
                "-frames:v",
                "1",
                str(contact_path),
            ],
            check=False,
        )

        results.append(
            {
                **meta,
                "dir": str(item_dir),
                "video": str(video_path),
                "audio": str(audio_path) if audio_path.is_file() else "",
                "contact": str(contact_path) if contact_path.is_file() else "",
            }
        )

    csv_path = batch_dir / "ideas.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["#", "Platform", "Uploader", "URL", "Views", "Likes", "Comments", "DurationSec", "ContactSheet", "CoreIdea"])
        for i, r in enumerate(results, 1):
            w.writerow(
                [
                    i,
                    r["platform"],
                    r["uploader"],
                    r["url"],
                    r["view_count"] if r["view_count"] is not None else "",
                    r["like_count"] if r["like_count"] is not None else "",
                    r["comment_count"] if r["comment_count"] is not None else "",
                    r["duration_sec"],
                    r["contact"],
                    "",
                ]
            )

    return {
        "out_dir": str(batch_dir),
        "ideas_csv": str(csv_path),
        "ok_count": len(results),
        "failed_count": len(failed),
        "items": results,
        "failed": failed,
    }


# ---------------------------------------------------------------------------
# 5. Audience Psychology & Comment Pulse (Autocomplete + Winners + Top Comments)
# ---------------------------------------------------------------------------

_MARKET_TO_GL: dict[str, tuple[str, str]] = {
    "vi": ("vi", "VN"),
    "ja": ("ja", "JP"),
    "pl": ("pl", "PL"),
    "de": ("de", "DE"),
    "id": ("id", "ID"),
    "en": ("en", "US"),
}

_SPAM_COMMENT_RE = re.compile(r"(https?://|www\.|bit\.ly/|t\.me/|zalo\.me/)", re.I)


def _resolve_lang_geo(channel_id: str = "", lang: str = "", geo: str = "") -> tuple[str, str]:
    hl = (lang or "").strip().lower()
    gl = (geo or "").strip().upper()
    if channel_id and (not hl or not gl):
        try:
            dna = load_channel_dna(channel_id)
            ch_lang = str(dna.get("language") or "").strip().lower()
            ch_mkt = str(dna.get("target_market") or ch_lang).strip().lower()
            def_hl, def_gl = _MARKET_TO_GL.get(ch_mkt, (ch_lang or "vi", "VN"))
            hl = hl or ch_lang or def_hl
            gl = gl or def_gl
        except Exception:
            pass
    if not hl:
        hl = "vi"
    if not gl:
        gl = _MARKET_TO_GL.get(hl, ("vi", "VN"))[1]
    return hl, gl


def fetch_youtube_autocomplete(seed: str, *, hl: str = "vi", gl: str = "VN", limit: int = 8) -> list[str]:
    q = (seed or "").strip()
    if not q:
        return []
    try:
        resp = httpx.get(
            "https://suggestqueries-clients6.youtube.com/complete/search",
            params={"client": "youtube", "hl": hl, "gl": gl, "ds": "yt", "q": q},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"},
            timeout=8.0,
        )
        txt = resp.text
        if "(" in txt and ")" in txt:
            data = json.loads(txt[txt.index("(") + 1 : txt.rindex(")")])
            out: list[str] = []
            for row in data[1]:
                if isinstance(row, list) and row and isinstance(row[0], str):
                    s = row[0].strip()
                    if s and s not in out:
                        out.append(s)
                if len(out) >= limit:
                    break
            return out
    except Exception:
        pass
    return []


def filter_clean_viewer_comments(raw_comments: list[dict[str, Any]], max_keep: int = 12) -> list[dict[str, Any]]:
    """Keep top-liked genuine viewer comments, stripping URL/promo spam and duplicates."""
    cleaned: list[dict[str, Any]] = []
    seen_norm: set[str] = set()
    for c in raw_comments or []:
        txt = re.sub(r"\s+", " ", str(c.get("text") or "")).strip()
        if len(txt) < 12 or _SPAM_COMMENT_RE.search(txt):
            continue
        norm = txt.lower()[:120]
        if norm in seen_norm:
            continue
        seen_norm.add(norm)
        cleaned.append(
            {
                "author": str(c.get("author") or "").strip(),
                "likes": int(c.get("like_count") or c.get("likes") or 0),
                "is_pinned": bool(c.get("is_pinned")),
                "text": txt[:500],
            }
        )
    cleaned.sort(key=lambda x: x["likes"], reverse=True)
    return cleaned[:max_keep]


def fetch_video_top_comments(video_url: str, max_comments: int = 15) -> list[dict[str, Any]]:
    """Fetch top-liked comments on a YouTube video via yt-dlp (zero API key)."""
    fetch_cap = max(20, max_comments * 2)
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "getcomments": True,
        "extractor_args": {
            "youtube": {
                "max_comments": [str(fetch_cap), str(fetch_cap), "0", "0"],
                "comment_sort": ["top"],
            }
        },
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False) or {}
            raw = info.get("comments") or []
    except Exception:
        return []
    return filter_clean_viewer_comments(raw, max_keep=max_comments)


def run_comments_pulse(
    targets: list[str] | None = None,
    *,
    topic: str = "",
    channel_id: str = "",
    top_videos: int = 4,
    search_per_query: int = 8,
    min_views: int = 5000,
    min_duration_sec: int = 120,
    max_comments: int = 12,
    include_hooks: bool = True,
    hook_sec: float = 20.0,
    lang: str = "",
    geo: str = "",
    out_dir: Path | None = None,
) -> dict[str, Any]:
    hl, gl = _resolve_lang_geo(channel_id=channel_id, lang=lang, geo=geo)
    raw_inputs = [t.strip() for t in (targets or []) if t and t.strip()]
    if topic and topic.strip():
        raw_inputs.insert(0, topic.strip())

    explicit_videos: list[dict[str, Any]] = []
    queries: list[str] = []
    for item in raw_inputs:
        vid = _extract_youtube_id(item)
        is_url_or_id = bool(vid) and (
            item.startswith(("http://", "https://"))
            or "youtu" in item
            or re.fullmatch(r"[\w-]{11}", item)
        )
        if is_url_or_id:
            meta = _fetch_video_metadata(item)
            explicit_videos.append(
                {
                    "id": meta.get("id") or vid,
                    "url": meta.get("url") or f"https://www.youtube.com/watch?v={vid}",
                    "title": meta.get("title") or "",
                    "channel": meta.get("channel") or "",
                    "view_count": int(meta.get("view_count") or 0),
                    "duration_sec": int(meta.get("duration_sec") or 0),
                    "source_query": "explicit_url",
                }
            )
        elif item not in queries:
            queries.append(item)

    autocomplete_map: dict[str, list[str]] = {}
    discovered: dict[str, dict[str, Any]] = {}

    for q in queries:
        autocomplete_map[q] = fetch_youtube_autocomplete(q, hl=hl, gl=gl, limit=8)
        ydl_opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "ignoreerrors": True}
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{search_per_query}:{q}", download=False) or {}
                for e in info.get("entries") or []:
                    if not e or not e.get("id"):
                        continue
                    vid = str(e["id"])
                    views = int(e.get("view_count") or 0)
                    dur = int(e.get("duration") or 0)
                    if views < min_views or (min_duration_sec > 0 and 0 < dur < min_duration_sec):
                        continue
                    if vid not in discovered or views > discovered[vid]["view_count"]:
                        discovered[vid] = {
                            "id": vid,
                            "url": f"https://www.youtube.com/watch?v={vid}",
                            "title": e.get("title") or "",
                            "channel": e.get("channel") or e.get("uploader") or "",
                            "view_count": views,
                            "duration_sec": dur,
                            "source_query": q,
                        }
        except Exception:
            continue

    ranked_search = sorted(discovered.values(), key=lambda x: x["view_count"], reverse=True)[:top_videos]
    chosen_videos: list[dict[str, Any]] = []
    seen_vids: set[str] = set()
    for v in explicit_videos + ranked_search:
        if v["id"] not in seen_vids:
            seen_vids.add(v["id"])
            chosen_videos.append(v)

    label_seed = queries[0] if queries else (chosen_videos[0]["title"] if chosen_videos else (channel_id or "pulse"))
    target_dir = out_dir or (DEFAULT_RESEARCH_DIR / f"comments_{slugify(label_seed)[:40]}_{_today_tag()}")
    target_dir.mkdir(parents=True, exist_ok=True)

    enriched_videos: list[dict[str, Any]] = []
    cross_comments: list[dict[str, Any]] = []

    for v in chosen_videos:
        hook_txt = ""
        hook_signals: dict[str, Any] = {}
        if include_hooks:
            tr = fetch_single_json3_transcript(v["url"], preferred_langs=[hl])
            hook_txt = extract_hook_window_text(tr, max_sec=hook_sec) if tr.get("available") else ""
            if hook_txt:
                hook_signals = classify_hook_signals(hook_txt, lang=hl)
        comments = fetch_video_top_comments(v["url"], max_comments=max_comments)
        for cm in comments:
            cross_comments.append(
                {
                    "likes": cm["likes"],
                    "text": cm["text"],
                    "video_id": v["id"],
                    "video_title": v["title"],
                }
            )
        enriched_videos.append(
            {
                **v,
                "hook_sec": hook_sec if include_hooks else 0.0,
                "hook_text": hook_txt,
                "hook_signals": hook_signals,
                "top_comments": comments,
            }
        )

    cross_comments.sort(key=lambda x: x["likes"], reverse=True)
    top_cross = cross_comments[:20]

    payload = {
        "generated_at": _utcnow_iso(),
        "channel_id": channel_id,
        "hl": hl,
        "gl": gl,
        "queries": queries,
        "autocomplete": autocomplete_map,
        "video_count": len(enriched_videos),
        "total_comments": len(cross_comments),
        "top_viewer_voices": top_cross,
        "videos": enriched_videos,
    }
    json_path = target_dir / "audience_pulse.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    md = [
        f"# Audience Psychology & Comment Pulse ({hl.upper()}-{gl})",
        "",
        f"- **Channel context:** `{channel_id or 'general'}` · **Videos sampled:** {len(enriched_videos)} · **Clean comments:** {len(cross_comments)}",
        "",
    ]
    if autocomplete_map:
        md.append("## 1. Search Intent (YouTube Autocomplete — What Viewers Actually Type)")
        for q, sugs in autocomplete_map.items():
            md.append(f"- **`{q}`** -> {', '.join(f'`{s}`' for s in sugs) if sugs else '*(no suggestions)*'}")
        md.append("")

    md.append("## 2. Highest-Liked Real Viewer Comments (Pain Points, Fears & Common Beliefs)")
    if not top_cross:
        md.append("- *(No public comments found on sampled videos)*")
    else:
        for cm in top_cross[:15]:
            md.append(f"- **[{cm['likes']} likes · {cm['video_title'][:45]}]** {cm['text']}")
    md.append("")

    md.append("## 3. Winning Videos: Opening Hooks (0-20s) + Viewer Reactions")
    for idx, v in enumerate(enriched_videos, 1):
        md.extend(
            [
                f"### {idx}. {v['title']} ({v['channel']})",
                f"- **Stats:** {v['view_count']:,} views · Duration: {_fmt_dur(v['duration_sec'])} · [Link]({v['url']})",
            ]
        )
        if include_hooks:
            md.append(f"- **Opening Hook (0-{int(hook_sec)}s):** {v['hook_text'] or '[No captions available]'}")
        if v["top_comments"]:
            md.append("- **Top Comments:**")
            for cm in v["top_comments"][:6]:
                md.append(f"  - `[{cm['likes']} likes]` {cm['text']}")
        md.append("")

    md_path = target_dir / "audience_pulse.md"
    md_path.write_text("\n".join(md), encoding="utf-8")
    payload["report_md"] = str(md_path)
    payload["report_json"] = str(json_path)
    return payload


# ---------------------------------------------------------------------------
# 6. Web Read / Primary-Source Crawler (Local Crawl4AI -> Clean Markdown)
# ---------------------------------------------------------------------------


def _validate_web_url(url: str) -> tuple[bool, str]:
    raw = (url or "").strip()
    if not raw:
        return False, "Empty URL"
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Unsupported URL scheme: {parsed.scheme or '(none)'}"
    if not parsed.netloc:
        return False, "Missing hostname"
    return True, raw


def _extract_markdown_title(markdown_text: str, metadata: dict[str, Any] | None = None) -> str:
    if isinstance(metadata, dict):
        for key in ("title", "og:title", "twitter:title"):
            val = str(metadata.get(key) or "").strip()
            if val:
                return val
    for line in (markdown_text or "").splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return ""


def _crawl_urls_with_crawl4ai(
    urls: list[str],
    *,
    fit: bool = True,
    timeout_sec: int = 35,
    wait_for: str = "",
) -> list[dict[str, Any]]:
    os.environ.setdefault("CRAWL4AI_NO_CLOUD_NOTICE", "1")
    os.environ.setdefault("PYTHONUTF8", "1")
    try:
        from crawl4ai import AsyncWebCrawler, BrowserConfig, CacheMode, CrawlerRunConfig
        from crawl4ai.content_filter_strategy import PruningContentFilter
        from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator
        try:
            from crawl4ai.content_filter_strategy import PruningContentFilterLXML as _PruningFilter
        except ImportError:
            _PruningFilter = PruningContentFilter
    except ImportError as exc:
        raise RuntimeError(
            "crawl4ai is not installed in this Python environment. Run `uv add crawl4ai` first."
        ) from exc

    async def _run() -> list[dict[str, Any]]:
        browser_cfg = BrowserConfig(headless=True, verbose=False)
        md_gen = (
            DefaultMarkdownGenerator(content_filter=_PruningFilter())
            if fit
            else DefaultMarkdownGenerator()
        )
        run_cfg_kwargs: dict[str, Any] = {
            "verbose": False,
            "cache_mode": CacheMode.BYPASS,
            "page_timeout": max(5, int(timeout_sec)) * 1000,
            "markdown_generator": md_gen,
        }
        if wait_for:
            run_cfg_kwargs["wait_for"] = wait_for
        run_cfg = CrawlerRunConfig(**run_cfg_kwargs)

        results: list[dict[str, Any]] = []
        async with AsyncWebCrawler(config=browser_cfg) as crawler:
            for url in urls:
                try:
                    res = await crawler.arun(url=url, config=run_cfg)
                    md_obj = getattr(res, "markdown", None)
                    raw_md = ""
                    fit_md = ""
                    if md_obj is not None:
                        raw_md = str(getattr(md_obj, "raw_markdown", "") or str(md_obj) or "")
                        fit_md = str(getattr(md_obj, "fit_markdown", "") or "")
                    chosen_md = fit_md.strip() if (fit and len(fit_md.strip()) >= 80) else raw_md.strip()
                    metadata = getattr(res, "metadata", None)
                    if not isinstance(metadata, dict):
                        metadata = {}
                    results.append(
                        {
                            "url": str(getattr(res, "url", None) or url),
                            "requested_url": url,
                            "success": bool(getattr(res, "success", False)),
                            "status_code": getattr(res, "status_code", None),
                            "title": _extract_markdown_title(chosen_md, metadata),
                            "markdown": chosen_md,
                            "markdown_mode": "fit" if (fit and chosen_md == fit_md.strip() and chosen_md) else "raw",
                            "error": str(getattr(res, "error_message", "") or ""),
                        }
                    )
                except Exception as exc:
                    results.append(
                        {
                            "url": url,
                            "requested_url": url,
                            "success": False,
                            "status_code": None,
                            "title": "",
                            "markdown": "",
                            "markdown_mode": "fit" if fit else "raw",
                            "error": str(exc),
                        }
                    )
        return results

    return asyncio.run(_run())


def run_web_read(
    urls: list[str],
    *,
    fit: bool = True,
    max_chars: int = 25000,
    timeout_sec: int = 35,
    wait_for: str = "",
    out_dir: Path | None = None,
    crawler_fn: Any = None,
) -> dict[str, Any]:
    deduped_inputs: list[str] = []
    seen_inputs: set[str] = set()
    for raw in urls:
        cleaned = (raw or "").strip()
        if cleaned and cleaned not in seen_inputs:
            seen_inputs.add(cleaned)
            deduped_inputs.append(cleaned)

    valid_urls: list[str] = []
    invalid_records: list[dict[str, Any]] = []
    for raw in deduped_inputs:
        ok, detail = _validate_web_url(raw)
        if ok:
            valid_urls.append(detail)
        else:
            invalid_records.append(
                {
                    "url": raw,
                    "requested_url": raw,
                    "source_domain": "",
                    "success": False,
                    "status_code": None,
                    "title": "",
                    "markdown": "",
                    "markdown_mode": "fit" if fit else "raw",
                    "char_count": 0,
                    "word_count": 0,
                    "truncated": False,
                    "file": "",
                    "error": detail,
                }
            )

    first_host = urlparse(valid_urls[0]).netloc if valid_urls else "web_read"
    target_dir = out_dir or (DEFAULT_RESEARCH_DIR / "web_read" / f"{_today_tag()}_{slugify(first_host)[:42]}")
    pages_dir = target_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)

    crawled: list[dict[str, Any]] = []
    if valid_urls:
        fn = crawler_fn or _crawl_urls_with_crawl4ai
        crawled = fn(valid_urls, fit=fit, timeout_sec=timeout_sec, wait_for=wait_for)

    fetched_at = _utcnow_iso()
    pages: list[dict[str, Any]] = []
    for idx, item in enumerate(crawled, 1):
        final_url = str(item.get("url") or item.get("requested_url") or "")
        domain = (urlparse(final_url).netloc or "").lower()
        md_text = str(item.get("markdown") or "").strip()
        full_len = len(md_text)
        truncated = False
        if max_chars > 0 and full_len > max_chars:
            md_text = md_text[:max_chars].rstrip() + "\n\n[...truncated...]"
            truncated = True
        title = str(item.get("title") or "").strip() or _extract_markdown_title(md_text) or domain or f"page_{idx:02d}"
        success = bool(item.get("success", False))
        word_count = len(re.findall(r"\S+", md_text))
        page_file = ""
        if success and md_text:
            stem = slugify(f"{domain}_{title}")[:64] or f"page_{idx:02d}"
            p_path = pages_dir / f"{idx:02d}_{stem}.md"
            p_path.write_text(
                "\n".join(
                    [
                        f"# {title}",
                        "",
                        f"- **URL:** {final_url}",
                        f"- **Domain:** `{domain}`",
                        f"- **Fetched At (UTC):** {fetched_at}",
                        f"- **Status:** {item.get('status_code')}",
                        f"- **Mode:** `{item.get('markdown_mode') or ('fit' if fit else 'raw')}` · **Words:** {word_count:,} · **Chars:** {full_len:,}",
                        "",
                        "---",
                        "",
                        md_text,
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            page_file = str(p_path)

        pages.append(
            {
                "url": final_url,
                "requested_url": str(item.get("requested_url") or final_url),
                "source_domain": domain,
                "success": success,
                "status_code": item.get("status_code"),
                "title": title,
                "markdown": md_text,
                "markdown_mode": str(item.get("markdown_mode") or ("fit" if fit else "raw")),
                "char_count": full_len,
                "word_count": word_count,
                "truncated": truncated,
                "file": page_file,
                "error": str(item.get("error") or ""),
            }
        )

    pages.extend(invalid_records)
    ok_count = sum(1 for p in pages if p["success"])
    failed_count = len(pages) - ok_count

    payload: dict[str, Any] = {
        "generated_at": fetched_at,
        "mode": "fit" if fit else "raw",
        "max_chars": max_chars,
        "total_urls": len(pages),
        "ok_count": ok_count,
        "failed_count": failed_count,
        "out_dir": str(target_dir),
        "pages": pages,
    }
    json_path = target_dir / "web_read_summary.json"
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        "# Primary-Source Web Research Digest (Crawl4AI)",
        "",
        f"- **Generated (UTC):** {fetched_at} · **Mode:** `{payload['mode']}` · **Pages:** {ok_count} OK / {failed_count} failed",
        "",
    ]
    for idx, p in enumerate(pages, 1):
        md_lines.append(f"## {idx}. {p['title'] or p['url']}")
        md_lines.append(
            f"- **Source:** {p['url']} (`{p['source_domain'] or 'invalid'}`) · **Status:** {p['status_code']} · **Words:** {p['word_count']:,}"
        )
        if p["file"]:
            md_lines.append(f"- **Saved Page:** `{p['file']}`")
        if p["error"]:
            md_lines.append(f"- **Error:** {p['error']}")
        md_lines.append("")
        if p["markdown"]:
            md_lines.append(p["markdown"])
            md_lines.append("")

    md_path = target_dir / "web_read_digest.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    payload["report_md"] = str(md_path)
    payload["report_json"] = str(json_path)
    return payload


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Zero-API-Key YouTube & Short-Form Research Intelligence")
    sub = p.add_subparsers(dest="command", required=True)

    pb = sub.add_parser("breakout", help="Find exact breakout videos via rolling median + post-breakout baseline lift")
    pb.add_argument("channel", help="YouTube @handle, channel URL, or channel ID")
    pb.add_argument("--max-videos", type=int, default=80)
    pb.add_argument("--window", type=int, default=7, help="Rolling median look-back video count (default 7)")
    pb.add_argument("--min-ratio", type=float, default=3.0, help="Breakout ratio threshold vs rolling median (default 3.0)")
    pb.add_argument("--format", dest="fmt", choices=["all", "long", "shorts"], default="all")
    pb.add_argument("--no-enrich", action="store_true", help="Skip per-breakout metadata lookup")
    pb.add_argument("--extract-hooks", action="store_true", help="Also extract 0-20s transcript hook for each breakout")
    pb.add_argument("--lang", default="")
    pb.add_argument("--out-dir", default="")
    pb.add_argument("--json", action="store_true")

    ph = sub.add_parser("hooks", help="Harvest first 15-20s spoken hooks + optional 0-4s opening frame strips")
    ph.add_argument("targets", nargs="+", help="Channel handle/URL and/or specific video URLs")
    ph.add_argument("--channel", default="", help="Optional target studio channel_id for language & rubric context")
    ph.add_argument("--max-videos", type=int, default=40)
    ph.add_argument("--top", type=int, default=10)
    ph.add_argument("--min-outlier", type=float, default=2.0)
    ph.add_argument("--hook-sec", type=float, default=20.0)
    ph.add_argument("--frames", action="store_true", help="Also capture 3-frame opening visual strip (0s, 2s, 4s)")
    ph.add_argument("--lang", default="")
    ph.add_argument("--out-dir", default="")
    ph.add_argument("--json", action="store_true")

    pt = sub.add_parser("thumbs", help="Batch-download YouTube maxres thumbnails + index.csv + optional visual grid")
    pt.add_argument("links", nargs="+", help="Video URLs/IDs, playlist URL, or channel URL/@handle")
    pt.add_argument("--max", dest="max_items", type=int, default=30)
    pt.add_argument("--no-grid", action="store_true")
    pt.add_argument("--out-dir", default="")
    pt.add_argument("--json", action="store_true")

    pr = sub.add_parser("reels", help="Batch-harvest Instagram Reels / TikTok / YouTube Shorts for study")
    pr.add_argument("links", nargs="+", help="One or more Reel / TikTok / Shorts URLs")
    pr.add_argument("--fps", type=float, default=1.0)
    pr.add_argument("--out-dir", default="")
    pr.add_argument("--json", action="store_true")

    pc = sub.add_parser("comments", help="Zero-API-key Audience Psychology & Comment Pulse (Autocomplete + 20s Hooks + Top Comments)")
    pc.add_argument("targets", nargs="*", default=[], help="Search keywords and/or YouTube video URLs/IDs")
    pc.add_argument("--topic", default="", help="Topic keyword to search on YouTube & Autocomplete")
    pc.add_argument("--channel", default="", help="Optional studio channel_id for market language/geo")
    pc.add_argument("--top-videos", type=int, default=4, help="Max top-viewed search videos to sample (default 4)")
    pc.add_argument("--min-views", type=int, default=5000)
    pc.add_argument("--min-duration", type=int, default=120, help="Min video duration in sec (0 to include Shorts)")
    pc.add_argument("--max-comments", type=int, default=12, help="Max clean top-liked comments per video")
    pc.add_argument("--no-hooks", action="store_true", help="Skip 0-20s transcript hook extraction")
    pc.add_argument("--hook-sec", type=float, default=20.0)
    pc.add_argument("--lang", default="")
    pc.add_argument("--geo", default="")
    pc.add_argument("--out-dir", default="")
    pc.add_argument("--json", action="store_true")

    pw = sub.add_parser(
        "web-read",
        aliases=["crawl"],
        help="Read primary-source web articles/reports via local Crawl4AI -> clean Markdown & JSON",
    )
    pw.add_argument("urls", nargs="+", help="One or more http(s):// URLs to crawl and extract")
    pw.add_argument("--raw", action="store_true", help="Keep raw Markdown instead of pruned fit_markdown")
    pw.add_argument("--max-chars", type=int, default=25000, help="Max Markdown chars per page (0 = unlimited, default 25000)")
    pw.add_argument("--timeout", type=int, default=35, help="Per-page timeout in seconds (default 35)")
    pw.add_argument("--wait-for", default="", help="Optional CSS selector to wait for on JS-rendered pages")
    pw.add_argument("--out-dir", default="")
    pw.add_argument("--json", action="store_true")

    return p


def main() -> int:
    _configure_stdio()
    args = build_parser().parse_args()

    if args.command == "breakout":
        res = run_breakout_analysis(
            args.channel,
            max_videos=args.max_videos,
            window=args.window,
            min_ratio=args.min_ratio,
            fmt=args.fmt,
            enrich_neighbors=not args.no_enrich,
            extract_hooks=args.extract_hooks,
            preferred_langs=[args.lang] if args.lang else None,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        tbl = Table(title=f"Breakout Detector: {res['channel_title']} ({res['sample_size']} uploads)")
        tbl.add_column("#", justify="right")
        tbl.add_column("Date")
        tbl.add_column("Views", justify="right")
        tbl.add_column("Roll x", justify="right")
        tbl.add_column("Post Lift", justify="right")
        tbl.add_column("Sustained")
        tbl.add_column("Title")
        for br in res["breakouts"]:
            tbl.add_row(
                str(br["chrono_index"]),
                br.get("upload_date") or "-",
                f"{br['view_count']:,}",
                f"{br['rolling_ratio']}x",
                f"{br['post_baseline_lift']}x" if br["post_baseline_lift"] is not None else "n/a",
                "YES" if br["sustained_new_baseline"] else "One-off",
                br["title"][:60],
            )
        console.print(tbl)
        console.print(f"[green]Report:[/green] {res['report_md']}")
        console.print(f"[green]Chart:[/green]  {res['chart_path']}")
        return 0

    if args.command == "hooks":
        res = run_hooks_harvest(
            args.targets,
            channel_id=args.channel,
            max_videos=args.max_videos,
            top_n=args.top,
            min_outlier=args.min_outlier,
            hook_sec=args.hook_sec,
            capture_frames=args.frames,
            lang=args.lang,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        console.print(f"[green]Extracted {res['count']} hooks[/green] -> {res['report_md']}")
        console.print(f"Patterns: {res['pattern_distribution']}")
        return 0

    if args.command == "thumbs":
        res = run_thumbs_harvest(
            args.links,
            max_items=args.max_items,
            make_grid=not args.no_grid,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        console.print(f"[green]Saved {res['count']} thumbnails[/green] -> {res['out_dir']}")
        if res["grid_jpg"]:
            console.print(f"[green]Grid:[/green] {res['grid_jpg']}")
        return 0

    if args.command == "reels":
        res = run_reels_harvest(
            args.links,
            fps=args.fps,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        console.print(f"[green]Reels harvested:[/green] {res['ok_count']} OK, {res['failed_count']} failed -> {res['out_dir']}")
        console.print(f"[green]Batch CSV:[/green] {res['ideas_csv']}")
        return 0

    if args.command == "comments":
        if not args.targets and not args.topic:
            raise SystemExit("Provide at least one keyword/video URL or --topic '<keyword>'.")
        res = run_comments_pulse(
            args.targets,
            topic=args.topic,
            channel_id=args.channel,
            top_videos=args.top_videos,
            min_views=args.min_views,
            min_duration_sec=args.min_duration,
            max_comments=args.max_comments,
            include_hooks=not args.no_hooks,
            hook_sec=args.hook_sec,
            lang=args.lang,
            geo=args.geo,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        console.print(
            f"[green]Audience Pulse ({res['hl']}-{res['gl']}):[/green] {res['video_count']} videos, {res['total_comments']} clean comments -> {res['report_md']}"
        )
        for cm in res["top_viewer_voices"][:6]:
            console.print(f"  [yellow][{cm['likes']} likes][/yellow] {cm['text'][:140]}")
        return 0

    if args.command in ("web-read", "crawl"):
        res = run_web_read(
            args.urls,
            fit=not args.raw,
            max_chars=args.max_chars,
            timeout_sec=args.timeout,
            wait_for=args.wait_for,
            out_dir=Path(args.out_dir) if args.out_dir else None,
        )
        if args.json:
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0 if res["ok_count"] > 0 else 1
        tbl = Table(title=f"Crawl4AI Web Read ({res['ok_count']} OK / {res['failed_count']} failed)")
        tbl.add_column("#", justify="right")
        tbl.add_column("Status")
        tbl.add_column("Domain")
        tbl.add_column("Words", justify="right")
        tbl.add_column("Title / Error")
        for idx, p in enumerate(res["pages"], 1):
            tbl.add_row(
                str(idx),
                str(p["status_code"] or ("OK" if p["success"] else "ERR")),
                p["source_domain"] or "-",
                f"{p['word_count']:,}",
                (p["title"] if p["success"] else f"ERR: {p['error']}")[:64],
            )
        console.print(tbl)
        console.print(f"[green]Digest:[/green] {res['report_md']}")
        console.print(f"[green]JSON:[/green]   {res['report_json']}")
        return 0 if res["ok_count"] > 0 else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
