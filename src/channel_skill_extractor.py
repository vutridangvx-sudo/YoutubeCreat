#!/usr/bin/env python3
"""
Automated YouTube Channel & Video-to-Skill Extractor (`channel_skill_extractor.py`)

Zero-API-key reverse-engineering engine modeled on the empirical 2-skill creator pattern
(`kichban-*` + `tieu-de-thumb-*`), `Mohcen56/ytb-research-skills` (Winners vs Losers),
and `kelano86/reverse-video` (measured pacing & cut telemetry).

Outputs for any YouTube channel or video list:
  1. `channel_dna_report.json` + `channel_dna_report.md` — Winners vs Losers telemetry,
     transcript pacing DNA (WPM/CPM, sentence length, quote density, hook pattern),
     optional ffmpeg visual cut rhythm, and clean production engine mapping.
  2. `kichban-<slug>/SKILL.md` + `references/cau-truc-va-motif.md` (+ `.zip`)
  3. `tieu-de-thumb-<slug>/SKILL.md` + `references/du-lieu-doi-thu.md` (+ `.zip`)
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import io
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import httpx
import yt_dlp
from PIL import Image, ImageDraw, ImageFont
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from niche_arbitrage_scanner import (  # noqa: E402
    DEFAULT_SKILLS_DIR,
    _configure_stdio,
    _extract_youtube_id,
    _utcnow_iso,
    classify_visual_reproducibility,
    get_market_profile,
    inspect_video_deep,
    slugify,
)

DEFAULT_EXTRACTIONS_DIR = REPO_ROOT / "runs" / "_lab" / "skill_extractions"
console = Console()

_TITLE_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "what", "when", "where", "which",
    "into", "about", "your", "their", "they", "have", "been", "will", "were", "was", "are",
    "how", "why", "who", "you", "cua", "nhung", "cac", "trong", "cho", "voi", "khi", "sau",
    "yang", "dan", "dari", "untuk", "pada", "ini", "itu", "atau", "dengan", "di", "ke",
}


# ---------------------------------------------------------------------------
# 1. Channel Upload Harvesting & Winners vs Losers Analysis
# ---------------------------------------------------------------------------


def fetch_channel_uploads_detailed(channel_url: str, max_videos: int = 24) -> dict[str, Any]:
    raw_url = (channel_url or "").strip().rstrip("/")
    if not raw_url:
        return {"channel_title": "", "channel_url": "", "subs": 0, "uploads": []}

    target_url = raw_url if raw_url.endswith(("/videos", "/shorts", "/streams")) else f"{raw_url}/videos"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "playlistend": max_videos,
    }
    uploads: list[dict[str, Any]] = []
    subs = 0
    channel_title = ""
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False) or {}
            subs = int(info.get("channel_follower_count") or 0)
            channel_title = info.get("title") or info.get("channel") or ""
            for e in info.get("entries") or []:
                if not e or not e.get("id"):
                    continue
                uploads.append(
                    {
                        "id": e["id"],
                        "url": f"https://www.youtube.com/watch?v={e['id']}",
                        "title": e.get("title") or "",
                        "view_count": int(e.get("view_count") or 0),
                        "duration_sec": int(e.get("duration") or 0),
                    }
                )
    except Exception as exc:
        console.print(f"[yellow]Channel upload fetch warning ({raw_url}): {exc}[/yellow]")

    return {
        "channel_title": channel_title,
        "channel_url": raw_url,
        "subs": subs,
        "uploads": uploads,
    }


def _tokenize_title_meaningful(title: str) -> list[str]:
    low = (title or "").lower()
    tokens = re.findall(r"[a-zA-Z0-9À-ỹ\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]{2,}", low)
    return [t for t in tokens if t not in _TITLE_STOPWORDS]


def analyze_winners_vs_losers(uploads: list[dict[str, Any]], subs: int = 0) -> dict[str, Any]:
    valid = [u for u in (uploads or []) if int(u.get("view_count") or 0) > 0]
    if not valid:
        return {
            "sample_size": 0,
            "subs": subs,
            "median_views": 0,
            "median_duration_min": 0.0,
            "winners": [],
            "losers": [],
            "winner_avg_views": 0,
            "loser_avg_views": 0,
            "winner_median_duration_min": 0.0,
            "loser_median_duration_min": 0.0,
            "duration_lift_ratio": 1.0,
            "winning_tokens": [],
            "structural_title_patterns": {
                "has_number_pct": 0.0,
                "has_brackets_pct": 0.0,
                "has_question_pct": 0.0,
                "has_separator_pct": 0.0,
            },
        }

    ranked = sorted(valid, key=lambda x: int(x.get("view_count") or 0), reverse=True)
    views_all = [int(u["view_count"]) for u in ranked]
    durs_all = [int(u.get("duration_sec") or 0) for u in ranked if int(u.get("duration_sec") or 0) > 0]

    median_views = int(statistics.median(views_all))
    median_dur_min = round((statistics.median(durs_all) / 60.0), 1) if durs_all else 0.0

    n = len(ranked)
    top_k = max(min(3, n), n // 4)
    winners = [u for u in ranked if int(u["view_count"]) >= max(1, int(median_views * 1.8))]
    if len(winners) < top_k:
        winners = ranked[:top_k]

    winner_ids = {u["id"] for u in winners}
    remaining = [u for u in ranked if u["id"] not in winner_ids]
    if len(remaining) >= 3:
        bot_k = max(3, n // 4)
        losers = remaining[-bot_k:]
    elif remaining:
        losers = remaining
    else:
        losers = ranked[-max(1, min(2, n)) :]

    win_views = [int(u["view_count"]) for u in winners]
    lose_views = [int(u["view_count"]) for u in losers]
    win_avg = int(round(sum(win_views) / max(len(win_views), 1)))
    lose_avg = int(round(sum(lose_views) / max(len(lose_views), 1)))

    win_durs = [int(u.get("duration_sec") or 0) for u in winners if int(u.get("duration_sec") or 0) > 0]
    lose_durs = [int(u.get("duration_sec") or 0) for u in losers if int(u.get("duration_sec") or 0) > 0]
    win_dur_min = round((statistics.median(win_durs) / 60.0), 1) if win_durs else median_dur_min
    lose_dur_min = round((statistics.median(lose_durs) / 60.0), 1) if lose_durs else median_dur_min

    duration_lift_ratio = round(win_avg / max(lose_avg, 1), 2)

    win_counter: collections.Counter[str] = collections.Counter()
    lose_counter: collections.Counter[str] = collections.Counter()
    for u in winners:
        win_counter.update(set(_tokenize_title_meaningful(u.get("title") or "")))
    for u in losers:
        lose_counter.update(set(_tokenize_title_meaningful(u.get("title") or "")))

    scored_tokens: list[tuple[str, int, int, float]] = []
    for tok, w_cnt in win_counter.items():
        l_cnt = lose_counter.get(tok, 0)
        lift = round((w_cnt / max(len(winners), 1)) / max(l_cnt / max(len(losers), 1), 0.1), 2)
        if w_cnt >= 2 or (len(winners) <= 3 and w_cnt >= 1 and l_cnt == 0):
            scored_tokens.append((tok, w_cnt, l_cnt, lift))
    scored_tokens.sort(key=lambda x: (x[1] - x[2], x[3]), reverse=True)
    winning_tokens = [
        {"token": t, "winner_hits": wc, "loser_hits": lc, "lift": lf}
        for t, wc, lc, lf in scored_tokens[:12]
    ]

    def _pct(pred) -> float:
        return round(100.0 * sum(1 for u in winners if pred(u.get("title") or "")) / max(len(winners), 1), 1)

    patterns = {
        "has_number_pct": _pct(lambda s: bool(re.search(r"\d", s))),
        "has_brackets_pct": _pct(lambda s: bool(re.search(r"[【】\[\]\(\)]", s))),
        "has_question_pct": _pct(lambda s: ("?" in s or "？" in s)),
        "has_separator_pct": _pct(lambda s: any(sep in s for sep in ("|", ":", "—", "｜"))),
    }

    enriched_winners = [
        {**u, "outlier_vs_channel": round(int(u["view_count"]) / max(median_views, 1), 2)}
        for u in winners
    ]
    enriched_losers = [
        {**u, "outlier_vs_channel": round(int(u["view_count"]) / max(median_views, 1), 2)}
        for u in losers
    ]

    return {
        "sample_size": n,
        "subs": subs,
        "median_views": median_views,
        "median_duration_min": median_dur_min,
        "winners": enriched_winners,
        "losers": enriched_losers,
        "winner_avg_views": win_avg,
        "loser_avg_views": lose_avg,
        "winner_median_duration_min": win_dur_min,
        "loser_median_duration_min": lose_dur_min,
        "duration_lift_ratio": duration_lift_ratio,
        "winning_tokens": winning_tokens,
        "structural_title_patterns": patterns,
    }


# ---------------------------------------------------------------------------
# 2. Single-Request Anti-429 Transcript Extraction & DNA Measurement
# ---------------------------------------------------------------------------


def _parse_json3_payload(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], str]:
    segments: list[dict[str, Any]] = []
    chunks: list[str] = []
    for ev in payload.get("events") or []:
        segs = ev.get("segs") or []
        line = "".join((s.get("utf8") or "") for s in segs).replace("\n", " ").strip()
        if not line:
            continue
        start_sec = round(float(ev.get("tStartMs") or 0) / 1000.0, 2)
        segments.append({"start_sec": start_sec, "text": line})
        chunks.append(line)
    return segments, " ".join(chunks).strip()


def _parse_vtt_or_xml_payload(text: str, ext: str) -> tuple[list[dict[str, Any]], str]:
    if ext in ("srv1", "ttml", "xml"):
        try:
            root = ET.fromstring(text)
            lines = ["".join(el.itertext()).strip() for el in root.iter() if el.tag.endswith(("text", "p")) and (el.text or list(el))]
            clean = [re.sub(r"\s+", " ", ln).strip() for ln in lines if ln.strip()]
            return [{"start_sec": 0.0, "text": c} for c in clean], " ".join(clean)
        except Exception:
            pass
    # VTT fallback
    lines = []
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("WEBVTT") or "-->" in s or s.isdigit():
            continue
        s = re.sub(r"<[^>]+>", "", s).strip()
        if s and (not lines or lines[-1] != s):
            lines.append(s)
    return [{"start_sec": 0.0, "text": ln} for ln in lines], " ".join(lines)


def fetch_single_json3_transcript(
    video_url: str,
    preferred_langs: list[str] | None = None,
) -> dict[str, Any]:
    vid = _extract_youtube_id(video_url)
    url = f"https://www.youtube.com/watch?v={vid}" if not video_url.startswith("http") else video_url
    ydl_opts = {"quiet": True, "no_warnings": True, "skip_download": True, "ignoreerrors": True}
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False) or {}
    except Exception as exc:
        return {"available": False, "video_id": vid, "reason": f"metadata error: {exc}"}

    sub_sources = [("manual", info.get("subtitles") or {}), ("auto", info.get("automatic_captions") or {})]
    chosen_key = ""
    chosen_tracks: list[dict[str, Any]] = []
    source_kind = "none"

    pref_order = [p.lower() for p in (preferred_langs or []) if p] + ["en", "ja", "id", "vi", "es", "ko"]

    for kind, cap_map in sub_sources:
        if not cap_map:
            continue
        keys = list(cap_map.keys())
        orig_keys = [k for k in keys if k.endswith("-orig")]
        pick = ""
        for p in pref_order:
            if f"{p}-orig" in orig_keys:
                pick = f"{p}-orig"
                break
            if p in cap_map:
                pick = p
                break
        if not pick and orig_keys:
            pick = orig_keys[0]
        if not pick and keys:
            pick = keys[0]
        if pick:
            chosen_key = pick
            chosen_tracks = cap_map[pick] or []
            source_kind = kind
            break

    if not chosen_tracks:
        return {
            "available": False,
            "video_id": vid,
            "duration_sec": int(info.get("duration") or 0),
            "reason": "no subtitle or automatic caption tracks found",
        }

    track = None
    for ext in ("json3", "vtt", "srv1"):
        track = next((t for t in chosen_tracks if t.get("ext") == ext and t.get("url")), None)
        if track:
            break
    if not track:
        return {
            "available": False,
            "video_id": vid,
            "duration_sec": int(info.get("duration") or 0),
            "reason": "no supported json3/vtt/srv1 track URL",
        }

    ext = track.get("ext", "json3")
    try:
        resp = httpx.get(
            track["url"],
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"},
            timeout=10.0,
            follow_redirects=True,
        )
        if resp.status_code != 200:
            return {
                "available": False,
                "video_id": vid,
                "language": chosen_key,
                "duration_sec": int(info.get("duration") or 0),
                "reason": f"HTTP {resp.status_code} fetching single caption track",
            }
        if ext == "json3":
            segments, full_text = _parse_json3_payload(resp.json())
        else:
            segments, full_text = _parse_vtt_or_xml_payload(resp.text, ext)
    except Exception as exc:
        return {
            "available": False,
            "video_id": vid,
            "language": chosen_key,
            "duration_sec": int(info.get("duration") or 0),
            "reason": f"caption fetch exception: {exc}",
        }

    return {
        "available": bool(full_text),
        "video_id": vid,
        "title": info.get("title") or "",
        "duration_sec": int(info.get("duration") or 0),
        "language": chosen_key,
        "source_kind": source_kind,
        "chapters": info.get("chapters") or [],
        "description_excerpt": (info.get("description") or "")[:1200],
        "segments": segments,
        "full_text": full_text,
    }


def _fmt_mmss(sec: float) -> str:
    s = max(0, int(round(sec)))
    m, rem = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{rem:02d}" if h else f"{m:02d}:{rem:02d}"


def save_transcript_artifacts(
    raw_transcripts: list[dict[str, Any]],
    out_root: Path,
) -> list[dict[str, Any]]:
    """Persist full timestamped transcripts (`_timed.txt` + `.json`) for deep narrative dissection."""
    tr_dir = Path(out_root) / "transcripts"
    tr_dir.mkdir(parents=True, exist_ok=True)
    saved: list[dict[str, Any]] = []

    for tr in raw_transcripts or []:
        if not tr.get("available"):
            continue
        vid = str(tr.get("video_id") or "video").strip()
        segments = tr.get("segments") or []

        # Group short caption events into readable ~6s / ~140-char timestamped lines
        grouped_lines: list[str] = []
        buf_text: list[str] = []
        buf_start: float | None = None
        for seg in segments:
            txt = str(seg.get("text") or "").strip()
            if not txt:
                continue
            st = float(seg.get("start_sec") or 0.0)
            if buf_start is not None and buf_text and (st - buf_start >= 6.0 or len(" ".join(buf_text)) >= 120):
                grouped_lines.append(f"[{_fmt_mmss(buf_start)}] {' '.join(buf_text)}")
                buf_text = []
                buf_start = None
            if buf_start is None:
                buf_start = st
            buf_text.append(txt)
            if txt.endswith((".", "!", "?", "。", "！", "？")) and (st - buf_start >= 4.0 or len(" ".join(buf_text)) >= 60):
                grouped_lines.append(f"[{_fmt_mmss(buf_start)}] {' '.join(buf_text)}")
                buf_text = []
                buf_start = None
        if buf_text and buf_start is not None:
            grouped_lines.append(f"[{_fmt_mmss(buf_start)}] {' '.join(buf_text)}")

        header = [
            f"# {tr.get('title', vid)} ({vid})",
            f"# Language: {tr.get('language', '')} | Duration: {_fmt_mmss(float(tr.get('duration_sec') or 0))}",
        ]
        chapters = tr.get("chapters") or []
        if chapters:
            header.append("# Chapters: " + " | ".join(f"{_fmt_mmss(float(c.get('start_time') or 0))} {c.get('title', '')}" for c in chapters))
        header.append("")

        timed_path = tr_dir / f"{vid}_timed.txt"
        timed_path.write_text("\n".join(header + grouped_lines) + "\n", encoding="utf-8")

        json_path = tr_dir / f"{vid}.json"
        json_payload = {
            "video_id": vid,
            "title": tr.get("title", ""),
            "language": tr.get("language", ""),
            "duration_sec": tr.get("duration_sec", 0),
            "chapters": chapters,
            "segments": segments,
            "full_text": tr.get("full_text", ""),
        }
        json_path.write_text(json.dumps(json_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        saved.append(
            {
                "video_id": vid,
                "timed_txt_path": str(timed_path),
                "json_path": str(json_path),
            }
        )
    return saved


def measure_transcript_dna(
    full_text: str,
    duration_sec: int,
    segments: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    text = re.sub(r"\s+", " ", (full_text or "")).strip()
    if not text:
        return {
            "word_count": 0,
            "char_count": 0,
            "is_cjk_heavy": False,
            "units_per_min": 0.0,
            "unit_label": "words/min",
            "sentence_count": 0,
            "avg_words_per_sentence": 0.0,
            "quote_count": 0,
            "hook_pattern": "unknown",
            "hook_snippet": "",
        }

    word_count = len(text.split())
    no_space = re.sub(r"\s+", "", text)
    char_count = len(no_space)
    cjk_chars = len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", no_space))
    is_cjk_heavy = (cjk_chars / max(char_count, 1)) > 0.20

    dur_min = max(duration_sec / 60.0, 0.5)
    if is_cjk_heavy:
        units_per_min = round(char_count / dur_min, 1)
        unit_label = "chars/min"
    else:
        units_per_min = round(word_count / dur_min, 1)
        unit_label = "words/min"

    raw_sentences = [s.strip() for s in re.split(r"[.!?。！？]+", text) if s.strip()]
    sentence_count = max(1, len(raw_sentences))
    if is_cjk_heavy:
        avg_len = round(char_count / sentence_count, 1)
    else:
        avg_len = round(word_count / sentence_count, 1)

    quote_matches = re.findall(r'("[^"]{2,}"|“[^”]{2,}”|「[^」]{2,}」|『[^』]{2,}』)', text)
    quote_count = len(quote_matches)

    if segments:
        hook_segs = [s.get("text", "") for s in segments if float(s.get("start_sec") or 0) <= 45.0]
        hook_raw = " ".join(hook_segs).strip() or text
    else:
        hook_raw = text

    if is_cjk_heavy:
        hook_snippet = re.sub(r"\s+", "", hook_raw)[:80]
    else:
        hook_snippet = " ".join(hook_raw.split()[:35])

    hook_low = hook_raw[:450].lower()
    if "?" in hook_raw[:300] or "？" in hook_raw[:300] or any(w in hook_low for w in ("why ", "how ", "what if", "なぜ", "mengapa", "tại sao")):
        hook_pattern = "question_paradox"
    elif re.search(r"\b\d{2,}|\d+%|\$\d+|年|億|万|juta|miliar|tỷ\b", hook_low):
        hook_pattern = "shocking_stat"
    elif any(w in hook_low for w in ("imagine", "picture this", "năm ", "year ", "in 19", "in 20", "pada tahun", "当時")):
        hook_pattern = "cold_open_scene"
    else:
        hook_pattern = "direct_statement"

    return {
        "word_count": word_count,
        "char_count": char_count,
        "is_cjk_heavy": is_cjk_heavy,
        "units_per_min": units_per_min,
        "unit_label": unit_label,
        "sentence_count": sentence_count,
        "avg_words_per_sentence": avg_len,
        "quote_count": quote_count,
        "hook_pattern": hook_pattern,
        "hook_snippet": hook_snippet,
    }


# ---------------------------------------------------------------------------
# 3. Optional FFmpeg Cut Pacing Probe
# ---------------------------------------------------------------------------


def probe_visual_cut_pacing(video_url: str, sample_seconds: int = 75) -> dict[str, Any]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return {"available": False, "reason": "ffmpeg not found on PATH"}

    with tempfile.TemporaryDirectory() as tmp:
        out_tmpl = str(Path(tmp) / "sample.%(ext)s")
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "worstvideo[height<=360]/worst",
            "outtmpl": out_tmpl,
            "download_ranges": yt_dlp.utils.download_range_func(None, [(0, sample_seconds)]),
            "force_keyframes_at_cuts": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video_url])
        except Exception as exc:
            return {"available": False, "reason": f"sample clip download error: {exc}"}

        clips = [p for p in Path(tmp).glob("sample.*") if p.is_file()]
        if not clips:
            return {"available": False, "reason": "no sample clip produced"}

        cmd = [
            ffmpeg_bin,
            "-hide_banner",
            "-i",
            str(clips[0]),
            "-vf",
            "select='gt(scene,0.30)',showinfo",
            "-f",
            "null",
            "-",
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=False)
        except Exception as exc:
            return {"available": False, "reason": f"ffmpeg scene probe error: {exc}"}

        pts_matches = re.findall(r"pts_time:([0-9.]+)", proc.stderr or "")
        cuts = len(pts_matches)
        mins = max(sample_seconds / 60.0, 0.5)
        cuts_per_min = round(cuts / mins, 1)
        avg_shot_sec = round(sample_seconds / max(cuts + 1, 1), 2)
        return {
            "available": True,
            "sample_seconds": sample_seconds,
            "cuts_detected": cuts,
            "cuts_per_minute": cuts_per_min,
            "avg_shot_sec": avg_shot_sec,
        }


def _load_pil_font(size: int = 18) -> ImageFont.ImageFont | ImageFont.FreeTypeFont:
    candidates = [
        REPO_ROOT / "assets" / "fonts" / "BeVietnamPro-Bold.ttf",
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\segoeui.ttf"),
    ]
    for fp in candidates:
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                pass
    return ImageFont.load_default()


def extract_visual_contact_sheet(
    video_url: str,
    out_jpg: Path,
    grid_cols: int = 4,
    grid_rows: int = 4,
    cut_sample_seconds: int = 120,
    meta_label: str = "",
) -> dict[str, Any]:
    """Download lightweight low-res stream once, probe cut rhythm, and stitch a 4x4 visual contact sheet."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin:
        return {"available": False, "reason": "ffmpeg not found on PATH"}

    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        out_tmpl = str(Path(tmp) / "vid.%(ext)s")
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "format": "worstvideo[height<=480][ext=mp4]/worstvideo[height<=480]/worst[ext=mp4]/worst",
            "outtmpl": out_tmpl,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([video_url])
        except Exception as exc:
            return {"available": False, "reason": f"video stream download error: {exc}"}

        clips = [p for p in Path(tmp).glob("vid.*") if p.is_file()]
        if not clips:
            return {"available": False, "reason": "no video clip downloaded"}
        clip_path = clips[0]

        dur_sec = 0.0
        if ffprobe_bin:
            try:
                pr = subprocess.run(
                    [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(clip_path)],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    check=False,
                )
                dur_sec = float((pr.stdout or "").strip() or 0)
            except Exception:
                dur_sec = 0.0
        if dur_sec <= 1.0:
            dur_sec = 180.0

        # Measure real cut rhythm on first N seconds
        probe_dur = max(15.0, min(float(cut_sample_seconds), dur_sec))
        cmd_cuts = [
            ffmpeg_bin,
            "-hide_banner",
            "-t",
            f"{probe_dur:.1f}",
            "-i",
            str(clip_path),
            "-vf",
            "select='gt(scene,0.28)',showinfo",
            "-f",
            "null",
            "-",
        ]
        try:
            proc_cuts = subprocess.run(cmd_cuts, capture_output=True, text=True, timeout=60, check=False)
            pts_matches = re.findall(r"pts_time:([0-9.]+)", proc_cuts.stderr or "")
        except Exception:
            pts_matches = []
        cuts = len(pts_matches)
        cuts_per_min = round(cuts / max(probe_dur / 60.0, 0.25), 1)
        avg_shot_sec = round(probe_dur / max(cuts + 1, 1), 2)

        # Sample frames across 3% .. 95% of video
        n_frames = max(1, grid_cols * grid_rows)
        start_t = max(1.0, dur_sec * 0.03)
        end_t = max(start_t + 2.0, dur_sec * 0.95)
        step_t = (end_t - start_t) / max(n_frames - 1, 1)

        cell_w, cell_h = 480, 270
        header_h = 54
        sheet = Image.new("RGB", (grid_cols * cell_w, header_h + grid_rows * cell_h), (18, 20, 24))
        draw = ImageDraw.Draw(sheet)
        f_head = _load_pil_font(20)
        f_badge = _load_pil_font(16)

        title_txt = (meta_label or video_url)[:72]
        stats_txt = f"Dur: {_fmt_mmss(dur_sec)} | {cuts_per_min} cuts/min (~{avg_shot_sec}s/shot)"
        draw.text((16, 14), f"{title_txt}   [{stats_txt}]", fill=(242, 244, 248), font=f_head)

        extracted_count = 0
        for idx in range(n_frames):
            ts = min(end_t, start_t + idx * step_t)
            frame_p = Path(tmp) / f"f_{idx:02d}.jpg"
            cmd_f = [
                ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{ts:.2f}",
                "-i",
                str(clip_path),
                "-frames:v",
                "1",
                "-vf",
                f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:color=121418",
                "-y",
                str(frame_p),
            ]
            subprocess.run(cmd_f, capture_output=True, text=True, timeout=20, check=False)
            col = idx % grid_cols
            row = idx // grid_cols
            x0 = col * cell_w
            y0 = header_h + row * cell_h
            if frame_p.exists() and frame_p.stat().st_size > 0:
                with Image.open(frame_p) as im:
                    sheet.paste(im.convert("RGB"), (x0, y0))
                extracted_count += 1
            # Timestamp badge
            ts_lbl = _fmt_mmss(ts)
            draw.rectangle([x0 + 8, y0 + 8, x0 + 78, y0 + 32], fill=(12, 14, 18))
            draw.text((x0 + 14, y0 + 10), ts_lbl, fill=(255, 214, 70), font=f_badge)

        sheet.save(out_jpg, format="JPEG", quality=88)

    return {
        "available": extracted_count > 0,
        "contact_sheet_path": str(out_jpg),
        "frames_extracted": extracted_count,
        "duration_sec": round(dur_sec, 1),
        "sample_seconds": int(round(probe_dur)),
        "cuts_detected": cuts,
        "cuts_per_minute": cuts_per_min,
        "avg_shot_sec": avg_shot_sec,
    }


