#!/usr/bin/env python3
"""
Dark-Mode Documentary Schema & Visual Cue Sheet Parser (`doc_schema.py`)
for "Góc Nhìn Của Vũ" (`@GocNhinCuaVu`) and multi-format documentary production.

Supports BOTH:
  1. Structured JSON storyboards (`scenes.json`, `examples/demo_psmh_style.json`, `script_plan.json`)
  2. Markdown scripts (`.md`) containing a `## Visual Cue Sheet` section (JSON fenced block,
     Markdown table, or `### Scene ...` cue blocks with narration + visual specs).

4 Alternating Visual Layers (+ minimalist `title_card` act dividers):
  - `chart` : line, bar, horizontal_bar, donut, ranking
  - `map`   : dark vector world map with smooth pan/zoom, highlight_regions, routes, pins
  - `flow`  : dark-mode mechanism/money-flow diagram with dashed animated edges,
              green/red compare_boxes, and timed punchline_text
  - `broll` / `photo`: archival video or still photo with `file_path`, `credit`,
              `safe_crop_zoom` (default 1.08), optional `crop_margins`, and Ken Burns motion.

Flexible Output Aspect Ratio:
  - `16:9` -> 1920x1080 @ 30fps (`long_16x9`, YouTube / Facebook)
  - `9:16` -> 1080x1920 @ 30fps (`short_9x16`, Shorts / Reels / TikTok)
"""

from __future__ import annotations

