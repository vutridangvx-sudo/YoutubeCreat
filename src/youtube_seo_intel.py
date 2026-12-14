#!/usr/bin/env python3
r"""
YouTube SEO Intelligence, Competitor Title & Safe Tag Extraction (`youtube_seo_intel.py`)

Zero-API-key Shared Core engine for `D:\social-video-pipeline` across all channels
(`vi`, `ja`, `pl`, `en`, `id`):
  1. Keyword discovery via YouTube Autocomplete/Suggest + modifier expansion + SERP mining.
  2. Competitor Video & Channel SEO teardown (ranking signals, title formulas,
     above-the-fold description, chapters from 00:00, hashtags, and on-page SEO score).
  3. Two-layer Tag Extraction: transparent raw competitor tags + sanitized, policy-safe
     `recommended_safe_tags` (strips competitor channel/brand names, rival platforms,
     forbidden `<` `>` `,` `#`, and fits YouTube's <= 450/500 char budget).
  4. Optional `script_draft.json` / `script_plan.json` enrichment validated against
     `youtube_metadata.audit_youtube_metadata()`.
"""

from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import html
import json
import math
import re
import shlex
import statistics
import sys
from pathlib import Path
from typing import Any

import httpx
import yt_dlp
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_manager import audit_topic_for_channel, load_channel_dna  # noqa: E402
from channel_skill_extractor import (  # noqa: E402
    analyze_winners_vs_losers,
    fetch_channel_uploads_detailed,
)
from niche_arbitrage_scanner import (  # noqa: E402
    _configure_stdio,
    _extract_youtube_id,
    slugify,
)
from packaging_guard import (  # noqa: E402
    BORING_OPENER_RE,
    CURIOSITY_SIGNALS_RE,
    _extract_content_tokens,
    _has_cjk,
    _strip_accents,
)
from youtube_metadata import (  # noqa: E402
    ANGLE_BRACKET_RE,
    RIVAL_PLATFORM_WORDS,
    YOUTUBE_TAGS_SAFE_MAX,
    audit_youtube_metadata,
    compute_youtube_tags_budget,
    extract_youtube_tags,
    format_youtube_tags_csv,
)

console = Console()

SUGGEST_URL = "https://suggestqueries.google.com/complete/search"
SUGGEST_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}

MARKET_LOCALE_MAP: dict[str, dict[str, Any]] = {
    "vi": {
        "hl": "vi",
        "gl": "VN",
        "modifiers": ["vì sao", "tại sao", "phân tích", "so sánh", "là gì", "bài học"],
    },
    "ja": {
        "hl": "ja",
        "gl": "JP",
        "modifiers": ["なぜ", "理由", "仕組み", "解説", "とは", "比較"],
    },
    "pl": {
        "hl": "pl",
        "gl": "PL",
        "modifiers": ["dlaczego", "jak", "analiza", "historia", "prawda"],
    },
    "de": {
        "hl": "de",
        "gl": "DE",
        "modifiers": ["warum", "wie", "erklärt", "doku", "geheimnis", "zum einschlafen"],
    },
    "en": {
        "hl": "en",
        "gl": "US",
        "modifiers": ["why", "how", "explained", "paradox", "analysis", "vs"],
    },
    "id": {
        "hl": "id",
        "gl": "ID",
        "modifiers": ["kenapa", "mengapa", "cara", "analisis", "fakta"],
    },
}

_CHAPTER_LINE_RE = re.compile(r"^\s*((?:\d{1,2}:)?\d{1,2}:\d{2})\s+[-–—|]?\s*(.+?)\s*$")
_HASHTAG_EXTRACT_RE = re.compile(r"(?:^|\s)#([^\s#<>.,!?;:()\[\]{}\"'`]+)", flags=re.UNICODE)
_VERSUS_RE = re.compile(r"\b(?:vs|versus|và|hay|so với|対|vs\.|a)\b", flags=re.IGNORECASE | re.UNICODE)
_MECHANISM_RE = re.compile(
    r"\b(?:cơ chế|bản chất|cấu trúc|cách|làm sao|quy luật|chiến lược|bài học|giải mã|"
    r"how|mechanism|system|strategy|inside|explained|dlaczego|jak|mechanizm)\b|"
    r"(?:仕組み|構造|理由|正体|解説)",
    flags=re.IGNORECASE | re.UNICODE,
)


JA_EXCLUDED_FORMAT_TAGS: set[str] = {
    "ゆっくり解説",
    "ゆっくり",
    "ゆっくり地理",
    "ずんだもん",
    "霊夢",
    "魔理沙",
    "切り抜き",
    "反応集",
    "2ch",
    "5ch",
    "vtuber",
}


def _norm_tag_key(text: str) -> str:
    """Preserve CJK dakuten/handakuten while fold-normalizing Latin diacritics."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return ""
    return clean.casefold() if _has_cjk(clean) else _strip_accents(clean).casefold()


def resolve_locale_profile(
    channel_id: str = "",
    lang: str = "",
    geo: str = "",
) -> dict[str, Any]:
    """Resolve market language, region code, and own-brand tags from channel DNA or CLI flags."""
    resolved_lang = (lang or "").strip().lower()
    resolved_geo = (geo or "").strip().upper()
    own_brand_tags: list[str] = []
    channel_name = ""

    if channel_id:
        dna = load_channel_dna(channel_id)
        if not resolved_lang:
            resolved_lang = str(dna.get("language") or dna.get("target_market") or "vi").strip().lower()
        channel_name = str(dna.get("channel_name") or "").strip()
        if channel_name:
            own_brand_tags.append(channel_name)
            if _has_cjk(channel_name):
                short_brand = re.split(r"[|｜]", channel_name, maxsplit=1)[0].strip()
                if short_brand and len(short_brand) >= 3 and short_brand not in own_brand_tags:
                    own_brand_tags.append(short_brand)
            else:
                stripped = _strip_accents(channel_name).lower()
                if stripped and stripped != channel_name.lower():
                    own_brand_tags.append(stripped)

    resolved_lang = resolved_lang or "vi"
    base = MARKET_LOCALE_MAP.get(resolved_lang, MARKET_LOCALE_MAP["en"])
    return {
        "channel_id": channel_id,
        "channel_name": channel_name,
        "lang": resolved_lang,
        "hl": base["hl"],
        "gl": resolved_geo or base["gl"],
        "modifiers": list(base["modifiers"]),
        "own_brand_tags": own_brand_tags,
    }


# ---------------------------------------------------------------------------
# 1. Keyword Discovery (YouTube Autocomplete / Suggest + Modifier Expansion)
# ---------------------------------------------------------------------------


def _query_suggest_once(
    client: httpx.Client,
    q: str,
    *,
    hl: str,
    gl: str,
) -> list[str]:
    resp = client.get(
        SUGGEST_URL,
        params={"client": "firefox", "ds": "yt", "hl": hl, "gl": gl, "q": q},
        headers=SUGGEST_HEADERS,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
        return []
    return [str(item).strip() for item in payload[1] if str(item).strip()]


def fetch_youtube_autocomplete(
    seed: str,
    *,
    lang: str = "vi",
    geo: str = "VN",
    expand_modifiers: bool = True,
    max_modifiers: int = 6,
    timeout: float = 8.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Query YouTube's autocomplete endpoint for real viewer search suggestions."""
    clean_seed = re.sub(r"\s+", " ", (seed or "").strip())
    if not clean_seed:
        return {"seed": "", "lang": lang, "geo": geo, "seed_suggestions": [], "expanded_suggestions": [], "all_keywords": [], "errors": []}

    profile = MARKET_LOCALE_MAP.get(lang.lower(), MARKET_LOCALE_MAP["en"])
    hl = lang.lower() or profile["hl"]
    gl = geo.upper() or profile["gl"]
    modifiers = profile["modifiers"][:max(0, max_modifiers)] if expand_modifiers else []

    seen: set[str] = set()
    seed_suggestions: list[str] = []
    expanded_suggestions: list[str] = []
    by_query: dict[str, list[str]] = {}
    errors: list[str] = []

    def _add_unique(target: list[str], items: list[str]) -> None:
        for kw in items:
            norm = kw.casefold()
            if norm not in seen:
                seen.add(norm)
                target.append(kw)

    own_client = client is None
    active_client = client or httpx.Client(timeout=timeout, follow_redirects=True)
    try:
        try:
            raw_seed = _query_suggest_once(active_client, clean_seed, hl=hl, gl=gl)
            by_query[clean_seed] = raw_seed
            _add_unique(seed_suggestions, raw_seed)
        except Exception as exc:
            errors.append(f"{clean_seed}: {exc}")

        for mod in modifiers:
            q_mod = f"{clean_seed} {mod}"
            try:
                raw_mod = _query_suggest_once(active_client, q_mod, hl=hl, gl=gl)
                by_query[q_mod] = raw_mod
                _add_unique(expanded_suggestions, raw_mod)
            except Exception as exc:
                errors.append(f"{q_mod}: {exc}")
    finally:
        if own_client:
            active_client.close()

    all_keywords = [*seed_suggestions, *expanded_suggestions]
    return {
        "seed": clean_seed,
        "lang": hl,
        "geo": gl,
        "seed_suggestions": seed_suggestions,
        "expanded_suggestions": expanded_suggestions,
        "all_keywords": all_keywords,
        "by_query": by_query,
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# 2. Competitor Video Search & Full SEO Deep Inspection
# ---------------------------------------------------------------------------


def parse_chapters_from_description(description: str) -> list[dict[str, Any]]:
    """Fallback parser for `00:00 Chapter Title` timestamps in YouTube descriptions."""
    chapters: list[dict[str, Any]] = []
    for line in (description or "").splitlines():
        m = _CHAPTER_LINE_RE.match(line)
        if not m:
            continue
        ts_str, title = m.group(1), m.group(2).strip()
        parts = [int(p) for p in ts_str.split(":")]
        if len(parts) == 2:
            start_s = parts[0] * 60 + parts[1]
        elif len(parts) == 3:
            start_s = parts[0] * 3600 + parts[1] * 60 + parts[2]
        else:
            continue
        chapters.append({"time": ts_str, "start_time": start_s, "title": title})
    return chapters


def search_top_seo_videos(
    query: str,
    *,
    limit: int = 8,
    lang: str = "vi",
    min_duration: int = 0,
) -> list[dict[str, Any]]:
    """Search YouTube via yt-dlp preserving exact SERP position (`search_rank`)."""
    clean_q = re.sub(r"[#<>]+", " ", (query or "")).strip()
    if not clean_q:
        return []
    fetch_count = max(limit + 4, limit)
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "noplaylist": True,
        "playlistend": fetch_count,
    }
    if lang.strip():
        ydl_opts["http_headers"] = {"Accept-Language": f"{lang.strip().lower()},en;q=0.4"}

    results: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{fetch_count}:{clean_q}", download=False) or {}
            rank = 0
            for e in info.get("entries") or []:
                if not e or not e.get("id"):
                    continue
                dur = int(e.get("duration") or 0)
                if min_duration and dur and dur < min_duration:
                    continue
                rank += 1
                ch_url = e.get("channel_url") or e.get("uploader_url") or ""
                if not ch_url and e.get("channel_id"):
                    ch_url = f"https://www.youtube.com/channel/{e['channel_id']}"
                results.append(
                    {
                        "id": str(e["id"]),
                        "url": f"https://www.youtube.com/watch?v={e['id']}",
                        "search_rank": rank,
                        "title": str(e.get("title") or ""),
                        "view_count": int(e.get("view_count") or 0),
                        "duration_sec": dur,
                        "channel": str(e.get("channel") or e.get("uploader") or ""),
                        "channel_id": str(e.get("channel_id") or ""),
                        "channel_url": str(ch_url),
                    }
                )
                if len(results) >= limit:
                    break
    except Exception as exc:
        console.print(f"[yellow]SERP search warning ({clean_q}): {exc}[/yellow]")
    return results


def _extract_hashtags(text: str) -> list[str]:
    seen: set[str] = set()
    tags: list[str] = []
    for raw in _HASHTAG_EXTRACT_RE.findall(text or ""):
        clean = raw.strip()
        if not clean:
            continue
        low = clean.casefold()
        if low not in seen:
            seen.add(low)
            tags.append(f"#{clean}")
    return tags


