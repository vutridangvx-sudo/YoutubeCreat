#!/usr/bin/env python3
r"""
YouTube & Google Trends Bulk Intelligence Engine (`youtube_trends_intel.py`)

Zero-API-key Shared Core module for `D:\social-video-pipeline`, inspired by
Tube Atlas's Trends workflow and upgraded with cross-batch anchor normalization:
  1. Bulk keyword input: CLI list, `.txt`/`.csv` file, or YouTube Autocomplete
     seed expansion (modifiers + optional A-Z / 0-9 alphabet soup).
  2. Google Trends query filters:
       - Country (`WORLDWIDE` / ISO-2 like `VN`, `US`, `JP`, `PL`, `ID`, ...)
       - Time Period (`24h`, `7d`, `30d`, `90d`, `12m`, `5y`, `all`, or raw Trends string)
       - Category (ID or friendly alias: `all`, `business`, `finance`, `health`, `science`, ...)
       - Property (`youtube` default, `web`, `news`, `images`, `shopping`)
  3. Cross-batch Anchor Normalization: queries up to 4 keywords + 1 anchor per
     Google Trends batch, reducing HTTP calls by 4x AND placing all keywords onto
     a single comparable `relative_volume_index` scale.
  4. Trend Analytics: Unicode sparkline (`▁▂▃▄▅▆▇█`), latest/avg/peak/peak_date,
     recent-vs-baseline momentum %, direction (`BREAKOUT`, `RISING`, `STABLE`,
     `DECLINING`, `NO_DATA`), and composite `trend_score`.
  5. Optional enrichment:
       - `--with-related`: Top & Rising related queries from Google Trends.
       - `--with-volume`: YouTube SERP demand proxy (median views, views/day) via `yt-dlp`.
       - `--with-hashtags`: Recurring `#hashtags` extracted from ranking YouTube videos.
  6. Exports: `trends_report.json`, `trends_report.md`, `trends_report.csv`.
"""

from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import json
import math
import random
import re
import statistics
import string
import sys
import time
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

from niche_arbitrage_scanner import _configure_stdio, slugify  # noqa: E402
from youtube_seo_intel import (  # noqa: E402
    _HASHTAG_EXTRACT_RE,
    SUGGEST_HEADERS,
    _query_suggest_once,
    fetch_youtube_autocomplete,
    resolve_locale_profile,
)

console = Console()

TRENDS_BASE_URL = "https://trends.google.com/trends"
TRENDS_EXPLORE_URL = f"{TRENDS_BASE_URL}/api/explore"
TRENDS_MULTILINE_URL = f"{TRENDS_BASE_URL}/api/widgetdata/multiline"
TRENDS_RELATED_URL = f"{TRENDS_BASE_URL}/api/widgetdata/relatedsearches"

SPARK_BLOCKS = "▁▂▃▄▅▆▇█"

TIME_PERIOD_ALIASES: dict[str, str] = {
    "1h": "now 1-H",
    "4h": "now 4-H",
    "24h": "now 1-d",
    "1d": "now 1-d",
    "7d": "now 7-d",
    "30d": "today 1-m",
    "1m": "today 1-m",
    "90d": "today 3-m",
    "3m": "today 3-m",
    "12m": "today 12-m",
    "1y": "today 12-m",
    "5y": "today 5-y",
    "all": "all",
}

PROPERTY_ALIASES: dict[str, str] = {
    "youtube": "youtube",
    "yt": "youtube",
    "web": "",
    "search": "",
    "news": "news",
    "images": "images",
    "shopping": "froogle",
    "froogle": "froogle",
}

CATEGORY_ALIASES: dict[str, int] = {
    "all": 0,
    "arts": 3,
    "entertainment": 3,
    "autos": 47,
    "beauty": 44,
    "books": 22,
    "business": 12,
    "computers": 5,
    "tech": 5,
    "finance": 7,
    "food": 71,
    "games": 8,
    "gaming": 8,
    "health": 45,
    "hobbies": 65,
    "home": 11,
    "internet": 13,
    "jobs": 958,
    "law": 19,
    "news": 16,
    "people": 14,
    "pets": 66,
    "real_estate": 29,
    "reference": 533,
    "science": 174,
    "shopping": 18,
    "sports": 20,
    "travel": 67,
}


# ---------------------------------------------------------------------------
# 1. Input Normalization & Bulk Keyword Loading / Expansion
# ---------------------------------------------------------------------------


def normalize_time_period(raw: str) -> str:
    val = (raw or "12m").strip()
    low = val.lower()
    return TIME_PERIOD_ALIASES.get(low, val)


def normalize_property(raw: str) -> str:
    val = (raw or "youtube").strip().lower()
    if val not in PROPERTY_ALIASES:
        valid = ", ".join(sorted(PROPERTY_ALIASES.keys()))
        raise ValueError(f"Unsupported property '{raw}'. Choose one of: {valid}")
    return PROPERTY_ALIASES[val]


