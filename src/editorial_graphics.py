#!/usr/bin/env python3
"""
Editorial Documentary Motion Graphics Engine V3.2 (`editorial_graphics.py`)
Aesthetic Direction: Bloomberg Businessweek × Swiss Editorial Harmony (Bright, Balanced, Zero Gloom, Zero AI Neon).

Balanced 5-Ink Print Palette:
  - Light Editorial Paper: `#F7F5F0` (clean warm ivory — used for charts, diagrams & Short archival cards!)
  - Deep Editorial Navy:   `#16263A` (stately print navy — replaces gloomy black `#111110` for dark cards!)
  - Primary Data Navy:     `#1D4E89` (authoritative cobalt-navy ink for main bars, titles & benchmarks)
  - Warm Ochre / Gold:     `#D4952A` / `#E5AE44` (human warmth & contrast on secondary bars, highlights & seals)
  - Editorial Teal:        `#1F6F64` (positive/market-discipline comparison ink)
  - Muted Terracotta:      `#C4493A` (earthy brick-coral used sparingly for inflation/crisis peaks — NEVER heavy blocks!)
  - Typography: Inter Tight (700/800/900) + Space Grotesk (500/600) + IBM Plex Mono (500/600/700).
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import subprocess
from pathlib import Path
from typing import Any

_CJK_SPEC_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")

from playwright.sync_api import sync_playwright

PROJECT_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
CHROME_PATHS = [
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]


def _find_browser_exe() -> str | None:
    for p in CHROME_PATHS:
        if p.exists():
            return str(p)
    return None


def _load_image_data_uri(
    image_path: str | None,
    width: int = 1600,
    blur_sigma: float = 0.0,
    crop_margin_pct: float = 0.0,
    darken: bool = False,
) -> str:
    if not image_path:
        return ""
    ip = Path(image_path)
    if not ip.exists():
        return ""
    vf_parts: list[str] = []
    if crop_margin_pct > 0.001:
        keep = max(0.5, 1.0 - 2.0 * float(crop_margin_pct))
        vf_parts.append(f"crop=iw*{keep:.4f}:ih*{keep:.4f}:iw*{crop_margin_pct:.4f}:ih*{crop_margin_pct:.4f}")
    vf_parts.append(f"scale={width}:-2")
    if blur_sigma > 0.1:
        r = max(2, int(round(blur_sigma)))
        vf_parts.append(f"boxblur={r}:2")
    if darken:
        vf_parts.append("eq=saturation=0.25:brightness=-0.30:contrast=1.06")
    vf = ",".join(vf_parts)
    try:
        cmd = [
            "ffmpeg", "-y", "-i", str(ip), "-frames:v", "1", "-vf", vf,
            "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "3", "-",
        ]
        res = subprocess.run(cmd, capture_output=True, check=True)
        if res.stdout:
            return f"data:image/jpeg;base64,{base64.b64encode(res.stdout).decode('ascii')}"
    except Exception:
        return ""
    return ""


def _extract_frame_data_uri(
    video_path: str | None,
    time_sec: float = 5.0,
    width: int = 1280,
    blur_sigma: float = 0.0,
    crop_margin_pct: float = 0.0,
) -> str:
    if not video_path:
        return ""
    vp = Path(video_path)
    if not vp.exists():
        return ""
    if vp.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
        return _load_image_data_uri(str(vp), width=width, blur_sigma=blur_sigma, crop_margin_pct=crop_margin_pct, darken=(blur_sigma > 0.1))
    vf_parts: list[str] = []
    if crop_margin_pct > 0.001:
        keep = max(0.5, 1.0 - 2.0 * float(crop_margin_pct))
        vf_parts.append(f"crop=iw*{keep:.4f}:ih*{keep:.4f}:iw*{crop_margin_pct:.4f}:ih*{crop_margin_pct:.4f}")
    vf_parts.append(f"scale={width}:-2")
    vf = ",".join(vf_parts)
    if blur_sigma > 0.1:
        r = max(2, int(round(blur_sigma)))
        vf += f",boxblur={r}:2,eq=saturation=0.25:brightness=-0.30:contrast=1.06"
    try:
        cmd = [
            "ffmpeg", "-y", "-ss", f"{max(0.0, float(time_sec)):.2f}", "-i", str(vp),
            "-frames:v", "1", "-vf", vf,
            "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "-",
        ]
        res = subprocess.run(cmd, capture_output=True, check=True)
        if res.stdout:
            return f"data:image/jpeg;base64,{base64.b64encode(res.stdout).decode('ascii')}"
    except Exception:
        return ""
    return ""


_FONT_CSS_CACHE: str | None = None


def _font_face_css() -> str:
    global _FONT_CSS_CACHE
    if _FONT_CSS_CACHE is not None:
        return _FONT_CSS_CACHE
    mapping = [
        ("InterTight", 400, "InterTight-400.ttf"),
        ("InterTight", 500, "InterTight-500.ttf"),
        ("InterTight", 600, "InterTight-600.ttf"),
        ("InterTight", 700, "InterTight-700.ttf"),
        ("InterTight", 800, "InterTight-800.ttf"),
        ("InterTight", 900, "InterTight-900.ttf"),
        ("SpaceGrotesk", 400, "SpaceGrotesk-400.ttf"),
        ("SpaceGrotesk", 500, "SpaceGrotesk-500.ttf"),
        ("SpaceGrotesk", 600, "SpaceGrotesk-600.ttf"),
        ("SpaceGrotesk", 700, "SpaceGrotesk-700.ttf"),
        ("IBMPlexMono", 400, "IBMPlexMono-400.ttf"),
        ("IBMPlexMono", 500, "IBMPlexMono-500.ttf"),
        ("IBMPlexMono", 600, "IBMPlexMono-600.ttf"),
        ("IBMPlexMono", 700, "IBMPlexMono-700.ttf"),
    ]
    blocks: list[str] = []
    for fam, wt, fname in mapping:
        fp = PROJECT_FONT_DIR / fname
        if fp.exists():
            b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
            blocks.append(
                f"@font-face {{ font-family: '{fam}'; font-weight: {wt}; font-style: normal; "
                f"src: url('data:font/ttf;base64,{b64}') format('truetype'); }}"
            )
    _FONT_CSS_CACHE = "\n".join(blocks)
    return _FONT_CSS_CACHE


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def _linear_svg_path(pts: list[tuple[float, float]]) -> str:
    if len(pts) < 2:
        return ""
    parts = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for x, y in pts[1:]:
        parts.append(f"L {x:.1f} {y:.1f}")
    return " ".join(parts)


def _swiss_shell(
    w: int,
    h: int,
    body_html: str,
    extra_css: str,
    update_js: str,
    *,
    theme: str = "light",
    kicker: str = "",
    source_note: str = "",
    show_topbar: bool = True,
    show_brand: bool = False,
) -> str:
    is_vert = h > w
    is_navy = theme == "navy"
    is_charcoal = theme == "charcoal"
    is_dark = is_navy or is_charcoal
    bg_col = "#141413" if is_charcoal else ("#16263A" if is_navy else "#F7F5F0")
    ink_col = "#EDE9DF" if is_charcoal else ("#FAF8F3" if is_navy else "#152233")
    muted_col = "#A8A297" if is_charcoal else ("#A7B7C9" if is_navy else "#586675")
    rule_col = "#2E2C29" if is_charcoal else ("#2A3E57" if is_navy else "#D8DDE3")
    surface_col = "#1F1E1C" if is_charcoal else ("#1E324B" if is_navy else "#ECEFF3")
    accent_bar = "#E5AE44" if is_dark else "#1D4E89"
    kicker_col = "#E5AE44" if is_dark else "#1D4E89"
    pad_x = 76 if is_vert else 88
    top_y = 66 if is_vert else 46
    src_bot = 570 if is_vert else 42

    topbar_html = ""
    if show_topbar:
        brand_el = '<div class="sw-brand">GÓC NHÌN CỦA VŨ</div>' if show_brand else ""
        topbar_html = f"""
        <div class="sw-topbar" style="top:{top_y}px;left:{pad_x}px;right:{pad_x}px;">
          <div class="sw-rule-top"><span class="sw-rule-acc"></span></div>
          <div class="sw-meta-row">
            <div class="sw-kicker">{_esc(kicker)}</div>
            {brand_el}
          </div>
        </div>"""

    src_html = (
        f'<div class="sw-source" style="bottom:{src_bot}px;left:{pad_x}px;right:{pad_x}px;">NGUỒN: {_esc(source_note)}</div>'
        if source_note
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<style>
{_font_face_css()}
:root {{
  --bg: {bg_col};
  --ink: {ink_col};
  --muted: {muted_col};
  --rule: {rule_col};
  --surface: {surface_col};
  --navy: #1D4E89;
  --navy-deep: #16263A;
  --ochre: #D4952A;
  --ochre-bright: #E5AE44;
  --teal: #1F6F64;
  --terra: #C4493A;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; border-radius: 0; }}
html, body {{
  width: {w}px; height: {h}px; overflow: hidden;
  background: var(--bg); color: var(--ink);
  font-family: 'SpaceGrotesk', 'Noto Sans JP', 'Hiragino Kaku Gothic ProN', 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', sans-serif;
  -webkit-font-smoothing: antialiased;
}}
#stage {{ position: relative; width: {w}px; height: {h}px; overflow: hidden; background: var(--bg); }}
.sw-topbar {{ position: absolute; z-index: 40; }}
.sw-rule-top {{ width: 100%; height: 1px; background: var(--rule); position: relative; margin-bottom: 14px; }}
.sw-rule-acc {{ position: absolute; left: 0; top: -1px; width: 64px; height: 3px; background: {accent_bar}; }}
.sw-meta-row {{ display: flex; justify-content: space-between; align-items: center; gap: 20px; }}
.sw-kicker {{
  font-family: 'IBMPlexMono', 'Noto Sans JP', 'Yu Gothic UI', 'Yu Gothic', monospace;
  font-size: {16 if is_vert else 14}px; font-weight: 700; letter-spacing: 0.11em;
  text-transform: uppercase; color: {kicker_col};
}}
.sw-brand {{
  font-family: 'IBMPlexMono', monospace;
  font-size: {14 if is_vert else 13}px; font-weight: 500; letter-spacing: 0.12em;
  text-transform: uppercase; color: var(--muted); white-space: nowrap;
}}
.sw-source {{
  position: absolute; z-index: 40;
  padding-top: 12px; border-top: 1px solid var(--rule);
  font-family: 'IBMPlexMono', monospace;
  font-size: {15 if is_vert else 13}px; font-weight: 500; letter-spacing: 0.04em;
  color: var(--muted); text-transform: uppercase;
}}
.sw-h1 {{
  font-family: 'InterTight', 'Noto Sans JP', 'Hiragino Kaku Gothic ProN', 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', sans-serif; font-weight: 800; color: var(--ink);
  letter-spacing: -0.022em; line-height: 1.12;
}}
.sw-sub {{
  font-family: 'SpaceGrotesk', 'Noto Sans JP', 'Hiragino Kaku Gothic ProN', 'Yu Gothic UI', 'Yu Gothic', sans-serif; font-weight: 500; color: var(--muted);
  line-height: 1.38;
}}
.mono {{ font-family: 'IBMPlexMono', 'Noto Sans JP', 'Yu Gothic UI', 'Yu Gothic', monospace; font-variant-numeric: tabular-nums; }}
{extra_css}
</style>
</head>
<body>
<div id="stage">
  {topbar_html}
  {body_html}
  {src_html}
</div>
<script>
const easeOutCubic = x => 1 - Math.pow(1 - Math.max(0, Math.min(1, x)), 3);
const easeOutQuart = x => 1 - Math.pow(1 - Math.max(0, Math.min(1, x)), 4);
window.setTime = function(t, dur) {{
  {update_js}
}};
window.setTime(0, 1);
</script>
</body>
</html>"""


