#!/usr/bin/env python3
"""
Trend Discovery, Evaluation & Forecasting Engine (`trend_forecaster.py`)
Separates editorial intelligence into TWO disciplined phases:
  1. `forecast` (BEFORE Ideation):
     - Scans niche-filtered Google News RSS (Global + VN), Google Trends RSS,
       and fast YouTube velocity probes for Channel DNA seed topics.
     - Filters out off-brand noise (lottery, football scores, tabloid drama).
     - Computes `forecast_score` (0-100) combining Global Viral Velocity,
       Cross-Border Vietnam Opportunity Gap (high global momentum, low VN saturation),
       and Channel DNA Fit -> feeds Original Ideation!
  2. `hunt` (AFTER Ideation is approved):
     - Searches for MULTIPLE distinct B-roll source videos matching the approved idea,
       automatically skipping any `source_id` already locked in `channel_registry.db`
       and enriching full metadata for `compliance_guard.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import feedparser
import httpx
import yt_dlp
from rich.console import Console
from rich.table import Table

from channel_manager import (
    extract_canonical_source_id,
    get_conn,
    get_status_payload,
    load_channel_dna,
)

console = Console()

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )
}


def sanitize_yt_query(q: str) -> str:
    # Strip '#' which breaks ytsearch URL fragments in yt-dlp
    return re.sub(r"[#]+", " ", q).strip()


_YT_BOT_BLOCKED = False
_YT_BOT_BLOCK_MARKERS = (
    "sign in to confirm",
    "not a bot",
    "http error 429",
    "too many requests",
)


def is_youtube_bot_blocked() -> bool:
    if os.environ.get("SVP_NO_YOUTUBE", "").strip().lower() in ("1", "true", "yes"):
        return True
    return _YT_BOT_BLOCKED


def reset_youtube_bot_circuit() -> None:
    global _YT_BOT_BLOCKED
    _YT_BOT_BLOCKED = False


class _YtdlpCircuitLogger:
    def debug(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self._check(msg)

    def error(self, msg: str) -> None:
        self._check(msg)

    @staticmethod
    def _check(msg: str) -> None:
        global _YT_BOT_BLOCKED
        low = (msg or "").lower()
        if not _YT_BOT_BLOCKED and any(m in low for m in _YT_BOT_BLOCK_MARKERS):
            _YT_BOT_BLOCKED = True
            console.print(
                "[yellow]⚡ [Circuit-Breaker] YouTube bật xác minh chống bot — tự động ngắt yt-dlp "
                "và chuyển sang nguồn Direct-HTTP mở (Wikimedia / Archive.org / NASA / Pexels / Pixabay).[/yellow]"
            )


_STOPWORDS_RELEVANCE = {
    "the", "and", "for", "with", "from", "of", "in", "on", "to", "a", "an", "is", "are",
    "by", "at", "as", "or", "vs", "how", "why", "what", "when", "where", "this", "that",
    "cua", "va", "cac", "nhung", "tai", "trong", "cho", "ve", "la", "co", "duoc", "mot",
    "nhu", "khi", "tu", "den", "voi", "hay", "hoac", "nay", "kia", "do",
}

_CLEAN_BROLL_MARKERS = {
    "4k", "drone", "flycam", "b-roll", "broll", "footage", "timelapse", "time-lapse",
    "factory", "tour", "inside", "assembly", "manufacturing", "aerial", "stock",
    "cinematic", "walkthrough", "plant", "production", "line", "cleanroom",
}

_NOISY_TALK_MARKERS = (
    "podcast", "reaction", "interview", "livestream", "talk show", "full show",
    "ban tin", "thoi su", "karaoke", "lyrics", "unboxing", "review talking",
    "debate", "podcast clip", "binh luan truc tiep",
)


_CJK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]{2,}|[\u30a0-\u30ff]{2,}|[\uac00-\ud7af]{2,}")


def _norm_ascii(text: str) -> str:
    s = (text or "").strip().lower().replace("đ", "d").replace("ł", "l").replace("ø", "o")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _meaningful_tokens(text: str) -> list[str]:
    normed = _norm_ascii(text)
    raw_toks = re.findall(r"[a-z0-9]+", normed)
    cjk_toks = _CJK_TOKEN_RE.findall(text or "")
    out: list[str] = []
    seen: set[str] = set()
    for t in [*raw_toks, *cjk_toks]:
        if len(t) < 2 or t in _STOPWORDS_RELEVANCE:
            continue
        if t not in seen:
            seen.add(t)
            out.append(t)
    return out


def compute_query_relevance(
    query: str,
    title: str,
    description: str = "",
    tags: list[str] | None = None,
    channel: str = "",
) -> dict[str, Any]:
    q_tokens = _meaningful_tokens(query)
    if not q_tokens:
        return {"relevance_score": 50.0, "matched_tokens": []}

    q_norm = _norm_ascii(query)
    title_norm = _norm_ascii(title)
    title_raw_low = (title or "").lower()
    title_toks = set(re.findall(r"[a-z0-9]+", title_norm))

    raw_meta = f"{description or ''} {' '.join(tags or [])} {channel or ''}"
    meta_blob = _norm_ascii(raw_meta)
    meta_raw_low = raw_meta.lower()
    meta_toks = set(re.findall(r"[a-z0-9]+", meta_blob))

    matched_in_title = [
        t for t in q_tokens
        if t in title_toks or (len(t) >= 4 and t in title_norm) or (_CJK_TOKEN_RE.fullmatch(t) and t in title_raw_low)
    ]
    matched_in_meta = [
        t for t in q_tokens
        if t in meta_toks or (len(t) >= 4 and t in meta_blob) or (_CJK_TOKEN_RE.fullmatch(t) and t in meta_raw_low)
    ]
    matched_all = list(dict.fromkeys(matched_in_title + matched_in_meta))

    score = 0.0
    title_ratio = len(matched_in_title) / len(q_tokens)
    score += 55.0 * title_ratio

    # Bonus for contiguous 2+ token phrase match in title (supports both space-delimited and CJK particle-joined titles)
    phrase_bonus = 0.0
    for i in range(len(q_tokens) - 1):
        t1, t2 = q_tokens[i], q_tokens[i + 1]
        bigram = f"{t1} {t2}"
        if bigram in title_norm:
            phrase_bonus = 12.0
            break
        if _CJK_TOKEN_RE.fullmatch(t1) and _CJK_TOKEN_RE.fullmatch(t2):
            if re.search(rf"{re.escape(t1)}.{{0,3}}{re.escape(t2)}", title_raw_low):
                phrase_bonus = 12.0
                break
    score += phrase_bonus

    meta_ratio = len(matched_in_meta) / len(q_tokens)
    score += 20.0 * meta_ratio

    # Clean B-roll / production markers
    combined_norm = f"{title_norm} {meta_blob}"
    broll_hits = sum(1 for m in _CLEAN_BROLL_MARKERS if m in combined_norm)
    score += min(15.0, broll_hits * 5.0)

    # Penalize talking-head / reaction / podcast unless explicitly asked for in query
    for nm in _NOISY_TALK_MARKERS:
        if nm in title_norm and nm not in q_norm:
            score -= 18.0 if nm in ("podcast", "reaction", "karaoke", "lyrics", "livestream") else 12.0

    # Extra penalty when zero query tokens matched anywhere in title
    if not matched_in_title:
        score = min(score, 22.0)

    clamped = round(max(0.0, min(100.0, score)), 1)
    return {"relevance_score": clamped, "matched_tokens": matched_all}


def is_forbidden_off_brand(text: str, dna: dict[str, Any]) -> bool:
    low = (text or "").lower()
    hard_noise = [
        "xổ số",
        "đấu với",
        "bong da",
        "bóng đá",
        "premier league",
        "serie a",
        "la liga",
        "lô đề",
        "cá cược",
        "tử vi",
        "showbiz",
    ]
    for f in dna.get("positioning", {}).get("forbidden_topics", []):
        for tok in f.lower().split():
            if len(tok) >= 5 and tok in low:
                pass
    return any(kw in low for kw in hard_noise)


def fetch_niche_news_signals(query: str, lang: str = "en-US", geo: str = "US", limit: int = 6) -> list[dict[str, Any]]:
    ceid = f"{geo}:{lang.split('-')[0]}"
    url = f"https://news.google.com/rss/search?q={quote_plus(query + ' when:7d')}&hl={lang}&gl={geo}&ceid={ceid}"
    try:
        resp = httpx.get(url, headers=HEADERS, timeout=12.0, follow_redirects=True)
        resp.raise_for_status()
        feed = feedparser.parse(resp.text)
    except Exception:
        return []
    out: list[dict[str, Any]] = []
    for entry in feed.entries[:limit]:
        title = re.sub(r"\s+-\s+[^-]+$", "", entry.get("title", "")).strip()
        out.append(
            {
                "title": title,
                "published": entry.get("published", ""),
                "link": entry.get("link", ""),
                "query": query,
            }
        )
    return out


def fast_youtube_flat_probe(query: str, limit: int = 12, min_dur: int = 10, max_dur: int = 180) -> list[dict[str, Any]]:
    if is_youtube_bot_blocked():
        return []
    clean_q = sanitize_yt_query(query)
    ydl_opts = {
        "js_runtimes": {"node": {}, "deno": {}},
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "ignoreerrors": True,
        "noplaylist": True,
        "logger": _YtdlpCircuitLogger(),
    }
    results: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{clean_q}", download=False)
            for e in (info or {}).get("entries") or []:
                if not e or not e.get("id"):
                    continue
                dur = float(e.get("duration") or 0)
                if dur and (dur < min_dur or dur > max_dur):
                    continue
                raw_url = str(e.get("url") or "").strip()
                if raw_url.startswith("/"):
                    full_url = f"https://www.youtube.com{raw_url}"
                elif raw_url.startswith("http"):
                    full_url = raw_url
                else:
                    full_url = f"https://www.youtube.com/watch?v={e['id']}"
                is_short = "/shorts/" in full_url.lower()
                results.append(
                    {
                        "id": e["id"],
                        "url": full_url,
                        "is_short_url": is_short,
                        "aspect_hint": "vertical" if is_short else "unknown",
                        "title": e.get("title") or "",
                        "channel": e.get("channel") or e.get("uploader") or "",
                        "duration_sec": int(dur) if dur else 0,
                        "view_count": int(e.get("view_count") or 0),
                        "matched_query": clean_q,
                    }
                )
    except Exception as exc:
        console.print(f"[yellow]Flat probe warning ({clean_q}): {exc}[/yellow]")
    return results


def _parse_compact_views(raw: str) -> int:
    """Parse YouTube compact view counts like '1.3K views', '1.8M views', '1,234 views'."""
    s = (raw or "").strip().lower().replace(",", "")
    if not s:
        return 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kmb])?", s)
    if not m:
        return 0
    num = float(m.group(1))
    suffix = m.group(2) or ""
    mult = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}.get(suffix, 1)
    return int(num * mult)


def fast_youtube_shorts_probe(query: str, limit: int = 12) -> list[dict[str, Any]]:
    """Discover native YouTube Shorts (/shorts/<id>) via ytInitialData on YouTube search results."""
    if is_youtube_bot_blocked():
        return []
    clean_q = sanitize_yt_query(query)
    if not clean_q:
        return []

    def _walk_shorts(obj: Any, acc: list[tuple[str, str, str]]) -> None:
        if isinstance(obj, dict):
            if "shortsLockupViewModel" in obj:
                vm = obj["shortsLockupViewModel"] or {}
                ep = ((vm.get("onTap") or {}).get("innertubeCommand") or {}).get("reelWatchEndpoint") or {}
                vid = str(ep.get("videoId") or "").strip()
                meta = vm.get("overlayMetadata") or {}
                title = str((meta.get("primaryText") or {}).get("content") or vm.get("accessibilityText") or "").strip()
                views_txt = str((meta.get("secondaryText") or {}).get("content") or "").strip()
                if vid:
                    acc.append((vid, title, views_txt))
            elif "reelItemRenderer" in obj:
                rm = obj["reelItemRenderer"] or {}
                vid = str(rm.get("videoId") or "").strip()
                title = str((rm.get("headline") or {}).get("simpleText") or "").strip()
                views_txt = str((rm.get("viewCountText") or {}).get("simpleText") or "").strip()
                if vid:
                    acc.append((vid, title, views_txt))
            for v in obj.values():
                _walk_shorts(v, acc)
        elif isinstance(obj, list):
            for it in obj:
                _walk_shorts(it, acc)

    def _fetch_shorts_from_url(url: str) -> list[tuple[str, str, str]]:
        resp = httpx.get(
            url,
            headers={**HEADERS, "Accept-Language": "en-US,en;q=0.9"},
            timeout=12.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        m = re.search(r"var ytInitialData = (\{.*?\});</script>", resp.text) or re.search(
            r"ytInitialData\s*=\s*(\{.*?\});", resp.text
        )
        if not m:
            return []
        data = json.loads(m.group(1))
        found: list[tuple[str, str, str]] = []
        _walk_shorts(data, found)
        return found

    collected: list[tuple[str, str, str]] = []
    seen_ids: set[str] = set()
    try:
        primary_url = f"https://www.youtube.com/results?search_query={quote_plus(clean_q)}&sp=EgIYAQ%3D%3D"
        for vid, title, views_txt in _fetch_shorts_from_url(primary_url):
            if vid not in seen_ids:
                seen_ids.add(vid)
                collected.append((vid, title, views_txt))
        if len(collected) < min(limit, 5):
            secondary_url = f"https://www.youtube.com/results?search_query={quote_plus(clean_q + ' shorts')}"
            for vid, title, views_txt in _fetch_shorts_from_url(secondary_url):
                if vid not in seen_ids:
                    seen_ids.add(vid)
                    collected.append((vid, title, views_txt))
    except Exception as exc:
        console.print(f"[yellow]Shorts probe warning ({clean_q}): {exc}[/yellow]")

    results: list[dict[str, Any]] = []
    for vid, title, views_txt in collected[:limit]:
        results.append(
            {
                "id": vid,
                "url": f"https://www.youtube.com/shorts/{vid}",
                "is_short_url": True,
                "aspect_hint": "vertical",
                "title": title,
                "channel": "",
                "duration_sec": 0,
                "view_count": _parse_compact_views(views_txt),
                "matched_query": clean_q,
            }
        )
    return results


def run_forecast(custom_topic: str = "", out_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn()
    status = get_status_payload(conn)
    dna = load_channel_dna()
    used_ids = set(status["used_source_ids"])
    recent_titles = " ".join(
        (r.get("hook_banner", "") + " " + r.get("opening_sentence", "")).lower()
        for r in status["recent_productions"]
    )

    seed_queries = (
        [custom_topic.strip()]
        if custom_topic.strip()
        else list(dna.get("trend_seed_queries", {}).get("global_en", []))[:4]
    )
    vn_queries = list(dna.get("trend_seed_queries", {}).get("vietnam_check", []))[:2]

    console.print("[bold cyan]1. Quét tín hiệu tin tức công nghệ & phát minh 7 ngày qua (Global + VN)...[/bold cyan]")
    news_signals: list[dict[str, Any]] = []
    for sq in seed_queries[:2]:
        news_signals.extend(fetch_niche_news_signals(sq, lang="en-US", geo="US", limit=4))
    if vn_queries:
        news_signals.extend(fetch_niche_news_signals(vn_queries[0], lang="vi", geo="VN", limit=4))

    # Measure VN saturation baseline
    vn_baseline_views = 1
    if vn_queries:
        vn_probe = fast_youtube_flat_probe(vn_queries[0], limit=8, min_dur=10, max_dur=180)
        if vn_probe:
            vn_baseline_views = max(1, int(sum(x["view_count"] for x in vn_probe) / len(vn_probe)))

    console.print("[bold cyan]2. Chấm điểm tốc độ lan truyền & Dự báo khoảng trống xu hướng (Trend Arbitrage)...[/bold cyan]")
    forecast_clusters: list[dict[str, Any]] = []

    for sq in seed_queries:
        hits = fast_youtube_flat_probe(sq, limit=12, min_dur=12, max_dur=160)
        fresh_hits = [
            h
            for h in hits
            if f"yt:{h['id']}" not in used_ids
            and not is_forbidden_off_brand(h["title"], dna)
        ]
        if not fresh_hits:
            continue
        fresh_hits.sort(key=lambda x: x["view_count"], reverse=True)
        top_hits = fresh_hits[:4]
        avg_views = sum(x["view_count"] for x in top_hits) / len(top_hits)
        max_views = top_hits[0]["view_count"]

        # Log-scaled global demand (0..45)
        demand_pts = min(45.0, math.log10(max(max_views, 10) + 1) * 6.4)
        # Cross-border arbitrage / VN opportunity gap (0..30)
        ratio_vs_vn = max_views / max(vn_baseline_views, 5_000)
        gap_pts = min(30.0, max(8.0, math.log10(max(ratio_vs_vn, 1.2)) * 14.0))
        # Novelty vs channel's own recent videos (0..25)
        sample_words = [w for w in re.findall(r"[a-zA-Z]{4,}", top_hits[0]["title"].lower())][:5]
        already_covered_penalty = sum(4.0 for w in sample_words if w in recent_titles)
        novelty_pts = max(5.0, 25.0 - already_covered_penalty)

        forecast_score = round(min(99.0, demand_pts + gap_pts + novelty_pts), 1)
        horizon = (
            "Đang bùng nổ quốc tế — Điểm rơi vàng Việt hóa trong 24-48h tới"
            if forecast_score >= 78
            else "Xu hướng bền vững (Evergreen) — Phù hợp lên lịch trong tuần"
        )

        forecast_clusters.append(
            {
                "seed_cluster": sq,
                "forecast_score": forecast_score,
                "demand_pts": round(demand_pts, 1),
                "vn_gap_pts": round(gap_pts, 1),
                "novelty_pts": round(novelty_pts, 1),
                "forecast_horizon": horizon,
                "peak_global_views": max_views,
                "avg_top4_views": int(avg_views),
                "signal_examples": [
                    {
                        "title": h["title"],
                        "channel": h["channel"],
                        "views": h["view_count"],
                        "duration_sec": h["duration_sec"],
                        "url": h["url"],
                    }
                    for h in top_hits[:3]
                ],
            }
        )

    forecast_clusters.sort(key=lambda x: x["forecast_score"], reverse=True)

    if forecast_clusters:
        table = Table(title="Bảng Dự Báo Xu Hướng Trước Khi Lên Ý Tưởng (Trend Forecast)")
        table.add_column("#", justify="right")
        table.add_column("Cụm Chủ Đề (Cluster)", style="bold yellow")
        table.add_column("Forecast Score", justify="right", style="bold green")
        table.add_column("Peak Views Quốc Tế", justify="right")
        table.add_column("Nhận Định Điểm Rơi", max_width=42)
        for idx, fc in enumerate(forecast_clusters, 1):
            table.add_row(
                str(idx),
                fc["seed_cluster"],
                f"{fc['forecast_score']}/100",
                f"{fc['peak_global_views']:,}",
                fc["forecast_horizon"],
            )
        console.print(table)

    report = {
        "generated_at": dt.datetime.now().isoformat(),
        "channel_name": dna.get("channel_name"),
        "recommended_pillar": status["quota_plan"]["recommended_next_pillar"],
        "recent_hooks_to_avoid_repeating": status["recent_opening_hooks"][:5],
        "breaking_news_signals": news_signals[:8],
        "forecast_clusters": forecast_clusters,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(f"[bold green]Saved forecast report -> {out_path.resolve()}[/bold green]")
    return report


def enrich_video_metadata(video_urls: list[str]) -> list[dict[str, Any]]:
    if is_youtube_bot_blocked() or not video_urls:
        return []
    ydl_opts = {
        "js_runtimes": {"node": {}, "deno": {}},
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "noplaylist": True,
        "logger": _YtdlpCircuitLogger(),
    }
    today = dt.date.today()
    enriched: list[dict[str, Any]] = []
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        for u in video_urls:
            if is_youtube_bot_blocked():
                break
            info = ydl.extract_info(u, download=False)
            if is_youtube_bot_blocked():
                break
            if not info:
                continue
            views = int(info.get("view_count") or 0)
            likes = int(info.get("like_count") or 0)
            comments = int(info.get("comment_count") or 0)
            up_str = info.get("upload_date") or ""
            days_old = 60
            if len(up_str) == 8 and up_str.isdigit():
                try:
                    d = dt.date(int(up_str[:4]), int(up_str[4:6]), int(up_str[6:8]))
                    days_old = max(1, (today - d).days)
                except ValueError:
                    pass
            vpd = round(views / days_old, 1)
            enriched.append(
                {
                    "source_id": extract_canonical_source_id(u),
                    "id": info.get("id"),
                    "url": info.get("webpage_url") or u,
                    "title": info.get("title") or "",
                    "channel": info.get("uploader") or info.get("channel") or "",
                    "duration_sec": float(info.get("duration") or 0),
                    "view_count": views,
                    "like_count": likes,
                    "comment_count": comments,
                    "views_per_day": vpd,
                    "upload_date": up_str,
                    "categories": info.get("categories") or [],
                    "tags": (info.get("tags") or [])[:15],
                    "license": info.get("license") or "",
                    "track": info.get("track") or "",
                    "artist": info.get("artist") or "",
                    "age_limit": int(info.get("age_limit") or 0),
                    "live_status": info.get("live_status") or "",
                    "description_snippet": (info.get("description") or "")[:350],
                }
            )
    return enriched


def run_hunt_sources(queries: list[str], max_candidates: int = 6, max_duration: int = 160, out_path: Path | None = None) -> dict[str, Any]:
    conn = get_conn()
    status = get_status_payload(conn)
    dna = load_channel_dna()
    used_ids = set(status["used_source_ids"])

    per_query_pools: list[list[dict[str, Any]]] = []
    seen_sids: set[str] = set()
    for q in queries:
        q_items: list[dict[str, Any]] = []
        for item in fast_youtube_flat_probe(q, limit=12, min_dur=12, max_dur=max_duration):
            sid = f"yt:{item['id']}"
            if sid in used_ids or sid in seen_sids:
                continue
            if is_forbidden_off_brand(item["title"], dna):
                continue
            rel = compute_query_relevance(q, item["title"], channel=item.get("channel", ""))
            item["relevance_score"] = rel["relevance_score"]
            item["matched_tokens"] = rel["matched_tokens"]
            item["matched_query"] = q
            q_items.append(item)
            seen_sids.add(sid)
        q_items.sort(
            key=lambda x: (x["relevance_score"], math.log10(max(1, x["view_count"]) + 10)),
            reverse=True,
        )
        per_query_pools.append(q_items)

    # Round-robin across every query so niche queries aren't drowned out by generic high-view clips
    picked_flat: list[dict[str, Any]] = []
    seen_channels: dict[str, int] = {}
    cursors = [0] * len(per_query_pools)
    while len(picked_flat) < max_candidates:
        progressed = False
        for q_idx, pool in enumerate(per_query_pools):
            while cursors[q_idx] < len(pool):
                cand = pool[cursors[q_idx]]
                cursors[q_idx] += 1
                ch = (cand["channel"] or "unknown").lower()
                if seen_channels.get(ch, 0) >= 2:
                    continue
                picked_flat.append(cand)
                seen_channels[ch] = seen_channels.get(ch, 0) + 1
                progressed = True
                break
            if len(picked_flat) >= max_candidates:
                break
        if not progressed:
            break

    flat_by_url = {c["url"]: c for c in picked_flat}
    picked_urls = [c["url"] for c in picked_flat]

    console.print(f"[bold cyan]Đang kiểm tra siêu dữ liệu chi tiết cho {len(picked_urls)} video nguồn ứng viên...[/bold cyan]")
    detailed = enrich_video_metadata(picked_urls)
    for d in detailed:
        orig = flat_by_url.get(d["url"]) or flat_by_url.get(f"https://www.youtube.com/watch?v={d.get('id')}") or {}
        mq = orig.get("matched_query") or (queries[0] if queries else "")
        rel_full = compute_query_relevance(
            mq,
            d.get("title", ""),
            description=d.get("description_snippet", ""),
            tags=d.get("tags") or [],
            channel=d.get("channel", ""),
        )
        d["matched_query"] = mq
        d["relevance_score"] = rel_full["relevance_score"]
        d["matched_tokens"] = rel_full["matched_tokens"]

    detailed.sort(
        key=lambda x: (x.get("relevance_score", 0.0), math.log10(max(x.get("views_per_day", 0.0), 1.0) + 1.0)),
        reverse=True,
    )

    out = {
        "hunted_at": dt.datetime.now().isoformat(),
        "queries": queries,
        "excluded_used_sources_count": len(used_ids),
        "candidates": detailed,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(f"[bold green]Saved {len(detailed)} source candidates -> {out_path.resolve()}[/bold green]")
    return out


_VI_TO_EN_BROLL_MAP: list[tuple[tuple[str, ...], str]] = [
    (("nhà máy", "dây chuyền", "lắp ráp", "nhà xưởng"), "factory assembly line production 4k"),
    (("ô tô điện", "xe điện", "xe hơi", "ô tô"), "electric vehicle car factory assembly"),
    (("đất nền", "phân lô", "lô đất", "bất động sản", "bỏ hoang"), "vietnam real estate land drone 4k"),
    (("tàu điện", "metro", "đường sắt đô thị"), "ho chi minh metro train 4k"),
    (("cảng", "container", "xuất khẩu", "tàu hàng"), "container port terminal timelapse 4k"),
    (("chip", "bán dẫn", "vi mạch", "phòng sạch", "fab"), "semiconductor cleanroom wafer fab"),
    (("lớp học", "học sinh", "pisa", "trường học", "đại học"), "asian students classroom school"),
    (("văn miếu", "chùa", "đền cổ", "bia tiến sĩ", "khoa cử"), "hanoi temple of literature pagoda 4k"),
    (("mâm cơm", "cầm đũa", "đôi đũa", "tết", "bánh chưng", "gia đình"), "vietnam tet family meal chopsticks"),
    (("quốc hội", "nghị trường", "đại biểu"), "vietnam national assembly parliament"),
    (("ốc vít", "cơ khí", "gia công", "cnc"), "precision screw bolt cnc machining"),
    (("thép", "gang thép", "hòa phát", "lò cao"), "steel mill factory production"),
    (("ngân hàng", "thế chấp", "tín dụng", "chứng khoán"), "banking finance city skyline"),
    (("robot", "tự động hóa", "ai ", "trí tuệ nhân tạo"), "industrial robotics automation factory"),
    (("chung cư", "cao ốc", "đô thị", "nhà ở xã hội"), "vietnam apartment buildings urban 4k"),
    (("sông mekong", "đồng bằng", "nông nghiệp", "lúa"), "mekong delta vietnam aerial 4k"),
    (("thái lan", "bangkok", "tết té nước", "songkran"), "bangkok thailand temple street 4k"),
    (("nhật bản", "tokyo", "kyoto"), "tokyo japan street skyline 4k"),
    (("hàn quốc", "seoul", "ulsan"), "seoul south korea city 4k"),
    (("trung quốc", "evergrande", "thượng hải", "thâm quyến"), "china ghost city buildings"),
]

_PROPER_NOUN_KEEP = (
    "vinfast", "vinaxuki", "vingroup", "vinhomes", "evergrande", "viettel", "fpt", "hòa phát",
    "samsung", "intel", "tsmc", "byd", "toyota", "xiaomi", "tesla", "nvidia", "foxconn",
    "hà nội", "tp.hcm", "sài gòn", "hải phòng", "dung quất", "bắc ninh", "hội an", "ninh bình",
    "seoul", "tokyo", "bangkok", "singapore", "asean", "pisa", "nasdaq",
)


def derive_scene_queries(scene: dict[str, Any]) -> list[str]:
    explicit = [str(q).strip() for q in (scene.get("search_queries") or scene.get("broll_queries") or []) if str(q).strip()]
    if explicit:
        return explicit[:3]

    vis_intent = (scene.get("visual_intent") or "").strip()
    narr = (scene.get("narration") or "").strip()
    combined = f"{vis_intent} {narr}"
    combined_low = combined.casefold()

    entities: list[str] = []
    for pn in _PROPER_NOUN_KEEP:
        if pn in combined_low:
            ascii_pn = _norm_ascii(pn)
            if ascii_pn not in entities:
                entities.append(ascii_pn)

    queries: list[str] = []
    for triggers, en_tpl in _VI_TO_EN_BROLL_MAP:
        if any(tr in combined_low for tr in triggers):
            prefix = " ".join(entities[:2]).strip()
            q = f"{prefix} {en_tpl}".strip() if prefix and prefix not in en_tpl else en_tpl
            if q not in queries:
                queries.append(q)
            if len(queries) >= 2:
                break

    if not queries:
        # Fallback: extract compact ASCII keywords from visual_intent / entities
        raw_src = vis_intent or narr
        ascii_words = [
            w for w in _meaningful_tokens(raw_src)
            if w not in {"canh", "hinh", "anh", "chuyen", "xen", "ke", "nhin", "tu", "tren", "cao"}
        ]
        q_parts = entities[:2] + ascii_words[:5]
        fallback_q = " ".join(dict.fromkeys(q_parts)).strip() or "vietnam documentary b-roll 4k"
        queries.append(fallback_q)

    return queries[:2]


def run_hunt_for_scenes(
    plan_path: Path,
    per_scene: int = 3,
    max_duration: int = 240,
    out_path: Path | None = None,
) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    scenes = plan.get("scenes") or []
    if not scenes:
        raise ValueError(f"No 'scenes' found in {plan_path}")

    conn = get_conn()
    status = get_status_payload(conn)
    dna = load_channel_dna()
    used_ids = set(status["used_source_ids"])

    scene_records: list[dict[str, Any]] = []
    url_to_meta: dict[str, dict[str, Any]] = {}

    for idx, sc in enumerate(scenes, 1):
        sid = sc.get("scene_id") or f"scene_{idx:02d}"
        vis_intent = (sc.get("visual_intent") or "").strip()
        queries = derive_scene_queries(sc)
        score_ref = f"{' '.join(queries)} {vis_intent}".strip()

        pool: dict[str, dict[str, Any]] = {}
        for q in queries:
            for item in fast_youtube_flat_probe(q, limit=10, min_dur=12, max_dur=max_duration):
                vid_sid = f"yt:{item['id']}"
                if vid_sid in used_ids or vid_sid in pool:
                    continue
                if is_forbidden_off_brand(item["title"], dna):
                    continue
                rel = compute_query_relevance(score_ref, item["title"], channel=item.get("channel", ""))
                item["relevance_score"] = rel["relevance_score"]
                item["matched_tokens"] = rel["matched_tokens"]
                item["matched_query"] = q
                pool[vid_sid] = item

        ranked = sorted(
            pool.values(),
            key=lambda x: (x["relevance_score"], math.log10(max(1, x["view_count"]) + 10)),
            reverse=True,
        )[: max(1, per_scene)]

        scene_records.append(
            {
                "scene_id": sid,
                "visual_intent": vis_intent,
                "derived_queries": queries,
                "candidate_urls": [r["url"] for r in ranked],
            }
        )
        for r in ranked:
            u = r["url"]
            if u not in url_to_meta:
                url_to_meta[u] = {
                    "for_scenes": [sid],
                    "matched_query": r["matched_query"],
                    "flat_relevance": r["relevance_score"],
                    "score_ref": score_ref,
                }
            else:
                if sid not in url_to_meta[u]["for_scenes"]:
                    url_to_meta[u]["for_scenes"].append(sid)
                if r["relevance_score"] > url_to_meta[u]["flat_relevance"]:
                    url_to_meta[u]["flat_relevance"] = r["relevance_score"]
                    url_to_meta[u]["matched_query"] = r["matched_query"]
                    url_to_meta[u]["score_ref"] = score_ref

    unique_urls = list(url_to_meta.keys())
    console.print(
        f"[bold cyan]Đang kiểm tra siêu dữ liệu cho {len(unique_urls)} nguồn B-roll duy nhất của {len(scenes)} phân cảnh...[/bold cyan]"
    )
    detailed = enrich_video_metadata(unique_urls)
    detailed_by_url: dict[str, dict[str, Any]] = {}
    for d in detailed:
        u = d["url"]
        meta = url_to_meta.get(u) or url_to_meta.get(f"https://www.youtube.com/watch?v={d.get('id')}") or {}
        mq = meta.get("matched_query", "")
        sref = meta.get("score_ref", mq)
        rel_full = compute_query_relevance(
            sref,
            d.get("title", ""),
            description=d.get("description_snippet", ""),
            tags=d.get("tags") or [],
            channel=d.get("channel", ""),
        )
        d["for_scenes"] = meta.get("for_scenes", [])
        d["matched_query"] = mq
        d["relevance_score"] = rel_full["relevance_score"]
        d["matched_tokens"] = rel_full["matched_tokens"]
        detailed_by_url[u] = d

    for sr in scene_records:
        sr["candidates"] = [
            detailed_by_url[u] for u in sr["candidate_urls"] if u in detailed_by_url
        ]
        sr["candidates"].sort(key=lambda x: x.get("relevance_score", 0.0), reverse=True)

    detailed.sort(
        key=lambda x: (x.get("relevance_score", 0.0), math.log10(max(x.get("views_per_day", 0.0), 1.0) + 1.0)),
        reverse=True,
    )

    out = {
        "hunted_at": dt.datetime.now().isoformat(),
        "plan_path": str(plan_path.resolve()),
        "scenes_count": len(scenes),
        "excluded_used_sources_count": len(used_ids),
        "scenes": scene_records,
        "candidates": detailed,
    }
    if out_path:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(
            f"[bold green]Saved {len(detailed)} scene-matched candidates ({len(scenes)} scenes) -> {out_path.resolve()}[/bold green]"
        )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Trend Forecaster & Multi-Source Hunter")
    parser.add_argument("--channel", default="", help="Optional channel_id (e.g. tech_decode, conflict_osint, goc_nhin_vu)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_fc = sub.add_parser("forecast", help="Evaluate & forecast trends BEFORE ideation")
    p_fc.add_argument("--topic", default="", help="Optional specific seed topic override")
    p_fc.add_argument("--out", default="runs/latest_forecast.json")

    p_hunt = sub.add_parser("hunt", help="Hunt safe multi-source B-roll AFTER idea approval")
    p_hunt.add_argument("--queries", nargs="+", required=True, help="Search queries derived from the approved idea")
    p_hunt.add_argument("--max-candidates", type=int, default=6)
    p_hunt.add_argument("--max-duration", type=int, default=160)
    p_hunt.add_argument("--out", required=True, help="Output JSON path for hunted candidates")

    p_hs = sub.add_parser("hunt-scenes", help="Hunt targeted B-roll per scene from script_draft.json / script_plan.json")
    p_hs.add_argument("--plan", required=True, help="Path to script_draft.json or script_plan.json")
    p_hs.add_argument("--per-scene", type=int, default=3, help="Max candidates per scene (default: 3)")
    p_hs.add_argument("--max-duration", type=int, default=240)
    p_hs.add_argument("--out", required=True, help="Output JSON path for scene-matched candidates")

    args = parser.parse_args()
    if args.channel:
        os.environ["SVP_CHANNEL"] = args.channel.strip()
    if args.cmd == "forecast":
        run_forecast(args.topic, Path(args.out))
    elif args.cmd == "hunt":
        run_hunt_sources(args.queries, args.max_candidates, args.max_duration, Path(args.out))
    elif args.cmd == "hunt-scenes":
        run_hunt_for_scenes(Path(args.plan), args.per_scene, args.max_duration, Path(args.out))


if __name__ == "__main__":
    main()