def normalize_category(raw: str | int) -> int:
    if isinstance(raw, int):
        return max(0, raw)
    val = str(raw or "0").strip().lower()
    if val.isdigit():
        return int(val)
    if val in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[val]
    raise ValueError(f"Unsupported category '{raw}'. Use an integer ID or one of: {', '.join(sorted(CATEGORY_ALIASES))}")


def normalize_country(raw: str) -> str:
    val = (raw or "").strip().upper()
    if val in {"", "WORLDWIDE", "GLOBAL", "ALL", "WW"}:
        return ""
    if len(val) == 2 and val.isalpha():
        return val
    raise ValueError(f"Unsupported country code '{raw}'. Use WORLDWIDE or a 2-letter ISO code (e.g., VN, US, JP, PL, ID).")


def load_keywords_from_file(path: Path) -> list[str]:
    """Load keywords from a `.txt` (one per line) or `.csv` (first column / 'keyword' column)."""
    if not path.exists():
        raise FileNotFoundError(f"Keywords file not found: {path}")
    text = path.read_text(encoding="utf-8-sig")
    keywords: list[str] = []
    if path.suffix.lower() == ".csv":
        reader = csv.reader(text.splitlines())
        rows = list(reader)
        if not rows:
            return []
        header = [c.strip().lower() for c in rows[0]]
        kw_col = 0
        start_idx = 0
        for idx, col in enumerate(header):
            if col in {"keyword", "keywords", "query", "term"}:
                kw_col = idx
                start_idx = 1
                break
        for row in rows[start_idx:]:
            if len(row) > kw_col:
                kw = row[kw_col].strip()
                if kw and not kw.startswith("#"):
                    keywords.append(kw)
    else:
        for line in text.splitlines():
            kw = line.strip()
            if kw and not kw.startswith("#"):
                keywords.append(kw)
    return _dedupe_keywords(keywords)