def build_thumbnail_comparison_sheet(
    winners: list[dict[str, Any]],
    losers: list[dict[str, Any]],
    out_jpg: Path,
    channel_title: str = "",
) -> dict[str, Any]:
    """Download actual Winner vs Loser YouTube thumbnails and stitch a labeled comparison board."""
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    win_pick = list(winners or [])[:3]
    lose_pick = list(losers or [])[:3]
    cols = 3
    cell_w, cell_h = 480, 270
    cap_h = 48
    row_banner = 36
    header_h = 48
    total_w = cols * cell_w
    total_h = header_h + 2 * (row_banner + cell_h + cap_h)

    board = Image.new("RGB", (total_w, total_h), (20, 22, 26))
    draw = ImageDraw.Draw(board)
    f_title = _load_pil_font(20)
    f_small = _load_pil_font(15)

    draw.text((16, 12), f"THUMBNAIL BENCHMARK: {channel_title[:48]} (TOP WINNERS vs BOTTOM LOSERS)", fill=(245, 245, 245), font=f_title)

    downloaded = 0
    for r_idx, (grp_lbl, grp_color, rows) in enumerate([
        ("TOP WINNERS (HIGH VIEWS / HIGH OUTLIER)", (52, 199, 89), win_pick),
        ("BOTTOM LOSERS (LOW VIEWS / LOW OUTLIER)", (255, 69, 58), lose_pick),
    ]):
        y_top = header_h + r_idx * (row_banner + cell_h + cap_h)
        draw.rectangle([0, y_top, total_w, y_top + row_banner], fill=(28, 31, 37))
        draw.text((16, y_top + 8), grp_lbl, fill=grp_color, font=f_title)

        y_img = y_top + row_banner
        for c_idx in range(cols):
            x0 = c_idx * cell_w
            if c_idx >= len(rows):
                continue
            item = rows[c_idx]
            vid = str(item.get("id") or "").strip()
            views = int(item.get("view_count") or 0)
            ratio = item.get("outlier_vs_channel", 1.0)
            title_short = str(item.get("title") or "")[:44]

            img_loaded = None
            for variant in ("hqdefault.jpg", "mqdefault.jpg"):
                try:
                    resp = httpx.get(f"https://i.ytimg.com/vi/{vid}/{variant}", timeout=10.0, follow_redirects=True)
                    if resp.status_code == 200 and len(resp.content) > 1000:
                        with Image.open(io.BytesIO(resp.content)) as im:
                            img_loaded = im.convert("RGB").resize((cell_w, cell_h), Image.Resampling.LANCZOS)
                        break
                except Exception:
                    continue

            if img_loaded is not None:
                board.paste(img_loaded, (x0, y_img))
                draw.rectangle([x0, y_img, x0 + cell_w - 1, y_img + cell_h - 1], outline=grp_color, width=3)
                downloaded += 1

            draw.rectangle([x0 + 8, y_img + 8, x0 + 185, y_img + 32], fill=(12, 14, 18))
            draw.text((x0 + 14, y_img + 10), f"{views:,} views ({ratio}x)", fill=grp_color, font=f_small)
            draw.text((x0 + 10, y_img + cell_h + 10), f"[{vid}] {title_short}", fill=(220, 224, 232), font=f_small)

    board.save(out_jpg, format="JPEG", quality=88)
    return {
        "available": downloaded > 0,
        "thumbnail_sheet_path": str(out_jpg),
        "thumbnails_downloaded": downloaded,
    }


