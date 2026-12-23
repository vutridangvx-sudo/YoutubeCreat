#!/usr/bin/env python3
"""
Broadcast-Grade Transparent RGBA Editorial Overlay Engine (`broadcast_overlays.py`)

Upgrades pipeline `kinetic_overlay` modes from boxed Pillow widgets to crisp
Playwright HTML/CSS/SVG vector transparent RGBA overlays floating directly over
live moving video (both 9:16 vertical Shorts and 16:9 horizontal Long videos):

Upgraded standard modes (100% backward-compatible with existing script_plan.json):
  - `spec_counter`        : Floating editorial tabular KPI counter + hairline accent bar
  - `versus_split`        : Zero-based floating column comparison + curved multiplier arc (or diverging split)
  - `reticle_stat`        : Clean editorial focal stat callout (zero cyber-HUD clutter)

New broadcast editorial chart modes:
  - `diverging_split`     : Opposing ▼ / ▲ directional vector trend arrows
  - `donut_pictogram`     : Thin-ring SVG donut(s) + 10-unit vector silhouette row
  - `floating_column_arc` : Zero-based vertical columns + curved SVG multiplier arc
  - `economist_lollipop`  : Economist-style horizontal stem-and-dot comparison chart

Typography: Local `InterTight` (800/900 tabular numerals) + `BeVietnamPro` (Vietnamese),
with automatic CJK fallback (`Yu Gothic` / `Noto Sans JP`) for `ja` market.
"""

from __future__ import annotations

import html as _html
import io
import math
import re
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterator

from PIL import Image

from motion_tokens import is_calendar_year

PROJECT_ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = PROJECT_ROOT / "assets" / "fonts"

BROADCAST_OVERLAY_ENGINE_VERSION = "broadcast_rgba_v4"

BROADCAST_OVERLAY_MODES = frozenset({
    "spec_counter",
    "versus_split",
    "reticle_stat",
    "diverging_split",
    "donut_pictogram",
    "floating_column_arc",
    "economist_lollipop",
})

_PW_LOCK = threading.Lock()
_CJK_RE = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef]")


def is_broadcast_overlay_mode(mode: str, spec: dict[str, Any] | None = None) -> bool:
    m = str(mode or "").strip().lower()
    if m not in BROADCAST_OVERLAY_MODES:
        return False
    if isinstance(spec, dict) and str(spec.get("renderer") or "").strip().lower() == "pillow":
        return False
    return True


def _esc(val: Any) -> str:
    return _html.escape(str(val or "").strip(), quote=True)


def _has_cjk(text: str) -> bool:
    return bool(text and _CJK_RE.search(text))


def _default_label(mkt: str, key: str) -> str:
    m = str(mkt or "vi").strip().lower()
    table = {
        "versus": {"ja": "データ比較", "pl": "PORÓWNANIE DANYCH", "de": "DATENVERGLEICH", "en": "DATA COMPARISON", "vi": "ĐỐI CHIẾU SỐ LIỆU"},
        "diverging": {"ja": "構造の逆転", "pl": "ROZBIEŻNOŚĆ DANYCH", "de": "GEGENLÄUFIGE TRENDS", "en": "DIVERGING TRENDS", "vi": "ĐỐI LẬP DỮ LIỆU"},
        "divider": {"ja": "同時期の推移", "pl": "W TYM SAMYM OKRESIE", "de": "IM SELBEN ZEITRAUM", "en": "SAME PERIOD", "vi": "TRONG CÙNG KỲ"},
        "donut": {"ja": "構成比率", "pl": "STRUKTURA UDZIAŁU", "de": "ANTEILSSTRUKTUR", "en": "SHARE BREAKDOWN", "vi": "TỶ TRỌNG DỮ LIỆU"},
        "lollipop": {"ja": "水準比較", "pl": "PORÓWNANIE WSKAŹNIKÓW", "de": "RATENVERGLEICH", "en": "RATE COMPARISON", "vi": "SO SÁNH TỶ LỆ"},
    }
    row = table.get(key, {})
    return row.get(m, row.get("en", ""))


def _fmt_num(val: float, decimals: int = 1, prefix: str = "", suffix: str = "", market: str = "vi") -> str:
    mkt = str(market or "vi").strip().lower()
    if is_calendar_year(val, decimals, prefix, suffix):
        return f"{prefix}{int(val)}{suffix}"
    if mkt in ("ja", "en", "ko", "zh"):
        num_s = f"{int(round(val)):,}" if decimals <= 0 else f"{val:,.{decimals}f}"
        return f"{prefix}{num_s}{suffix}"
    if decimals <= 0:
        num_s = f"{int(round(val)):,}".replace(",", ".")
    else:
        raw = f"{val:,.{decimals}f}"
        ip, dp = raw.split(".")
        num_s = ip.replace(",", ".") + "," + dp
    return f"{prefix}{num_s}{suffix}"


