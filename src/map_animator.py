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
import base64
import io
import json
import math
from pathlib import Path
from typing import Any, Iterator

from PIL import Image

from web_graphics import VENDOR_DIR, _font_face_css, _get_grain_data_uri, launch_headless_browser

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
    is_dark = theme == "dark_tactical"

    if is_dark:
        ocean_col = "#091320"
        land_col = "#1A2638"
        border_col = "#3E5474"
        coastal_col = "#02060D"
        grid_col = "rgba(148, 163, 184, 0.16)"
        neighbor_col = "rgba(148, 163, 184, 0.46)"
        relief_opacity = 0.24
        grain_opacity = "0.045"
        badge_bg = "rgba(10, 14, 20, 0.90)"
        badge_fg = "#F8FAFC"
        accent = "#FFD43B"
    else:
        # Johnny Harris / BATTLECRY / Vox warm archival cartography
        ocean_col = "#97BFD4"
        land_col = "#DDD6C2"
        border_col = "#7C7463"
        coastal_col = "#4E6F82"
        grid_col = "rgba(56, 52, 42, 0.14)"
        neighbor_col = "rgba(52, 46, 36, 0.52)"
        relief_opacity = 0.34
        grain_opacity = "0.065"
        badge_bg = "rgba(18, 22, 28, 0.90)"
        badge_fg = "#F8FAFC"
        accent = "#FFD43B"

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

    highlights = list(spec.get("highlights") or [])
    markers = list(spec.get("markers") or [])
    routes = list(spec.get("routes") or [])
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

    kicker = str(spec.get("kicker") or "").strip().upper()
    title = str(spec.get("title") or "").strip()
    date_badge = str(spec.get("date_badge") or "").strip().upper()
    source = str(spec.get("source") or "Natural Earth Shaded Relief").strip()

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
        "markers": markers,
        "routes": routes,
        "showVnIslands": show_vn_islands,
        "lang": html_lang,
    }
    cfg_json = json.dumps(cfg, ensure_ascii=False)
    source_prefix = "地図: " if html_lang == "ja" else ("Map: " if html_lang != "vi" else "Bản đồ: ")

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
  background: radial-gradient(circle at 50% 50%, rgba(0,0,0,0) 54%, rgba(0,0,0,0.40) 100%);
}}
.grain-overlay {{
  position: fixed; inset: 0; pointer-events: none; z-index: 40;
  opacity: {grain_opacity}; mix-blend-mode: overlay;
  background-image: url('{_get_grain_data_uri()}'); background-repeat: repeat;
}}
.hud-top-left {{
  position: absolute; z-index: 20;
  top: {'44px' if is_wide else '170px'};
  left: {'52px' if is_wide else '40px'};
  max-width: {'780px' if is_wide else '960px'};
  pointer-events: none;
  display: flex; flex-direction: column; gap: 10px;
}}
.badge-row {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
.date-pill {{
  background: {badge_bg}; color: {accent};
  border-left: 5px solid {accent};
  padding: 8px 16px; border-radius: 6px;
  font-size: {'20px' if is_wide else '18px'}; font-weight: 900; letter-spacing: 0.06em;
  box-shadow: 0 10px 28px rgba(0,0,0,0.32);
}}
.kicker-pill {{
  background: #C81E2B; color: #FFFFFF;
  padding: 8px 16px; border-radius: 6px;
  font-size: {'20px' if is_wide else '18px'}; font-weight: 900; letter-spacing: 0.06em;
  box-shadow: 0 10px 28px rgba(0,0,0,0.32);
}}
.title-box {{
  background: {badge_bg}; color: {badge_fg};
  padding: 14px 22px; border-radius: 10px;
  border: 1px solid rgba(255,255,255,0.12);
  font-size: {'32px' if is_wide else '28px'}; font-weight: 900; line-height: 1.2;
  box-shadow: 0 14px 36px rgba(0,0,0,0.36);
}}
.source-tag {{
  position: absolute; z-index: 20;
  bottom: {'26px' if is_wide else '150px'};
  left: {'52px' if is_wide else '40px'};
  background: {badge_bg}; color: #CBD5E1;
  padding: 6px 14px; border-radius: 6px;
  font-size: 16px; font-weight: 700;
  pointer-events: none;
}}
.map-marker-wrap {{
  display: flex; flex-direction: column; align-items: center; pointer-events: none;
}}
.radar-ring {{
  position: absolute; top: 9px; left: 50%;
  width: 24px; height: 24px; border-radius: 50%;
  transform: translate(-50%, -50%) scale(1);
  border: 2.5px solid #FFD43B;
  pointer-events: none;
}}
.marker-dot {{
  width: 18px; height: 18px; border-radius: 50%;
  border: 3px solid #FFFFFF;
  box-shadow: 0 0 18px rgba(255, 212, 59, 0.95);
  position: relative; z-index: 2;
}}
.marker-lbl {{
  margin-top: 6px; padding: 4px 12px; border-radius: 6px;
  background: rgba(10, 14, 20, 0.92); color: #F8FAFC;
  border: 1px solid rgba(255, 255, 255, 0.24);
  font-size: {'18px' if is_wide else '17px'}; font-weight: 900; white-space: nowrap;
  box-shadow: 0 6px 18px rgba(0,0,0,0.38);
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
{(
  f'<div class="hud-top-left">'
  f'  <div class="badge-row">'
  f'    {f"<span class=date-pill>{date_badge}</span>" if date_badge else ""}'
  f'    {f"<span class=kicker-pill>{kicker}</span>" if kicker else ""}'
  f'  </div>'
  f'  {f"<div class=title-box>{title}</div>" if title else ""}'
  f'</div>'
) if (date_badge or kicker or title) else ''}
<div class="source-tag">{source_prefix}{source}</div>

<script>
const CFG = {cfg_json};

function easeInOutCubic(x) {{
  x = Math.max(0, Math.min(1, x));
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
}}

function lerp(a, b, t) {{ return a + (b - a) * t; }}

function buildArcCoords(p0, p1, frac, steps = 64) {{
  const n = Math.max(2, Math.floor(steps * Math.max(0.01, Math.min(1, frac))));
  const dx = p1[0] - p0[0];
  const dy = p1[1] - p0[1];
  const dist = Math.hypot(dx, dy);
  const arch = Math.min(8.0, dist * 0.16);
  const pts = [];
  for (let i = 0; i <= n; i++) {{
    const u = i / steps;
    const lon = lerp(p0[0], p1[0], u);
    const lat = lerp(p0[1], p1[1], u) + Math.sin(Math.PI * u) * arch;
    pts.push([lon, lat]);
  }}
  return pts;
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

const WORLD = window.WORLD_GEOJSON || {{ type: 'FeatureCollection', features: [] }};
const hiMap = new Map();
CFG.highlights.forEach(h => {{
  const key = String(h.iso_a3 || h.iso || h.name || '').trim().toUpperCase();
  if (key) hiMap.set(key, h);
}});

const countryLabelFeatures = [];
function approxCentroid(geom) {{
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
  const iso3 = String(props.ISO_A3 || props.ISO_A3_EH || '').toUpperCase();
  const adm = String(props.ADMIN || '').toUpperCase();
  const nm = String(props.NAME || '').toUpperCase();
  const match = hiMap.get(iso3) || hiMap.get(adm) || hiMap.get(nm);
  if (match) {{
    props._hi = 1;
    props._hiColor = match.color || '#C83E37';
    const lbl = String(match.label || props.NAME || '').toUpperCase();
    const ctr = match.label_pos || approxCentroid(f.geometry);
    countryLabelFeatures.push({{
      type: 'Feature',
      geometry: {{ type: 'Point', coordinates: ctr }},
      properties: {{ label: lbl }},
    }});
  }} else {{
    props._hi = 0;
    props._hiColor = CFG.landCol;
  }}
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
      'line-width': 11,
      'line-blur': 7,
      'line-opacity': 0.28,
    }},
  }},
  {{
    id: 'countries-fill',
    type: 'fill',
    source: 'countries',
    paint: {{
      'fill-color': ['case', ['==', ['get', '_hi'], 1], ['get', '_hiColor'], CFG.landCol],
      'fill-opacity': ['case', ['==', ['get', '_hi'], 1], 0.90, 1.0],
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
      'line-color': ['case', ['==', ['get', '_hi'], 1], '#FFFFFF', CFG.borderCol],
      'line-width': ['case', ['==', ['get', '_hi'], 1], 2.5, 1.05],
      'line-opacity': 0.92,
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
    id: 'routes-glow',
    type: 'line',
    source: 'routes',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 11,
      'line-blur': 4,
      'line-opacity': 0.36,
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'routes-line',
    type: 'line',
    source: 'routes',
    paint: {{
      'line-color': ['get', 'color'],
      'line-width': 4.5,
      'line-dasharray': [2, 1.4],
    }},
    layout: {{ 'line-cap': 'round', 'line-join': 'round' }},
  }},
  {{
    id: 'route-tips-glow',
    type: 'circle',
    source: 'route_tips',
    paint: {{
      'circle-radius': 13,
      'circle-color': ['get', 'color'],
      'circle-opacity': 0.35,
    }},
  }},
  {{
    id: 'route-tips-core',
    type: 'circle',
    source: 'route_tips',
    paint: {{
      'circle-radius': 6,
      'circle-color': '#FFFFFF',
      'circle-stroke-width': 2.5,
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
    addDomMarker(
      lon, lat,
      `<div class="map-marker-wrap"><div class="marker-lbl">${{cf.properties.label}}</div></div>`
    );
  }});

  CFG.markers.forEach((mk, idx) => {{
    const col = mk.color || CFG.accent;
    const item = addDomMarker(
      Number(mk.lon), Number(mk.lat),
      `<div class="map-marker-wrap"><div class="radar-ring" style="border-color:${{col}}"></div><div class="marker-dot" style="background:${{col}}"></div>${{mk.label ? `<div class="marker-lbl">${{mk.label}}</div>` : ''}}</div>`
    );
    item.phase = idx * 0.45;
    radarMarkers.push(item);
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

  // Deterministic radar pulse animation on city markers
  const ts = tSec || 0;
  radarMarkers.forEach(rm => {{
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
    const rFeats = [];
    const tipFeats = [];
    CFG.routes.forEach(rt => {{
      const coords = buildArcCoords(rt.from, rt.to, Math.max(0.02, e));
      rFeats.push({{
        type: 'Feature',
        properties: {{ color: rt.color || CFG.accent }},
        geometry: {{ type: 'LineString', coordinates: coords }},
      }});
      if (coords.length) {{
        tipFeats.push({{
          type: 'Feature',
          properties: {{ color: rt.color || CFG.accent }},
          geometry: {{ type: 'Point', coordinates: coords[coords.length - 1] }},
        }});
      }}
    }});
    map.getSource('routes').setData({{ type: 'FeatureCollection', features: rFeats }});
    if (map.getSource('route_tips')) {{
      map.getSource('route_tips').setData({{ type: 'FeatureCollection', features: tipFeats }});
    }}
  }}

  return new Promise(resolve => {{
    map.once('idle', () => resolve(true));
    map.triggerRepaint();
    setTimeout(() => resolve(true), 120);
  }});
}};
</script>
</body>
</html>"""


def iter_map_zoom_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[bytes]:
    """Deterministically renders MapLibre GL animated map zoom/route frames as raw RGBA bytes."""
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
                png_bytes = page.screenshot(type="png")
                rgba_bytes = Image.open(io.BytesIO(png_bytes)).convert("RGBA").tobytes()
                if prog >= 1.0 and rem >= 0.20:
                    last_hold_rgba = rgba_bytes
                yield rgba_bytes
        finally:
            browser.close()


def render_map_preview_png(
    spec: dict[str, Any],
    out_png: Path,
    progress: float = 1.0,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Path:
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
