#!/usr/bin/env python3
"""
Documentary Animated Map Engine (`map_animator.py`)
Powered by Playwright + MapLibre GL JS (BSD) + Natural Earth 1:50m GeoJSON (Public Domain CC0).
100% offline, 100% copyright-free, deterministic frame-by-frame rendering for `1920x1080` and `1080x1920`.

Supports `mode: "map_zoom"` with:
  - Smooth camera fly/zoom (`center_start` -> `center_end`, `zoom_start` -> `zoom_end`, `pitch_start` -> `pitch_end`, `bearing_start` -> `bearing_end`)
  - Country polygon highlights & uppercase labels (`highlights: [{"iso_a3": "THA", "color": "#C83E37", "label": "THÁI LAN"}]`)
  - Geodesic progressive animated routes (`routes: [{"from": [lon, lat], "to": [lon, lat], "color": "#FFD43B", "label": ""}]`)
  - Pulsing pin markers (`markers: [{"lon": 100.5018, "lat": 13.7563, "label": "BANGKOK", "color": "#FFD43B"}]`)
  - Top-left BATTLECRY / Vox style `date_badge`, `kicker`, `title`, and bottom `source`
  - Mandatory Vietnam Sovereignty Guard: automatically displays `QĐ. Hoàng Sa (VN)` and `QĐ. Trường Sa (VN)`
    whenever the East Sea / Vietnam region is in view or `VNM` is highlighted.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import math
import os
import queue
import sys
import threading
from pathlib import Path
from typing import Any, Iterator

from PIL import Image

from rust_render_bridge import (
    is_rust_render_ready,
    iter_rust_map_zoom_rgba,
    render_rust_map_mp4,
    render_rust_map_still,
)
from web_graphics import VENDOR_DIR, _font_face_css, _get_grain_data_uri, launch_headless_browser

EU27_ISO3: tuple[str, ...] = (
    "AUT", "BEL", "BGR", "HRV", "CYP", "CZE", "DNK", "EST", "FIN",
    "FRA", "DEU", "GRC", "HUN", "IRL", "ITA", "LVA", "LTU", "LUX",
    "MLT", "NLD", "POL", "PRT", "ROU", "SVK", "SVN", "ESP", "SWE",
)

BLOC_EXPANSIONS: dict[str, tuple[str, ...]] = {
    "EU27": EU27_ISO3,
    "EU": EU27_ISO3,
    "EUROZONE": (
        "AUT", "BEL", "HRV", "CYP", "EST", "FIN", "FRA", "DEU", "GRC", "IRL",
        "ITA", "LVA", "LTU", "LUX", "MLT", "NLD", "PRT", "SVK", "SVN", "ESP",
    ),
    "DACH": ("DEU", "AUT", "CHE"),
    "VISEGRAD": ("POL", "CZE", "SVK", "HUN"),
    "V4": ("POL", "CZE", "SVK", "HUN"),
    "NORDICS": ("NOR", "SWE", "FIN", "DNK", "ISL"),
    "G7": ("USA", "CAN", "GBR", "FRA", "DEU", "ITA", "JPN"),
    "NATO": (
        "USA", "CAN", "GBR", "FRA", "DEU", "ITA", "ESP", "PRT", "BEL", "NLD",
        "LUX", "DNK", "NOR", "ISL", "POL", "CZE", "HUN", "SVK", "SVN", "HRV",
        "ALB", "MNE", "MKD", "BGR", "ROU", "GRC", "TUR", "EST", "LVA", "LTU",
        "FIN", "SWE",
    ),
    "ASEAN": ("BRN", "KHM", "IDN", "LAO", "MYS", "MMR", "PHL", "SGP", "THA", "VNM"),
    "MERCOSUR": ("ARG", "BRA", "PRY", "URY", "BOL"),
    "BRICS": ("BRA", "RUS", "IND", "CHN", "ZAF", "EGY", "ETH", "IRN", "ARE"),
}

ROOT_DIR = Path(__file__).resolve().parent.parent
MAPS_DIR = ROOT_DIR / "assets" / "graphics" / "maps"
COUNTRIES_GEOJSON_PATH = MAPS_DIR / "ne_50m_countries.geojson"
RELIEF_MERCATOR_PATH = MAPS_DIR / "world_relief_mercator.jpg"

MAP_ANIM_MODES = frozenset({"map_zoom"})

_COUNTRIES_CACHE_TEXT: str | None = None
_RELIEF_B64_CACHE: str | None = None


def is_map_anim_mode(mode: str) -> bool:
    return (mode or "").strip().lower() in MAP_ANIM_MODES


def _load_countries_geojson_text() -> str:
    global _COUNTRIES_CACHE_TEXT
    if _COUNTRIES_CACHE_TEXT is None:
        if not COUNTRIES_GEOJSON_PATH.exists():
            raise FileNotFoundError(f"Missing Natural Earth GeoJSON: {COUNTRIES_GEOJSON_PATH}")
        _COUNTRIES_CACHE_TEXT = COUNTRIES_GEOJSON_PATH.read_text(encoding="utf-8")
    return _COUNTRIES_CACHE_TEXT


def _load_relief_data_uri() -> str:
    global _RELIEF_B64_CACHE
    if _RELIEF_B64_CACHE is None:
        if RELIEF_MERCATOR_PATH.exists():
            b64 = base64.b64encode(RELIEF_MERCATOR_PATH.read_bytes()).decode("ascii")
            _RELIEF_B64_CACHE = f"data:image/jpeg;base64,{b64}"
        else:
            _RELIEF_B64_CACHE = ""
    return _RELIEF_B64_CACHE


def _intersects_east_sea(spec: dict[str, Any]) -> bool:
    for h in spec.get("highlights") or []:
        if isinstance(h, dict):
            iso = str(h.get("iso_a3") or h.get("iso") or h.get("name") or "").strip().upper()
            if iso in ("VNM", "VN", "VIETNAM", "VIỆT NAM"):
                return True
    for key in ("center_start", "center_end"):
        pt = spec.get(key)
        if isinstance(pt, (list, tuple)) and len(pt) >= 2:
            lon, lat = float(pt[0]), float(pt[1])
            if 95.0 <= lon <= 125.0 and 0.0 <= lat <= 28.0:
                return True
    return False


def _build_map_html(spec: dict[str, Any], canvas_size: tuple[int, int]) -> str:
    cw, ch = canvas_size
    is_wide = cw > ch
    theme = str(spec.get("theme") or "editorial_parchment").strip().lower()
    is_dark = theme in ("dark_tactical", "tactile_doc_dark", "dark_editorial")

    if is_dark:
        # NHK Special / Nikkei Dark Graphite — sober, low-saturation matte slate
        ocean_col = "#12151A"
        land_col = "#21262E"
        border_col = "#39414E"
        coastal_col = "#090B0E"
        grid_col = "rgba(148, 163, 184, 0.08)"
        neighbor_col = "rgba(160, 168, 180, 0.36)"
        relief_opacity = 0.18
        grain_opacity = "0.032"
        badge_bg = "rgba(18, 21, 26, 0.90)"
        badge_fg = "#F2F0EC"
        accent = "#A8997E"
    else:
        # The Economist / Financial Times / Nikkei Muted Stone & Mist Paper
        ocean_col = "#CFD6DC"
        land_col = "#EAE7E0"
        border_col = "#ABA69C"
        coastal_col = "#8E9AA4"
        grid_col = "rgba(70, 66, 58, 0.08)"
        neighbor_col = "rgba(72, 68, 60, 0.42)"
        relief_opacity = 0.22
        grain_opacity = "0.038"
        badge_bg = "rgba(22, 25, 31, 0.90)"
        badge_fg = "#F2F0EC"
        accent = "#A8997E"

    maplibre_js = (VENDOR_DIR / "maplibre-gl.js").read_text(encoding="utf-8")
    maplibre_css = (VENDOR_DIR / "maplibre-gl.css").read_text(encoding="utf-8")
    geojson_text = _load_countries_geojson_text()
    relief_uri = _load_relief_data_uri()

    # Prepare normalized spec for JS
    c_start = spec.get("center_start") or spec.get("center") or [104.0, 15.0]
    c_end = spec.get("center_end") or c_start
    z_start = float(spec.get("zoom_start") if spec.get("zoom_start") is not None else 3.4)
    z_end = float(spec.get("zoom_end") if spec.get("zoom_end") is not None else z_start + 1.2)
    p_start = float(spec.get("pitch_start") or 0.0)
    p_end = float(spec.get("pitch_end") if spec.get("pitch_end") is not None else p_start)
    b_start = float(spec.get("bearing_start") or 0.0)
    b_end = float(spec.get("bearing_end") if spec.get("bearing_end") is not None else b_start)

    raw_highlights = list(spec.get("highlights") or [])
    highlights: list[dict[str, Any]] = []
    bloc_callouts: list[dict[str, Any]] = []
    for h in raw_highlights:
        if not isinstance(h, dict):
            continue
        raw_key = str(h.get("iso_a3") or h.get("iso") or h.get("name") or "").strip().upper()
        if raw_key in BLOC_EXPANSIONS:
            member_col = h.get("color") or "#7A7366"
            appear_at = float(h.get("appear_at") or 0.0)
            for m_iso in BLOC_EXPANSIONS[raw_key]:
                highlights.append({
                    "iso_a3": m_iso,
                    "color": member_col,
                    "show_label": False,
                    "appear_at": appear_at,
                })
            if h.get("label") and h.get("show_label", True) is not False:
                b_pos = h.get("label_pos") or [11.5, 49.5]
                bloc_callouts.append({
                    "lon": float(b_pos[0]),
                    "lat": float(b_pos[1]),
                    "label": str(h.get("label") or "").strip(),
                    "stat": str(h.get("stat") or "").strip(),
                    "color": member_col,
                    "appear_at": appear_at,
                })
        else:
            highlights.append(h)

    markers = list(spec.get("markers") or [])
    routes = list(spec.get("routes") or [])
    legend_text = str(spec.get("legend") or "").strip()
    legend_items = list(spec.get("legend_items") or [])
    map_standard = str(spec.get("map_standard") or "").strip().lower()
    target_market = str(spec.get("target_market") or spec.get("lang") or "").strip().lower().split("-")[0]
    is_foreign_market = (
        map_standard in ("international", "target_market", "global", "foreign")
        or (bool(target_market) and target_market != "vi")
    )
    if is_foreign_market:
        # For foreign target markets, waive mandatory VN island overlay by default and follow
        # international / target-market map conventions unless explicitly requested.
        show_vn_islands = bool(spec.get("show_vn_islands", False))
        html_lang = target_market or "en"
    else:
        if spec.get("show_vn_islands") is False:
            raise ValueError(
                "Không được phép tắt hiển thị Quần đảo Hoàng Sa & Trường Sa "
                "(show_vn_islands=False bị cấm theo quy tắc chủ quyền bản đồ Việt Nam)."
            )
        # Always mount Vietnam archipelagos unconditionally so MapLibre renders them whenever
        # Vietnam / East Sea enters the viewport at any pan/zoom level.
        show_vn_islands = True
        html_lang = "vi"

    kicker = str(spec.get("kicker") or "").strip()
    if kicker.isascii():
        kicker = kicker.upper()
    kicker_style = str(spec.get("kicker_style") or "editorial").strip().lower()
    kicker_accent = "#9E5347" if kicker_style == "alert" else "#A8997E"
    title = str(spec.get("title") or "").strip()
    date_badge = str(spec.get("date_badge") or "").strip().upper()
    raw_src = spec.get("source")
    source = "Natural Earth GIS (1:50m)" if raw_src is None else str(raw_src).strip()

    cfg = {
        "isWide": is_wide,
        "isDark": is_dark,
        "oceanCol": ocean_col,
        "landCol": land_col,
        "borderCol": border_col,
        "coastalCol": coastal_col,
        "gridCol": grid_col,
        "neighborCol": neighbor_col,
        "reliefOpacity": relief_opacity,
        "reliefUri": relief_uri,
        "accent": accent,
        "centerStart": [float(c_start[0]), float(c_start[1])],
        "centerEnd": [float(c_end[0]), float(c_end[1])],
        "zoomStart": z_start,
        "zoomEnd": z_end,
        "pitchStart": p_start,
        "pitchEnd": p_end,
        "bearingStart": b_start,
        "bearingEnd": b_end,
        "highlights": highlights,
        "blocCallouts": bloc_callouts,
        "markers": markers,
        "routes": routes,
        "showVnIslands": show_vn_islands,
        "lang": html_lang,
    }
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    source_prefix = "地図データ: " if html_lang == "ja" else ("Map: " if html_lang != "vi" else "Bản đồ: ")

    legend_html = ""
    if legend_items:
        chips = []
        for li in legend_items:
            if isinstance(li, dict) and li.get("label"):
                sw_col = str(li.get("color") or accent)
                sw_lbl = str(li.get("label") or "").strip()
                chips.append(
                    f'<span class="legend-chip"><i class="legend-swatch" style="background:{sw_col}"></i>{sw_lbl}</span>'
                )
        if chips:
            legend_html = f'<div class="legend-bar">{"".join(chips)}</div>'
    elif legend_text:
        legend_html = f'<div class="legend-bar"><span class="legend-chip">{legend_text}</span></div>'

    badge_parts: list[str] = []
    if date_badge:
        badge_parts.append(f'<span class="date-pill">{date_badge}</span>')
    if kicker:
        badge_parts.append(f'<span class="kicker-pill">{kicker}</span>')
    badge_row_html = f'<div class="badge-row">{"".join(badge_parts)}</div>' if badge_parts else ""
    title_html = f'<div class="title-box">{title}</div>' if title else ""
    hud_html = (
        f'<div class="hud-top-left">{badge_row_html}{title_html}{legend_html}</div>'
        if (badge_row_html or title_html or legend_html)
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="{html_lang}">
<head>
<meta charset="utf-8" />
<style>
{_font_face_css()}
{maplibre_css}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {cw}px; height: {ch}px; overflow: hidden;
  background: {ocean_col};
  font-family: 'BeVietnamPro', 'Yu Gothic', 'Meiryo', 'Segoe UI', system-ui, sans-serif;
}}
#map {{
  position: absolute; inset: 0; width: 100%; height: 100%;
}}
.vignette {{
  position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(circle at 50% 50%, rgba(0,0,0,0) 56%, rgba(8,12,18,0.38) 100%);
}}
.grain-overlay {{
  position: fixed; inset: 0; pointer-events: none; z-index: 40;
  opacity: {grain_opacity}; mix-blend-mode: overlay;
  background-image: url('{_get_grain_data_uri()}'); background-repeat: repeat;
}}
.hud-top-left {{
  position: absolute; z-index: 20;
  top: {'38px' if is_wide else '166px'};
  left: {'46px' if is_wide else '36px'};
  max-width: {'800px' if is_wide else '960px'};
  pointer-events: none;
  background: {badge_bg};
  border-left: 3px solid {kicker_accent};
  border-top: 1px solid rgba(255,255,255,0.09);
  border-right: 1px solid rgba(255,255,255,0.07);
  border-bottom: 1px solid rgba(255,255,255,0.07);
  border-radius: 3px;
  padding: {'13px 20px 14px 18px' if is_wide else '11px 16px 12px 15px'};
  box-shadow: 0 10px 28px rgba(8, 10, 14, 0.24);
  display: flex; flex-direction: column; gap: 6px;
}}
.badge-row {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
.date-pill {{
  background: rgba(255, 255, 255, 0.07); color: #D4CEC3;
  border: 1px solid rgba(255, 255, 255, 0.16);
  padding: 2px 9px; border-radius: 2px;
  font-size: {'14px' if is_wide else '13px'}; font-weight: 700; letter-spacing: 0.08em;
}}
.kicker-pill {{
  color: {'#C98A80' if kicker_style == 'alert' else '#C2B8A3'};
  font-size: {'15px' if is_wide else '14px'}; font-weight: 700; letter-spacing: 0.09em;
  display: inline-flex; align-items: center; gap: 7px;
}}
.kicker-pill::before {{
  content: ""; display: inline-block; width: 5px; height: 5px; border-radius: 50%;
  background: {kicker_accent};
}}
.title-box {{
  color: {badge_fg};
  font-size: {'27px' if is_wide else '24px'}; font-weight: 800; line-height: 1.26;
  letter-spacing: 0.01em;
}}
.legend-bar {{
  display: flex; gap: 16px; align-items: center; flex-wrap: wrap;
  margin-top: 2px; padding-top: 6px;
  border-top: 1px solid rgba(255,255,255,0.09);
}}
.legend-chip {{
  display: inline-flex; align-items: center; gap: 7px;
  font-size: {'14px' if is_wide else '13px'}; font-weight: 600; color: #B8C0CC;
}}
.legend-swatch {{
  display: inline-block; width: 10px; height: 10px; border-radius: 2px;
  border: 1px solid rgba(255,255,255,0.45);
}}
.source-tag {{
  position: absolute; z-index: 20;
  bottom: {'22px' if is_wide else '146px'};
  left: {'46px' if is_wide else '36px'};
  background: rgba(20, 23, 28, 0.78); color: #AAB2BE;
  border: 1px solid rgba(255,255,255,0.08);
  padding: 4px 11px; border-radius: 2px;
  font-size: 13px; font-weight: 600; letter-spacing: 0.03em;
  pointer-events: none;
}}
.map-marker-wrap {{
  display: flex; flex-direction: column; align-items: center; pointer-events: none;
  transition: opacity 0.12s ease-out;
}}
.radar-ring {{
  position: absolute; top: 7px; left: 50%;
  width: 20px; height: 20px; border-radius: 50%;
  transform: translate(-50%, -50%) scale(1);
  border: 1.8px solid #A8997E;
  pointer-events: none;
}}
.marker-dot {{
  width: 12px; height: 12px; border-radius: 50%;
  border: 2px solid #F2F0EC;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.36);
  position: relative; z-index: 2;
}}
.marker-lbl {{
  margin-top: 5px; padding: 4px 11px; border-radius: 2px;
  background: rgba(20, 23, 28, 0.90); color: #F2F0EC;
  border: 1px solid rgba(255, 255, 255, 0.16);
  border-left: 3px solid #A8997E;
  font-size: {'17px' if is_wide else '15px'}; font-weight: 700; white-space: nowrap;
  box-shadow: 0 6px 16px rgba(0,0,0,0.28);
  display: flex; align-items: baseline; gap: 7px;
  font-variant-numeric: tabular-nums;
}}
.marker-stat {{
  color: #D6CFC2; font-weight: 800; font-size: {'17px' if is_wide else '15px'};
  padding-left: 7px; border-left: 1px solid rgba(255,255,255,0.18);
  letter-spacing: 0.01em;
}}
.route-lbl {{
  padding: 3px 10px; border-radius: 2px;
  background: rgba(20, 23, 28, 0.88); color: #E8E5DF;
  border: 1px solid rgba(255,255,255,0.16);
  font-size: {'14px' if is_wide else '13px'}; font-weight: 700; white-space: nowrap;
  box-shadow: 0 4px 12px rgba(0,0,0,0.26);
  font-variant-numeric: tabular-nums;
}}
.neighbor-lbl {{
  font-size: 15px; font-weight: 800; letter-spacing: 0.16em;
  color: {neighbor_col};
  text-transform: uppercase; white-space: nowrap;
  pointer-events: none;
  text-shadow: {'0 1px 3px rgba(0,0,0,0.85)' if is_dark else '0 1px 2px rgba(255,255,255,0.65)'};
}}
.island-lbl {{
  padding: 2px 8px; border-radius: 4px;
  background: rgba(10, 14, 20, 0.84); color: #FFD43B;
  font-size: 13px; font-weight: 800; white-space: nowrap;
  border: 1px solid rgba(255, 212, 59, 0.55);
  box-shadow: 0 3px 10px rgba(0, 0, 0, 0.38);
}}
</style>
<script>{maplibre_js}</script>
<script>window.WORLD_GEOJSON = {geojson_text};</script>
</head>
<body>
<div id="map"></div>
<div class="vignette"></div>
<div class="grain-overlay"></div>
{hud_html}
{f'<div class="source-tag">{source_prefix}{source}</div>' if source else ''}

<script>
const CFG = {cfg_json};

function easeInOutCubic(x) {{
  x = Math.max(0, Math.min(1, x));
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}}

function lerp(a, b, t) {{ return a + (b - a) * t; }}

function buildArcCoords(p0, p1, frac, archOverride = null, steps = 72) {{
  const n = Math.max(2, Math.floor(steps * Math.max(0.01, Math.min(1, frac))));
  const dx = p1[0] - p0[0];
  const dy = p1[1] - p0[1];
  const dist = Math.hypot(dx, dy);
  const arch = (archOverride !== null && archOverride !== undefined)
    ? Number(archOverride)
    : Math.min(18.0, dist * 0.21);
  const pts = [];
  for (let i = 0; i <= n; i++) {{
    const u = i / steps;
    const lon = lerp(p0[0], p1[0], u);
    const lat = lerp(p0[1], p1[1], u) + Math.sin(Math.PI * u) * arch;
    pts.push([lon, lat]);
  }}
  return pts;
}}

function buildArrowHeadPolygon(prevPt, tipPt, sizeDeg) {{
  const dx = tipPt[0] - prevPt[0];
  const dy = tipPt[1] - prevPt[1];
  const len = Math.hypot(dx, dy) || 1e-6;
  const ux = dx / len;
  const uy = dy / len;
  const px = -uy;
  const py = ux;
  const backX = tipPt[0] - ux * sizeDeg * 1.45;
  const backY = tipPt[1] - uy * sizeDeg * 1.45;
  const w = sizeDeg * 0.72;
  return [
    [tipPt[0] + ux * sizeDeg * 0.35, tipPt[1] + uy * sizeDeg * 0.35],
    [backX + px * w, backY + py * w],
    [tipPt[0] - ux * sizeDeg * 0.45, tipPt[1] - uy * sizeDeg * 0.45],
    [backX - px * w, backY - py * w],
    [tipPt[0] + ux * sizeDeg * 0.35, tipPt[1] + uy * sizeDeg * 0.35],
  ];
}}

// Build 5-degree cartographic graticule lines for regional documentary feel
function buildGraticuleGeoJSON() {{
  const feats = [];
  for (let lon = -180; lon <= 180; lon += 5) {{
    const coords = [];
    for (let lat = -80; lat <= 80; lat += 5) coords.push([lon, lat]);
    feats.push({{ type: 'Feature', geometry: {{ type: 'LineString', coordinates: coords }} }});
  }}
  for (let lat = -75; lat <= 75; lat += 5) {{
    const coords = [];
    for (let lon = -180; lon <= 180; lon += 5) coords.push([lon, lat]);
    feats.push({{ type: 'Feature', geometry: {{ type: 'LineString', coordinates: coords }} }});
  }}
  return {{ type: 'FeatureCollection', features: feats }};
}}

const VISUAL_CENTROIDS = {{
  USA: [-98.5, 39.5],
  CAN: [-106.0, 56.0],
  FRA: [2.4, 46.6],
  FRANCE: [2.4, 46.6],
  DEU: [10.4, 51.1],
  GBR: [-1.9, 53.1],
  ITA: [12.5, 42.7],
  ESP: [-3.7, 40.2],
  NLD: [5.3, 52.2],
  BEL: [4.5, 50.6],
  POL: [19.4, 52.1],
  SWE: [15.5, 62.0],
  NOR: [9.2, 61.0],
  JPN: [138.2, 36.3],
  CHN: [104.2, 35.8],
  IND: [78.9, 22.5],
  KOR: [127.8, 36.4],
  TWN: [121.0, 23.7],
}};

const WORLD = window.WORLD_GEOJSON || {{ type: 'FeatureCollection', features: [] }};
const hiMap = new Map();
CFG.highlights.forEach(h => {{
  const key = String(h.iso_a3 || h.iso || h.name || '').trim().toUpperCase();
  if (key) hiMap.set(key, h);
}});

const countryLabelFeatures = [];
function approxCentroid(geom, isoKey) {{
  if (isoKey === 'RUS') {{
    const avgCamLon = (CFG.centerStart[0] + CFG.centerEnd[0]) * 0.5;
    return avgCamLon < 65.0 ? [39.5, 55.8] : [94.0, 61.5];
  }}
  if (isoKey && VISUAL_CENTROIDS[isoKey]) return VISUAL_CENTROIDS[isoKey];
  let ring = null;
  if (geom.type === 'Polygon') ring = geom.coordinates[0];
  else if (geom.type === 'MultiPolygon') {{
    let best = [];
    geom.coordinates.forEach(poly => {{
      if (poly[0] && poly[0].length > best.length) best = poly[0];
    }});
    ring = best;
  }}
  if (!ring || !ring.length) return [0, 0];
  let sx = 0, sy = 0;
  ring.forEach(pt => {{ sx += pt[0]; sy += pt[1]; }});
  return [sx / ring.length, sy / ring.length];
}}

WORLD.features.forEach(f => {{
  const props = f.properties || {{}};
  const rawIso = String(props.ISO_A3 || '').toUpperCase();
  const isoEh = String(props.ISO_A3_EH || props.ADM0_A3 || '').toUpperCase();
  const iso3 = (rawIso && rawIso !== '-99') ? rawIso : isoEh;
  const adm = String(props.ADMIN || '').toUpperCase();
  const nm = String(props.NAME || '').toUpperCase();
  const match = hiMap.get(iso3) || hiMap.get(isoEh) || hiMap.get(adm) || hiMap.get(nm);
  if (match) {{
    props._hi = 1;
    props._hiColor = match.color || '#3D546C';
    props._appearAt = Number(match.appear_at || 0.0);
    const showLbl = match.show_label !== false && String(match.label || '').trim() !== '';
    if (showLbl || (!('label' in match) && match.show_label !== false)) {{
      const rawLbl = ('label' in match) ? String(match.label || '') : String(props.NAME || '');
      const lbl = rawLbl.trim();
      if (lbl) {{
        const ctr = match.label_pos || approxCentroid(f.geometry, iso3 || adm);
        countryLabelFeatures.push({{
          type: 'Feature',
          geometry: {{ type: 'Point', coordinates: ctr }},
          properties: {{
            label: lbl,
            stat: String(match.stat || '').trim(),
            color: props._hiColor,
            appearAt: props._appearAt,
          }},
        }});
      }}
    }}
  }} else {{
    props._hi = 0;
    props._hiColor = CFG.landCol;
    props._appearAt = 0.0;
  }}
}});

(CFG.blocCallouts || []).forEach(bc => {{
  countryLabelFeatures.push({{
    type: 'Feature',
    geometry: {{ type: 'Point', coordinates: [bc.lon, bc.lat] }},
    properties: {{
      label: bc.label,
      stat: bc.stat || '',
      color: bc.color || '#D8A23A',
      appearAt: Number(bc.appear_at || 0.0),
    }},
  }});
}});

const NEIGHBORS_BY_LANG = {{
  vi: [
    {{ iso: 'LAO', lon: 102.6, lat: 19.2, label: 'LÀO' }},
    {{ iso: 'KHM', lon: 104.9, lat: 12.6, label: 'CAMPUCHIA' }},
    {{ iso: 'MMR', lon: 96.2, lat: 21.3, label: 'MYANMAR' }},
    {{ iso: 'MYS', lon: 102.1, lat: 3.9, label: 'MALAYSIA' }},
    {{ iso: 'IDN', lon: 112.5, lat: -1.8, label: 'INDONESIA' }},
    {{ iso: 'PHL', lon: 121.6, lat: 13.0, label: 'PHILIPPINES' }},
    {{ iso: 'CHN', lon: 108.5, lat: 27.5, label: 'TRUNG QUỐC' }},
    {{ iso: 'IND', lon: 79.0, lat: 22.5, label: 'ẤN ĐỘ' }},
    {{ iso: 'BGD', lon: 90.3, lat: 23.8, label: 'BANGLADESH' }},
    {{ iso: 'VNM', lon: 107.8, lat: 14.5, label: 'VIỆT NAM' }},
    {{ iso: 'THA', lon: 101.2, lat: 15.2, label: 'THÁI LAN' }},
    {{ iso: 'SEA', lon: 113.2, lat: 13.5, label: 'BIỂN ĐÔNG' }},
  ],
  ja: [
    {{ iso: 'JPN', lon: 138.2, lat: 36.2, label: '日本' }},
    {{ iso: 'KOR', lon: 127.8, lat: 36.4, label: '韓国' }},
    {{ iso: 'CHN', lon: 108.5, lat: 27.5, label: '中国' }},
    {{ iso: 'VNM', lon: 107.8, lat: 14.5, label: 'ベトナム' }},
    {{ iso: 'THA', lon: 101.2, lat: 15.2, label: 'タイ' }},
    {{ iso: 'MYS', lon: 102.1, lat: 3.9, label: 'マレーシア' }},
    {{ iso: 'IDN', lon: 112.5, lat: -1.8, label: 'インドネシア' }},
    {{ iso: 'PHL', lon: 121.6, lat: 13.0, label: 'フィリピン' }},
    {{ iso: 'MMR', lon: 96.2, lat: 21.3, label: 'ミャンマー' }},
    {{ iso: 'LAO', lon: 102.6, lat: 19.2, label: 'ラオス' }},
    {{ iso: 'KHM', lon: 104.9, lat: 12.6, label: 'カンボジア' }},
    {{ iso: 'IND', lon: 79.0, lat: 22.5, label: 'インド' }},
  ],
  en: [
    {{ iso: 'JPN', lon: 138.2, lat: 36.2, label: 'JAPAN' }},
    {{ iso: 'CHN', lon: 108.5, lat: 27.5, label: 'CHINA' }},
    {{ iso: 'VNM', lon: 107.8, lat: 14.5, label: 'VIETNAM' }},
    {{ iso: 'THA', lon: 101.2, lat: 15.2, label: 'THAILAND' }},
    {{ iso: 'MYS', lon: 102.1, lat: 3.9, label: 'MALAYSIA' }},
    {{ iso: 'IDN', lon: 112.5, lat: -1.8, label: 'INDONESIA' }},
    {{ iso: 'PHL', lon: 121.6, lat: 13.0, label: 'PHILIPPINES' }},
    {{ iso: 'MMR', lon: 96.2, lat: 21.3, label: 'MYANMAR' }},
    {{ iso: 'IND', lon: 79.0, lat: 22.5, label: 'INDIA' }},
  ],
}};
const NEIGHBORS = NEIGHBORS_BY_LANG[CFG.lang] || (CFG.lang === 'vi' ? NEIGHBORS_BY_LANG.vi : NEIGHBORS_BY_LANG.en);

const vnHighlight =
  hiMap.get('VNM') || hiMap.get('VN') || hiMap.get('VIETNAM') || hiMap.get('VIỆT NAM');
const vnIslandColor = vnHighlight
  ? (vnHighlight.color || '#C83E37')
  : (CFG.isDark ? '#38BDF8' : '#C83E37');

const VN_ARCHIPELAGOS_GEOJSON = {{
  type: 'FeatureCollection',
  features: [
    // Quần đảo Hoàng Sa (Việt Nam)
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [112.02, 16.65] }}, properties: {{ cluster: 'hoang_sa', isMain: 1 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [111.55, 16.52] }}, properties: {{ cluster: 'hoang_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [112.34, 16.84] }}, properties: {{ cluster: 'hoang_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [112.70, 16.50] }}, properties: {{ cluster: 'hoang_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [111.20, 15.78] }}, properties: {{ cluster: 'hoang_sa', isMain: 0 }} }},
    // Quần đảo Trường Sa (Việt Nam)
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [114.22, 10.38] }}, properties: {{ cluster: 'truong_sa', isMain: 1 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [111.92, 8.64] }}, properties: {{ cluster: 'truong_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [114.36, 11.43] }}, properties: {{ cluster: 'truong_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [113.84, 9.55] }}, properties: {{ cluster: 'truong_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [115.83, 10.72] }}, properties: {{ cluster: 'truong_sa', isMain: 0 }} }},
    {{ type: 'Feature', geometry: {{ type: 'Point', coordinates: [112.89, 8.86] }}, properties: {{ cluster: 'truong_sa', isMain: 0 }} }},
  ],
}};

const sourcesObj = {{
  countries: {{ type: 'geojson', data: WORLD }},
  graticule: {{ type: 'geojson', data: buildGraticuleGeoJSON() }},
  vn_archipelagos: {{ type: 'geojson', data: VN_ARCHIPELAGOS_GEOJSON }},
  routes: {{ type: 'geojson', data: {{ type: 'FeatureCollection', features: [] }} }},
  routes_solid: {{ type: 'geojson', data: {{ type: 'FeatureCollection', features: [] }} }},
  route_arrows: {{ type: 'geojson', data: {{ type: 'FeatureCollection', features: [] }} }},
  route_tips: {{ type: 'geojson', data: {{ type: 'FeatureCollection', features: [] }} }},
}};
if (CFG.reliefUri) {{
  sourcesObj.relief = {{
    type: 'image',
    url: CFG.reliefUri,
    coordinates: [[-180, 85.051129], [180, 85.051129], [180, -85.051129], [-180, -85.051129]],
  }};
}}

const layersArr = [
  {{
    id: 'ocean-bg',
    type: 'background',
    paint: {{ 'background-color': CFG.oceanCol }},
  }},
  {{
    id: 'graticule-lines',
    type: 'line',
    source: 'graticule',
    paint: {{
      'line-color': CFG.isDark ? '#475569' : '#5E7C8D',
      'line-width': 0.9,
      'line-opacity': 0.24,
      'line-dasharray': [4, 4],
    }},
  }},
  {{
    id: 'countries-coastal-shadow',
    type: 'line',
    source: 'countries',
    paint: {{
      'line-color': CFG.coastalCol,
      'line-width': 7,
      'line-blur': 6,
      'line-opacity': 0.16,
    }},
  }},
  {{
    id: 'countries-fill',
    type: 'fill',
    source: 'countries',
    paint: {{
      'fill-color': ['case', ['==', ['get', '_hi'], 1], ['get', '_hiColor'], CFG.landCol],
      'fill-opacity': ['case', ['==', ['get', '_hi'], 1], (CFG.isDark ? 0.68 : 0.58), 1.0],
    }},
  }},
];
if (CFG.reliefUri) {{
  layersArr.push({{
    id: 'relief-overlay',
    type: 'raster',
    source: 'relief',
    paint: {{
      'raster-opacity': CFG.reliefOpacity,
      'raster-contrast': 0.28,
      'raster-fade-duration': 0,
    }},
  }});
}}
layersArr.push(
  {{
    id: 'countries-border',
    type: 'line',
    source: 'countries',
    paint: {{
      'line-color': ['case', ['==', ['get', '_hi'], 1], (CFG.isDark ? '#CBD5E1' : '#F6F4EF'), CFG.borderCol],
      'line-width': ['case', ['==', ['get', '_hi'], 1], 1.5, 0.85],
      'line-opacity': 0.88,
    }},
  }}
);
if (CFG.showVnIslands) {{
  layersArr.push({{
    id: 'vn-archipelagos-dots',
    type: 'circle',
    source: 'vn_archipelagos',
    paint: {{
      'circle-radius': [
        'interpolate', ['linear'], ['zoom'],
        1.5, ['case', ['==', ['get', 'isMain'], 1], 3.4, 2.4],
        4.0, ['case', ['==', ['get', 'isMain'], 1], 5.2, 3.6],
        7.0, ['case', ['==', ['get', 'isMain'], 1], 6.8, 4.8],
      ],
      'circle-color': vnIslandColor,
      'circle-stroke-color': '#FFFFFF',
      'circle-stroke-width': 1.5,
      'circle-opacity': 0.95,
    }},
  }});
}}
layersArr.push(
  {{
    id: 'routes-casing',
    type: 'line',
    source: 'routes',
    paint: {{
      'line-color': CFG.isDark ? 'rgba(12, 15, 20, 0.65)' : 'rgba(244, 242, 236, 0.72)',
      'line-width': 4.4,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-solid-casing',
    type: 'line',
    source: 'routes_solid',
    paint: {{
      'line-color': CFG.isDark ? 'rgba(12, 15, 20, 0.68)' : 'rgba(244, 242, 236, 0.76)',
      'line-width': 4.6,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-glow',
    type: 'line',
    source: 'routes',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 6,
      'line-blur': 3,
      'line-opacity': 0.10,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-solid-glow',
    type: 'line',
    source: 'routes_solid',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 6,
      'line-blur': 3,
      'line-opacity': 0.12,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-line',
    type: 'line',
    source: 'routes',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 2.5,
      'line-dasharray': [2.4, 1.6],
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-solid-line',
    type: 'line',
    source: 'routes_solid',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 2.7,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'route-arrows-fill',
    type: 'fill',
    source: 'route_arrows',
    paint: {{
      'fill-color': ['get', 'color'],
      'fill-outline-color': CFG.isDark ? '#12151A' : '#F4F2EC',
      'fill-opacity': 0.92,
    }},
  }},
  {{
    id: 'route-tips-glow',
    type: 'circle',
    source: 'route_tips',
    paint: {{
      'circle-radius': 7,
      'circle-color': ['get', 'color'],
      'circle-opacity': 0.15,
    }},
  }},
  {{
    id: 'route-tips-core',
    type: 'circle',
    source: 'route_tips',
    paint: {{
      'circle-radius': 3.5,
      'circle-color': '#F2F0EC',
      'circle-stroke-width': 2.0,
      'circle-stroke-color': ['get', 'color'],
    }},
  }}
);

const styleObj = {{
  version: 8,
  sources: sourcesObj,
  layers: layersArr,
}};

const map = new maplibregl.Map({{
  container: 'map',
  style: styleObj,
  center: CFG.centerStart,
  zoom: CFG.zoomStart,
  pitch: CFG.pitchStart,
  bearing: CFG.bearingStart,
  preserveDrawingBuffer: true,
  fadeDuration: 0,
  interactive: false,
  attributionControl: false,
}});

function addDomMarker(lon, lat, htmlStr, anchor = 'center') {{
  const el = document.createElement('div');
  el.innerHTML = htmlStr;
  const node = el.firstElementChild;
  const mk = new maplibregl.Marker({{ element: node, anchor: anchor }}).setLngLat([lon, lat]).addTo(map);
  return {{ marker: mk, node: node, lon: lon, lat: lat }};
}}

const radarMarkers = [];
const islandMarkers = [];
const neighborMarkers = [];
const countryCalloutMarkers = [];
const routeLabelMarkers = [];

window._mapReady = false;
map.on('load', () => {{
  // Subtle neighbor country/sea labels when not highlighted (hidden at wide zoom < 2.9 to avoid clutter)
  NEIGHBORS.forEach(nb => {{
    if (!hiMap.has(nb.iso)) {{
      neighborMarkers.push(addDomMarker(nb.lon, nb.lat, `<div class="neighbor-lbl">${{nb.label}}</div>`));
    }}
  }});

  countryLabelFeatures.forEach(cf => {{
    const [lon, lat] = cf.geometry.coordinates;
    const cfLbl = String(cf.properties.label || '').trim().toUpperCase();
    const hasMatchingMarker = (CFG.markers || []).some(mk => {{
      const mkLbl = String(mk.label || '').trim().toUpperCase();
      const close = Math.hypot(Number(mk.lon) - lon, Number(mk.lat) - lat) < 1.5;
      return (mkLbl && mkLbl === cfLbl) || close;
    }});
    if (hasMatchingMarker) return;
    const col = cf.properties.color || '#1D4E89';
    const statHtml = cf.properties.stat ? `<span class="marker-stat">${{cf.properties.stat}}</span>` : '';
    const item = addDomMarker(
      lon, lat,
      `<div class="map-marker-wrap"><div class="marker-lbl" style="border-left-color:${{col}}"><span>${{cf.properties.label}}</span>${{statHtml}}</div></div>`
    );
    item.appearAt = Number(cf.properties.appearAt || 0.0);
    countryCalloutMarkers.push(item);
  }});

  CFG.markers.forEach((mk, idx) => {{
    const col = mk.color || CFG.accent;
    const statHtml = mk.stat ? `<span class="marker-stat">${{mk.stat}}</span>` : '';
    const item = addDomMarker(
      Number(mk.lon), Number(mk.lat),
      `<div class="map-marker-wrap"><div class="radar-ring" style="border-color:${{col}}"></div><div class="marker-dot" style="background:${{col}}"></div>${{mk.label ? `<div class="marker-lbl" style="border-left-color:${{col}}"><span>${{mk.label}}</span>${{statHtml}}</div>` : ''}}</div>`
    );
    item.phase = idx * 0.45;
    item.appearAt = Number(mk.appear_at || 0.0);
    radarMarkers.push(item);
  }});

  (CFG.routes || []).forEach(rt => {{
    if (rt.label) {{
      const fullPts = buildArcCoords(rt.from, rt.to, 1.0, rt.arch);
      const midPt = fullPts[Math.floor(fullPts.length * 0.5)] || rt.to;
      const col = rt.color || CFG.accent;
      const item = addDomMarker(
        midPt[0], midPt[1],
        `<div class="route-lbl" style="border-left: 3px solid ${{col}}">${{rt.label}}</div>`
      );
      item.route = rt;
      item.node.style.opacity = '0';
      routeLabelMarkers.push(item);
    }}
  }});

  if (CFG.showVnIslands) {{
    islandMarkers.push(addDomMarker(112.95, 16.65, `<div class="island-lbl">QĐ. Hoàng Sa (VN)</div>`, 'left'));
    islandMarkers.push(addDomMarker(115.15, 10.15, `<div class="island-lbl">QĐ. Trường Sa (VN)</div>`, 'left'));
  }}

  window._mapReady = true;
}});

window.setMapFrame = function(prog, tSec) {{
  const e = easeInOutCubic(prog);
  const cLon = lerp(CFG.centerStart[0], CFG.centerEnd[0], e);
  const cLat = lerp(CFG.centerStart[1], CFG.centerEnd[1], e);
  const z = lerp(CFG.zoomStart, CFG.zoomEnd, e);
  const p = lerp(CFG.pitchStart, CFG.pitchEnd, e);
  const b = lerp(CFG.bearingStart, CFG.bearingEnd, e);

  map.jumpTo({{ center: [cLon, cLat], zoom: z, pitch: p, bearing: b }});

  if (neighborMarkers.length) {{
    neighborMarkers.forEach(nm => {{
      nm.node.style.display = z >= 2.9 ? 'block' : 'none';
    }});
  }}

  if (map.getLayer('countries-fill')) {{
    map.setPaintProperty('countries-fill', 'fill-color', [
      'case',
      ['all', ['==', ['get', '_hi'], 1], ['<=', ['get', '_appearAt'], prog + 0.001]],
      ['get', '_hiColor'],
      CFG.landCol,
    ]);
    map.setPaintProperty('countries-border', 'line-color', [
      'case',
      ['all', ['==', ['get', '_hi'], 1], ['<=', ['get', '_appearAt'], prog + 0.001]],
      (CFG.isDark ? '#CBD5E1' : '#F6F4EF'),
      CFG.borderCol,
    ]);
    map.setPaintProperty('countries-border', 'line-width', [
      'case',
      ['all', ['==', ['get', '_hi'], 1], ['<=', ['get', '_appearAt'], prog + 0.001]],
      1.5,
      0.85,
    ]);
  }}

  countryCalloutMarkers.forEach(cm => {{
    const vis = prog >= (cm.appearAt || 0) ? 1 : 0;
    cm.node.style.opacity = String(vis);
  }});

  // Deterministic radar pulse animation on city markers
  const ts = tSec || 0;
  radarMarkers.forEach(rm => {{
    const vis = prog >= (rm.appearAt || 0) ? 1 : 0;
    rm.node.style.opacity = String(vis);
    const ring = rm.node.querySelector('.radar-ring');
    if (ring) {{
      const ph = ((ts * 0.85 + rm.phase) % 1.0);
      const sc = 1.0 + ph * 2.3;
      const op = (1.0 - ph) * 0.85;
      ring.style.transform = `translate(-50%, -50%) scale(${{sc.toFixed(2)}})`;
      ring.style.opacity = op.toFixed(2);
    }}
  }});

  // Hide island markers only when genuinely outside/clipped at the very edge of viewport
  if (islandMarkers.length) {{
    const bnd = map.getBounds();
    const wSpan = bnd.getEast() - bnd.getWest();
    const hSpan = bnd.getNorth() - bnd.getSouth();
    const minLon = bnd.getWest() + wSpan * 0.02;
    const maxLon = bnd.getEast() - wSpan * 0.02;
    const minLat = bnd.getSouth() + hSpan * 0.02;
    const maxLat = bnd.getNorth() - hSpan * 0.02;
    islandMarkers.forEach(im => {{
      const inside = im.lon >= minLon && im.lon <= maxLon && im.lat >= minLat && im.lat <= maxLat;
      im.node.style.display = inside ? 'block' : 'none';
      if (z < 2.8) {{
        im.node.style.fontSize = '11px';
        im.node.style.padding = '1px 6px';
      }} else {{
        im.node.style.fontSize = '13px';
        im.node.style.padding = '2px 8px';
      }}
    }});
  }}

  if (CFG.routes && CFG.routes.length && map.getSource('routes')) {{
    const dashedFeats = [];
    const solidFeats = [];
    const arrowFeats = [];
    const tipFeats = [];
    const arrowScaleDeg = Math.max(0.14, 3.1 / Math.pow(2, Math.max(0, z - 1.2)));
    CFG.routes.forEach(rt => {{
      const stAt = Number(rt.appear_at || 0.0);
      const localRaw = stAt >= 0.99 ? 1.0 : Math.max(0, Math.min(1, (prog - stAt) / (1.0 - stAt)));
      if (localRaw <= 0.01) return;
      const re = easeInOutCubic(localRaw);
      const coords = buildArcCoords(rt.from, rt.to, Math.max(0.03, re), rt.arch);
      const col = rt.color || CFG.accent;
      const feat = {{
        type: 'Feature',
        properties: {{ color: col }},
        geometry: {{ type: 'LineString', coordinates: coords }},
      }};
      if (String(rt.style || 'dashed').toLowerCase() === 'solid') {{
        solidFeats.push(feat);
      }} else {{
        dashedFeats.push(feat);
      }}
      if (coords.length >= 2) {{
        const tip = coords[coords.length - 1];
        const prev = coords[coords.length - 2];
        if (rt.arrow !== false) {{
          arrowFeats.push({{
            type: 'Feature',
            properties: {{ color: col }},
            geometry: {{ type: 'Polygon', coordinates: [buildArrowHeadPolygon(prev, tip, arrowScaleDeg)] }},
          }});
        }}
        tipFeats.push({{
          type: 'Feature',
          properties: {{ color: col }},
          geometry: {{ type: 'Point', coordinates: tip }},
        }});
      }}
    }});
    map.getSource('routes').setData({{ type: 'FeatureCollection', features: dashedFeats }});
    if (map.getSource('routes_solid')) {{
      map.getSource('routes_solid').setData({{ type: 'FeatureCollection', features: solidFeats }});
    }}
    if (map.getSource('route_arrows')) {{
      map.getSource('route_arrows').setData({{ type: 'FeatureCollection', features: arrowFeats }});
    }}
    if (map.getSource('route_tips')) {{
      map.getSource('route_tips').setData({{ type: 'FeatureCollection', features: tipFeats }});
    }}
    routeLabelMarkers.forEach(rl => {{
      const stAt = Number(rl.route.appear_at || 0.0);
      const localRaw = stAt >= 0.99 ? 1.0 : Math.max(0, Math.min(1, (prog - stAt) / (1.0 - stAt)));
      rl.node.style.opacity = localRaw >= 0.48 ? '1' : '0';
    }});
  }}

  return new Promise(resolve => {{
    map.once('idle', () => resolve(true));
    map.triggerRepaint();
    setTimeout(() => resolve(true), 280);
  }});
}};
</script>
</body>
</html>"""