def _accent_hex(spec: dict[str, Any], default: str = "#F0BD4F") -> str:
    rgb = spec.get("accent_rgb")
    if isinstance(rgb, (list, tuple)) and len(rgb) >= 3:
        try:
            r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
            return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"
        except Exception:
            pass
    hx = str(spec.get("accent_hex") or spec.get("accent") or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{6}", hx):
        return hx
    return default


def _font_faces_css() -> str:
    uri = FONT_DIR.resolve().as_uri()
    return f"""
@font-face {{ font-family: 'InterTight'; src: url('{uri}/InterTight-500.ttf') format('truetype'); font-weight: 500; }}
@font-face {{ font-family: 'InterTight'; src: url('{uri}/InterTight-600.ttf') format('truetype'); font-weight: 600; }}
@font-face {{ font-family: 'InterTight'; src: url('{uri}/InterTight-700.ttf') format('truetype'); font-weight: 700; }}
@font-face {{ font-family: 'InterTight'; src: url('{uri}/InterTight-800.ttf') format('truetype'); font-weight: 800; }}
@font-face {{ font-family: 'InterTight'; src: url('{uri}/InterTight-900.ttf') format('truetype'); font-weight: 900; }}
@font-face {{ font-family: 'BeVietnamPro'; src: url('{uri}/BeVietnamPro-Regular.ttf') format('truetype'); font-weight: 400; }}
@font-face {{ font-family: 'BeVietnamPro'; src: url('{uri}/BeVietnamPro-Medium.ttf') format('truetype'); font-weight: 500; }}
@font-face {{ font-family: 'BeVietnamPro'; src: url('{uri}/BeVietnamPro-SemiBold.ttf') format('truetype'); font-weight: 600; }}
@font-face {{ font-family: 'BeVietnamPro'; src: url('{uri}/BeVietnamPro-Bold.ttf') format('truetype'); font-weight: 700; }}
"""


def _base_css(w: int, h: int, cjk: bool) -> str:
    body_font = (
        "'Yu Gothic', 'Meiryo', 'BeVietnamPro', sans-serif"
        if cjk
        else "'BeVietnamPro', sans-serif"
    )
    disp_font = (
        "'InterTight', 'Yu Gothic', 'Meiryo', sans-serif"
        if cjk
        else "'InterTight', 'BeVietnamPro', sans-serif"
    )
    return f"""
{_font_faces_css()}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
html, body {{
  width: {w}px; height: {h}px; overflow: hidden; background: transparent;
  font-family: {body_font}; color: #F6F4EE; -webkit-font-smoothing: antialiased;
}}
.disp {{ font-family: {disp_font}; }}
.num {{
  font-family: 'InterTight', sans-serif;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.025em;
}}
"""


def _js_fmt_helper(market: str) -> str:
    is_vn = str(market or "vi").strip().lower() not in ("ja", "en", "ko", "zh")
    return f"""
function easeOut(x) {{ return 1 - Math.pow(1 - Math.max(0, Math.min(1, x)), 3); }}
function fmtNum(v, dec, pre, suf) {{
  const vn = {'true' if is_vn else 'false'};
  let s;
  if (dec <= 0) {{
    s = Math.round(v).toLocaleString(vn ? 'de-DE' : 'en-US');
  }} else {{
    const fixed = Number(v).toFixed(dec);
    const parts = fixed.split('.');
    const intS = Number(parts[0]).toLocaleString(vn ? 'de-DE' : 'en-US');
    s = vn ? (intS + ',' + parts[1]) : (intS + '.' + parts[1]);
  }}
  return (pre || '') + s + (suf || '');
}}
"""


def _build_spec_counter_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    is_vert = h > w
    mkt = str(spec.get("target_market") or "vi")
    label = str(spec.get("label") or "").strip()
    sublabel = str(spec.get("sublabel") or "").strip()
    prefix = str(spec.get("prefix") or "")
    suffix = str(spec.get("suffix") or "")
    decimals = int(spec.get("decimals", 1) or 0)
    try:
        target = float(spec.get("target_value", 0.0))
    except Exception:
        target = 0.0
    accent = _accent_hex(spec, "#F0BD4F")
    is_year = is_calendar_year(target, decimals, prefix, suffix)
    cjk = _has_cjk(label + sublabel + prefix + suffix)
    theme_low = str(spec.get("theme") or "transparent_overlay").strip().lower()
    is_solid_card = theme_low not in ("", "transparent_overlay")

    # Solid 9:16 studio card (`tactile_doc_dark` / `dark_editorial`) vs. floating HUD over live B-roll
    if is_vert:
        if is_solid_card:
            scrim = (
                "radial-gradient(circle at 50% 38%, rgba(240,189,79,0.11) 0%, rgba(11,15,23,0.0) 62%), "
                "linear-gradient(180deg, #0D121C 0%, #111827 52%, #0B0F17 100%)"
            )
            panel_pos = "top: 41%; left: 64px; right: 118px;"
            k_sz, n_sz, s_sz = 32, 136, 36
        else:
            scrim = "linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.42) 32%, rgba(12,15,20,0.0) 60%)"
            panel_pos = "top: 225px; left: 60px; right: 118px;"
            k_sz, n_sz, s_sz = 28, 122, 32
    else:
        if is_solid_card:
            scrim = (
                "radial-gradient(circle at 38% 48%, rgba(240,189,79,0.10) 0%, rgba(11,15,23,0.0) 64%), "
                "linear-gradient(135deg, #0D121C 0%, #111827 55%, #0B0F17 100%)"
            )
            panel_pos = "top: 50%; left: 140px; max-width: 1180px;"
            k_sz, n_sz, s_sz = 32, 138, 36
        else:
            scrim = "linear-gradient(90deg, rgba(13,17,23,0.84) 0%, rgba(13,17,23,0.46) 46%, rgba(13,17,23,0.0) 76%)"
            panel_pos = "bottom: 130px; left: 90px; max-width: 1020px;"
            k_sz, n_sz, s_sz = 30, 128, 34

    scrim_init_op = "1" if is_solid_card else "0"
    base_ty = "-50%" if is_solid_card else "0px"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
.scrim {{ position: absolute; inset: 0; background: {scrim}; opacity: {scrim_init_op}; }}
.panel {{
  position: absolute; {panel_pos}
  background: {'rgba(20, 26, 38, 0.92)' if is_solid_card else 'rgba(13, 17, 23, 0.80)'};
  border: {'1px solid rgba(255,255,255,0.10)' if is_solid_card else 'none'};
  border-left: 8px solid {accent};
  border-radius: 6px;
  padding: {'30px 38px 32px 36px' if is_solid_card else '20px 34px 22px 32px'};
  box-shadow: 0 20px 48px rgba(0, 0, 0, 0.55);
  opacity: 0; transform: translateY({base_ty});
}}
.kicker {{
  font-family: 'InterTight', 'BeVietnamPro', sans-serif;
  font-size: {k_sz}px; font-weight: 700; letter-spacing: 0.13em;
  text-transform: uppercase; color: {accent}; margin-bottom: 10px;
  text-shadow: 0 2px 14px rgba(0,0,0,0.65);
}}
.hero {{
  font-size: {n_sz}px; font-weight: 900; line-height: 0.98;
  color: #F8F6F0; text-shadow: 0 8px 30px rgba(0,0,0,0.65);
}}
.sub {{
  margin-top: 14px; font-size: {s_sz}px; font-weight: 500; line-height: 1.3;
  color: rgba(246,244,238,0.88); text-shadow: 0 3px 14px rgba(0,0,0,0.65);
}}
</style></head>
<body>
  <div class="scrim" id="scrim"></div>
  <div class="panel" id="panel">
    {f'<div class="kicker">{_esc(label)}</div>' if label else ''}
    <div class="num hero" id="val">{_esc(_fmt_num(target, decimals, prefix, suffix, mkt))}</div>
    {f'<div class="sub">{_esc(sublabel)}</div>' if sublabel else ''}
  </div>
<script>
{_js_fmt_helper(mkt)}
const TARGET = {target!r}, DEC = {decimals}, PRE = {prefix!r}, SUF = {suffix!r};
const SOLID = {'true' if is_solid_card else 'false'};
window.__setTime = function(t) {{
  const p = easeOut(t / 0.45);
  document.getElementById('scrim').style.opacity = SOLID ? '1' : p.toFixed(3);
  const el = document.getElementById('panel');
  el.style.opacity = p.toFixed(3);
  el.style.transform = SOLID
    ? `translateY(calc(-50% + ${{((1 - p) * 22).toFixed(1)}}px))`
    : `translateY(${{((1 - p) * 22).toFixed(1)}}px)`;
  const pv = easeOut(t / 0.95);
  document.getElementById('val').textContent = {'PRE + TARGET + SUF' if is_year else 'fmtNum(TARGET * pv, DEC, PRE, SUF)'};
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 1.05


def _build_reticle_stat_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    is_vert = h > w
    mkt = str(spec.get("target_market") or "vi")
    label = str(spec.get("label") or "").strip()
    display_text = str(spec.get("display_text") or "").strip()
    if not display_text and spec.get("target_value") is not None:
        display_text = _fmt_num(
            float(spec.get("target_value", 0)),
            int(spec.get("decimals", 1) or 0),
            str(spec.get("prefix") or ""),
            str(spec.get("suffix") or ""),
            mkt,
        )
    sublabel = str(spec.get("sublabel") or spec.get("sub") or "").strip()
    accent = _accent_hex(spec, "#5DA0E8")
    cjk = _has_cjk(label + display_text + sublabel)
    theme_low = str(spec.get("theme") or "transparent_overlay").strip().lower()
    is_solid_card = theme_low not in ("", "transparent_overlay")

    if is_vert:
        if is_solid_card:
            scrim = (
                "radial-gradient(circle at 50% 38%, rgba(93,160,232,0.12) 0%, rgba(11,15,23,0.0) 62%), "
                "linear-gradient(180deg, #0D121C 0%, #111827 52%, #0B0F17 100%)"
            )
            panel_pos = "top: 41%; left: 64px; right: 118px;"
            k_sz, n_sz, s_sz = 31, 104 if len(display_text) > 10 else 128, 34
        else:
            scrim = "linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.42) 32%, rgba(12,15,20,0.0) 60%)"
            panel_pos = "top: 225px; left: 60px; right: 118px;"
            k_sz, n_sz, s_sz = 27, 96 if len(display_text) > 10 else 116, 30
    else:
        scrim = "linear-gradient(90deg, rgba(13,17,23,0.84) 0%, rgba(13,17,23,0.46) 46%, rgba(13,17,23,0.0) 76%)"
        panel_pos = "bottom: 130px; left: 90px; max-width: 1020px;"
        k_sz, n_sz, s_sz = 30, 98 if len(display_text) > 10 else 118, 34

    scrim_init_op = "1" if (is_vert and is_solid_card) else "0"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
.scrim {{ position: absolute; inset: 0; background: {scrim}; opacity: {scrim_init_op}; }}
.panel {{
  position: absolute; {panel_pos}
  background: {'rgba(20, 26, 38, 0.92)' if (is_vert and is_solid_card) else 'rgba(13, 17, 23, 0.80)'};
  border-left: 7px solid {accent};
  border-radius: 6px;
  padding: {'28px 36px 30px 34px' if (is_vert and is_solid_card) else '20px 34px 22px 32px'};
  box-shadow: 0 12px 36px rgba(0, 0, 0, 0.45);
  opacity: 0; transform: translateY(20px);
}}
.kicker {{
  font-family: 'InterTight', 'BeVietnamPro', sans-serif;
  font-size: {k_sz}px; font-weight: 700; letter-spacing: 0.13em;
  text-transform: uppercase; color: {accent}; margin-bottom: 10px;
  text-shadow: 0 2px 14px rgba(0,0,0,0.65);
}}
.hero {{
  font-size: {n_sz}px; font-weight: 900; line-height: 1.04;
  color: #F8F6F0; text-shadow: 0 8px 30px rgba(0,0,0,0.65);
}}
.sub {{
  margin-top: 12px; font-size: {s_sz}px; font-weight: 500;
  color: rgba(246,244,238,0.88); text-shadow: 0 3px 14px rgba(0,0,0,0.65);
}}
</style></head>
<body>
  <div class="scrim" id="scrim"></div>
  <div class="panel" id="panel">
    {f'<div class="kicker">{_esc(label)}</div>' if label else ''}
    <div class="disp num hero">{_esc(display_text)}</div>
    {f'<div class="sub">{_esc(sublabel)}</div>' if sublabel else ''}
  </div>
<script>
{_js_fmt_helper(mkt)}
const SOLID_R = {'true' if (is_vert and is_solid_card) else 'false'};
window.__setTime = function(t) {{
  const p = easeOut(t / 0.45);
  document.getElementById('scrim').style.opacity = SOLID_R ? '1' : p.toFixed(3);
  const el = document.getElementById('panel');
  el.style.opacity = p.toFixed(3);
  el.style.transform = SOLID_R
    ? `translateY(calc(-50% + ${{((1 - p) * 20).toFixed(1)}}px))`
    : `translateY(${{((1 - p) * 20).toFixed(1)}}px)`;
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 0.55


def _build_versus_split_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    """Zero-based floating editorial column comparison + curved multiplier arc (NO boxed cards!)."""
    is_vert = h > w
    mkt = str(spec.get("target_market") or "vi")
    l_tag = str(spec.get("left_tag") or "").strip()
    r_tag = str(spec.get("right_tag") or "").strip()
    l_sub = str(spec.get("left_sub") or "").strip()
    r_sub = str(spec.get("right_sub") or "").strip()
    l_val = float(spec.get("left_val", 0.0) or 0.0)
    r_val = float(spec.get("right_val", 0.0) or 0.0)
    l_dec = int(spec.get("left_decimals", 1) or 0)
    r_dec = int(spec.get("right_decimals", 1) or 0)
    l_pre, l_suf = str(spec.get("left_prefix") or ""), str(spec.get("left_suffix") or "")
    r_pre, r_suf = str(spec.get("right_prefix") or ""), str(spec.get("right_suffix") or "")
    title = str(spec.get("title") or spec.get("headline") or "").strip()
    kicker = str(spec.get("kicker") or _default_label(mkt, "versus")).strip()
    cjk = (mkt == "ja") or _has_cjk(l_tag + r_tag + l_sub + r_sub + title + kicker)
    svg_txt_font = "Yu Gothic, Meiryo, sans-serif" if cjk else "BeVietnamPro"
    eyebrow_font = "'Yu Gothic', 'Meiryo', sans-serif" if cjk else "'InterTight', sans-serif"

    same_sign_pos = (l_val > 0 and r_val > 0)
    max_v = max(abs(l_val), abs(r_val), 1e-6)
    # Clean nice ceiling for zero-based axis
    ceil_v = max_v * 1.18
    ratio_str = ""
    if same_sign_pos and min(l_val, r_val) > 0:
        ratio = max(l_val, r_val) / min(l_val, r_val)
        if ratio >= 1.25:
            ratio_str = f"×{ratio:.2f}".replace(".", ",") if mkt == "vi" else f"{ratio:.2f}×"

    # Left vs Right colors: dominant value gets editorial amber #F0BD4F, smaller gets frosted slate #D5DCE4
    # (unless crisis/negative, where negative uses muted vermilion #E05A47)
    if l_val < 0 or r_val < 0:
        l_col = "#E05A47" if l_val < 0 else "#F0BD4F"
        r_col = "#E05A47" if r_val < 0 else "#F0BD4F"
    elif l_val >= r_val:
        l_col, r_col = "#F0BD4F", "rgba(218,224,232,0.82)"
    else:
        l_col, r_col = "rgba(218,224,232,0.82)", "#F0BD4F"

    l_txt_col = "#F5C85B" if l_col == "#F0BD4F" else ("#F06D5B" if l_col == "#E05A47" else "#EAEFF4")
    r_txt_col = "#F5C85B" if r_col == "#F0BD4F" else ("#F06D5B" if r_col == "#E05A47" else "#EAEFF4")

    if is_vert:
        vw, vh = 928, 760
        base_y, max_bar_h = 590, 410
        x1, x2, bw = 175, 565, 195
        pad_css = "padding: 155px 76px 140px 76px;"
        title_sz = 64
    else:
        vw, vh = 1480, 620
        base_y, max_bar_h = 490, 330
        x1, x2, bw = 340, 910, 230
        pad_css = "padding: 90px 140px 110px 140px;"
        title_sz = 58

    cx1, cx2 = x1 + bw / 2, x2 + bw / 2
    h1_fin = (abs(l_val) / ceil_v) * max_bar_h
    h2_fin = (abs(r_val) / ceil_v) * max_bar_h

    # Curved ratio arc connecting shorter bar peak to taller bar side (zero text collision)
    arc_svg = ""
    if ratio_str:
        if h1_fin >= h2_fin:
            sy = base_y - h2_fin - 115
            ey = base_y - h1_fin + 36
            mx = (cx1 + cx2) / 2 + 55
            my = min(sy, ey) - 52
            tx_m = cx2 - 20
            ty_m = min(sy, ey) - 64
            arc_svg = f"""
            <path id="arc" d="M {cx2 - 12:.1f} {sy:.1f} Q {mx:.1f} {my:.1f} {x1 + bw + 28:.1f} {ey:.1f}"
                  fill="none" stroke="#F0BD4F" stroke-width="4" stroke-dasharray="480" stroke-dashoffset="480"/>
            <g id="mtag" opacity="0">
              <text x="{tx_m:.1f}" y="{ty_m:.1f}" text-anchor="middle" font-family="InterTight" font-size="60" font-weight="900" fill="#F8F6F0">{_esc(ratio_str)}</text>
            </g>"""
        else:
            sy = base_y - h1_fin - 115
            ey = base_y - h2_fin + 36
            mx = (cx1 + cx2) / 2 - 55
            my = min(sy, ey) - 52
            tx_m = cx1 + 20
            ty_m = min(sy, ey) - 64
            arc_svg = f"""
            <path id="arc" d="M {cx1 + 12:.1f} {sy:.1f} Q {mx:.1f} {my:.1f} {x2 - 28:.1f} {ey:.1f}"
                  fill="none" stroke="#F0BD4F" stroke-width="4" stroke-dasharray="480" stroke-dashoffset="480"/>
            <g id="mtag" opacity="0">
              <text x="{tx_m:.1f}" y="{ty_m:.1f}" text-anchor="middle" font-family="InterTight" font-size="60" font-weight="900" fill="#F8F6F0">{_esc(ratio_str)}</text>
            </g>"""

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
body {{ position: relative; {pad_css} display: flex; flex-direction: column; justify-content: space-between; }}
.veil {{
  position: absolute; inset: 0; opacity: 0;
  background: linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.48) 32%, rgba(12,15,20,0.62) 68%, rgba(12,15,20,0.84) 100%);
}}
.layer {{ position: relative; z-index: 2; }}
.eyebrow {{
  display: inline-flex; align-items: center; gap: 14px;
  font-family: {eyebrow_font}; font-size: 25px; font-weight: 700;
  letter-spacing: 0.14em; text-transform: uppercase; color: #F0BD4F; margin-bottom: 12px;
}}
.eyebrow::before {{ content: ''; width: 32px; height: 3px; background: #F0BD4F; display: inline-block; }}
.title {{ font-size: {title_sz}px; font-weight: 800; line-height: 1.1; color: #F8F6F0; text-shadow: 0 4px 20px rgba(0,0,0,0.6); }}
.stage {{ flex: 1; display: flex; align-items: center; justify-content: center; }}
svg {{ width: 100%; height: auto; max-height: {vh}px; overflow: visible; }}
</style></head>
<body>
  <div class="veil" id="veil"></div>
  <div class="layer" id="hdr" style="opacity:0">
    <div class="eyebrow">{_esc(kicker)}</div>
    {f'<div class="disp title">{_esc(title)}</div>' if title else ''}
  </div>
  <div class="layer stage">
    <svg viewBox="0 0 {vw} {vh}">
      <line x1="40" y1="{base_y - max_bar_h}" x2="{vw - 40}" y2="{base_y - max_bar_h}" stroke="rgba(246,244,238,0.16)" stroke-dasharray="6 8"/>
      <line x1="40" y1="{base_y - max_bar_h * 0.5:.1f}" x2="{vw - 40}" y2="{base_y - max_bar_h * 0.5:.1f}" stroke="rgba(246,244,238,0.16)" stroke-dasharray="6 8"/>
      <line x1="40" y1="{base_y}" x2="{vw - 40}" y2="{base_y}" stroke="rgba(246,244,238,0.78)" stroke-width="2.5"/>

      <rect id="b1" x="{x1}" y="{base_y}" width="{bw}" height="0" fill="{l_col}" rx="2"/>
      <text id="v1" x="{cx1:.1f}" y="{base_y - 24}" text-anchor="middle" font-family="{svg_txt_font if cjk else 'InterTight'}" font-size="72" font-weight="900" fill="{l_txt_col}" opacity="0"></text>
      <text x="{cx1:.1f}" y="{base_y + 54}" text-anchor="middle" font-family="{svg_txt_font}" font-size="31" font-weight="700" fill="#F8F6F0">{_esc(l_tag)}</text>
      <text x="{cx1:.1f}" y="{base_y + 92}" text-anchor="middle" font-family="{svg_txt_font}" font-size="24" fill="rgba(246,244,238,0.76)">{_esc(l_sub)}</text>

      <rect id="b2" x="{x2}" y="{base_y}" width="{bw}" height="0" fill="{r_col}" rx="2"/>
      <text id="v2" x="{cx2:.1f}" y="{base_y - 24}" text-anchor="middle" font-family="{svg_txt_font if cjk else 'InterTight'}" font-size="72" font-weight="900" fill="{r_txt_col}" opacity="0"></text>
      <text x="{cx2:.1f}" y="{base_y + 54}" text-anchor="middle" font-family="{svg_txt_font}" font-size="31" font-weight="700" fill="#F8F6F0">{_esc(r_tag)}</text>
      <text x="{cx2:.1f}" y="{base_y + 92}" text-anchor="middle" font-family="{svg_txt_font}" font-size="24" fill="rgba(246,244,238,0.76)">{_esc(r_sub)}</text>
      {arc_svg}
    </svg>
  </div>
<script>
{_js_fmt_helper(mkt)}
const BASE_Y = {base_y}, H1 = {h1_fin:.2f}, H2 = {h2_fin:.2f};
const LV = {l_val!r}, LDEC = {l_dec}, LPRE = {l_pre!r}, LSUF = {l_suf!r};
const RV = {r_val!r}, RDEC = {r_dec}, RPRE = {r_pre!r}, RSUF = {r_suf!r};
window.__setTime = function(t) {{
  const pf = easeOut(t / 0.35);
  document.getElementById('veil').style.opacity = pf.toFixed(3);
  document.getElementById('hdr').style.opacity = pf.toFixed(3);

  const p1 = easeOut(t / 0.75);
  const ch1 = H1 * p1;
  document.getElementById('b1').setAttribute('y', (BASE_Y - ch1).toFixed(1));
  document.getElementById('b1').setAttribute('height', ch1.toFixed(1));
  const tv1 = document.getElementById('v1');
  tv1.setAttribute('y', (BASE_Y - ch1 - 24).toFixed(1));
  tv1.setAttribute('opacity', easeOut(t / 0.35).toFixed(2));
  tv1.textContent = {'LPRE + LV + LSUF' if is_calendar_year(l_val, l_dec, l_pre, l_suf) else 'fmtNum(LV * p1, LDEC, LPRE, LSUF)'};

  const t2 = Math.max(0, t - 0.30);
  const p2 = easeOut(t2 / 0.80);
  const ch2 = H2 * p2;
  document.getElementById('b2').setAttribute('y', (BASE_Y - ch2).toFixed(1));
  document.getElementById('b2').setAttribute('height', ch2.toFixed(1));
  const tv2 = document.getElementById('v2');
  tv2.setAttribute('y', (BASE_Y - ch2 - 24).toFixed(1));
  tv2.setAttribute('opacity', easeOut(t2 / 0.35).toFixed(2));
  tv2.textContent = {'RPRE + RV + RSUF' if is_calendar_year(r_val, r_dec, r_pre, r_suf) else 'fmtNum(RV * p2, RDEC, RPRE, RSUF)'};

  const arc = document.getElementById('arc');
  if (arc) {{
    const p3 = easeOut((t - 0.85) / 0.55);
    arc.setAttribute('stroke-dashoffset', (480 * (1 - p3)).toFixed(1));
    document.getElementById('mtag').setAttribute('opacity', easeOut((t - 1.0) / 0.35).toFixed(2));
  }}
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 1.45


def _build_diverging_split_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    """Opposing ▼ / ▲ directional vector trend arrows floating over live video."""
    mkt = str(spec.get("target_market") or "vi")
    kicker = str(spec.get("kicker") or _default_label(mkt, "diverging")).strip()
    title = str(spec.get("title") or "").strip()
    top_val = str(spec.get("top_value") or spec.get("left_display") or "").strip()
    top_lbl = str(spec.get("top_label") or spec.get("left_tag") or "").strip()
    top_sub = str(spec.get("top_sub") or spec.get("left_sub") or "").strip()
    bot_val = str(spec.get("bottom_value") or spec.get("right_display") or "").strip()
    bot_lbl = str(spec.get("bottom_label") or spec.get("right_tag") or "").strip()
    bot_sub = str(spec.get("bottom_sub") or spec.get("right_sub") or "").strip()
    divider_tag = str(spec.get("divider_tag") or _default_label(mkt, "divider")).strip()
    cjk = _has_cjk(kicker + title + top_val + top_lbl + bot_val + bot_lbl)
    is_vert = h > w
    pad = "155px 76px 135px 76px" if is_vert else "95px 150px 100px 150px"

    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
body {{ position: relative; padding: {pad}; display: flex; flex-direction: column; justify-content: space-between; }}
.veil {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.48) 30%, rgba(12,15,20,0.60) 68%, rgba(12,15,20,0.84) 100%); opacity: 0; }}
.layer {{ position: relative; z-index: 2; }}
.eyebrow {{ display: inline-flex; align-items: center; gap: 14px; font-family: 'InterTight', sans-serif; font-size: 26px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; color: #F0BD4F; margin-bottom: 14px; }}
.eyebrow::before {{ content: ''; width: 34px; height: 3px; background: #F0BD4F; display: inline-block; }}
.title {{ font-size: {68 if is_vert else 58}px; font-weight: 800; line-height: 1.1; color: #F8F6F0; }}
.split {{ flex: 1; display: flex; flex-direction: column; justify-content: center; gap: {48 if is_vert else 34}px; }}
.row {{ display: flex; align-items: center; gap: 34px; opacity: 0; transform: translateY(24px); }}
.big {{ font-size: {128 if is_vert else 112}px; font-weight: 900; line-height: 0.98; text-shadow: 0 8px 28px rgba(0,0,0,0.6); }}
.lbl {{ font-size: 34px; font-weight: 700; color: #F8F6F0; margin-top: 8px; }}
.sub {{ font-size: 26px; color: rgba(246,244,238,0.78); margin-top: 4px; }}
.div {{ display: flex; align-items: center; gap: 20px; opacity: 0; }}
.dline {{ flex: 1; height: 1.5px; background: rgba(246,244,238,0.34); }}
.dtag {{ font-family: 'InterTight', sans-serif; font-size: 24px; font-weight: 700; letter-spacing: 0.16em; color: rgba(246,244,238,0.88); }}
</style></head>
<body>
  <div class="veil" id="veil"></div>
  <div class="layer" id="hdr" style="opacity:0">
    <div class="eyebrow">{_esc(kicker)}</div>
    {f'<div class="disp title">{_esc(title)}</div>' if title else ''}
  </div>
  <div class="layer split">
    <div class="row" id="r1">
      <svg width="90" height="106" viewBox="0 0 96 112" style="flex-shrink:0">
        <line x1="48" y1="8" x2="48" y2="86" stroke="#E05A47" stroke-width="10" stroke-linecap="round"/>
        <polyline points="20,62 48,94 76,62" fill="none" stroke="#E05A47" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div>
        <div class="num big" style="color:#F06D5B">{_esc(top_val)}</div>
        <div class="lbl">{_esc(top_lbl)}</div>
        {f'<div class="sub">{_esc(top_sub)}</div>' if top_sub else ''}
      </div>
    </div>
    <div class="div" id="div"><div class="dline"></div><div class="dtag">{_esc(divider_tag)}</div><div class="dline"></div></div>
    <div class="row" id="r2">
      <svg width="90" height="106" viewBox="0 0 96 112" style="flex-shrink:0">
        <line x1="48" y1="104" x2="48" y2="26" stroke="#F0BD4F" stroke-width="10" stroke-linecap="round"/>
        <polyline points="20,50 48,18 76,50" fill="none" stroke="#F0BD4F" stroke-width="10" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
      <div>
        <div class="num big" style="color:#F5C85B">{_esc(bot_val)}</div>
        <div class="lbl">{_esc(bot_lbl)}</div>
        {f'<div class="sub">{_esc(bot_sub)}</div>' if bot_sub else ''}
      </div>
    </div>
  </div>
<script>
{_js_fmt_helper(mkt)}
window.__setTime = function(t) {{
  const pf = easeOut(t / 0.35);
  document.getElementById('veil').style.opacity = pf.toFixed(3);
  document.getElementById('hdr').style.opacity = pf.toFixed(3);
  const p1 = easeOut(t / 0.55);
  const r1 = document.getElementById('r1');
  r1.style.opacity = p1.toFixed(3); r1.style.transform = `translateY(${{((1-p1)*24).toFixed(1)}}px)`;
  document.getElementById('div').style.opacity = easeOut((t - 0.45) / 0.30).toFixed(3);
  const p2 = easeOut((t - 0.65) / 0.55);
  const r2 = document.getElementById('r2');
  r2.style.opacity = p2.toFixed(3); r2.style.transform = `translateY(${{((1-p2)*24).toFixed(1)}}px)`;
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 1.30


def _build_donut_pictogram_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    """Thin-ring editorial donut + optional 10-person vector silhouette proportional row."""
    mkt = str(spec.get("target_market") or "vi")
    kicker = str(spec.get("kicker") or _default_label(mkt, "donut")).strip()
    title = str(spec.get("title") or "").strip()
    pct = max(0.0, min(100.0, float(spec.get("percent", 50.0) or 0.0)))
    dec = int(spec.get("decimals", 1) or 0)
    lbl = str(spec.get("label") or "").strip()
    sub = str(spec.get("sublabel") or "").strip()
    lit_units = int(spec.get("active_units", round(pct / 10.0)))
    accent = _accent_hex(spec, "#E05A47")
    cjk = _has_cjk(kicker + title + lbl + sub)
    is_vert = h > w

    persons = "".join(
        f"""<svg width="52" height="106" viewBox="0 0 36 74" id="per{i}" style="opacity:0">
          <circle cx="18" cy="13" r="9.5" fill="{accent if i < lit_units else 'rgba(246,244,238,0.26)'}"/>
          <path d="M5,34 C5,27 11,25 18,25 C25,25 31,27 31,34 L31,52 L25,52 L25,70 L11,70 L11,52 L5,52 Z"
                fill="{accent if i < lit_units else 'rgba(246,244,238,0.26)'}"/>
        </svg>"""
        for i in range(10)
    )
    pad = "155px 76px 140px 76px" if is_vert else "95px 150px 100px 150px"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
body {{ position: relative; padding: {pad}; display: flex; flex-direction: column; justify-content: space-between; }}
.veil {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.48) 30%, rgba(12,15,20,0.62) 68%, rgba(12,15,20,0.84) 100%); opacity: 0; }}
.layer {{ position: relative; z-index: 2; }}
.eyebrow {{ display: inline-flex; align-items: center; gap: 14px; font-family: 'InterTight', sans-serif; font-size: 26px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; color: #F0BD4F; margin-bottom: 14px; }}
.eyebrow::before {{ content: ''; width: 34px; height: 3px; background: #F0BD4F; display: inline-block; }}
.title {{ font-size: 66px; font-weight: 800; line-height: 1.1; color: #F8F6F0; }}
.stage {{ flex: 1; display: flex; flex-direction: column; justify-content: center; gap: 46px; }}
.drow {{ display: flex; align-items: center; gap: 44px; }}
.dwrap {{ position: relative; width: 250px; height: 250px; flex-shrink: 0; }}
.dval {{ position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 48px; font-weight: 900; color: {accent}; }}
.lbl {{ font-size: 40px; font-weight: 700; color: #F8F6F0; line-height: 1.2; }}
.sub {{ font-size: 28px; color: rgba(246,244,238,0.82); margin-top: 12px; line-height: 1.38; }}
.prow {{ display: flex; justify-content: space-between; align-items: flex-end; max-width: 920px; }}
</style></head>
<body>
  <div class="veil" id="veil"></div>
  <div class="layer" id="hdr" style="opacity:0">
    <div class="eyebrow">{_esc(kicker)}</div>
    {f'<div class="disp title">{_esc(title)}</div>' if title else ''}
  </div>
  <div class="layer stage">
    <div class="drow" id="drow" style="opacity:0">
      <div class="dwrap">
        <svg width="250" height="250" viewBox="0 0 250 250" style="transform:rotate(-90deg)">
          <circle cx="125" cy="125" r="102" fill="none" stroke="rgba(246,244,238,0.18)" stroke-width="18"/>
          <circle cx="125" cy="125" r="102" fill="none" stroke="{accent}" stroke-width="18"
                  stroke-dasharray="640.88" stroke-dashoffset="640.88" id="ring"/>
        </svg>
        <div class="num dval" id="dval"></div>
      </div>
      <div>
        <div class="lbl">{_esc(lbl)}</div>
        {f'<div class="sub">{_esc(sub)}</div>' if sub else ''}
      </div>
    </div>
    <div class="prow">{persons}</div>
  </div>
<script>
{_js_fmt_helper(mkt)}
const C = 640.88, PCT = {pct!r}, DEC = {dec};
window.__setTime = function(t) {{
  const pf = easeOut(t / 0.35);
  document.getElementById('veil').style.opacity = pf.toFixed(3);
  document.getElementById('hdr').style.opacity = pf.toFixed(3);
  document.getElementById('drow').style.opacity = pf.toFixed(3);
  const p1 = easeOut(t / 0.85);
  document.getElementById('ring').setAttribute('stroke-dashoffset', (C * (1 - (PCT / 100) * p1)).toFixed(2));
  document.getElementById('dval').textContent = fmtNum(PCT * p1, DEC, '', '%');
  for (let i = 0; i < 10; i++) {{
    document.getElementById('per' + i).style.opacity = easeOut((t - 0.30 - i * 0.07) / 0.22).toFixed(3);
  }}
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 1.35


def _build_lollipop_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    """Economist-style horizontal stem-and-dot comparison chart floating over live video."""
    mkt = str(spec.get("target_market") or "vi")
    kicker = str(spec.get("kicker") or _default_label(mkt, "lollipop")).strip()
    title = str(spec.get("title") or "").strip()
    items = spec.get("items") or []
    if not items:
        items = [{"label": "Nhóm A", "value": 3.07, "color": "#F0BD4F"}, {"label": "Nhóm B", "value": 2.11, "color": "#5DA0E8"}]
    items = items[:5]
    unit = str(spec.get("unit") or spec.get("suffix") or "%")
    dec = int(spec.get("decimals", 2) or 0)
    max_v = float(spec.get("axis_max") or (max(float(x.get("value", 1)) for x in items) * 1.15))
    cjk = _has_cjk(kicker + title + "".join(str(x.get("label", "")) for x in items))
    is_vert = h > w

    vw, vh = (928, 760) if is_vert else (1480, 620)
    x0, span_x = 24.0, (700.0 if is_vert else 1120.0)
    row_step = min(165, int(600 / max(1, len(items))))
    rows_svg = []
    js_rows = []
    for idx, it in enumerate(items):
        y = 115 + idx * row_step
        col = str(it.get("color") or ("#E05A47" if idx == 0 else "#F0BD4F" if idx == 1 else "#5DA0E8"))
        val = float(it.get("value", 0))
        rows_svg.append(f"""
        <g id="g{idx}" opacity="0">
          <text x="{x0 + 18}" y="{y - 34}" font-family="BeVietnamPro" font-size="32" font-weight="700" fill="#F8F6F0">{_esc(it.get('label', ''))}</text>
          <line id="st{idx}" x1="{x0}" y1="{y}" x2="{x0}" y2="{y}" stroke="{col}" stroke-width="8" stroke-linecap="round"/>
          <circle id="dt{idx}" cx="{x0}" cy="{y}" r="15" fill="{col}" stroke="#F8F6F0" stroke-width="4"/>
          <text id="tx{idx}" x="{x0 + 36}" y="{y + 15}" font-family="InterTight" font-size="52" font-weight="900" fill="{col}"></text>
        </g>""")
        js_rows.append(f"{{id:{idx}, val:{val!r}, delay:{idx * 0.28:.2f}}}")

    pad = "155px 76px 140px 76px" if is_vert else "95px 150px 100px 150px"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
{_base_css(w, h, cjk)}
body {{ position: relative; padding: {pad}; display: flex; flex-direction: column; justify-content: space-between; }}
.veil {{ position: absolute; inset: 0; background: linear-gradient(180deg, rgba(12,15,20,0.80) 0%, rgba(12,15,20,0.48) 30%, rgba(12,15,20,0.62) 68%, rgba(12,15,20,0.84) 100%); opacity: 0; }}
.layer {{ position: relative; z-index: 2; }}
.eyebrow {{ display: inline-flex; align-items: center; gap: 14px; font-family: 'InterTight', sans-serif; font-size: 26px; font-weight: 700; letter-spacing: 0.14em; text-transform: uppercase; color: #F0BD4F; margin-bottom: 14px; }}
.eyebrow::before {{ content: ''; width: 34px; height: 3px; background: #F0BD4F; display: inline-block; }}
.title {{ font-size: 64px; font-weight: 800; line-height: 1.1; color: #F8F6F0; }}
.stage {{ flex: 1; display: flex; align-items: center; }}
svg {{ width: 100%; height: auto; }}
</style></head>
<body>
  <div class="veil" id="veil"></div>
  <div class="layer" id="hdr" style="opacity:0">
    <div class="eyebrow">{_esc(kicker)}</div>
    {f'<div class="disp title">{_esc(title)}</div>' if title else ''}
  </div>
  <div class="layer stage">
    <svg viewBox="0 0 {vw} {vh}">
      <line x1="{x0}" y1="40" x2="{x0}" y2="{115 + (len(items)-1)*row_step + 55}" stroke="rgba(246,244,238,0.78)" stroke-width="2.5"/>
      {''.join(rows_svg)}
    </svg>
  </div>
<script>
{_js_fmt_helper(mkt)}
const ROWS = [{','.join(js_rows)}];
const X0 = {x0}, SPAN = {span_x}, MAXV = {max_v!r}, DEC = {dec}, UNIT = {unit!r};
window.__setTime = function(t) {{
  const pf = easeOut(t / 0.35);
  document.getElementById('veil').style.opacity = pf.toFixed(3);
  document.getElementById('hdr').style.opacity = pf.toFixed(3);
  for (const r of ROWS) {{
    const dt = Math.max(0, t - r.delay);
    const p = easeOut(dt / 0.72);
    const x = X0 + (r.val / MAXV) * SPAN * p;
    document.getElementById('g' + r.id).setAttribute('opacity', easeOut(dt / 0.25).toFixed(2));
    document.getElementById('st' + r.id).setAttribute('x2', x.toFixed(1));
    document.getElementById('dt' + r.id).setAttribute('cx', x.toFixed(1));
    const tx = document.getElementById('tx' + r.id);
    tx.setAttribute('x', (x + 26).toFixed(1));
    tx.textContent = fmtNum(r.val * p, DEC, '', UNIT);
  }}
}};
window.__setTime(5.0);
</script>
</body></html>"""
    return html, 0.85 + len(items) * 0.28


def _build_overlay_html(spec: dict[str, Any], w: int, h: int) -> tuple[str, float]:
    mode = str(spec.get("mode") or "spec_counter").strip().lower()
    if mode in ("versus_split", "floating_column_arc"):
        return _build_versus_split_html(spec, w, h)
    if mode == "reticle_stat":
        return _build_reticle_stat_html(spec, w, h)
    if mode == "diverging_split":
        return _build_diverging_split_html(spec, w, h)
    if mode == "donut_pictogram":
        return _build_donut_pictogram_html(spec, w, h)
    if mode == "economist_lollipop":
        return _build_lollipop_html(spec, w, h)
    return _build_spec_counter_html(spec, w, h)


def _capture_animated_rgba_frames(
    html_text: str,
    w: int,
    h: int,
    n_frames: int,
    fps: int,
    anim_end_s: float,
) -> tuple[list[bytes], bytes]:
    """Captures animated entry frames at 15fps (doubled to 30fps) plus settled final RGBA frame."""
    from playwright.sync_api import sync_playwright
    from web_graphics import launch_headless_browser

    anim_frames = min(n_frames, max(2, int(math.ceil(anim_end_s * fps))))
    step = 2 if fps >= 24 else 1

    with tempfile.TemporaryDirectory(prefix="bc-ov-") as td:
        html_path = Path(td) / "overlay.html"
        html_path.write_text(html_text, encoding="utf-8")
        with _PW_LOCK:
            with sync_playwright() as p:
                browser = launch_headless_browser(p)
                try:
                    page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
                    page.goto(html_path.resolve().as_uri(), wait_until="load")
                    page.evaluate("document.fonts.ready")
                    sampled: list[bytes] = []
                    for f in range(0, anim_frames, step):
                        page.evaluate(f"window.__setTime({f / fps:.4f})")
                        raw_png = page.screenshot(type="png", omit_background=True)
                        im = Image.open(io.BytesIO(raw_png)).convert("RGBA")
                        if im.size != (w, h):
                            im = im.resize((w, h), Image.Resampling.LANCZOS)
                        sampled.append(im.tobytes())
                    page.evaluate(f"window.__setTime({anim_end_s + 2.0:.4f})")
                    final_png = page.screenshot(type="png", omit_background=True)
                    im_fin = Image.open(io.BytesIO(final_png)).convert("RGBA")
                    if im_fin.size != (w, h):
                        im_fin = im_fin.resize((w, h), Image.Resampling.LANCZOS)
                    settled = im_fin.tobytes()
                finally:
                    browser.close()
    return sampled, settled


def iter_broadcast_overlay_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[bytes]:
    """Yields raw RGBA bytes (`w * h * 4`) per frame for FFmpeg rawvideo piping."""
    w, h = int(canvas_size[0]), int(canvas_size[1])
    n_frames = max(2, int(math.ceil(duration_sec * fps)) + 2)
    html_text, anim_end_s = _build_overlay_html(spec, w, h)
    sampled, settled = _capture_animated_rgba_frames(html_text, w, h, n_frames, fps, anim_end_s)
    step = 2 if fps >= 24 else 1

    emitted = 0
    for buf in sampled:
        for _ in range(step):
            if emitted >= n_frames:
                return
            yield buf
            emitted += 1
    while emitted < n_frames:
        yield settled
        emitted += 1