import copy
import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Unified Dark-Mode Documentary Design Tokens (Góc Nhìn Của Vũ — #0D1117 Spec)
DARK_DOC_TOKENS: dict[str, str] = {
    "bg_primary": "#0D1117",
    "bg_secondary": "#161B22",
    "bg_card": "#161B22",
    "grid_line": "#161B22",
    "border_subtle": "#30363D",
    "text_primary": "#F0F6FC",
    "text_secondary": "#8B949E",
    "accent_blue": "#38BDF8",
    "accent_red": "#EF4444",
    "accent_green": "#10B981",
    "accent_amber": "#F59E0B",
}

ASPECT_PRESETS: dict[str, dict[str, Any]] = {
    "16:9": {
        "aspect_ratio": "16:9",
        "video_format": "long_16x9",
        "width": 1920,
        "height": 1080,
        "fps": 30,
    },
    "9:16": {
        "aspect_ratio": "9:16",
        "video_format": "short_9x16",
        "width": 1080,
        "height": 1920,
        "fps": 30,
    },
}

VALID_LAYER_TYPES = {
    "chart",
    "map",
    "flow",
    "broll",
    "photo",
    "title_card",
    "placeholder",
    "overlay_card",
    "split_screen",
    "dossier_card",
    "vhs_archive",
    "chart_diverge",
    "press_highlight",
    "mechanism_flow",
    "ratio_grid",
    "geo_map",
    "archival_clean",
}
VALID_CHART_TYPES = {"line", "bar", "horizontal_bar", "donut", "ranking"}

MODULE_TO_LAYER_MAP: dict[str, str] = {
    "mod_chart_diverge": "chart_diverge",
    "chart_diverge": "chart_diverge",
    "mod_press_highlight": "press_highlight",
    "press_highlight": "press_highlight",
    "mod_mechanism_flow": "mechanism_flow",
    "mechanism_flow": "mechanism_flow",
    "mod_ratio_grid": "ratio_grid",
    "ratio_grid": "ratio_grid",
    "mod_dossier_card": "dossier_card",
    "dossier_card": "dossier_card",
    "mod_geo_map": "map",
    "geo_map": "map",
    "mod_archival_clean": "archival_clean",
    "archival_clean": "archival_clean",
}

# Bilingual country/region aliases -> ISO-3 codes (matching world_110m.geojson)
REGION_ALIASES: dict[str, str] = {
    "vietnam": "VNM",
    "việt nam": "VNM",
    "viet nam": "VNM",
    "vn": "VNM",
    "vnm": "VNM",
    "china": "CHN",
    "trung quốc": "CHN",
    "trung quoc": "CHN",
    "cn": "CHN",
    "chn": "CHN",
    "usa": "USA",
    "us": "USA",
    "united states": "USA",
    "hoa kỳ": "USA",
    "hoa ky": "USA",
    "mỹ": "USA",
    "my": "USA",
    "south korea": "KOR",
    "korea": "KOR",
    "hàn quốc": "KOR",
    "han quoc": "KOR",
    "kr": "KOR",
    "kor": "KOR",
    "japan": "JPN",
    "nhật bản": "JPN",
    "nhat ban": "JPN",
    "jp": "JPN",
    "jpn": "JPN",
    "thailand": "THA",
    "thái lan": "THA",
    "thai lan": "THA",
    "tha": "THA",
    "indonesia": "IDN",
    "idn": "IDN",
    "malaysia": "MYS",
    "mys": "MYS",
    "philippines": "PHL",
    "phl": "PHL",
    "singapore": "SGP",
    "sgp": "SGP",
    "india": "IND",
    "ấn độ": "IND",
    "an do": "IND",
    "ind": "IND",
    "germany": "DEU",
    "đức": "DEU",
    "duc": "DEU",
    "deu": "DEU",
    "france": "FRA",
    "pháp": "FRA",
    "phap": "FRA",
    "fra": "FRA",
    "uk": "GBR",
    "anh": "GBR",
    "england": "GBR",
    "united kingdom": "GBR",
    "gbr": "GBR",
    "russia": "RUS",
    "nga": "RUS",
    "rus": "RUS",
    "taiwan": "TWN",
    "đài loan": "TWN",
    "dai loan": "TWN",
    "twn": "TWN",
    "australia": "AUS",
    "úc": "AUS",
    "uc": "AUS",
    "aus": "AUS",
    "mexico": "MEX",
    "mex": "MEX",
    "canada": "CAN",
    "can": "CAN",
    "cambodia": "KHM",
    "campuchia": "KHM",
    "khm": "KHM",
    "laos": "LAO",
    "lào": "LAO",
    "lao": "LAO",
    "myanmar": "MMR",
    "mmr": "MMR",
    "ý": "ITA",
    "italy": "ITA",
    "ita": "ITA",
    "thụy điển": "SWE",
    "thuy dien": "SWE",
    "sweden": "SWE",
    "swe": "SWE",
    "séc": "CZE",
    "sec": "CZE",
    "czech": "CZE",
    "cze": "CZE",
}

# Built-in city/hub coordinates [lon, lat] for convenient map pin/route specs
KNOWN_LOCATIONS: dict[str, tuple[float, float]] = {
    "hà nội": (105.854, 21.028),
    "ha noi": (105.854, 21.028),
    "hanoi": (105.854, 21.028),
    "mê linh": (105.720, 21.178),
    "hà nội (mê linh)": (105.720, 21.178),
    "thái nguyên": (105.848, 21.594),
    "thanh hóa": (105.776, 19.807),
    "cát hải": (106.900, 20.822),
    "cát hải (hải phòng)": (106.900, 20.822),
    "hưng yên": (106.051, 20.646),
    "kcn hưng phú": (106.120, 20.585),
    "bắc ninh": (106.076, 21.186),
    "bắc giang": (106.197, 21.273),
    "vĩnh phúc": (105.605, 21.308),
    "hà nam": (105.923, 20.541),
    "quảng ninh": (107.073, 20.950),
    "bình dương": (106.652, 10.980),
    "đồng nai": (106.822, 10.945),
    "bà rịa - vũng tàu": (107.084, 10.346),
    "long an": (106.413, 10.536),
    "cần thơ": (105.785, 10.045),
    "việt nam": (106.500, 16.000),
    "ý": (12.496, 41.903),
    "milan": (9.190, 45.464),
    "turin": (7.687, 45.070),
    "châu âu": (10.451, 51.166),
    "đức": (10.451, 51.166),
    "ấn độ": (78.963, 20.594),
    "indonesia": (113.921, -0.789),
    "tp.hcm": (106.701, 10.776),
    "tp hcm": (106.701, 10.776),
    "sài gòn": (106.701, 10.776),
    "ho chi minh": (106.701, 10.776),
    "hải phòng": (106.688, 20.845),
    "đà nẵng": (108.202, 16.054),
    "hoàng sa": (112.0, 16.5),
    "trường sa": (114.2, 10.0),
    "singapore": (103.820, 1.352),
    "bangkok": (100.502, 13.756),
    "manila": (120.984, 14.599),
    "jakarta": (106.845, -6.208),
    "kuala lumpur": (101.687, 3.139),
    "thâm quyến": (114.058, 22.543),
    "shenzhen": (114.058, 22.543),
    "thượng hải": (121.474, 31.230),
    "shanghai": (121.474, 31.230),
    "bắc kinh": (116.407, 39.904),
    "beijing": (116.407, 39.904),
    "hồng kông": (114.169, 22.319),
    "hong kong": (114.169, 22.319),
    "đài bắc": (121.565, 25.033),
    "taipei": (121.565, 25.033),
    "seoul": (126.978, 37.566),
    "tokyo": (139.692, 35.689),
    "mumbai": (72.878, 19.076),
    "new delhi": (77.209, 28.614),
    "dubai": (55.270, 25.204),
    "london": (-0.128, 51.507),
    "berlin": (13.405, 52.520),
    "paris": (2.352, 48.857),
    "new york": (-74.006, 40.713),
    "washington": (-77.037, 38.907),
    "los angeles": (-118.244, 34.052),
    "silicon valley": (-122.032, 37.387),
    "san francisco": (-122.419, 37.775),
}


def resolve_aspect_config(aspect_or_format: str | None) -> dict[str, Any]:
    raw = (aspect_or_format or "16:9").strip().lower()
    if raw in ("9:16", "short_9x16", "vertical", "shorts", "reels", "tiktok", "9x16"):
        return dict(ASPECT_PRESETS["9:16"])
    return dict(ASPECT_PRESETS["16:9"])


def normalize_region_code(region: str) -> str:
    key = (region or "").strip().lower()
    if key in REGION_ALIASES:
        return REGION_ALIASES[key]
    if len(key) == 3 and key.isalpha():
        return key.upper()
    return region.strip()


def resolve_coords(val: Any) -> list[float] | None:
    if isinstance(val, (list, tuple)) and len(val) >= 2:
        try:
            return [float(val[0]), float(val[1])]
        except (TypeError, ValueError):
            return None
    if isinstance(val, dict) and "lon" in val and "lat" in val:
        return [float(val["lon"]), float(val["lat"])]
    if isinstance(val, str):
        key = val.strip().lower()
        if key in KNOWN_LOCATIONS:
            lon, lat = KNOWN_LOCATIONS[key]
            return [lon, lat]
    return None


def _normalize_chart_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    ctype = str(spec.get("chart_type") or spec.get("kind") or "line").strip().lower()
    if ctype not in VALID_CHART_TYPES:
        ctype = "line"
    spec["chart_type"] = ctype
    spec["title"] = str(spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["x_labels"] = [str(x) for x in (spec.get("x_labels") or spec.get("labels") or [])]

    raw_series = spec.get("series") or []
    default_palette = [
        DARK_DOC_TOKENS["accent_blue"],
        DARK_DOC_TOKENS["accent_amber"],
        DARK_DOC_TOKENS["accent_green"],
        DARK_DOC_TOKENS["accent_red"],
    ]
    norm_series: list[dict[str, Any]] = []
    for idx, s in enumerate(raw_series):
        if isinstance(s, dict):
            vals = []
            for v in (s.get("values") or s.get("data") or []):
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    vals.append(0.0)
            norm_series.append(
                {
                    "name": str(s.get("name") or f"Chuỗi {idx + 1}"),
                    "values": vals,
                    "color": str(s.get("color") or default_palette[idx % len(default_palette)]),
                    "unit": str(s.get("unit") or spec.get("unit") or ""),
                    "display_values": [str(x) for x in (s.get("display_values") or [])],
                }
            )
    # Convenience support for donut / ranking items passed directly as `items`
    if not norm_series and isinstance(spec.get("items"), list):
        items = spec["items"]
        spec["x_labels"] = [str(it.get("label") or it.get("name") or "") for it in items]
        norm_series.append(
            {
                "name": str(spec.get("series_name") or "Giá trị"),
                "values": [float(it.get("value", 0.0)) for it in items],
                "color": DARK_DOC_TOKENS["accent_blue"],
                "colors": [
                    str(it.get("color") or default_palette[i % len(default_palette)])
                    for i, it in enumerate(items)
                ],
                "unit": str(spec.get("unit") or ""),
                "display_values": [str(it.get("display") or "") for it in items],
            }
        )
    spec["series"] = norm_series
    spec["highlight_point"] = spec.get("highlight_point")
    spec["callout_text"] = str(spec.get("callout_text") or "").strip()
    spec["source"] = str(spec.get("source") or "").strip()
    spec["unit"] = str(spec.get("unit") or (norm_series[0]["unit"] if norm_series else "")).strip()
    return spec


def _normalize_map_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["title"] = str(spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["source"] = str(spec.get("source") or "").strip()

    norm_regions: list[dict[str, Any]] = []
    for idx, reg in enumerate(spec.get("highlight_regions") or []):
        if isinstance(reg, str):
            norm_regions.append(
                {
                    "id": normalize_region_code(reg),
                    "label": reg.strip(),
                    "color": DARK_DOC_TOKENS["accent_blue"] if idx == 0 else DARK_DOC_TOKENS["accent_amber"],
                }
            )
        elif isinstance(reg, dict):
            raw_id = str(reg.get("id") or reg.get("code") or reg.get("name") or "").strip()
            norm_regions.append(
                {
                    "id": normalize_region_code(raw_id),
                    "label": str(reg.get("label") or reg.get("name") or raw_id).strip(),
                    "color": str(reg.get("color") or (DARK_DOC_TOKENS["accent_blue"] if idx == 0 else DARK_DOC_TOKENS["accent_amber"])),
                }
            )
    spec["highlight_regions"] = norm_regions

    norm_pins: list[dict[str, Any]] = []
    for p in spec.get("pins") or []:
        if not isinstance(p, dict):
            continue
        coords = resolve_coords(p.get("coords") or p.get("location") or p.get("name") or p.get("label"))
        if coords is None and "lon" in p and "lat" in p:
            coords = [float(p["lon"]), float(p["lat"])]
        if coords is None:
            continue
        norm_pins.append(
            {
                "coords": coords,
                "label": str(p.get("label") or p.get("name") or "").strip(),
                "sublabel": str(p.get("sublabel") or p.get("value") or "").strip(),
                "color": str(p.get("color") or DARK_DOC_TOKENS["accent_amber"]),
            }
        )
    spec["pins"] = norm_pins

    norm_routes: list[dict[str, Any]] = []
    for r in spec.get("routes") or []:
        if not isinstance(r, dict):
            continue
        src_c = resolve_coords(r.get("from"))
        dst_c = resolve_coords(r.get("to"))
        if src_c is None or dst_c is None:
            continue
        norm_routes.append(
            {
                "from": src_c,
                "to": dst_c,
                "label": str(r.get("label") or "").strip(),
                "color": str(r.get("color") or DARK_DOC_TOKENS["accent_blue"]),
                "dashed": bool(r.get("dashed", False)),
            }
        )
    spec["routes"] = norm_routes

    # Auto-derive camera_start & camera_end when omitted
    if not spec.get("camera_start") or not spec.get("camera_end"):
        pts: list[list[float]] = [p["coords"] for p in norm_pins]
        for r in norm_routes:
            pts.append(r["from"])
            pts.append(r["to"])
        if pts:
            avg_lon = sum(pt[0] for pt in pts) / len(pts)
            avg_lat = sum(pt[1] for pt in pts) / len(pts)
            span_lon = max(pt[0] for pt in pts) - min(pt[0] for pt in pts)
            span_lat = max(pt[1] for pt in pts) - min(pt[1] for pt in pts)
            span = max(span_lon, span_lat * 1.4, 8.0)
            target_zoom = max(1.4, min(6.2, 160.0 / span))
            spec.setdefault("camera_start", {"lon": round(avg_lon, 2), "lat": round(avg_lat, 2), "zoom": round(max(1.15, target_zoom * 0.72), 2)})
            spec.setdefault("camera_end", {"lon": round(avg_lon, 2), "lat": round(avg_lat, 2), "zoom": round(target_zoom, 2)})
        else:
            spec.setdefault("camera_start", {"lon": 108.5, "lat": 14.8, "zoom": 2.4})
            spec.setdefault("camera_end", {"lon": 108.5, "lat": 14.8, "zoom": 3.4})

    return spec


def _normalize_flow_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["title"] = str(spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["source"] = str(spec.get("source") or "").strip()
    spec["punchline_text"] = str(spec.get("punchline_text") or "").strip()

    norm_nodes: list[dict[str, Any]] = []
    for idx, nd in enumerate(spec.get("nodes") or []):
        if isinstance(nd, str):
            norm_nodes.append({"id": f"n{idx+1}", "label": nd, "sublabel": "", "value": "", "color": DARK_DOC_TOKENS["accent_blue"]})
        elif isinstance(nd, dict):
            norm_nodes.append(
                {
                    "id": str(nd.get("id") or f"n{idx+1}"),
                    "label": str(nd.get("label") or nd.get("title") or "").strip(),
                    "sublabel": str(nd.get("sublabel") or nd.get("detail") or "").strip(),
                    "value": str(nd.get("value") or nd.get("metric") or "").strip(),
                    "badge": str(nd.get("badge") or "").strip(),
                    "color": str(nd.get("color") or DARK_DOC_TOKENS["accent_blue"]),
                }
            )
    spec["nodes"] = norm_nodes

    norm_edges: list[dict[str, Any]] = []
    for ed in spec.get("edges") or []:
        if isinstance(ed, dict):
            norm_edges.append(
                {
                    "from": str(ed.get("from") or ""),
                    "to": str(ed.get("to") or ""),
                    "label": str(ed.get("label") or "").strip(),
                    "color": str(ed.get("color") or DARK_DOC_TOKENS["accent_amber"]),
                    "dashed": bool(ed.get("dashed", True)),
                }
            )
    spec["edges"] = norm_edges

    norm_boxes: list[dict[str, Any]] = []
    for idx, bx in enumerate(spec.get("compare_boxes") or []):
        if isinstance(bx, dict):
            tone = str(bx.get("tone") or bx.get("color") or ("green" if idx == 0 else "red")).strip().lower()
            norm_boxes.append(
                {
                    "title": str(bx.get("title") or bx.get("label") or "").strip(),
                    "value": str(bx.get("value") or bx.get("metric") or "").strip(),
                    "points": [str(pt) for pt in (bx.get("points") or bx.get("bullets") or [])],
                    "tone": tone,
                }
            )
    spec["compare_boxes"] = norm_boxes
    return spec


def _normalize_media_spec(raw: dict[str, Any], layer_type: str, base_dir: Path | None) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    fp = str(spec.get("file_path") or spec.get("source_video_path") or spec.get("source_image_path") or "").strip()
    if fp and base_dir is not None:
        p = Path(fp)
        if not p.is_absolute():
            cand = (base_dir / p).resolve()
            if cand.exists():
                fp = str(cand)
            else:
                # Also try project root relative
                root_cand = (Path(__file__).resolve().parent.parent / p).resolve()
                if root_cand.exists():
                    fp = str(root_cand)
                else:
                    fp = str(cand)
    spec["file_path"] = fp
    spec["credit"] = str(spec.get("credit") or spec.get("source") or "").strip()
    raw_zoom = spec.get("safe_crop_zoom")
    if raw_zoom is None:
        safe_zoom = 1.08
    else:
        safe_zoom = max(1.00, min(1.30, float(raw_zoom)))
    spec["safe_crop_zoom"] = round(safe_zoom, 3)
    spec["crop_margins"] = spec.get("crop_margins") or {}
    spec["start"] = max(0.0, float(spec.get("start", 0.0)))
    if spec.get("end") is not None:
        spec["end"] = float(spec["end"])
    spec["speed"] = max(0.5, min(2.0, float(spec.get("speed", 1.0))))
    spec["ken_burns"] = str(spec.get("ken_burns") or spec.get("camera_motion") or ("zoom_in" if layer_type == "photo" else "none")).strip().lower()
    return spec


def _normalize_chart_diverge_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["kicker"] = str(spec.get("kicker") or spec.get("badge") or "PHÂN TÍCH ĐỐI CHIẾU").strip()
    spec["title"] = str(spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["callout_tag"] = str(spec.get("callout_tag") or spec.get("callout_text") or "").strip()
    spec["source"] = str(spec.get("source_note") or spec.get("source") or "").strip()
    if spec["source"].lower().startswith("nguồn:"):
        spec["source"] = spec["source"][6:].strip()
    return spec


def _normalize_press_highlight_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["publication"] = str(spec.get("publication") or spec.get("kicker") or "BÁO CÁO & DỮ LIỆU CÔNG KHAI").strip()
    spec["headline"] = str(spec.get("headline") or spec.get("title") or "").strip()
    spec["highlight_quote"] = str(spec.get("highlight_quote") or spec.get("quote") or "").strip()
    spec["zoom_metric"] = str(spec.get("zoom_metric") or spec.get("hero_stat") or "").strip()
    spec["callout_tag"] = str(spec.get("callout_tag") or "").strip()
    spec["source"] = str(spec.get("source_note") or spec.get("source") or "").strip()
    if spec["source"].lower().startswith("nguồn:"):
        spec["source"] = spec["source"][6:].strip()
    return spec


def _normalize_mechanism_flow_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["kicker"] = str(spec.get("kicker") or "ĐƯỜNG TRUYỀN DẪN CƠ CHẾ").strip()
    spec["title"] = str(spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["callout_tag"] = str(spec.get("callout_tag") or spec.get("punchline_text") or "").strip()
    spec["source"] = str(spec.get("source_note") or spec.get("source") or "").strip()
    if spec["source"].lower().startswith("nguồn:"):
        spec["source"] = spec["source"][6:].strip()
    nodes_out: list[dict[str, Any]] = []
    for i, nd in enumerate(spec.get("nodes") or []):
        if isinstance(nd, str):
            nodes_out.append({"id": f"n{i+1}", "title": nd, "sub": "", "metric": "", "active": True, "icon": "node"})
        elif isinstance(nd, dict):
            nodes_out.append(
                {
                    "id": str(nd.get("id") or f"n{i+1}"),
                    "title": str(nd.get("title") or nd.get("label") or "").strip(),
                    "sub": str(nd.get("sub") or nd.get("sublabel") or nd.get("detail") or "").strip(),
                    "metric": str(nd.get("metric") or nd.get("value") or "").strip(),
                    "active": bool(nd.get("active", True)),
                    "color": str(nd.get("color") or ""),
                    "icon": str(nd.get("icon") or "").strip().lower(),
                }
            )
    spec["nodes"] = nodes_out
    return spec


def _normalize_ratio_grid_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    total = max(10, min(100, int(spec.get("total") or 100)))
    active = max(0, min(total, int(round(float(spec.get("active_count") or spec.get("value") or spec.get("percentage") or 0)))))
    spec["total"] = total
    spec["active_count"] = active
    spec["kicker"] = str(spec.get("kicker") or spec.get("badge") or "TỶ TRỌNG THỰC CHỨNG").strip()
    spec["title"] = str(spec.get("title") or spec.get("headline") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or "").strip()
    spec["hero_metric"] = str(spec.get("hero_metric") or f"{active}%").strip()
    spec["callout_tag"] = str(spec.get("callout_tag") or "").strip()
    spec["active_color"] = str(spec.get("active_color") or spec.get("color") or DARK_DOC_TOKENS["accent_red"]).strip()
    spec["icon_shape"] = str(spec.get("icon_shape") or "square").strip().lower()
    spec["source"] = str(spec.get("source_note") or spec.get("source") or "").strip()
    if spec["source"].lower().startswith("nguồn:"):
        spec["source"] = spec["source"][6:].strip()
    return spec


def _normalize_dossier_card_spec(raw: dict[str, Any]) -> dict[str, Any]:
    spec = copy.deepcopy(raw)
    spec["badge"] = str(spec.get("badge") or spec.get("kicker") or "HỒ SƠ PHÂN TÍCH").strip()
    spec["headline"] = str(spec.get("headline") or spec.get("title") or "").strip()
    spec["subtitle"] = str(spec.get("subtitle") or spec.get("year") or "").strip()
    spec["callout_tag"] = str(spec.get("callout_tag") or "").strip()
    spec["portrait_label"] = str(spec.get("portrait_label") or spec.get("entity") or "").strip()
    spec["image"] = str(spec.get("image") or spec.get("portrait_path") or "").strip()
    metrics_out: list[dict[str, Any]] = []
    for m in spec.get("metrics") or []:
        if isinstance(m, dict):
            metrics_out.append(
                {
                    "label": str(m.get("label") or "").strip(),
                    "value": str(m.get("value") or "").strip(),
                    "color": str(m.get("color") or DARK_DOC_TOKENS["accent_amber"]).strip(),
                }
            )
    spec["metrics"] = metrics_out
    spec["source"] = str(spec.get("source_note") or spec.get("source") or "").strip()
    if spec["source"].lower().startswith("nguồn:"):
        spec["source"] = spec["source"][6:].strip()
    return spec


def normalize_scene(scene_raw: dict[str, Any], idx: int, base_dir: Path | None = None) -> dict[str, Any]:
    sc = copy.deepcopy(scene_raw)
    vis_mod = str(sc.get("visual_module") or "").strip().lower()
    layer_type = MODULE_TO_LAYER_MAP.get(
        vis_mod,
        str(sc.get("type") or sc.get("layer") or sc.get("visual_type") or "").strip().lower(),
    )
    layer_type = MODULE_TO_LAYER_MAP.get(layer_type, layer_type)

    # Auto-infer layer_type if omitted
    if not layer_type:
        if sc.get("left_bar") or sc.get("right_bar"):
            layer_type = "chart_diverge"
        elif sc.get("highlight_quote") or sc.get("publication"):
            layer_type = "press_highlight"
        elif sc.get("chart") or sc.get("chart_type") or sc.get("series"):
            layer_type = "chart"
        elif sc.get("map") or sc.get("highlight_regions") or sc.get("routes") or sc.get("pins"):
            layer_type = "map"
        elif sc.get("flow") or sc.get("nodes") or sc.get("compare_boxes"):
            layer_type = "flow"
        elif sc.get("file_path") or sc.get("source_image_path") or sc.get("source_video_path"):
            fp = str(sc.get("file_path") or sc.get("source_image_path") or sc.get("source_video_path") or "").lower()
            layer_type = "photo" if fp.endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp")) else "broll"
        else:
            layer_type = "title_card"

    if layer_type in ("image", "still"):
        layer_type = "photo"
    elif layer_type in ("video", "footage", "clip"):
        layer_type = "broll"
    elif layer_type not in VALID_LAYER_TYPES:
        raise ValueError(f"Scene #{idx + 1}: unsupported visual layer type '{layer_type}'. Valid: {sorted(VALID_LAYER_TYPES)}")

    nested = (
        sc.get("visual_payload")
        or sc.get(layer_type)
        or sc.get("spec")
        or sc.get("data")
        or sc.get("media")
    )
    payload = copy.deepcopy(nested) if isinstance(nested, dict) else copy.deepcopy(sc)

    if layer_type == "chart":
        norm_payload = _normalize_chart_spec(payload)
    elif layer_type == "chart_diverge":
        norm_payload = _normalize_chart_diverge_spec(payload)
    elif layer_type == "press_highlight":
        norm_payload = _normalize_press_highlight_spec(payload)
    elif layer_type == "mechanism_flow":
        norm_payload = _normalize_mechanism_flow_spec(payload)
    elif layer_type == "ratio_grid":
        norm_payload = _normalize_ratio_grid_spec(payload)
    elif layer_type == "dossier_card":
        norm_payload = _normalize_dossier_card_spec(payload)
    elif layer_type == "map":
        norm_payload = _normalize_map_spec(payload)
    elif layer_type in ("broll", "photo", "archival_clean", "vhs_archive"):
        norm_payload = _normalize_media_spec(payload, layer_type, base_dir)
        norm_payload["archival_frame_pct"] = float(payload.get("archival_frame_pct", 0.84))
        norm_payload["headline"] = str(payload.get("headline") or payload.get("title") or "").strip()
    elif layer_type == "flow":
        norm_payload = _normalize_flow_spec(payload)
    else:
        norm_payload = {
            "kicker": str(payload.get("kicker") or sc.get("act_kicker") or "").strip(),
            "title": str(payload.get("title") or sc.get("title") or "").strip(),
            "subtitle": str(payload.get("subtitle") or sc.get("subtitle") or "").strip(),
        }

    dur_raw = sc.get("duration") or sc.get("duration_sec")
    duration = float(dur_raw) if dur_raw is not None else None

    text_display = str(sc.get("text_display") or sc.get("narration") or sc.get("voiceover") or "").strip()
    text_tts = str(sc.get("text_tts") or "").strip()
    if sc.get("pause_after_ms") is not None:
        pause_after_s = max(0.0, float(sc["pause_after_ms"]) / 1000.0)
    else:
        pause_after_s = float(sc.get("pause_after_s", 0.42))

    raw_sfx = str(sc.get("sfx_cue") or sc.get("sfx") or "").strip().lower()
    if raw_sfx.endswith(".wav") or raw_sfx.endswith(".mp3"):
        raw_sfx = Path(raw_sfx).stem

    return {
        "scene_id": str(sc.get("scene_id") or sc.get("id") or f"scene_{idx + 1:02d}"),
        "act": str(sc.get("act") or "").strip(),
        "act_title": str(sc.get("act_title") or "").strip(),
        "type": layer_type,
        "visual_module": vis_mod.upper() if vis_mod else f"MOD_{layer_type.upper()}",
        "narration": text_display,
        "text_display": text_display,
        "text_tts": text_tts,
        "duration": duration,
        "transition": str(sc.get("transition") or "cut").strip().lower(),  # cut | crossfade
        "transition_sec": max(0.0, min(0.5, float(sc.get("transition_sec", 0.25)))),
        "sfx": raw_sfx,
        "sync_trigger_text": str(sc.get("sync_trigger_text") or sc.get("spoken_anchor") or "").strip(),
        "pause_after_s": round(pause_after_s, 3),
        "spec": norm_payload,
    }


def _parse_markdown_cue_sheet(md_text: str, base_dir: Path) -> dict[str, Any]:
    """
    Parses a `.md` documentary script containing a Visual Cue Sheet.
    Supports 3 practical author formats:
      Format A: A fenced ```json ... ``` block under `## Visual Cue Sheet` (or `### Visual Cue Sheet`).
      Format B: Markdown table `| Scene | Type | Duration | Narration | Spec |` under `## Visual Cue Sheet`.
      Format C: Per-scene sections `### Scene 1 ...` containing narration text and fenced ```json spec blocks.
    """
    # Extract top title
    m_title = re.search(r"^#\s+(.+)$", md_text, flags=re.MULTILINE)
    project_name = m_title.group(1).strip() if m_title else base_dir.name

    # Narrow to Visual Cue Sheet section if present
    cue_match = re.search(r"^#{1,3}\s+.*Visual\s+Cue\s+Sheet.*$", md_text, flags=re.IGNORECASE | re.MULTILINE)
    section_text = md_text[cue_match.start() :] if cue_match else md_text

    # Format A: Single fenced JSON storyboard inside Visual Cue Sheet
    json_blocks = re.findall(r"```(?:json|jsonc)?\s*\n(.*?)```", section_text, flags=re.DOTALL | re.IGNORECASE)
    if len(json_blocks) == 1:
        try:
            parsed = json.loads(json_blocks[0])
            if isinstance(parsed, dict) and isinstance(parsed.get("scenes"), list):
                parsed.setdefault("project_name", project_name)
                return parsed
            if isinstance(parsed, list):
                return {"project_name": project_name, "scenes": parsed}
        except json.JSONDecodeError:
            pass

    # Format C: Multiple `### Scene ...` subsections with inline JSON specs
    scene_headers = list(re.finditer(r"^###\s+(.+)$", section_text, flags=re.MULTILINE))
    if scene_headers:
        scenes_out: list[dict[str, Any]] = []
        for i, hm in enumerate(scene_headers):
            hdr = hm.group(1).strip()
            body = section_text[hm.end() : (scene_headers[i + 1].start() if i + 1 < len(scene_headers) else len(section_text))]
            j_m = re.search(r"```(?:json|jsonc)?\s*\n(.*?)```", body, flags=re.DOTALL | re.IGNORECASE)
            if j_m:
                try:
                    item = json.loads(j_m.group(1))
                    if isinstance(item, dict):
                        # Pick up narration text written outside the json block if missing inside json
                        if not item.get("narration"):
                            nar_m = re.search(r"(?:Lời đọc|Narration|Thoại)\s*:\s*(.+)", body, flags=re.IGNORECASE)
                            if nar_m:
                                item["narration"] = nar_m.group(1).strip().strip('"“”')
                        item.setdefault("scene_id", f"scene_{i + 1:02d}")
                        scenes_out.append(item)
                        continue
                except json.JSONDecodeError:
                    pass
            # Key-value fallback inside subsection
            kv: dict[str, Any] = {"scene_id": f"scene_{i + 1:02d}", "title": hdr}
            for ln in body.splitlines():
                m_kv = re.match(r"^\s*[-*]?\s*\*?\*?([A-Za-z_À-ỹ\s]+)\*?\*?\s*:\s*(.+)$", ln)
                if not m_kv:
                    continue
                k = m_kv.group(1).strip().lower()
                v = m_kv.group(2).strip()
                if k in ("type", "layer", "lớp", "loại"):
                    kv["type"] = v.lower()
                elif k in ("duration", "thời lượng"):
                    num_m = re.search(r"[\d.]+", v)
                    if num_m:
                        kv["duration"] = float(num_m.group(0))
                elif k in ("narration", "lời đọc", "thoại"):
                    kv["narration"] = v.strip('"“”')
                elif k in ("file_path", "file", "media"):
                    kv["file_path"] = v.strip("`")
                elif k in ("credit", "nguồn", "source"):
                    kv["credit"] = v
                    kv["source"] = v
                elif k in ("act", "hồi"):
                    kv["act"] = v
            if kv.get("type") or kv.get("narration"):
                scenes_out.append(kv)
        if scenes_out:
            return {"project_name": project_name, "scenes": scenes_out}

    # Format B: Markdown table under Visual Cue Sheet
    table_lines = [ln.strip() for ln in section_text.splitlines() if ln.strip().startswith("|") and ln.strip().endswith("|")]
    if len(table_lines) >= 3:
        headers = [c.strip().lower() for c in table_lines[0].strip("|").split("|")]
        scenes_tbl: list[dict[str, Any]] = []
        for row_ln in table_lines[2:]:
            cols = [c.strip() for c in row_ln.strip("|").split("|")]
            if len(cols) < 2:
                continue
            row_map = {headers[i]: cols[i] for i in range(min(len(headers), len(cols)))}
            raw_spec = row_map.get("spec") or row_map.get("data") or row_map.get("json") or ""
            entry: dict[str, Any] = {}
            if raw_spec.startswith("{"):
                try:
                    entry = json.loads(raw_spec)
                except json.JSONDecodeError:
                    entry = {}
            entry.setdefault("scene_id", row_map.get("scene") or row_map.get("id") or f"scene_{len(scenes_tbl) + 1:02d}")
            entry.setdefault("type", (row_map.get("type") or row_map.get("layer") or "photo").lower())
            if row_map.get("narration") or row_map.get("thoại") or row_map.get("lời đọc"):
                entry.setdefault("narration", row_map.get("narration") or row_map.get("thoại") or row_map.get("lời đọc"))
            if row_map.get("duration") or row_map.get("thời lượng"):
                dm = re.search(r"[\d.]+", row_map.get("duration") or row_map.get("thời lượng") or "")
                if dm:
                    entry.setdefault("duration", float(dm.group(0)))
            if row_map.get("act") or row_map.get("hồi"):
                entry.setdefault("act", row_map.get("act") or row_map.get("hồi"))
            scenes_tbl.append(entry)
        if scenes_tbl:
            return {"project_name": project_name, "scenes": scenes_tbl}

    raise ValueError(
        "Không tìm thấy Visual Cue Sheet hợp lệ trong file Markdown. "
        "Hãy đặt block ```json ... ``` hoặc bảng Markdown dưới tiêu đề `## Visual Cue Sheet`."
    )


def load_documentary_project(
    input_path: Path,
    *,
    aspect_override: str | None = None,
) -> dict[str, Any]:
    """Loads and normalizes a `.json` or `.md` Visual Cue Sheet documentary project."""
    path = Path(input_path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"Storyboard / Cue Sheet not found: {path}")

    if path.suffix.lower() in (".md", ".markdown"):
        raw = _parse_markdown_cue_sheet(path.read_text(encoding="utf-8"), path.parent)
    else:
        raw = json.loads(path.read_text(encoding="utf-8"))

    vmeta = raw.get("video_meta") if isinstance(raw.get("video_meta"), dict) else {}
    raw_fmt_hint = (
        aspect_override
        or raw.get("aspect_ratio")
        or raw.get("video_format")
        or vmeta.get("format")
        or vmeta.get("resolution")
        or "16:9"
    )
    if str(raw_fmt_hint).strip().upper() in ("SHORT_9_16", "1080X1920"):
        raw_fmt_hint = "9:16"
    elif str(raw_fmt_hint).strip().upper() in ("LONG_16_9", "1920X1080"):
        raw_fmt_hint = "16:9"
    aspect_cfg = resolve_aspect_config(str(raw_fmt_hint))

    raw_scenes = raw.get("scenes") or raw.get("segments") or []
    if not raw_scenes:
        raise ValueError(f"No scenes/segments found in {path}")

    norm_scenes = [normalize_scene(sc, i, base_dir=path.parent) for i, sc in enumerate(raw_scenes)]

    vmeta_title = str(vmeta.get("title") or raw.get("title") or "").strip()
    vmeta_thumb_text = str(vmeta.get("thumbnail_text") or "").strip()
    thumb_dict = copy.deepcopy(raw.get("thumbnail") or {})
    if vmeta_thumb_text and not thumb_dict.get("headline"):
        thumb_dict["headline"] = vmeta_thumb_text
        thumb_dict.setdefault("template", "vi_vivid_impact")

    return {
        "source_file": str(path),
        "project_name": str(raw.get("project_name") or vmeta_title or path.stem),
        "channel_id": str(raw.get("channel_id") or "goc_nhin_vu"),
        "channel_name": str(raw.get("channel_name") or vmeta.get("channel") or "Góc Nhìn Của Vũ"),
        "brand_tag": str(raw.get("brand_tag") or "@GocNhinCuaVu"),
        "aspect_ratio": aspect_cfg["aspect_ratio"],
        "video_format": aspect_cfg["video_format"],
        "width": aspect_cfg["width"],
        "height": aspect_cfg["height"],
        "fps": int(raw.get("fps") or vmeta.get("fps") or aspect_cfg["fps"]),
        "tts": {
            "engine": str((raw.get("tts") or {}).get("engine") or raw.get("tts_engine") or "vieneu").lower(),
            "voice": str((raw.get("tts") or {}).get("voice") or raw.get("voice") or "Thanh Bình"),
            "speed": float((raw.get("tts") or {}).get("speed") or raw.get("speed") or 0.95),
            "takes": int((raw.get("tts") or {}).get("takes") or raw.get("takes") or 2),
            "enable_qc": bool((raw.get("tts") or {}).get("enable_qc", True)),
            "lufs": float((raw.get("tts") or {}).get("lufs") or raw.get("lufs") or -14.0),
            "lead_pad_ms": int((raw.get("tts") or {}).get("lead_pad_ms", 150)),
            "tail_pad_ms": int((raw.get("tts") or {}).get("tail_pad_ms", 150)),
            "pause_paragraph_sec": float((raw.get("tts") or {}).get("pause_paragraph_sec") or 0.45),
            "pause_emphasis_sec": float((raw.get("tts") or {}).get("pause_emphasis_sec") or 0.38),
        },
        "audio": {
            "bgm_mood": str((raw.get("audio") or {}).get("bgm_mood") or raw.get("bgm_mood") or "editorial"),
            "bgm_path": str((raw.get("audio") or {}).get("bgm_path") or "").strip(),
            "ducking_db": float((raw.get("audio") or {}).get("ducking_db") or -27.0),
            "target_lufs": float((raw.get("audio") or {}).get("target_lufs") or -14.0),
            "warm_broadcast_eq": bool((raw.get("audio") or {}).get("warm_broadcast_eq", True)),
            "sfx_dir": str((raw.get("audio") or {}).get("sfx_dir") or (Path(__file__).resolve().parent.parent / "assets" / "sfx")),
        },
        "pacing": {
            "min_cut_sec": float((raw.get("pacing") or {}).get("min_cut_sec") or 3.0),
            "max_broll_cut_sec": float((raw.get("pacing") or {}).get("max_broll_cut_sec") or 6.0),
            "auto_split_long_broll": bool((raw.get("pacing") or {}).get("auto_split_long_broll", True)),
            "auto_act_title_cards": bool((raw.get("pacing") or {}).get("auto_act_title_cards", False)),
            "act_title_card_sec": float((raw.get("pacing") or {}).get("act_title_card_sec") or 1.8),
        },
        "metadata": {
            "title_options": list(raw.get("title_options") or ([vmeta_title] if vmeta_title else [])),
            "video_description": str(raw.get("video_description") or ""),
            "chapters": copy.deepcopy(vmeta.get("chapters") or raw.get("chapters") or []),
            "caption": str(raw.get("caption") or ""),
            "youtube_tags": list(raw.get("youtube_tags") or []),
            "hashtags": list(raw.get("hashtags") or ["GocNhinCuaVu", "KinhTe", "PhanTich"]),
            "pinned_comment": str(raw.get("pinned_comment") or ""),
            "thumbnail": thumb_dict,
            "youtube_category": copy.deepcopy(raw.get("youtube_category")) if raw.get("youtube_category") is not None else None,
            "pillar": str(raw.get("pillar") or raw.get("content_pillar") or ""),
            "publish_schedule": copy.deepcopy(raw.get("publish_schedule") or {}),
            "end_screen": copy.deepcopy(raw.get("end_screen") or {}),
            "info_cards": copy.deepcopy(raw.get("info_cards") or []),
            "video_quizzes": copy.deepcopy(raw.get("video_quizzes") or raw.get("quizzes") or []),
            "youtube_studio_elements": copy.deepcopy(raw.get("youtube_studio_elements") or {}),
        },
        "burn_subtitles": raw.get("burn_subtitles"),
        "scenes": norm_scenes,
    }


def audit_and_split_retention_pacing(
    scenes: list[dict[str, Any]],
    *,
    max_broll_cut_sec: float = 6.0,
    auto_split: bool = True,
) -> tuple[list[dict[str, Any]], list[str]]:
    """
    Enforces the 3-6s retention pacing rule on `broll` and `photo` scenes.
    - Warns whenever any `broll`/`photo` scene exceeds `max_broll_cut_sec` (default 6.0s).
    - When `auto_split=True`, splits long media scenes into 3-6s sub-cuts with
      alternating Ken Burns motion (for `photo`) or consecutive time windows (for `broll`).
    """
    warnings: list[str] = []
    out: list[dict[str, Any]] = []
    kb_cycle = ["zoom_in", "pan_right", "zoom_out", "pan_left"]

    for sc in scenes:
        dur = float(sc.get("duration") or 0.0)
        ltype = sc.get("type")
        if ltype in ("broll", "photo") and dur > max_broll_cut_sec + 0.05:
            warnings.append(
                f"Scene '{sc['scene_id']}' ({ltype}) dài {dur:.2f}s > {max_broll_cut_sec:.1f}s"
                + (" -> tự động chia nhỏ sub-cuts 3-6s." if auto_split else " -> khuyến nghị cắt ngắn <= 6s.")
            )
            if not auto_split:
                out.append(sc)
                continue

            n_parts = max(2, int(math.ceil(dur / max_broll_cut_sec)))
            part_dur = round(dur / n_parts, 3)
            spec = sc.get("spec") or {}
            base_start = float(spec.get("start", 0.0))
            speed = max(0.5, float(spec.get("speed", 1.0)))

            for pi in range(n_parts):
                sub = copy.deepcopy(sc)
                sub["scene_id"] = f"{sc['scene_id']}_p{pi + 1}"
                sub["duration"] = round(dur - part_dur * (n_parts - 1), 3) if pi == n_parts - 1 else part_dur
                sub["is_sub_cut"] = True
                sub["parent_scene_id"] = sc["scene_id"]
                if pi > 0:
                    sub["narration"] = ""  # narration belongs to parent timeline span
                    sub["sfx"] = ""
                    sub["transition"] = "cut"
                if ltype == "photo":
                    sub["spec"]["ken_burns"] = kb_cycle[pi % len(kb_cycle)]
                    # Slight zoom variation on alternating cuts to feel like documentary re-framing
                    base_z = float(spec.get("safe_crop_zoom", 1.08))
                    sub["spec"]["safe_crop_zoom"] = round(min(1.22, base_z + (0.03 if pi % 2 == 1 else 0.0)), 3)
                else:
                    sub_start = base_start + pi * part_dur * speed
                    sub["spec"]["start"] = round(sub_start, 3)
                    sub["spec"]["end"] = round(sub_start + sub["duration"] * speed, 3)
                out.append(sub)
        else:
            out.append(sc)

    return out, warnings