def _has_active_asyncio_loop() -> bool:
    try:
        asyncio.get_running_loop()
        return True
    except RuntimeError:
        return False


def _iter_map_zoom_rgba_direct(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[bytes]:
    from playwright.sync_api import sync_playwright

    cw, ch = canvas_size
    n_frames = max(2, int(math.ceil(duration_sec * fps)) + 2)
    anim_dur = min(max(1.0, float(spec.get("anim_duration_sec", duration_sec * 0.78))), max(1.0, duration_sec - 0.25))

    html = _build_map_html(spec, canvas_size)

    with sync_playwright() as p:
        browser = launch_headless_browser(p)
        try:
            page = browser.new_page(viewport={"width": cw, "height": ch}, device_scale_factor=1)
            page.set_content(html, wait_until="load")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_function("() => window._mapReady === true", timeout=15000)

            last_hold_rgba: bytes | None = None
            for idx in range(n_frames):
                t = idx / fps
                rem = (n_frames - 1 - idx) / fps
                prog = min(1.0, t / anim_dur)
                if prog >= 1.0 and rem >= 0.20 and (idx % 2 == 1) and last_hold_rgba is not None:
                    yield last_hold_rgba
                    continue

                page.evaluate("async ([pr, ts]) => { await window.setMapFrame(pr, ts); }", [prog, t])
                jpg_bytes = page.screenshot(type="jpeg", quality=96)
                rgba_bytes = Image.open(io.BytesIO(jpg_bytes)).convert("RGBA").tobytes()
                if prog >= 1.0 and rem >= 0.20:
                    last_hold_rgba = rgba_bytes
                yield rgba_bytes
        finally:
            browser.close()


def _validate_map_market_policy(spec: dict[str, Any]) -> None:
    map_standard = str(spec.get("map_standard") or "").strip().lower()
    target_market = str(spec.get("target_market") or spec.get("lang") or "").strip().lower().split("-")[0]
    is_foreign_market = (
        map_standard in ("international", "target_market", "global", "foreign")
        or (bool(target_market) and target_market != "vi")
    )
    if not is_foreign_market and spec.get("show_vn_islands") is False:
        raise ValueError(
            "Không được phép tắt hiển thị Quần đảo Hoàng Sa & Trường Sa "
            "(show_vn_islands=False bị cấm theo quy tắc chủ quyền bản đồ Việt Nam)."
        )


def iter_map_zoom_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    *,
    backend: str = "auto",
) -> Iterator[bytes]:
    """Deterministically renders animated map zoom/route frames as raw RGBA bytes (Zero-Browser Rust fast-path by default)."""
    _validate_map_market_policy(spec)
    selected = (os.environ.get("STUDIO_MAP_BACKEND") or backend or "auto").strip().lower()
    if selected in ("auto", "rust"):
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            yield from iter_rust_map_zoom_rgba(
                spec,
                duration_sec,
                fps=fps,
                canvas_size=canvas_size,
            )
            return

    if not _has_active_asyncio_loop():
        yield from _iter_map_zoom_rgba_direct(spec, duration_sec, fps=fps, canvas_size=canvas_size)
        return

    q: queue.Queue[Any] = queue.Queue(maxsize=4)
    sentinel = object()

    def _worker() -> None:
        try:
            for frame in _iter_map_zoom_rgba_direct(spec, duration_sec, fps=fps, canvas_size=canvas_size):
                q.put(frame)
        except BaseException as exc:
            q.put(exc)
        finally:
            q.put(sentinel)

    th = threading.Thread(target=_worker, daemon=True)
    th.start()
    while True:
        item = q.get()
        if item is sentinel:
            break
        if isinstance(item, BaseException):
            raise item
        yield item
    th.join(timeout=2.0)


