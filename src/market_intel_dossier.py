#!/usr/bin/env python3
"""
Unified Market, Competitor & Audience Comment Intelligence (`market_intel_dossier.py`).

Zero-API-key pre-script research engine for `D:\\social-video-pipeline`.
Combines existing studio modules into ONE structured dossier (`market_intel_dossier.json`
+ `market_intel_dossier.md`) before ideation, packaging, and hook/script writing:

  1. Market & Search Demand:
     - YouTube Autocomplete + SERP Top Videos + Opportunity Score + Safe Tags
       (`youtube_seo_intel.run_topic_taste_and_competitor_audit`)
     - Optional Google/YouTube Trends scan (`youtube_trends_intel.run_bulk_trends_scan`)
  2. Competitor Intelligence:
     - Channel watchlist (`config/channels/<id>.json` -> `competitor_watchlist`,
       `channel_seo.competitor_benchmarks`, `scan_seeds.reference_channels`) + top
       SERP-discovered competitor channels
     - Title/packaging patterns, duration/view benchmarks, 0-20s spoken hooks, and
       optional rolling-median breakout analysis (`research_intel.run_breakout_analysis`)
  3. Audience Comment Psychology (Competitor + Own Channel):
     - Clean top-liked competitor viewer comments (`research_intel.run_comments_pulse`)
     - Own-channel historical viewer comments & topic requests (`data/publish_hub.db`
       via `comment_hub`)
     - Deterministic multilingual clustering (VI / JA / PL / DE / EN):
       questions (content gaps), pain points / skepticism (hook triggers),
       topic requests, and high-resonance praise.

All outputs live under `runs/research_intel/` (or explicit `--out-dir`), isolated from
episode B-roll `sources/` per `project_isolation.py`.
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

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
CHANNELS_DIR = ROOT_DIR / "config" / "channels"
DATA_DIR = ROOT_DIR / "data"
RESEARCH_DIR = ROOT_DIR / "runs" / "research_intel"
PUBLISH_HUB_DB = DATA_DIR / "publish_hub.db"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


# ---------------------------------------------------------------------------
# Helpers: channel config loading, seed selection, slugification
# ---------------------------------------------------------------------------


def _slugify(text: str, max_len: int = 44) -> str:
    raw = re.sub(r"[^\w\s-]", "", (text or "").strip().lower(), flags=re.UNICODE)
    slug = re.sub(r"[\s_-]+", "_", raw).strip("_")
    return (slug[:max_len].strip("_") or "topic")


def load_channel_config(channel_id: str) -> dict[str, Any]:
    if not channel_id:
        return {}
    path = CHANNELS_DIR / f"{channel_id}.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def resolve_channel_watchlist(cfg: dict[str, Any], extra: list[str] | None = None) -> list[str]:
    """Merge competitor handles/URLs from CLI + channel config without duplicates."""
    seen: set[str] = set()
    out: list[str] = []

    def _add(item: Any) -> None:
        val = ""
        if isinstance(item, str):
            val = item.strip()
        elif isinstance(item, dict):
            val = str(item.get("url") or item.get("handle") or item.get("channel_url") or "").strip()
        if not val:
            return
        key = val.lower().rstrip("/")
        if key not in seen:
            seen.add(key)
            out.append(val)

    for x in extra or []:
        _add(x)
    for x in cfg.get("competitor_watchlist") or []:
        _add(x)
    seo = cfg.get("channel_seo") or {}
    for x in seo.get("competitor_benchmarks") or []:
        _add(x)
    seeds = cfg.get("scan_seeds") or {}
    for x in seeds.get("reference_channels") or []:
        _add(x)
    return out


def resolve_default_topic(cfg: dict[str, Any], pillar: str = "") -> str:
    """Pick a native-language seed query from channel config if user omitted --topic."""
    seeds = cfg.get("scan_seeds") or {}
    # Prefer native market gap queries first (e.g. pl_gap_queries, ja_gap_queries, de_gap_queries, vi_gap_queries)
    lang = str(cfg.get("language") or cfg.get("target_market") or "").lower()
    candidate_lists: list[list[str]] = []
    for key in (f"{lang}_gap_queries", "local_gap_queries", "gap_queries", "queries", "foreign_queries"):
        vals = seeds.get(key)
        if isinstance(vals, list) and vals:
            candidate_lists.append([str(v).strip() for v in vals if str(v).strip()])

    # Check pillar description/keywords if pillar is explicitly requested
    pillar_hint = ""
    pillars = cfg.get("content_pillars") or {}
    if pillar and isinstance(pillars.get(pillar), dict):
        pillar_hint = str(pillars[pillar].get("description") or "").lower()

    if pillar_hint and candidate_lists:
        # Try to match a seed query sharing tokens with pillar hint or growth_review patterns
        patterns = (cfg.get("growth_review") or {}).get("topic_patterns") or {}
        pat_str = str(patterns.get(pillar) or "")
        if pat_str:
            try:
                rx = re.compile(pat_str, re.I)
                for q in candidate_lists[0]:
                    if rx.search(q):
                        return q
            except re.error:
                pass
        # Special lightweight keyword matching for common pillars (e.g., neighborhood_ninjou -> 人情)
        if "ninjou" in pillar.lower() or "láng giềng" in pillar_hint or "人情" in pillar_hint:
            for q in candidate_lists[0]:
                if "人情" in q or "近所" in q:
                    return q

    for lst in candidate_lists:
        if lst:
            return lst[0]

    # Fallback to channel keywords or channel name
    kws = (cfg.get("channel_seo") or {}).get("channel_keywords") or []
    if kws:
        return " ".join(str(k) for k in kws[:3])
    return str(cfg.get("channel_name") or "").strip()


# ---------------------------------------------------------------------------
# Multilingual Viewer Comment Clustering (Deterministic, 0 LLM cost)
# ---------------------------------------------------------------------------

_QUESTION_PATTERNS = re.compile(
    r"(\?|？|\b(dlaczego|czemu|jak|ile|czy|kiedy|gdzie|skąd|co zrobić|co jeśli|"
    r"warum|wieso|wie viel|was passiert|how|why|what if|where|when|tại sao|làm sao|bao nhiêu|có nên)\b|"
    r"(なぜ|どうして|どうやって|いくら|ですか|でしょうか|教えて))",
    re.I,
)

_REQUEST_PATTERNS = re.compile(
    r"(\b(zrób|nagraj|proszę o odcinek|kolejny odcinek|temat na|warto omówić|"
    r"mach mal|bitte ein video|nächstes video|please cover|make a video|next video|làm về|làm tập|phân tích thêm)\b|"
    r"(取り上げて|解説してほしい|動画にして|続編|次回|リクエスト|聴きたい|聞いてみたい))",
    re.I,
)

_PAIN_SKEPTIC_PATTERNS = re.compile(
    r"(\b(oszustwo|złodzieje|drogo|masakra|absurd|bzdura|nie działa|nieprawda|kłamstwo|podwyżk|rachunek|boję się|problem|szkoda|niestety|"
    r"abzocke|betrug|teuer|quatsch|stimmt nicht|leider|angst|scam|wrong|fake|expensive|worried|"
    r"lừa đảo|vô lý|sai rồi|quá đắt|lo lắng|khó tin|chết dở|bất công)\b|"
    r"(高すぎる|無理|嘘|おかしい|詐欺|不安|辛い|泣いた|許せない|理不尽|腹が立つ|納得いかない|間違い|違うと思))",
    re.I,
)

_PRAISE_RESONANCE_PATTERNS = re.compile(
    r"(\b(dzięki|dziękuję|super|świetny|konkretny|mądry|przydatne|polecam|brawo|dokładnie|"
    r"danke|super|hilfreich|genau|toll|great|thanks|helpful|accurate|cảm ơn|hay quá|đúng quá|dễ hiểu|chất lượng)\b|"
    r"(ありがとう|感謝|泣け|感動|素敵|落ち着く|わかりやすい|勉強になり|素晴らしい|心温まる|スカッと|救われ))",
    re.I,
)


def classify_comment_bucket(text: str, likes: int = 0) -> dict[str, Any]:
    """Classify a viewer comment into actionable editorial buckets."""
    clean = re.sub(r"\s+", " ", (text or "").strip())
    low = clean.lower()
    tags: list[str] = []

    if _REQUEST_PATTERNS.search(clean):
        tags.append("topic_request")
    if _QUESTION_PATTERNS.search(clean):
        tags.append("question")
    if _PAIN_SKEPTIC_PATTERNS.search(clean):
        tags.append("pain_or_skepticism")
    if _PRAISE_RESONANCE_PATTERNS.search(clean):
        tags.append("praise_or_resonance")

    # Fallback: use comment_hub.classify_viewer_comment if available
    intent = ""
    try:
        import comment_hub

        ch_cls = comment_hub.classify_viewer_comment(clean, likes=likes)
        intent = str(ch_cls.get("intent_category") or "")
        if intent == "topic_request" and "topic_request" not in tags:
            tags.append("topic_request")
        elif intent == "question" and "question" not in tags:
            tags.append("question")
        elif intent in ("critique", "fact_correction") and "pain_or_skepticism" not in tags:
            tags.append("pain_or_skepticism")
        elif intent == "praise" and "praise_or_resonance" not in tags:
            tags.append("praise_or_resonance")
    except Exception:
        pass

    # Primary bucket priority: topic_request > question > pain_or_skepticism > praise_or_resonance > general
    if "topic_request" in tags:
        primary = "topic_request"
    elif "question" in tags:
        primary = "question"
    elif "pain_or_skepticism" in tags:
        primary = "pain_or_skepticism"
    elif "praise_or_resonance" in tags:
        primary = "praise_or_resonance"
    else:
        primary = "general"

    return {
        "primary_bucket": primary,
        "tags": tags,
        "hub_intent": intent,
        "char_len": len(clean),
        "has_number": bool(re.search(r"\d", low)),
    }


def analyze_comment_themes(
    competitor_comments: list[dict[str, Any]],
    own_comments: list[dict[str, Any]] | None = None,
    *,
    max_per_bucket: int = 8,
) -> dict[str, Any]:
    """Cluster external + own-channel viewer comments into editorial signal buckets."""
    buckets: dict[str, list[dict[str, Any]]] = {
        "topic_request": [],
        "question": [],
        "pain_or_skepticism": [],
        "praise_or_resonance": [],
        "general": [],
    }

    def _ingest(items: list[dict[str, Any]], origin: str) -> None:
        for item in items:
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            likes = int(item.get("likes") or item.get("like_count") or 0)
            cls = classify_comment_bucket(text, likes=likes)
            row = {
                "origin": origin,
                "author": str(item.get("author") or ""),
                "likes": likes,
                "text": text[:420],
                "translated_vi": str(item.get("translated_vi") or "")[:320],
                "video_title": str(item.get("video_title") or ""),
                "video_url": str(item.get("video_url") or ""),
                "primary_bucket": cls["primary_bucket"],
                "tags": cls["tags"],
                "has_number": cls["has_number"],
            }
            buckets[cls["primary_bucket"]].append(row)

    _ingest(competitor_comments, "competitor")
    _ingest(own_comments or [], "own_channel")

    # Sort each bucket by likes descending, then own_channel first on ties
    for key in buckets:
        buckets[key].sort(key=lambda r: (r["likes"], 1 if r["origin"] == "own_channel" else 0), reverse=True)

    counts = {k: len(v) for k, v in buckets.items()}
    total = sum(counts.values())
    trimmed = {k: v[:max_per_bucket] for k, v in buckets.items()}

    return {
        "total_analyzed": total,
        "counts": counts,
        "buckets": trimmed,
    }


# ---------------------------------------------------------------------------
# Own-Channel Comments Reader (`data/publish_hub.db`)
# ---------------------------------------------------------------------------


def load_own_channel_comments(channel_id: str, limit: int = 25) -> dict[str, Any]:
    """Read previously synced own-channel comments & audience insights from publish_hub.db."""
    if not channel_id or not PUBLISH_HUB_DB.is_file():
        return {"available": False, "comments": [], "summary": {}}
    try:
        import comment_hub

        con = sqlite3.connect(str(PUBLISH_HUB_DB))
        con.row_factory = sqlite3.Row
        try:
            comment_hub.ensure_comment_schema(con)
            rows = comment_hub.query_viewer_comments(con, channel_id=channel_id, limit=limit)
            summary = comment_hub.summarize_audience_insights(con, channel_id=channel_id)
        finally:
            con.close()
        return {
            "available": True,
            "comments": rows,
            "summary": summary,
        }
    except Exception as exc:
        return {"available": False, "error": str(exc), "comments": [], "summary": {}}


# ---------------------------------------------------------------------------
# Core Unified Dossier Runner
# ---------------------------------------------------------------------------


def _extract_competitor_comment_list(pulse: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for vid in pulse.get("videos") or []:
        v_title = str(vid.get("title") or "")
        v_url = str(vid.get("url") or "")
        for c in (vid.get("top_comments") or vid.get("comments") or []):
            if isinstance(c, dict):
                out.append(
                    {
                        "author": c.get("author", ""),
                        "likes": c.get("likes", c.get("like_count", 0)),
                        "text": c.get("text", ""),
                        "video_title": v_title,
                        "video_url": v_url,
                    }
                )
    if not out:
        for c in pulse.get("top_viewer_voices") or []:
            if isinstance(c, dict):
                out.append(
                    {
                        "author": c.get("author", ""),
                        "likes": c.get("likes", c.get("like_count", 0)),
                        "text": c.get("text", ""),
                        "video_title": str(c.get("video_title") or ""),
                        "video_url": "",
                    }
                )
    return out


def _extract_competitor_hooks(pulse: dict[str, Any]) -> list[dict[str, Any]]:
    hooks: list[dict[str, Any]] = []
    for vid in pulse.get("videos") or []:
        hook_text = str(vid.get("hook_text") or "").strip()
        if not hook_text:
            continue
        hooks.append(
            {
                "title": str(vid.get("title") or ""),
                "channel": str(vid.get("channel") or ""),
                "views": int(vid.get("view_count") or vid.get("views") or 0),
                "url": str(vid.get("url") or ""),
                "hook_text": hook_text[:600],
                "hook_signals": vid.get("hook_signals") or {},
            }
        )
    return hooks


def _extract_discovered_competitor_urls(audit: dict[str, Any]) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    for ch in audit.get("competitor_channels") or []:
        u = str(ch.get("channel_url") or ch.get("url") or "").strip()
        if u and u.lower() not in seen:
            seen.add(u.lower())
            urls.append(u)
    if not urls:
        for v in audit.get("top_videos") or []:
            u = str(v.get("channel_url") or "").strip()
            if u and u.lower() not in seen:
                seen.add(u.lower())
                urls.append(u)
    return urls


def build_actionable_brief(dossier: dict[str, Any]) -> dict[str, Any]:
    """Distill market, competitor, and comment signals into a concise pre-script brief."""
    market = dossier.get("market_demand") or {}
    comp = dossier.get("competitor_intel") or {}
    comments = dossier.get("audience_comments") or {}
    buckets = (comments.get("themes") or {}).get("buckets") or {}

    autocomplete = (market.get("autocomplete") or [])[:10]
    safe_tags = (market.get("recommended_tags") or [])[:12]

    top_gaps = [
        {"likes": c["likes"], "origin": c["origin"], "text": c["text"]}
        for c in (buckets.get("question") or [])[:5]
    ]
    top_pain = [
        {"likes": c["likes"], "origin": c["origin"], "text": c["text"]}
        for c in (buckets.get("pain_or_skepticism") or [])[:5]
    ]
    top_requests = [
        {"likes": c["likes"], "origin": c["origin"], "text": c["text"]}
        for c in (buckets.get("topic_request") or [])[:5]
    ]
    top_praise = [
        {"likes": c["likes"], "origin": c["origin"], "text": c["text"]}
        for c in (buckets.get("praise_or_resonance") or [])[:4]
    ]

    top_comp_videos = [
        {
            "title": str(v.get("title") or ""),
            "channel": str(v.get("channel") or ""),
            "views": int(v.get("view_count") or v.get("views") or 0),
            "duration_sec": int(v.get("duration_sec") or 0),
            "url": str(v.get("url") or ""),
        }
        for v in (market.get("top_videos") or [])[:5]
    ]

    breakout_highlights: list[dict[str, Any]] = []
    for br in comp.get("breakouts") or []:
        for b in (br.get("breakouts") or [])[:3]:
            breakout_highlights.append(
                {
                    "channel": br.get("channel_title") or br.get("channel_input") or "",
                    "title": b.get("title", ""),
                    "views": b.get("views", 0),
                    "ratio": b.get("ratio", 0),
                    "classification": b.get("classification", ""),
                    "url": b.get("url", ""),
                }
            )

    return {
        "verdict": market.get("verdict") or "UNKNOWN",
        "opportunity_score": market.get("opportunity_score"),
        "autocomplete_top": autocomplete,
        "recommended_tags": safe_tags,
        "top_competitor_videos": top_comp_videos,
        "competitor_breakouts": breakout_highlights[:6],
        "viewer_questions_content_gaps": top_gaps,
        "viewer_pain_hook_triggers": top_pain,
        "viewer_topic_requests": top_requests,
        "viewer_resonance_signals": top_praise,
    }


def render_dossier_markdown(dossier: dict[str, Any]) -> str:
    """Render human- and agent-readable Markdown report."""
    meta = dossier.get("meta") or {}
    market = dossier.get("market_demand") or {}
    comp = dossier.get("competitor_intel") or {}
    comments = dossier.get("audience_comments") or {}
    brief = dossier.get("actionable_brief") or {}
    themes = comments.get("themes") or {}
    buckets = themes.get("buckets") or {}

    lines: list[str] = [
        f"# Market, Competitor & Audience Intel Dossier — `{meta.get('channel_id') or 'general'}`",
        "",
        f"- **Generated at:** `{meta.get('generated_at', '')}`",
        f"- **Topic / Query:** `{meta.get('topic', '')}`",
        f"- **Pillar:** `{meta.get('pillar') or 'auto'}` | **Locale:** `{meta.get('lang', '')}/{meta.get('geo', '')}`",
        f"- **Verdict:** `{brief.get('verdict', 'UNKNOWN')}` | **Opportunity Score:** `{brief.get('opportunity_score')}`",
        "",
        "---",
        "",
        "## 1. Thị Trường & Nhu Cầu Tìm Kiếm (Market & Search Demand)",
        "",
    ]

    if market.get("error"):
        lines.append(f"> ⚠️ Topic-audit error: `{market['error']}`")
        lines.append("")

    ac = brief.get("autocomplete_top") or []
    if ac:
        lines.append("### YouTube Autocomplete (Khán giả đang tự gõ tìm)")
        for q in ac:
            lines.append(f"- `{q}`")
        lines.append("")

    top_vids = brief.get("top_competitor_videos") or []
    if top_vids:
        lines.append("### Top Video Đối Thủ Trên YouTube SERP")
        lines.append("| # | Views | Thời lượng | Kênh | Tiêu đề |")
        lines.append("|---|---:|---:|---|---|")
        for idx, v in enumerate(top_vids, 1):
            dur_m = f"{v['duration_sec']//60}:{v['duration_sec']%60:02d}" if v.get("duration_sec") else "-"
            title = v["title"].replace("|", "\\|")
            ch = v["channel"].replace("|", "\\|")
            lines.append(f"| {idx} | {v['views']:,} | {dur_m} | {ch} | [{title}]({v['url']}) |")
        lines.append("")

    tags = brief.get("recommended_tags") or []
    if tags:
        lines.append(f"**Safe SEO Tags gợi ý:** `{', '.join(tags)}`")
        lines.append("")

    trends = market.get("trends") or {}
    if trends.get("keywords"):
        lines.append("### Xu Hướng (Google/YouTube Trends)")
        for kw in trends["keywords"][:5]:
            lines.append(
                f"- `{kw.get('keyword')}` — score={kw.get('trend_score')} | "
                f"dir={kw.get('direction')} | spark={kw.get('sparkline', '')}"
            )
        lines.append("")

    lines.extend([
        "---",
        "",
        "## 2. Phân Tích Đối Thủ (Competitor Watchlist, Breakout & Hooks 0–20s)",
        "",
    ])

    wl = comp.get("watchlist_used") or []
    if wl:
        lines.append(f"- **Competitors audited:** {', '.join(f'`{x}`' for x in wl)}")
        lines.append("")

    breakouts = brief.get("competitor_breakouts") or []
    if breakouts:
        lines.append("### Video Bước Ngoặt (Breakout ≥ 3x Rolling Median)")
        for b in breakouts:
            lines.append(
                f"- **[{b['channel']}]** `{b['ratio']:.1f}x` ({b['classification']}) — "
                f"**{b['views']:,} views** — [{b['title']}]({b['url']})"
            )
        lines.append("")

    hooks = comp.get("opening_hooks") or []
    if hooks:
        lines.append("### Mẫu Hook 0–20s Của Video Thắng")
        for h in hooks[:4]:
            lines.append(f"- **{h['channel']}** ({h['views']:,} views) — *{h['title']}*")
            lines.append(f"  > {h['hook_text'][:320]}")
        lines.append("")

    lines.extend([
        "---",
        "",
        "## 3. Tâm Lý & Comment Khán Giả (Đối Thủ + Kênh Nhà)",
        "",
        f"- **Tổng comment phân tích:** `{themes.get('total_analyzed', 0)}` "
        f"(Đối thủ: `{comments.get('competitor_comment_count', 0)}` · "
        f"Kênh nhà: `{comments.get('own_channel_comment_count', 0)}`)",
        f"- **Phân nhóm:** `topic_request={themes.get('counts', {}).get('topic_request', 0)}` · "
        f"`question={themes.get('counts', {}).get('question', 0)}` · "
        f"`pain_or_skepticism={themes.get('counts', {}).get('pain_or_skepticism', 0)}` · "
        f"`praise_or_resonance={themes.get('counts', {}).get('praise_or_resonance', 0)}`",
        "",
    ])

    def _render_bucket(title: str, key: str) -> None:
        items = buckets.get(key) or []
        if not items:
            return
        lines.append(f"### {title}")
        for it in items[:6]:
            tag = "Kênh nhà" if it["origin"] == "own_channel" else "Đối thủ"
            lines.append(f"- `[{tag} | {it['likes']} 👍]` {it['text']}")
            if it.get("translated_vi"):
                lines.append(f"  - *Dịch VI:* {it['translated_vi']}")
        lines.append("")

    _render_bucket("A. Khán giả trực tiếp yêu cầu chủ đề (Topic Requests)", "topic_request")
    _render_bucket("B. Câu hỏi & Khoảng trống nội dung (Questions / Content Gaps)", "question")
    _render_bucket("C. Nỗi lo, Bức xúc & Phản biện (Hook 0–10s Emotional Triggers)", "pain_or_skepticism")
    _render_bucket("D. Điểm chạm cảm xúc / Khen ngợi (Resonance Signals)", "praise_or_resonance")

    if not any(buckets.get(k) for k in ("topic_request", "question", "pain_or_skepticism", "praise_or_resonance")):
        gen = buckets.get("general") or []
        if gen:
            lines.append("### Comment nổi bật khác")
            for it in gen[:6]:
                lines.append(f"- `[{it['likes']} 👍]` {it['text']}")
            lines.append("")

    lines.extend([
        "---",
        "",
        "## 4. Ghi Chú Áp Dụng Trước Khi Viết Kịch Bản",
        "1. **Hook 0–10s:** Bắt đầu trực tiếp bằng 1 nỗi lo / hiểu lầm thật ở mục **3.B / 3.C** (không đọc mở bài kiểu báo cáo khô).",
        "2. **Khác biệt hóa đối thủ:** Trả lời ít nhất 1 câu hỏi khán giả chưa thấy rõ ở video đối thủ (mục **3.B**) và đối chiếu góc mới với Top SERP (mục **1**).",
        "3. **Cách ly nguồn:** Toàn bộ dữ liệu trong thư mục `runs/research_intel/` chỉ dùng để nghiên cứu, **không** trỏ làm B-roll trong `sources/`.",
        "",
    ])
    return "\n".join(lines)


def run_market_intel_dossier(
    *,
    channel_id: str = "",
    topic: str = "",
    pillar: str = "",
    competitors: list[str] | None = None,
    top_videos: int = 5,
    max_comments: int = 12,
    hook_sec: float = 20.0,
    with_breakout: bool = False,
    max_breakout_channels: int = 1,
    with_trends: bool = False,
    lang: str = "",
    geo: str = "",
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """Run unified Market + Competitor + Audience Comment intelligence and write dossier."""
    import research_intel
    import youtube_seo_intel

    cfg = load_channel_config(channel_id)
    locale = youtube_seo_intel.resolve_locale_profile(channel_id=channel_id, lang=lang, geo=geo)
    resolved_lang = str(locale.get("lang") or cfg.get("language") or "en")
    resolved_geo = str(locale.get("gl") or locale.get("geo") or "US")

    resolved_topic = (topic or "").strip() or resolve_default_topic(cfg, pillar=pillar)
    if not resolved_topic:
        raise ValueError("Missing --topic and could not resolve a default seed topic from channel config.")

    watchlist = resolve_channel_watchlist(cfg, extra=competitors)

    stamp = dt.datetime.now().strftime("%Y-%m-%d")
    slug = _slugify(resolved_topic)
    ch_part = _slugify(channel_id or resolved_lang, max_len=28)
    target_dir = Path(out_dir) if out_dir else (RESEARCH_DIR / f"market_intel_{ch_part}_{slug}_{stamp}")
    target_dir.mkdir(parents=True, exist_ok=True)

    # 1. Market & Competitor SERP Audit
    audit_data: dict[str, Any] = {}
    audit_error = ""
    try:
        audit_data = youtube_seo_intel.run_topic_taste_and_competitor_audit(
            topic=resolved_topic,
            channel_id=channel_id,
            pillar=pillar,
            lang=resolved_lang,
            geo=resolved_geo,
            top_n=max(4, top_videos),
            top_channels=3,
            deep_winners=min(3, top_videos),
            extra_competitor_channels=watchlist or None,
        )
    except Exception as exc:
        audit_error = str(exc)

    # Merge discovered competitors with watchlist
    discovered_urls = _extract_discovered_competitor_urls(audit_data)
    combined_watchlist = resolve_channel_watchlist(
        {"competitor_watchlist": watchlist + discovered_urls[:3]}
    )

    # 2. Optional Trends scan
    trends_data: dict[str, Any] = {}
    if with_trends:
        try:
            import youtube_trends_intel

            trends_data = youtube_trends_intel.run_bulk_trends_scan(
                keywords=[resolved_topic],
                country=resolved_geo,
                time_period="30d",
                include_az=False,
                sample_n=3,
            )
        except Exception as exc:
            trends_data = {"error": str(exc)}

    # 3. Competitor Viewer Comments + 20s Hooks + Autocomplete
    pulse_dir = target_dir / "_comments_pulse"
    pulse_data: dict[str, Any] = {}
    pulse_error = ""
    try:
        pulse_data = research_intel.run_comments_pulse(
            targets=[resolved_topic],
            topic=resolved_topic,
            channel_id=channel_id,
            top_videos=min(4, max(2, top_videos)),
            max_comments=max_comments,
            include_hooks=True,
            hook_sec=hook_sec,
            lang=resolved_lang,
            geo=resolved_geo,
            out_dir=pulse_dir,
        )
    except Exception as exc:
        pulse_error = str(exc)

    # 4. Optional Competitor Breakout Analysis (rolling median >= 3x)
    breakouts: list[dict[str, Any]] = []
    if with_breakout and combined_watchlist:
        for ch_url in combined_watchlist[: max(1, max_breakout_channels)]:
            try:
                br = research_intel.run_breakout_analysis(
                    ch_url,
                    max_videos=40,
                    window=7,
                    min_ratio=3.0,
                    fmt="long",
                    enrich_neighbors=False,
                    extract_hooks=False,
                    preferred_langs=[resolved_lang],
                    out_dir=target_dir / f"_breakout_{_slugify(ch_url, 24)}",
                )
                breakouts.append(
                    {
                        "channel_input": ch_url,
                        "channel_title": br.get("channel_title") or ch_url,
                        "videos_analyzed": br.get("videos_analyzed", 0),
                        "breakouts": (br.get("breakouts") or [])[:5],
                    }
                )
            except Exception as exc:
                breakouts.append({"channel_input": ch_url, "error": str(exc), "breakouts": []})

    # 5. Own-channel synced comments
    own_data = load_own_channel_comments(channel_id, limit=25)

    # Combine autocomplete from both audit and pulse (handles both dict and list shapes)
    ac_merged: list[str] = []
    ac_seen: set[str] = set()

    def _collect_ac(obj: Any) -> None:
        if isinstance(obj, list):
            for s in obj:
                txt = str(s).strip()
                if txt and txt.lower() not in ac_seen:
                    ac_seen.add(txt.lower())
                    ac_merged.append(txt)
        elif isinstance(obj, dict):
            for k in ("all_unique", "base", "suggestions", "expanded"):
                if k in obj:
                    _collect_ac(obj[k])
            for k, v in obj.items():
                if k not in ("all_unique", "base", "suggestions", "expanded") and isinstance(v, list):
                    _collect_ac(v)

    _collect_ac(audit_data.get("autocomplete"))
    _collect_ac(pulse_data.get("autocomplete"))

    comp_comments = _extract_competitor_comment_list(pulse_data)
    own_comments = own_data.get("comments") or []
    themes = analyze_comment_themes(comp_comments, own_comments)

    # Normalize top videos, verdict, opportunity score, and safe tags from audit_data
    top_vids = audit_data.get("top_videos") or pulse_data.get("videos") or []
    taste = audit_data.get("taste_audit") or {}
    opp = audit_data.get("opportunity") or audit_data.get("keyword_opportunity") or {}
    tag_intel = audit_data.get("tag_intel") or {}
    rec_tags = (
        tag_intel.get("recommended_tags")
        or tag_intel.get("safe_tags")
        or audit_data.get("recommended_tags")
        or audit_data.get("tags")
        or []
    )
    if isinstance(rec_tags, dict):
        rec_tags = rec_tags.get("tags") or []

    verdict_val = (
        taste.get("verdict")
        or (audit_data.get("verdict") or {}).get("decision")
        if isinstance(audit_data.get("verdict"), dict)
        else taste.get("verdict") or audit_data.get("verdict") or "READY"
    )
    opp_score = (
        opp.get("opportunity_score")
        if isinstance(opp, dict) and opp.get("opportunity_score") is not None
        else opp.get("score") if isinstance(opp, dict) else None
    )

    dossier: dict[str, Any] = {
        "meta": {
            "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
            "channel_id": channel_id,
            "channel_name": cfg.get("channel_name", ""),
            "pillar": pillar,
            "topic": resolved_topic,
            "lang": resolved_lang,
            "geo": resolved_geo,
            "out_dir": str(target_dir),
        },
        "market_demand": {
            "verdict": verdict_val,
            "opportunity_score": opp_score,
            "autocomplete": ac_merged[:15],
            "top_videos": top_vids[:8],
            "recommended_tags": rec_tags[:15],
            "trends": trends_data,
            "error": audit_error,
        },
        "competitor_intel": {
            "watchlist_used": combined_watchlist[:6],
            "opening_hooks": _extract_competitor_hooks(pulse_data),
            "breakouts": breakouts,
            "title_playbook": audit_data.get("title_playbook") or {},
        },
        "audience_comments": {
            "competitor_comment_count": len(comp_comments),
            "own_channel_comment_count": len(own_comments),
            "own_channel_summary": own_data.get("summary") or {},
            "themes": themes,
            "error": pulse_error,
        },
    }
    dossier["actionable_brief"] = build_actionable_brief(dossier)

    json_path = target_dir / "market_intel_dossier.json"
    md_path = target_dir / "market_intel_dossier.md"
    json_path.write_text(json.dumps(dossier, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_dossier_markdown(dossier), encoding="utf-8")
    dossier["meta"]["json_path"] = str(json_path)
    dossier["meta"]["md_path"] = str(md_path)
    return dossier


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Unified Market, Competitor & Audience Comment Intelligence Dossier (0 API key)"
    )
    p.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
    p.add_argument("--topic", default="", help="Topic/keyword to research (auto-picks from channel scan_seeds if omitted)")
    p.add_argument("--pillar", default="", help="Optional content pillar hint")
    p.add_argument("--competitors", nargs="*", default=[], help="Optional competitor @handles or channel URLs")
    p.add_argument("--top-videos", type=int, default=5, help="Top SERP videos to inspect (default 5)")
    p.add_argument("--max-comments", type=int, default=12, help="Max clean top-liked comments per video (default 12)")
    p.add_argument("--hook-sec", type=float, default=20.0, help="Opening hook window seconds (default 20)")
    p.add_argument("--with-breakout", action="store_true", help="Also run rolling-median breakout detector on top competitor(s)")
    p.add_argument("--max-breakout-channels", type=int, default=1, help="Max competitor channels for breakout scan (default 1)")
    p.add_argument("--with-trends", action="store_true", help="Also run Google/YouTube Trends scan")
    p.add_argument("--lang", default="", help="Override language code (vi|ja|pl|de|en)")
    p.add_argument("--geo", default="", help="Override geo code (VN|JP|PL|DE|US)")
    p.add_argument("--out-dir", default="", help="Optional output directory")
    p.add_argument("--json", action="store_true", help="Print JSON summary to stdout")
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    res = run_market_intel_dossier(
        channel_id=args.channel,
        topic=args.topic,
        pillar=args.pillar,
        competitors=args.competitors,
        top_videos=args.top_videos,
        max_comments=args.max_comments,
        hook_sec=args.hook_sec,
        with_breakout=args.with_breakout,
        max_breakout_channels=args.max_breakout_channels,
        with_trends=args.with_trends,
        lang=args.lang,
        geo=args.geo,
        out_dir=Path(args.out_dir) if args.out_dir else None,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        meta = res["meta"]
        brief = res["actionable_brief"]
        themes = res["audience_comments"]["themes"]
        print(f"[market-intel] Channel: {meta['channel_id'] or 'general'} | Topic: {meta['topic']}")
        print(f"[market-intel] Verdict: {brief['verdict']} | Autocomplete: {len(brief['autocomplete_top'])} | Top videos: {len(brief['top_competitor_videos'])}")
        print(f"[market-intel] Comments analyzed: {themes['total_analyzed']} ({themes['counts']})")
        print(f"[market-intel] Markdown: {meta['md_path']}")
        print(f"[market-intel] JSON:     {meta['json_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
