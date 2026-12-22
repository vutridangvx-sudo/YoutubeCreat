#!/usr/bin/env python3
"""
Broadcast Web Motion Graphics & Animated Chart Engine (`web_graphics.py`)
Powered by Playwright + Local Chrome/Edge + Apache ECharts (Apache-2.0) + Rough.js (MIT) + Local BeVietnamPro Fonts.
100% offline, 100% copyright-free, deterministic frame-by-frame RGBA/RGB rendering for `1920x1080` and `1080x1920`.

Supported animated chart modes:
  1. `bar_chart`       — Vertical or horizontal staggered animated bar comparison with highlight bar & ticking values
  2. `line_chart`      — Multi-series progressive left-to-right animated line + gradient area + milestone markers
  3. `sankey_flow`     — Animated multi-stage money/resource Sankey flow diagram (Vox / Economist style)
  4. `donut_breakdown` — Animated sweeping ring/donut breakdown with center hero stat & clean legend

Supported themes:
  - `dark_editorial`      (default full-frame Obsidian Ink + Amber Gold + Warm Coral)
  - `parchment`           (CD Media / Vox warm kraft paper + Rough.js hand-drawn underline accent)
  - `transparent_overlay` (RGBA transparent alpha glass card composited OVER live moving B-roll!)
"""

from __future__ import annotations

import argparse
import atexit
import base64
import io
import json
import math
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Iterator

import numpy as np
from PIL import Image