# ---------------------------------------------------------------------------
# 4. Twin-Skill Generator (kichban-<slug> + tieu-de-thumb-<slug>)
# ---------------------------------------------------------------------------


def _build_channel_dna_report(
    channel_url: str = "",
    video_urls: list[str] | None = None,
    max_videos: int = 20,
    top_transcripts: int = 2,
    probe_cuts: bool = False,
    out_dir: Path | None = None,
    target_market: str = "ja",
    slug: str = "",
    extract_visuals: bool = False,
    extract_thumbnails: bool = False,
) -> dict[str, Any]:
    uploads: list[dict[str, Any]] = []
    subs = 0
    channel_title = ""
    resolved_channel_url = channel_url.strip()

    if resolved_channel_url:
        ch_data = fetch_channel_uploads_detailed(resolved_channel_url, max_videos=max_videos)
        channel_title = ch_data["channel_title"]
        subs = ch_data["subs"]
        uploads = ch_data["uploads"]
    elif video_urls:
        for v_url in video_urls:
            deep = inspect_video_deep(v_url)
            if not deep.get("id"):
                continue
            if not channel_title and deep.get("channel"):
                channel_title = deep["channel"]
            if not subs and deep.get("channel_follower_count"):
                subs = int(deep["channel_follower_count"])
            if not resolved_channel_url and deep.get("channel_url"):
                resolved_channel_url = deep["channel_url"]
            uploads.append(
                {
                    "id": deep["id"],
                    "url": deep["url"],
                    "title": deep.get("title") or "",
                    "view_count": int(deep.get("view_count") or 0),
                    "duration_sec": int(deep.get("duration_sec") or 0),
                }
            )

    wvl = analyze_winners_vs_losers(uploads, subs=subs)
    winners = wvl.get("winners") or []
    losers = wvl.get("losers") or []

    resolved_out_root: Path | None = None
    if out_dir is not None:
        lang_code = (target_market or "ja").strip().lower().split("-")[0]
        b_slug = slugify((slug or "").strip() or f"{channel_title or 'channel'}-{lang_code}", max_len=40)
        resolved_out_root = Path(out_dir) / b_slug
        resolved_out_root.mkdir(parents=True, exist_ok=True)

    transcript_dnas: list[dict[str, Any]] = []
    raw_transcripts: list[dict[str, Any]] = []
    for w in winners[: max(0, top_transcripts)]:
        tr = fetch_single_json3_transcript(w["url"])
        if tr.get("available"):
            raw_transcripts.append(tr)
            dna = measure_transcript_dna(
                tr["full_text"],
                duration_sec=int(tr.get("duration_sec") or w.get("duration_sec") or 600),
                segments=tr.get("segments"),
            )
            transcript_dnas.append(
                {
                    "video_id": w["id"],
                    "title": w["title"],
                    "language": tr.get("language", ""),
                    **dna,
                }
            )

    transcript_files: list[dict[str, Any]] = []
    if resolved_out_root is not None and raw_transcripts:
        transcript_files = save_transcript_artifacts(raw_transcripts, resolved_out_root)
        by_vid = {f["video_id"]: f for f in transcript_files}
        for td in transcript_dnas:
            if td["video_id"] in by_vid:
                td["transcript_timed_file"] = by_vid[td["video_id"]]["timed_txt_path"]
                td["transcript_json_file"] = by_vid[td["video_id"]]["json_path"]

    visual_pacing = None
    visual_contact_sheet_path = ""
    if winners and extract_visuals and resolved_out_root is not None:
        vid0 = winners[0]
        sheet_p = resolved_out_root / f"visual_contact_sheet_{vid0['id']}.jpg"
        visual_pacing = extract_visual_contact_sheet(
            vid0["url"],
            sheet_p,
            meta_label=f"{vid0['id']} | {vid0.get('title', '')[:48]}",
        )
        if visual_pacing.get("available"):
            visual_contact_sheet_path = str(sheet_p)
    elif probe_cuts and winners:
        visual_pacing = probe_visual_cut_pacing(winners[0]["url"])

    thumbnail_sheet_path = ""
    if extract_thumbnails and resolved_out_root is not None and (winners or losers):
        th_p = resolved_out_root / "thumbnail_winners_vs_losers.jpg"
        th_res = build_thumbnail_comparison_sheet(winners, losers, th_p, channel_title=channel_title or "Channel")
        if th_res.get("available"):
            thumbnail_sheet_path = str(th_p)

    sample_blob = " ".join(u.get("title") or "" for u in winners[:5])
    median_dur_sec = int(round((wvl.get("winner_median_duration_min") or 15.0) * 60))
    visual_cls = classify_visual_reproducibility(sample_blob, duration_sec=median_dur_sec)

    avg_sent_len = (
        round(sum(t["avg_words_per_sentence"] for t in transcript_dnas) / len(transcript_dnas), 1)
        if transcript_dnas
        else 18.0
    )
    avg_quotes = (
        int(round(sum(t["quote_count"] for t in transcript_dnas) / len(transcript_dnas)))
        if transcript_dnas
        else 12
    )
    dominant_hook = transcript_dnas[0]["hook_pattern"] if transcript_dnas else "question_paradox"

    return {
        "generated_at": _utcnow_iso(),
        "channel_title": channel_title or "Reference Channel",
        "channel_url": resolved_channel_url,
        "subs": subs,
        "winners_vs_losers": wvl,
        "transcript_dnas": transcript_dnas,
        "transcript_files": transcript_files,
        "avg_sentence_length": avg_sent_len,
        "avg_quote_count": avg_quotes,
        "dominant_hook_pattern": dominant_hook,
        "visual_pacing": visual_pacing,
        "visual_contact_sheet_path": visual_contact_sheet_path,
        "thumbnail_sheet_path": thumbnail_sheet_path,
        "visual_classification": visual_cls,
    }