def _build_template_html(spec: dict[str, Any], w: int, h: int) -> str:
    tpl = str(spec.get("template") or "chapter_card").strip().lower()
    is_vert = h > w
    source_note = str(spec.get("source") or "")
    spec_blob = json.dumps(spec, ensure_ascii=False)
    is_cjk_spec = bool(_CJK_SPEC_RE.search(spec_blob))
    telop_safe_16x9 = (not is_vert) and bool(spec.get("telop_safe", is_cjk_spec))
    safe_bot_16x9 = 262 if telop_safe_16x9 else 104

    # 0. EDITORIAL ARCHIVAL PHOTO DOSSIER (`photo_dossier` — Bright Warm-Ivory Magazine Frame on 9:16 & Clean Full-Bleed on 16:9!)
    if tpl == "photo_dossier":
        photo_path = str(spec.get("photo_path") or spec.get("bg_image_path") or "")
        crop_pct = float(spec.get("crop_margin_pct", 0.0))
        frame_style = str(spec.get("frame_style") or ("framed_dossier" if is_vert else "full_bleed")).strip().lower()
        pan_dir = str(spec.get("pan_dir") or "zoom_in").strip().lower()
        loc_badge = str(spec.get("location_badge") or "")
        credit_line = str(spec.get("credit") or source_note or "")
        caption_title = _esc(spec.get("caption_title") or "")
        caption_sub = _esc(spec.get("caption_sub") or "")
        obj_pos = str(spec.get("object_position") or "50% 45%")
        sharp_uri = _load_image_data_uri(
            photo_path, width=1920 if not is_vert else 1440, blur_sigma=0.0, crop_margin_pct=crop_pct, darken=False
        )

        if frame_style == "full_bleed" and not is_vert:
            body = f"""
            <div class="fb-wrap">
              <img id="heroImg" class="fb-img" src="{sharp_uri}" style="object-position:{_esc(obj_pos)};" />
              <div class="fb-vignette"></div>
              <div class="fb-tag" id="fbTag">
                <div class="fb-bar"></div>
                <div class="fb-txt">
                  <div class="fb-loc mono">{_esc(loc_badge)}</div>
                  {f'<div class="fb-cred mono">{_esc(credit_line)}</div>' if credit_line else ''}
                </div>
              </div>
            </div>"""
            css = """
            .fb-wrap { position:absolute; inset:0; background:#16263A; overflow:hidden; }
            .fb-img { width:100%; height:100%; object-fit:cover; filter:contrast(1.04) saturate(0.96); will-change:transform; }
            .fb-vignette { position:absolute; inset:0; pointer-events:none;
                           background:linear-gradient(180deg, rgba(22,38,58,0.44) 0%, rgba(22,38,58,0.0) 22%, rgba(22,38,58,0.0) 78%, rgba(22,38,58,0.48) 100%); }
            .fb-tag { position:absolute; top:44px; left:64px; z-index:30; display:flex; align-items:stretch;
                      background:rgba(247,245,240,0.95); border:1px solid #C8D0DA; }
            .fb-bar { width:5px; background:#1D4E89; flex-shrink:0; }
            .fb-txt { padding:10px 18px; }
            .fb-loc { font-size:14px; font-weight:700; letter-spacing:0.10em; color:#152233; text-transform:uppercase; }
            .fb-cred { margin-top:3px; font-size:12px; font-weight:600; letter-spacing:0.08em; color:#586675; text-transform:uppercase; }
            """
            if pan_dir == "pan_right":
                mv = "const s = 1.11; const tx = -38 + 76 * pr; const ty = 0;"
            elif pan_dir == "pan_left":
                mv = "const s = 1.11; const tx = 38 - 76 * pr; const ty = 0;"
            elif pan_dir == "zoom_out":
                mv = "const s = 1.13 - 0.09 * pr; const tx = -8 * pr; const ty = 0;"
            else:
                mv = "const s = 1.03 + 0.09 * pr; const tx = -12 * pr; const ty = -6 * pr;"
            js = f"""
            const pr = Math.min(1, t / Math.max(0.5, dur));
            {mv}
            const img = document.getElementById('heroImg');
            if (img) img.style.transform = `scale(${{s.toFixed(4)}}) translate3d(${{tx.toFixed(1)}}px, ${{ty.toFixed(1)}}px, 0)`;
            const tg = document.getElementById('fbTag');
            if (tg) {{ const p = easeOutQuart((t - 0.1) / 0.45); tg.style.opacity = p; tg.style.transform = `translateY(${{(1-p)*-10}}px)`; }}
            """
            return _swiss_shell(w, h, body, css, js, theme="navy", show_topbar=False)

        # Bright Warm-Ivory Magazine Gallery Card (ZERO gloomy black void!)
        pad_x = 72 if is_vert else 88
        frame_h = 680 if is_vert else 630
        top_pad = 178 if is_vert else 128
        body = f"""
        <div class="fd-wrap" style="padding:{top_pad}px {pad_x}px {560 if is_vert else 64}px;">
          <div class="fd-photo-box" id="fdCard" style="height:{frame_h}px;">
            <img id="heroImg" class="fd-img" src="{sharp_uri}" style="object-position:{_esc(obj_pos)};" />
          </div>
          <div class="fd-meta" id="fdCap">
            <div class="fd-meta-left">
              {f'<div class="fd-title">{caption_title}</div>' if caption_title else ''}
              {f'<div class="fd-sub">{caption_sub}</div>' if caption_sub else ''}
            </div>
            {f'<div class="fd-cred mono">{_esc(credit_line)}</div>' if credit_line else ''}
          </div>
        </div>"""
        css = f"""
        .fd-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:flex-start; }}
        .fd-photo-box {{ width:100%; overflow:hidden; border:1px solid #C8D0DA; border-top:4px solid #1D4E89; background:#E6E9EE; }}
        .fd-img {{ width:100%; height:100%; object-fit:cover; filter:contrast(1.04) saturate(0.98); will-change:transform; }}
        .fd-meta {{ margin-top:24px; padding:20px 24px; background:#ECEFF3; border-left:4px solid #D4952A; display:flex;
                    flex-direction:{"column" if is_vert else "row"}; justify-content:space-between; align-items:{"flex-start" if is_vert else "flex-end"}; gap:10px; }}
        .fd-title {{ font-family:'InterTight', sans-serif; font-size:{38 if is_vert else 32}px; font-weight:800; color:#152233; line-height:1.12; letter-spacing:-0.015em; }}
        .fd-sub {{ margin-top:6px; font-family:'SpaceGrotesk', sans-serif; font-size:{23 if is_vert else 20}px; font-weight:500; color:#4A5968; line-height:1.35; }}
        .fd-cred {{ font-size:13px; font-weight:600; letter-spacing:0.08em; color:#1D4E89; text-transform:uppercase; white-space:nowrap; }}
        """
        js = """
        const pr = Math.min(1, t / Math.max(0.5, dur));
        const pIn = easeOutQuart(t / 0.55);
        const card = document.getElementById('fdCard');
        if (card) { card.style.opacity = pIn; card.style.transform = `translateY(${(1 - pIn) * 18}px)`; }
        const img = document.getElementById('heroImg');
        if (img) { const s = 1.02 + 0.09 * pr; img.style.transform = `scale(${s.toFixed(4)}) translate3d(${(-10 * pr).toFixed(1)}px, 0, 0)`; }
        const cap = document.getElementById('fdCap');
        if (cap) { const pc = easeOutCubic((t - 0.2) / 0.5); cap.style.opacity = pc; }
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=loc_badge or "TƯ LIỆU LƯU TRỮ")

    # 1. EDITORIAL CHAPTER CARD (Deep Stately Navy #16263A + Optional Media Backdrop + Telop-Safe Margin)
    if tpl == "chapter_card":
        num = _esc(spec.get("chapter_num") or "01")
        kicker = str(spec.get("kicker") or "PHẦN I")
        raw_title = str(spec.get("title") or "")
        title = _esc(raw_title)
        sub = _esc(spec.get("subtitle") or "")
        bg_uri = _extract_frame_data_uri(
            spec.get("video_path") or spec.get("photo_path"),
            time_sec=float(spec.get("frame_sec") or 3.0),
            width=1280,
            blur_sigma=6.0,
        )
        title_px = 54 if (is_cjk_spec and len(raw_title) > 18) else (62 if is_cjk_spec else 70)
        pad_bot_ch = 460 if is_vert else safe_bot_16x9
        body = f"""
        {f'<img src="{bg_uri}" class="ch-bgimg" id="chBg" />' if bg_uri else ''}
        <div class="ch-paper-grid"></div>
        <div class="ch-grid" style="padding:118px 88px {pad_bot_ch}px;">
          <div class="ch-num mono" id="chnum">{num}</div>
          <div class="ch-main">
            <div class="ch-rule" id="chrule"></div>
            <div class="ch-title sw-h1" id="chtit" style="font-size:{title_px}px;">{title}</div>
            <div class="ch-sub sw-sub" id="chsub">{sub}</div>
          </div>
        </div>"""
        css = """
        .ch-bgimg { position:absolute; inset:0; width:100%; height:100%; object-fit:cover; opacity:0.32; z-index:1; }
        .ch-paper-grid { position:absolute; inset:0; z-index:2; background-image:linear-gradient(rgba(250,248,243,0.03) 1px, transparent 1px), linear-gradient(90deg, rgba(250,248,243,0.03) 1px, transparent 1px); background-size:48px 48px; pointer-events:none; }
        .ch-grid { position:absolute; inset:0; z-index:10; display:grid; grid-template-columns:260px 1fr; gap:52px; align-items:center; }
        .ch-num { font-size:184px; font-weight:700; line-height:0.9; color:rgba(229,174,68,0.22); letter-spacing:-0.05em; }
        .ch-main { display:flex; flex-direction:column; border-left:3px solid rgba(229,174,68,0.38); padding-left:36px; }
        .ch-rule { width:0px; height:4px; background:#E5AE44; margin-bottom:24px; }
        .ch-title { line-height:1.16; text-transform:uppercase; }
        .ch-sub { margin-top:20px; font-size:25px; color:#C4D1DF; max-width:1020px; line-height:1.42; }
        """
        js = """
        const bg = document.getElementById('chBg');
        if (bg) bg.style.transform = `scale(${(1.0 + 0.05 * Math.min(1, t / Math.max(1, dur))).toFixed(4)})`;
        const p = easeOutQuart(t / 0.75);
        const fo = t > dur - 0.35 ? Math.max(0, (dur - t) / 0.35) : 1;
        document.getElementById('chnum').style.opacity = p * fo;
        document.getElementById('chrule').style.width = (110 * p) + 'px';
        document.getElementById('chrule').style.opacity = fo;
        const tit = document.getElementById('chtit');
        tit.style.opacity = p * fo;
        tit.style.transform = `translateY(${(1 - p) * 22}px)`;
        document.getElementById('chsub').style.opacity = easeOutCubic((t - 0.25) / 0.6) * fo;
        """
        return _swiss_shell(w, h, body, css, js, theme="navy", kicker=kicker)

    # 2. 100-BLOCK PROPORTIONAL WAFFLE GRID (Editorial Navy + Warm Slate Mist + Soft Terracotta 4% + Ochre Bar)
    if tpl == "waffle_gdp_compare":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        lit_count = int(spec.get("lit_blocks", 4))
        cells_html = "".join(
            f'<div class="w-cell {"hot" if idx >= (100 - lit_count) else ""}" data-idx="{idx}"></div>'
            for idx in range(100)
        )
        body = f"""
        <div class="wf-wrap">
          <div class="wf-head">
            <h1 class="sw-h1">{title}</h1>
            <p class="sw-sub">{sub}</p>
          </div>
          <div class="wf-body">
            <div class="wf-left">
              <div class="wf-cap mono">MỖI Ô = 1% GDP QUỐC GIA (~$1 TỶ USD)</div>
              <div class="w-grid">{cells_html}</div>
              <div class="w-legend mono">
                <span><i class="lg-b"></i>96% NỀN KINH TẾ (~$100 TỶ)</span>
                <span><i class="lg-r"></i>~4% NỢ RIÊNG VINASHIN</span>
              </div>
            </div>
            <div class="wf-right">
              <div class="wf-metric-block" id="hero1">
                <div class="wm-lbl mono">NỢ PHẢI TRẢ VINASHIN · CUỐI 2009</div>
                <div class="wm-val mono" id="num1">86.745 TỶ</div>
                <div class="wm-note">Tương đương hơn <b>$4 tỷ USD</b> — cứ <b>25 đồng</b> của cải cả nước làm ra, gần <b>1 đồng</b> biến thành nợ của một tập đoàn duy nhất.</div>
              </div>
              <div class="wf-sec-block" id="hero2">
                <div class="ws-lbl mono">DƯ CHẤN 12 ĐẠI DỰ ÁN · BÁO CÁO QUỐC HỘI 2020</div>
                <div class="ws-row">
                  <div class="ws-num mono">&gt;63.000 TỶ</div>
                  <div class="ws-tag mono">ÂM VỐN &gt;7.200 TỶ</div>
                </div>
                <div class="ws-track"><div class="ws-fill" id="minibar"></div></div>
              </div>
            </div>
          </div>
        </div>"""
        css = """
        .wf-wrap { position:absolute; inset:0; padding:126px 88px 94px; display:flex; flex-direction:column; }
        .wf-head h1 { font-size:54px; max-width:1550px; }
        .wf-head p { margin-top:10px; font-size:22px; }
        .wf-body { flex:1; display:grid; grid-template-columns:510px 1fr; gap:84px; align-items:center; margin-top:26px; }
        .wf-cap { font-size:13px; font-weight:600; letter-spacing:0.08em; color:var(--muted); margin-bottom:14px; }
        .w-grid { display:grid; grid-template-columns:repeat(10, 1fr); gap:6px; padding:18px;
                  background:#FFFFFF; border:1px solid var(--rule); }
        .w-cell { aspect-ratio:1; background:#D7E0EA; }
        .w-legend { display:flex; gap:28px; margin-top:14px; font-size:13px; font-weight:600; color:var(--ink); }
        .w-legend i { display:inline-block; width:12px; height:12px; margin-right:8px; vertical-align:-1px; }
        .lg-b { background:#B6C6D8; } .lg-r { background:#C4493A; }
        .wf-right { display:flex; flex-direction:column; gap:34px; }
        .wf-metric-block { border-left:5px solid #1D4E89; padding:4px 0 4px 30px; }
        .wm-lbl { font-size:14px; font-weight:700; letter-spacing:0.10em; color:#1D4E89; }
        .wm-val { font-size:92px; font-weight:700; line-height:1.02; color:#152233; margin:12px 0 16px; letter-spacing:-0.03em; }
        .wm-note { font-size:24px; line-height:1.45; color:#3E4D5D; }
        .wm-note b { color:#152233; font-weight:700; }
        .wf-sec-block { padding:26px 30px; background:#ECEFF3; border-top:3px solid #D4952A; }
        .ws-lbl { font-size:13px; font-weight:700; letter-spacing:0.08em; color:#586675; }
        .ws-row { display:flex; justify-content:space-between; align-items:baseline; margin-top:10px; }
        .ws-num { font-size:46px; font-weight:700; color:#152233; }
        .ws-tag { padding:6px 14px; background:#1D4E89; color:#FAF8F3; font-size:14px; font-weight:700; letter-spacing:0.06em; }
        .ws-track { margin-top:16px; height:6px; background:#D4DCE5; }
        .ws-fill { height:100%; width:0%; background:#D4952A; }
        """
        js = f"""
        const cells = document.querySelectorAll('.w-cell');
        cells.forEach((c, idx) => {{
          const isHot = idx >= {100 - lit_count};
          const row = Math.floor(idx / 10);
          c.style.opacity = easeOutCubic((t - row * 0.05) / 0.30);
          if (isHot) {{
            const hi = idx - {100 - lit_count};
            const pHot = easeOutCubic((t - (0.95 + hi * 0.20)) / 0.32);
            if (pHot > 0.05) c.style.background = '#C4493A';
          }}
        }});
        const p1 = easeOutQuart((t - 0.3) / 0.7);
        const h1 = document.getElementById('hero1');
        h1.style.opacity = p1; h1.style.transform = `translateY(${{(1-p1)*20}}px)`;
        const countV = Math.round(86745 * easeOutCubic((t - 0.45) / 1.3));
        document.getElementById('num1').textContent = countV.toLocaleString('de-DE') + ' TỶ';
        const p2 = easeOutQuart((t - 2.0) / 0.65);
        document.getElementById('hero2').style.opacity = p2;
        document.getElementById('minibar').style.width = (72 * easeOutCubic((t - 2.3) / 0.8)) + '%';
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker="02 / QUY ĐỔI QUY MÔ KINH TẾ VĨ MÔ · 2009–2010", source_note=source_note)

    # 3. STEPPED PRICE ESCALATION (`route_price_ladder` — Slate Blue -> Editorial Navy -> Ochre Peak -> Soft Teal/Gray)
    if tpl == "route_price_ladder":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        stops = list(spec.get("stops") or [])[:4]
        cols_html = []
        bar_heights = [20, 54, 100, 14]
        col_cls = ["s0", "s1", "s2", "s3"]
        for idx, st in enumerate(stops):
            raw_bh = st.get("bar_pct")
            bh = int(raw_bh) if raw_bh is not None else (bar_heights[idx] if idx < len(bar_heights) else 50)
            cols_html.append(f"""
            <div class="st-col {col_cls[idx]}" id="card{idx}">
              <div class="st-step mono">CHẶNG 0{idx+1} · {_esc(st.get('location'))}</div>
              <div class="st-price mono">{_esc(st.get('price'))}</div>
              <div class="st-det">{_esc(st.get('detail'))}</div>
              <div class="st-viz"><div class="st-bar" id="sbar{idx}" data-h="{bh}"></div></div>
            </div>""")
        body = f"""
        <div class="rt-wrap">
          <div class="rt-head"><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
          <div class="rt-grid">{"".join(cols_html)}</div>
        </div>"""
        css = """
        .rt-wrap { position:absolute; inset:0; padding:126px 88px 94px; display:flex; flex-direction:column; }
        .rt-head h1 { font-size:54px; } .rt-head p { margin-top:10px; font-size:22px; }
        .rt-grid { flex:1; display:grid; grid-template-columns:repeat(4, 1fr); gap:28px; margin-top:44px; align-items:stretch; }
        .st-col { display:flex; flex-direction:column; padding:24px 24px 0; background:#FFFFFF;
                  border:1px solid var(--rule); border-top:4px solid #7C95B0; opacity:0; }
        .st-col.s1 { border-top-color:#1D4E89; }
        .st-col.s2 { border-top-color:#C4493A; background:#FDFBF9; }
        .st-col.s3 { border-top-color:#D4952A; }
        .st-step { font-size:13px; font-weight:700; letter-spacing:0.08em; color:#586675; }
        .st-price { font-size:48px; font-weight:700; color:#152233; margin:14px 0 8px; letter-spacing:-0.03em; }
        .st-col.s2 .st-price { color:#C4493A; }
        .st-col.s3 .st-price { color:#B37B1D; }
        .st-det { font-size:20px; line-height:1.38; color:#4A5968; min-height:58px; }
        .st-viz { flex:1; display:flex; align-items:flex-end; margin-top:26px; }
        .st-bar { width:100%; height:0%; background:#9EB3C9; }
        .st-col.s1 .st-bar { background:#1D4E89; }
        .st-col.s2 .st-bar { background:#C4493A; }
        .st-col.s3 .st-bar { background:#D4952A; }
        """
        js = """
        for (let i = 0; i < 4; i++) {
          const el = document.getElementById('card' + i);
          const bar = document.getElementById('sbar' + i);
          const dly = 0.2 + i * 0.85;
          const p = easeOutQuart((t - dly) / 0.65);
          if (el) { el.style.opacity = p; el.style.transform = `translateY(${(1 - p) * 20}px)`; }
          if (bar) {
            const th = parseFloat(bar.getAttribute('data-h') || '50');
            bar.style.height = (th * easeOutCubic((t - (dly + 0.15)) / 0.75)).toFixed(1) + '%';
          }
        }
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "01 / GIẢI PHẪU THƯƠNG VỤ · HỒ SƠ VINALINES"), source_note=source_note)

    # 4. EDITORIAL LINE CHART (`navy_line_chart` — Harmonious Editorial Navy + Warm Terracotta!)
    if tpl == "navy_line_chart":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        x_labels = list(spec.get("x_labels") or [])
        series_list = list(spec.get("series") or [])
        y_min = float(spec.get("y_min", 0))
        y_max = float(spec.get("y_max", 26))
        y_suffix = str(spec.get("y_suffix", "%"))

        svg_w, svg_h = 1744, 580
        pl, pr, pt, pb = 84, 56, 48, 64
        cw, ch = svg_w - pl - pr, svg_h - pt - pb

        grid_svg = []
        for gi in range(5):
            frac = gi / 4.0
            gy = pt + ch * (1.0 - frac)
            yv = y_min + frac * (y_max - y_min)
            ylbl = f"{int(round(yv))}{y_suffix}" if abs(yv - round(yv)) < 0.05 else f"{yv:.1f}{y_suffix}"
            grid_svg.append(
                f'<line x1="{pl}" y1="{gy:.1f}" x2="{svg_w-pr}" y2="{gy:.1f}" '
                f'stroke="{"#152233" if gi==0 else "#D8DDE3"}" stroke-width="{2 if gi==0 else 1}"/>'
            )
            grid_svg.append(
                f'<text x="{pl-16}" y="{gy+6:.1f}" text-anchor="end" fill="#586675" '
                f'font-family="IBMPlexMono, monospace" font-size="18" font-weight="500">{_esc(ylbl)}</text>'
            )

        n_x = max(2, len(x_labels))
        for xi, xl in enumerate(x_labels):
            xx = pl + (xi / (n_x - 1)) * cw
            grid_svg.append(f'<line x1="{xx:.1f}" y1="{pt+ch:.1f}" x2="{xx:.1f}" y2="{pt+ch+8:.1f}" stroke="#152233" stroke-width="1.5"/>')
            grid_svg.append(
                f'<text x="{xx:.1f}" y="{svg_h-18}" text-anchor="middle" fill="#152233" '
                f'font-family="IBMPlexMono, monospace" font-size="18" font-weight="600">{_esc(xl)}</text>'
            )

        # Crisp harmonious two-ink Bloomberg palette: Terracotta #C4493A (CPI) + Editorial Navy #1D4E89 (Interest Rate)
        col_map = {"red": "#C4493A", "blue": "#1D4E89", "gold": "#D4952A", "emerald": "#1F6F64"}
        paths_svg, markers_svg, legend_html = [], [], []
        for si, ser in enumerate(series_list):
            vals = [float(v) for v in (ser.get("values") or [])]
            if len(vals) < 2:
                continue
            col = col_map.get(str(ser.get("color") or "blue").lower(), "#1D4E89")
            pts = [
                (pl + (vi / (len(vals) - 1)) * cw, pt + ch * (1.0 - (v - y_min) / max(1e-6, y_max - y_min)))
                for vi, v in enumerate(vals)
            ]
            line_d = _linear_svg_path(pts)
            if si == 0:
                area_d = f"{line_d} L {pts[-1][0]:.1f} {pt+ch:.1f} L {pts[0][0]:.1f} {pt+ch:.1f} Z"
                paths_svg.append(f'<path d="{area_d}" fill="{col}" opacity="0.08" clip-path="url(#revealClip)"/>')
            paths_svg.append(f'<path d="{line_d}" fill="none" stroke="{col}" stroke-width="4" clip-path="url(#revealClip)"/>')
            legend_html.append(
                f'<div class="lg-item mono"><span class="lg-line" style="background:{col};"></span>{_esc(ser.get("name"))}</div>'
            )
            for mk in (ser.get("markers") or []):
                m_idx = int(mk.get("index", 0))
                if 0 <= m_idx < len(pts):
                    mx, my = pts[m_idx]
                    dx = int(mk.get("dx", 0))
                    dy = int(mk.get("dy", -42))
                    tx = max(pl + 92, min(svg_w - pr - 92, mx + dx))
                    ty = max(pt + 28, my + dy)
                    m_frac = m_idx / max(1, len(vals) - 1)
                    markers_svg.append(f"""
                    <g class="mk-grp" data-frac="{m_frac:.3f}" opacity="0">
                      <line x1="{mx:.1f}" y1="{my:.1f}" x2="{tx:.1f}" y2="{ty+12:.1f}" stroke="{col}" stroke-width="1.4"/>
                      <circle cx="{mx:.1f}" cy="{my:.1f}" r="6" fill="{col}" stroke="#F7F5F0" stroke-width="2.5"/>
                      <rect x="{tx-82:.1f}" y="{ty-22:.1f}" width="164" height="36" fill="#FFFFFF" stroke="{col}" stroke-width="1.8"/>
                      <text x="{tx:.1f}" y="{ty+2:.1f}" text-anchor="middle" fill="{col}" font-family="IBMPlexMono, monospace" font-size="19" font-weight="700">{_esc(mk.get('text'))}</text>
                    </g>""")

        body = f"""
        <div class="chrt-wrap">
          <div class="chrt-top">
            <div><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
            <div class="lg-bar">{"".join(legend_html)}</div>
          </div>
          <div class="chrt-box">
            <svg width="{svg_w}" height="{svg_h}" viewBox="0 0 {svg_w} {svg_h}">
              <defs><clipPath id="revealClip"><rect id="clipRect" x="0" y="0" width="0" height="{svg_h}"/></clipPath></defs>
              {"".join(grid_svg)}
              {"".join(paths_svg)}
              {"".join(markers_svg)}
            </svg>
          </div>
        </div>"""
        css = """
        .chrt-wrap { position:absolute; inset:0; padding:126px 88px 92px; display:flex; flex-direction:column; }
        .chrt-top { display:flex; justify-content:space-between; align-items:flex-end; gap:40px; margin-bottom:24px; }
        .chrt-top h1 { font-size:50px; } .chrt-top p { margin-top:8px; font-size:21px; }
        .lg-bar { display:flex; gap:28px; padding:10px 20px; border:1px solid var(--rule); background:#FFFFFF; }
        .lg-item { display:flex; align-items:center; gap:10px; font-size:14px; font-weight:700; color:#152233; text-transform:uppercase; white-space:nowrap; }
        .lg-line { width:26px; height:4px; display:inline-block; }
        .chrt-box { flex:1; display:flex; align-items:center; justify-content:center; }
        """
        js = f"""
        const p = easeOutCubic((t - 0.25) / Math.max(1.4, Math.min(3.2, dur * 0.55)));
        document.getElementById('clipRect').setAttribute('width', ({pl} + p * ({cw} + 30)).toFixed(1));
        document.querySelectorAll('.mk-grp').forEach(g => {{
          const mf = parseFloat(g.getAttribute('data-frac') || '0');
          g.setAttribute('opacity', easeOutCubic((p - mf + 0.04) / 0.12).toFixed(3));
        }});
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "DỮ LIỆU VĨ MÔ & THỊ TRƯỜNG TÀI CHÍNH"), source_note=source_note)

    # 5. ARCHIVAL EXCERPT (`article_highlighter`)
    if tpl == "article_highlighter":
        doc_header = _esc(spec.get("doc_header") or "HỒ SƠ CÔNG KHAI")
        doc_date = _esc(spec.get("doc_date") or "")
        headline = _esc(spec.get("headline") or "")
        paras = list(spec.get("paragraphs") or [])
        hl_phrase = str(spec.get("highlight_phrase") or "")
        para_html_list = []
        for ptxt in paras:
            escaped = _esc(ptxt)
            if hl_phrase and hl_phrase.lower() in ptxt.lower():
                i0 = ptxt.lower().find(hl_phrase.lower())
                pre = _esc(ptxt[:i0])
                mid = _esc(ptxt[i0 : i0 + len(hl_phrase)])
                post = _esc(ptxt[i0 + len(hl_phrase) :])
                escaped = f'{pre}<span class="hl-wrap"><span class="hl-ink" id="hlink"></span><span class="hl-txt">{mid}</span></span>{post}'
            para_html_list.append(f'<p class="doc-p">{escaped}</p>')
        body = f"""
        <div class="doc-wrap">
          <div class="doc-sheet" id="sheet">
            <div class="doc-bar mono"><span>{doc_header}</span><span>{doc_date}</span></div>
            <h2 class="doc-hl sw-h1">{headline}</h2>
            <div class="doc-body">{"".join(para_html_list)}</div>
          </div>
        </div>"""
        css = """
        .doc-wrap { position:absolute; inset:0; padding:134px 160px 104px; display:flex; align-items:center; justify-content:center; }
        .doc-sheet { width:100%; background:#FFFFFF; border:1px solid #D8DDE3; border-top:5px solid #1D4E89; padding:54px 72px 60px; }
        .doc-bar { display:flex; justify-content:space-between; font-size:15px; font-weight:700; letter-spacing:0.12em; color:#1D4E89;
                   padding-bottom:18px; border-bottom:1px solid #D8DDE3; margin-bottom:28px; text-transform:uppercase; }
        .doc-hl { font-size:44px; line-height:1.12; margin-bottom:30px; }
        .doc-body { display:flex; flex-direction:column; gap:20px; }
        .doc-p { font-family:'SpaceGrotesk', sans-serif; font-size:27px; line-height:1.52; color:#2C3B4B; }
        .hl-wrap { position:relative; display:inline; padding:2px 6px; }
        .hl-ink { position:absolute; left:0; top:0; bottom:0; width:0%; background:#F2DC84; z-index:1; }
        .hl-txt { position:relative; z-index:2; font-weight:700; color:#152233; }
        """
        js = """
        const pIn = easeOutQuart(t / 0.65);
        const sh = document.getElementById('sheet');
        sh.style.opacity = pIn; sh.style.transform = `translateY(${(1 - pIn) * 24}px)`;
        const hl = document.getElementById('hlink');
        if (hl) hl.style.width = (100 * easeOutCubic((t - 0.9) / 1.1)).toFixed(1) + '%';
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "TRÍCH LỤC HỒ SƠ CÔNG KHAI"), source_note=source_note)

    # 6. EDITORIAL 50/50 SPLIT VERSUS (`diagonal_versus` — Warm Ivory + Teal Left vs Deep Stately Navy + Ochre Right!)
    if tpl == "diagonal_versus":
        left = dict(spec.get("left") or {})
        right = dict(spec.get("right") or {})
        l_pts = "".join(f'<div class="vs-pt" data-side="l" data-i="{i}"><span class="vp-idx mono">0{i+1}</span>{_esc(p)}</div>' for i, p in enumerate(list(left.get("points") or [])[:3]))
        r_pts = "".join(f'<div class="vs-pt" data-side="r" data-i="{i}"><span class="vp-idx mono">0{i+1}</span>{_esc(p)}</div>' for i, p in enumerate(list(right.get("points") or [])[:3]))

        if not is_vert:
            body = f"""
            <div class="vs-grid">
              <div class="vs-half vs-light">
                <div class="vs-tag mono teal">{_esc(left.get('tag'))}</div>
                <div class="vs-tit sw-h1">{_esc(left.get('title'))}</div>
                <div class="vs-met mono teal">{_esc(left.get('metric'))}</div>
                <div class="vs-rule teal"></div>
                <div class="vs-list">{l_pts}</div>
              </div>
              <div class="vs-half vs-navy">
                <div class="vs-tag mono ochre">{_esc(right.get('tag'))}</div>
                <div class="vs-tit sw-h1">{_esc(right.get('title'))}</div>
                <div class="vs-met mono ochre">{_esc(right.get('metric'))}</div>
                <div class="vs-rule ochre"></div>
                <div class="vs-list">{r_pts}</div>
              </div>
              <div class="vs-mid-badge mono" id="orb">VS</div>
            </div>"""
            css = """
            .vs-grid { position:absolute; inset:0; display:grid; grid-template-columns:1fr 1fr; }
            .vs-half { padding:130px 84px 90px; display:flex; flex-direction:column; justify-content:center; }
            .vs-light { background:#F7F5F0; color:#152233; }
            .vs-navy { background:#16263A; color:#FAF8F3; }
            .vs-tag { font-size:14px; font-weight:700; letter-spacing:0.14em; text-transform:uppercase; margin-bottom:16px; }
            .vs-tag.teal { color:#1F6F64; } .vs-tag.ochre { color:#E5AE44; }
            .vs-tit { font-size:64px; color:inherit; }
            .vs-met { font-size:52px; font-weight:700; margin:14px 0 28px; letter-spacing:-0.02em; }
            .vs-met.teal { color:#1F6F64; } .vs-met.ochre { color:#E5AE44; }
            .vs-rule { height:3px; width:100%; margin-bottom:28px; }
            .vs-rule.teal { background:#1F6F64; } .vs-rule.ochre { background:#E5AE44; }
            .vs-list { display:flex; flex-direction:column; gap:18px; }
            .vs-pt { display:flex; align-items:baseline; gap:16px; padding-bottom:16px; border-bottom:1px solid #D8DDE3;
                     font-size:24px; font-weight:500; line-height:1.38; opacity:0; }
            .vs-navy .vs-pt { border-bottom-color:#2A3E57; color:#E8EEF4; }
            .vp-idx { font-size:14px; font-weight:700; color:#1F6F64; flex-shrink:0; }
            .vs-navy .vp-idx { color:#E5AE44; }
            .vs-mid-badge { position:absolute; left:50%; top:50%; transform:translate(-50%,-50%);
                            width:72px; height:72px; background:#E5AE44; color:#16263A;
                            display:flex; align-items:center; justify-content:center; font-size:24px; font-weight:700; }
            """
        else:
            body = f"""
            <div class="vs-vert">
              <div class="vs-pane vs-light">
                <div class="vs-tag mono teal">{_esc(left.get('tag'))}</div>
                <div class="vs-row-h"><span class="vs-tit sw-h1">{_esc(left.get('title'))}</span><span class="vs-met mono teal">{_esc(left.get('metric'))}</span></div>
                <div class="vs-list">{l_pts}</div>
              </div>
              <div class="vs-div"><span class="vs-mid-badge mono" id="orb">VS</span></div>
              <div class="vs-pane vs-navy">
                <div class="vs-tag mono ochre">{_esc(right.get('tag'))}</div>
                <div class="vs-row-h"><span class="vs-tit sw-h1">{_esc(right.get('title'))}</span><span class="vs-met mono ochre">{_esc(right.get('metric'))}</span></div>
                <div class="vs-list">{r_pts}</div>
              </div>
            </div>"""
            css = """
            .vs-vert { position:absolute; inset:0; display:flex; flex-direction:column; padding-bottom:540px; background:#16263A; }
            .vs-pane { flex:1; padding:54px 72px; display:flex; flex-direction:column; justify-content:center; }
            .vs-light { background:#F7F5F0; color:#152233; padding-top:110px; }
            .vs-navy { background:#16263A; color:#FAF8F3; }
            .vs-div { height:3px; background:#E5AE44; position:relative; }
            .vs-mid-badge { position:absolute; left:72px; top:50%; transform:translateY(-50%);
                            padding:6px 16px; background:#E5AE44; color:#16263A; font-size:18px; font-weight:700; }
            .vs-tag { font-size:15px; font-weight:700; letter-spacing:0.12em; margin-bottom:10px; }
            .vs-tag.teal { color:#1F6F64; } .vs-tag.ochre { color:#E5AE44; }
            .vs-row-h { display:flex; flex-direction:column; gap:6px; margin-bottom:20px; }
            .vs-tit { font-size:48px; color:inherit; }
            .vs-met { font-size:40px; font-weight:700; }
            .vs-met.teal { color:#1F6F64; } .vs-met.ochre { color:#E5AE44; }
            .vs-list { display:flex; flex-direction:column; gap:12px; }
            .vs-pt { display:flex; gap:14px; font-size:23px; font-weight:500; padding-top:10px; border-top:1px solid #D8DDE3; opacity:0; }
            .vs-navy .vs-pt { border-top-color:#2A3E57; color:#E8EEF4; }
            .vp-idx { font-size:15px; font-weight:700; color:#1F6F64; }
            .vs-navy .vp-idx { color:#E5AE44; }
            """
        js = """
        const pO = easeOutQuart(t / 0.45);
        const orb = document.getElementById('orb');
        if (orb) orb.style.opacity = pO;
        document.querySelectorAll('.vs-pt').forEach(el => {
          const idx = parseInt(el.getAttribute('data-i') || '0', 10);
          const side = el.getAttribute('data-side');
          const dly = 0.35 + idx * 0.30 + (side === 'r' ? 0.15 : 0);
          const p = easeOutCubic((t - dly) / 0.40);
          el.style.opacity = p;
          el.style.transform = `translateY(${(1 - p) * 14}px)`;
        });
        """
        return _swiss_shell(w, h, body, css, js, theme="light", show_topbar=False)

    # 7. 3-COLUMN EDITORIAL STRUCTURE (`paper_three_nodes` — Terracotta / Ochre / Teal or Navy accents!)
    if tpl == "paper_three_nodes":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        nodes = list(spec.get("nodes") or [])[:3]
        pal = {"red": "#C4493A", "amber": "#D4952A", "green": "#1F6F64", "blue": "#1D4E89"}
        cards_html = []
        for i, nd in enumerate(nodes):
            acc = pal.get(str(nd.get("color") or "blue").lower(), "#1D4E89")
            pts = "".join(f'<div class="p-line">{_esc(b)}</div>' for b in list(nd.get("bullets") or [])[:2])
            cards_html.append(f"""
            <div class="p-col" id="pc{i}" style="--acc:{acc};">
              <div class="p-num mono">0{i+1}</div>
              <div class="p-badge mono">{_esc(nd.get('badge'))}</div>
              <div class="p-title sw-h1">{_esc(nd.get('title'))}</div>
              <div class="p-metric mono">{_esc(nd.get('metric'))}</div>
              <div class="p-rule"></div>
              <div class="p-lines">{pts}</div>
            </div>""")
        body = f"""
        <div class="pl-wrap">
          <div class="pl-head"><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
          <div class="pl-grid">{"".join(cards_html)}</div>
        </div>"""
        css = """
        .pl-wrap { position:absolute; inset:0; padding:126px 88px 94px; display:flex; flex-direction:column; }
        .pl-head h1 { font-size:52px; } .pl-head p { margin-top:10px; font-size:22px; }
        .pl-grid { flex:1; display:grid; grid-template-columns:repeat(3, 1fr); gap:36px; margin-top:42px; }
        .p-col { padding:34px 32px; background:#FFFFFF; border:1px solid var(--rule); border-top:5px solid var(--acc); display:flex; flex-direction:column; opacity:0; }
        .p-num { font-size:42px; font-weight:700; color:#C4CDD8; line-height:1; margin-bottom:20px; }
        .p-badge { font-size:13px; font-weight:700; letter-spacing:0.12em; color:var(--acc); text-transform:uppercase; }
        .p-title { margin-top:8px; font-size:38px; }
        .p-metric { margin-top:12px; font-size:25px; font-weight:700; color:var(--acc); }
        .p-rule { height:1px; background:#D8DDE3; margin:24px 0; }
        .p-lines { display:flex; flex-direction:column; gap:16px; }
        .p-line { font-size:22px; line-height:1.42; color:#2C3B4B; padding-left:16px; border-left:3px solid var(--acc); }
        """
        js = """
        for (let i = 0; i < 3; i++) {
          const el = document.getElementById('pc' + i);
          if (!el) continue;
          const p = easeOutQuart((t - (0.2 + i * 0.42)) / 0.65);
          el.style.opacity = p; el.style.transform = `translateY(${(1 - p) * 24}px)`;
        }
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "CẤU TRÚC PHÂN TÍCH THỂ CHẾ"), source_note=source_note)

    # 8. HORIZONTAL DOMINO TIMELINE (`paper_domino_flow` — Navy Progression -> Ochre -> Terracotta)
    if tpl == "paper_domino_flow":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        steps = list(spec.get("steps") or [])[:5]
        step_cols = ["#1D4E89", "#1D4E89", "#D4952A", "#C4493A", "#C4493A"]
        nodes = []
        for i, st in enumerate(steps):
            c = step_cols[min(i, len(step_cols) - 1)]
            nodes.append(f"""
            <div class="dm-col" id="dm{i}" style="--sc:{c};">
              <div class="dm-idx mono">0{i+1}</div>
              <div class="dm-yr mono">{_esc(st.get('year'))}</div>
              <div class="dm-t sw-h1">{_esc(st.get('title'))}</div>
              <div class="dm-d">{_esc(st.get('detail'))}</div>
            </div>""")
        body = f"""
        <div class="dm-wrap">
          <div class="dm-head"><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
          <div class="dm-rail-wrap"><div class="dm-rail-bg"></div><div class="dm-rail-fill" id="railFill"></div></div>
          <div class="dm-grid">{"".join(nodes)}</div>
        </div>"""
        css = f"""
        .dm-wrap {{ position:absolute; inset:0; padding:126px 88px 94px; display:flex; flex-direction:column; }}
        .dm-head h1 {{ font-size:50px; }} .dm-head p {{ margin-top:8px; font-size:21px; }}
        .dm-rail-wrap {{ position:relative; height:4px; background:#D8DDE3; margin:48px 0 36px; }}
        .dm-rail-fill {{ position:absolute; left:0; top:0; bottom:0; width:0%; background:#1D4E89; }}
        .dm-grid {{ flex:1; display:grid; grid-template-columns:repeat({max(2, len(steps))}, 1fr); gap:22px; }}
        .dm-col {{ padding:26px 22px; background:#FFFFFF; border:1px solid var(--rule); border-top:4px solid var(--sc); display:flex; flex-direction:column; opacity:0; }}
        .dm-idx {{ font-size:34px; font-weight:700; color:#C4CDD8; margin-bottom:14px; }}
        .dm-yr {{ font-size:15px; font-weight:700; letter-spacing:0.08em; color:var(--sc); margin-bottom:8px; }}
        .dm-t {{ font-size:26px; text-transform:uppercase; margin-bottom:14px; line-height:1.12; }}
        .dm-d {{ font-size:19px; line-height:1.42; color:#3E4D5D; }}
        """
        js = f"""
        document.getElementById('railFill').style.width = (100 * easeOutCubic((t - 0.2) / 3.2)).toFixed(1) + '%';
        for (let i = 0; i < {len(steps)}; i++) {{
          const el = document.getElementById('dm' + i);
          if (!el) continue;
          const p = easeOutQuart((t - (0.2 + i * 0.6)) / 0.5);
          el.style.opacity = p; el.style.transform = `translateY(${{(1 - p) * 20}}px)`;
        }}
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "CƠ CHẾ TRUYỀN DẪN RỦI RO HỆ THỐNG"), source_note=source_note)

    # 9. PHOTO-HEADER INTERNATIONAL COMPARISON (`three_cards_compare`)
    if tpl == "three_cards_compare":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        cards = list(spec.get("cards") or [])[:3]
        cards_html = []
        for i, cd in enumerate(cards):
            p_uri = _extract_frame_data_uri(cd.get("photo_video_path"), float(cd.get("photo_time_sec", 30.0)), width=900)
            cards_html.append(f"""
            <div class="ic-card" id="ic{i}">
              <div class="ic-photo" style="background-image:url('{p_uri}');">
                <div class="ic-grad"></div>
                <div class="ic-country mono">{_esc(cd.get('country'))}</div>
                <div class="ic-name sw-h1">{_esc(cd.get('name'))}</div>
              </div>
              <div class="ic-body">
                <div class="ic-row pro"><div class="ic-lbl mono">{_esc(cd.get('pro_label') or 'ĐIỂM MẠNH CỐT LÕI')}</div><div class="ic-txt">{_esc(cd.get('pro'))}</div></div>
                <div class="ic-row con"><div class="ic-lbl mono">{_esc(cd.get('con_label') or 'MẶT TRÁI & GIỚI HẠN')}</div><div class="ic-txt">{_esc(cd.get('con'))}</div></div>
              </div>
            </div>""")
        body = f"""
        <div class="ic-wrap">
          <div class="ic-head"><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
          <div class="ic-grid">{"".join(cards_html)}</div>
        </div>"""
        css = """
        .ic-wrap { position:absolute; inset:0; padding:126px 88px 92px; display:flex; flex-direction:column; }
        .ic-head h1 { font-size:50px; } .ic-head p { margin-top:6px; font-size:21px; }
        .ic-grid { flex:1; display:grid; grid-template-columns:repeat(3, 1fr); gap:32px; margin-top:28px; }
        .ic-card { background:#FFFFFF; border:1px solid var(--rule); border-top:4px solid #1D4E89; display:flex; flex-direction:column; opacity:0; }
        .ic-photo { position:relative; height:210px; background-size:cover; background-position:center; padding:20px 24px; display:flex; flex-direction:column; justify-content:flex-end; }
        .ic-grad { position:absolute; inset:0; background:linear-gradient(180deg, rgba(22,38,58,0.12), rgba(22,38,58,0.86)); }
        .ic-country { position:relative; z-index:2; font-size:13px; font-weight:700; letter-spacing:0.14em; color:#E5AE44; }
        .ic-name { position:relative; z-index:2; font-size:38px; color:#FFFFFF; }
        .ic-body { flex:1; padding:22px 24px; display:flex; flex-direction:column; gap:16px; }
        .ic-row { flex:1; padding:14px 16px; }
        .ic-row.pro { background:#F2F7F6; border-left:3px solid #1F6F64; }
        .ic-row.con { background:#FAF4F2; border-left:3px solid #C4493A; }
        .ic-lbl { font-size:12px; font-weight:700; letter-spacing:0.10em; margin-bottom:6px; color:#1F6F64; }
        .con .ic-lbl { color:#C4493A; }
        .ic-txt { font-size:19px; line-height:1.40; color:#2C3B4B; }
        """
        js = """
        for (let i = 0; i < 3; i++) {
          const el = document.getElementById('ic' + i);
          if (!el) continue;
          const p = easeOutQuart((t - (0.2 + i * 0.42)) / 0.65);
          el.style.opacity = p; el.style.transform = `translateY(${(1 - p) * 24}px)`;
        }
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "ĐỐI CHIẾU QUỐC TẾ HAI CHIỀU"), source_note=source_note)

    # 10. EDITORIAL BAR CHART (`paper_bar_chart` — Rich Editorial Navy / Ochre / Terracotta / Teal on Warm Ivory!)
    if tpl == "paper_bar_chart":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        bars = list(spec.get("bars") or [])
        badge = _esc(spec.get("callout_badge") or "")
        callout_label = _esc(spec.get("callout_label") or "TỶ LỆ THU HỒI THỰC TẾ")
        bar_pal = {
            "terracotta": "#C4493A", "crimson": "#C4493A", "red": "#C4493A",
            "navy": "#1D4E89", "blue": "#1D4E89",
            "ochre": "#D4952A", "gold": "#D4952A",
            "teal": "#1F6F64", "green": "#1F6F64",
        }
        max_v = max([float(b.get("value", 1)) for b in bars] or [1.0])
        bars_html = []
        for idx, b in enumerate(bars):
            pct = max(7.0, (float(b.get("value", 0)) / max_v) * 100.0)
            bar_col = bar_pal.get(str(b.get("color") or "").strip().lower(), "#D4952A")
            val_col = "#B37B1D" if bar_col == "#D4952A" else bar_col
            bars_html.append(f"""
            <div class="sb-col" style="--bcol:{bar_col};--vcol:{val_col};">
              <div class="sb-track">
                <div class="sb-bar-wrap" id="sbb{idx}" data-pct="{pct:.1f}">
                  <div class="sb-val mono">{_esc(b.get('display'))}</div>
                  <div class="sb-bar"></div>
                </div>
              </div>
              <div class="sb-lbl">{_esc(b.get('label'))}</div>
            </div>""")

        pad_x = 76 if is_vert else 88
        pad_top = 158 if is_vert else 126
        pad_bot = 630 if is_vert else 110
        side_pad = (28 if is_vert else (180 if len(bars) <= 2 else 110))
        body = f"""
        <div class="sb-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          <h1 class="sw-h1 sb-h1">{title}</h1>
          <p class="sw-sub sb-sub">{sub}</p>
          <div class="sb-chart-area">
            <div class="sb-gridlines">
              <div class="gl"></div><div class="gl"></div><div class="gl"></div><div class="gl"></div>
            </div>
            <div class="sb-bars">{"".join(bars_html)}</div>
          </div>
          <div class="sb-takeaway" id="sbadge">
            <span class="tk-k mono">{callout_label}</span>
            <span class="tk-v">{badge}</span>
          </div>
        </div>"""
        css = f"""
        .sb-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:stretch; text-align:left; }}
        .sb-h1 {{ font-size:{52 if is_vert else 54}px; max-width:100%; line-height:1.12; }}
        .sb-sub {{ margin-top:12px; font-size:{23 if is_vert else 22}px; }}
        .sb-chart-area {{ position:relative; flex:1; margin:44px 0 34px; display:flex; flex-direction:column; justify-content:flex-end; }}
        .sb-gridlines {{ position:absolute; left:0; right:0; top:12px; bottom:58px; display:flex; flex-direction:column; justify-content:space-between; pointer-events:none; }}
        .gl {{ width:100%; height:1px; background:#D8DDE3; }}
        .sb-bars {{ position:relative; z-index:5; height:100%; display:grid; grid-template-columns:repeat({max(2, len(bars))}, 1fr); gap:{44 if is_vert else (140 if len(bars) <= 2 else 96)}px; padding:0 {side_pad}px; }}
        .sb-col {{ display:flex; flex-direction:column; height:100%; justify-content:flex-end; }}
        .sb-track {{ flex:1; display:flex; align-items:flex-end; border-bottom:2.5px solid #152233; }}
        .sb-bar-wrap {{ width:100%; height:0%; display:flex; flex-direction:column; align-items:flex-start; justify-content:flex-end; }}
        .sb-val {{ font-size:{48 if is_vert else 48}px; font-weight:700; margin-bottom:10px; white-space:nowrap; letter-spacing:-0.03em; color:var(--vcol); }}
        .sb-bar {{ width:100%; flex:1; min-height:22px; background:var(--bcol); }}
        .sb-lbl {{ margin-top:14px; font-size:{21 if is_vert else 21}px; font-weight:600; color:#152233; }}
        .sb-takeaway {{ display:flex; flex-direction:column; gap:6px; padding:18px 24px; background:#ECEFF3;
                        border-left:5px solid #1D4E89; opacity:0; }}
        .tk-k {{ font-size:13px; font-weight:700; letter-spacing:0.12em; color:#1D4E89; }}
        .tk-v {{ font-family:'InterTight', sans-serif; font-size:{26 if is_vert else 26}px; font-weight:800; color:#152233; letter-spacing:-0.01em; line-height:1.22; }}
        """
        js = f"""
        for (let i = 0; i < {len(bars)}; i++) {{
          const bar = document.getElementById('sbb' + i);
          if (!bar) continue;
          const pct = parseFloat(bar.getAttribute('data-pct') || '50');
          const p = easeOutQuart((t - (0.2 + i * 0.45)) / 0.85);
          bar.style.height = (pct * p).toFixed(1) + '%';
        }}
        const pb = easeOutCubic((t - 1.15) / 0.5);
        const bd = document.getElementById('sbadge');
        bd.style.opacity = pb;
        bd.style.transform = `translateY(${{(1 - pb) * 14}}px)`;
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "01 / HỒ SƠ ĐẤU GIÁ VINALINES"), source_note=source_note)

    # 10b. PARADOXA DOT MATRIX COMPARE (`dot_matrix_compare` — 10x10 Editorial Counterfactual Dots)
    if tpl == "dot_matrix_compare":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        left = dict(spec.get("left") or {})
        right = dict(spec.get("right") or {})
        badge = _esc(spec.get("callout_badge") or "")
        dot_pal = {"terracotta": "#C4493A", "crimson": "#C4493A", "red": "#C4493A", "navy": "#1D4E89", "blue": "#1D4E89", "ochre": "#D4952A", "teal": "#1F6F64"}

        def _panel_html(side_id: str, side: dict[str, Any], default_col: str) -> str:
            lit = max(0, int(side.get("lit_count", 40)))
            total = max(1, int(side.get("total_dots", 100)))
            col_hex = dot_pal.get(str(side.get("color") or "").strip().lower(), default_col)
            dots = "".join(
                f'<div class="dmc-dot" data-side="{side_id}" data-idx="{i}" data-hot="{"1" if i < lit else "0"}" style="--dcol:{col_hex};"></div>'
                for i in range(total)
            )
            return f"""
            <div class="dmc-panel" id="dmp_{side_id}" style="--pcol:{col_hex};">
              <div class="dmc-top">
                <div class="dmc-tag mono">{_esc(side.get('tag'))}</div>
                <div class="dmc-met mono">{_esc(side.get('metric'))}</div>
                <div class="dmc-sub">{_esc(side.get('sub'))}</div>
              </div>
              <div class="dmc-grid">{dots}</div>
            </div>"""

        pad_x = 72 if is_vert else 88
        pad_top = 158 if is_vert else 124
        pad_bot = 635 if is_vert else 104
        body = f"""
        <div class="dmc-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          <div class="dmc-head">
            <h1 class="sw-h1">{title}</h1>
            <p class="sw-sub">{sub}</p>
          </div>
          <div class="dmc-cols">
            {_panel_html('l', left, '#C4493A')}
            {_panel_html('r', right, '#1D4E89')}
          </div>
          {f'<div class="dmc-badge mono" id="dmcBadge">{badge}</div>' if badge else ''}
        </div>"""
        css = f"""
        .dmc-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; }}
        .dmc-head h1 {{ font-size:{46 if is_vert else 50}px; line-height:1.12; }}
        .dmc-head p {{ margin-top:8px; font-size:{21 if is_vert else 21}px; }}
        .dmc-cols {{ flex:1; display:grid; grid-template-columns:{"1fr" if is_vert else "1fr 1fr"}; gap:{24 if is_vert else 54}px; margin-top:{24 if is_vert else 28}px; align-items:stretch; }}
        .dmc-panel {{ background:#FFFFFF; border:1px solid var(--rule); border-top:5px solid var(--pcol);
                      padding:{24 if is_vert else 28}px {28 if is_vert else 34}px; display:flex;
                      flex-direction:{"row" if is_vert else "column"}; justify-content:space-between; align-items:{"center" if is_vert else "stretch"}; gap:20px; opacity:0; }}
        .dmc-top {{ display:flex; flex-direction:column; flex:1; }}
        .dmc-tag {{ font-size:{15 if is_vert else 14}px; font-weight:700; letter-spacing:0.10em; color:var(--pcol); text-transform:uppercase; }}
        .dmc-met {{ font-size:{64 if is_vert else 74}px; font-weight:700; color:var(--pcol); line-height:1.04; margin:8px 0 6px; letter-spacing:-0.03em; }}
        .dmc-sub {{ font-size:{20 if is_vert else 20}px; color:#3E4D5D; line-height:1.34; }}
        .dmc-grid {{ display:grid; grid-template-columns:repeat(10, 1fr); gap:{7 if is_vert else 9}px;
                     width:{280 if is_vert else 360}px; flex-shrink:0; align-self:center; margin-top:{"0" if is_vert else "8px"}; }}
        .dmc-dot {{ aspect-ratio:1; border-radius:50% !important; background:#DCE3EC; }}
        .dmc-badge {{ margin-top:{20 if is_vert else 22}px; padding:{14 if is_vert else 15}px 22px; background:#ECEFF3;
                      border-left:5px solid #C4493A; font-size:{19 if is_vert else 18}px; font-weight:700; color:#152233; line-height:1.25; opacity:0; }}
        """
        js = """
        const pl = easeOutQuart(t / 0.50);
        const pr = easeOutQuart((t - 0.25) / 0.50);
        const elL = document.getElementById('dmp_l');
        const elR = document.getElementById('dmp_r');
        if (elL) { elL.style.opacity = pl; elL.style.transform = `translateY(${(1 - pl) * 18}px)`; }
        if (elR) { elR.style.opacity = pr; elR.style.transform = `translateY(${(1 - pr) * 18}px)`; }
        document.querySelectorAll('.dmc-dot').forEach(d => {
          const isHot = d.getAttribute('data-hot') === '1';
          const idx = parseInt(d.getAttribute('data-idx') || '0', 10);
          const side = d.getAttribute('data-side');
          const dly = (side === 'r' ? 0.45 : 0.20) + Math.floor(idx / 10) * 0.05;
          d.style.opacity = easeOutCubic((t - dly) / 0.25);
          if (isHot) {
            const pHot = easeOutCubic((t - (0.65 + idx * 0.018)) / 0.25);
            if (pHot > 0.1) d.style.background = getComputedStyle(d).getPropertyValue('--dcol').trim();
          }
        });
        const bd = document.getElementById('dmcBadge');
        if (bd) { const pb = easeOutCubic((t - 1.55) / 0.45); bd.style.opacity = pb; bd.style.transform = `translateY(${(1 - pb) * 12}px)`; }
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "DỮ LIỆU ĐỐI CHỨNG ĐÓNG CỬA"), source_note=source_note)

    # 10c. PARADOXA QUOTE EVIDENCE CARD (`quote_evidence_card` — Left Accent Bar + Flat Highlighter)
    if tpl == "quote_evidence_card":
        title = _esc(spec.get("title") or "")
        sub = _esc(spec.get("subtitle") or "")
        quotes = list(spec.get("quotes") or [])[:2]
        acc_pal = {"terracotta": "#C4493A", "crimson": "#C4493A", "red": "#C4493A", "navy": "#1D4E89", "blue": "#1D4E89", "ochre": "#D4952A", "teal": "#1F6F64"}
        cards_html = []
        for idx, q in enumerate(quotes):
            col = acc_pal.get(str(q.get("accent") or "terracotta").strip().lower(), "#C4493A")
            q_raw = str(q.get("quote") or "")
            hl = str(q.get("highlight_phrase") or "")
            q_esc = _esc(q_raw)
            if hl and hl.lower() in q_raw.lower():
                i0 = q_raw.lower().find(hl.lower())
                q_esc = (
                    f'{_esc(q_raw[:i0])}'
                    f'<span class="q-hl-wrap"><span class="q-hl-ink" id="qhl{idx}"></span><span class="q-hl-txt">{_esc(q_raw[i0:i0+len(hl)])}</span></span>'
                    f'{_esc(q_raw[i0+len(hl):])}'
                )
            cards_html.append(f"""
            <div class="qe-card" id="qec{idx}" style="--qacc:{col};">
              <div class="qe-meta mono">{_esc(q.get('meta'))}</div>
              <div class="qe-quote">“{q_esc}”</div>
              <div class="qe-foot">
                <span class="qe-author">{_esc(q.get('author'))}</span>
                <span class="qe-detail mono">{_esc(q.get('detail'))}</span>
              </div>
            </div>""")

        pad_x = 72 if is_vert else 108
        pad_top = 158 if is_vert else 126
        pad_bot = 630 if is_vert else 106
        body = f"""
        <div class="qe-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          <div class="qe-head"><h1 class="sw-h1">{title}</h1><p class="sw-sub">{sub}</p></div>
          <div class="qe-list">{"".join(cards_html)}</div>
        </div>"""
        css = f"""
        .qe-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; }}
        .qe-head h1 {{ font-size:{46 if is_vert else 50}px; line-height:1.12; }}
        .qe-head p {{ margin-top:8px; font-size:{21 if is_vert else 21}px; }}
        .qe-list {{ flex:1; display:flex; flex-direction:column; justify-content:center; gap:28px; margin-top:24px; }}
        .qe-card {{ background:#FFFFFF; border:1px solid var(--rule); border-left:6px solid var(--qacc);
                    padding:{30 if is_vert else 38}px {34 if is_vert else 46}px; display:flex; flex-direction:column; gap:16px; opacity:0; }}
        .qe-meta {{ font-size:{15 if is_vert else 14}px; font-weight:700; letter-spacing:0.10em; color:var(--qacc); text-transform:uppercase; }}
        .qe-quote {{ font-family:'InterTight', sans-serif; font-weight:700; font-size:{34 if is_vert else (38 if len(quotes)==1 else 30)}px;
                     line-height:1.28; color:#152233; letter-spacing:-0.015em; }}
        .q-hl-wrap {{ position:relative; display:inline; padding:2px 6px; }}
        .q-hl-ink {{ position:absolute; left:0; top:0; bottom:0; width:0%; background:#F2DC84; z-index:1; }}
        .q-hl-txt {{ position:relative; z-index:2; }}
        .qe-foot {{ display:flex; justify-content:space-between; align-items:baseline; gap:16px; padding-top:14px; border-top:1px solid #D8DDE3; flex-wrap:wrap; }}
        .qe-author {{ font-size:{22 if is_vert else 21}px; font-weight:700; color:#152233; }}
        .qe-detail {{ font-size:{15 if is_vert else 14}px; font-weight:600; color:#586675; text-transform:uppercase; letter-spacing:0.06em; }}
        """
        js = f"""
        for (let i = 0; i < {len(quotes)}; i++) {{
          const el = document.getElementById('qec' + i);
          if (el) {{
            const p = easeOutQuart((t - (0.15 + i * 0.55)) / 0.55);
            el.style.opacity = p; el.style.transform = `translateY(${{(1 - p) * 20}}px)`;
          }}
          const hl = document.getElementById('qhl' + i);
          if (hl) hl.style.width = (100 * easeOutCubic((t - (0.75 + i * 0.55)) / 0.90)).toFixed(1) + '%';
        }}
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "HỒ SƠ NHÂN CHỨNG QUỐC TẾ"), source_note=source_note)

    # 10b. BATTLECRY VS DOSSIER BOARD (`battlecry_vs_board` — Charcoal #141413 + Crisp Entity Cards + Threshold Counter)
    if tpl == "battlecry_vs_board":
        headline = _esc(spec.get("headline") or "")
        left = spec.get("left") or {}
        right = spec.get("right") or {}
        vs_label = _esc(spec.get("vs_label") or "VS")
        thresh_label = _esc(spec.get("threshold_label") or "")
        thresh_val = int(spec.get("threshold_value") or 0)
        thresh_suffix = _esc(spec.get("threshold_suffix") or "")
        thresh_sub = _esc(spec.get("threshold_sub") or "")
        l_img = _extract_frame_data_uri(
            left.get("video_path"),
            time_sec=float(left.get("frame_sec") or 5.0),
            width=640,
            crop_margin_pct=float(left.get("crop_margin_pct") or 0.0),
        )
        r_img = _extract_frame_data_uri(
            right.get("video_path"),
            time_sec=float(right.get("frame_sec") or 5.0),
            width=640,
            crop_margin_pct=float(right.get("crop_margin_pct") or 0.0),
        )
        l_badge_col = _esc(left.get("badge_color") or "#C4493A")
        r_badge_col = _esc(right.get("badge_color") or "#1D4E89")
        raw_headline = str(spec.get("headline") or "")
        raw_thresh_txt = f"{thresh_val}{spec.get('threshold_suffix') or ''}"
        pad_x = 56 if is_vert else 88
        pad_top = 148 if is_vert else 96
        pad_bot = 460 if is_vert else safe_bot_16x9
        img_h = 260 if is_vert else (136 if telop_safe_16x9 else 196)
        head_px = (44 if len(raw_headline) > 24 else 50) if is_vert else (40 if len(raw_headline) > 24 else 46)
        ename_px = 34 if is_vert else (32 if telop_safe_16x9 else 36)
        tnum_px = (44 if len(raw_thresh_txt) > 16 else 54) if is_vert else (38 if len(raw_thresh_txt) > 16 else 48)
        body = f"""
        <div class="bc-vs-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          <div class="sw-h1 bc-vs-head" id="bcVsHead" style="font-size:{head_px}px;">{headline}</div>
          <div class="bc-vs-grid">
            <div class="bc-entity" id="bcCardL" style="border-top:5px solid {l_badge_col};">
              <div class="bc-ekicker" style="color:{l_badge_col};"><span class="bc-edot" style="background:{l_badge_col};"></span>{_esc(left.get('badge') or '')}</div>
              <div class="bc-ename">{_esc(left.get('name') or '')}</div>
              <div class="bc-esub">{_esc(left.get('sub') or '')}</div>
              <div class="bc-ephoto-wrap" style="min-height:{img_h}px;">
                {f'<img src="{l_img}" id="bcImgL" class="bc-ephoto" />' if l_img else ''}
              </div>
            </div>
            <div class="bc-vs-axis" id="bcVsPill">
              <span class="bc-vs-line"></span>
              <span class="bc-vs-mono mono">{vs_label}</span>
              <span class="bc-vs-line"></span>
            </div>
            <div class="bc-entity" id="bcCardR" style="border-top:5px solid {r_badge_col};">
              <div class="bc-ekicker" style="color:{r_badge_col};"><span class="bc-edot" style="background:{r_badge_col};"></span>{_esc(right.get('badge') or '')}</div>
              <div class="bc-ename">{_esc(right.get('name') or '')}</div>
              <div class="bc-esub">{_esc(right.get('sub') or '')}</div>
              <div class="bc-ephoto-wrap" style="min-height:{img_h}px;">
                {f'<img src="{r_img}" id="bcImgR" class="bc-ephoto" />' if r_img else ''}
              </div>
            </div>
          </div>
          <div class="bc-thresh" id="bcThresh">
            <div class="bc-tlabel mono">{thresh_label}</div>
            <div class="bc-trow">
              <span class="mono bc-tnum" id="bcThreshNum">0</span>
              {f'<span class="bc-tsub">{thresh_sub}</span>' if thresh_sub else ''}
            </div>
          </div>
        </div>"""
        css = f"""
        .bc-vs-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:space-between; gap:{18 if is_vert else 12}px; overflow:hidden; }}
        .bc-vs-head {{ line-height:1.16; opacity:0; flex-shrink:0; }}
        .bc-vs-grid {{ display:grid; grid-template-columns:1fr auto 1fr; align-items:stretch; gap:{14 if is_vert else 22}px; flex:1 1 auto; min-height:0; }}
        .bc-entity {{ background:#F7F5EE; border:1px solid #D6D1C4; color:#181A1C; display:flex; flex-direction:column; opacity:0; min-height:0; overflow:hidden; }}
        .bc-ekicker {{ margin:0 16px; padding:10px 0 8px; border-bottom:1px solid #DDD8CC; display:flex; align-items:center; gap:8px; font-family:'IBMPlexMono','Noto Sans JP','Yu Gothic UI',monospace; font-weight:700; font-size:{14 if is_vert else 15}px; letter-spacing:0.06em; text-transform:uppercase; }}
        .bc-edot {{ width:8px; height:8px; display:inline-block; flex-shrink:0; }}
        .bc-ename {{ padding:11px 16px 4px; font-family:'InterTight','Noto Sans JP','Yu Gothic UI',sans-serif; font-weight:900; font-size:{ename_px}px; text-align:left; color:#141413; line-height:1.14; letter-spacing:-0.02em; }}
        .bc-esub {{ padding:0 16px 10px; font-size:{16 if is_vert else 17}px; font-weight:600; text-align:left; color:#4A515C; line-height:1.30; }}
        .bc-ephoto-wrap {{ margin:4px 16px 14px; overflow:hidden; background:#1E1E1C; border:1px solid #CFC9BC; flex:1 1 auto; position:relative; }}
        .bc-ephoto {{ position:absolute; inset:0; width:100%; height:100%; object-fit:cover; display:block; opacity:0; }}
        .bc-vs-axis {{ display:flex; flex-direction:column; align-items:center; justify-content:center; gap:10px; opacity:0; }}
        .bc-vs-line {{ width:1px; flex:1; background:#3A3833; }}
        .bc-vs-mono {{ font-size:{15 if is_vert else 16}px; font-weight:700; color:#D8A23A; background:#1C1B19; border:1px solid #4A463E; padding:6px 10px; letter-spacing:0.10em; }}
        .bc-thresh {{ background:#1B1A18; border:1px solid #35322C; border-left:4px solid #D8A23A; padding:{15 if is_vert else 13}px 22px; opacity:0; flex-shrink:0; }}
        .bc-tlabel {{ font-size:{14 if is_vert else 14}px; font-weight:700; color:#D8A23A; letter-spacing:0.08em; text-transform:uppercase; margin-bottom:4px; }}
        .bc-trow {{ display:flex; align-items:baseline; justify-content:space-between; gap:14px; flex-wrap:wrap; }}
        .bc-tnum {{ font-size:{tnum_px}px; font-weight:800; color:#F5F2EA; line-height:1.14; letter-spacing:-0.02em; }}
        .bc-tsub {{ font-size:16px; font-weight:500; color:#A8A297; line-height:1.25; }}
        """
        js = f"""
        const pH = easeOutCubic(t / 0.35);
        const hEl = document.getElementById('bcVsHead');
        hEl.style.opacity = pH; hEl.style.transform = `translateY(${{(1 - pH) * 14}}px)`;
        const pL = easeOutQuart((t - 0.12) / 0.45);
        const cL = document.getElementById('bcCardL');
        cL.style.opacity = pL; cL.style.transform = `translateY(${{(1 - pL) * 24}}px)`;
        const pVs = easeOutQuart((t - 0.42) / 0.32);
        const vsEl = document.getElementById('bcVsPill');
        vsEl.style.opacity = pVs; vsEl.style.transform = `scale(${{(0.75 + 0.25 * pVs).toFixed(3)}})`;
        const pR = easeOutQuart((t - 0.56) / 0.45);
        const cR = document.getElementById('bcCardR');
        cR.style.opacity = pR; cR.style.transform = `translateY(${{(1 - pR) * 24}}px)`;
        const pImg = easeOutCubic((t - 0.85) / 0.40);
        const iL = document.getElementById('bcImgL'), iR = document.getElementById('bcImgR');
        if (iL) iL.style.opacity = pImg;
        if (iR) iR.style.opacity = pImg;
        const pTh = easeOutQuart((t - 1.25) / 0.45);
        const thEl = document.getElementById('bcThresh');
        thEl.style.opacity = pTh; thEl.style.transform = `translateY(${{(1 - pTh) * 18}}px)`;
        const pCnt = easeOutQuart((t - 1.35) / 1.25);
        const cur = Math.round({thresh_val} * pCnt);
        document.getElementById('bcThreshNum').textContent = String(cur).replace(/\\B(?=(\\d{{3}})+(?!\\d))/g, ".") + "{thresh_suffix}";
        """
        return _swiss_shell(w, h, body, css, js, theme="charcoal", kicker=str(spec.get("kicker") or "ĐỐI CHIẾU THỰC TẾ"), source_note=source_note)

    # 10c. BATTLECRY WARM-PAPER BAR COMPARE (`battlecry_bar_compare` — 0-Baseline True-Scale Bars + Verdict Stamp)
    if tpl == "battlecry_bar_compare":
        headline = _esc(spec.get("headline") or "")
        sub_badge = _esc(spec.get("sub_badge") or "")
        bars = spec.get("bars") or []
        stamp_text = _esc(spec.get("stamp_text") or "")
        pad_x = 64 if is_vert else 88
        pad_top = 155 if is_vert else 104
        pad_bot = 460 if is_vert else safe_bot_16x9
        rows_html = []
        for idx, b in enumerate(bars):
            lbl = _esc(b.get("label") or "")
            vtxt = _esc(b.get("value_text") or "")
            pct = max(4.0, min(100.0, float(b.get("pct") or 50.0)))
            col = _esc(b.get("color") or "#1D4E89")
            rows_html.append(f"""
            <div class="bc-bar-item" id="bcBItem{idx}">
              <div class="bc-bar-meta">
                <span class="bc-bar-lbl">{lbl}</span>
                <span class="bc-bar-val mono" style="color:{col};">{vtxt}</span>
              </div>
              <div class="bc-bar-track">
                <div class="bc-bar-fill" id="bcBFill{idx}" style="background:{col};" data-pct="{pct:.1f}"></div>
              </div>
            </div>""")
        body = f"""
        <div class="bc-bar-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          {f'<div class="bc-subbadge mono" id="bcBSub">{sub_badge}</div>' if sub_badge else ''}
          <div class="sw-h1 bc-bhead" id="bcBHead" style="font-size:{54 if is_vert else 56}px;">{headline}</div>
          <div class="bc-bars-axis">{''.join(rows_html)}</div>
          {f'<div class="bc-stamp" id="bcBStamp">{stamp_text}</div>' if stamp_text else ''}
        </div>"""
        css = f"""
        .bc-bar-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; gap:28px; }}
        .bc-subbadge {{ align-self:flex-start; border:1.5px solid #152233; padding:8px 16px; font-size:{15 if is_vert else 14}px; font-weight:700; color:#152233; letter-spacing:0.08em; text-transform:uppercase; opacity:0; }}
        .bc-bhead {{ line-height:1.12; opacity:0; }}
        .bc-bars-axis {{ border-left:4px solid #152233; padding-left:22px; display:flex; flex-direction:column; gap:34px; margin-top:6px; }}
        .bc-bar-item {{ display:flex; flex-direction:column; gap:12px; opacity:0; }}
        .bc-bar-meta {{ display:flex; justify-content:space-between; align-items:baseline; gap:16px; flex-wrap:wrap; }}
        .bc-bar-lbl {{ font-size:{24 if is_vert else 23}px; font-weight:700; color:#152233; line-height:1.25; }}
        .bc-bar-val {{ font-size:{26 if is_vert else 26}px; font-weight:800; line-height:1.12; }}
        .bc-bar-track {{ width:100%; height:{62 if is_vert else 56}px; background:#E4E1D8; position:relative; overflow:hidden; }}
        .bc-bar-fill {{ height:100%; width:0%; }}
        .bc-stamp {{ align-self:flex-start; margin-top:8px; padding:16px 26px; background:#C4493A; color:#FAF8F3; font-family:'InterTight',sans-serif; font-weight:900; font-size:{30 if is_vert else 32}px; letter-spacing:0.04em; line-height:1.12; opacity:0; }}
        """
        js = f"""
        const pH = easeOutCubic(t / 0.35);
        const hEl = document.getElementById('bcBHead');
        hEl.style.opacity = pH; hEl.style.transform = `translateY(${{(1 - pH) * 14}}px)`;
        const subEl = document.getElementById('bcBSub');
        if (subEl) subEl.style.opacity = pH;
        for (let i = 0; i < {len(bars)}; i++) {{
          const it = document.getElementById('bcBItem' + i);
          const fl = document.getElementById('bcBFill' + i);
          const startT = 0.25 + i * 0.50;
          const pItem = easeOutCubic((t - startT) / 0.35);
          if (it) {{ it.style.opacity = pItem; it.style.transform = `translateY(${{(1 - pItem) * 12}}px)`; }}
          const pBar = easeOutQuart((t - (startT + 0.12)) / 0.75);
          if (fl) fl.style.width = (parseFloat(fl.dataset.pct) * pBar).toFixed(1) + '%';
        }}
        const st = document.getElementById('bcBStamp');
        if (st) {{
          const pSt = easeOutQuart((t - 1.55) / 0.40);
          st.style.opacity = pSt;
          st.style.transform = `translateY(${{(1 - pSt) * 16}}px) scale(${{(0.92 + 0.08 * pSt).toFixed(3)}})`;
        }}
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "PHÂN TÍCH QUY MÔ"), source_note=source_note)

    # 10d. BATTLECRY BACKDROP + SEGMENTED PROGRESS (`battlecry_backdrop_progress` — Darkened Real Photo + 21-Block Bar + Hero Metric)
    if tpl == "battlecry_backdrop_progress":
        bg_uri = _extract_frame_data_uri(spec.get("video_path"), time_sec=float(spec.get("frame_sec") or 3.0), width=1080)
        pill_tag = _esc(spec.get("pill_tag") or "")
        flow_left = _esc(spec.get("flow_left") or "")
        flow_right = _esc(spec.get("flow_right") or "")
        n_segs = max(4, min(30, int(spec.get("segments") or 21)))
        hero_val = _esc(spec.get("hero_value") or "21 THÁNG")
        hero_sub = _esc(spec.get("hero_sub") or "")
        pad_x = 64 if is_vert else 88
        pad_top = 155 if is_vert else 104
        pad_bot = 460 if is_vert else safe_bot_16x9
        hero_px = (68 if is_cjk_spec else 82) if is_vert else (64 if is_cjk_spec else 78)
        step_lbl_l = "01 · PREMISES" if not is_cjk_spec else "01 · 前提構造"
        step_lbl_r = "02 · MECHANISM SHIFT" if not is_cjk_spec else "02 · 構造変化"
        scale_ticks_html = "".join(
            f'<div class="bc-tick"><span class="bc-tmark"></span><span class="mono">{p}%</span></div>'
            for p in (0, 25, 50, 75, 100)
        )
        body = f"""
        {f'<img src="{bg_uri}" id="bcBgImg" class="bc-bgimg" />' if bg_uri else ''}
        <div class="bc-scrim"></div>
        <div class="bc-prog-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          {f'<div class="bc-ptag mono" id="bcPTag">{pill_tag}</div>' if pill_tag else ''}
          <div class="bc-flow-row" id="bcFlowRow">
            <div class="bc-fbox bc-fleft">
              <div class="bc-fstep mono">{step_lbl_l}</div>
              <div class="bc-ftxt">{flow_left}</div>
            </div>
            <div class="bc-farr">
              <svg width="52" height="22" viewBox="0 0 52 22" fill="none">
                <line x1="2" y1="11" x2="43" y2="11" stroke="#D8A23A" stroke-width="2" />
                <polyline points="36,4 45,11 36,18" fill="none" stroke="#D8A23A" stroke-width="2" />
              </svg>
            </div>
            <div class="bc-fbox bc-fright">
              <div class="bc-fstep mono" style="color:#D8A23A;">{step_lbl_r}</div>
              <div class="bc-ftxt">{flow_right}</div>
            </div>
          </div>
          <div class="bc-meter-card" id="bcSegTrack">
            <div class="bc-ticks-row">{scale_ticks_html}</div>
            <div class="bc-rail">
              <div class="bc-rail-fill" id="bcRailFill"></div>
              <div class="bc-rail-pin" id="bcRailPin"></div>
            </div>
          </div>
          <div class="bc-hero-block">
            <div class="sw-h1 bc-heroval" id="bcHero" style="font-size:{hero_px}px;">{hero_val}</div>
            {f'<div class="bc-herosub" id="bcHeroSub">{hero_sub}</div>' if hero_sub else ''}
          </div>
        </div>"""
        css = f"""
        .bc-bgimg {{ position:absolute; inset:0; width:100%; height:100%; object-fit:cover; opacity:0.42; z-index:2; transform-origin:center; }}
        .bc-scrim {{ position:absolute; inset:0; z-index:4; background:linear-gradient(180deg, rgba(18,18,17,0.92) 0%, rgba(18,18,17,0.78) 48%, rgba(18,18,17,0.94) 100%); }}
        .bc-prog-wrap {{ position:relative; z-index:20; width:100%; height:100%; display:flex; flex-direction:column; justify-content:center; gap:{24 if is_vert else 20}px; overflow:hidden; }}
        .bc-ptag {{ align-self:flex-start; border-left:3px solid #D8A23A; padding:4px 0 4px 14px; color:#D8A23A; font-size:16px; font-weight:700; letter-spacing:0.09em; text-transform:uppercase; opacity:0; }}
        .bc-flow-row {{ display:grid; grid-template-columns:1fr auto 1fr; align-items:stretch; gap:18px; opacity:0; }}
        .bc-fbox {{ padding:18px 22px; display:flex; flex-direction:column; gap:8px; text-align:left; }}
        .bc-fstep {{ font-size:13px; font-weight:700; letter-spacing:0.10em; color:#9E9A90; }}
        .bc-ftxt {{ font-size:{21 if is_vert else 22}px; font-weight:700; line-height:1.30; }}
        .bc-fleft {{ background:rgba(28,27,25,0.94); border:1px solid #3C3A35; border-top:3px solid #767269; color:#EDE9DF; }}
        .bc-fright {{ background:rgba(30,33,38,0.95); border:1px solid #4A463E; border-top:3px solid #D8A23A; color:#FAF8F3; }}
        .bc-farr {{ display:flex; align-items:center; justify-content:center; }}
        .bc-meter-card {{ padding:16px 22px 20px; background:rgba(24,23,21,0.92); border:1px solid #383530; opacity:0; }}
        .bc-ticks-row {{ display:flex; justify-content:space-between; font-size:13px; color:#9E9A90; margin-bottom:10px; }}
        .bc-tick {{ display:flex; flex-direction:column; align-items:center; gap:4px; }}
        .bc-tmark {{ width:1px; height:6px; background:#5A564E; }}
        .bc-rail {{ position:relative; width:100%; height:10px; background:rgba(237,233,223,0.10); }}
        .bc-rail-fill {{ height:100%; width:0%; background:linear-gradient(90deg, #5B6B7C 0%, #D8A23A 100%); }}
        .bc-rail-pin {{ position:absolute; top:-5px; left:0%; width:3px; height:20px; background:#FAF8F3; transform:translateX(-1.5px); }}
        .bc-hero-block {{ display:flex; flex-direction:column; gap:8px; padding-top:10px; border-top:1px solid rgba(237,233,223,0.14); }}
        .bc-heroval {{ color:#EDE9DF; line-height:1.10; letter-spacing:-0.02em; opacity:0; }}
        .bc-herosub {{ font-size:{23 if is_vert else 24}px; font-weight:600; color:#B8B3A8; line-height:1.32; opacity:0; }}
        """
        js = f"""
        const bg = document.getElementById('bcBgImg');
        if (bg) bg.style.transform = `scale(${{(1.0 + 0.05 * Math.min(1, t / Math.max(1, dur))).toFixed(4)}})`;
        const pt = document.getElementById('bcPTag');
        if (pt) {{ const p = easeOutCubic(t / 0.35); pt.style.opacity = p; pt.style.transform = `translateY(${{(1 - p) * 10}}px)`; }}
        const fr = document.getElementById('bcFlowRow');
        if (fr) {{ const p = easeOutQuart((t - 0.22) / 0.45); fr.style.opacity = p; fr.style.transform = `translateY(${{(1 - p) * 14}}px)`; }}
        const st = document.getElementById('bcSegTrack');
        if (st) st.style.opacity = easeOutCubic((t - 0.48) / 0.35);
        const pMeter = easeOutQuart((t - 0.62) / 1.40);
        const pctStr = (pMeter * 100).toFixed(2) + '%';
        const rf = document.getElementById('bcRailFill');
        const rp = document.getElementById('bcRailPin');
        if (rf) rf.style.width = pctStr;
        if (rp) rp.style.left = pctStr;
        const hr = document.getElementById('bcHero');
        if (hr) {{ const p = easeOutQuart((t - 1.10) / 0.45); hr.style.opacity = p; hr.style.transform = `translateY(${{(1 - p) * 16}}px)`; }}
        const hs = document.getElementById('bcHeroSub');
        if (hs) hs.style.opacity = easeOutCubic((t - 1.42) / 0.40);
        """
        return _swiss_shell(w, h, body, css, js, theme="charcoal", kicker=str(spec.get("kicker") or "TỐC ĐỘ TRIỂN KHAI"), source_note=source_note)

    # 10e. BATTLECRY 100% STACKED RATIO BAR (`battlecry_ratio_bar` — 95% vs 5% + Charcoal Verdict Block)
    if tpl == "battlecry_ratio_bar":
        headline = _esc(spec.get("headline") or "")
        left_pct = max(5.0, min(95.0, float(spec.get("left_pct") or 95.0)))
        right_pct = max(5.0, 100.0 - left_pct)
        left_label = _esc(spec.get("left_label") or "")
        right_label = _esc(spec.get("right_label") or "")
        verdict_big = _esc(spec.get("verdict_big") or "")
        verdict_sub = _esc(spec.get("verdict_sub") or "")
        pad_x = 64 if is_vert else 88
        pad_top = 170 if is_vert else 125
        pad_bot = 460 if is_vert else 100
        body = f"""
        <div class="bc-rat-wrap" style="padding:{pad_top}px {pad_x}px {pad_bot}px;">
          <div class="sw-h1 bc-rhead" id="bcRHead" style="font-size:{52 if is_vert else 56}px;">{headline}</div>
          <div class="bc-rchart" id="bcRChart">
            <div class="bc-rptr" id="bcRPtr">
              <div class="bc-rptr-tag mono">{right_label}</div>
              <div class="bc-rptr-stem"></div>
            </div>
            <div class="bc-rbar">
              <div class="bc-rseg-l" id="bcRSegL"><span>{int(round(left_pct))}%</span></div>
              <div class="bc-rseg-r" id="bcRSegR"><span>{int(round(right_pct))}%</span></div>
            </div>
            <div class="bc-rlegend">
              <span>{left_label}</span>
              <span style="color:#1D4E89;font-weight:700;">{right_label}</span>
            </div>
          </div>
          <div class="bc-rverdict" id="bcRVerd">
            <div class="bc-rv-big">{verdict_big}</div>
            {f'<div class="bc-rv-sub mono">{verdict_sub}</div>' if verdict_sub else ''}
          </div>
        </div>"""
        css = f"""
        .bc-rat-wrap {{ position:absolute; inset:0; display:flex; flex-direction:column; justify-content:center; gap:34px; }}
        .bc-rhead {{ line-height:1.12; opacity:0; }}
        .bc-rchart {{ display:flex; flex-direction:column; gap:12px; opacity:0; }}
        .bc-rptr {{ display:flex; flex-direction:column; align-items:flex-end; padding-right:10px; opacity:0; }}
        .bc-rptr-tag {{ background:#1D4E89; color:#FAF8F3; padding:8px 14px; font-size:18px; font-weight:700; letter-spacing:0.05em; text-transform:uppercase; }}
        .bc-rptr-stem {{ width:3px; height:32px; background:#1D4E89; margin-right:18px; }}
        .bc-rbar {{ display:flex; width:100%; height:{100 if is_vert else 88}px; border:2px solid #152233; background:#ECEFF3; overflow:hidden; }}
        .bc-rseg-l {{ width:0%; background:#CBD2D9; color:#334155; display:flex; align-items:center; padding-left:22px; font-family:'IBMPlexMono',monospace; font-size:30px; font-weight:700; }}
        .bc-rseg-r {{ width:0%; background:#1D4E89; color:#FAF8F3; display:flex; align-items:center; justify-content:center; font-family:'IBMPlexMono',monospace; font-size:20px; font-weight:700; }}
        .bc-rlegend {{ display:flex; justify-content:space-between; font-size:{20 if is_vert else 19}px; font-weight:600; color:#475569; gap:16px; }}
        .bc-rverdict {{ background:#141413; border-left:8px solid #E5AE44; padding:26px 30px; opacity:0; }}
        .bc-rv-big {{ font-family:'InterTight',sans-serif; font-weight:900; font-size:{52 if is_vert else 56}px; color:#E5AE44; line-height:1.12; letter-spacing:-0.015em; }}
        .bc-rv-sub {{ margin-top:10px; font-size:19px; font-weight:600; color:#EDE9DF; letter-spacing:0.06em; text-transform:uppercase; }}
        """
        js = f"""
        const pH = easeOutCubic(t / 0.35);
        const hEl = document.getElementById('bcRHead');
        hEl.style.opacity = pH; hEl.style.transform = `translateY(${{(1 - pH) * 14}}px)`;
        document.getElementById('bcRChart').style.opacity = easeOutCubic((t - 0.20) / 0.35);
        const pFill = easeOutQuart((t - 0.35) / 0.90);
        document.getElementById('bcRSegL').style.width = ({left_pct:.1f} * pFill).toFixed(2) + '%';
        document.getElementById('bcRSegR').style.width = ({right_pct:.1f} * pFill).toFixed(2) + '%';
        const ptr = document.getElementById('bcRPtr');
        const pPtr = easeOutQuart((t - 1.05) / 0.40);
        ptr.style.opacity = pPtr; ptr.style.transform = `translateY(${{(1 - pPtr) * -10}}px)`;
        const vd = document.getElementById('bcRVerd');
        const pVd = easeOutQuart((t - 1.35) / 0.45);
        vd.style.opacity = pVd; vd.style.transform = `translateY(${{(1 - pVd) * 18}}px)`;
        """
        return _swiss_shell(w, h, body, css, js, theme="light", kicker=str(spec.get("kicker") or "BỘ LỌC TOÀN CẦU"), source_note=source_note)

    # 11. EDITORIAL ROLLING ODOMETER MILESTONE (`odometer_stat` — Deep Stately Navy #16263A + Telop-Safe Margin)
    yr_from = int(spec.get("year_from", 2018))
    yr_to = int(spec.get("year_to", 2025))
    years = [str(y) for y in range(yr_from, yr_to + 1)]
    raw_yr_disp = str(spec.get("year_display") or str(yr_to))
    years[-1] = _esc(raw_yr_disp)
    reel_items = "".join(f'<div class="reel-item mono">{y}</div>' for y in years)
    raw_od_head = str(spec.get("headline") or "")
    headline = _esc(raw_od_head)
    subline = _esc(spec.get("subline") or "")
    seal_text = _esc(spec.get("seal_text") or "NGHỊ QUYẾT 58/NQ-CP · CHÍNH THỨC GIẢI THỂ")
    od_bg_uri = _extract_frame_data_uri(
        spec.get("video_path") or spec.get("photo_path"),
        time_sec=float(spec.get("frame_sec") or 3.0),
        width=1280,
        blur_sigma=6.0,
    )
    item_h = 92 if not is_vert else 88
    reel_px = (58 if len(raw_yr_disp) > 14 else 72) if not is_vert else 62
    od_title_px = (52 if len(raw_od_head) > 22 else 66) if not is_vert else 56
    pad_x = 76 if is_vert else 88
    pad_bot_od = 560 if is_vert else safe_bot_16x9
    body = f"""
    {f'<img src="{od_bg_uri}" class="od-bgimg" id="odBg" />' if od_bg_uri else ''}
    <div class="od-wrap" style="padding:{155 if is_vert else 108}px {pad_x}px {pad_bot_od}px;">
      <div class="od-window"><div class="reel" id="reel">{reel_items}</div></div>
      <div class="od-rule"></div>
      <div class="od-title sw-h1" id="odTitle" style="font-size:{od_title_px}px;">{headline}</div>
      <div class="od-sub sw-sub" id="odSub">{subline}</div>
      <div class="od-seal mono" id="odSeal"><span class="od-dot"></span>{seal_text}</div>
    </div>"""
    css = f"""
    .od-bgimg {{ position:absolute; inset:0; width:100%; height:100%; object-fit:cover; opacity:0.30; z-index:1; }}
    .od-wrap {{ position:absolute; inset:0; z-index:10; display:flex; flex-direction:column; justify-content:center; align-items:flex-start; text-align:left; overflow:hidden; }}
    .od-window {{ height:{item_h}px; overflow:hidden; border-left:5px solid #E5AE44; padding-left:24px; margin-bottom:22px; flex-shrink:0; }}
    .reel {{ display:flex; flex-direction:column; will-change:transform; }}
    .reel-item {{ height:{item_h}px; display:flex; align-items:center; font-size:{reel_px}px; font-weight:700; color:#FAF8F3; letter-spacing:-0.02em; }}
    .od-rule {{ width:100%; height:1px; background:#2A3E57; margin-bottom:22px; flex-shrink:0; }}
    .od-title {{ color:#FAF8F3; line-height:1.16; opacity:0; }}
    .od-sub {{ margin-top:14px; font-size:{24 if not is_vert else 23}px; color:#C4D1DF; max-width:1100px; line-height:1.42; opacity:0; }}
    .od-seal {{ margin-top:24px; display:inline-flex; align-items:center; gap:12px; padding:10px 20px;
                border:1.5px solid #E5AE44; color:#FAF8F3; background:rgba(30,50,75,0.92);
                font-size:{16 if not is_vert else 15}px; font-weight:600; letter-spacing:0.08em; opacity:0; }}
    .od-dot {{ width:8px; height:8px; background:#E5AE44; display:inline-block; }}
    """
    n_steps = max(1, len(years) - 1)
    js = f"""
    const pReel = easeOutQuart((t - 0.15) / 1.40);
    document.getElementById('reel').style.transform = `translateY(${{(-pReel * ({n_steps} * {item_h})).toFixed(1)}}px)`;
    const pT = easeOutCubic((t - 0.70) / 0.60);
    document.getElementById('odTitle').style.opacity = pT;
    document.getElementById('odTitle').style.transform = `translateY(${{(1 - pT) * 18}}px)`;
    document.getElementById('odSub').style.opacity = easeOutCubic((t - 1.05) / 0.60);
    document.getElementById('odSeal').style.opacity = easeOutCubic((t - 1.55) / 0.45);
    """
    return _swiss_shell(w, h, body, css, js, theme="navy", kicker=str(spec.get("kicker") or "CẬP NHẬT THỂ CHẾ MỚI NHẤT · 2025"), source_note=source_note)


def render_batch_from_json(
    batch_json: Path,
    sources_dir: Path,
    episode_slug: str,
    only_slots: set[str] | None = None,
    preview_only_dir: Path | None = None,
) -> list[Path]:
    specs = json.loads(batch_json.read_text(encoding="utf-8"))
    if only_slots:
        specs = [s for s in specs if s.get("slot") in only_slots]
    browser_exe = _find_browser_exe()
    outputs: list[Path] = []

    with sync_playwright() as p:
        launch_kwargs: dict[str, Any] = {"headless": True}
        if browser_exe:
            launch_kwargs["executable_path"] = browser_exe
        browser = p.chromium.launch(**launch_kwargs)
        try:
            for item in specs:
                slot = str(item["slot"])
                w = int(item.get("width", 1920))
                h = int(item.get("height", 1080))
                dur = float(item.get("duration_sec", 8.0))
                fps = int(item.get("fps", 30))

                html_str = _build_template_html(item, w, h)
                page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
                page.set_content(html_str, wait_until="load")
                page.evaluate("() => document.fonts.ready")
                cdp = page.context.new_cdp_session(page)

                if preview_only_dir is not None:
                    preview_only_dir.mkdir(parents=True, exist_ok=True)
                    page.evaluate(f"window.setTime({dur * 0.85:.4f}, {dur:.4f})")
                    shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 94})
                    out_jpg = preview_only_dir / f"{slot}.jpg"
                    out_jpg.write_bytes(base64.b64decode(shot["data"]))
                    page.close()
                    outputs.append(out_jpg)
                    print(f"[Editorial V3.2 Preview] {slot} ({w}x{h}) -> {out_jpg}", flush=True)
                    continue

                n_frames = max(30, int(round(dur * fps)))
                out_slot_dir = sources_dir / slot
                out_slot_dir.mkdir(parents=True, exist_ok=True)
                out_mp4 = out_slot_dir / "raw_video.mp4"

                cmd = [
                    "ffmpeg", "-y", "-f", "image2pipe", "-vcodec", "mjpeg", "-r", str(fps), "-i", "-",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(out_mp4),
                ]
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                assert proc.stdin is not None

                preview_idx = int(n_frames * 0.78)
                preview_bytes: bytes | None = None
                for fi in range(n_frames):
                    t_sec = fi / float(fps)
                    page.evaluate(f"window.setTime({t_sec:.4f}, {dur:.4f})")
                    shot = cdp.send("Page.captureScreenshot", {"format": "jpeg", "quality": 93})
                    jpg_bytes = base64.b64decode(shot["data"])
                    if fi == preview_idx:
                        preview_bytes = jpg_bytes
                    try:
                        proc.stdin.write(jpg_bytes)
                    except (BrokenPipeError, OSError):
                        break

                proc.stdin.close()
                err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                rc = proc.wait()
                page.close()
                if rc != 0:
                    raise RuntimeError(f"editorial_graphics V3.2 ffmpeg failed ({rc}): {err[-500:]}")

                shot_dir = out_slot_dir / "shot_grid"
                shot_dir.mkdir(parents=True, exist_ok=True)
                if preview_bytes:
                    (shot_dir / "contact_sheet.jpg").write_bytes(preview_bytes)

                manifest = {
                    "source_type": "generated_editorial_graphics",
                    "original_url": f"local_editorial_gfx:{episode_slug}:{slot}",
                    "title": f"Editorial V3.2: {item.get('title') or item.get('headline') or slot}",
                    "uploader": "GocNhinCuaVu_EditorialV32",
                    "video_path": str(out_mp4.resolve()),
                    "width": w,
                    "height": h,
                    "duration_sec": dur,
                    "template": item.get("template"),
                    "has_media_backdrop": bool(item.get("video_path") or item.get("photo_path")),
                    "engine": "editorial_harmony_v3_2",
                }
                (out_slot_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"[Editorial V3.2] Rendered {slot} ({w}x{h}, {dur:.1f}s) -> {out_mp4}", flush=True)
                outputs.append(out_mp4)
        finally:
            browser.close()
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description="Editorial Documentary Motion Graphics Engine V3.2")
    parser.add_argument("--batch", required=True, help="JSON list of graphic clip specs")
    parser.add_argument("--sources-dir", required=True, help="Target <episode>/sources directory")
    parser.add_argument("--episode-slug", required=True, help="Episode slug for unique manifest source IDs")
    parser.add_argument("--only", nargs="*", help="Optional subset of slot names to re-render")
    parser.add_argument("--preview-only", default=None, help="Output directory for instant single-frame JPEG style-frame previews")
    args = parser.parse_args()
    only_set = set(args.only) if args.only else None
    prev_dir = Path(args.preview_only) if args.preview_only else None
    render_batch_from_json(
        Path(args.batch), Path(args.sources_dir), args.episode_slug,
        only_slots=only_set, preview_only_dir=prev_dir,
    )


if __name__ == "__main__":
    main()