from rust_render_bridge import (
    RUST_NATIVE_CHART_MODES,
    is_rust_render_ready,
    iter_rust_chart_rgba,
    render_rust_chart_media,
    render_rust_chart_still,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
GRAPHICS_DIR = ROOT_DIR / "assets" / "graphics"
VENDOR_DIR = GRAPHICS_DIR / "vendor"
ICONS_DIR = GRAPHICS_DIR / "icons"
FONT_DIR = ROOT_DIR / "assets" / "fonts"

WEB_CHART_MODES = frozenset({"bar_chart", "line_chart", "sankey_flow", "donut_breakdown"})


def is_web_chart_mode(mode: str) -> bool:
    return (mode or "").strip().lower() in WEB_CHART_MODES


def is_full_canvas_web_chart(spec: dict[str, Any] | None) -> bool:
    if not isinstance(spec, dict) or not spec:
        return False
    mode = str(spec.get("mode") or spec.get("type") or "").strip().lower()
    if mode not in WEB_CHART_MODES:
        return False
    theme = str(spec.get("theme") or "dark_editorial").strip().lower()
    return theme != "transparent_overlay"


def launch_headless_browser(playwright_obj: Any) -> Any:
    """Launches system Chrome -> Edge -> bundled Chromium with deterministic GPU/WebGL flags."""
    launch_args = [
        "--disable-gpu-sandbox",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
        "--use-gl=angle",
        "--allow-file-access-from-files",
        "--font-render-hinting=none",
    ]
    for channel in ("chrome", "msedge", None):
        try:
            if channel:
                return playwright_obj.chromium.launch(channel=channel, headless=True, args=launch_args)
            return playwright_obj.chromium.launch(headless=True, args=launch_args)
        except Exception:
            continue
    raise RuntimeError("No Chromium/Chrome/Edge browser available for Playwright rendering.")


class _PersistentBrowserPool:
    """Thread-local persistent Playwright + Chromium pool to eliminate cold-start overhead per chart."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._local = threading.local()
        self._all_handles: list[tuple[Any, Any]] = []

    def get_playwright(self) -> Any:
        pw = getattr(self._local, "pw", None)
        if pw is not None:
            return pw
        from playwright.sync_api import sync_playwright

        pw = sync_playwright().start()
        self._local.pw = pw
        with self._lock:
            self._all_handles.append((pw, None))
        return pw

    def get_browser(self) -> Any:
        browser = getattr(self._local, "browser", None)
        if browser is not None:
            try:
                if browser.is_connected():
                    return browser
            except Exception:
                pass
        pw = self.get_playwright()
        browser = launch_headless_browser(pw)
        self._local.browser = browser
        with self._lock:
            self._all_handles.append((None, browser))
        return browser

    def close_all(self) -> None:
        with self._lock:
            handles = list(self._all_handles)
            self._all_handles.clear()
        for pw, browser in reversed(handles):
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            if pw is not None:
                try:
                    pw.stop()
                except Exception:
                    pass
        try:
            self._local.browser = None
            self._local.pw = None
        except Exception:
            pass


_BROWSER_POOL = _PersistentBrowserPool()
atexit.register(_BROWSER_POOL.close_all)


def close_shared_browser() -> None:
    """Explicitly close pooled headless Chromium instances."""
    _BROWSER_POOL.close_all()


def probe_webcodecs_support() -> dict[str, Any]:
    """Probe local headless Chromium for WebCodecs VideoEncoder & hardware acceleration support."""
    browser = _BROWSER_POOL.get_browser()
    page = browser.new_page(viewport={"width": 320, "height": 180})
    try:
        res = page.evaluate(
            """async () => {
                const hasVideoEncoder = typeof VideoEncoder !== 'undefined';
                const hasOffscreenCanvas = typeof OffscreenCanvas !== 'undefined';
                const hasWebGPU = typeof navigator !== 'undefined' && 'gpu' in navigator;
                const codecs = {};
                if (hasVideoEncoder && typeof VideoEncoder.isConfigSupported === 'function') {
                    for (const [label, codec] of [
                        ['avc_h264', 'avc1.42001E'],
                        ['vp9', 'vp09.00.10.08'],
                        ['av1', 'av01.0.04M.08'],
                    ]) {
                        try {
                            const sup = await VideoEncoder.isConfigSupported({
                                codec, width: 1280, height: 720, framerate: 30, bitrate: 3000000
                            });
                            codecs[label] = Boolean(sup && sup.supported);
                        } catch (e) {
                            codecs[label] = false;
                        }
                    }
                }
                return {
                    webcodecs_available: hasVideoEncoder,
                    offscreen_canvas: hasOffscreenCanvas,
                    webgpu_api: hasWebGPU,
                    codecs,
                };
            }"""
        )
        return dict(res or {})
    finally:
        page.close()


_FONT_CSS_CACHE: str | None = None
_GRAIN_URI_CACHE: str | None = None


def _get_grain_data_uri() -> str:
    """Tiny tileable 256x256 monochrome film grain PNG (zero per-frame SVG feTurbulence CPU overhead!)."""
    global _GRAIN_URI_CACHE
    if _GRAIN_URI_CACHE is None:
        rng = np.random.default_rng(2026)
        noise = np.clip(128 + rng.normal(0, 28, size=(256, 256)), 0, 255).astype(np.uint8)
        im = Image.fromarray(noise, mode="L")
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        _GRAIN_URI_CACHE = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return _GRAIN_URI_CACHE


def _font_face_css() -> str:
    global _FONT_CSS_CACHE
    if _FONT_CSS_CACHE is not None:
        return _FONT_CSS_CACHE
    rules: list[str] = []
    bvp_black = FONT_DIR / "BeVietnamPro-Black.ttf"
    bvp_eb = FONT_DIR / "BeVietnamPro-ExtraBold.ttf"
    if bvp_black.exists():
        b64 = base64.b64encode(bvp_black.read_bytes()).decode("ascii")
        rules.append(
            f"@font-face {{ font-family: 'BeVietnamPro'; font-weight: 900; src: url('data:font/ttf;base64,{b64}') format('truetype'); }}"
        )
    if bvp_eb.exists():
        b64 = base64.b64encode(bvp_eb.read_bytes()).decode("ascii")
        rules.append(
            f"@font-face {{ font-family: 'BeVietnamPro'; font-weight: 700 800; src: url('data:font/ttf;base64,{b64}') format('truetype'); }}"
        )
    _FONT_CSS_CACHE = "\n".join(rules)
    return _FONT_CSS_CACHE


def _read_vendor_js(filename: str) -> str:
    p = VENDOR_DIR / filename
    if not p.exists():
        raise FileNotFoundError(f"Missing vendored graphics library: {p}")
    return p.read_text(encoding="utf-8")


def _load_icon_svg(icon_name: str, color: str = "#FFD43B", size: int = 28) -> str:
    if not icon_name:
        return ""
    p = ICONS_DIR / f"{icon_name.strip().lower()}.svg"
    if not p.exists():
        return ""
    svg = p.read_text(encoding="utf-8")
    svg = svg.replace('width="24"', f'width="{size}"').replace('height="24"', f'height="{size}"')
    svg = svg.replace('stroke="currentColor"', f'stroke="{color}"')
    return svg


def _build_chart_html(spec: dict[str, Any], canvas_size: tuple[int, int]) -> str:
    cw, ch = canvas_size
    is_wide = cw > ch
    mode = str(spec.get("mode") or spec.get("type") or "bar_chart").strip().lower()
    theme = str(spec.get("theme") or "dark_editorial").strip().lower()
    title = str(spec.get("title") or "").strip()
    subtitle = str(spec.get("subtitle") or "").strip()
    kicker = str(spec.get("kicker") or "").strip().upper()
    source = str(spec.get("source") or spec.get("source_note") or "").strip()
    icon_name = str(spec.get("icon") or "").strip()
    hero_stat = str(spec.get("hero_stat") or "").strip()
    hero_label = str(spec.get("hero_label") or "").strip().upper()
    mkt = str(spec.get("target_market") or spec.get("lang") or "vi").strip().lower().split("-")[0]
    locale_str = "ja-JP" if mkt == "ja" else ("en-US" if mkt != "vi" else "vi-VN")
    source_prefix = "出典: " if mkt == "ja" else ("Source: " if mkt != "vi" else "Nguồn: ")

    is_parchment = theme == "parchment"
    is_transparent = theme == "transparent_overlay"

    if is_parchment:
        bg_css = "background: radial-gradient(circle at 50% 45%, #F2E7D2 0%, #DFCEAE 100%);"
        card_css = (
            "background: rgba(252, 248, 238, 0.78); border: 2px solid rgba(40, 34, 26, 0.16); "
            "box-shadow: 0 24px 64px rgba(48, 36, 20, 0.15), inset 0 1px 0 rgba(255, 255, 255, 0.75);"
        )
        dot_grid_css = "background-image: radial-gradient(rgba(60, 48, 34, 0.09) 1px, transparent 1px); background-size: 26px 26px;"
        grain_opacity = "0.07"
        text_main = "#18181B"
        text_muted = "#524C42"
        accent = "#C81E2B"
        accent2 = "#1D4ED8"
        grid_line = "rgba(40, 34, 26, 0.13)"
        hero_bg = "rgba(200, 30, 43, 0.10)"
        hero_border = "rgba(200, 30, 43, 0.34)"
    elif is_transparent:
        bg_css = "background: transparent;"
        card_css = (
            "background: rgba(20, 20, 19, 0.94); border: 1px solid #4A463E; "
            "border-top: 4px solid #D8A23A; "
            "box-shadow: 0 24px 64px rgba(0, 0, 0, 0.56);"
        )
        dot_grid_css = ""
        grain_opacity = "0.035"
        text_main = "#EDE9DF"
        text_muted = "#A49F95"
        accent = "#D8A23A"
        accent2 = "#767269"
        grid_line = "rgba(237, 233, 223, 0.12)"
        hero_bg = "rgba(216, 162, 58, 0.12)"
        hero_border = "rgba(216, 162, 58, 0.42)"
    else:
        bg_css = "background: #0D1117;"
        card_css = (
            "background: #161B22; border: 1.5px solid #30363D; "
            "border-top: 6px solid #D8A23A; "
            "box-shadow: 0 28px 64px rgba(0, 0, 0, 0.58);"
        )
        dot_grid_css = ""
        grain_opacity = "0.025"
        text_main = "#F6F8FA"
        text_muted = "#C9D1D9"
        accent = "#F0BD4F"
        accent2 = "#58A6FF"
        grid_line = "rgba(240, 246, 252, 0.14)"
        hero_bg = "rgba(240, 189, 79, 0.14)"
        hero_border = "rgba(240, 189, 79, 0.48)"

    pad_outer = (
        ("46px 72px" if is_wide else "185px 38px 465px 38px")
        if not is_transparent
        else ("72px 110px" if is_wide else "235px 44px 475px 44px")
    )
    icon_svg = _load_icon_svg(icon_name, color=accent, size=34 if is_wide else 30)

    echarts_js = _read_vendor_js("echarts.min.js")
    rough_js = _read_vendor_js("rough.js") if is_parchment else ""

    payload = {
        "mode": mode,
        "theme": theme,
        "isWide": is_wide,
        "textMain": text_main,
        "textMuted": text_muted,
        "accent": accent,
        "accent2": accent2,
        "gridLine": grid_line,
        "locale": locale_str,
        "spec": spec,
    }
    payload_json = json.dumps(payload, ensure_ascii=False)

    ambient_html = (
        '<div class="ambient-warm"></div>'
        if (is_parchment and not is_transparent)
        else ""
    )
    hero_html = (
        f'<div class="hero-kpi">'
        f'  <div class="hero-val">{hero_stat}</div>'
        f'  {f"<div class=hero-lbl>{hero_label}</div>" if hero_label else ""}'
        f'</div>'
        if hero_stat
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="{mkt or 'vi'}">
<head>
<meta charset="utf-8" />
<style>
{_font_face_css()}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {cw}px; height: {ch}px; overflow: hidden;
  {bg_css}
  font-family: 'BeVietnamPro', 'Yu Gothic', 'Meiryo', 'Segoe UI', system-ui, sans-serif;
  color: {text_main};
  -webkit-font-smoothing: antialiased;
  position: relative;
}}
.bg-grid {{
  position: absolute; inset: 0; pointer-events: none; {dot_grid_css}
}}
.ambient-warm {{
  position: absolute; inset: 0; pointer-events: none;
  background: radial-gradient(circle at 82% 18%, rgba(200, 30, 43, 0.06) 0%, transparent 50%);
}}
.grain-overlay {{
  position: fixed; inset: 0; pointer-events: none; z-index: 50;
  opacity: {grain_opacity}; mix-blend-mode: overlay;
  background-image: url('{_get_grain_data_uri()}'); background-repeat: repeat;
}}
.stage {{
  width: 100%; height: 100%;
  padding: {pad_outer};
  display: flex; flex-direction: column;
  position: relative; z-index: 2;
  transform-origin: center center;
}}
.card {{
  flex: 1;
  border-radius: 2px;
  padding: {'40px 54px 28px 54px' if is_wide else '36px 34px 26px 34px'};
  display: flex; flex-direction: column;
  position: relative; overflow: hidden;
  {card_css}
}}
.header {{
  display: flex; align-items: flex-start; justify-content: space-between;
  gap: 24px; margin-bottom: {'20px' if is_wide else '22px'};
  padding-bottom: 14px;
  position: relative;
}}
.header-left {{ flex: 1; min-width: 0; }}
.hero-kpi {{
  flex-shrink: 0;
  background: {hero_bg};
  border: 1px solid {hero_border};
  border-radius: 2px;
  padding: {'12px 22px' if is_wide else '10px 16px'};
  text-align: right;
}}
.hero-val {{
  font-size: {'40px' if is_wide else '30px'}; font-weight: 900; line-height: 1.05;
  color: {accent}; letter-spacing: -0.02em;
}}
.hero-lbl {{
  margin-top: 4px; font-size: {'14px' if is_wide else '13px'}; font-weight: 800;
  color: {text_muted}; letter-spacing: 0.08em;
}}
.kicker-row {{
  display: flex; align-items: center; gap: 10px; margin-bottom: 10px;
}}
.kicker-pill {{
  display: inline-block; padding: 6px 16px; border-radius: 3px;
  background: {accent}; color: {'#FFFFFF' if is_parchment else '#111620'};
  font-size: {'19px' if is_wide else '24px'}; font-weight: 900; letter-spacing: 0.06em;
}}
.title {{
  font-size: {'42px' if is_wide else '46px'}; font-weight: 900; line-height: 1.18;
  color: {text_main}; letter-spacing: -0.01em;
}}
.subtitle {{
  margin-top: 10px; font-size: {'22px' if is_wide else '28px'}; font-weight: 700;
  color: {text_muted};
}}
.chart-wrap {{
  flex: 1; width: 100%; position: relative; min-height: 0;
}}
#chart {{ width: 100%; height: 100%; }}
#rough-accent {{
  position: absolute; top: 0; left: 0; width: 100%; height: 100%; pointer-events: none; z-index: 4;
}}
.footer {{
  margin-top: 14px; display: flex; justify-content: space-between; align-items: center;
  font-size: {'18px' if is_wide else '23px'}; font-weight: 700; color: {text_muted};
}}
.center-stat {{
  position: absolute; left: 50%; top: 50%; transform: translate(-50%, -50%);
  text-align: center; pointer-events: none; display: none;
}}
.center-val {{
  font-size: {'64px' if is_wide else '54px'}; font-weight: 900; color: {accent}; line-height: 1.05;
}}
.center-lbl {{
  margin-top: 6px; font-size: {'20px' if is_wide else '18px'}; font-weight: 800;
  color: {text_main}; text-transform: uppercase; letter-spacing: 0.05em;
}}
</style>
<script>{echarts_js}</script>
<script>{rough_js}</script>
</head>
<body>
<div class="bg-grid"></div>
{ambient_html}
<div class="grain-overlay"></div>
<div class="stage" id="stage">
  <div class="card" id="card">
    <svg id="rough-accent"></svg>
    <div class="header" id="card-header">
      <div class="header-left">
        {'<div class="kicker-row">' + (f'<span>{icon_svg}</span>' if icon_svg else '') + (f'<span class="kicker-pill">{kicker}</span>' if kicker else '') + '</div>' if (kicker or icon_svg) else ''}
        {f'<div class="title">{title}</div>' if title else ''}
        {f'<div class="subtitle">{subtitle}</div>' if subtitle else ''}
      </div>
      {hero_html}
    </div>
    <div class="chart-wrap">
      <div id="chart"></div>
      <div class="center-stat" id="center-stat">
        <div class="center-val" id="center-val"></div>
        <div class="center-lbl" id="center-lbl"></div>
      </div>
    </div>
    {f'<div class="footer"><span>{source_prefix}{source}</span><span></span></div>' if source else ''}
  </div>
</div>
<script>
const CFG = {payload_json};
const S = CFG.spec;
const chart = echarts.init(document.getElementById('chart'), null, {{ renderer: 'svg' }});
const palette = S.colors || (CFG.theme === 'parchment'
  ? ['#C81E2B', '#1D4ED8', '#0F766E', '#B45309', '#4B5563']
  : ['#D8A23A', '#767269', '#C84B31', '#A49F95', '#EDE9DF', '#5E5A52']);

function easeOutCubic(x) {{ x = Math.max(0, Math.min(1, x)); return 1 - Math.pow(1 - x, 3); }}
function easeOutQuart(x) {{ x = Math.max(0, Math.min(1, x)); return 1 - Math.pow(1 - x, 4); }}

function niceAxisMax(rawMax) {{
  const v = Math.max(1e-6, Number(rawMax) * 1.12);
  const exp = Math.floor(Math.log10(v));
  const pow = Math.pow(10, exp);
  const f = v / pow;
  let nice;
  if (f <= 1.0) nice = 1.0;
  else if (f <= 1.2) nice = 1.2;
  else if (f <= 1.5) nice = 1.5;
  else if (f <= 2.0) nice = 2.0;
  else if (f <= 2.5) nice = 2.5;
  else if (f <= 3.0) nice = 3.0;
  else if (f <= 4.0) nice = 4.0;
  else if (f <= 5.0) nice = 5.0;
  else if (f <= 6.0) nice = 6.0;
  else if (f <= 8.0) nice = 8.0;
  else nice = 10.0;
  return nice * pow;
}}

function fmtVal(v, dec, pre, suf) {{
  const d = (dec === undefined || dec === null) ? 1 : Number(dec);
  const loc = CFG.locale || 'vi-VN';
  let s;
  if (d <= 0) {{
    s = Math.round(v).toLocaleString(loc);
  }} else {{
    s = Number(v).toLocaleString(loc, {{ minimumFractionDigits: d, maximumFractionDigits: d }});
  }}
  return (pre || '') + s + (suf || '');
}}

if (CFG.theme === 'parchment' && window.rough) {{
  const svg = document.getElementById('rough-accent');
  const cardEl = document.getElementById('card');
  const hdrEl = document.getElementById('card-header');
  const cRect = cardEl.getBoundingClientRect();
  const hRect = hdrEl.getBoundingClientRect();
  svg.setAttribute('viewBox', `0 0 ${{cRect.width}} ${{cRect.height}}`);
  const yLine = Math.max(40, (hRect.bottom - cRect.top) - 2);
  const x0 = hRect.left - cRect.left;
  const x1 = Math.min(cRect.width - 54, x0 + Math.max(420, (hRect.width) * 0.56));
  const rc = rough.svg(svg);
  svg.appendChild(rc.line(x0, yLine, x1, yLine, {{ stroke: '#C81E2B', strokeWidth: 3.5, roughness: 1.6 }}));
}}

window.renderFrame = function(prog, tSec, totalDur) {{
  const card = document.getElementById('card');
  const stage = document.getElementById('stage');
  const pIn = easeOutCubic(tSec / 0.30);
  const rem = Math.max(0, totalDur - tSec);
  const fadeOut = rem < 0.24 ? Math.max(0, rem / 0.24) : 1.0;
  card.style.opacity = String(pIn * fadeOut);
  card.style.transform = 'translateY(' + ((1 - pIn) * 20).toFixed(1) + 'px)';
  if (S.micro_drift !== false && CFG.theme !== 'transparent_overlay') {{
    const drift = 1.0 + 0.020 * Math.min(1.0, Math.max(0.0, tSec / Math.max(1.0, totalDur)));
    stage.style.transform = 'scale(' + drift.toFixed(5) + ')';
  }}

  const mode = CFG.mode;
  const dec = S.decimals !== undefined ? S.decimals : 1;
  const pre = S.prefix || '';
  const suf = S.suffix || (S.unit ? String(S.unit) : '');
  const fontSz = CFG.isWide ? 24 : 30;

  if (mode === 'bar_chart') {{
    let items = S.items || S.data || [];
    if ((!items || items.length === 0) && Array.isArray(S.labels) && Array.isArray(S.values)) {{
      items = S.labels.map((lbl, idx) => ({{
        label: String(lbl ?? ''),
        value: Number(S.values[idx] ?? 0),
        highlight: idx === S.labels.length - 1,
      }}));
    }}
    const labels = items.map(it => String(it.label || it.name || ''));
    const vals = items.map(it => Number(it.value || 0));
    const maxV = niceAxisMax(Math.max(...vals, 1));
    const horiz = (S.orientation || 'vertical') === 'horizontal';
    const hiIdx = (S.highlight_index !== undefined && S.highlight_index !== null) ? Number(S.highlight_index) : -1;
    const hiLabel = String(S.highlight_label || '').toLowerCase();

    const curData = items.map((it, i) => {{
      const stagger = i * (0.28 / Math.max(1, items.length));
      const lp = easeOutQuart((prog - stagger) / Math.max(0.25, 1.0 - stagger));
      const v = Number(it.value || 0) * lp;
      const isHi = (i === hiIdx) || (hiLabel && String(it.label || '').toLowerCase().includes(hiLabel)) || Boolean(it.highlight);
      let fillCol;
      if (it.color) {{
        fillCol = it.color;
      }} else if (isHi) {{
        fillCol = new echarts.graphic.LinearGradient(horiz ? 0 : 0, horiz ? 0 : 1, horiz ? 1 : 0, 0, [
          {{ offset: 0, color: CFG.theme === 'parchment' ? '#B91C1C' : '#F59E0B' }},
          {{ offset: 1, color: CFG.theme === 'parchment' ? '#EF4444' : '#FFE066' }},
        ]);
      }} else {{
        fillCol = new echarts.graphic.LinearGradient(horiz ? 0 : 0, horiz ? 0 : 1, horiz ? 1 : 0, 0, [
          {{ offset: 0, color: CFG.theme === 'parchment' ? '#334155' : '#334155' }},
          {{ offset: 1, color: CFG.theme === 'parchment' ? '#475569' : '#64748B' }},
        ]);
      }}
      return {{
        value: v,
        itemStyle: {{
          color: fillCol,
          borderRadius: horiz ? [0, 10, 10, 0] : [10, 10, 0, 0],
          shadowBlur: isHi ? 22 : 0,
          shadowColor: isHi ? (CFG.theme === 'parchment' ? 'rgba(200,30,43,0.45)' : 'rgba(255,212,59,0.55)') : 'transparent',
          borderColor: isHi ? 'rgba(255,255,255,0.45)' : 'rgba(255,255,255,0.08)',
          borderWidth: isHi ? 1.5 : 1,
        }},
      }};
    }});

    const catAxis = {{
      type: 'category',
      data: labels,
      inverse: horiz,
      axisLine: {{ lineStyle: {{ color: CFG.gridLine, width: 2 }} }},
      axisTick: {{ show: false }},
      axisLabel: {{ color: CFG.textMain, fontSize: fontSz, fontWeight: 800, fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI', margin: 14 }},
    }};
    const valAxis = {{
      type: 'value',
      max: maxV,
      splitNumber: 5,
      splitLine: {{ lineStyle: {{ color: CFG.gridLine, type: 'dashed' }} }},
      axisLabel: {{ color: CFG.textMuted, fontSize: fontSz - 4, fontWeight: 700, formatter: v => fmtVal(v, 0, pre, suf) }},
    }};

    chart.setOption({{
      animation: false,
      grid: {{ containLabel: true, left: 24, right: horiz ? (CFG.isWide ? 150 : 135) : 40, top: 36, bottom: 24 }},
      xAxis: horiz ? valAxis : catAxis,
      yAxis: horiz ? catAxis : valAxis,
      series: [{{
        type: 'bar',
        barMaxWidth: horiz ? (CFG.isWide ? 56 : 74) : 86,
        data: curData,
        label: {{
          show: true,
          position: horiz ? 'right' : 'top',
          distance: 14,
          color: CFG.textMain,
          fontSize: CFG.isWide ? (fontSz + 2) : (fontSz + 8),
          fontWeight: 900,
          fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI',
          formatter: p => fmtVal(p.value, dec, pre, suf),
        }},
      }}],
    }}, true);
  }} else if (mode === 'line_chart') {{
    const xLabels = S.x_labels || S.labels || [];
    const seriesIn = S.series || [];
    const nPts = Math.max(2, xLabels.length);
    const allVals = seriesIn.flatMap(sr => (sr.values || []).map(Number));
    const yMin = S.y_min !== undefined ? Number(S.y_min) : Math.min(0, ...allVals);
    const yMax = S.y_max !== undefined ? Number(S.y_max) : niceAxisMax(Math.max(...allVals, 1));

    const pDraw = easeOutCubic(prog);
    const exactPos = pDraw * (nPts - 1);
    const fullIdx = Math.floor(exactPos);
    const frac = exactPos - fullIdx;

    const milestones = (S.milestones || []).map(ms => {{
      const xIdx = xLabels.findIndex(lbl => String(lbl) === String(ms.x));
      if (xIdx < 0) return null;
      return {{
        xAxis: xIdx,
        lineStyle: {{ color: ms.color || '#FF7B54', width: 2.5, type: 'dashed' }},
        label: {{
          show: exactPos >= xIdx,
          formatter: String(ms.label || ''),
          position: 'insideEndTop',
          color: '#FFFFFF',
          backgroundColor: ms.color || '#FF7B54',
          padding: [5, 11],
          borderRadius: 6,
          fontSize: fontSz - 5,
          fontWeight: 800,
          fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI',
        }},
      }};
    }}).filter(Boolean);

    const ecSeries = seriesIn.map((sr, sIdx) => {{
      const col = sr.color || palette[sIdx % palette.length];
      const sName = sr.name || ('Chuỗi ' + (sIdx + 1));
      const raw = (sr.values || []).map(Number);
      const pts = [];
      for (let i = 0; i < nPts; i++) {{
        if (i <= fullIdx) {{
          pts.push([i, raw[i]]);
        }} else if (i === fullIdx + 1 && frac > 0.005) {{
          const interp = raw[fullIdx] + (raw[i] - raw[fullIdx]) * frac;
          pts.push([exactPos, interp]);
        }}
      }}
      const lastPt = pts.length ? pts[pts.length - 1] : null;
      return {{
        name: sName,
        type: 'line',
        smooth: S.smooth !== false ? 0.25 : false,
        showSymbol: false,
        lineStyle: {{ color: col, width: 6, shadowBlur: 10, shadowColor: col + '44' }},
        itemStyle: {{ color: col }},
        areaStyle: sIdx === 0 ? {{
          color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
            {{ offset: 0, color: col + '44' }},
            {{ offset: 1, color: col + '02' }},
          ]),
        }} : undefined,
        data: pts,
        markLine: (sIdx === 0 && milestones.length) ? {{
          symbol: ['none', 'none'],
          silent: true,
          data: milestones,
        }} : undefined,
        markPoint: lastPt ? {{
          symbol: 'circle',
          symbolSize: 16,
          itemStyle: {{ color: col, borderColor: '#FFFFFF', borderWidth: 3 }},
          label: {{
            show: true, position: 'right', distance: 12,
            color: '#FFFFFF', fontSize: fontSz - 2, fontWeight: 900,
            fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI',
            backgroundColor: col,
            padding: [6, 12], borderRadius: 8,
            formatter: () => sName + ' · ' + fmtVal(lastPt[1], dec, pre, suf),
          }},
          data: [{{ coord: lastPt }}],
        }} : undefined,
      }};
    }});

    chart.setOption({{
      animation: false,
      grid: {{ left: 96, right: CFG.isWide ? 265 : 210, top: 38, bottom: 54 }},
      xAxis: {{
        type: 'value',
        min: 0, max: nPts - 1, interval: 1,
        splitLine: {{ show: false }},
        axisLine: {{ lineStyle: {{ color: CFG.gridLine, width: 2 }} }},
        axisLabel: {{
          color: CFG.textMain, fontSize: fontSz - 2, fontWeight: 800, margin: 14,
          formatter: idx => xLabels[Math.round(idx)] || '',
        }},
      }},
      yAxis: {{
        type: 'value', min: yMin, max: yMax, splitNumber: 5,
        splitLine: {{ lineStyle: {{ color: CFG.gridLine, type: 'dashed' }} }},
        axisLabel: {{ color: CFG.textMuted, fontSize: fontSz - 4, fontWeight: 700, formatter: v => fmtVal(v, 0, pre, suf) }},
      }},
      series: ecSeries,
    }}, true);
  }} else if (mode === 'sankey_flow') {{
    const nodesIn = (S.nodes || []).map((nd, i) => ({{
      name: nd.name,
      itemStyle: {{ color: nd.color || palette[i % palette.length], borderRadius: 6 }},
    }}));
    const linksIn = (S.links || []).map(lk => ({{
      source: lk.source,
      target: lk.target,
      value: Math.max(0.01, Number(lk.value || 1) * easeOutCubic(prog)),
    }}));
    const linkAlpha = 0.08 + 0.48 * easeOutCubic(prog);

    chart.setOption({{
      animation: false,
      series: [{{
        type: 'sankey',
        left: 20, right: CFG.isWide ? 360 : 230, top: 20, bottom: 20,
        nodeWidth: 28, nodeGap: 22,
        draggable: false,
        data: nodesIn,
        links: linksIn,
        lineStyle: {{ color: 'gradient', curveness: 0.48, opacity: linkAlpha }},
        label: {{
          color: CFG.textMain,
          fontSize: fontSz - 2,
          fontWeight: 800,
          fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI',
          formatter: p => p.name + ' (' + fmtVal(p.value, dec, pre, suf) + ')',
        }},
      }}],
    }}, true);
  }} else if (mode === 'donut_breakdown') {{
    const items = S.items || S.data || [];
    const pSweep = easeOutQuart(prog);
    const totalVal = items.reduce((a, b) => a + Number(b.value || 0), 0) || 1;
    const revealed = totalVal * pSweep;
    let acc = 0;
    const sliceData = [];
    items.forEach((it, i) => {{
      const v = Number(it.value || 0);
      const take = Math.max(0, Math.min(v, revealed - acc));
      acc += v;
      sliceData.push({{
        name: String(it.label || it.name || ''),
        value: take,
        itemStyle: {{
          color: it.color || palette[i % palette.length],
          borderColor: CFG.theme === 'parchment' ? '#EFE4CE' : '#0A0E14',
          borderWidth: 4,
        }},
      }});
    }});
    if (revealed < totalVal) {{
      sliceData.push({{
        name: '__rem__',
        value: totalVal - revealed,
        itemStyle: {{ color: 'rgba(148,163,184,0.12)', borderWidth: 0 }},
        label: {{ show: false }},
        labelLine: {{ show: false }},
      }});
    }}

    const cs = document.getElementById('center-stat');
    if (S.center_value || S.center_label) {{
      cs.style.display = 'block';
      document.getElementById('center-val').textContent = S.center_value || '';
      document.getElementById('center-lbl').textContent = S.center_label || '';
    }}

    chart.setOption({{
      animation: false,
      series: [{{
        type: 'pie',
        radius: ['52%', '78%'],
        center: ['50%', '50%'],
        startAngle: 90,
        avoidLabelOverlap: true,
        data: sliceData,
        label: {{
          show: pSweep > 0.25,
          color: CFG.textMain,
          fontSize: fontSz,
          fontWeight: 800,
          fontFamily: 'BeVietnamPro, Yu Gothic, Meiryo, Segoe UI',
          formatter: p => p.name === '__rem__' ? '' : (p.name + '\\n' + fmtVal(p.value, dec, pre, suf)),
        }},
        labelLine: {{ length: 24, length2: 28, lineStyle: {{ width: 2.5 }} }},
      }}],
    }}, true);
  }}
}};
</script>
</body>
</html>"""


def iter_web_chart_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    *,
    use_browser_pool: bool = True,
    capture_mode: str = "auto",
    backend: str = "auto",
) -> Iterator[bytes]:
    """
    Deterministically renders animated Strict Chart Grammar frames as raw RGBA bytes.
    Uses Zero-Browser `rust_render_core` (`chart-raw`) by default, preserving Playwright
    fallback when `backend="playwright"` or explicit legacy `use_browser_pool=False, capture_mode="png"`.
    """
    mode = str((spec or {}).get("mode") or (spec or {}).get("type") or "bar_chart").strip().lower()
    selected = (os.environ.get("STUDIO_CHART_BACKEND") or backend or "auto").strip().lower()
    legacy_png_bench = (not use_browser_pool) and (capture_mode or "auto").strip().lower() == "png"
    if selected in ("auto", "rust") and not legacy_png_bench and mode in RUST_NATIVE_CHART_MODES:
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            yield from iter_rust_chart_rgba(
                spec,
                duration_sec,
                fps=fps,
                canvas_size=canvas_size,
            )
            return
    cw, ch = canvas_size
    n_frames = max(2, int(math.ceil(duration_sec * fps)) + 2)
    anim_dur = min(max(0.8, float(spec.get("anim_duration_sec", 1.85))), max(0.8, duration_sec - 0.35))
    omit_bg = str(spec.get("theme") or "dark_editorial").strip().lower() == "transparent_overlay"
    use_fast_jpeg = (not omit_bg) and (capture_mode or "auto").strip().lower() != "png"

    html = _build_chart_html(spec, canvas_size)
    if use_browser_pool:
        browser = _BROWSER_POOL.get_browser()
    else:
        pw = _BROWSER_POOL.get_playwright()
        browser = launch_headless_browser(pw)

    page = browser.new_page(viewport={"width": cw, "height": ch}, device_scale_factor=1)
    try:
        page.set_content(html, wait_until="load")
        page.evaluate("() => document.fonts.ready")
        cdp = page.context.new_cdp_session(page) if use_fast_jpeg else None

        last_hold_rgba: bytes | None = None
        for idx in range(n_frames):
            t = idx / fps
            rem = (n_frames - 1 - idx) / fps
            prog = min(1.0, t / anim_dur)
            # Hold phase: capture smooth 15fps micro-camera drift (odd frames reuse previous) for 2x render speed!
            if prog >= 1.0 and rem >= 0.25 and (idx % 2 == 1) and last_hold_rgba is not None:
                yield last_hold_rgba
                continue

            page.evaluate("([pr, ts, td]) => window.renderFrame(pr, ts, td)", [prog, t, duration_sec])
            if cdp is not None:
                shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 96})
                raw_img = base64.b64decode(shot["data"])
            else:
                raw_img = page.screenshot(type="png", omit_background=omit_bg)
            rgba_bytes = Image.open(io.BytesIO(raw_img)).convert("RGBA").tobytes()
            if prog >= 1.0 and rem >= 0.25:
                last_hold_rgba = rgba_bytes
            yield rgba_bytes
    finally:
        try:
            page.close()
        except Exception:
            pass
        if not use_browser_pool:
            try:
                browser.close()
            except Exception:
                pass