def render_channel_dna_markdown(report: dict[str, Any]) -> str:
    wvl = report.get("winners_vs_losers") or {}
    vis = report.get("visual_classification") or {}
    lines: list[str] = [
        f"# Channel DNA Extraction Report — {report.get('channel_title', '')}",
        "",
        f"- **Generated at:** `{report.get('generated_at', '')}`",
        f"- **Channel URL:** {report.get('channel_url', 'N/A')}",
        f"- **Subscribers:** `{int(report.get('subs') or 0):,}` | **Sample Videos:** `{wvl.get('sample_size', 0)}`",
        f"- **Median Views:** `{int(wvl.get('median_views') or 0):,}` | **Winner Avg Views:** `{int(wvl.get('winner_avg_views') or 0):,}` (`{wvl.get('duration_lift_ratio', 1.0)}x` vs Losers)",
        f"- **Duration Proof:** Winners median `{wvl.get('winner_median_duration_min', 0)} min` vs Losers median `{wvl.get('loser_median_duration_min', 0)} min`",
        f"- **Clean Production Engine:** `{vis.get('production_mode', '')}` → `{vis.get('pipeline_engine', '')}`",
    ]
    if report.get("visual_contact_sheet_path"):
        lines.append(f"- **Visual Contact Sheet (Inspect with `read_file`):** `{report['visual_contact_sheet_path']}`")
    if report.get("thumbnail_sheet_path"):
        lines.append(f"- **Thumbnail Comparison (Inspect with `read_file`):** `{report['thumbnail_sheet_path']}`")

    lines.extend([
        "",
        "## Transcript DNA",
        f"- **Dominant Hook Pattern:** `{report.get('dominant_hook_pattern', 'question_paradox')}`",
        f"- **Avg Sentence Length:** `{report.get('avg_sentence_length', 18.0)}` | **Avg Quote/Dialogue Spans:** `{report.get('avg_quote_count', 0)}`",
    ])
    for td in report.get("transcript_dnas") or []:
        t_ref = f" | transcript=`{td['transcript_timed_file']}`" if td.get("transcript_timed_file") else ""
        lines.append(
            f"- `{td['video_id']}` ({td['language']}): `{td['word_count']}` words / `{td['char_count']}` chars, "
            f"`{td['units_per_min']} {td['unit_label']}`, `hook={td['hook_pattern']}`{t_ref}"
        )
    if report.get("visual_pacing") and report["visual_pacing"].get("available"):
        vp = report["visual_pacing"]
        lines.append(f"- **Visual Cut Rhythm:** `{vp['cuts_per_minute']} cuts/min` (~`{vp['avg_shot_sec']}s/shot`)")

    lines.extend(["", "## Winners vs Losers", "", "| Group | Title | Views | Duration (m) | Outlier vs Median |", "|---|---|---:|---:|---:|"])
    for grp, rows in (("WINNER", wvl.get("winners") or []), ("LOSER", wvl.get("losers") or [])):
        for r in rows[:6]:
            t_clean = str(r.get("title") or "").replace("|", "/")
            dur_m = round(int(r.get("duration_sec") or 0) / 60.0, 1)
            lines.append(
                f"| `{grp}` | {t_clean} | {int(r.get('view_count') or 0):,} | {dur_m} | {r.get('outlier_vs_channel', 1.0)}x |"
            )
    lines.append("")
    return "\n".join(lines)