def _dedupe_keywords(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        clean = re.sub(r"\s+", " ", str(raw or "")).strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def expand_seed_keywords_az(
    seed: str,
    *,
    lang: str = "vi",
    geo: str = "VN",
    include_az: bool = False,
    include_digits: bool = False,
    max_keywords: int = 40,
) -> list[str]:
    """Expand a seed keyword via YouTube Autocomplete + modifiers + optional A-Z / 0-9 suffixes."""
    base = fetch_youtube_autocomplete(seed, lang=lang, geo=geo or "US", expand_modifiers=True)
    pool: list[str] = [seed] + list(base.get("all_keywords") or [])

    if include_az or include_digits:
        suffixes: list[str] = []
        if include_az:
            suffixes.extend(list(string.ascii_lowercase))
        if include_digits:
            suffixes.extend(list(string.digits))
        with httpx.Client(headers=SUGGEST_HEADERS, timeout=10.0, follow_redirects=True) as client:
            for ch in suffixes:
                if len(_dedupe_keywords(pool)) >= max_keywords:
                    break
                pool.extend(_query_suggest_once(client, f"{seed} {ch}", lang=lang, geo=geo or "US"))
                time.sleep(0.05)

    deduped = _dedupe_keywords(pool)
    return deduped[:max_keywords] if max_keywords > 0 else deduped


# ---------------------------------------------------------------------------
# 2. Pure Analytics: Sparkline, Momentum, Direction & Anchor Normalization
# ---------------------------------------------------------------------------


def render_sparkline(values: list[int | float], width: int = 16) -> str:
    """Render a numeric series as a compact Unicode sparkline (`▁▂▃▄▅▆▇█`)."""
    if not values:
        return "-"
    if len(values) > width and width > 0:
        # Downsample evenly into `width` buckets using bucket mean
        step = len(values) / width
        sampled = []
        for i in range(width):
            lo = int(i * step)
            hi = max(lo + 1, int((i + 1) * step))
            sampled.append(sum(values[lo:hi]) / len(values[lo:hi]))
        vals = sampled
    else:
        vals = [float(v) for v in values]

    lo_v = min(vals)
    hi_v = max(vals)
    if hi_v <= 0:
        return SPARK_BLOCKS[0] * len(vals)
    span = hi_v - lo_v
    if span == 0:
        mid = SPARK_BLOCKS[len(SPARK_BLOCKS) // 2]
        return mid * len(vals)

    chars: list[str] = []
    max_idx = len(SPARK_BLOCKS) - 1
    for v in vals:
        idx = int(round(((v - lo_v) / span) * max_idx))
        idx = max(0, min(max_idx, idx))
        chars.append(SPARK_BLOCKS[idx])
    return "".join(chars)


def analyze_timeseries(
    keyword: str,
    points: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute summary metrics, momentum %, direction, and composite trend_score."""
    vals = [float(p.get("value", 0) or 0) for p in points]
    dates = [str(p.get("date") or "") for p in points]
    if not vals or max(vals) <= 0:
        return {
            "keyword": keyword,
            "points_count": len(vals),
            "sparkline": "-" if not vals else SPARK_BLOCKS[0] * min(len(vals), 16),
            "latest_score": 0.0,
            "avg_score": 0.0,
            "peak_score": 0.0,
            "peak_date": "",
            "min_score": 0.0,
            "momentum_pct": 0.0,
            "direction": "NO_DATA",
            "trend_score": 0.0,
            "series": points,
        }

    avg_v = sum(vals) / len(vals)
    peak_v = max(vals)
    peak_idx = vals.index(peak_v)
    peak_date = dates[peak_idx] if peak_idx < len(dates) else ""
    latest_v = vals[-1]
    min_v = min(vals)

    # Compare recent 25% of timeline (at least 2 points) against prior 75% baseline
    recent_n = max(2, len(vals) // 4)
    if len(vals) <= 2:
        momentum_pct = ((vals[-1] - vals[0]) / max(vals[0], 1.0)) * 100.0 if len(vals) == 2 else 0.0
    else:
        recent_avg = sum(vals[-recent_n:]) / recent_n
        base_slice = vals[:-recent_n]
        base_avg = sum(base_slice) / len(base_slice)
        if base_avg < 1.0:
            momentum_pct = 100.0 if recent_avg >= 10.0 else (recent_avg * 10.0)
        else:
            momentum_pct = ((recent_avg - base_avg) / base_avg) * 100.0

    if momentum_pct >= 50.0 and latest_v >= 25.0:
        direction = "BREAKOUT"
    elif momentum_pct >= 15.0 and latest_v >= 10.0:
        direction = "RISING"
    elif momentum_pct <= -15.0:
        direction = "DECLINING"
    else:
        direction = "STABLE"

    # Composite 0-100 score: balances current level, sustained average, and positive momentum
    clamped_mom = max(-50.0, min(150.0, momentum_pct))
    mom_component = ((clamped_mom + 50.0) / 200.0) * 100.0  # maps [-50, +150] -> [0, 100]
    trend_score = round(0.40 * latest_v + 0.30 * avg_v + 0.30 * mom_component, 1)
    trend_score = max(0.0, min(100.0, trend_score))

    return {
        "keyword": keyword,
        "points_count": len(vals),
        "sparkline": render_sparkline(vals, width=16),
        "latest_score": round(latest_v, 1),
        "avg_score": round(avg_v, 1),
        "peak_score": round(peak_v, 1),
        "peak_date": peak_date,
        "min_score": round(min_v, 1),
        "momentum_pct": round(momentum_pct, 1),
        "direction": direction,
        "trend_score": trend_score,
        "series": points,
    }


def apply_anchor_normalization(
    records: list[dict[str, Any]],
    batch_anchor_avgs: dict[str, float],
    anchor_keyword: str,
) -> None:
    """Scale each keyword's avg_score relative to the shared anchor so cross-batch volume is comparable."""
    if not records:
        return
    raw_ratios: dict[str, float] = {}
    for rec in records:
        kw = rec["keyword"]
        if kw.lower() == anchor_keyword.lower():
            raw_ratios[kw] = 1.0
            continue
        anc_avg = batch_anchor_avgs.get(kw, 0.0)
        if anc_avg > 0.0:
            raw_ratios[kw] = rec["avg_score"] / anc_avg
        else:
            raw_ratios[kw] = rec["avg_score"] / 50.0

    max_ratio = max(raw_ratios.values()) if raw_ratios else 0.0
    for rec in records:
        kw = rec["keyword"]
        ratio = raw_ratios.get(kw, 0.0)
        rec["anchor_ratio"] = round(ratio, 3)
        rec["relative_volume_index"] = round((ratio / max_ratio) * 100.0, 1) if max_ratio > 0 else 0.0


# ---------------------------------------------------------------------------
# 3. Google Trends Zero-API-Key HTTP Client
# ---------------------------------------------------------------------------


def _parse_trends_json(text: str) -> dict[str, Any]:
    """Strip Google Trends XSSI prefix (`)]}',` or `)]}'`) and parse JSON."""
    cleaned = text.lstrip()
    if cleaned.startswith(")]}'"):
        cleaned = cleaned[4:]
        if cleaned.startswith(","):
            cleaned = cleaned[1:]
    return json.loads(cleaned.strip())


class GoogleTrendsClient:
    """Polite zero-API-key client for Google Trends `explore`, `multiline`, and `relatedsearches`."""

    def __init__(
        self,
        *,
        hl: str = "en-US",
        tz: int = -420,
        delay_sec: float = 1.2,
        max_retries: int = 3,
        timeout: float = 20.0,
    ) -> None:
        self.hl = hl
        self.tz = tz
        self.delay_sec = max(0.0, delay_sec)
        self.max_retries = max(1, max_retries)
        self._headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": f"{hl},en;q=0.9",
            "Referer": "https://trends.google.com/trends/explore",
        }
        self._client = httpx.Client(headers=self._headers, follow_redirects=True, timeout=timeout)
        self._warmed = False

    def __enter__(self) -> "GoogleTrendsClient":
        self.warmup()
        return self

    def __exit__(self, *exc: Any) -> None:
        self._client.close()

    def warmup(self, geo: str = "US") -> None:
        if self._warmed:
            return
        try:
            self._client.get(f"{TRENDS_BASE_URL}/?geo={geo or 'US'}")
            self._warmed = True
        except Exception:
            pass

    def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            if attempt > 0:
                backoff = (self.delay_sec or 1.0) * (2 ** attempt) + random.uniform(0.3, 1.0)
                time.sleep(backoff)
            try:
                resp = self._client.get(url, params=params)
                if resp.status_code == 429:
                    last_err = RuntimeError(f"HTTP 429 rate-limited by Google Trends on {url}")
                    # Refresh cookies on 429
                    self._warmed = False
                    self.warmup()
                    continue
                resp.raise_for_status()
                return _parse_trends_json(resp.text)
            except Exception as exc:
                last_err = exc
        raise RuntimeError(f"Google Trends request failed after {self.max_retries} attempts: {last_err}")

    def explore(
        self,
        keywords: list[str],
        *,
        geo: str = "",
        time_period: str = "today 12-m",
        category: int = 0,
        gprop: str = "youtube",
    ) -> list[dict[str, Any]]:
        if not keywords or len(keywords) > 5:
            raise ValueError("Google Trends explore accepts 1 to 5 keywords per batch.")
        self.warmup(geo or "US")
        req_payload = {
            "comparisonItem": [
                {"keyword": kw, "geo": geo, "time": time_period}
                for kw in keywords
            ],
            "category": category,
            "property": gprop,
        }
        params = {
            "hl": self.hl,
            "tz": str(self.tz),
            "req": json.dumps(req_payload, separators=(",", ":")),
        }
        data = self._get_json(TRENDS_EXPLORE_URL, params)
        return list(data.get("widgets") or [])

    def fetch_multiline_batch(
        self,
        keywords: list[str],
        *,
        geo: str = "",
        time_period: str = "today 12-m",
        category: int = 0,
        gprop: str = "youtube",
        include_related: bool = False,
    ) -> dict[str, Any]:
        widgets = self.explore(
            keywords,
            geo=geo,
            time_period=time_period,
            category=category,
            gprop=gprop,
        )
        ts_widget = next((w for w in widgets if w.get("id") == "TIMESERIES"), None)
        series_map: dict[str, list[dict[str, Any]]] = {kw: [] for kw in keywords}

        if ts_widget and ts_widget.get("token"):
            params = {
                "hl": self.hl,
                "tz": str(self.tz),
                "req": json.dumps(ts_widget["request"], separators=(",", ":")),
                "token": ts_widget["token"],
            }
            ts_data = self._get_json(TRENDS_MULTILINE_URL, params)
            timeline = (ts_data.get("default") or {}).get("timelineData") or []
            for row in timeline:
                date_label = str(row.get("formattedAxisTime") or row.get("formattedTime") or row.get("time") or "")
                vals = row.get("value") or []
                for idx, kw in enumerate(keywords):
                    v = float(vals[idx]) if idx < len(vals) else 0.0
                    series_map[kw].append({"date": date_label, "value": v})

        related_map: dict[str, dict[str, list[dict[str, Any]]]] = {}
        if include_related and len(keywords) == 1:
            rel_widget = next((w for w in widgets if w.get("id") == "RELATED_QUERIES"), None)
            if rel_widget and rel_widget.get("token"):
                r_params = {
                    "hl": self.hl,
                    "tz": str(self.tz),
                    "req": json.dumps(rel_widget["request"], separators=(",", ":")),
                    "token": rel_widget["token"],
                }
                try:
                    r_data = self._get_json(TRENDS_RELATED_URL, r_params)
                    ranked_lists = (r_data.get("default") or {}).get("rankedList") or []
                    top_q: list[dict[str, Any]] = []
                    rising_q: list[dict[str, Any]] = []
                    if len(ranked_lists) >= 1:
                        for item in (ranked_lists[0].get("rankedKeyword") or [])[:10]:
                            top_q.append({
                                "query": str(item.get("query") or ""),
                                "value": item.get("value"),
                            })
                    if len(ranked_lists) >= 2:
                        for item in (ranked_lists[1].get("rankedKeyword") or [])[:10]:
                            rising_q.append({
                                "query": str(item.get("query") or ""),
                                "value": item.get("formattedValue") or item.get("value"),
                            })
                    related_map[keywords[0]] = {"top": top_q, "rising": rising_q}
                except Exception:
                    related_map[keywords[0]] = {"top": [], "rising": []}

        if self.delay_sec > 0:
            time.sleep(self.delay_sec + random.uniform(0.0, 0.35))

        return {"series": series_map, "related": related_map}


# ---------------------------------------------------------------------------
# 4. Optional YouTube SERP Demand Proxy (Volume Data) & Hashtags Enrichment
# ---------------------------------------------------------------------------


def fetch_youtube_serp_volume_and_hashtags(
    keyword: str,
    *,
    sample_n: int = 5,
    fetch_hashtags: bool = True,
) -> dict[str, Any]:
    """Zero-API-key YouTube SERP probe for demand proxy (median views/day) & recurring #hashtags."""
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": not fetch_hashtags,
        "ignoreerrors": True,
    }
    views: list[int] = []
    vpd_list: list[float] = []
    hashtag_counts: collections.Counter[str] = collections.Counter()
    now_date = dt.date.today()

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(f"ytsearch{sample_n}:{keyword}", download=False)
            entries = [e for e in (info.get("entries") or []) if isinstance(e, dict)]
            for e in entries:
                vc = int(e.get("view_count") or 0)
                if vc > 0:
                    views.append(vc)
                up = str(e.get("upload_date") or "")
                if len(up) == 8 and up.isdigit() and vc > 0:
                    try:
                        d = dt.date(int(up[:4]), int(up[4:6]), int(up[6:8]))
                        age_days = max(1, (now_date - d).days)
                        vpd_list.append(vc / age_days)
                    except ValueError:
                        pass
                if fetch_hashtags:
                    blob = f"{e.get('title') or ''}\n{e.get('description') or ''}"
                    for tag in _HASHTAG_EXTRACT_RE.findall(blob):
                        clean_tag = tag.strip().lower()
                        if 2 <= len(clean_tag) <= 40:
                            hashtag_counts[f"#{clean_tag}"] += 1
    except Exception as exc:
        return {
            "sample_count": 0,
            "median_views": 0,
            "median_views_per_day": 0.0,
            "hashtags": [],
            "error": str(exc),
        }

    return {
        "sample_count": len(views),
        "median_views": int(statistics.median(views)) if views else 0,
        "median_views_per_day": round(statistics.median(vpd_list), 1) if vpd_list else 0.0,
        "hashtags": [h for h, _ in hashtag_counts.most_common(8)],
    }


# ---------------------------------------------------------------------------
# 5. Unified Bulk Trends Scan Orchestrator
# ---------------------------------------------------------------------------


def run_bulk_trends_scan(
    keywords: list[str],
    *,
    country: str = "",
    time_period: str = "12m",
    category: str | int = 0,
    prop: str = "youtube",
    hl: str = "en-US",
    anchor_keyword: str = "",
    delay_sec: float = 1.2,
    with_related: bool = False,
    with_volume: bool = False,
    with_hashtags: bool = False,
    enrich_top_n: int = 5,
    min_avg: float = 0.0,
    direction_filter: str = "",
    sort_by: str = "trend_score",
    client: GoogleTrendsClient | None = None,
) -> dict[str, Any]:
    """Scan a list of keywords on Google/YouTube Trends with cross-batch anchor normalization."""
    clean_kws = _dedupe_keywords(keywords)
    if not clean_kws:
        raise ValueError("No keywords provided for trends scan.")

    geo = normalize_country(country)
    tf = normalize_time_period(time_period)
    cat_id = normalize_category(category)
    gprop = normalize_property(prop)

    # Choose shared anchor for cross-batch relative volume comparison when > 5 keywords
    use_anchor = len(clean_kws) > 5 or bool(anchor_keyword)
    anchor = anchor_keyword.strip() or clean_kws[0]

    non_anchor = [k for k in clean_kws if k.lower() != anchor.lower()]
    batches: list[list[str]] = []
    if use_anchor and non_anchor:
        # 4 target keywords + 1 shared anchor per Google Trends request
        for i in range(0, len(non_anchor), 4):
            batches.append([anchor] + non_anchor[i : i + 4])
    else:
        for i in range(0, len(clean_kws), 5):
            batches.append(clean_kws[i : i + 5])

    records_by_kw: dict[str, dict[str, Any]] = {}
    batch_anchor_avgs: dict[str, float] = {}
    errors: list[dict[str, str]] = []

    def _run_with_client(c: GoogleTrendsClient) -> None:
        for b_idx, batch in enumerate(batches, 1):
            try:
                res = c.fetch_multiline_batch(
                    batch,
                    geo=geo,
                    time_period=tf,
                    category=cat_id,
                    gprop=gprop,
                    include_related=False,
                )
                smap = res["series"]
                anc_series = smap.get(anchor, []) if use_anchor else []
                anc_vals = [float(p.get("value", 0) or 0) for p in anc_series]
                anc_avg = (sum(anc_vals) / len(anc_vals)) if anc_vals else 0.0

                for kw in batch:
                    if kw in records_by_kw and kw.lower() == anchor.lower():
                        continue
                    rec = analyze_timeseries(kw, smap.get(kw, []))
                    records_by_kw[kw] = rec
                    if use_anchor:
                        batch_anchor_avgs[kw] = anc_avg
            except Exception as exc:
                errors.append({"batch": str(b_idx), "keywords": ", ".join(batch), "error": str(exc)})

    if client is not None:
        _run_with_client(client)
    else:
        with GoogleTrendsClient(hl=hl, delay_sec=delay_sec) as auto_client:
            _run_with_client(auto_client)

    records = list(records_by_kw.values())
    if use_anchor:
        apply_anchor_normalization(records, batch_anchor_avgs, anchor)
    else:
        max_avg = max((r["avg_score"] for r in records), default=0.0)
        for r in records:
            r["anchor_ratio"] = 1.0
            r["relative_volume_index"] = round((r["avg_score"] / max_avg) * 100.0, 1) if max_avg > 0 else 0.0

    # Apply filters
    if min_avg > 0:
        records = [r for r in records if r["avg_score"] >= min_avg]
    if direction_filter:
        wanted = {d.strip().upper() for d in direction_filter.split(",") if d.strip()}
        records = [r for r in records if r["direction"] in wanted]

    # Sort
    sort_key_map = {
        "trend_score": lambda r: (r["trend_score"], r["momentum_pct"], r["avg_score"]),
        "momentum": lambda r: (r["momentum_pct"], r["latest_score"]),
        "avg": lambda r: (r["avg_score"], r["latest_score"]),
        "latest": lambda r: (r["latest_score"], r["momentum_pct"]),
        "relative_volume": lambda r: (r.get("relative_volume_index", 0.0), r["trend_score"]),
    }
    key_fn = sort_key_map.get(sort_by, sort_key_map["trend_score"])
    records.sort(key=key_fn, reverse=True)

    # Optional Related Queries enrichment (top N)
    related_queries: dict[str, dict[str, list[dict[str, Any]]]] = {}
    if with_related and records:
        top_kws = [r["keyword"] for r in records[:enrich_top_n]]
        if client is not None:
            for kw in top_kws:
                try:
                    res = client.fetch_multiline_batch(
                        [kw], geo=geo, time_period=tf, category=cat_id, gprop=gprop, include_related=True
                    )
                    related_queries.update(res.get("related") or {})
                except Exception as exc:
                    errors.append({"batch": f"related:{kw}", "keywords": kw, "error": str(exc)})
        else:
            with GoogleTrendsClient(hl=hl, delay_sec=delay_sec) as rc:
                for kw in top_kws:
                    try:
                        res = rc.fetch_multiline_batch(
                            [kw], geo=geo, time_period=tf, category=cat_id, gprop=gprop, include_related=True
                        )
                        related_queries.update(res.get("related") or {})
                    except Exception as exc:
                        errors.append({"batch": f"related:{kw}", "keywords": kw, "error": str(exc)})

    # Optional YouTube SERP Volume Proxy & Hashtags enrichment (top N)
    global_hashtags: collections.Counter[str] = collections.Counter()
    if (with_volume or with_hashtags) and records:
        for rec in records[:enrich_top_n]:
            serp = fetch_youtube_serp_volume_and_hashtags(
                rec["keyword"],
                sample_n=5,
                fetch_hashtags=with_hashtags,
            )
            if with_volume:
                rec["yt_median_views"] = serp["median_views"]
                rec["yt_median_views_per_day"] = serp["median_views_per_day"]
            if with_hashtags:
                rec["hashtags"] = serp["hashtags"]
                for h in serp["hashtags"]:
                    global_hashtags[h] += 1

    direction_counts = dict(collections.Counter(r["direction"] for r in records))
    return {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "filters": {
            "country": geo or "WORLDWIDE",
            "time_period": tf,
            "category": cat_id,
            "property": gprop or "web",
            "anchor_keyword": anchor if use_anchor else "",
            "batches_queried": len(batches),
        },
        "summary": {
            "input_keywords": len(clean_kws),
            "returned_keywords": len(records),
            "direction_counts": direction_counts,
            "errors_count": len(errors),
        },
        "results": records,
        "related_queries": related_queries,
        "top_hashtags": [h for h, _ in global_hashtags.most_common(20)],
        "errors": errors,
    }


# ---------------------------------------------------------------------------
# 6. Exports (JSON, Markdown, CSV) & Rich Console Output
# ---------------------------------------------------------------------------


def render_trends_markdown(report: dict[str, Any]) -> str:
    flt = report.get("filters") or {}
    summ = report.get("summary") or {}
    results = report.get("results") or []
    lines = [
        "# YouTube & Google Trends Bulk Intelligence Report",
        "",
        f"- **Generated:** `{report.get('generated_at', '')}`",
        f"- **Filters:** Country=`{flt.get('country')}` | Time=`{flt.get('time_period')}` | "
        f"Category=`{flt.get('category')}` | Property=`{flt.get('property')}`",
        f"- **Keywords:** `{summ.get('returned_keywords', 0)}/{summ.get('input_keywords', 0)}` "
        f"| Anchor=`{flt.get('anchor_keyword') or 'none'}` | Directions=`{summ.get('direction_counts', {})}`",
        "",
        "## 1. Trends Ranking Table",
        "",
        "| # | Keyword | Chart | Dir | Trend Score | Rel Vol | Latest | Avg | Peak (Date) | Momentum |",
        "|---:|---|---|---|---:|---:|---:|---:|---|---:|",
    ]
    for idx, r in enumerate(results, 1):
        mom = f"{r['momentum_pct']:+.1f}%"
        peak_str = f"{r['peak_score']:.0f} ({r['peak_date']})" if r.get("peak_date") else f"{r['peak_score']:.0f}"
        lines.append(
            f"| {idx} | {r['keyword']} | `{r['sparkline']}` | **{r['direction']}** | "
            f"{r['trend_score']:.1f} | {r.get('relative_volume_index', 0):.1f} | "
            f"{r['latest_score']:.0f} | {r['avg_score']:.1f} | {peak_str} | {mom} |"
        )

    if any("yt_median_views" in r for r in results):
        lines.extend([
            "",
            "## 2. YouTube SERP Demand Proxy (Volume Data)",
            "",
            "| Keyword | Median Views | Median Views/Day | Top Hashtags |",
            "|---|---:|---:|---|",
        ])
        for r in results:
            if "yt_median_views" in r:
                ht = " ".join(r.get("hashtags") or [])
                lines.append(
                    f"| {r['keyword']} | {int(r.get('yt_median_views') or 0):,} | "
                    f"{float(r.get('yt_median_views_per_day') or 0):,.1f} | {ht} |"
                )

    rel = report.get("related_queries") or {}
    if rel:
        lines.extend(["", "## 3. Related Rising & Top Queries", ""])
        for kw, bundle in rel.items():
            lines.append(f"### `{kw}`")
            rising = ", ".join(f"`{q['query']}` ({q['value']})" for q in (bundle.get("rising") or [])[:8])
            top = ", ".join(f"`{q['query']}` ({q['value']})" for q in (bundle.get("top") or [])[:8])
            if rising:
                lines.append(f"- **Rising:** {rising}")
            if top:
                lines.append(f"- **Top:** {top}")
            lines.append("")

    if report.get("top_hashtags"):
        lines.extend([
            "",
            "## 4. Recurring Hashtags",
            "",
            " ".join(report["top_hashtags"]),
            "",
        ])

    if report.get("errors"):
        lines.extend(["", "## Warnings / Errors", ""])
        for err in report["errors"]:
            lines.append(f"- Batch `{err.get('batch')}` ({err.get('keywords')}): {err.get('error')}")

    return "\n".join(lines) + "\n"


def write_trends_outputs(report: dict[str, Any], out_dir: Path) -> tuple[Path, Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "trends_report.json"
    md_path = out_dir / "trends_report.md"
    csv_path = out_dir / "trends_report.csv"

    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_trends_markdown(report), encoding="utf-8")

    flt = report.get("filters") or {}
    fieldnames = [
        "rank",
        "keyword",
        "country",
        "time_period",
        "category",
        "property",
        "sparkline",
        "direction",
        "trend_score",
        "relative_volume_index",
        "latest_score",
        "avg_score",
        "peak_score",
        "peak_date",
        "momentum_pct",
        "yt_median_views",
        "yt_median_views_per_day",
        "hashtags",
    ]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for idx, r in enumerate(report.get("results") or [], 1):
            writer.writerow({
                "rank": idx,
                "keyword": r["keyword"],
                "country": flt.get("country", ""),
                "time_period": flt.get("time_period", ""),
                "category": flt.get("category", 0),
                "property": flt.get("property", "youtube"),
                "sparkline": r["sparkline"],
                "direction": r["direction"],
                "trend_score": r["trend_score"],
                "relative_volume_index": r.get("relative_volume_index", 0.0),
                "latest_score": r["latest_score"],
                "avg_score": r["avg_score"],
                "peak_score": r["peak_score"],
                "peak_date": r.get("peak_date", ""),
                "momentum_pct": r["momentum_pct"],
                "yt_median_views": r.get("yt_median_views", ""),
                "yt_median_views_per_day": r.get("yt_median_views_per_day", ""),
                "hashtags": " ".join(r.get("hashtags") or []),
            })
    return json_path, md_path, csv_path


def _print_trends_console(report: dict[str, Any], md_path: Path, csv_path: Path, json_path: Path) -> None:
    flt = report.get("filters") or {}
    summ = report.get("summary") or {}
    console.print(
        Panel.fit(
            f"[bold cyan]Country:[/bold cyan] {flt.get('country')} | "
            f"[bold]Period:[/bold] {flt.get('time_period')} | "
            f"[bold]Category:[/bold] {flt.get('category')} | "
            f"[bold]Property:[/bold] {flt.get('property')}\n"
            f"[bold]Scanned:[/bold] {summ.get('returned_keywords')}/{summ.get('input_keywords')} keywords "
            f"({flt.get('batches_queried')} batches) | Directions: {summ.get('direction_counts')}",
            title="YouTube & Google Trends Intelligence",
        )
    )
    tbl = Table(title="Bulk Trends Ranking")
    tbl.add_column("#", justify="right")
    tbl.add_column("Keyword")
    tbl.add_column("Chart")
    tbl.add_column("Dir", justify="center")
    tbl.add_column("Score", justify="right")
    tbl.add_column("RelVol", justify="right")
    tbl.add_column("Avg", justify="right")
    tbl.add_column("Mom%", justify="right")
    for idx, r in enumerate((report.get("results") or [])[:30], 1):
        tbl.add_row(
            str(idx),
            r["keyword"][:36],
            r["sparkline"],
            r["direction"],
            f"{r['trend_score']:.1f}",
            f"{r.get('relative_volume_index', 0):.1f}",
            f"{r['avg_score']:.1f}",
            f"{r['momentum_pct']:+.1f}%",
        )
    console.print(tbl)
    console.print(f"[cyan]Exports:[/cyan] {md_path} | {csv_path} | {json_path}")


# ---------------------------------------------------------------------------
# 7. CLI Entrypoint
# ---------------------------------------------------------------------------


def _default_out_dir(channel_id: str, seed_label: str) -> Path:
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    base = (REPO_ROOT / "runs" / channel_id / "_trends") if channel_id else (REPO_ROOT / "runs" / "_trends")
    return base / f"{stamp}_{slugify(seed_label or 'trends', max_len=40)}"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="YouTube & Google Trends Bulk Scanner (Country / Time Period / Category / Property + Volume & Hashtags)"
    )
    p.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json (auto-resolves country & lang)")
    p.add_argument("--keywords", nargs="*", default=[], help="List of keywords to scan")
    p.add_argument("--keywords-file", default="", help="Path to .txt (1 keyword/line) or .csv file")
    p.add_argument("--seed", default="", help="Seed keyword to auto-expand via YouTube Autocomplete")
    p.add_argument("--expand-az", action="store_true", help="Expand --seed with a-z suffixes (Tube Atlas style)")
    p.add_argument("--expand-digits", action="store_true", help="Expand --seed with 0-9 suffixes")
    p.add_argument("--max-keywords", type=int, default=40, help="Max keywords when expanding --seed (default: 40)")

    p.add_argument("--country", "--geo", dest="country", default="", help="WORLDWIDE or ISO-2 country code (VN, US, JP, PL, ID)")
    p.add_argument("--time-period", default="12m", help="24h, 7d, 30d, 90d, 12m, 5y, all, or raw Google Trends timeframe")
    p.add_argument("--category", default="0", help="Category ID (0=All) or alias (business, finance, health, science, tech, news...)")
    p.add_argument("--property", dest="prop", default="youtube", help="youtube (default), web, news, images, shopping")
    p.add_argument("--anchor", default="", help="Optional anchor keyword for cross-batch relative volume normalization")

    p.add_argument("--with-related", action="store_true", help="Fetch Google Trends Related Rising & Top queries for top results")
    p.add_argument("--with-volume", action="store_true", help="Probe YouTube SERP demand proxy (median views & views/day)")
    p.add_argument("--with-hashtags", action="store_true", help="Extract recurring #hashtags from top YouTube results")
    p.add_argument("--enrich-top", type=int, default=5, help="How many top keywords to enrich with related/volume/hashtags")

    p.add_argument("--min-avg", type=float, default=0.0, help="Filter out keywords with avg_score below threshold")
    p.add_argument("--direction", default="", help="Filter by direction(s), comma-separated (e.g. BREAKOUT,RISING)")
    p.add_argument("--sort-by", default="trend_score", choices=["trend_score", "momentum", "avg", "latest", "relative_volume"])
    p.add_argument("--delay", type=float, default=1.2, help="Polite delay in seconds between Google Trends batches")
    p.add_argument("--out-dir", default="", help="Output directory for JSON/MD/CSV reports")
    p.add_argument("--json", action="store_true", help="Print JSON report to stdout")
    return p


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)

    loc = resolve_locale_profile(channel_id=args.channel, geo=args.country if args.country.upper() not in {"WORLDWIDE", "GLOBAL", "WW"} else "")
    country = args.country if args.country else (loc["gl"] if args.channel else "WORLDWIDE")
    hl = f"{loc['hl']}-{loc['gl']}" if loc.get("hl") and loc.get("gl") else "en-US"

    kw_pool: list[str] = list(args.keywords or [])
    if args.keywords_file:
        kw_pool.extend(load_keywords_from_file(Path(args.keywords_file)))
    if args.seed:
        kw_pool.extend(
            expand_seed_keywords_az(
                args.seed,
                lang=loc["lang"],
                geo="" if country.upper() in {"WORLDWIDE", "GLOBAL", "WW"} else country,
                include_az=args.expand_az,
                include_digits=args.expand_digits,
                max_keywords=args.max_keywords,
            )
        )
    kw_pool = _dedupe_keywords(kw_pool)
    if not kw_pool:
        parser.error("Provide at least one keyword via --keywords, --keywords-file, or --seed.")

    report = run_bulk_trends_scan(
        kw_pool,
        country=country,
        time_period=args.time_period,
        category=args.category,
        prop=args.prop,
        hl=hl,
        anchor_keyword=args.anchor,
        delay_sec=args.delay,
        with_related=args.with_related,
        with_volume=args.with_volume,
        with_hashtags=args.with_hashtags,
        enrich_top_n=args.enrich_top,
        min_avg=args.min_avg,
        direction_filter=args.direction,
        sort_by=args.sort_by,
    )

    seed_label = args.seed or kw_pool[0]
    out_dir = Path(args.out_dir) if args.out_dir else _default_out_dir(args.channel, seed_label)
    json_path, md_path, csv_path = write_trends_outputs(report, out_dir)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_trends_console(report, md_path, csv_path, json_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