def render_web_chart_mp4_fast(
    spec: dict[str, Any],
    out_mp4: Path,
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    *,
    backend: str = "auto",
) -> Path:
    """Stream animated chart directly into FFmpeg MP4 (Zero-Browser Rust fast-path by default)."""
    mode = str((spec or {}).get("mode") or (spec or {}).get("type") or "bar_chart").strip().lower()
    selected = (os.environ.get("STUDIO_CHART_BACKEND") or backend or "auto").strip().lower()
    if selected in ("auto", "rust") and mode in RUST_NATIVE_CHART_MODES:
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            try:
                render_rust_chart_media(
                    spec,
                    out_mp4,
                    duration_sec=duration_sec,
                    fps=fps,
                    canvas_size=canvas_size,
                )
                return out_mp4
            except Exception as exc:
                if selected == "rust":
                    raise
                print(f"[web_graphics] rust chart media fallback to Playwright: {exc}", file=sys.stderr)

    from hw_accel import video_encode_args

    cw, ch = canvas_size
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-vcodec",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        f"{cw}x{ch}",
        "-r",
        str(fps),
        "-i",
        "-",
        *video_encode_args(),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for frame_rgba in iter_web_chart_rgba(spec, duration_sec, fps=fps, canvas_size=canvas_size):
            proc.stdin.write(frame_rgba)
        proc.stdin.close()
        rc = proc.wait()
        if rc != 0:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"FFmpeg direct web chart encode failed (rc={rc}): {err}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    finally:
        if proc.stderr is not None:
            proc.stderr.close()
    return out_mp4