def _clean_no_angle_brackets(txt: str) -> str:
    return (txt or "").replace("->", "→").replace("=>", "⇒").replace(">=", "≥").replace("<=", "≤").replace("<", "dưới ").replace(">", "trên ")


def generate_twin_skills_from_dna(
    dna_report: dict[str, Any],
    target_market: str = "ja",
    slug: str = "",
    out_dir: Path = DEFAULT_EXTRACTIONS_DIR,
    zip_output: bool = True,
    install_workspace_skills: bool = False,
    deep_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lang = (target_market or "ja").strip().lower().split("-")[0]
    prof = get_market_profile(lang)
    wvl = dna_report.get("winners_vs_losers") or {}
    vis = dna_report.get("visual_classification") or {}

    base_slug = slugify(slug.strip() or f"{dna_report.get('channel_title', 'channel')}-{lang}", max_len=40)
    kb_slug = f"kichban-{base_slug}"
    td_slug = f"tieu-de-thumb-{base_slug}"

    out_root = Path(out_dir) / base_slug
    kb_dir = out_root / kb_slug
    td_dir = out_root / td_slug
    (kb_dir / "references").mkdir(parents=True, exist_ok=True)
    (td_dir / "references").mkdir(parents=True, exist_ok=True)

    # Duration & script length budgeting
    raw_win_dur = float(wvl.get("winner_median_duration_min") or 16.0)
    if lang == "id":
        target_dur_min = max(18.0, min(35.0, raw_win_dur))
    elif lang == "ja":
        target_dur_min = max(16.0, min(26.0, raw_win_dur))
    else:
        target_dur_min = max(10.0, raw_win_dur)

    target_units = max(1200, int(round(target_dur_min * float(prof["wpm"]))))
    units_low = int(round(target_units * 0.90))
    units_high = int(round(target_units * 1.12))
    unit_name = "ký tự" if lang == "ja" else "từ"

    # 6-block default allocation OR real dissected narrative_beats when deep_analysis is present
    da = deep_analysis or {}
    beats = da.get("narrative_beats") or []
    if beats:
        beat_lines = ["| Nhịp / Khối | Mốc thời gian | Tỷ lệ | Cơ chế kể chuyện & Bằng chứng |", "|---|---|---:|---|"]
        for b in beats:
            b_name = str(b.get("beat") or "").replace("|", "/")
            b_ts = str(b.get("time_range") or "").replace("|", "/")
            b_pct = str(b.get("pct") or "").replace("|", "/")
            b_tech = str(b.get("technique") or "").replace("|", "/")
            b_ex = str(b.get("example_from_source") or "").replace("|", "/")
            desc = f"{b_tech}" + (f" *(Mẫu kênh gốc: {b_ex})*" if b_ex else "")
            beat_lines.append(f"| **{b_name}** | `{b_ts}` | `{b_pct}` | {desc} |")
        blocks_md = "\n".join(beat_lines)
        structure_heading = "## 3. Cấu Trúc Giải Phẫu Thật Từ Video Gốc (`narrative_beats`)"
    else:
        block_ratios = [
            ("Khối 1 — Cold-Open Hook", 0.03, "00:00"),
            ("Khối 2 — Dựng Bối Cảnh & Mục Tiêu", 0.15, "00:35"),
            ("Khối 3 — Leo Thang / Tầng Bằng Chứng 1", 0.25, f"{int(target_dur_min * 0.18):02d}:00"),
            ("Khối 4 — Cơ Chế Lõi / Tầng Bằng Chứng 2", 0.27, f"{int(target_dur_min * 0.43):02d}:00"),
            ("Khối 5 — Cao Trào & Cú Lật Trung Tâm", 0.20, f"{int(target_dur_min * 0.70):02d}:00"),
            ("Khối 6 — Hậu Quả & Kết Khép Vòng", 0.10, f"{int(target_dur_min * 0.90):02d}:00"),
        ]
        block_lines = []
        for title_b, ratio, ts_est in block_ratios:
            b_low = int(round(units_low * ratio))
            b_high = int(round(units_high * ratio))
            block_lines.append(f"- **{title_b}** (`{b_low:,}–{b_high:,}` {unit_name}, ước tính mốc `{ts_est}`)")
        blocks_md = "\n".join(block_lines)
        structure_heading = "## 3. Khung 6 Khối Bám Sát Định Mức"

    win_tokens = ", ".join(f"`{t['token']}`" for t in (wvl.get("winning_tokens") or [])[:8]) or "`N/A`"
    local_ctx = "\n".join(f"  - {c}" for c in prof["local_context_examples"])
    taboos = ", ".join(prof["taboo_foreign_markers"])
    currencies = ", ".join(prof["currency_examples"])

    ch_title = dna_report.get("channel_title", "Reference Channel")
    avg_sent = dna_report.get("avg_sentence_length", 18.0)
    avg_quotes = dna_report.get("avg_quote_count", 12)
    hook_pat = dna_report.get("dominant_hook_pattern", "question_paradox")

    vis_bp = da.get("visual_style_blueprint") or {}
    engine = str(vis_bp.get("local_pipeline_mapping") or vis.get("pipeline_engine") or "src/video_builder.py")
    vp = dna_report.get("visual_pacing") or {}
    cut_rhythm_line = (
        f"`{vp['cuts_per_minute']} cuts/min` (~`{vp['avg_shot_sec']}s/shot`)"
        if vp.get("available")
        else (str(vis_bp.get("cut_rhythm") or "Chưa đo cut thực tế"))
    )

    ret_devs = da.get("retention_devices") or []
    ret_md = ""
    if ret_devs:
        ret_md = "\n\n### Kỹ Thuật Giữ Chân & Chuyển Ý Thực Chứng (`retention_devices`)\n\n" + "\n".join(f"- {r}" for r in ret_devs)

    vis_md = ""
    if vis_bp:
        vis_md = f"""

---

## 3b. Blueprint Hình Ảnh & Motion Graphics Thực Đo (`visual_style_blueprint`)

- **Định dạng quan sát từ video gốc:** {vis_bp.get('observed_format', 'N/A')}
- **Bảng màu & Ánh sáng:** {vis_bp.get('color_palette', 'N/A')}
- **Chữ trên màn hình & Biểu đồ:** {vis_bp.get('on_screen_text_and_charts', 'N/A')}
- **Nhịp cắt cảnh thực đo:** {cut_rhythm_line}
- **Ánh xạ công cụ dựng sạch nội bộ:** `{engine}`"""

    if lang == "vi":
        map_rule_heading = "Chủ quyền bản đồ Việt Nam (Nghị định 14/2022/NĐ-CP)"
        map_thumb_label = "Cổng chủ quyền bản đồ"
        sovereignty_note = (
            "Mọi bản đồ có xuất hiện Việt Nam, Biển Đông, Đông Nam Á (*Nusantara / ASEAN / Laut Natuna Utara*), "
            "Châu Á hay Thế giới **BẮT BUỘC** thể hiện đầy đủ **Quần đảo Hoàng Sa** và **Quần đảo Trường Sa** "
            "(`show_vn_islands: true` trong `src/map_animator.py`), cấm tuyệt đối đường lưỡi bò (*nine-dash line*) "
            "và cấm dùng AI sinh ảnh tự vẽ bản đồ."
        )
    else:
        map_rule_heading = f"Chuẩn bản đồ quốc tế / thị trường mục tiêu ({lang.upper()})"
        map_thumb_label = f"Chuẩn bản đồ quốc tế ({lang.upper()})"
        sovereignty_note = (
            f"Với thị trường nước ngoài (`{lang.upper()}`), tạm thời bỏ qua quy tắc riêng về Hoàng Sa & Trường Sa; "
            f"xuất bản đồ theo chuẩn quốc tế (`map_standard: \"international\"`, `target_market: \"{lang}\"`, "
            f"`show_vn_islands: false` trên `src/map_animator.py` / `src/doc_renderer.py`) và quy chuẩn địa danh "
            f"tự nhiên của thị trường `{lang.upper()}`."
        )

    # ---- Skill 1: kichban-<slug>/SKILL.md ----
    kb_skill_md = f"""---
name: {kb_slug}
description: >-
  Viết kịch bản gốc bản địa hóa cho thị trường {prof['label']} (mã `{lang}`), độ dài mục tiêu {units_low:,}–{units_high:,} {unit_name}
  (~{target_dur_min:.1f} phút) theo cấu trúc giải phẫu từ kênh tham chiếu "{ch_title}" (tái tạo sạch bằng `{engine}`).
  Dùng khi người dùng nói "viết kịch bản ngách {base_slug}", "làm tập mới {kb_slug}", hoặc gọi /{kb_slug}.
  KHÔNG dùng để dịch nguyên văn hay reup nội dung của kênh gốc, và KHÔNG dùng cho các ngách khác không liên quan.
---

# {kb_slug} — Kịch Bản Bản Địa Hóa Thị Trường {prof['label']}

## 1. Thông Số Thực Chứng Rút Trích Từ Kênh Tham Chiếu

- **Kênh đối chứng:** `{ch_title}` (`subs={int(dna_report.get('subs') or 0):,}`)
- **Chênh lệch Winner vs Loser:** Nhóm thắng đạt trung bình `{int(wvl.get('winner_avg_views') or 0):,}` views (gấp **`{wvl.get('duration_lift_ratio', 1.0)}x`** nhóm thấp), thời lượng trung vị Winner **`{wvl.get('winner_median_duration_min', 0)} phút`** vs Loser `{wvl.get('loser_median_duration_min', 0)} phút`.
- **DNA nhịp văn & hình đo được:** Mẫu hook chủ đạo `{hook_pat}`, độ dài câu trung bình `{avg_sent}`, mật độ trích dẫn/thoại `{avg_quotes}` lượt/bài, nhịp cắt hình {cut_rhythm_line}.
- **Định mức đầu ra cho `{lang.upper()}`:** **`{units_low:,}–{units_high:,}` {unit_name}** (tốc độ đọc ~`{prof['wpm']}` {unit_name}/phút → thời lượng ~`{target_dur_min:.1f}` phút).

Chi tiết bảng đối chứng Winner vs Loser, từ khóa thắng và transcript giải phẫu nằm tại `references/cau-truc-va-motif.md`.

---

## 2. Luật Chống Reup & Bản Địa Hóa (Anti-Reup YPP Law)

1. **Cấm dịch nguyên văn / reup kịch bản gốc:** Chỉ mượn *cơ chế giữ chân, nhịp leo thang và mẫu câu hỏi mở*; toàn bộ tình tiết, dẫn chứng và câu chữ phải viết mới 100% bằng ngôn ngữ `{lang.upper()}` tự nhiên.
2. **Thay máu neo văn hóa (`{lang.upper()}`):**
   - Tiền tệ & đơn vị ưu tiên: {currencies}.
   - Bối cảnh & quy chuẩn địa phương:
{local_ctx}
   - **Cấm tuyệt đối:** {taboos}.
3. **Khóa Hình–Thoại & Shared Core (`src/studio_pipeline.py`):** Dựng hình mới bằng `{engine}` kết hợp `shot-visual-director` và `broadcast-motion-director`, cách ly B-roll riêng cho từng tập (`runs/<channel>/<episode_slug>/sources/`, `project_isolation.py`).
4. **{map_rule_heading}:** {sovereignty_note}

---

{structure_heading}

Viết tuần tự từng khối (không viết gộp một mạch để tránh hụt độ dài):

{blocks_md}{ret_md}

*Ghi chú bắt buộc cho Khối 1:* Đưa toàn bộ 4 yếu tố (**Chủ thể, Hành động/Nghịch lý, Quy mô tác động, Bối cảnh**) vào ngay **150 từ đầu tiên** để skill `tieu-de-thumb-{base_slug}` có thể đọc lát cắt nhanh mà không tốn token đọc cả kịch bản.{vis_md}

---

## 4. Ma Trận Xoay Vòng 5 Trục Chống Lặp (*Inauthentic Content*)

Không để 2 tập liên tiếp trùng cùng lúc các trục sau:
1. **Góc Hook:** Nghịch lý số liệu / Câu hỏi giả định / Bí ẩn chưa giải / So sánh quy mô.
2. **Động lực câu chuyện:** Địa chính trị / Kinh tế ngầm / Khoa học tự nhiên / Tâm lý xã hội.
3. **Loại bằng chứng:** Bản đồ thu phóng / Số liệu đối chiếu / Mô phỏng 2D-3D / Tư liệu lịch sử.
4. **Bối cảnh mở đầu:** Cận cảnh địa danh / Mốc năm lịch sử / Tình huống đời thực / Sự kiện bước ngoặt.
5. **Kết khép vòng:** Nối về hình ảnh Khối 1 + câu hỏi mở cho bình luận (tránh kết mở cụt ngủn).

---

## 5. Checklist Tự Kiểm Trước Khi Giao Kịch Bản

1. Đã đếm thực tế đủ `{units_low:,}–{units_high:,}` {unit_name} chưa (không ước lượng)?
2. Khối 1 (150 từ đầu) đã chứa đủ Chủ thể + Nghịch lý + Quy mô + Bối cảnh?
3. Đã viết mới 100%, không dịch nguyên văn hay giữ tên/tình tiết từ kênh tham chiếu?
4. Đã loại bỏ hoàn toàn các yếu tố cấm kỵ của thị trường `{lang.upper()}`?
5. Đã bám sát Blueprint Hình Ảnh & Motion Graphics thực đo thay vì ghép slide tĩnh hay B-roll rời rạc?
"""

    kb_ref_md = f"""# Cấu Trúc & Bằng Chứng Kênh Tham Chiếu — {ch_title}

Tài liệu tham chiếu cho `{kb_slug}`.

## 1. So Sánh Winner vs Loser (Kênh Gốc)

- **Số video khảo sát:** `{wvl.get('sample_size', 0)}` (`subs={int(dna_report.get('subs') or 0):,}`, `median_views={int(wvl.get('median_views') or 0):,}`)
- **Thời lượng trung vị Winner:** `{wvl.get('winner_median_duration_min', 0)} phút` (Avg `{int(wvl.get('winner_avg_views') or 0):,}` views)
- **Thời lượng trung vị Loser:** `{wvl.get('loser_median_duration_min', 0)} phút` (Avg `{int(wvl.get('loser_avg_views') or 0):,}` views)
- **Tỷ lệ bứt phá (Winner/Loser):** **`{wvl.get('duration_lift_ratio', 1.0)}x`**
- **Nhịp cắt hình thực đo:** {cut_rhythm_line}
- **Từ khóa xuất hiện nhiều ở nhóm Winner:** {win_tokens}

## 2. Cấu Trúc Tiêu Đề Nhóm Winner

- Có chứa con số (`\\d`): `{wvl.get('structural_title_patterns', {}).get('has_number_pct', 0)}%`
- Có dấu ngoặc (`【】/[]/()`): `{wvl.get('structural_title_patterns', {}).get('has_brackets_pct', 0)}%`
- Có dấu hỏi (`? / ？`): `{wvl.get('structural_title_patterns', {}).get('has_question_pct', 0)}%`
- Có dấu phân tách (`| / : / —`): `{wvl.get('structural_title_patterns', {}).get('has_separator_pct', 0)}%`

## 3. Danh Sách Video Winner Tham Chiếu (Chỉ Học Cấu Trúc)

| Title | Views | Duration (m) | Outlier vs Median | URL |
|---|---:|---:|---:|---|
"""
    for w in (wvl.get("winners") or [])[:8]:
        t_c = str(w.get("title") or "").replace("|", "/")
        d_m = round(int(w.get("duration_sec") or 0) / 60.0, 1)
        kb_ref_md += f"| {t_c} | {int(w.get('view_count') or 0):,} | {d_m} | {w.get('outlier_vs_channel', 1.0)}x | {w.get('url', '')} |\n"

    if beats or ret_devs or vis_bp:
        kb_ref_md += f"\n## 4. Hồ Sơ Giải Phẫu Đa Phương Thức (Transcript & Visual)\n\n{blocks_md}{ret_md}{vis_md}\n"

    # Thumbnail CTR formula block (sanitized for strict AGENTS.md compliance)
    th_formula = da.get("thumbnail_ctr_formula") or {}
    th_formula_md = ""
    if th_formula:
        w_pats = "\n".join(f"   - *Mẫu thắng:* {_clean_no_angle_brackets(str(x))}" for x in (th_formula.get("winner_visual_patterns") or []))
        l_anti = "\n".join(f"   - *Lỗi nhóm thua cần tránh:* {_clean_no_angle_brackets(str(x))}" for x in (th_formula.get("loser_antipatterns") or []))
        txt_rule = _clean_no_angle_brackets(str(th_formula.get("text_on_thumb_rules") or ""))
        syn_rule = _clean_no_angle_brackets(str(th_formula.get("title_thumb_synergy") or ""))
        th_formula_md = (
            f"\n3. **Công thức Thumbnail đối chứng thật từ Winner vs Loser (`thumbnail_ctr_formula`):**\n"
            f"{w_pats}\n{l_anti}\n"
            + (f"   - *Quy tắc chữ trên ảnh bìa:* {txt_rule}\n" if txt_rule else "")
            + (f"   - *Bổ trợ Tiêu đề — Thumbnail:* {syn_rule}\n" if syn_rule else "")
        )

    # ---- Skill 2: tieu-de-thumb-<slug>/SKILL.md (Strict AGENTS.md: NO '<' or '>' in metadata!) ----
    td_skill_md = f"""---
name: {td_slug}
description: >-
  Đọc kịch bản đã hoàn thành từ `{kb_slug}` (file `.txt`, `.md`, `.json` hoặc `.docx` cục bộ), trích nhanh 3 lát cắt
  để sinh trọn bộ đóng gói YouTube chuẩn thuật toán cho thị trường {prof['label']} (mã `{lang}`):
  10 tiêu đề tối ưu CTR, text thumbnail 3 tầng, mô tả có Chapters từ 00:00, thẻ youtube_tags (tối đa 450 ký tự)
  và miễn trừ trách nhiệm YPP. Dùng khi người dùng nói "đặt tiêu đề cho {base_slug}", "làm thumbnail {base_slug}",
  "đóng gói video {td_slug}", hoặc gọi /{td_slug}. KHÔNG dùng cho các ngách khác không thuộc `{base_slug}`.
---

# {td_slug} — Tiêu Đề, Thumbnail & SEO YouTube ({prof['label']})

Khâu đóng gói cuối nối tiếp `{kb_slug}`. Dựa trên dữ liệu đối chứng Winner vs Loser của kênh `{ch_title}` tại `references/du-lieu-doi-thu.md`.

---

## 1. Cách Đọc Kịch Bản Tiết Kiệm Token (3 Lát Cắt Cục Bộ)

Không đọc tràn toàn bộ kịch bản dài. Khi nhận đường dẫn file cục bộ (`txt`, `md`, `json`, `docx`), chạy đoạn Python ngắn đọc đúng 3 lát (**đoạn đầu Hook, vùng 65% Cao trào, và 200 từ cuối Kết**) + ước tính thời lượng theo tốc độ `{prof['wpm']}` {unit_name}/phút:

```python
import pathlib, json
p = pathlib.Path(r"DUONG_DAN_FILE_KICH_BAN")
raw = p.read_text(encoding="utf-8")
if p.suffix.lower() == ".json":
    data = json.loads(raw)
    text = " ".join(s.get("narration", "") for s in data.get("scenes", []))
else:
    text = raw
words = text.split()
print("So tu:", len(words), "| Uoc tinh phut:", round(len(words) / {prof['wpm']}, 1))
print("HOOK:", " ".join(words[:200]))
print("CAO TRAO:", " ".join(words[int(len(words)*0.65):int(len(words)*0.65)+200]))
print("KET:", " ".join(words[-200:]))
```

---

## 2. Công Thức Tiêu Đề & Thumbnail Cho Thị Trường {lang.upper()}

Từ nhóm Winner của `{ch_title}` (từ khóa nổi bật: {win_tokens}):

1. **4 Khung Tiêu Đề Bổ Trợ Thumbnail (Không lặp nguyên văn chữ trên ảnh bìa):**
   - **Khung A (Nghịch lý nhân-quả):** `[Từ khóa chính 40 ký tự đầu] — Vì sao [Hiện tượng] lại xảy ra ngược đời`
   - **Khung B (Bí ẩn / Hồ sơ ẩn):** `Sự thật ít biết về [Chủ thể] sau [Con số / Mốc năm]`
   - **Khung C (Cảnh báo / Tác động quy mô lớn):** `Điều gì xảy ra với [Khu vực/Đối tượng] khi [Biến cố]`
   - **Khung D (Giải mã bằng bản đồ/dữ liệu):** `Giải mã [Sự kiện] bằng dữ liệu thực chứng ([Con số đắt giá])`
2. **Quy chuẩn Thumbnail (`thumbnail_16x9.jpg` `1280x720`, dưới 2MB — chuẩn `youtube-packaging-director`):**
   - Khai báo `kicker` (1–2 từ hoặc để trống), `highlight_metric` (con số/tỷ lệ đắt giá), `headline` (3–6 từ tương phản cao bổ trợ tiêu đề), để trống `subline` trên 16:9 (`""`).
   - Kiểm định bằng `src/packaging_guard.py`, render bằng `src/playwright_thumbnail.py` (fallback `src/thumbnail_builder.py`) và **bắt buộc dùng `read_file` kiểm tra ảnh thật** trước khi bàn giao.
   - **{map_thumb_label}:** {sovereignty_note}{th_formula_md}

---

## 3. Quy Chuẩn Metadata YouTube Tuyệt Đối Sạch (`AGENTS.md`)

1. **Tiêu đề:** Giới hạn cứng tối đa `100` ký tự, độ dài vàng `50–65` ký tự (tối đa `70` ký tự để không bị cắt trên mobile). Cấm ALL CAPS toàn câu, cấm `!!!???`, cấm nhét hashtag vào giữa tiêu đề, cấm tên nền tảng đối thủ.
2. **Mô tả (`video_description`):**
   - 2 dòng đầu (`120–160` ký tự) viết tự nhiên chứa từ khóa chính + mồi treo lửng (không spoil kết cục).
   - Bắt buộc có **Chapters bắt đầu từ `00:00`** (tối thiểu 3 mốc tăng dần, mỗi chương tối thiểu 10 giây), đặt tên gợi tò mò chứ không đặt `Phần 1, Phần 2`.
   - Kèm Miễn trừ trách nhiệm + **3–5 hashtags** ở dòng cuối cùng.
3. **Thẻ YouTube (`youtube_tags`):** `5–12` thẻ sát chủ đề, tổng ngân sách tối đa `450` ký tự (dưới trần 500 ký tự YouTube Studio), không `#`, không dấu phẩy bên trong 1 thẻ, không copy đống tag sang ô Mô tả.
4. **Cấm tuyệt đối dấu ngoặc nhọn:** Không được chứa ký tự ngoặc nhọn mở hoặc đóng trong bất kỳ tiêu đề, mô tả hay thẻ nào (dùng `→`, `≥`, `≤` hoặc viết chữ *"hơn"*, *"dưới"*).

### Mẫu Khối Xuất Bản Sạch (Copy-Paste Vào YouTube Studio)

```text
TIÊU ĐỀ ĐỀ XUẤT (Top 3 A/B):
1. [Từ khóa chính ở 40 ký tự đầu] — [Móc nghịch lý bổ trợ Thumbnail]
2. [Chủ thể] và [Con số đắt giá]: [Câu hỏi gợi tò mò không spoil kết]
3. Vì sao [Bối cảnh quen thuộc] thay đổi hoàn toàn sau [Mốc thời gian]

TEXT THUMBNAIL 3 TẦNG:
- Kicker: [NHÃN 2-4 TỪ]
- Highlight: [CON SỐ / TỶ LỆ]
- Headline: [CHỮ CHÍNH 3-6 TỪ]

MÔ TẢ VIDEO:
[Câu 1–2 Above the Fold: 120–160 ký tự chứa từ khóa chính và câu treo lửng không tiết lộ kết quả.]

[Đoạn bối cảnh ngắn khớp thực thể lời bình.]

MỐC THỜI GIAN:
00:00 Mở màn nghịch lý
01:00 Bối cảnh và câu hỏi trung tâm
04:30 Lớp dữ liệu đầu tiên
09:30 Cơ chế ẩn phía sau
14:00 Bước ngoặt quyết định
17:30 Kết luận

MIỄN TRỪ TRÁCH NHIỆM:
Video được biên soạn theo góc nhìn phân tích tư liệu và kể chuyện giáo dục/giải trí; mọi số liệu được đối chiếu từ các nguồn công khai tại thời điểm sản xuất.

#hashtag1 #hashtag2 #hashtag3

YOUTUBE TAGS (tối đa 450 ký tự, không #, không dấu ngoặc nhọn):
tu khoa chinh, tu khoa phu 1, tu khoa phu 2, ten chu the, ten kenh
```

---

## 4. Checklist Tự Kiểm Trước Khi Bàn Giao

1. Có tiêu đề nào lặp nguyên văn chữ trên Thumbnail không?
2. Tất cả tiêu đề đã ngắn gọn (50–65 ký tự tối ưu, dưới 100 ký tự) và không spoil kết cục chưa?
3. Chapters đã bắt đầu từ `00:00` với tối thiểu 3 mốc gợi tò mò chưa?
4. Tổng `youtube_tags` có nằm gọn trong 450 ký tự và không bị dán nhầm sang ô Mô tả?
5. Toàn bộ tiêu đề, mô tả, tags đã sạch dấu ngoặc nhọn và không chứa từ khóa cấm?
6. Đã mở xem ảnh thumbnail thật bằng `read_file` (kèm `packaging_guard.py` + `post_render_qa.py`) và đồng bộ Notion chưa?
"""

    td_ref_md = f"""# Dữ Liệu Đối Chứng Kênh Tham Chiếu — {ch_title}

Tài liệu tham chiếu cho `{td_slug}`.

## 1. Bảng Đối Chứng Winner vs Loser

| Nhóm | Tiêu đề | Views | Thời lượng (phút) | Tỷ lệ vs Trung vị |
|---|---|---:|---:|---:|
"""
    for grp, rows in (("WINNER", wvl.get("winners") or []), ("LOSER", wvl.get("losers") or [])):
        for r in rows[:8]:
            t_c = str(r.get("title") or "").replace("|", "/")
            d_m = round(int(r.get("duration_sec") or 0) / 60.0, 1)
            td_ref_md += f"| `{grp}` | {t_c} | {int(r.get('view_count') or 0):,} | {d_m} | {r.get('outlier_vs_channel', 1.0)}x |\n"

    td_ref_md += f"""
## 2. Kết Luận Đóng Gói Cho Thị Trường `{lang.upper()}`

- **Tín hiệu thời lượng:** Nhóm Winner đạt trung vị `{wvl.get('winner_median_duration_min', 0)} phút` (cao hơn `{wvl.get('duration_lift_ratio', 1.0)}x` về views so với nhóm Loser).
- **Từ khóa thắng nổi bật:** {win_tokens}.
- **Định mức xuất bản `{lang.upper()}`:** Mục tiêu `{units_low:,}–{units_high:,}` {unit_name} (~`{target_dur_min:.1f}` phút).
"""
    if th_formula_md:
        td_ref_md += f"\n## 3. Công Thức Thumbnail Đối Chứng Winner vs Loser\n{th_formula_md}\n"

    # Write all files
    report_json_path = out_root / "channel_dna_report.json"
    report_md_path = out_root / "channel_dna_report.md"
    kb_skill_path = kb_dir / "SKILL.md"
    kb_ref_path = kb_dir / "references" / "cau-truc-va-motif.md"
    td_skill_path = td_dir / "SKILL.md"
    td_ref_path = td_dir / "references" / "du-lieu-doi-thu.md"

    report_json_path.write_text(json.dumps(dna_report, ensure_ascii=False, indent=2), encoding="utf-8")
    report_md_path.write_text(render_channel_dna_markdown(dna_report), encoding="utf-8")
    kb_skill_path.write_text(kb_skill_md, encoding="utf-8")
    kb_ref_path.write_text(kb_ref_md, encoding="utf-8")
    td_skill_path.write_text(td_skill_md, encoding="utf-8")
    td_ref_path.write_text(td_ref_md, encoding="utf-8")
    if deep_analysis:
        (out_root / "deep_analysis.json").write_text(json.dumps(deep_analysis, ensure_ascii=False, indent=2), encoding="utf-8")

    kb_zip: Path | None = None
    td_zip: Path | None = None
    if zip_output:
        kb_zip = out_root / f"{kb_slug}.zip"
        with zipfile.ZipFile(kb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(kb_skill_path, arcname=f"{kb_slug}/SKILL.md")
            zf.write(kb_ref_path, arcname=f"{kb_slug}/references/cau-truc-va-motif.md")

        td_zip = out_root / f"{td_slug}.zip"
        with zipfile.ZipFile(td_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(td_skill_path, arcname=f"{td_slug}/SKILL.md")
            zf.write(td_ref_path, arcname=f"{td_slug}/references/du-lieu-doi-thu.md")

    installed_dirs: list[str] = []
    if install_workspace_skills:
        for s_slug, s_dir in ((kb_slug, kb_dir), (td_slug, td_dir)):
            dst = DEFAULT_SKILLS_DIR / s_slug
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(s_dir, dst)
            installed_dirs.append(str(dst))

    return {
        "base_slug": base_slug,
        "target_market": lang,
        "out_dir": str(out_root),
        "report_json": str(report_json_path),
        "report_md": str(report_md_path),
        "kichban_skill_md": str(kb_skill_path),
        "tieu_de_skill_md": str(td_skill_path),
        "kichban_zip": str(kb_zip) if kb_zip else None,
        "tieu_de_zip": str(td_zip) if td_zip else None,
        "installed_workspace_dirs": installed_dirs,
    }


def _print_extraction_summary(report: dict[str, Any], out_info: dict[str, Any]) -> None:
    wvl = report.get("winners_vs_losers") or {}
    vis = report.get("visual_classification") or {}
    body = (
        f"[bold]Channel:[/bold] {report.get('channel_title')} (Subs: {int(report.get('subs') or 0):,})\n"
        f"[bold]Winners vs Losers:[/bold] {int(wvl.get('winner_avg_views') or 0):,} vs "
        f"{int(wvl.get('loser_avg_views') or 0):,} views ([green]{wvl.get('duration_lift_ratio', 1.0)}x lift[/green])\n"
        f"[bold]Duration Sweet Spot:[/bold] {wvl.get('winner_median_duration_min', 0)} min | "
        f"[bold]Hook:[/bold] {report.get('dominant_hook_pattern')} | "
        f"[bold]Engine:[/bold] {vis.get('production_mode')}\n"
        f"[bold cyan]Generated Skill 1:[/bold cyan] {out_info['kichban_skill_md']}\n"
        f"[bold cyan]Generated Skill 2:[/bold cyan] {out_info['tieu_de_skill_md']}"
    )
    console.print(Panel(body, title=f"Channel-to-Skill Extraction ({out_info['target_market'].upper()})"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automated YouTube Channel/Video-to-Skill Extractor V2 (Multimodal Twin-Skill Pack Generator)"
    )
    parser.add_argument("--channel-url", default="", help="YouTube channel URL (@handle or /channel/UC...)")
    parser.add_argument("--video-urls", nargs="*", default=[], help="Optional list of specific YouTube video URLs")
    parser.add_argument("--target-market", default="ja", help="Target market language code (ja, id, vi, en, es, ...)")
    parser.add_argument("--slug", default="", help="Output skill slug base")
    parser.add_argument("--max-videos", type=int, default=20, help="Max channel uploads to inspect (default: 20)")
    parser.add_argument("--top-transcripts", type=int, default=2, help="Top winner transcripts to save & inspect (default: 2)")
    parser.add_argument("--probe-visual-cuts", action="store_true", help="Sample first 75s via ffmpeg for cut rhythm (legacy)")
    parser.add_argument("--extract-visuals", dest="extract_visuals", action="store_true", default=True, help="Extract 4x4 visual contact sheet + cut pacing from top winner (default: ON)")
    parser.add_argument("--no-visuals", dest="extract_visuals", action="store_false", help="Skip downloading low-res visual sample")
    parser.add_argument("--extract-thumbnails", dest="extract_thumbnails", action="store_true", default=True, help="Build Winner vs Loser thumbnail benchmark sheet (default: ON)")
    parser.add_argument("--no-thumbnails", dest="extract_thumbnails", action="store_false", help="Skip Winner vs Loser thumbnail sheet")
    parser.add_argument("--from-report", default="", help="Reuse existing channel_dna_report.json without re-fetching YouTube")
    parser.add_argument("--deep-analysis-json", default="", help="Optional path to deep_analysis.json from reading transcript & contact sheets")
    parser.add_argument("--out-dir", default=str(DEFAULT_EXTRACTIONS_DIR), help="Output directory")
    parser.add_argument("--zip", dest="zip_output", action="store_true", default=True, help="Package .zip skill archives")
    parser.add_argument("--no-zip", dest="zip_output", action="store_false", help="Skip .zip packaging")
    parser.add_argument("--install-workspace-skills", action="store_true", help="Install into .agents/skills/")
    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.from_report.strip() and not args.channel_url.strip() and not args.video_urls:
        parser.error("Provide --channel-url, --video-urls, or --from-report")

    if args.from_report.strip():
        rep_path = Path(args.from_report)
        console.print(f"[bold cyan]1/3 Loading existing channel DNA report -> {rep_path}[/bold cyan]")
        report = json.loads(rep_path.read_text(encoding="utf-8"))
    else:
        console.print("[bold cyan]1/3 Extracting channel DNA, full timed transcripts, visual frames & thumbnails...[/bold cyan]")
        report = _build_channel_dna_report(
            channel_url=args.channel_url,
            video_urls=args.video_urls,
            max_videos=args.max_videos,
            top_transcripts=args.top_transcripts,
            probe_cuts=args.probe_visual_cuts,
            out_dir=Path(args.out_dir),
            target_market=args.target_market,
            slug=args.slug,
            extract_visuals=args.extract_visuals,
            extract_thumbnails=args.extract_thumbnails,
        )

    deep_analysis = None
    if args.deep_analysis_json.strip():
        deep_analysis = json.loads(Path(args.deep_analysis_json).read_text(encoding="utf-8"))

    console.print("[bold cyan]2/3 Generating localized Twin-Skill Pack (kichban + tieu-de-thumb)...[/bold cyan]")
    out_info = generate_twin_skills_from_dna(
        dna_report=report,
        target_market=args.target_market,
        slug=args.slug,
        out_dir=Path(args.out_dir),
        zip_output=args.zip_output,
        install_workspace_skills=args.install_workspace_skills,
        deep_analysis=deep_analysis,
    )
    _print_extraction_summary(report, out_info)
    if report.get("visual_contact_sheet_path"):
        console.print(f"  Visual Sheet: {report['visual_contact_sheet_path']}")
    if report.get("thumbnail_sheet_path"):
        console.print(f"  Thumbnail Sheet: {report['thumbnail_sheet_path']}")
    console.print(f"[bold green]3/3 Extraction complete -> {out_info['out_dir']}[/bold green]")
    if out_info.get("kichban_zip"):
        console.print(f"  ZIP 1: {out_info['kichban_zip']}")
        console.print(f"  ZIP 2: {out_info['tieu_de_zip']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