def inspect_video_seo_full(
    video_id_or_url: str,
    *,
    search_rank: int | None = None,
) -> dict[str, Any]:
    """Deep-inspect a single YouTube video's full SEO metadata (tags, chapters, description, stats)."""
    vid = _extract_youtube_id(video_id_or_url)
    url = f"https://www.youtube.com/watch?v={vid}" if not str(video_id_or_url).startswith("http") else str(video_id_or_url)
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            v = ydl.extract_info(url, download=False) or {}
    except Exception as exc:
        return {"id": vid, "url": url, "search_rank": search_rank, "error": str(exc)}

    if not v:
        return {"id": vid, "url": url, "search_rank": search_rank, "error": "Empty yt-dlp payload"}

    upload_date = str(v.get("upload_date") or "")
    days_old = 30
    if len(upload_date) == 8 and upload_date.isdigit():
        try:
            up_dt = dt.datetime(
                int(upload_date[:4]), int(upload_date[4:6]), int(upload_date[6:8]), tzinfo=dt.timezone.utc
            )
            days_old = max(1, int((dt.datetime.now(dt.timezone.utc) - up_dt).total_seconds() // 86400))
        except ValueError:
            days_old = 30

    view_count = int(v.get("view_count") or 0)
    like_count = int(v.get("like_count") or 0)
    comment_count = int(v.get("comment_count") or 0)
    subs = int(v.get("channel_follower_count") or 0)
    views_per_day = round(view_count / max(1, days_old), 1)
    views_to_subs = round(view_count / max(1, subs), 2) if subs > 0 else 0.0
    engagement_rate = round(((like_count + comment_count) / max(1, view_count)) * 100.0, 2) if view_count > 0 else 0.0

    title = str(v.get("title") or "")
    description = str(v.get("description") or "")[:5000]
    above_the_fold = re.sub(r"\s+", " ", description[:200]).strip()[:160]
    raw_tags = [str(t).strip() for t in (v.get("tags") or []) if str(t).strip()]
    hashtags = _extract_hashtags(f"{title}\n{description}")

    raw_chapters = v.get("chapters") or []
    chapters: list[dict[str, Any]] = []
    if raw_chapters:
        for ch in raw_chapters:
            if not isinstance(ch, dict):
                continue
            start_s = int(round(float(ch.get("start_time") or 0)))
            mm, ss = divmod(start_s, 60)
            hh, mm = divmod(mm, 60)
            time_str = f"{hh:02d}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}"
            chapters.append({"time": time_str, "start_time": start_s, "title": str(ch.get("title") or "").strip()})
    else:
        chapters = parse_chapters_from_description(description)

    has_chapters_from_zero = bool(chapters and int(chapters[0].get("start_time", -1)) == 0 and len(chapters) >= 3)

    return {
        "id": str(v.get("id") or vid),
        "url": str(v.get("webpage_url") or url),
        "search_rank": search_rank,
        "title": title,
        "channel": str(v.get("channel") or v.get("uploader") or ""),
        "channel_id": str(v.get("channel_id") or ""),
        "uploader_id": str(v.get("uploader_id") or ""),
        "channel_url": str(v.get("channel_url") or v.get("uploader_url") or ""),
        "subs": subs,
        "view_count": view_count,
        "like_count": like_count,
        "comment_count": comment_count,
        "duration_sec": int(v.get("duration") or 0),
        "upload_date": upload_date,
        "days_old": days_old,
        "views_per_day": views_per_day,
        "views_to_subs_ratio": views_to_subs,
        "engagement_rate": engagement_rate,
        "tags": raw_tags,
        "categories": list(v.get("categories") or []),
        "description": description,
        "above_the_fold": above_the_fold,
        "hashtags": hashtags,
        "chapters": chapters,
        "has_chapters_from_zero": has_chapters_from_zero,
        "thumbnail_url": str(v.get("thumbnail") or ""),
    }


# ---------------------------------------------------------------------------
# 3. Title Structure Analyzer & On-Page SEO Scoring
# ---------------------------------------------------------------------------


def _build_title_skeleton(title: str) -> str:
    """Normalize concrete numbers into [SỐ] while preserving structural hooks (`?`, `:`, `|`, `[...]`)."""
    s = re.sub(r"\s+", " ", (title or "").strip())
    if not s:
        return ""
    return re.sub(r"\d+(?:[.,]\d+)?%?", "[N]", s)


def analyze_title_structure(title: str, target_query: str = "") -> dict[str, Any]:
    """Classify a title's formula, mobile truncation safety, and keyword front-loading."""
    t = (title or "").strip()
    is_cjk = _has_cjk(t)
    ideal_max = 38 if is_cjk else 68
    front_len = 22 if is_cjk else 40
    front_win = t[:front_len]

    has_question = ("?" in t) or ("？" in t)
    has_number = bool(re.search(r"\d", t))
    has_brackets = bool(re.search(r"[【】\[\]\(\)]", t))
    has_separator = any(sep in t for sep in ("|", "｜", ":", "：", "—", " - "))
    has_versus = bool(_VERSUS_RE.search(t))
    has_curiosity = bool(CURIOSITY_SIGNALS_RE.search(t))
    has_mechanism = bool(_MECHANISM_RE.search(t))
    is_boring = bool(BORING_OPENER_RE.search(t))

    formulas: list[str] = []
    if has_question:
        formulas.append("question_why")
    if has_curiosity and not has_question:
        formulas.append("paradox_contrast")
    if has_number:
        formulas.append("data_number")
    if has_separator:
        formulas.append("two_part_separator")
    if has_brackets:
        formulas.append("bracketed_hook")
    if has_versus:
        formulas.append("comparison_vs")
    if has_mechanism:
        formulas.append("mechanism_decode")
    if not formulas:
        formulas.append("direct_statement")

    q_tokens = _extract_content_tokens(target_query)
    t_tokens = _extract_content_tokens(t)
    front_tokens = _extract_content_tokens(front_win)
    query_coverage = round(len(q_tokens & t_tokens) / max(1, len(q_tokens)), 2) if q_tokens else 0.0
    front_loaded_query = bool(q_tokens and (len(q_tokens & front_tokens) > 0))
    front_has_hook = bool(
        front_loaded_query or has_number and bool(re.search(r"\d", front_win)) or any(sep in front_win for sep in (":", "：", "—", "?"))
    )

    return {
        "title": t,
        "length": len(t),
        "is_cjk": is_cjk,
        "mobile_safe": 1 <= len(t) <= ideal_max,
        "formulas": formulas,
        "primary_formula": formulas[0],
        "has_question": has_question,
        "has_number": has_number,
        "has_brackets": has_brackets,
        "has_separator": has_separator,
        "has_versus": has_versus,
        "has_curiosity_signal": has_curiosity,
        "boring_opener": is_boring,
        "query_coverage": query_coverage,
        "front_loaded_query": front_loaded_query,
        "front_has_hook": front_has_hook,
        "skeleton": _build_title_skeleton(t),
    }


def score_video_seo_onpage(video: dict[str, Any], target_query: str = "") -> dict[str, Any]:
    """Compute a deterministic 0..100 on-page YouTube SEO score with transparent breakdown."""
    title = str(video.get("title") or "")
    description = str(video.get("description") or "")
    above_fold = str(video.get("above_the_fold") or description[:160])
    tags = [str(t) for t in (video.get("tags") or []) if str(t).strip()]
    hashtags = [str(h) for h in (video.get("hashtags") or []) if str(h).strip()]
    chapters = video.get("chapters") or []

    t_info = analyze_title_structure(title, target_query=target_query)
    q_tokens = _extract_content_tokens(target_query)

    # 1. Title keyword relevance & front-loading (25 pts)
    if q_tokens:
        title_kw_pts = int(round(17 * t_info["query_coverage"])) + (8 if t_info["front_loaded_query"] else 0)
    else:
        title_kw_pts = 18 if t_info["front_has_hook"] else 12
    title_kw_pts = min(25, title_kw_pts)

    # 2. Title CTR structure (20 pts)
    ctr_pts = 0
    if t_info["mobile_safe"]:
        ctr_pts += 8
    elif len(title) <= 100:
        ctr_pts += 4
    if t_info["has_curiosity_signal"] or t_info["has_question"]:
        ctr_pts += 7
    if t_info["has_number"] or t_info["has_separator"] or t_info["has_versus"]:
        ctr_pts += 5
    if t_info["boring_opener"]:
        ctr_pts = max(0, ctr_pts - 5)
    ctr_pts = min(20, ctr_pts)

    # 3. Description Above-the-Fold & body depth (20 pts)
    desc_pts = 0
    atf_tokens = _extract_content_tokens(above_fold)
    if q_tokens:
        atf_cov = len(q_tokens & atf_tokens) / max(1, len(q_tokens))
        desc_pts += int(round(10 * min(1.0, atf_cov * 1.4)))
    elif len(above_fold) >= 60:
        desc_pts += 8
    if len(description) >= 350:
        desc_pts += 6
    elif len(description) >= 120:
        desc_pts += 3
    # Penalize comma tag dump in description
    has_tag_dump = bool(re.search(r"(?:tags?|từ\s*khóa|keywords?)\s*[:：]\s*[^\n]{25,}", description, re.I))
    if not has_tag_dump and description:
        desc_pts += 4
    desc_pts = min(20, desc_pts)

    # 4. Chapters (15 pts)
    if video.get("has_chapters_from_zero"):
        chap_pts = 15
    elif len(chapters) >= 3:
        chap_pts = 10
    elif len(chapters) >= 1:
        chap_pts = 5
    else:
        chap_pts = 0

    # 5. Tags hygiene & relevance (10 pts)
    tag_budget = compute_youtube_tags_budget(tags)
    if tags:
        tag_blob_toks = _extract_content_tokens(" ".join(tags))
        tag_cov = len(q_tokens & tag_blob_toks) / max(1, len(q_tokens)) if q_tokens else 0.7
        tag_pts = int(round(6 * min(1.0, tag_cov * 1.3))) + (4 if 3 <= len(tags) <= 18 and tag_budget <= 500 else 2)
        tag_note = f"{len(tags)} tags (~{tag_budget}/500 ký tự)"
    else:
        tag_pts = 0
        tag_note = "0 tags — video xếp hạng nhờ Tiêu đề + Mô tả/Chapters (hoặc kênh có authority lớn)"
    tag_pts = min(10, tag_pts)

    # 6. Hashtags hygiene (10 pts)
    if 1 <= len(hashtags) <= 5:
        hash_pts = 10
    elif 6 <= len(hashtags) <= 10:
        hash_pts = 6
    else:
        hash_pts = 0

    total = max(0, min(100, title_kw_pts + ctr_pts + desc_pts + chap_pts + tag_pts + hash_pts))
    grade = "A" if total >= 82 else ("B" if total >= 65 else ("C" if total >= 48 else "D"))

    takeaways: list[str] = []
    if t_info["front_loaded_query"]:
        takeaways.append("Đưa từ khóa chính vào 40 ký tự đầu tiêu đề")
    if t_info["has_curiosity_signal"] or t_info["has_question"]:
        takeaways.append("Tiêu đề có móc tò mò / câu hỏi mở")
    if video.get("has_chapters_from_zero"):
        takeaways.append(f"Có {len(chapters)} Chapters chuẩn từ 00:00")
    else:
        takeaways.append("Thiếu Chapters từ 00:00 (cơ hội vượt hạng nếu ta gắn Chapters chuẩn)")
    if not tags:
        takeaways.append("Đối thủ bỏ trống ô Tags")

    return {
        "score": total,
        "grade": grade,
        "title_analysis": t_info,
        "tag_note": tag_note,
        "has_tag_dump_in_desc": has_tag_dump,
        "breakdown": {
            "title_keyword_pts": title_kw_pts,
            "title_ctr_pts": ctr_pts,
            "description_pts": desc_pts,
            "chapters_pts": chap_pts,
            "tags_pts": tag_pts,
            "hashtags_pts": hash_pts,
        },
        "takeaways": takeaways,
    }


# ---------------------------------------------------------------------------
# 4. Smart & Safe Competitor Tag Extraction
# ---------------------------------------------------------------------------


def _build_competitor_brand_blocklist(
    videos: list[dict[str, Any]],
    channels: list[dict[str, Any]] | None = None,
) -> set[str]:
    """Collect normalized channel names & handles without blocking generic topic words in brackets."""
    blocked: set[str] = set()

    def _add_brand_candidates(raw_name: str, is_handle: bool = False) -> None:
        val = str(raw_name or "").strip().lstrip("@")
        if not val:
            return
        candidates: list[str] = []
        if is_handle:
            candidates.append(val)
        else:
            no_brackets = re.sub(r"【[^】]*】|\[[^\]]*\]|\([^)]*\)|（[^）]*）", " ", val).strip()
            no_brackets = re.sub(r"\s+", " ", no_brackets)
            if no_brackets:
                candidates.append(no_brackets)
                stem = re.split(r"[|｜/／]", no_brackets, maxsplit=1)[0].strip()
                if stem and len(stem) >= 3 and stem not in candidates:
                    candidates.append(stem)
            else:
                candidates.append(val)
        for cand in candidates:
            low = cand.casefold()
            norm = low if _has_cjk(cand) else _strip_accents(low)
            for variant in (
                low,
                norm,
                re.sub(r"[\s_\-]+", "", low),
                re.sub(r"[\s_\-]+", "", norm),
            ):
                if len(variant) >= 4:
                    blocked.add(variant)

    for v in videos or []:
        _add_brand_candidates(str(v.get("channel") or ""), is_handle=False)
        _add_brand_candidates(str(v.get("uploader_id") or ""), is_handle=True)

    for ch in channels or []:
        _add_brand_candidates(str(ch.get("channel_title") or ch.get("channel") or ""), is_handle=False)
        vanity = str(ch.get("vanity_handle") or ch.get("vanity_url") or "")
        if "/@" in vanity:
            vanity = vanity.split("/@", 1)[1]
        _add_brand_candidates(vanity, is_handle=True)

    return blocked


def _classify_tag_rejection(
    tag: str,
    brand_blocklist: set[str],
    *,
    excluded_tags: set[str] | None = None,
    protected_topic_tokens: set[str] | None = None,
) -> str | None:
    """Return rejection reason if tag violates YouTube policy, genre fit, or copies competitor branding."""
    t = (tag or "").strip()
    if len(t) < 2 or len(t) > 60:
        return "invalid_length"
    if t.startswith("#") or "," in t or ANGLE_BRACKET_RE.search(t):
        return "forbidden_chars"

    low = t.casefold()
    norm = low if _has_cjk(t) else _strip_accents(low)
    compact = re.sub(r"[\s_\-]+", "", low)
    compact_norm = re.sub(r"[\s_\-]+", "", norm)

    if excluded_tags:
        excl_fold = {e.casefold() for e in excluded_tags}
        if low in excl_fold or compact in excl_fold:
            return "mismatched_genre_tag"

    for rv in RIVAL_PLATFORM_WORDS:
        if re.search(rf"\b{re.escape(rv)}\b", low) or re.search(rf"\b{re.escape(rv)}\b", norm):
            return "rival_platform"

    if protected_topic_tokens:
        t_toks = _extract_content_tokens(t)
        if t_toks and t_toks.issubset(protected_topic_tokens) and low not in brand_blocklist and compact not in brand_blocklist:
            return None

    for cand in (low, norm, compact, compact_norm):
        if cand in brand_blocklist:
            return "competitor_brand_name"
        if len(cand) >= 5 and any((b in cand or cand in b) for b in brand_blocklist if len(b) >= 5):
            return "competitor_brand_name"
    return None


def extract_and_sanitize_tags(
    videos: list[dict[str, Any]],
    *,
    target_query: str = "",
    autocomplete_keywords: list[str] | None = None,
    own_brand_tags: list[str] | None = None,
    lang: str = "vi",
    max_tags: int = 12,
    max_budget: int = YOUTUBE_TAGS_SAFE_MAX,
) -> dict[str, Any]:
    """
    Extract raw tags per competitor video AND synthesize a clean, policy-safe
    `recommended_safe_tags` list ready for YouTube Studio (<= 450/500 chars).
    """
    brand_blocklist = _build_competitor_brand_blocklist(videos)
    query_tokens = _extract_content_tokens(target_query)
    protected_tokens: set[str] = set(query_tokens)
    for kw in autocomplete_keywords or []:
        protected_tokens.update(_extract_content_tokens(str(kw)))
    excluded = JA_EXCLUDED_FORMAT_TAGS if lang.lower() == "ja" else None

    tag_stats: dict[str, dict[str, Any]] = {}
    filtered_out: list[dict[str, str]] = []
    seen_filtered: set[tuple[str, str]] = set()
    per_video_raw: list[dict[str, Any]] = []

    for idx, v in enumerate(videos, 1):
        rank = int(v.get("search_rank") or idx)
        raw_tags = [str(t).strip() for t in (v.get("tags") or []) if str(t).strip()]
        per_video_raw.append(
            {
                "id": v.get("id", ""),
                "search_rank": rank,
                "channel": v.get("channel", ""),
                "title": v.get("title", ""),
                "view_count": int(v.get("view_count") or 0),
                "raw_tags": raw_tags,
            }
        )
        rank_weight = 1.0 / math.sqrt(max(1, rank))
        for raw_t in raw_tags:
            reason = _classify_tag_rejection(
                raw_t,
                brand_blocklist,
                excluded_tags=excluded,
                protected_topic_tokens=protected_tokens,
            )
            if reason:
                key = (raw_t.casefold(), reason)
                if key not in seen_filtered:
                    seen_filtered.add(key)
                    filtered_out.append(
                        {"tag": raw_t, "reason": reason, "source_channel": str(v.get("channel") or "")}
                    )
                continue

            norm_key = _norm_tag_key(raw_t)
            toks = _extract_content_tokens(raw_t)
            topic_overlap = (len(toks & query_tokens) / max(1, len(query_tokens))) if query_tokens else 0.3
            has_dia = (not _has_cjk(raw_t)) and (raw_t != _strip_accents(raw_t))
            entry = tag_stats.setdefault(
                norm_key,
                {
                    "tag": raw_t,
                    "freq": 0,
                    "score": 0.0,
                    "channels": set(),
                    "best_rank": rank,
                    "has_diacritics": has_dia,
                },
            )
            if has_dia and not entry["has_diacritics"]:
                entry["tag"] = raw_t
                entry["has_diacritics"] = True
            entry["freq"] += 1
            entry["best_rank"] = min(entry["best_rank"], rank)
            entry["channels"].add(str(v.get("channel") or v.get("id") or idx))
            entry["score"] += rank_weight * (1.0 + 1.5 * topic_overlap)

    ranked_competitor_tags = sorted(
        (
            {
                "tag": info["tag"],
                "freq": info["freq"],
                "channel_count": len(info["channels"]),
                "best_rank": info["best_rank"],
                "score": round(info["score"] + 0.5 * len(info["channels"]), 2),
            }
            for info in tag_stats.values()
        ),
        key=lambda x: (x["score"], x["freq"], -x["best_rank"]),
        reverse=True,
    )

    selected: list[str] = []
    seen_selected: set[str] = set()

    def _try_add(candidate: str) -> bool:
        c = re.sub(r"\s+", " ", (candidate or "").strip())
        if not c or len(selected) >= max_tags:
            return False
        if _classify_tag_rejection(c, set(), excluded_tags=excluded):
            return False
        low = _norm_tag_key(c) or c.casefold()
        if low in seen_selected:
            return False
        trial = [*selected, c]
        if compute_youtube_tags_budget(trial) > max_budget:
            return False
        selected.append(c)
        seen_selected.add(low)
        return True

    # A. Own channel brand tag(s) first (max 2)
    for bt in (own_brand_tags or [])[:2]:
        _try_add(bt)

    # B. Seed query itself if concise
    if target_query and len(target_query.strip()) <= 50:
        _try_add(target_query.strip())

    # C. Top clean competitor tags
    for item in ranked_competitor_tags:
        if len(selected) >= max_tags:
            break
        _try_add(item["tag"])

    # D. Supplement with high-intent YouTube Autocomplete long-tails
    for kw in (autocomplete_keywords or []):
        if len(selected) >= max_tags:
            break
        _try_add(kw)

    # E. For Vietnamese evergreen SEO, include up to 2 accent-stripped search variants if space allows
    if lang.lower() == "vi":
        added_no_accent = 0
        for base_tag in list(selected):
            if added_no_accent >= 2 or len(selected) >= max_tags:
                break
            ascii_var = _strip_accents(base_tag).lower()
            if ascii_var != base_tag.lower() and _try_add(ascii_var):
                added_no_accent += 1

    budget = compute_youtube_tags_budget(selected)
    return {
        "recommended_safe_tags": selected,
        "recommended_tags_csv": format_youtube_tags_csv(selected),
        "budget_chars": budget,
        "budget_limit": max_budget,
        "hard_limit": 500,
        "ranked_competitor_tags": ranked_competitor_tags[:30],
        "filtered_out_tags": filtered_out,
        "per_video_raw_tags": per_video_raw,
    }


# ---------------------------------------------------------------------------
# 5. Competitor Title Playbook & Keyword Opportunity Analyzer
# ---------------------------------------------------------------------------


def synthesize_title_playbook(
    videos: list[dict[str, Any]],
    *,
    target_query: str = "",
    lang: str = "vi",
) -> dict[str, Any]:
    """Extract competitor title patterns, top winning keywords, and 3 A/B title blueprints."""
    valid = [v for v in videos if (v.get("title") or "").strip()]
    if not valid:
        return {
            "sample_size": 0,
            "length_stats": {"min": 0, "median": 0, "max": 0},
            "formula_distribution": {},
            "top_title_tokens": [],
            "top_title_examples": [],
            "ab_title_blueprints": [],
        }

    analyses = [analyze_title_structure(v["title"], target_query=target_query) for v in valid]
    lengths = [a["length"] for a in analyses]
    formula_counts = collections.Counter(f for a in analyses for f in a["formulas"])
    n = len(analyses)
    formula_pct = {k: round(100.0 * cnt / n, 1) for k, cnt in formula_counts.most_common()}

    tok_counter: collections.Counter[str] = collections.Counter()
    for v in valid:
        tok_counter.update(_extract_content_tokens(v["title"]))
    top_tokens = [{"token": t, "hits": c} for t, c in tok_counter.most_common(12)]

    # Sort examples by views_per_day / view_count to highlight what actually performs
    sorted_examples = sorted(
        valid,
        key=lambda x: (float(x.get("views_per_day") or 0), int(x.get("view_count") or 0)),
        reverse=True,
    )
    top_examples = [
        {
            "search_rank": v.get("search_rank"),
            "title": v["title"],
            "channel": v.get("channel", ""),
            "view_count": int(v.get("view_count") or 0),
            "views_per_day": float(v.get("views_per_day") or 0),
            "skeleton": analyze_title_structure(v["title"], target_query).get("skeleton", ""),
            "formulas": analyze_title_structure(v["title"], target_query).get("formulas", []),
        }
        for v in sorted_examples[:5]
    ]

    topic_label = target_query.strip() or (top_tokens[0]["token"] if top_tokens else "Chủ đề chính")
    if lang.lower() == "ja":
        blueprints = [
            {"angle": "1. Nghịch lý / Câu hỏi mở (Browse/Home)", "template": f"なぜ{topic_label}は[結果/逆説]なのか？[数字]で見えた意外な正体"},
            {"angle": "2. Cơ chế ẩn / Giải mã (Search/Evergreen)", "template": f"{topic_label}の仕組み：[構造・裏側]を徹底解説"},
            {"angle": "3. Đối chiếu / Phản biện định kiến (CTR)", "template": f"{topic_label}の誤算｜[比較対象]と決定的に違う理由"},
        ]
    elif lang.lower() == "pl":
        blueprints = [
            {"angle": "1. Paradoks / Pytanie otwarte (Browse/Home)", "template": f"Dlaczego {topic_label} [zaskakujący skutek]? Liczby nie kłamią"},
            {"angle": "2. Ukryty mechanizm (Search/Evergreen)", "template": f"{topic_label}: ukryty mechanizm, o którym rzadko się mówi"},
            {"angle": "3. Zderzenie faktów / Kontra (CTR)", "template": f"Pułapka {topic_label} | Kto naprawdę płaci rachunek?"},
        ]
    elif lang.lower() == "de":
        blueprints = [
            {"angle": "1. Nghịch lý / Câu hỏi mở (Browse/Home)", "template": f"Warum {topic_label} [überraschende Folge]? Die Daten zeigen es"},
            {"angle": "2. Cơ chế ẩn / Giải mã (Search/Evergreen)", "template": f"{topic_label}: Das verborgene Prinzip dahinter einfach erklärt"},
            {"angle": "3. Nghe ngủ / Hành trình chiều sâu (Doku zum Einschlafen)", "template": f"Reise durch {topic_label} | Ruhige Doku zum Einschlafen"},
        ]
    elif lang.lower() == "en":
        blueprints = [
            {"angle": "1. Paradox / Open Question (Browse/Home)", "template": f"Why {topic_label} Keeps [Surprising Outcome]"},
            {"angle": "2. Hidden Mechanism (Search/Evergreen)", "template": f"The Hidden Economics Behind {topic_label}"},
            {"angle": "3. Contrarian / Versus (CTR)", "template": f"{topic_label}: What Most Analysts Miss"},
        ]
    else:
        blueprints = [
            {"angle": "1. Nghịch lý / Câu hỏi mở (Browse/Home)", "template": f"{topic_label}: Vì Sao [Nghịch Lý Thực Tế] Vẫn Tiếp Diễn?"},
            {"angle": "2. Cơ chế ẩn / Quy luật (Search/Evergreen)", "template": f"Giải Mã Cơ Chế Đằng Sau {topic_label}: Dòng Tiền Chảy Về Đâu?"},
            {"angle": "3. Trực diện / Phản biện định kiến (CTR)", "template": f"Cái Bẫy Của {topic_label}: Điều Số Đông Đang Hiểu Nhầm"},
        ]

    return {
        "sample_size": n,
        "length_stats": {
            "min": min(lengths),
            "median": int(round(statistics.median(lengths))),
            "max": max(lengths),
            "mobile_safe_pct": round(100.0 * sum(1 for a in analyses if a["mobile_safe"]) / n, 1),
            "front_loaded_pct": round(100.0 * sum(1 for a in analyses if a["front_loaded_query"]) / n, 1),
            "curiosity_pct": round(100.0 * sum(1 for a in analyses if a["has_curiosity_signal"] or a["has_question"]) / n, 1),
        },
        "formula_distribution": formula_pct,
        "top_title_tokens": top_tokens,
        "top_title_examples": top_examples,
        "ab_title_blueprints": blueprints,
    }


def compute_keyword_opportunity(
    query: str,
    videos: list[dict[str, Any]],
    autocomplete: dict[str, Any],
) -> dict[str, Any]:
    """Score SEO opportunity based on viewer demand signals vs competitor on-page gaps."""
    sugg_count = len(autocomplete.get("all_keywords") or [])
    if not videos:
        return {
            "query": query,
            "opportunity_score": min(100, 40 + sugg_count),
            "difficulty": "Unknown",
            "autocomplete_count": sugg_count,
            "serp_gaps": [],
        }

    subs_list = [int(v.get("subs") or 0) for v in videos if int(v.get("subs") or 0) > 0]
    vpd_list = [float(v.get("views_per_day") or 0) for v in videos]
    seo_scores = [int((v.get("seo_audit") or {}).get("score") or 0) for v in videos]

    median_subs = int(statistics.median(subs_list)) if subs_list else 0
    median_vpd = round(statistics.median(vpd_list), 1) if vpd_list else 0.0
    avg_seo = round(sum(seo_scores) / max(1, len(seo_scores)), 1)

    no_chapters_cnt = sum(1 for v in videos if not v.get("has_chapters_from_zero"))
    no_tags_cnt = sum(1 for v in videos if not (v.get("tags") or []))
    long_title_cnt = sum(1 for v in videos if not ((v.get("seo_audit") or {}).get("title_analysis") or {}).get("mobile_safe", True))

    n = len(videos)
    gaps: list[str] = []
    if no_chapters_cnt / n >= 0.4:
        gaps.append(f"{no_chapters_cnt}/{n} video top chưa có Chapters từ 00:00 — gắn Chapters rõ từ khóa giúp dễ chiếm Key Moments.")
    if no_tags_cnt / n >= 0.4:
        gaps.append(f"{no_tags_cnt}/{n} video top bỏ trống ô Tags — đối thủ phụ thuộc thuần vào uy tín kênh.")
    if long_title_cnt / n >= 0.4:
        lim_lbl = "38 ký tự CJK" if _has_cjk(query) else "68 ký tự"
        gaps.append(f"{long_title_cnt}/{n} video top đặt tiêu đề vượt {lim_lbl} (dễ bị cắt trên mobile) — viết gọn lại sẽ lợi CTR.")
    if any(float(v.get("views_to_subs_ratio") or 0) >= 1.5 for v in videos):
        gaps.append("Có video kênh nhỏ/vừa vượt > 1.5x sub -> thuật toán Search/Suggested đang khát chủ đề này.")

    # Score: demand (autocomplete + views/day) + on-page weakness - giant channel dominance
    demand_pts = min(35, sugg_count * 0.8 + min(15, median_vpd / 150.0))
    gap_pts = min(40, (100 - avg_seo) * 0.55 + (no_chapters_cnt / n) * 15)
    small_channel_bonus = 25 if median_subs < 100_000 else (15 if median_subs < 400_000 else 6)
    opp_score = int(max(5, min(98, round(demand_pts + gap_pts + small_channel_bonus))))
    difficulty = "Low" if (median_subs < 80_000 and avg_seo < 65) else ("High" if median_subs >= 400_000 and avg_seo >= 75 else "Medium")

    return {
        "query": query,
        "opportunity_score": opp_score,
        "difficulty": difficulty,
        "autocomplete_count": sugg_count,
        "median_top_subs": median_subs,
        "median_views_per_day": median_vpd,
        "avg_top_seo_score": avg_seo,
        "serp_gaps": gaps,
    }


# ---------------------------------------------------------------------------
# 6. High-Level Orchestrators & Plan Enrichment
# ---------------------------------------------------------------------------


def parse_channel_keywords(raw_keywords: str) -> list[str]:
    """Parse YouTube channelMetadataRenderer.keywords preserving quoted multi-word phrases."""
    s = (raw_keywords or "").strip()
    if not s:
        return []
    tokens: list[str]
    try:
        tokens = shlex.split(s)
    except ValueError:
        tokens = re.findall(r'"([^"]+)"|\'([^\']+)\'|([^\s]+)', s)
        tokens = [next((g for g in tup if g), "") for tup in tokens]

    seen: set[str] = set()
    cleaned: list[str] = []
    for tok in tokens:
        t = re.sub(r"\s+", " ", str(tok or "").strip())
        if not t:
            continue
        k = _norm_tag_key(t) or t.casefold()
        if k not in seen:
            seen.add(k)
            cleaned.append(t)
    return cleaned


def _normalize_channel_about_url(channel_url: str) -> tuple[str, str]:
    base = (channel_url or "").strip().rstrip("/")
    for suffix in ("/about", "/videos", "/shorts", "/streams", "/featured", "/playlists"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base, f"{base}/about"


def inspect_channel_seo_profile(
    channel_url: str,
    *,
    fetch_uploads: bool = True,
    max_videos: int = 20,
    lang: str = "ja",
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Extract competitor channel SEO signals (/about keywords, description, vanity handle) + Winners vs Losers."""
    base_url, about_url = _normalize_channel_about_url(channel_url)
    profile: dict[str, Any] = {
        "channel_url": base_url,
        "about_url": about_url,
        "channel_id": "",
        "channel_title": "",
        "vanity_handle": "",
        "channel_keywords": [],
        "channel_description": "",
        "subs": 0,
        "median_views": 0,
        "winner_avg_views": 0,
        "loser_avg_views": 0,
        "median_duration_sec": 0,
        "top_breakout_ratio": 0.0,
        "winning_tokens": [],
        "structural_title_patterns": {},
        "top_winners": [],
        "errors": [],
    }

    if not base_url:
        profile["errors"].append("Empty channel_url")
        return profile

    try:
        resp = httpx.get(
            about_url,
            headers={
                "User-Agent": SUGGEST_HEADERS["User-Agent"],
                "Accept-Language": f"{(lang or 'ja').strip()},en;q=0.5",
            },
            cookies={"CONSENT": "YES+cb"},
            follow_redirects=True,
            timeout=timeout,
        )
        resp.raise_for_status()
        body = resp.text
        m = re.search(r"var ytInitialData = (\{.*?\});</script>", body)
        if m:
            data = json.loads(m.group(1))
            meta = (data.get("metadata") or {}).get("channelMetadataRenderer") or {}
            profile["channel_id"] = str(meta.get("externalId") or "").strip()
            profile["channel_title"] = str(meta.get("title") or "").strip()
            vanity = str(meta.get("vanityChannelUrl") or "").strip()
            if "/@" in vanity:
                profile["vanity_handle"] = "@" + vanity.split("/@", 1)[1].strip("/")
            else:
                profile["vanity_handle"] = vanity
            profile["channel_description"] = str(meta.get("description") or "").strip()
            profile["channel_keywords"] = parse_channel_keywords(str(meta.get("keywords") or ""))
        else:
            kw_m = re.search(r'<meta\s+name=["\']keywords["\']\s+content=["\']([^"\']*)["\']', body, re.I)
            desc_m = re.search(r'<meta\s+name=["\']description["\']\s+content=["\']([^"\']*)["\']', body, re.I)
            title_m = re.search(r"<title>(.*?)</title>", body, re.I | re.S)
            if kw_m:
                raw_kw = html.unescape(kw_m.group(1))
                profile["channel_keywords"] = [x.strip() for x in raw_kw.split(",") if x.strip()]
            if desc_m:
                profile["channel_description"] = html.unescape(desc_m.group(1)).strip()
            if title_m and not profile["channel_title"]:
                profile["channel_title"] = html.unescape(title_m.group(1)).replace(" - YouTube", "").strip()
            if not kw_m and not desc_m:
                profile["errors"].append("ytInitialData & meta keywords not found on /about")
    except Exception as exc:
        profile["errors"].append(f"/about fetch error: {exc}")

    if fetch_uploads:
        try:
            fetched = fetch_channel_uploads_detailed(base_url, max_videos=max_videos)
            uploads = fetched.get("uploads") or []
            subs = int(fetched.get("subs") or 0)
            wvl = analyze_winners_vs_losers(uploads, subs=subs)
            if not profile["channel_title"] and fetched.get("channel_title"):
                profile["channel_title"] = str(fetched.get("channel_title") or "")
            if not profile["channel_url"] and fetched.get("channel_url"):
                profile["channel_url"] = str(fetched.get("channel_url") or "")
            profile["subs"] = subs
            profile["median_views"] = int(wvl.get("median_views") or 0)
            profile["winner_avg_views"] = int(wvl.get("winner_avg_views") or 0)
            profile["loser_avg_views"] = int(wvl.get("loser_avg_views") or 0)
            profile["winning_tokens"] = list(wvl.get("winning_tokens") or [])
            profile["structural_title_patterns"] = dict(wvl.get("structural_title_patterns") or {})
            durs = [int(u.get("duration_sec") or 0) for u in uploads if int(u.get("duration_sec") or 0) > 0]
            profile["median_duration_sec"] = int(round(statistics.median(durs))) if durs else 0
            max_views = max((int(u.get("view_count") or 0) for u in uploads), default=0)
            profile["top_breakout_ratio"] = round(max_views / max(1, subs), 2) if subs > 0 else 0.0
            profile["top_winners"] = list((wvl.get("winners") or [])[:3])
        except Exception as exc:
            profile["errors"].append(f"uploads inspect error: {exc}")

    return profile


def synthesize_channel_keywords(
    channel_profiles: list[dict[str, Any]],
    videos: list[dict[str, Any]] | None = None,
    *,
    own_brand_tags: list[str] | None = None,
    lang: str = "ja",
    max_tags: int = 18,
    max_budget: int = YOUTUBE_TAGS_SAFE_MAX,
) -> dict[str, Any]:
    """Synthesize safe, clean YouTube Channel Keywords (Cài đặt > Kênh) from competitor /about keywords."""
    brand_blocklist = _build_competitor_brand_blocklist(videos or [], channels=channel_profiles)
    excluded = JA_EXCLUDED_FORMAT_TAGS if lang.lower() == "ja" else None

    kw_stats: dict[str, dict[str, Any]] = {}
    filtered_out: list[dict[str, str]] = []
    seen_filtered: set[tuple[str, str]] = set()
    per_channel_raw: list[dict[str, Any]] = []

    for ch in channel_profiles or []:
        ch_name = str(ch.get("channel_title") or ch.get("channel_url") or "")
        raw_kws = [str(k).strip() for k in (ch.get("channel_keywords") or []) if str(k).strip()]
        per_channel_raw.append(
            {
                "channel_title": ch_name,
                "vanity_handle": ch.get("vanity_handle", ""),
                "subs": int(ch.get("subs") or 0),
                "raw_keywords": raw_kws,
            }
        )
        breakout = float(ch.get("top_breakout_ratio") or 0.0)
        med_v = int(ch.get("median_views") or 0)
        ch_weight = 1.0 + min(2.0, breakout * 0.15) + min(1.0, med_v / 30000.0)

        for kw in raw_kws:
            reason = _classify_tag_rejection(kw, brand_blocklist, excluded_tags=excluded)
            if reason:
                fkey = (kw.casefold(), reason)
                if fkey not in seen_filtered:
                    seen_filtered.add(fkey)
                    filtered_out.append({"tag": kw, "reason": reason, "source_channel": ch_name})
                continue

            nkey = _norm_tag_key(kw)
            entry = kw_stats.setdefault(
                nkey,
                {"tag": kw, "freq": 0, "score": 0.0, "channels": set()},
            )
            entry["freq"] += 1
            entry["channels"].add(ch_name or str(ch.get("channel_url") or ""))
            entry["score"] += ch_weight

    ranked = sorted(
        (
            {
                "tag": info["tag"],
                "freq": info["freq"],
                "channel_count": len(info["channels"]),
                "score": round(info["score"] + 0.75 * len(info["channels"]), 2),
            }
            for info in kw_stats.values()
        ),
        key=lambda x: (x["channel_count"], x["score"], x["freq"]),
        reverse=True,
    )

    selected: list[str] = []
    seen_sel: set[str] = set()

    def _try_add(candidate: str) -> bool:
        c = re.sub(r"\s+", " ", (candidate or "").strip())
        if not c or len(selected) >= max_tags:
            return False
        if _classify_tag_rejection(c, set(), excluded_tags=excluded):
            return False
        nkey = _norm_tag_key(c) or c.casefold()
        if nkey in seen_sel:
            return False
        trial = [*selected, c]
        if compute_youtube_tags_budget(trial) > max_budget:
            return False
        selected.append(c)
        seen_sel.add(nkey)
        return True

    for bt in (own_brand_tags or [])[:2]:
        _try_add(bt)
    for item in ranked:
        if len(selected) >= max_tags:
            break
        _try_add(item["tag"])

    return {
        "recommended_channel_keywords": selected,
        "recommended_channel_keywords_csv": format_youtube_tags_csv(selected),
        "budget_chars": compute_youtube_tags_budget(selected),
        "budget_limit": max_budget,
        "hard_limit": 500,
        "ranked_competitor_channel_keywords": ranked[:30],
        "filtered_out_channel_keywords": filtered_out,
        "per_channel_raw_keywords": per_channel_raw,
    }


def _inspect_videos_parallel(items: list[dict[str, Any]], max_workers: int = 4) -> list[dict[str, Any]]:
    if not items:
        return []

    def _job(item: dict[str, Any]) -> dict[str, Any]:
        rank = item.get("search_rank")
        url_or_id = item.get("url") or item.get("id") or ""
        res = inspect_video_seo_full(str(url_or_id), search_rank=rank)
        # Preserve flat-search fallback metadata if deep inspect missed anything
        for k in ("title", "channel", "channel_id", "channel_url", "view_count", "duration_sec"):
            if not res.get(k) and item.get(k):
                res[k] = item[k]
        return res

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(items)))) as pool:
        return list(pool.map(_job, items))


def run_unified_seo_research(
    *,
    topic: str = "",
    competitor_channels: list[str] | None = None,
    competitor_videos: list[str] | None = None,
    channel_id: str = "",
    lang: str = "",
    geo: str = "",
    top_n: int = 8,
    deep_winners: int = 5,
    expand_modifiers: bool = True,
) -> dict[str, Any]:
    """Run full SEO intelligence across topic SERP, competitor channels, and explicit video URLs."""
    locale = resolve_locale_profile(channel_id=channel_id, lang=lang, geo=geo)
    clean_topic = (topic or "").strip()
    comp_channels = [c.strip() for c in (competitor_channels or []) if c and c.strip()]
    comp_videos = [v.strip() for v in (competitor_videos or []) if v and v.strip()]

    if not clean_topic and not comp_channels and not comp_videos:
        raise ValueError("Cần cung cấp ít nhất một trong các tham số: --topic, --competitor-channels, hoặc --competitor-videos")

    # 1. Autocomplete keywords
    autocomplete = (
        fetch_youtube_autocomplete(
            clean_topic,
            lang=locale["lang"],
            geo=locale["gl"],
            expand_modifiers=expand_modifiers,
        )
        if clean_topic
        else {"seed": "", "lang": locale["lang"], "geo": locale["gl"], "seed_suggestions": [], "expanded_suggestions": [], "all_keywords": [], "errors": []}
    )

    # 2. SERP Top Videos for Topic
    serp_candidates = (
        search_top_seo_videos(clean_topic, limit=top_n, lang=locale["lang"])
        if clean_topic
        else []
    )
    inspected_serp = _inspect_videos_parallel(serp_candidates)

    # 3. Competitor Channel Analysis (Winners vs Losers + /about Channel SEO + deep inspect top Winners)
    channel_reports: list[dict[str, Any]] = []
    channel_winner_videos: list[dict[str, Any]] = []
    for ch_url in comp_channels:
        about_prof = inspect_channel_seo_profile(ch_url, fetch_uploads=False, lang=locale["lang"])
        fetched = fetch_channel_uploads_detailed(ch_url, max_videos=24)
        wvl = analyze_winners_vs_losers(fetched.get("uploads") or [], subs=int(fetched.get("subs") or 0))
        top_w = (wvl.get("winners") or [])[:max(1, deep_winners)]
        deep_w = _inspect_videos_parallel(
            [{"id": u["id"], "url": u["url"], "search_rank": idx + 1} for idx, u in enumerate(top_w)]
        )
        channel_winner_videos.extend(deep_w)
        channel_reports.append(
            {
                "channel_url": fetched.get("channel_url") or ch_url,
                "channel_title": fetched.get("channel_title") or about_prof.get("channel_title") or "",
                "vanity_handle": about_prof.get("vanity_handle") or "",
                "channel_keywords": about_prof.get("channel_keywords") or [],
                "channel_description": about_prof.get("channel_description") or "",
                "subs": int(fetched.get("subs") or 0),
                "median_views": wvl.get("median_views", 0),
                "winner_avg_views": wvl.get("winner_avg_views", 0),
                "loser_avg_views": wvl.get("loser_avg_views", 0),
                "winning_tokens": wvl.get("winning_tokens", []),
                "structural_title_patterns": wvl.get("structural_title_patterns", {}),
                "winners_inspected": deep_w,
            }
        )

    # 4. Explicit competitor videos
    explicit_deep = _inspect_videos_parallel(
        [{"url": v, "search_rank": idx + 1} for idx, v in enumerate(comp_videos)]
    )

    # Merge unique inspected videos preserving SERP order first
    all_videos: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for v in [*inspected_serp, *explicit_deep, *channel_winner_videos]:
        vid = str(v.get("id") or "")
        if not vid or vid in seen_ids:
            continue
        seen_ids.add(vid)
        v["seo_audit"] = score_video_seo_onpage(v, target_query=clean_topic)
        all_videos.append(v)

    tag_intel = extract_and_sanitize_tags(
        all_videos,
        target_query=clean_topic,
        autocomplete_keywords=autocomplete.get("all_keywords") or [],
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=locale["lang"],
    )
    channel_tag_intel = synthesize_channel_keywords(
        channel_reports,
        videos=all_videos,
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=locale["lang"],
    )
    title_playbook = synthesize_title_playbook(all_videos, target_query=clean_topic, lang=locale["lang"])
    opportunity = compute_keyword_opportunity(clean_topic, inspected_serp or all_videos, autocomplete)

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "locale": locale,
        "topic": clean_topic,
        "opportunity": opportunity,
        "autocomplete": autocomplete,
        "top_videos": all_videos,
        "competitor_channels": channel_reports,
        "channel_tag_intel": channel_tag_intel,
        "title_playbook": title_playbook,
        "tag_intel": tag_intel,
    }


def run_topic_taste_and_competitor_audit(
    *,
    topic: str,
    channel_id: str = "",
    pillar: str = "",
    ref_url: str = "",
    lang: str = "",
    geo: str = "",
    top_n: int = 8,
    top_channels: int = 4,
    deep_winners: int = 3,
    extra_competitor_channels: list[str] | None = None,
) -> dict[str, Any]:
    """
    Topic-First Market Taste & Competitor Channel SEO Audit:
    1) Check Channel-Fit Routing & inventory dedup (if channel_id provided)
    2) Measure target-market demand & audience taste on SERP (Autocomplete + breakouts)
    3) Auto-discover top target-language competitor channels, inspect their /about SEO + Winners vs Losers
    4) Synthesize clean Channel Keywords (`tag kênh`) + Video Tags + 3 A/B title angles
    """
    clean_topic = (topic or "").strip()
    if not clean_topic:
        raise ValueError("Cần truyền --topic để thẩm định thị hiếu & giải phẫu đối thủ.")

    locale = resolve_locale_profile(channel_id=channel_id, lang=lang, geo=geo)
    target_lang = locale["lang"]

    # Step A: Channel-Fit Routing & Inventory Dedup Gate
    channel_gate: dict[str, Any] | None = None
    if channel_id:
        channel_gate = audit_topic_for_channel(
            channel_id=channel_id,
            topic=clean_topic,
            pillar=pillar,
            reference_url=ref_url,
        )

    # Step B: Autocomplete + SERP search + Deep inspect SERP videos
    autocomplete = fetch_youtube_autocomplete(
        clean_topic,
        lang=target_lang,
        geo=locale["gl"],
        expand_modifiers=True,
    )
    serp_candidates = search_top_seo_videos(clean_topic, limit=top_n, lang=target_lang)
    inspected_serp = _inspect_videos_parallel(serp_candidates)
    for v in inspected_serp:
        v["seo_audit"] = score_video_seo_onpage(v, target_query=clean_topic)

    # Step C: Target-market taste & breakout metrics
    n_serp = len(inspected_serp)
    if target_lang == "ja":
        target_lang_videos = [v for v in inspected_serp if _has_cjk(str(v.get("title") or ""))]
    else:
        target_lang_videos = list(inspected_serp)
    target_lang_cnt = len(target_lang_videos)
    target_lang_ratio = round(target_lang_cnt / max(1, n_serp), 2) if n_serp else 0.0

    small_breakouts = sorted(
        (
            {
                "id": v.get("id", ""),
                "title": v.get("title", ""),
                "url": v.get("url", ""),
                "channel": v.get("channel", ""),
                "subs": int(v.get("subs") or 0),
                "view_count": int(v.get("view_count") or 0),
                "views_to_subs_ratio": float(v.get("views_to_subs_ratio") or 0.0),
                "views_per_day": float(v.get("views_per_day") or 0.0),
            }
            for v in target_lang_videos
            if 0 < int(v.get("subs") or 0) <= 50_000 and float(v.get("views_to_subs_ratio") or 0.0) >= 1.5
        ),
        key=lambda x: (x["views_to_subs_ratio"], x["view_count"]),
        reverse=True,
    )

    durs = [int(v.get("duration_sec") or 0) for v in target_lang_videos if int(v.get("duration_sec") or 0) > 0]
    median_dur_sec = int(round(statistics.median(durs))) if durs else 0
    vpd_vals = [float(v.get("views_per_day") or 0.0) for v in target_lang_videos]
    median_vpd = round(statistics.median(vpd_vals), 1) if vpd_vals else 0.0
    avg_seo = round(
        sum(int((v.get("seo_audit") or {}).get("score") or 0) for v in inspected_serp) / max(1, n_serp),
        1,
    )
    sugg_count = len(autocomplete.get("all_keywords") or [])

    demand_pts = min(25.0, sugg_count * 2.5)
    market_fit_pts = round(20.0 * target_lang_ratio, 1)
    velocity_pts = min(20.0, median_vpd / 30.0)
    breakout_pts = 20.0 if len(small_breakouts) >= 2 else (12.0 if len(small_breakouts) == 1 else 4.0)
    seo_gap_pts = min(15.0, round(max(0.0, (100.0 - avg_seo) * 0.25), 1))
    taste_score = int(max(0, min(100, round(demand_pts + market_fit_pts + velocity_pts + breakout_pts + seo_gap_pts))))

    if channel_gate and not channel_gate.get("accepted", True):
        verdict = "BLOCKED_BY_CHANNEL_GATE"
    elif taste_score >= 72:
        verdict = "GO_STRONG"
    elif taste_score >= 52:
        verdict = "GO_WITH_ANGLE"
    elif taste_score >= 35:
        verdict = "CAUTION"
    else:
        verdict = "NO_GO"

    verdict_reasons: list[str] = []
    if channel_gate and not channel_gate.get("accepted", True):
        verdict_reasons.extend(channel_gate.get("reasons") or [])
    verdict_reasons.append(
        f"Nhu cầu tìm kiếm YouTube Autocomplete ({locale['gl']}): {sugg_count} gợi ý thực tế."
    )
    verdict_reasons.append(
        f"Mức phủ ngôn ngữ mục tiêu ({target_lang.upper()}) trên SERP: {target_lang_cnt}/{n_serp} video ({int(target_lang_ratio*100)}%), trung vị {median_vpd:,} views/ngày."
    )
    if small_breakouts:
        top_b = small_breakouts[0]
        verdict_reasons.append(
            f"Có {len(small_breakouts)} video kênh <= 50K sub bứt phá >= 1.5x sub (nổi bật: '{top_b['channel']}' đạt {top_b['views_to_subs_ratio']}x với {top_b['view_count']:,} views)."
        )
    else:
        verdict_reasons.append("Chưa thấy kênh nhỏ (<= 50K sub) đạt >= 1.5x sub ở top SERP — cần góc phản trực giác mạnh hơn.")
    if avg_seo < 65:
        verdict_reasons.append(f"SEO On-page trung bình của top SERP chỉ {avg_seo}/100 — dễ vượt hạng bằng Chapters 00:00 + Tags sạch.")

    # Step D: Auto-discover competitor channels from SERP (+ explicit extras) and inspect in parallel
    discovered_urls: list[str] = []
    seen_ch_urls: set[str] = set()

    def _add_ch_url(u: str) -> None:
        base, _ = _normalize_channel_about_url(u)
        if base and base not in seen_ch_urls:
            seen_ch_urls.add(base)
            discovered_urls.append(base)

    for u in (extra_competitor_channels or []):
        _add_ch_url(u)

    ranked_serp_sources = sorted(
        target_lang_videos or inspected_serp,
        key=lambda x: (float(x.get("views_to_subs_ratio") or 0.0), float(x.get("views_per_day") or 0.0)),
        reverse=True,
    )
    for v in ranked_serp_sources:
        if len(discovered_urls) >= max(1, top_channels):
            break
        if v.get("channel_url"):
            _add_ch_url(str(v["channel_url"]))

    channel_profiles: list[dict[str, Any]] = []
    if discovered_urls:
        target_urls = discovered_urls[: max(1, top_channels)]
        with ThreadPoolExecutor(max_workers=max(1, min(3, len(target_urls)))) as pool:
            channel_profiles = list(
                pool.map(
                    lambda cu: inspect_channel_seo_profile(cu, fetch_uploads=True, max_videos=20, lang=target_lang),
                    target_urls,
                )
            )

    # Collect top winner videos across competitor channels for richer tag & title synthesis
    winner_candidates: list[dict[str, Any]] = []
    for cp in channel_profiles:
        for idx, w in enumerate(cp.get("top_winners") or [], 1):
            if w.get("id") and all(str(ev.get("id") or "") != str(w["id"]) for ev in inspected_serp):
                winner_candidates.append(
                    {
                        "id": w["id"],
                        "url": w.get("url") or f"https://www.youtube.com/watch?v={w['id']}",
                        "search_rank": idx,
                        "channel": cp.get("channel_title") or "",
                        "view_count": w.get("view_count", 0),
                    }
                )
    winner_videos_deep = _inspect_videos_parallel(winner_candidates[:max(0, deep_winners * max(1, len(channel_profiles)))])
    all_videos: list[dict[str, Any]] = list(inspected_serp)
    seen_vids = {str(v.get("id") or "") for v in all_videos}
    for v in winner_videos_deep:
        vid = str(v.get("id") or "")
        if not vid or vid in seen_vids:
            continue
        seen_vids.add(vid)
        v["seo_audit"] = score_video_seo_onpage(v, target_query=clean_topic)
        all_videos.append(v)

    # Step E: Synthesize Channel Keywords + Video Tags + Title Playbook
    channel_tag_intel = synthesize_channel_keywords(
        channel_profiles,
        videos=all_videos,
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=target_lang,
    )
    tag_intel = extract_and_sanitize_tags(
        all_videos,
        target_query=clean_topic,
        autocomplete_keywords=autocomplete.get("all_keywords") or [],
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=target_lang,
    )
    title_playbook = synthesize_title_playbook(all_videos, target_query=clean_topic, lang=target_lang)
    opportunity = compute_keyword_opportunity(clean_topic, inspected_serp, autocomplete)

    taste_audit = {
        "taste_score": taste_score,
        "verdict": verdict,
        "verdict_reasons": verdict_reasons,
        "target_lang_serp_count": target_lang_cnt,
        "serp_total": n_serp,
        "target_lang_serp_ratio": target_lang_ratio,
        "median_duration_sec": median_dur_sec,
        "median_views_per_day": median_vpd,
        "small_channel_breakouts": small_breakouts,
        "score_breakdown": {
            "autocomplete_demand_pts": round(demand_pts, 1),
            "market_fit_pts": market_fit_pts,
            "velocity_pts": round(velocity_pts, 1),
            "small_breakout_pts": breakout_pts,
            "seo_gap_pts": seo_gap_pts,
        },
    }

    return {
        "mode": "topic_taste_audit",
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "locale": locale,
        "topic": clean_topic,
        "channel_gate": channel_gate,
        "taste_audit": taste_audit,
        "opportunity": opportunity,
        "autocomplete": autocomplete,
        "top_videos": all_videos,
        "competitor_channel_profiles": channel_profiles,
        "competitor_channels": channel_profiles,
        "channel_tag_intel": channel_tag_intel,
        "title_playbook": title_playbook,
        "tag_intel": tag_intel,
    }


def _inspect_videos_parallel(items: list[dict[str, Any]], max_workers: int = 4) -> list[dict[str, Any]]:
    if not items:
        return []

    def _job(item: dict[str, Any]) -> dict[str, Any]:
        rank = item.get("search_rank")
        url_or_id = item.get("url") or item.get("id") or ""
        res = inspect_video_seo_full(str(url_or_id), search_rank=rank)
        # Preserve flat-search fallback metadata if deep inspect missed anything
        for k in ("title", "channel", "channel_id", "channel_url", "view_count", "duration_sec"):
            if not res.get(k) and item.get(k):
                res[k] = item[k]
        return res

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, len(items)))) as pool:
        return list(pool.map(_job, items))


def run_unified_seo_research(
    *,
    topic: str = "",
    competitor_channels: list[str] | None = None,
    competitor_videos: list[str] | None = None,
    channel_id: str = "",
    lang: str = "",
    geo: str = "",
    top_n: int = 8,
    deep_winners: int = 5,
    expand_modifiers: bool = True,
) -> dict[str, Any]:
    """Run full SEO intelligence across topic SERP, competitor channels, and explicit video URLs."""
    locale = resolve_locale_profile(channel_id=channel_id, lang=lang, geo=geo)
    clean_topic = (topic or "").strip()
    comp_channels = [c.strip() for c in (competitor_channels or []) if c and c.strip()]
    comp_videos = [v.strip() for v in (competitor_videos or []) if v and v.strip()]

    if not clean_topic and not comp_channels and not comp_videos:
        raise ValueError("Cần cung cấp ít nhất một trong các tham số: --topic, --competitor-channels, hoặc --competitor-videos")

    # 1. Autocomplete keywords
    autocomplete = (
        fetch_youtube_autocomplete(
            clean_topic,
            lang=locale["lang"],
            geo=locale["gl"],
            expand_modifiers=expand_modifiers,
        )
        if clean_topic
        else {"seed": "", "lang": locale["lang"], "geo": locale["gl"], "seed_suggestions": [], "expanded_suggestions": [], "all_keywords": [], "errors": []}
    )

    # 2. SERP Top Videos for Topic
    serp_candidates = (
        search_top_seo_videos(clean_topic, limit=top_n, lang=locale["lang"])
        if clean_topic
        else []
    )
    inspected_serp = _inspect_videos_parallel(serp_candidates)

    # 3. Competitor Channel Analysis (Winners vs Losers + /about SEO + deep inspect top Winners)
    channel_reports: list[dict[str, Any]] = []
    channel_winner_videos: list[dict[str, Any]] = []
    for ch_url in comp_channels:
        about_prof = inspect_channel_seo_profile(ch_url, fetch_uploads=False, lang=locale["lang"])
        fetched = fetch_channel_uploads_detailed(ch_url, max_videos=24)
        wvl = analyze_winners_vs_losers(fetched.get("uploads") or [], subs=int(fetched.get("subs") or 0))
        top_w = (wvl.get("winners") or [])[:max(1, deep_winners)]
        deep_w = _inspect_videos_parallel(
            [{"id": u["id"], "url": u["url"], "search_rank": idx + 1} for idx, u in enumerate(top_w)]
        )
        channel_winner_videos.extend(deep_w)
        channel_reports.append(
            {
                "channel_url": fetched.get("channel_url") or ch_url,
                "channel_title": fetched.get("channel_title") or about_prof.get("channel_title") or "",
                "vanity_handle": about_prof.get("vanity_handle") or "",
                "channel_keywords": about_prof.get("channel_keywords") or [],
                "channel_description": about_prof.get("channel_description") or "",
                "subs": int(fetched.get("subs") or 0),
                "median_views": wvl.get("median_views", 0),
                "winner_avg_views": wvl.get("winner_avg_views", 0),
                "loser_avg_views": wvl.get("loser_avg_views", 0),
                "winning_tokens": wvl.get("winning_tokens", []),
                "structural_title_patterns": wvl.get("structural_title_patterns", {}),
                "winners_inspected": deep_w,
            }
        )

    # 4. Explicit competitor videos
    explicit_deep = _inspect_videos_parallel(
        [{"url": v, "search_rank": idx + 1} for idx, v in enumerate(comp_videos)]
    )

    # Merge unique inspected videos preserving SERP order first
    all_videos: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for v in [*inspected_serp, *explicit_deep, *channel_winner_videos]:
        vid = str(v.get("id") or "")
        if not vid or vid in seen_ids:
            continue
        seen_ids.add(vid)
        v["seo_audit"] = score_video_seo_onpage(v, target_query=clean_topic)
        all_videos.append(v)

    tag_intel = extract_and_sanitize_tags(
        all_videos,
        target_query=clean_topic,
        autocomplete_keywords=autocomplete.get("all_keywords") or [],
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=locale["lang"],
    )
    channel_tag_intel = synthesize_channel_keywords(
        channel_reports,
        videos=all_videos,
        own_brand_tags=locale.get("own_brand_tags") or [],
        lang=locale["lang"],
    )
    title_playbook = synthesize_title_playbook(all_videos, target_query=clean_topic, lang=locale["lang"])
    opportunity = compute_keyword_opportunity(clean_topic, inspected_serp or all_videos, autocomplete)

    return {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "locale": locale,
        "topic": clean_topic,
        "opportunity": opportunity,
        "autocomplete": autocomplete,
        "top_videos": all_videos,
        "competitor_channels": channel_reports,
        "channel_tag_intel": channel_tag_intel,
        "title_playbook": title_playbook,
        "tag_intel": tag_intel,
    }


def enrich_plan_with_seo(
    plan_path: Path,
    seo_report: dict[str, Any],
    *,
    mode: str = "merge",
) -> dict[str, Any]:
    """
    Safely merge sanitized `recommended_safe_tags` into `script_draft.json` / `script_plan.json`
    and verify compliance via `youtube_metadata.audit_youtube_metadata()`.
    """
    plan_p = Path(plan_path).resolve()
    plan = json.loads(plan_p.read_text(encoding="utf-8"))
    rec_tags = list((seo_report.get("tag_intel") or {}).get("recommended_safe_tags") or [])
    existing_tags = extract_youtube_tags(plan)

    if mode == "replace":
        merged = list(rec_tags)
    else:
        seen = {t.casefold() for t in existing_tags}
        merged = list(existing_tags)
        for t in rec_tags:
            if t.casefold() in seen:
                continue
            trial = [*merged, t]
            if compute_youtube_tags_budget(trial) <= YOUTUBE_TAGS_SAFE_MAX and len(trial) <= 15:
                merged.append(t)
                seen.add(t.casefold())

    plan["youtube_tags"] = merged
    audit_res = audit_youtube_metadata(plan, label_prefix=plan_p.name)
    if audit_res["hard_errors"]:
        raise RuntimeError(f"SEO enrichment blocked by youtube_metadata hard_errors: {audit_res['hard_errors']}")

    plan_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "plan_path": str(plan_p),
        "youtube_tags": merged,
        "tags_budget": compute_youtube_tags_budget(merged),
        "audit": audit_res,
    }


def render_seo_report_markdown(report: dict[str, Any]) -> str:
    """Render a comprehensive Markdown report with all keyword, title, on-page SEO & safe tag data."""
    loc = report.get("locale") or {}
    opp = report.get("opportunity") or {}
    ac = report.get("autocomplete") or {}
    videos = report.get("top_videos") or []
    ch_reps = report.get("competitor_channel_profiles") or report.get("competitor_channels") or []
    tp = report.get("title_playbook") or {}
    ti = report.get("tag_intel") or {}
    cti = report.get("channel_tag_intel") or {}
    ta = report.get("taste_audit") or {}
    cg = report.get("channel_gate") or {}

    lines: list[str] = [
        f"# Báo Cáo SEO & Giải Phẫu Đối Thủ YouTube: `{report.get('topic') or 'Competitor Audit'}`",
        "",
        f"- **Thời điểm quét:** `{report.get('generated_at', '')}`",
        f"- **Thị trường / Ngôn ngữ:** `{loc.get('gl', 'VN')}` / `{loc.get('lang', 'vi')}` (Kênh: `{loc.get('channel_id') or 'general'}`)",
        f"- **Điểm Cơ Hội Từ Khóa:** **{opp.get('opportunity_score', 0)}/100** (Độ khó: **{opp.get('difficulty', 'N/A')}** | Trung vị Sub top: `{opp.get('median_top_subs', 0):,}` | Trung vị Views/ngày: `{opp.get('median_views_per_day', 0):,}` | Điểm On-page TB top: `{opp.get('avg_top_seo_score', 0)}/100`)",
        "",
    ]

    if ta or cg:
        lines.extend(["## 0. Thẩm Định Thị Hiếu & Cổng Phân Luồng Kênh", ""])
        if ta:
            med_min = round((ta.get("median_duration_sec") or 0) / 60.0, 1)
            lines.append(
                f"- **Verdict Thị Hiếu:** **`{ta.get('verdict', 'N/A')}`** — **Taste Score: {ta.get('taste_score', 0)}/100** "
                f"| SERP đúng ngôn ngữ: `{ta.get('target_lang_serp_count', 0)}/{ta.get('serp_total', 0)}` (`{int((ta.get('target_lang_serp_ratio') or 0)*100)}%`) "
                f"| Trung vị thời lượng: `{med_min}` phút | Kênh nhỏ bứt phá (>=1.5x sub): `{len(ta.get('small_channel_breakouts') or [])}`"
            )
            for vr in ta.get("verdict_reasons") or []:
                lines.append(f"  - {vr}")
        if cg:
            pq = cg.get("pillar_quota") or {}
            lines.append(
                f"- **Channel Gate (`{cg.get('channel_id', '')}`):** `{cg.get('status', 'N/A')}` | Trụ cột đề xuất chọn: `{cg.get('pillar') or pq.get('recommended_next_pillar', '')}` "
                f"| Kho kênh: `{pq.get('total_published', 0)}` đã đăng / `{pq.get('total_rendered_pending', 0)}` chờ đăng / `{pq.get('total_open_ideas', 0)}` idea"
            )
            if cg.get("suggested_channel") and cg.get("suggested_channel") != cg.get("channel_id"):
                lines.append(f"  - **Kênh gợi ý phù hợp hơn:** `{cg['suggested_channel']}`")
            for warn in cg.get("warnings") or []:
                lines.append(f"  - Cảnh báo: {warn}")
        lines.append("")

    if opp.get("serp_gaps"):
        lines.append("### Khoảng Trống SERP Có Thể Khai Thác Ngay")
        for g in opp["serp_gaps"]:
            lines.append(f"- {g}")
        lines.append("")

    # Section 1: Autocomplete Keywords
    lines.extend([
        "## 1. Từ Khóa Tìm Kiếm Thực Tế Từ YouTube Autocomplete",
        "",
        f"- **Gợi ý trực tiếp ({len(ac.get('seed_suggestions') or [])}):** {', '.join(f'`{k}`' for k in (ac.get('seed_suggestions') or [])[:15]) or '_(Không có)_'}",
        f"- **Mở rộng đuôi câu hỏi / ý định ({len(ac.get('expanded_suggestions') or [])}):** {', '.join(f'`{k}`' for k in (ac.get('expanded_suggestions') or [])[:25]) or '_(Không có)_'}",
        "",
    ])

    # Section 2: Top Competitor Videos On-Page SEO Audit
    lines.extend([
        "## 2. Kiểm Định SEO Top Video Đối Thủ",
        "",
        "| # | Kênh (Subs) | Tiêu đề | Views (V/ngày) | SEO Score | Tags | Chapters |",
        "|---:|---|---|---:|:---:|---:|:---:|",
    ])
    for idx, v in enumerate(videos, 1):
        audit = v.get("seo_audit") or {}
        rk = v.get("search_rank") or idx
        title_esc = str(v.get("title") or "").replace("|", "｜")
        ch_esc = f"{v.get('channel', '')} ({int(v.get('subs') or 0):,})".replace("|", " ")
        chap_txt = f"✔ ({len(v.get('chapters') or [])})" if v.get("has_chapters_from_zero") else f"✘ ({len(v.get('chapters') or [])})"
        lines.append(
            f"| {rk} | {ch_esc} | [{title_esc}]({v.get('url', '')}) | {int(v.get('view_count') or 0):,} ({v.get('views_per_day', 0):,}) | **{audit.get('score', 0)} ({audit.get('grade', 'D')})** | {len(v.get('tags') or [])} | {chap_txt} |"
        )
    lines.append("")

    # Section 3 & 3b: Competitor Channel Winners vs Losers + Channel SEO / Channel Tags
    if ch_reps:
        lines.extend(["## 3. Giải Phẫu Kênh Đối Thủ (Winners vs Losers & Channel SEO)", ""])
        for cr in ch_reps:
            handle_txt = f" ({cr.get('vanity_handle')})" if cr.get("vanity_handle") else ""
            lines.append(f"### Kênh: {cr.get('channel_title') or cr.get('channel_url')}{handle_txt} (`{int(cr.get('subs') or 0):,}` subs)")
            lines.append(
                f"- Trung vị views: `{int(cr.get('median_views') or 0):,}` | TB Winners: `{int(cr.get('winner_avg_views') or 0):,}` vs TB Losers: `{int(cr.get('loser_avg_views') or 0):,}`"
                + (f" | Breakout cao nhất: `{cr.get('top_breakout_ratio', 0)}x` sub" if cr.get("top_breakout_ratio") else "")
            )
            wtoks = ", ".join(f"`{t['token']}` ({t['lift']}x)" for t in (cr.get("winning_tokens") or [])[:8])
            if wtoks:
                lines.append(f"- Từ khóa tạo đột phá ở Winners: {wtoks}")
            pats = cr.get("structural_title_patterns") or {}
            lines.append(
                f"- Cấu trúc tiêu đề Winners: Số `{pats.get('has_number_pct', 0)}%` | Dấu ngoặc `{pats.get('has_brackets_pct', 0)}%` | Câu hỏi `{pats.get('has_question_pct', 0)}%` | Dấu tách `|/:` `{pats.get('has_separator_pct', 0)}%`"
            )
            ch_kws = cr.get("channel_keywords") or []
            lines.append(f"- **Tag kênh gốc ({len(ch_kws)}):** {', '.join(f'`{k}`' for k in ch_kws) if ch_kws else '_(Để trống / không công khai)_'}")
            ch_desc = re.sub(r"\s+", " ", str(cr.get("channel_description") or "")).strip()[:240]
            if ch_desc:
                lines.append(f"- **Mô tả kênh (trích):** {ch_desc}")
            lines.append("")

    # Section 4: Title Formulas & A/B Blueprints
    ls = tp.get("length_stats") or {}
    lines.extend([
        "## 4. Công Thức Đặt Tiêu Đề Từ Đối Thủ & Gợi Ý 3 Góc A/B",
        "",
        f"- **Độ dài tiêu đề đối thủ:** Min `{ls.get('min', 0)}` | Trung vị `{ls.get('median', 0)}` | Max `{ls.get('max', 0)}` ký tự (`{ls.get('mobile_safe_pct', 0)}%` an toàn mobile)",
        f"- **Tỷ lệ front-load từ khóa:** `{ls.get('front_loaded_pct', 0)}%` | **Có móc tò mò/câu hỏi:** `{ls.get('curiosity_pct', 0)}%`",
        f"- **Phân bổ công thức:** {', '.join(f'`{k}` ({v}%)' for k, v in (tp.get('formula_distribution') or {}).items())}",
        "",
        "### Khung Tiêu Đề A/B Đề Xuất (Tách Vai Với Thumbnail)",
    ])
    for bp in tp.get("ab_title_blueprints") or []:
        lines.append(f"- **{bp['angle']}:** `{bp['template']}`")
    lines.append("")

    # Section 5a: Recommended Channel Keywords
    if cti and (cti.get("recommended_channel_keywords") or cti.get("per_channel_raw_keywords")):
        lines.extend([
            "## 5a. Bộ Tag Kênh (`Channel Keywords` — Dán Vào YouTube Studio > Cài đặt > Kênh)",
            "",
            f"> **Chuẩn YouTube Studio:** `{len(cti.get('recommended_channel_keywords') or [])}` từ khóa · **{cti.get('budget_chars', 0)}/{cti.get('hard_limit', 500)}** ký tự (đã lọc bỏ tên kênh đối thủ và thẻ lệch định dạng như `ゆっくり解説`).",
            "",
            "```text",
            cti.get("recommended_channel_keywords_csv") or "",
            "```",
            "",
        ])
        if cti.get("filtered_out_channel_keywords"):
            lines.append("### Tag Kênh Đã Tự Động Loại Bỏ")
            for item in (cti.get("filtered_out_channel_keywords") or [])[:15]:
                lines.append(f"- `{item['tag']}` ← lý do: `{item['reason']}` (từ kênh `{item.get('source_channel', '')}`)")
            lines.append("")

    # Section 5: Raw Competitor Video Tags + Sanitized Safe Copy-Paste Tags
    lines.extend([
        "## 5. Bộ Thẻ Video YouTube (`youtube_tags`) Đã Lọc Sạch Để Copy",
        "",
        f"> **Chuẩn YouTube Studio:** `{len(ti.get('recommended_safe_tags') or [])}` thẻ · **{ti.get('budget_chars', 0)}/{ti.get('hard_limit', 500)}** ký tự (đã tự động lọc bỏ tên kênh đối thủ, ký tự `<` `>` `,` `#` và nền tảng đối thủ).",
        "",
        "```text",
        ti.get("recommended_tags_csv") or "",
        "```",
        "",
    ])
    if ti.get("filtered_out_tags"):
        lines.append("### Thẻ Đã Tự Động Loại Bỏ (Chống Vi Phạm Misleading Metadata)")
        for item in (ti.get("filtered_out_tags") or [])[:20]:
            lines.append(f"- `{item['tag']}` ← lý do: `{item['reason']}` (từ kênh `{item.get('source_channel', '')}`)")
        lines.append("")

    lines.append("### Thẻ Gốc Từng Video Top (Tham Khảo)")
    for pv in ti.get("per_video_raw_tags") or []:
        tags_str = ", ".join(pv["raw_tags"]) if pv["raw_tags"] else "_(Video này để trống ô Tags — xếp hạng bằng Tiêu đề + Mô tả + Chapters)_"
        lines.append(f"- **#{pv['search_rank']} [{pv['channel']}]** ({pv['view_count']:,} views): {tags_str}")
    lines.append("")

    # Section 6: Actionable SEO Checklist
    lines.extend([
        "## 6. Checklist Học Hỏi & Vượt Hạng SEO",
        "",
        "1. **Tiêu đề (50–65 ký tự):** Đưa cụm từ khóa tìm kiếm chính vào **40 ký tự đầu** và giữ vai trò câu hỏi / cơ chế ẩn bổ trợ cho Thumbnail (không lặp chữ trên ảnh bìa).",
        "2. **2 Dòng Đầu Mô tả (120–160 ký tự):** Viết câu văn tự nhiên chứa từ khóa chính + biến thể không dấu/đồng nghĩa, tuyệt đối không dán danh sách tag ngăn cách dấu phẩy vào ô Mô tả.",
        "3. **Chapters từ `00:00`:** Đặt tối thiểu 3 mốc thời gian (mỗi chương >= 10s) có chứa từ khóa phụ ở từng đoạn để ăn Key Moments trên Google/YouTube Search.",
        "4. **Ô Tags:** Copy đúng chuỗi sạch ở Mục 5 vào ô **Thẻ (Tags)** trong YouTube Studio hoặc mảng `youtube_tags` của `script_plan.json`.",
        "",
    ])
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 7. CLI Entrypoint & Rich Output
# ---------------------------------------------------------------------------


def _default_out_dir(channel_id: str, slug_seed: str) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = (REPO_ROOT / "runs" / channel_id / "_seo") if channel_id else (REPO_ROOT / "runs" / "_seo")
    return base / f"{stamp}_{slugify(slug_seed or 'seo-audit', max_len=40)}"


def _write_outputs(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "seo_research_report.json"
    md_path = out_dir / "seo_research_report.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_seo_report_markdown(report), encoding="utf-8")
    return json_path, md_path


def _print_console_summary(report: dict[str, Any], md_path: Path, json_path: Path) -> None:
    opp = report.get("opportunity") or {}
    ti = report.get("tag_intel") or {}
    cti = report.get("channel_tag_intel") or {}
    ta = report.get("taste_audit") or {}
    ac = report.get("autocomplete") or {}
    taste_line = (
        f"\n[bold]Taste Verdict:[/bold] {ta.get('verdict', 'N/A')} ({ta.get('taste_score', 0)}/100) | "
        f"Breakouts <=50K sub: {len(ta.get('small_channel_breakouts') or [])}"
        if ta
        else ""
    )
    ch_kw_line = (
        f"\n[bold]Channel Keywords Ready:[/bold] {len(cti.get('recommended_channel_keywords') or [])} ({cti.get('budget_chars', 0)}/500 chars)"
        if cti.get("recommended_channel_keywords")
        else ""
    )
    console.print(
        Panel.fit(
            f"[bold cyan]Topic:[/bold cyan] {report.get('topic') or '(Competitor Audit)'} | "
            f"[bold]Market:[/bold] {(report.get('locale') or {}).get('lang', '')}/{(report.get('locale') or {}).get('gl', '')}"
            f"{taste_line}\n"
            f"[bold]Opportunity:[/bold] {opp.get('opportunity_score', 0)}/100 (Difficulty: {opp.get('difficulty', 'N/A')}) | "
            f"Autocomplete Keywords: {len(ac.get('all_keywords') or [])}\n"
            f"[bold]Safe Video Tags:[/bold] {len(ti.get('recommended_safe_tags') or [])} tags ({ti.get('budget_chars', 0)}/500 chars) | "
            f"Filtered Unsafe: {len(ti.get('filtered_out_tags') or [])}"
            f"{ch_kw_line}",
            title="YouTube SEO Intelligence",
        )
    )
    tbl = Table(title="Top Competitor SEO Breakdown")
    tbl.add_column("#", justify="right")
    tbl.add_column("Channel")
    tbl.add_column("Title")
    tbl.add_column("Views", justify="right")
    tbl.add_column("SEO", justify="center")
    tbl.add_column("Tags", justify="right")
    tbl.add_column("Chap", justify="center")
    for idx, v in enumerate(report.get("top_videos") or [], 1):
        audit = v.get("seo_audit") or {}
        tbl.add_row(
            str(v.get("search_rank") or idx),
            str(v.get("channel") or "")[:20],
            str(v.get("title") or "")[:48],
            f"{int(v.get('view_count') or 0):,}",
            f"{audit.get('score', 0)} ({audit.get('grade', 'D')})",
            str(len(v.get("tags") or [])),
            "OK" if v.get("has_chapters_from_zero") else "-",
        )
    console.print(tbl)
    console.print(f"[green]Copy-paste Tags:[/green] {ti.get('recommended_tags_csv', '')}")
    console.print(f"[cyan]Reports:[/cyan] {md_path} | {json_path}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="YouTube SEO Intelligence, Competitor Title & Safe Tag Extractor")
    sub = p.add_subparsers(dest="command", required=True)

    def _add_common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
        sp.add_argument("--lang", default="", help="Override language (vi, ja, pl, de, en, id)")
        sp.add_argument("--geo", default="", help="Override region code (VN, JP, PL, DE, US, ID)")
        sp.add_argument("--out-dir", default="", help="Output directory for JSON/MD reports")
        sp.add_argument("--apply-plan", default="", help="Optional path to script_draft.json / script_plan.json to enrich youtube_tags")
        sp.add_argument("--json", action="store_true", help="Emit JSON output to stdout")

    p_kw = sub.add_parser("keywords", help="Discover YouTube Autocomplete keywords + modifier expansions")
    p_kw.add_argument("--seed", required=True, help="Seed keyword")
    p_kw.add_argument("--no-expand", action="store_true")
    _add_common(p_kw)

    p_top = sub.add_parser("topic", help="Research top-ranking YouTube videos for a topic/keyword")
    p_top.add_argument("--query", required=True, help="Target search topic/keyword")
    p_top.add_argument("--top", type=int, default=8)
    _add_common(p_top)

    p_ch = sub.add_parser("channel", help="Analyze competitor channel Winners vs Losers titles & SEO")
    p_ch.add_argument("--url", nargs="+", required=True, help="Competitor channel URL(s)")
    p_ch.add_argument("--deep-winners", type=int, default=5)
    p_ch.add_argument("--topic", default="", help="Optional topic query for keyword relevance scoring")
    _add_common(p_ch)

    p_vid = sub.add_parser("videos", help="Deep-inspect specific competitor YouTube video URLs/IDs")
    p_vid.add_argument("--urls", nargs="+", required=True, help="YouTube video URLs or IDs")
    p_vid.add_argument("--topic", default="", help="Optional target topic for relevance scoring")
    _add_common(p_vid)

    p_res = sub.add_parser("research", help="Unified SEO research combining topic + competitor channels + videos")
    p_res.add_argument("--topic", default="", help="Target topic/keyword")
    p_res.add_argument("--competitor-channels", nargs="*", default=[], help="Competitor channel URL(s)")
    p_res.add_argument("--competitor-videos", nargs="*", default=[], help="Competitor video URL(s)/ID(s)")
    p_res.add_argument("--top", type=int, default=8)
    p_res.add_argument("--deep-winners", type=int, default=5)
    _add_common(p_res)

    p_ta = sub.add_parser("topic-audit", help="Topic-First market taste check, Channel Gate & competitor channel SEO audit")
    p_ta.add_argument("--topic", required=True, help="Target topic/keyword to evaluate BEFORE drafting content")
    p_ta.add_argument("--pillar", default="", help="Optional target pillar inside channel config")
    p_ta.add_argument("--ref-url", default="", help="Optional reference source video URL for duplicate check")
    p_ta.add_argument("--top", type=int, default=8, help="SERP videos to inspect")
    p_ta.add_argument("--top-channels", type=int, default=4, help="Max competitor channels to inspect /about SEO")
    p_ta.add_argument("--deep-winners", type=int, default=3, help="Winner videos per channel to inspect")
    p_ta.add_argument("--competitor-channels", nargs="*", default=[], help="Optional extra competitor channel URL(s)")
    _add_common(p_ta)

    p_tr = sub.add_parser("trends", help="Bulk YouTube/Google Trends scanner (delegates to youtube_trends_intel.py)")
    p_tr.add_argument("trends_args", nargs=argparse.REMAINDER, help="Arguments forwarded to youtube_trends_intel.py")

    return p


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "trends":
        import youtube_trends_intel  # noqa: E402
        return youtube_trends_intel.main(args.trends_args)

    if args.command == "keywords":
        loc = resolve_locale_profile(channel_id=args.channel, lang=args.lang, geo=args.geo)
        ac = fetch_youtube_autocomplete(
            args.seed,
            lang=loc["lang"],
            geo=loc["gl"],
            expand_modifiers=not args.no_expand,
        )
        out_dir = Path(args.out_dir) if args.out_dir else _default_out_dir(args.channel, args.seed)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "keywords.json").write_text(json.dumps(ac, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.json:
            print(json.dumps(ac, ensure_ascii=False, indent=2))
        else:
            console.print(f"[green]Found {len(ac['all_keywords'])} keywords for '{args.seed}'[/green]")
            for kw in ac["all_keywords"][:25]:
                console.print(f"  - {kw}")
        return 0

    if args.command == "topic":
        report = run_unified_seo_research(
            topic=args.query,
            channel_id=args.channel,
            lang=args.lang,
            geo=args.geo,
            top_n=args.top,
        )
        slug_seed = args.query
    elif args.command == "channel":
        report = run_unified_seo_research(
            topic=args.topic,
            competitor_channels=args.url,
            channel_id=args.channel,
            lang=args.lang,
            geo=args.geo,
            deep_winners=args.deep_winners,
        )
        slug_seed = args.topic or args.url[0]
    elif args.command == "videos":
        report = run_unified_seo_research(
            topic=args.topic,
            competitor_videos=args.urls,
            channel_id=args.channel,
            lang=args.lang,
            geo=args.geo,
        )
        slug_seed = args.topic or args.urls[0]
    elif args.command == "topic-audit":
        report = run_topic_taste_and_competitor_audit(
            topic=args.topic,
            channel_id=args.channel,
            pillar=args.pillar,
            ref_url=args.ref_url,
            lang=args.lang,
            geo=args.geo,
            top_n=args.top,
            top_channels=args.top_channels,
            deep_winners=args.deep_winners,
            extra_competitor_channels=args.competitor_channels,
        )
        slug_seed = args.topic
    else:
        report = run_unified_seo_research(
            topic=args.topic,
            competitor_channels=args.competitor_channels,
            competitor_videos=args.competitor_videos,
            channel_id=args.channel,
            lang=args.lang,
            geo=args.geo,
            top_n=args.top,
            deep_winners=args.deep_winners,
        )
        slug_seed = args.topic or (args.competitor_channels[0] if args.competitor_channels else (args.competitor_videos[0] if args.competitor_videos else "seo"))

    out_dir = Path(args.out_dir) if args.out_dir else _default_out_dir(args.channel, slug_seed)
    json_path, md_path = _write_outputs(report, out_dir)

    if args.apply_plan:
        enrichment = enrich_plan_with_seo(Path(args.apply_plan), report)
        report["plan_enrichment"] = enrichment

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_console_summary(report, md_path, json_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