def render_web_chart_preview_png(
    spec: dict[str, Any],
    out_png: Path,
    progress: float = 1.0,
    canvas_size: tuple[int, int] = (1920, 1080),
    *,
    use_browser_pool: bool = True,
    backend: str = "auto",
) -> Path:
    mode = str((spec or {}).get("mode") or (spec or {}).get("type") or "bar_chart").strip().lower()
    selected = (os.environ.get("STUDIO_CHART_BACKEND") or backend or "auto").strip().lower()
    if selected in ("auto", "rust") and mode in RUST_NATIVE_CHART_MODES:
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            try:
                render_rust_chart_still(
                    spec,
                    out_png,
                    progress=progress,
                    canvas_size=canvas_size,
                )
                return out_png
            except Exception as exc:
                if selected == "rust":
                    raise
                print(f"[web_graphics] rust chart still fallback to Playwright: {exc}", file=sys.stderr)

    cw, ch = canvas_size
    omit_bg = str(spec.get("theme") or "dark_editorial").strip().lower() == "transparent_overlay"
    html = _build_chart_html(spec, canvas_size)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    if use_browser_pool:
        browser = _BROWSER_POOL.get_browser()
    else:
        pw = _BROWSER_POOL.get_playwright()
        browser = launch_headless_browser(pw)
    page = browser.new_page(viewport={"width": cw, "height": ch}, device_scale_factor=1)
    try:
        page.set_content(html, wait_until="load")
        page.evaluate("() => document.fonts.ready")
        page.evaluate("([pr]) => window.renderFrame(pr, 1.5, 4.0)", [progress])
        page.screenshot(path=str(out_png), type="png", omit_background=omit_bg)
    finally:
        try:
            page.close()
        except Exception:
            pass
        if not use_browser_pool:
            try:
                browser.close()
            except Exception:
                pass
    return out_png


def main() -> None:
    parser = argparse.ArgumentParser(description="Broadcast Web Chart Engine Preview")
    parser.add_argument("--spec-json", required=True, help="Path to chart JSON spec")
    parser.add_argument("--out", required=True, help="Output PNG path")
    parser.add_argument("--progress", type=float, default=1.0)
    parser.add_argument("--size", default="1920x1080")
    args = parser.parse_args()

    spec = json.loads(Path(args.spec_json).read_text(encoding="utf-8-sig"))
    w_s, h_s = args.size.lower().split("x")
    p = render_web_chart_preview_png(spec, Path(args.out), progress=args.progress, canvas_size=(int(w_s), int(h_s)))
    print(f"Saved chart preview -> {p}")


if __name__ == "__main__":
    main()