def render_map_zoom_mp4(
    spec: dict[str, Any],
    out_mp4: Path,
    *,
    duration_sec: float = 5.0,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> dict[str, Any]:
    """Renders an international/documentary animated map directly to H.264 MP4 (`timescale=30000`) via Rust."""
    _validate_map_market_policy(spec)
    return render_rust_map_mp4(
        spec,
        out_mp4,
        duration_sec=duration_sec,
        fps=fps,
        width=int(canvas_size[0]),
        height=int(canvas_size[1]),
        shutter_angle_deg=shutter_angle_deg,
        shutter_samples=shutter_samples,
    )


def render_map_preview_png(
    spec: dict[str, Any],
    out_png: Path,
    progress: float = 1.0,
    canvas_size: tuple[int, int] = (1920, 1080),
    *,
    backend: str = "auto",
) -> Path:
    _validate_map_market_policy(spec)
    selected = (os.environ.get("STUDIO_MAP_BACKEND") or backend or "auto").strip().lower()
    if selected in ("auto", "rust"):
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            try:
                render_rust_map_still(
                    spec,
                    out_png,
                    progress=progress,
                    width=int(canvas_size[0]),
                    height=int(canvas_size[1]),
                )
                return out_png
            except Exception as exc:
                if selected == "rust":
                    raise
                print(f"[map_animator] rust still fallback to Playwright: {exc}", file=sys.stderr)
    def _run() -> Path:
        from playwright.sync_api import sync_playwright

        cw, ch = canvas_size
        html = _build_map_html(spec, canvas_size)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        with sync_playwright() as p:
            browser = launch_headless_browser(p)
            try:
                page = browser.new_page(viewport={"width": cw, "height": ch}, device_scale_factor=1)
                page.set_content(html, wait_until="load")
                page.evaluate("() => document.fonts.ready")
                page.wait_for_function("() => window._mapReady === true", timeout=15000)
                page.evaluate("async ([pr, ts]) => { await window.setMapFrame(pr, ts); }", [progress, 1.4])
                page.screenshot(path=str(out_png), type="png")
            finally:
                browser.close()
        return out_png

    if not _has_active_asyncio_loop():
        return _run()

    res: list[Any] = []
    err: list[BaseException] = []

    def _w() -> None:
        try:
            res.append(_run())
        except BaseException as exc:
            err.append(exc)

    th = threading.Thread(target=_w, daemon=True)
    th.start()
    th.join()
    if err:
        raise err[0]
    return res[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Documentary Map Zoom Engine Preview")
    parser.add_argument("--spec-json", required=True, help="Path to map_zoom JSON spec")
    parser.add_argument("--out", required=True, help="Output PNG path")
    parser.add_argument("--progress", type=float, default=1.0)
    parser.add_argument("--size", default="1920x1080")
    args = parser.parse_args()

    spec = json.loads(Path(args.spec_json).read_text(encoding="utf-8-sig"))
    w_s, h_s = args.size.lower().split("x")
    p = render_map_preview_png(spec, Path(args.out), progress=args.progress, canvas_size=(int(w_s), int(h_s)))
    print(f"Saved map preview -> {p}")


if __name__ == "__main__":
    main()
