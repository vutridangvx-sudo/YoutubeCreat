#!/usr/bin/env python3
"""
Playwright HTML/CSS/SVG Thumbnail Studio (`playwright_thumbnail.py`)
Generates broadcast/editorial-grade, market-localized YouTube thumbnails (`1280x720` supersampled at 1.5x -> LANCZOS)
and 3-archetype A/B/C Test & Compare comparison boards (`thumbnail_ab_comparison.jpg`).

Supported Studio Templates (`STUDIO_TEMPLATES` — 11 distinct archetypes):
  Market-Native High-CTR Winners (distilled from empirical VI / JA / PL / Global channel audits):
    1. `vi_vivid_impact`     — Vietnamese high-saturation full-bleed + yellow paradox pill + 2-tone no-box 3D stack (Battlecry / Spiderum / CDTeam Why DNA)
    2. `ja_jouhou_bold`      — Japanese 0deg Heavy Gothic 2-tier (giant yellow #FFD400 outlined Line 1 + solid alarm-red #D90429 banner Line 2 + bright close-up right subject & red alert overlay)
    3. `pl_yellow_bar`       — Polish household/finance bright scene + urgent red pill + floating zł chip + signal-yellow banner (Dla Pieniędzy DNA)
    4. `pl_sticky_map`       — Polish geopolitics/map bright frame + tilted tactile yellow sticky-note + curved pointer arrow (Good Times Bad Times PL DNA)
    5. `cosmic_awe_top`      — Deep-space full-bleed awe + top-span clean cosmic sans + cyan/violet accent + zoom inset (Astrofaza DNA)
    6. `black_strip_callout` — Global documentary 85% bright visual + tight fitted solid-black text strips + curved white arrow (RealLifeLore / Johnny Harris DNA)

  Classic Editorial & Comparison Archetypes (upgraded with diacritic-safe rendering & adaptive exposure):
    7. `cinematic_drama`     — Atmospheric spotlight + 3-layer cutout + metallic gold metric + angled crimson stamp
    8. `editorial_dossier`   — Warm archival paper collage (#F2EDE2) + rotated photo card + Rough.js hand-drawn marker
    9. `visual_metaphor`     — Surreal/macro metaphor (88% visual weight) + clean floating monumental 3D typography (zero box)
   10. `split_versus`        — Angled -4deg CSS polygon razor split + high-contrast before/after color grading + center medallion
   11. `magazine_poster`     — High-clarity editorial poster + oversized display metric + angled ribbon bar
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT_DIR = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT_DIR / "assets" / "fonts"
VENDOR_DIR = ROOT_DIR / "assets" / "graphics" / "vendor"

STUDIO_TEMPLATES = (
    "vi_vivid_impact",
    "ja_jouhou_bold",
    "ja_roudoku_senior",
    "pl_yellow_bar",
    "pl_sticky_map",
    "cosmic_awe_top",
    "black_strip_callout",
    "cinematic_drama",
    "editorial_dossier",
    "visual_metaphor",
    "split_versus",
    "magazine_poster",
)

# Market-localized default template + 3 genuinely distinct A/B/C Test & Compare archetypes per channel
CHANNEL_STUDIO_PROFILES: dict[str, dict[str, Any]] = {
    "goc_nhin_vu": {
        "market": "vi",
        "default_template": "vi_vivid_impact",
        "ab_templates": ("vi_vivid_impact", "black_strip_callout", "editorial_dossier"),
        "accent_color": "#F5C542",
        "secondary_color": "#F4F6F8",
    },
    "tech_decode": {
        "market": "vi",
        "default_template": "vi_vivid_impact",
        "ab_templates": ("vi_vivid_impact", "black_strip_callout", "visual_metaphor"),
        "accent_color": "#38BDF8",
        "secondary_color": "#F4F6F8",
    },
    "conflict_osint": {
        "market": "vi",
        "default_template": "black_strip_callout",
        "ab_templates": ("black_strip_callout", "vi_vivid_impact", "editorial_dossier"),
        "accent_color": "#F5C542",
        "secondary_color": "#E5484D",
    },
    "hokai_keizai_jp": {
        "market": "ja",
        "default_template": "ja_jouhou_bold",
        "ab_templates": ("ja_jouhou_bold", "editorial_dossier", "black_strip_callout"),
        "accent_color": "#FFD400",
        "secondary_color": "#D90429",
    },
    "map_keizai_jp": {
        "market": "ja",
        "default_template": "ja_jouhou_bold",
        "ab_templates": ("ja_jouhou_bold", "black_strip_callout", "split_versus"),
        "accent_color": "#F0BD4F",
        "secondary_color": "#38BDF8",
    },
    "conflict_osint_jp": {
        "market": "ja",
        "default_template": "ja_jouhou_bold",
        "ab_templates": ("ja_jouhou_bold", "black_strip_callout", "editorial_dossier"),
        "accent_color": "#F0BD4F",
        "secondary_color": "#38BDF8",
    },
    "otonano_tomoshibi_jp": {
        "market": "ja",
        "default_template": "ja_roudoku_senior",
        "ab_templates": ("ja_roudoku_senior", "ja_jouhou_bold", "editorial_dossier"),
        "accent_color": "#FF2424",
        "secondary_color": "#FFFFFF",
    },
    "mapa_ekonomii_pl": {
        "market": "pl",
        "default_template": "pl_sticky_map",
        "ab_templates": ("pl_sticky_map", "black_strip_callout", "split_versus"),
        "accent_color": "#FDE047",
        "secondary_color": "#DC2626",
    },
    "rozsadny_portfel_pl": {
        "market": "pl",
        "default_template": "pl_yellow_bar",
        "ab_templates": ("pl_yellow_bar", "editorial_dossier", "black_strip_callout"),
        "accent_color": "#FFE600",
        "secondary_color": "#DC2626",
    },
    "kosmos_nauka_pl": {
        "market": "pl",
        "default_template": "cosmic_awe_top",
        "ab_templates": ("cosmic_awe_top", "visual_metaphor", "black_strip_callout"),
        "accent_color": "#38BDF8",
        "secondary_color": "#C084FC",
    },
    "kosmos_wissen_de": {
        "market": "de",
        "default_template": "cosmic_awe_top",
        "ab_templates": ("cosmic_awe_top", "visual_metaphor", "black_strip_callout"),
        "accent_color": "#38BDF8",
        "secondary_color": "#C084FC",
    },
}

_FONT_CSS_CACHE: str | None = None
_ROUGH_JS_CACHE: str | None = None
_GRAIN_CACHE: str | None = None


def resolve_channel_default_template(channel_id: str, dna: dict[str, Any] | None = None) -> str:
    """Resolve the market-localized default long_16x9 Playwright template for a channel."""
    if isinstance(dna, dict):
        vis = dna.get("visual_and_editing_rules") or {}
        t_style = vis.get("thumbnail_style") if isinstance(vis, dict) else None
        if isinstance(t_style, dict):
            cfg_tmpl = str(t_style.get("default_template") or "").strip().lower()
            if cfg_tmpl in STUDIO_TEMPLATES:
                return cfg_tmpl
        elif isinstance(t_style, str) and t_style.strip().lower() in STUDIO_TEMPLATES:
            return t_style.strip().lower()

    cid = (channel_id or "").strip().lower()
    if cid in CHANNEL_STUDIO_PROFILES:
        return str(CHANNEL_STUDIO_PROFILES[cid]["default_template"])

    market = str((dna or {}).get("target_market") or (dna or {}).get("language") or "").strip().lower()
    archetype = str(((dna or {}).get("compliance_policy") or {}).get("production_archetype") or "").strip().lower()
    if market == "ja":
        if archetype == "illustrated_storytelling":
            return "ja_roudoku_senior"
        return "ja_jouhou_bold"
    if market == "pl":
        if archetype == "map_motion_doc":
            return "pl_sticky_map"
        if archetype in ("explainer_motion_2d", "audio_first_ambient"):
            return "cosmic_awe_top"
        return "pl_yellow_bar"
    if market == "de":
        if archetype in ("explainer_motion_2d", "audio_first_ambient"):
            return "cosmic_awe_top"
        if archetype == "map_motion_doc":
            return "black_strip_callout"
        return "editorial_dossier"
    if market == "vi":
        return "vi_vivid_impact"
    return "black_strip_callout"


def resolve_channel_ab_templates(channel_id: str, dna: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """Resolve 3 visually distinct A/B/C templates tailored to the channel's target market."""
    if isinstance(dna, dict):
        vis = dna.get("visual_and_editing_rules") or {}
        t_style = vis.get("thumbnail_style") if isinstance(vis, dict) else None
        if isinstance(t_style, dict):
            ab = [str(x).strip().lower() for x in (t_style.get("ab_templates") or []) if str(x).strip().lower() in STUDIO_TEMPLATES]
            if len(ab) >= 3:
                return (ab[0], ab[1], ab[2])
    cid = (channel_id or "").strip().lower()
    if cid in CHANNEL_STUDIO_PROFILES:
        t = CHANNEL_STUDIO_PROFILES[cid]["ab_templates"]
        return (t[0], t[1], t[2])
    primary = resolve_channel_default_template(channel_id, dna)
    fallbacks = [x for x in ("black_strip_callout", "editorial_dossier", "visual_metaphor", "vi_vivid_impact") if x != primary]
    return (primary, fallbacks[0], fallbacks[1])


def _has_cjk(text: str) -> str:
    s = text or ""
    if re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", s):
        return "ko"
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s):
        return "ja"
    return ""


def _get_grain_uri() -> str:
    global _GRAIN_CACHE
    if _GRAIN_CACHE is not None:
        return _GRAIN_CACHE
    try:
        from web_graphics import _get_grain_data_uri

        _GRAIN_CACHE = _get_grain_data_uri()
        return _GRAIN_CACHE
    except Exception:
        rng = np.random.default_rng(2026)
        noise = np.clip(128 + rng.normal(0, 26, size=(256, 256)), 0, 255).astype(np.uint8)
        im = Image.fromarray(noise, mode="L")
        buf = io.BytesIO()
        im.save(buf, format="PNG", optimize=True)
        _GRAIN_CACHE = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        return _GRAIN_CACHE


def _launch_browser(playwright_obj: Any) -> Any:
    try:
        from web_graphics import launch_headless_browser

        return launch_headless_browser(playwright_obj)
    except Exception:
        args = [
            "--disable-gpu-sandbox",
            "--enable-webgl",
            "--ignore-gpu-blocklist",
            "--use-gl=angle",
            "--allow-file-access-from-files",
            "--font-render-hinting=none",
        ]
        for ch in ("chrome", "msedge", None):
            try:
                return (
                    playwright_obj.chromium.launch(channel=ch, headless=True, args=args)
                    if ch
                    else playwright_obj.chromium.launch(headless=True, args=args)
                )
            except Exception:
                continue
        raise RuntimeError("No Chromium/Chrome/Edge browser available for Playwright thumbnail rendering.")


def _build_font_css() -> str:
    global _FONT_CSS_CACHE
    if _FONT_CSS_CACHE is not None:
        return _FONT_CSS_CACHE
    rules: list[str] = []
    specs = [
        ("NotoSansJP", "100 900", "NotoSansJP-Black.ttf"),
        ("BarlowCondensed", 900, "BarlowCondensed-Black.ttf"),
        ("BarlowCondensed", 800, "BarlowCondensed-ExtraBold.ttf"),
        ("BarlowCondensed", 700, "BarlowCondensed-Bold.ttf"),
        ("BeVietnamPro", 900, "BeVietnamPro-Black.ttf"),
        ("BeVietnamPro", 800, "BeVietnamPro-ExtraBold.ttf"),
        ("BeVietnamPro", 700, "BeVietnamPro-Bold.ttf"),
        ("InterTight", 900, "InterTight-900.ttf"),
        ("InterTight", 800, "InterTight-800.ttf"),
        ("IBMPlexMono", 700, "IBMPlexMono-700.ttf"),
        ("IBMPlexMono", 600, "IBMPlexMono-600.ttf"),
    ]
    for family, weight, fname in specs:
        fp = FONT_DIR / fname
        if fp.exists():
            b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
            rules.append(
                f"@font-face {{ font-family: '{family}'; font-weight: {weight}; font-style: normal; "
                f"src: url('data:font/ttf;base64,{b64}') format('truetype'); }}"
            )
    _FONT_CSS_CACHE = "\n".join(rules)
    return _FONT_CSS_CACHE


def _get_rough_js() -> str:
    global _ROUGH_JS_CACHE
    if _ROUGH_JS_CACHE is not None:
        return _ROUGH_JS_CACHE
    rp = VENDOR_DIR / "rough.js"
    _ROUGH_JS_CACHE = rp.read_text(encoding="utf-8") if rp.exists() else ""
    return _ROUGH_JS_CACHE


def _compute_adaptive_photo_filter(
    im: Image.Image | None,
    *,
    base_sat: float = 1.22,
    target_luma: float = 96.0,
    is_long: bool = True,
    min_brightness: float = 0.0,
    min_contrast: float = 0.0,
) -> str:
    """
    Measure background image luminance and automatically lift dark/muddy scenes so
    168x94px / Shorts shelf mobile thumbnails stay vivid and legible instead of turning black.
    """
    if im is None:
        b = max(1.06, min_brightness)
        c = max(1.14, min_contrast)
        return f"contrast({c:.2f}) saturate({base_sat:.2f}) brightness({b:.2f})"
    try:
        if is_long:
            small = im.convert("RGB").resize((96, 54), Image.Resampling.BILINEAR)
            arr = np.asarray(small, dtype=np.float32)
            # Focus on right 65% where subject usually lives, blended with global mean
            focal_luma = float((0.299 * arr[:, 30:, 0] + 0.587 * arr[:, 30:, 1] + 0.114 * arr[:, 30:, 2]).mean())
        else:
            small = im.convert("RGB").resize((54, 96), Image.Resampling.BILINEAR)
            arr = np.asarray(small, dtype=np.float32)
            # Vertical 9:16: focus on upper-middle 72% where portrait hero subject lives
            focal_luma = float((0.299 * arr[:70, :, 0] + 0.587 * arr[:70, :, 1] + 0.114 * arr[:70, :, 2]).mean())
        global_luma = float((0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).mean())
        eff_luma = 0.65 * focal_luma + 0.35 * global_luma
        if eff_luma < 38.0:
            bright = 1.44
            cont = 1.18
        elif eff_luma < target_luma:
            bright = min(1.38, 1.0 + (target_luma - eff_luma) / 168.0)
            cont = 1.15
        elif eff_luma > 188.0:
            bright = 0.96
            cont = 1.10
        else:
            bright = 1.05
            cont = 1.13
        if eff_luma <= 185.0:
            if min_brightness > 0.0:
                bright = max(bright, min_brightness)
            if min_contrast > 0.0:
                cont = max(cont, min_contrast)
        return f"contrast({cont:.2f}) saturate({base_sat:.2f}) brightness({bright:.2f})"
    except Exception:
        b = max(1.06, min_brightness)
        c = max(1.14, min_contrast)
        return f"contrast({c:.2f}) saturate({base_sat:.2f}) brightness({b:.2f})"


def _prepare_vertical_bg_pil(im: Image.Image, target_w: int = 1080, target_h: int = 1920) -> Image.Image:
    """
    Smart focal-aware crop + crisp LANCZOS/UnsharpMask preparation for 9:16 vertical covers.
    - Native portrait images (`w <= h * 0.72`): clean cover-fit + micro-sharpening if upscaled.
    - Accidental landscape images (`w > h * 0.72`): scans 9 horizontal windows to lock onto the
      sharpest, best-lit subject region instead of blindly slicing a black left wall in the middle.
    """
    rgb = im.convert("RGB")
    src_w, src_h = rgb.size
    scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
    nw = max(target_w, int(round(src_w * scale)))
    nh = max(target_h, int(round(src_h * scale)))
    resized = rgb.resize((nw, nh), Image.Resampling.LANCZOS)

    if src_w > src_h * 0.72 and nw > target_w + 24:
        # Score 9 horizontal candidate windows for detail + exposure (avoiding empty dark walls)
        best_left = (nw - target_w) // 2
        best_score = -1e9
        max_x = nw - target_w
        top = (nh - target_h) // 2
        for frac in (0.0, 0.14, 0.28, 0.40, 0.50, 0.62, 0.74, 0.87, 1.0):
            cand_x = int(round(max_x * frac))
            patch = resized.crop((cand_x, top, cand_x + target_w, top + target_h)).resize(
                (135, 240), Image.Resampling.BILINEAR
            )
            arr = np.asarray(patch, dtype=np.float32)
            lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
            # Emphasize upper 70% where the visual hook must be readable above typography
            upper_lum = lum[:168, :]
            mean_l = float(np.mean(upper_lum))
            std_l = float(np.std(upper_lum))
            gx = float(np.mean(np.abs(np.diff(upper_lum, axis=1))))
            gy = float(np.mean(np.abs(np.diff(upper_lum, axis=0))))
            dark_frac = float(np.mean(upper_lum < 22.0))
            sc = (gx + gy) * 2.4 + std_l * 0.65 - dark_frac * 55.0
            if mean_l < 30.0:
                sc -= (30.0 - mean_l) * 2.5
            elif mean_l > 232.0:
                sc -= (mean_l - 232.0) * 2.0
            if sc > best_score:
                best_score = sc
                best_left = cand_x
        cropped = resized.crop((best_left, top, best_left + target_w, top + target_h))
    else:
        left = (nw - target_w) // 2
        top = (nh - target_h) // 2
        cropped = resized.crop((left, top, left + target_w, top + target_h))

    if scale > 1.12:
        pct = 115 if scale > 1.45 else 85
        cropped = cropped.filter(ImageFilter.UnsharpMask(radius=1.1, percent=pct, threshold=2))
    return cropped


def _pil_to_data_uri(im: Image.Image, *, preserve_alpha: bool = False, max_dim: int = 2400) -> str:
    work = im.copy()
    w, h = work.size
    if max(w, h) > max_dim:
        scale = max_dim / float(max(w, h))
        work = work.resize((max(1, int(round(w * scale))), max(1, int(round(h * scale)))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if preserve_alpha:
        if work.mode != "RGBA":
            work = work.convert("RGBA")
        work.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    else:
        if work.mode != "RGB":
            work = work.convert("RGB")
        work.save(buf, format="JPEG", quality=96, subsampling=0, optimize=True)
        mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _load_validated_pil(
    img_source: Path | str | Image.Image,
    run_dir: Path,
    episode_root: Path,
) -> Image.Image:
    if isinstance(img_source, Image.Image):
        return img_source.copy()
    raw = str(img_source or "").strip()
    if not raw:
        raise ValueError("Empty image source")
    p = Path(raw)
    if not p.is_absolute():
        p = (run_dir / p).resolve()
    from project_isolation import check_media_path_in_episode

    ok, reason = check_media_path_in_episode(p, episode_root, allow_shared_assets=True)
    if not ok:
        raise RuntimeError(f"[playwright_thumbnail] BLOCKED cross-project image: {reason}")
    if not p.exists() or p.stat().st_size <= 512:
        raise FileNotFoundError(f"Thumbnail image not found or empty: {p}")
    with Image.open(p) as im:
        return im.copy()


def _image_to_data_uri(
    img_source: Path | str | Image.Image,
    run_dir: Path,
    episode_root: Path,
    *,
    preserve_alpha: bool = False,
    max_dim: int = 1920,
) -> str:
    if isinstance(img_source, Image.Image):
        return _pil_to_data_uri(img_source, preserve_alpha=preserve_alpha, max_dim=max_dim)
    raw = str(img_source or "").strip()
    if not raw:
        return ""
    im = _load_validated_pil(raw, run_dir, episode_root)
    return _pil_to_data_uri(im, preserve_alpha=preserve_alpha, max_dim=max_dim)


def _save_jpeg_under_limit(img_rgb: Image.Image, out_path: Path, max_bytes: int = 1_900_000) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for idx, q in enumerate((95, 92, 88, 84, 78)):
        sub = 0 if idx <= 1 else 2
        img_rgb.save(out_path, format="JPEG", quality=q, subsampling=sub, optimize=True, progressive=True)
        sz = out_path.stat().st_size
        if sz <= max_bytes:
            return sz
    return out_path.stat().st_size


def _esc(val: str) -> str:
    return html.escape((val or "").strip(), quote=True)


def _split_headline_lines(headline: str, max_lines: int = 2) -> list[str]:
    clean = (headline or "").strip()
    if not clean:
        return []
    if "\n" in clean:
        return [ln.strip() for ln in clean.splitlines() if ln.strip()][:max_lines]
    if _has_cjk(clean):
        if max_lines <= 1 or len(clean) <= 9:
            return [clean]
        mid = len(clean) // 2
        return [clean[:mid], clean[mid:]]
    words = clean.split()
    if max_lines <= 1 or len(words) <= 3 or len(clean) <= 15:
        return [clean]
    best_i = len(words) // 2
    best_diff = 10**9
    for i in range(1, len(words)):
        l1 = " ".join(words[:i])
        l2 = " ".join(words[i:])
        diff = abs(len(l1) - len(l2))
        if diff < best_diff:
            best_diff = diff
            best_i = i
    return [" ".join(words[:best_i]), " ".join(words[best_i:])]


def _svg_curved_arrow(
    sx: int,
    sy: int,
    tx: int,
    ty: int,
    *,
    color: str = "#FFFFFF",
    outline: str = "#090B10",
    add_ring: bool = False,
    ring_color: str = "#FF3B30",
) -> str:
    """Render a crisp broadcast-grade curved pointer arrow (and optional target ring) in SVG."""
    mx = int((sx + tx) * 0.5)
    my = max(72, min(sy, ty) - 95)
    # Tangent vector from control point (mx, my) -> (tx, ty) for arrowhead rotation
    import math

    ang = math.degrees(math.atan2(ty - my, tx - mx))
    ring_svg = (
        f'<circle cx="{tx + 28}" cy="{ty + 6}" r="58" fill="none" stroke="{outline}" stroke-width="11" opacity="0.78"/>'
        f'<circle cx="{tx + 28}" cy="{ty + 6}" r="58" fill="none" stroke="{ring_color}" stroke-width="6"/>'
        if add_ring
        else ""
    )
    return f"""
    <svg class="pointer-svg" width="1280" height="720" viewBox="0 0 1280 720" style="position:absolute;inset:0;z-index:8;pointer-events:none;">
      {ring_svg}
      <path d="M {sx} {sy} Q {mx} {my} {tx} {ty}" fill="none" stroke="{outline}" stroke-width="15" stroke-linecap="round" opacity="0.86"/>
      <path d="M {sx} {sy} Q {mx} {my} {tx} {ty}" fill="none" stroke="{color}" stroke-width="8.5" stroke-linecap="round"/>
      <g transform="translate({tx},{ty}) rotate({ang:.1f})">
        <polygon points="8,0 -24,-17 -18,0 -24,17" fill="{color}" stroke="{outline}" stroke-width="4" stroke-linejoin="round"/>
      </g>
    </svg>
    """


def _common_base_css(font_css: str, grain_uri: str, w: int, h: int) -> str:
    """
    Shared foundation CSS with Vietnamese & Polish diacritic-safe stroke/gradient padding
    (`padding: 0.22em 0.12em; margin: -0.22em -0.12em; paint-order: stroke fill;`)
    so stacked accents (`Ỷ`, `Ử`, `Ắ`, `Ỗ`, `Ą`, `Ś`, `Ż`) NEVER clip or produce dark blobs.
    """
    return f"""
    {font_css}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {w}px;
      height: {h}px;
      overflow: hidden;
      background: #121210;
      font-family: 'BeVietnamPro', 'Malgun Gothic', 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', sans-serif;
      -webkit-font-smoothing: antialiased;
      text-rendering: geometricPrecision;
    }}
    .canvas {{
      position: relative;
      width: {w}px;
      height: {h}px;
      overflow: hidden;
    }}
    .grain-overlay {{
      position: absolute;
      inset: 0;
      z-index: 20;
      pointer-events: none;
      background-image: url('{grain_uri}');
      background-repeat: repeat;
      background-size: 256px 256px;
      opacity: 0.04;
      mix-blend-mode: overlay;
    }}
    .vignette {{
      position: absolute;
      inset: 0;
      z-index: 19;
      pointer-events: none;
      background: radial-gradient(ellipse at 56% 48%, rgba(0,0,0,0) 56%, rgba(0,0,0,0.34) 100%);
    }}
    .stamp-box {{
      display: inline-block;
      background: linear-gradient(135deg, #E11D2E 0%, #A90F1B 100%);
      border: 4px solid #FAF8F5;
      border-radius: 5px;
      padding: 16px 28px 18px 28px;
      transform: rotate(-1.6deg);
      transform-origin: left center;
      box-shadow: 0 16px 32px rgba(0,0,0,0.68), 6px 8px 0 rgba(10,12,16,0.92);
    }}
    .stamp-text {{
      color: #FAF8F5;
      font-weight: 900;
      line-height: 1.24;
      letter-spacing: -0.01em;
      text-shadow: 0 3px 6px rgba(0,0,0,0.42);
      white-space: nowrap;
      padding: 0.08em 0.04em;
    }}
    /* Diacritic-safe Gold Metric: exact 1:1 overlay of stroke back + gradient front */
    .gold-metric-wrap {{
      position: relative;
      display: inline-block;
      max-width: 100%;
      padding: 0;
      margin: -0.16em -0.10em;
      filter: drop-shadow(0 8px 18px rgba(0,0,0,0.88)) drop-shadow(0 4px 0 #090B10);
    }}
    .gold-metric-back {{
      display: block;
      font-weight: 900;
      line-height: 1.24;
      letter-spacing: -0.02em;
      color: #090B10;
      -webkit-text-stroke: 14px #090B10;
      paint-order: stroke fill;
      stroke-linejoin: round;
      white-space: nowrap;
      padding: 0.22em 0.14em;
      user-select: none;
    }}
    .gold-metric-front {{
      position: absolute;
      left: 0;
      top: 0;
      display: block;
      font-weight: 900;
      line-height: 1.24;
      letter-spacing: -0.02em;
      background: linear-gradient(180deg, #FFF8C9 0%, #FFD43B 54%, #F59E0B 100%);
      -webkit-background-clip: text;
      background-clip: text;
      -webkit-text-fill-color: transparent;
      white-space: nowrap;
      padding: 0.22em 0.14em;
    }}
    .outlined-hero {{
      font-weight: 900;
      line-height: 1.22;
      letter-spacing: -0.015em;
      paint-order: stroke fill;
      -webkit-text-stroke: 12px #080A0F;
      text-shadow: 0 10px 24px rgba(0,0,0,0.86), 0 5px 0 #080A0F;
      padding: 0.16em 0.10em;
      margin: -0.14em -0.10em;
      white-space: nowrap;
    }}
    """


def _autofit_script(rough_js: str = "", rough_hook: str = "") -> str:
    return f"""
    <script>
    {rough_js}
    (function() {{
      function autoFitText() {{
        const els = document.querySelectorAll('[data-autofit="1"]');
        for (const el of els) {{
          const maxW = parseFloat(el.dataset.maxWidth || el.parentElement.clientWidth || 620);
          let sz = parseFloat(window.getComputedStyle(el).fontSize) || 96;
          const minSz = parseFloat(el.dataset.minSize || 34);
          while (sz > minSz && el.getBoundingClientRect().width > maxW) {{
            sz -= 2;
            el.style.fontSize = sz + 'px';
          }}
          if (el.dataset.syncTarget) {{
            const partner = document.getElementById(el.dataset.syncTarget);
            if (partner) partner.style.fontSize = sz + 'px';
          }}
        }}
        const svg = document.getElementById('roughLayer');
        if (svg) {{
          while (svg.firstChild) svg.removeChild(svg.firstChild);
        }}
        {rough_hook}
      }}
      window.__autoFitAll = autoFitText;
      autoFitText();
      if (document.fonts && document.fonts.ready) {{
        document.fonts.ready.then(autoFitText);
      }}
    }})();
    </script>
    """


# ==============================================================================
# 1. VIETNAMESE MARKET WINNER: `vi_vivid_impact`
#    (Broadcast/Editorial Studio DNA: tall BarlowCondensed hierarchy,
#     clean left-accent kicker bar, strict 2-tone Gold + Off-White, ZERO cartoon outline!)
# ==============================================================================
def _render_vi_vivid_impact_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    secondary_hex: str,
    focal_xy: list[float] | None,
    trend_arrow: str,
    font_css: str,
    grain_uri: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)

    met_color = (accent_hex or "#F5C542").strip()
    sec_clean = (secondary_hex or "").strip()
    hl_color = "#F4F6F8" if (not sec_clean or sec_clean.upper() == "#22C55E") else sec_clean

    m_size = 184 if len(metric) <= 7 else (152 if len(metric) <= 10 else 124)
    hl_size = 92 if len(hl_lines) == 1 else 78
    stack_w = 580 if cutout_uri else 740
    max_text_w = 560 if cutout_uri else 720

    kicker_html = (
        f'<div class="vi-kicker" data-autofit="1" data-max-width="{max_text_w}" data-min-size="16">{_esc(kicker)}</div>'
        if kicker
        else ""
    )
    metric_html = (
        f'<div class="vi-metric" data-autofit="1" data-max-width="{max_text_w}" data-min-size="64" style="font-size:{m_size}px;color:{met_color};">{_esc(metric)}</div>'
        if metric
        else ""
    )
    rule_html = f'<div class="vi-rule" style="background:{met_color};"></div>' if (metric and hl_lines) else ""
    headline_html = (
        f'<div class="vi-headline" data-autofit="1" data-max-width="{max_text_w}" data-min-size="48" style="font-size:{hl_size}px;color:{hl_color};">{hl_html}</div>'
        if hl_lines
        else ""
    )
    cutout_html = f'<img class="vi-cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""

    arrow_svg = ""
    if trend_arrow in ("down", "up"):
        if trend_arrow == "down":
            arrow_svg = """
            <svg width="1280" height="720" viewBox="0 0 1280 720" style="position:absolute;inset:0;z-index:3;pointer-events:none;">
              <polyline points="560,118 760,255 855,205 1135,435" fill="none" stroke="#090B10" stroke-width="20" stroke-linecap="round" stroke-linejoin="round" opacity="0.62"/>
              <polyline points="560,118 760,255 855,205 1135,435" fill="none" stroke="#E5484D" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>
              <polygon points="1162,456 1102,446 1144,398" fill="#E5484D" stroke="#FFFFFF" stroke-width="3"/>
            </svg>
            """
        else:
            arrow_svg = """
            <svg width="1280" height="720" viewBox="0 0 1280 720" style="position:absolute;inset:0;z-index:3;pointer-events:none;">
              <polyline points="560,445 775,310 870,350 1140,128" fill="none" stroke="#090B10" stroke-width="20" stroke-linecap="round" stroke-linejoin="round" opacity="0.62"/>
              <polyline points="560,445 775,310 870,350 1140,128" fill="none" stroke="#F5C542" stroke-width="11" stroke-linecap="round" stroke-linejoin="round"/>
              <polygon points="1166,108 1146,166 1105,120" fill="#F5C542" stroke="#FFFFFF" stroke-width="3"/>
            </svg>
            """
    elif focal_xy and len(focal_xy) >= 2:
        tx = int(w * float(focal_xy[0]))
        ty = int(h * float(focal_xy[1]))
        arrow_svg = _svg_curved_arrow(635, 435, max(690, tx - 65), ty, color=met_color, add_ring=True, ring_color="#E5484D")

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Clean directional editorial scrim — preserves bright subject on right while ensuring crisp text contrast */
.vi-cushion {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background:
    linear-gradient(90deg, rgba(8, 11, 16, 0.90) 0%, rgba(8, 11, 16, 0.76) 38%, rgba(8, 11, 16, 0.22) 64%, rgba(8, 11, 16, 0.0) 84%),
    linear-gradient(180deg, rgba(8, 11, 16, 0.10) 0%, rgba(8, 11, 16, 0.0) 45%, rgba(8, 11, 16, 0.50) 100%);
}}
.vi-cutout {{
  position: absolute;
  right: 12px;
  bottom: 0;
  height: 95%;
  width: auto;
  z-index: 4;
  object-fit: contain;
  filter: drop-shadow(-16px 14px 32px rgba(0,0,0,0.72));
}}
.vi-stack {{
  position: absolute;
  left: 60px;
  top: 50%;
  transform: translateY(-48%);
  width: {stack_w}px;
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 0;
}}
.vi-kicker {{
  font-family: 'InterTight', 'BeVietnamPro', sans-serif;
  font-weight: 700;
  font-size: 20px;
  letter-spacing: 0.16em;
  color: #E2E8F0;
  background: rgba(8, 11, 16, 0.56);
  border-left: 4px solid {met_color};
  padding: 7px 14px 7px 12px;
  border-radius: 2px;
  margin-bottom: 14px;
  white-space: nowrap;
}}
.vi-metric {{
  font-family: 'BarlowCondensed', 'InterTight', sans-serif;
  font-weight: 800;
  line-height: 0.92;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  text-shadow: 0 8px 28px rgba(0,0,0,0.72), 0 2px 6px rgba(0,0,0,0.55);
  white-space: nowrap;
}}
.vi-rule {{
  width: 64px;
  height: 4px;
  margin: 14px 0 16px 0;
  border-radius: 1px;
}}
.vi-headline {{
  font-family: 'BarlowCondensed', 'InterTight', sans-serif;
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: 0.01em;
  text-shadow: 0 6px 24px rgba(0,0,0,0.78), 0 2px 6px rgba(0,0,0,0.60);
  padding-top: 0.04em;
  white-space: nowrap;
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="vi-cushion"></div>
    {arrow_svg}
    {cutout_html}
    <div class="vi-stack">
      {kicker_html}
      {metric_html}
      {rule_html}
      {headline_html}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 2. JAPANESE MARKET WINNER: `ja_jouhou_bold` & `ja_roudoku_senior`
def _render_ja_roudoku_senior_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    font_css: str,
    grain_uri: str,
) -> str:
    """
    Japanese Senior Roudoku 150K-View Winner (`シニアのスカッと朗読` DNA):
      - Full-bleed bright bust-up confrontation scene leaving the center 66% 100% unobstructed (zero dark middle boxes).
      - Top full-width single-line bar: Pure White `#FFFFFF` Extra-Black Kaku-Gothic with massive 20px pitch-black stroke (villain quote / premise).
      - Bottom full-width single-line bar: Vivid Crimson `#FF2020` (or warm gold override) Extra-Black Kaku-Gothic with 22px pitch-black stroke (protagonist move / shocking consequence).
    """
    top_text = (metric or "").strip()
    bot_text = (headline or "").strip()
    if not top_text and bot_text:
        parts = _split_headline_lines(bot_text, max_lines=2)
        if len(parts) == 2:
            top_text, bot_text = parts[0], parts[1]
    top_size = 104 if len(top_text) <= 12 else (92 if len(top_text) <= 15 else 82)
    bot_size = 116 if len(bot_text) <= 11 else (100 if len(bot_text) <= 14 else 88)
    bot_color = accent_hex if (accent_hex and accent_hex.upper() not in ("#D8A23A", "#1D4E89")) else "#FF2222"

    kicker_clean = (kicker or "").strip()
    kicker_html = (
        f'<div class="jr-kicker ja-font">{_esc(kicker_clean)}</div>'
        if kicker_clean
        else ""
    )
    top_html = (
        f'<div class="jr-top-wrap"><div class="jr-top-line ja-font" data-autofit="1" data-max-width="{w - 64}" data-min-size="54" style="font-size:{top_size}px;">{_esc(top_text)}</div></div>'
        if top_text
        else ""
    )
    bot_html = (
        f'<div class="jr-bot-wrap"><div class="jr-bot-line ja-font" data-autofit="1" data-max-width="{w - 360}" data-min-size="52" style="font-size:{bot_size}px; color:{bot_color};">{_esc(bot_text)}</div></div>'
        if bot_text
        else ""
    )
    cutout_html = f'<img class="jr-cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.ja-font {{
  font-family: 'NotoSansJP', 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', sans-serif;
  font-weight: 900;
  font-variation-settings: 'wght' 900;
  letter-spacing: 0.01em;
}}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Subtle top & bottom edge feather only — middle 68% stays 100% bright & crisp */
.jr-edge-guard {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background:
    linear-gradient(180deg, rgba(10, 8, 8, 0.34) 0%, rgba(10, 8, 8, 0.0) 21%, rgba(10, 8, 8, 0.0) 76%, rgba(10, 8, 8, 0.44) 100%);
}}
.jr-cutout {{
  position: absolute;
  right: 12px;
  bottom: 0;
  height: 92%;
  width: auto;
  z-index: 3;
  object-fit: contain;
  filter: drop-shadow(-8px 8px 18px rgba(0,0,0,0.55));
}}
.jr-top-wrap {{
  position: absolute;
  top: 14px;
  left: 28px;
  right: 28px;
  z-index: 6;
  display: flex;
  justify-content: center;
  align-items: center;
  text-align: center;
}}
.jr-top-line {{
  color: #FFFFFF;
  white-space: nowrap;
  line-height: 1.08;
  -webkit-text-stroke: 21px #050505;
  paint-order: stroke fill;
  stroke-linejoin: round;
  filter: drop-shadow(0 6px 0 #050505) drop-shadow(0 10px 18px rgba(0,0,0,0.68));
}}
.jr-bot-wrap {{
  position: absolute;
  bottom: 20px;
  left: 28px;
  right: 332px;
  z-index: 6;
  display: flex;
  justify-content: flex-start;
  align-items: center;
  text-align: left;
}}
.jr-bot-line {{
  white-space: nowrap;
  line-height: 1.08;
  -webkit-text-stroke: 23px #050505;
  paint-order: stroke fill;
  stroke-linejoin: round;
  filter: drop-shadow(0 6px 0 #050505) drop-shadow(0 0 3px rgba(255,255,255,0.45)) drop-shadow(0 12px 20px rgba(0,0,0,0.78));
}}
.jr-kicker {{
  position: absolute;
  top: 138px;
  right: 26px;
  z-index: 6;
  background: #FFFDF7;
  color: #C81E1E;
  border: 5px solid #111111;
  border-radius: 999px;
  padding: 10px 16px;
  font-size: 34px;
  writing-mode: vertical-rl;
  text-orientation: upright;
  letter-spacing: 0.06em;
  box-shadow: 0 8px 18px rgba(0,0,0,0.45);
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="jr-edge-guard"></div>
    {cutout_html}
    {kicker_html}
    {top_html}
    {bot_html}
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""
#    (2-Tier High-Contrast Dark-Mode Escape:
#     Left: 0deg Heavy Gothic Yellow #FFD400 thick-black-outlined Line 1 +
#     solid Alarm-Red #D90429 white-text Banner Line 2 (NO kicker/top-bar/navy-box)
#     Right: Bright 52% close-up focal object + crisp Alarm-Red alert overlays!)
# ==============================================================================
def _build_ja_right_overlay_html(right_overlay: dict[str, Any] | None) -> str:
    """Render clean HTML/SVG alarm-red right-half overlays for `ja_jouhou_bold`."""
    if not isinstance(right_overlay, dict) or not right_overlay:
        return ""
    mode = str(right_overlay.get("mode") or "").strip().lower()
    if not mode:
        return ""

    if mode == "closed_notice":
        title = _esc(str(right_overlay.get("title") or "閉店のお知らせ"))
        return f"""
        <div class="ja-ro-closed-notice">
          <div class="ja-ro-closed-inner">
            <div class="ja-ro-closed-title ja-font">{title}</div>
            <div class="ja-ro-closed-seal ja-font">閉店</div>
          </div>
        </div>
        """

    if mode == "crash_arrow":
        badge = str(right_overlay.get("badge") or "").strip()
        peak_label = str(right_overlay.get("peak_label") or "").strip()
        badge_html = f'<div class="ja-ro-plaque">{_esc(badge)}</div>' if badge else ""
        peak_html = (
            f'<div class="ja-ro-peak ja-font">{_esc(peak_label)}</div>' if peak_label else ""
        )
        arrow_svg = """
        <svg class="ja-ro-crash-svg" viewBox="0 0 600 620" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <filter id="jaCrashShadow" x="-20%" y="-20%" width="150%" height="150%">
              <feDropShadow dx="0" dy="8" stdDeviation="6" flood-color="#000000" flood-opacity="0.82"/>
            </filter>
          </defs>
          <g filter="url(#jaCrashShadow)">
            <polyline points="46,110 210,165 265,95 390,340 435,285 526,515"
              fill="none" stroke="#FFFFFF" stroke-width="34" stroke-linecap="round" stroke-linejoin="round"/>
            <polyline points="46,110 210,165 265,95 390,340 435,285 526,515"
              fill="none" stroke="#E60012" stroke-width="20" stroke-linecap="round" stroke-linejoin="round"/>
            <polygon points="552,568 450,515 546,458" fill="#E60012" stroke="#FFFFFF" stroke-width="7" stroke-linejoin="round"/>
          </g>
        </svg>
        """
        return f"{badge_html}{peak_html}{arrow_svg}"

    if mode == "error_warranty_stamp":
        led_text = _esc(str(right_overlay.get("led_text") or "ERROR"))
        stamp_text = _esc(str(right_overlay.get("stamp_text") or "保証期間終了"))
        return f"""
        <div class="ja-ro-led-chip">{led_text}</div>
        <div class="ja-ro-warranty-slip">
          <div class="ja-ro-warranty-lines"></div>
          <div class="ja-ro-warranty-stamp ja-font">{stamp_text}</div>
        </div>
        """

    if mode == "vertical_banner_crash":
        banner_text = str(right_overlay.get("banner_text") or "閉店・営業終了").strip()
        parts = [p.strip() for p in re.split(r"[・/|\n]+", banner_text) if p.strip()]
        top_txt = _esc(parts[0] if parts else "閉店")
        sub_txt = _esc(parts[1] if len(parts) > 1 else "営業終了")
        return f"""
        <div class="ja-ro-vert-banner">
          <div class="ja-ro-vert-top ja-font">{top_txt}</div>
          <div class="ja-ro-vert-sub ja-font">{sub_txt}</div>
        </div>
        <svg class="ja-ro-crash-svg ja-ro-crash-compact" viewBox="0 0 600 620" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <filter id="jaCrashShadowV" x="-20%" y="-20%" width="150%" height="150%">
              <feDropShadow dx="0" dy="8" stdDeviation="6" flood-color="#000000" flood-opacity="0.82"/>
            </filter>
          </defs>
          <g filter="url(#jaCrashShadowV)">
            <polyline points="85,120 225,180 275,130 410,415 448,370 520,528"
              fill="none" stroke="#FFFFFF" stroke-width="30" stroke-linecap="round" stroke-linejoin="round"/>
            <polyline points="85,120 225,180 275,130 410,415 448,370 520,528"
              fill="none" stroke="#E60012" stroke-width="18" stroke-linecap="round" stroke-linejoin="round"/>
            <polygon points="545,576 452,522 544,474" fill="#E60012" stroke="#FFFFFF" stroke-width="6" stroke-linejoin="round"/>
          </g>
        </svg>
        """

    if mode == "debt_bar_spike":
        peak_label = _esc(str(right_overlay.get("peak_label") or "82歳"))
        return f"""
        <div class="ja-ro-debt-chart">
          <div class="ja-ro-peak-pill ja-font">{peak_label}</div>
          <div class="ja-ro-bars">
            <div class="ja-ro-bar" style="height:56px; opacity:0.86;"></div>
            <div class="ja-ro-bar" style="height:98px; opacity:0.90;"></div>
            <div class="ja-ro-bar" style="height:146px; opacity:0.94;"></div>
            <div class="ja-ro-bar" style="height:208px; opacity:0.97;"></div>
            <div class="ja-ro-bar ja-ro-bar-peak" style="height:292px;"></div>
          </div>
          <div class="ja-ro-chart-base"></div>
        </div>
        """

    if mode == "warning_sign_crash":
        badge_text = str(right_overlay.get("badge_text") or "危険・修繕不能").strip()
        parts = [p.strip() for p in re.split(r"[・/|\n]+", badge_text) if p.strip()]
        top_txt = _esc(parts[0] if parts else "危険")
        sub_txt = _esc(parts[1] if len(parts) > 1 else "修繕不能")
        return f"""
        <div class="ja-ro-hazard-card">
          <div class="ja-ro-hazard-stripe"></div>
          <div class="ja-ro-hazard-body">
            <div class="ja-ro-hazard-top ja-font">⚠ {top_txt}</div>
            <div class="ja-ro-hazard-sub ja-font">{sub_txt}</div>
          </div>
        </div>
        <svg class="ja-ro-crash-svg ja-ro-crash-compact" viewBox="0 0 600 620" xmlns="http://www.w3.org/2000/svg">
          <defs>
            <filter id="jaCrashShadowW" x="-20%" y="-20%" width="150%" height="150%">
              <feDropShadow dx="0" dy="8" stdDeviation="6" flood-color="#000000" flood-opacity="0.82"/>
            </filter>
          </defs>
          <g filter="url(#jaCrashShadowW)">
            <polyline points="110,200 250,245 305,215 445,465 485,435 535,540"
              fill="none" stroke="#FFFFFF" stroke-width="28" stroke-linecap="round" stroke-linejoin="round"/>
            <polyline points="110,200 250,245 305,215 445,465 485,435 535,540"
              fill="none" stroke="#E60012" stroke-width="17" stroke-linecap="round" stroke-linejoin="round"/>
            <polygon points="558,582 470,536 556,492" fill="#E60012" stroke="#FFFFFF" stroke-width="6" stroke-linejoin="round"/>
          </g>
        </svg>
        """

    return ""


def _render_ja_jouhou_bold_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
    right_overlay: dict[str, Any] | None = None,
) -> str:
    del kicker  # Suppressed in 2-tier ja_jouhou_bold v2 design
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    m_size = 118 if len(metric) <= 7 else 104
    hl_size = 98 if len(hl_lines) == 1 else 76

    metric_html = (
        f'<div class="ja-metric-l1 ja-font" data-autofit="1" data-max-width="615" data-min-size="60" style="font-size:{m_size}px;">{_esc(metric)}</div>'
        if metric
        else ""
    )
    headline_html = (
        f"""
        <div class="ja-alarm-banner">
          <div class="ja-alarm-inner ja-font" data-autofit="1" data-max-width="580" data-min-size="52" style="font-size:{hl_size}px;">{hl_html}</div>
        </div>
        """
        if hl_lines
        else ""
    )
    cutout_html = f'<img class="ja-cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""
    right_overlay_html = _build_ja_right_overlay_html(right_overlay)
    arrow_svg = ""
    if not right_overlay_html and focal_xy and len(focal_xy) >= 2:
        tx = int(w * float(focal_xy[0]))
        ty = int(h * float(focal_xy[1]))
        arrow_svg = _svg_curved_arrow(610, 460, max(660, tx - 56), ty, color="#FFD400", add_ring=True, ring_color="#D90429")

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.ja-font {{
  font-family: 'NotoSansJP', 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', sans-serif;
  font-weight: 900;
  font-variation-settings: 'wght' 900;
  letter-spacing: 0.01em;
}}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Tight left-side dark scrim leaving right 52% bright and vivid against #0F0F0F dark mode */
.ja-scrim {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background:
    linear-gradient(90deg, rgba(6, 8, 14, 0.94) 0%, rgba(6, 8, 14, 0.78) 34%, rgba(6, 8, 14, 0.16) 49%, rgba(6, 8, 14, 0.0) 60%);
}}
.ja-cutout {{
  position: absolute;
  right: 14px;
  bottom: 0;
  height: 94%;
  width: auto;
  z-index: 4;
  object-fit: contain;
  filter: drop-shadow(-10px 10px 22px rgba(0,0,0,0.72));
}}
.ja-col {{
  position: absolute;
  left: 40px;
  top: 0;
  bottom: 0;
  width: 635px;
  z-index: 6;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: 22px;
}}
.ja-metric-l1 {{
  color: #FFD400;
  line-height: 1.12;
  -webkit-text-stroke: 16px #000000;
  paint-order: stroke fill;
  stroke-linejoin: round;
  filter: drop-shadow(0 8px 0 #000000) drop-shadow(0 14px 28px rgba(0,0,0,0.92));
  white-space: nowrap;
  padding: 0.14em 0.08em;
  margin: -0.14em -0.08em;
}}
.ja-alarm-banner {{
  display: inline-block;
  background: #D90429;
  border-radius: 4px;
  padding: 12px 26px 14px;
  box-shadow: 0 14px 28px rgba(0,0,0,0.85), 8px 8px 0 #000000;
}}
.ja-alarm-inner {{
  color: #FFFFFF;
  line-height: 1.15;
  text-shadow: 0 4px 0 rgba(0,0,0,0.55);
  white-space: nowrap;
}}
/* Right-half alarm overlays (z-index: 5) */
.ja-ro-closed-notice {{
  position: absolute;
  right: 34px;
  top: 28px;
  z-index: 5;
  background: #FAF9F6;
  padding: 10px;
  border-radius: 3px;
  transform: rotate(2.8deg);
  box-shadow: 0 18px 34px rgba(0,0,0,0.72), 6px 6px 0 rgba(0,0,0,0.45);
}}
.ja-ro-closed-inner {{
  border: 3.5px solid #D90429;
  padding: 18px 28px;
  display: flex;
  align-items: center;
  gap: 16px;
}}
.ja-ro-closed-title {{
  color: #111318;
  font-size: 48px;
  line-height: 1.05;
  white-space: nowrap;
}}
.ja-ro-closed-seal {{
  width: 58px;
  height: 58px;
  border-radius: 50%;
  border: 3.5px solid #D90429;
  color: #D90429;
  font-size: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  transform: rotate(8deg);
  flex-shrink: 0;
}}
.ja-ro-crash-svg {{
  position: absolute;
  right: 22px;
  top: 46px;
  width: 590px;
  height: 620px;
  z-index: 5;
  pointer-events: none;
}}
.ja-ro-crash-compact {{
  right: 16px;
  top: 70px;
  width: 540px;
  height: 580px;
}}
.ja-ro-plaque {{
  position: absolute;
  right: 42px;
  top: 34px;
  z-index: 5;
  background: linear-gradient(180deg, #E2E8F0 0%, #CBD5E1 100%);
  color: #0F172A;
  border: 3px solid #0F172A;
  border-radius: 3px;
  padding: 10px 24px;
  font-family: 'InterTight', 'BeVietnamPro', sans-serif;
  font-weight: 900;
  font-size: 32px;
  letter-spacing: 0.08em;
  box-shadow: 0 12px 24px rgba(0,0,0,0.65);
}}
.ja-ro-peak {{
  position: absolute;
  right: 300px;
  top: 52px;
  z-index: 5;
  background: #D90429;
  color: #FFFFFF;
  border: 3.5px solid #FFFFFF;
  border-radius: 6px;
  padding: 6px 20px;
  font-size: 46px;
  line-height: 1.08;
  box-shadow: 0 10px 22px rgba(0,0,0,0.75);
}}
.ja-ro-led-chip {{
  position: absolute;
  right: 44px;
  top: 40px;
  z-index: 5;
  background: #080C12;
  color: #FF1E38;
  border: 4px solid #D90429;
  border-radius: 6px;
  padding: 10px 28px;
  font-family: 'IBMPlexMono', monospace;
  font-weight: 700;
  font-size: 52px;
  letter-spacing: 0.12em;
  text-shadow: 0 0 14px rgba(255,30,56,0.85);
  box-shadow: 0 14px 28px rgba(0,0,0,0.80);
}}
.ja-ro-warranty-slip {{
  position: absolute;
  right: 38px;
  bottom: 92px;
  z-index: 5;
  background: #F8FAFC;
  border: 2px solid #CBD5E1;
  border-radius: 4px;
  padding: 20px 26px;
  transform: rotate(-4deg);
  box-shadow: 0 18px 34px rgba(0,0,0,0.75);
}}
.ja-ro-warranty-lines {{
  width: 240px;
  height: 18px;
  margin-bottom: 12px;
  background: repeating-linear-gradient(180deg, #94A3B8 0 3px, transparent 3px 9px);
}}
.ja-ro-warranty-stamp {{
  color: #D90429;
  border: 5px solid #D90429;
  border-radius: 4px;
  padding: 8px 18px;
  font-size: 40px;
  line-height: 1.05;
  transform: rotate(-3deg);
  background: rgba(255,255,255,0.92);
}}
.ja-ro-vert-banner {{
  position: absolute;
  right: 52px;
  top: 38px;
  z-index: 5;
  background: #FAF9F6;
  border: 4px solid #D90429;
  border-radius: 3px;
  padding: 18px 16px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  box-shadow: 0 18px 36px rgba(0,0,0,0.78);
}}
.ja-ro-vert-top {{
  background: #D90429;
  color: #FFFFFF;
  padding: 8px 14px;
  font-size: 46px;
  line-height: 1.05;
}}
.ja-ro-vert-sub {{
  writing-mode: vertical-rl;
  text-orientation: upright;
  color: #111318;
  font-size: 44px;
  line-height: 1.05;
  letter-spacing: 0.08em;
}}
.ja-ro-debt-chart {{
  position: absolute;
  right: 44px;
  bottom: 42px;
  z-index: 5;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 10px;
}}
.ja-ro-peak-pill {{
  background: #D90429;
  color: #FFFFFF;
  border: 4px solid #FFFFFF;
  border-radius: 6px;
  padding: 8px 24px;
  font-size: 54px;
  line-height: 1.05;
  box-shadow: 0 12px 26px rgba(0,0,0,0.85);
}}
.ja-ro-bars {{
  display: flex;
  align-items: flex-end;
  gap: 14px;
  padding: 0 6px;
}}
.ja-ro-bar {{
  width: 44px;
  background: linear-gradient(180deg, #FF2A42 0%, #B80420 100%);
  border: 3px solid #FFFFFF;
  border-bottom: none;
  border-radius: 4px 4px 0 0;
  box-shadow: 0 10px 22px rgba(0,0,0,0.75);
}}
.ja-ro-bar-peak {{
  width: 52px;
  background: linear-gradient(180deg, #FF3B52 0%, #D90429 100%);
  box-shadow: 0 0 24px rgba(217,4,41,0.75), 0 12px 24px rgba(0,0,0,0.85);
}}
.ja-ro-chart-base {{
  width: 310px;
  height: 6px;
  background: #FFFFFF;
  border-radius: 3px;
  box-shadow: 0 4px 12px rgba(0,0,0,0.8);
}}
.ja-ro-hazard-card {{
  position: absolute;
  right: 40px;
  top: 38px;
  z-index: 5;
  background: #FFD400;
  border: 4px solid #000000;
  border-radius: 6px;
  overflow: hidden;
  box-shadow: 0 16px 32px rgba(0,0,0,0.80);
}}
.ja-ro-hazard-stripe {{
  height: 14px;
  background: repeating-linear-gradient(-45deg, #000000 0 14px, #FFD400 14px 28px);
}}
.ja-ro-hazard-body {{
  padding: 12px 22px 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}}
.ja-ro-hazard-top {{
  color: #D90429;
  font-size: 38px;
  line-height: 1.05;
}}
.ja-ro-hazard-sub {{
  color: #111318;
  font-size: 34px;
  line-height: 1.05;
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="ja-scrim"></div>
    {right_overlay_html}
    {arrow_svg}
    {cutout_html}
    <div class="ja-col">
      {metric_html}
      {headline_html}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 3. POLISH FINANCE / HOUSEHOLD WINNER: `pl_yellow_bar`
#    (Dla Pieniędzy 589K DNA: bright real-world scene + urgent red corner badge +
#     high-contrast dark/neon price chip + bold Signal-Yellow #FFE600 bottom bar!)
# ==============================================================================
def _render_pl_yellow_bar_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    hl_size = 76 if len(hl_lines) == 1 else 62
    m_size = 86 if len(metric) <= 10 else 70

    # Metric color: green for + / gain, red-orange for - / loss / cost, else gold
    m_accent = "#FF4D4F" if (metric.startswith("-") or "STRAT" in headline.upper() or "BŁĘD" in metric.upper()) else "#4ADE80"
    if not metric.startswith(("+", "-")):
        m_accent = "#FFE600"

    kicker_html = (
        f'<div class="pl-urgent-pill">{_esc(kicker)}</div>'
        if kicker
        else ""
    )
    metric_html = (
        f'<div class="pl-price-chip"><span class="pl-price-txt" data-autofit="1" data-max-width="520" data-min-size="44" style="font-size:{m_size}px;color:{m_accent};">{_esc(metric)}</span></div>'
        if metric
        else ""
    )
    headline_html = (
        f'<div class="pl-yellow-banner"><div class="pl-yellow-txt" data-autofit="1" data-max-width="760" data-min-size="40" style="font-size:{hl_size}px;">{hl_html}</div></div>'
        if hl_lines
        else ""
    )
    cutout_html = f'<img class="pl-cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""
    arrow_svg = ""
    if focal_xy and len(focal_xy) >= 2:
        tx = int(w * float(focal_xy[0]))
        ty = int(h * float(focal_xy[1]))
        arrow_svg = _svg_curved_arrow(560, 390, max(620, tx - 55), ty, color="#FFE600", add_ring=True, ring_color="#EF4444")

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
.pl-soft-grad {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background: linear-gradient(180deg, rgba(10,14,22,0.22) 0%, rgba(10,14,22,0.0) 45%, rgba(10,14,22,0.68) 100%);
}}
.pl-frame {{
  position: absolute;
  inset: 0;
  border: 8px solid #FFE600;
  z-index: 15;
  pointer-events: none;
}}
.pl-urgent-pill {{
  position: absolute;
  top: 34px;
  left: 38px;
  z-index: 8;
  background: #DC2626;
  color: #FFFFFF;
  font-weight: 900;
  font-size: 26px;
  letter-spacing: 0.06em;
  padding: 8px 20px;
  border-radius: 4px;
  border: 3px solid #FFFFFF;
  box-shadow: 0 8px 20px rgba(0,0,0,0.55);
}}
.pl-cutout {{
  position: absolute;
  right: 18px;
  bottom: 0;
  height: 94%;
  width: auto;
  z-index: 5;
  object-fit: contain;
  filter: drop-shadow(-10px 10px 24px rgba(0,0,0,0.72));
}}
.pl-bottom-dock {{
  position: absolute;
  left: 38px;
  bottom: 38px;
  z-index: 9;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 14px;
}}
.pl-price-chip {{
  display: inline-block;
  background: rgba(11, 15, 25, 0.94);
  border: 4px solid #FFFFFF;
  border-radius: 8px;
  padding: 10px 24px 12px 24px;
  box-shadow: 0 12px 28px rgba(0,0,0,0.72);
}}
.pl-price-txt {{
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.02em;
  white-space: nowrap;
  display: inline-block;
  padding: 0.06em 0.04em;
}}
.pl-yellow-banner {{
  display: inline-block;
  background: #FFE600;
  border: 5px solid #090B0E;
  padding: 14px 28px 16px 28px;
  box-shadow: 8px 9px 0 #090B0E, 0 16px 32px rgba(0,0,0,0.62);
}}
.pl-yellow-txt {{
  color: #090B0E;
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.015em;
  white-space: nowrap;
  padding: 0.06em 0.04em;
}}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="pl-soft-grad"></div>
    {arrow_svg}
    {cutout_html}
    {kicker_html}
    <div class="pl-bottom-dock">
      {metric_html}
      {headline_html}
    </div>
    <div class="pl-frame"></div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 4. POLISH GEOPOLITICS / MAP WINNER: `pl_sticky_map`
#    (Good Times Bad Times PL 418K DNA: unobstructed bright map/geopolitics visual
#     + tilted tactile yellow sticky-note card + bold ink text + map pointer!)
# ==============================================================================
def _render_pl_sticky_map_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    kicker: str,
    metric: str,
    headline: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    m_size = 78 if len(metric) <= 10 else 64
    hl_size = 58 if len(hl_lines) == 1 else 48

    tx = int(w * float(focal_xy[0])) if focal_xy and len(focal_xy) >= 2 else int(w * 0.72)
    ty = int(h * float(focal_xy[1])) if focal_xy and len(focal_xy) >= 2 else int(h * 0.46)
    arrow_svg = _svg_curved_arrow(495, 430, max(560, tx - 50), ty, color="#FFFFFF", add_ring=True, ring_color="#DC2626")

    kicker_html = f'<div class="sticky-kicker">{_esc(kicker)}</div>' if kicker else ""
    metric_html = (
        f'<div class="sticky-metric" data-autofit="1" data-max-width="436" data-min-size="38" style="font-size:{m_size}px;">{_esc(metric)}</div>'
        if metric
        else ""
    )
    hl_block = (
        f'<div class="sticky-head"><span class="sticky-head-txt" data-autofit="1" data-max-width="436" data-min-size="32" style="font-size:{hl_size}px;">{hl_html}</span></div>'
        if hl_lines
        else ""
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Tactile Yellow Sticky-Note (Karteczka) */
.sticky-wrap {{
  position: absolute;
  left: 42px;
  bottom: 46px;
  min-width: 460px;
  max-width: 520px;
  background: linear-gradient(165deg, #FEF08A 0%, #FACC15 62%, #EAB308 100%);
  border: 4px solid #0F172A;
  padding: 28px 30px 26px 30px;
  transform: rotate(-3.1deg);
  box-shadow: 12px 16px 0 rgba(15, 23, 42, 0.88), 0 24px 44px rgba(0, 0, 0, 0.62);
  z-index: 9;
  display: inline-flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 10px;
}}
.sticky-pin {{
  position: absolute;
  top: -15px;
  left: 50%;
  transform: translateX(-50%);
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: radial-gradient(circle at 35% 35%, #FF6B6B 0%, #C81E28 70%, #7F1D1D 100%);
  border: 3px solid #0F172A;
  box-shadow: 2px 5px 8px rgba(0,0,0,0.45);
}}
.sticky-kicker {{
  background: #0F172A;
  color: #FEF08A;
  font-family: 'IBMPlexMono', 'BeVietnamPro', sans-serif;
  font-weight: 700;
  font-size: 22px;
  letter-spacing: 0.08em;
  padding: 5px 14px;
  border-radius: 3px;
}}
.sticky-metric {{
  display: inline-block;
  color: #B91C1C;
  font-weight: 900;
  line-height: 1.16;
  letter-spacing: -0.02em;
  white-space: nowrap;
  padding: 0.06em 0.02em;
}}
.sticky-head {{
  border-top: 4px solid #0F172A;
  padding-top: 10px;
  width: 100%;
}}
.sticky-head-txt {{
  display: inline-block;
  color: #0F172A;
  font-weight: 900;
  line-height: 1.18;
  letter-spacing: -0.015em;
  white-space: nowrap;
}}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    {arrow_svg}
    <div class="sticky-wrap">
      <div class="sticky-pin"></div>
      {kicker_html}
      {metric_html}
      {hl_block}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 5. SPACE / SCIENCE AWE WINNER: `cosmic_awe_top`
#    (Astrofaza 444K DNA: 90% unobstructed deep-space beauty, giant clean white
#     + nebular-cyan top-span sans typography, optional inset zoom callout!)
# ==============================================================================
def _render_cosmic_awe_top_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
) -> str:
    cosmic_accent = accent_hex if accent_hex and accent_hex != "#FFD43B" else "#38BDF8"
    top_line = f"{metric} · {headline}" if (metric and headline and len(metric) + len(headline) <= 18) else (metric or headline)
    second_line = headline if (metric and headline and top_line == metric) else ""

    arrow_svg = ""
    if focal_xy and len(focal_xy) >= 2:
        tx = int(w * float(focal_xy[0]))
        ty = int(h * float(focal_xy[1]))
        arrow_svg = _svg_curved_arrow(360, 260, tx - 48, ty, color="#FFFFFF", outline="#050814", add_ring=True, ring_color=cosmic_accent)

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
.cosmic-veil {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background: linear-gradient(180deg, rgba(4, 7, 18, 0.84) 0%, rgba(4, 7, 18, 0.34) 32%, rgba(4, 7, 18, 0.0) 58%);
}}
.cosmic-header {{
  position: absolute;
  top: 34px;
  left: 52px;
  right: 52px;
  z-index: 7;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 6px;
}}
.cosmic-kicker {{
  font-family: 'IBMPlexMono', 'BeVietnamPro', sans-serif;
  font-size: 23px;
  font-weight: 700;
  letter-spacing: 0.16em;
  color: {cosmic_accent};
  text-shadow: 0 3px 12px rgba(0,0,0,0.95);
}}
.cosmic-main {{
  color: #FFFFFF;
  font-weight: 900;
  font-size: 108px;
  line-height: 1.18;
  letter-spacing: -0.02em;
  paint-order: stroke fill;
  -webkit-text-stroke: 10px #040712;
  text-shadow: 0 10px 30px rgba(0,0,0,0.95), 0 0 28px rgba(56, 189, 248, 0.28);
  white-space: nowrap;
  padding: 0.14em 0.08em;
  margin: -0.12em -0.08em;
}}
.cosmic-sub {{
  color: {cosmic_accent};
  font-weight: 900;
  font-size: 76px;
  line-height: 1.18;
  letter-spacing: -0.015em;
  paint-order: stroke fill;
  -webkit-text-stroke: 10px #040712;
  text-shadow: 0 10px 26px rgba(0,0,0,0.95);
  white-space: nowrap;
  padding: 0.14em 0.08em;
  margin: -0.12em -0.08em;
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="cosmic-veil"></div>
    {arrow_svg}
    <div class="cosmic-header">
      {f'<div class="cosmic-kicker">{_esc(kicker)}</div>' if kicker else ''}
      <div class="cosmic-main" data-autofit="1" data-max-width="1160" data-min-size="56">{_esc(top_line)}</div>
      {f'<div class="cosmic-sub" data-autofit="1" data-max-width="1100" data-min-size="44">{_esc(second_line)}</div>' if second_line else ''}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 6. GLOBAL DOCUMENTARY / MAP WINNER: `black_strip_callout`
#    (RealLifeLore 2.1M / Johnny Harris DNA: 85% full-bright visual + tight
#     solid-black highlight strips hugging each line + bold white curved arrow!)
# ==============================================================================
def _render_black_strip_callout_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    m_size = 76 if len(metric) <= 11 else 64
    hl_size = 72 if len(hl_lines) == 1 else 62

    arrow_svg = ""
    if focal_xy and len(focal_xy) >= 2:
        tx = int(w * float(focal_xy[0]))
        ty = int(h * float(focal_xy[1]))
        arrow_svg = _svg_curved_arrow(490, 415, max(560, tx - 50), ty, color="#FFFFFF", add_ring=True, ring_color="#FF3B30")
    cutout_html = f'<img class="bs-cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""

    strips: list[str] = []
    if kicker:
        strips.append(f'<div class="bs-kicker">{_esc(kicker)}</div>')
    if metric:
        strips.append(
            f'<div class="bs-strip"><span class="bs-txt" data-autofit="1" data-max-width="640" data-min-size="42" style="font-size:{m_size}px;color:{accent_hex};">{_esc(metric)}</span></div>'
        )
    for idx, ln in enumerate(hl_lines):
        col = "#FF453A" if (idx == len(hl_lines) - 1 and not metric) else "#FFFFFF"
        strips.append(
            f'<div class="bs-strip"><span class="bs-txt" data-autofit="1" data-max-width="680" data-min-size="40" style="font-size:{hl_size}px;color:{col};">{_esc(ln)}</span></div>'
        )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
.bs-cutout {{
  position: absolute;
  right: 16px;
  bottom: 0;
  height: 94%;
  width: auto;
  z-index: 4;
  object-fit: contain;
  filter: drop-shadow(-10px 10px 24px rgba(0,0,0,0.72));
}}
.bs-stack {{
  position: absolute;
  left: 44px;
  bottom: 44px;
  z-index: 9;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
}}
.bs-kicker {{
  background: {accent_hex};
  color: #090B10;
  font-weight: 900;
  font-size: 24px;
  letter-spacing: 0.06em;
  padding: 6px 16px;
  border-radius: 3px;
  box-shadow: 0 8px 20px rgba(0,0,0,0.60);
}}
.bs-strip {{
  display: inline-block;
  background: rgba(8, 10, 15, 0.94);
  padding: 10px 24px 13px 24px;
  border-left: 7px solid {accent_hex};
  border-radius: 3px;
  box-shadow: 0 14px 30px rgba(0,0,0,0.75);
}}
.bs-txt {{
  display: inline-block;
  font-weight: 900;
  line-height: 1.20;
  letter-spacing: -0.015em;
  white-space: nowrap;
  padding: 0.06em 0.04em;
}}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    {arrow_svg}
    {cutout_html}
    <div class="bs-stack">
      {"".join(strips)}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


# ==============================================================================
# 7–11. UPGRADED CLASSIC TEMPLATES (with adaptive brightness & diacritic safety)
# ==============================================================================
def _render_cinematic_drama_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    cutout_uri: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
    rough_js: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    hl_size = 84 if len(hl_lines) == 1 else 66
    m_size = 114 if len(metric) <= 9 else 94

    kicker_block = (
        f'<div class="kicker" data-autofit="1" data-max-width="610" data-min-size="24">{_esc(kicker)}</div>'
        if kicker
        else ""
    )
    metric_block = (
        f"""
        <div class="gold-metric-wrap">
          <div id="metricBack" class="gold-metric-back" style="font-size:{m_size}px;">{_esc(metric)}</div>
          <div class="gold-metric-front" data-autofit="1" data-max-width="630" data-min-size="54" data-sync-target="metricBack" style="font-size:{m_size}px;">{_esc(metric)}</div>
        </div>
        """
        if metric
        else ""
    )
    headline_block = (
        f'<div class="stamp-box"><div class="stamp-text" data-autofit="1" data-max-width="580" data-min-size="42" style="font-size:{hl_size}px;">{hl_html}</div></div>'
        if hl_lines
        else ""
    )
    cutout_block = f'<img class="cutout" src="{cutout_uri}" alt="">' if cutout_uri else ""

    rough_hook = ""
    if focal_xy and len(focal_xy) >= 2:
        fx = int(w * float(focal_xy[0]))
        fy = int(h * float(focal_xy[1]))
        rough_hook = f"""
        if (window.rough) {{
          const svg = document.getElementById('roughLayer');
          const rc = rough.svg(svg);
          svg.appendChild(rc.circle({fx}, {fy}, 152, {{ stroke: '#FFD43B', strokeWidth: 4.5, roughness: 1.5 }}));
          svg.appendChild(rc.path('M 540 430 Q {int((540+fx)/2)} {max(140, fy-120)} {fx-86} {fy-12}', {{ stroke: '#FFFFFF', strokeWidth: 4.5, roughness: 1.3 }}));
        }}
        """

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Lighter, tighter scrim than legacy so right 64% stays vivid */
.spotlight {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background:
    radial-gradient(circle at 68% 46%, rgba(255, 196, 56, 0.16) 0%, rgba(0, 0, 0, 0) 58%),
    linear-gradient(95deg, rgba(9, 11, 16, 0.86) 0%, rgba(9, 11, 16, 0.58) 32%, rgba(9, 11, 16, 0.12) 54%, rgba(9, 11, 16, 0.0) 74%);
}}
.cutout {{
  position: absolute;
  right: 16px;
  bottom: 0;
  height: 94%;
  width: auto;
  z-index: 4;
  object-fit: contain;
  filter: drop-shadow(-12px 14px 26px rgba(0,0,0,0.78)) drop-shadow(0 0 22px rgba(255,212,59,0.22));
}}
.type-col {{
  position: absolute;
  left: 54px;
  top: 0;
  bottom: 0;
  width: 640px;
  z-index: 5;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: 18px;
}}
.kicker {{
  font-family: 'IBMPlexMono', 'BeVietnamPro', sans-serif;
  font-weight: 700;
  font-size: 30px;
  letter-spacing: 0.08em;
  color: #FAF8F5;
  border-left: 6px solid {accent_hex};
  padding-left: 16px;
  text-shadow: 0 4px 12px rgba(0,0,0,0.92);
  white-space: nowrap;
}}
#roughLayer {{
  position: absolute;
  inset: 0;
  z-index: 6;
  pointer-events: none;
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="spotlight"></div>
    {cutout_block}
    <div class="type-col">
      {kicker_block}
      {metric_block}
      {headline_block}
    </div>
    <svg id="roughLayer" width="{w}" height="{h}" viewBox="0 0 {w} {h}"></svg>
    <div class="vignette"></div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script(rough_js, rough_hook)}
</body></html>"""


def _render_editorial_dossier_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    kicker: str,
    metric: str,
    headline: str,
    focal_xy: list[float] | None,
    font_css: str,
    grain_uri: str,
    rough_js: str,
) -> str:
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    hl_size = 64 if len(hl_lines) == 1 else 54
    m_size = 94 if len(metric) <= 10 else 78

    has_focal = bool(focal_xy and len(focal_xy) >= 2)
    fx = int(w * float(focal_xy[0])) if has_focal else int(w * 0.78)
    fy = int(h * float(focal_xy[1])) if has_focal else int(h * 0.52)
    rad = 74

    arrow_js = f"""
      svg.appendChild(rc.circle({fx}, {fy}, {rad * 2}, {{ stroke: '#B83B2A', strokeWidth: 5.0, roughness: 1.45 }}));
      const sEl = document.getElementById('dossierStamp');
      const mRect = uEl ? uEl.getBoundingClientRect() : null;
      const sx = sEl ? Math.round(sEl.getBoundingClientRect().right + 14) : 560;
      const sy = sEl ? Math.round(sEl.getBoundingClientRect().top + sEl.getBoundingClientRect().height * 0.48) : 450;
      const ex = Math.max(sx + 80, {fx - rad - 10});
      const ey = {fy - 8};
      const safeRight = mRect ? Math.round(mRect.right + 34) : sx + 60;
      const safeBottom = mRect ? Math.round(mRect.bottom + 24) : 110;
      const mx = Math.max(Math.round((sx + ex) / 2), Math.min(ex - 24, safeRight));
      const my = (sx < safeRight && ey < safeBottom)
        ? Math.max(safeBottom, Math.round(sy * 0.72 + ey * 0.28))
        : Math.max(110, Math.min(sy, ey) - 55);
      svg.appendChild(rc.path(`M ${{sx}} ${{sy}} Q ${{mx}} ${{my}} ${{ex}} ${{ey}}`, {{ stroke: '#FFFFFF', strokeWidth: 8.5, roughness: 1.1 }}));
      svg.appendChild(rc.path(`M ${{sx}} ${{sy}} Q ${{mx}} ${{my}} ${{ex}} ${{ey}}`, {{ stroke: '#B83B2A', strokeWidth: 4.5, roughness: 1.1 }}));
      svg.appendChild(rc.polygon([[ex + 4, ey + 2], [ex - 20, ey - 14], [ex - 16, ey + 14]], {{ fill: '#B83B2A', fillStyle: 'solid', stroke: '#FFFFFF', strokeWidth: 2 }}));
    """ if has_focal else ""

    rough_hook = f"""
    if (window.rough) {{
      const svg = document.getElementById('roughLayer');
      const rc = rough.svg(svg);
      const uEl = document.getElementById('dossierMetric');
      if (uEl) {{
        const r = uEl.getBoundingClientRect();
        svg.appendChild(rc.line(r.left, r.bottom + 4, r.right, r.bottom + 2, {{ stroke: '#D4952A', strokeWidth: 5.5, roughness: 1.5 }}));
      }}
      {arrow_js}
    }}
    """

    kicker_html = f'<div class="dossier-kicker">{_esc(kicker)}</div>' if kicker else ""
    metric_html = (
        f'<div id="dossierMetric" class="dossier-metric" data-autofit="1" data-max-width="515" data-min-size="44" style="font-size:{m_size}px;">{_esc(metric)}</div>'
        if metric
        else ""
    )
    hl_block = (
        f'<div id="dossierStamp" class="dossier-stamp"><div class="dossier-stamp-txt" data-autofit="1" data-max-width="480" data-min-size="36" style="font-size:{hl_size}px;">{hl_html}</div></div>'
        if hl_lines
        else ""
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
body, .canvas {{
  background: #F2EDE2;
}}
.paper-wash {{
  position: absolute;
  inset: 0;
  z-index: 1;
  background: radial-gradient(circle at 26% 50%, rgba(255, 255, 255, 0.58) 0%, rgba(242, 237, 226, 0) 68%);
  box-shadow: inset 0 0 110px rgba(30, 24, 16, 0.14);
}}
.top-rule {{
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 10px;
  background: #162133;
  z-index: 12;
}}
.photo-card {{
  position: absolute;
  right: 40px;
  top: 62px;
  width: 642px;
  height: 592px;
  background: #FFFFFF;
  padding: 14px;
  transform: rotate(2.1deg);
  box-shadow: 0 26px 48px rgba(15, 20, 30, 0.34), 0 6px 14px rgba(15, 20, 30, 0.22);
  z-index: 3;
}}
.photo-card img {{
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  display: block;
}}
.tape {{
  position: absolute;
  top: -16px;
  left: 50%;
  width: 128px;
  height: 34px;
  transform: translateX(-50%) rotate(-3deg);
  background: rgba(212, 175, 95, 0.65);
  box-shadow: 0 2px 6px rgba(0,0,0,0.16);
}}
.type-col {{
  position: absolute;
  left: 48px;
  top: 0;
  bottom: 0;
  width: 530px;
  z-index: 8;
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: flex-start;
  gap: 22px;
}}
.dossier-kicker {{
  font-family: 'IBMPlexMono', 'BeVietnamPro', sans-serif;
  font-weight: 700;
  font-size: 24px;
  letter-spacing: 0.08em;
  background: #162133;
  color: #FAF8F5;
  padding: 8px 16px;
  border-radius: 3px;
  box-shadow: 4px 4px 0 #D4952A;
}}
.dossier-metric {{
  color: #132034;
  font-weight: 900;
  line-height: 1.20;
  letter-spacing: -0.02em;
  white-space: nowrap;
  padding: 0.08em 0.04em;
}}
.dossier-stamp {{
  display: inline-block;
  background: #162133;
  border: 3.5px solid #0B111C;
  border-left: 11px solid #D4952A;
  padding: 14px 26px 16px 24px;
  transform: rotate(-1.2deg);
  transform-origin: left center;
  box-shadow: 7px 8px 0 rgba(22, 33, 51, 0.30);
}}
.dossier-stamp-txt {{
  color: #FFFFFF;
  font-weight: 900;
  line-height: 1.20;
  white-space: nowrap;
  padding: 0.06em 0.04em;
}}
#roughLayer {{
  position: absolute;
  inset: 0;
  z-index: 9;
  pointer-events: none;
}}
.grain-overlay {{ opacity: 0.035; }}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <div class="paper-wash"></div>
    <div class="top-rule"></div>
    <div class="photo-card">
      <div class="tape"></div>
      <img src="{bg_uri}" alt="">
    </div>
    <div class="type-col">
      {kicker_html}
      {metric_html}
      {hl_block}
    </div>
    <svg id="roughLayer" width="{w}" height="{h}" viewBox="0 0 {w} {h}"></svg>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script(rough_js, rough_hook)}
</body></html>"""


def _render_visual_metaphor_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    kicker: str,
    metric: str,
    headline: str,
    force_kicker: bool,
    font_css: str,
    grain_uri: str,
) -> str:
    """
    Redesigned Visual Metaphor (MagnatesMedia / Kurzgesagt concept-first):
    88% unobstructed surreal/macro image + ZERO red stamp box — pure monumental 3D floating type!
    """
    hl_lines = _split_headline_lines(headline, max_lines=1)
    hl_txt = hl_lines[0] if hl_lines else ""
    m_size = 114 if len(metric) <= 9 else 92
    hl_size = 82

    k_block = f'<div class="vm-kicker">{_esc(kicker)}</div>' if (force_kicker and kicker) else ""
    m_block = (
        f'<div class="outlined-hero vm-metric" data-autofit="1" data-max-width="640" data-min-size="52" style="font-size:{m_size}px;">{_esc(metric)}</div>'
        if metric
        else ""
    )
    h_block = (
        f'<div class="outlined-hero vm-head" data-autofit="1" data-max-width="680" data-min-size="42" style="font-size:{hl_size}px;">{_esc(hl_txt)}</div>'
        if hl_txt
        else ""
    )

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
.corner-pocket {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background: radial-gradient(ellipse at 24% 80%, rgba(6, 8, 14, 0.78) 0%, rgba(6, 8, 14, 0.32) 38%, rgba(6, 8, 14, 0.0) 68%);
}}
.type-col {{
  position: absolute;
  left: 52px;
  bottom: 48px;
  width: 700px;
  z-index: 5;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 6px;
}}
.vm-kicker {{
  font-family: 'IBMPlexMono', 'BeVietnamPro', sans-serif;
  font-size: 25px;
  font-weight: 700;
  color: #FFD43B;
  letter-spacing: 0.10em;
  text-shadow: 0 4px 12px rgba(0,0,0,0.95);
}}
.vm-metric {{
  color: #FFD43B;
  -webkit-text-stroke: 14px #07090E;
}}
.vm-head {{
  color: #FFFFFF;
  -webkit-text-stroke: 14px #07090E;
}}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="corner-pocket"></div>
    <div class="type-col">
      {k_block}
      {m_block}
      {h_block}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


def _render_split_versus_html(
    *,
    w: int,
    h: int,
    left_uri: str,
    right_uri: str,
    photo_filter: str,
    left_label: str,
    left_metric: str,
    right_label: str,
    right_metric: str,
    font_css: str,
    grain_uri: str,
) -> str:
    r_lines = _split_headline_lines(right_metric, max_lines=2)
    r_html = "<br>".join(_esc(ln) for ln in r_lines)
    r_size = 80 if len(r_lines) == 1 else 62

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.half-left {{
  position: absolute;
  inset: 0;
  clip-path: polygon(0 0, 53.5% 0, 46.5% 100%, 0 100%);
  z-index: 1;
}}
.half-left img {{
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: grayscale(68%) contrast(1.22) brightness(0.96);
}}
.half-right {{
  position: absolute;
  inset: 0;
  clip-path: polygon(53.5% 0, 100% 0, 100% 100%, 46.5% 100%);
  z-index: 1;
}}
.half-right img {{
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
}}
.scrim-top-bot {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background: linear-gradient(180deg, rgba(10,12,16,0.72) 0%, rgba(10,12,16,0.08) 44%, rgba(10,12,16,0.48) 100%);
}}
.slash-svg {{
  position: absolute;
  inset: 0;
  z-index: 6;
  pointer-events: none;
}}
.col-left {{
  position: absolute;
  left: 44px;
  top: 46px;
  width: 530px;
  z-index: 7;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 16px;
}}
.col-right {{
  position: absolute;
  right: 44px;
  top: 46px;
  width: 530px;
  z-index: 7;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 16px;
}}
.pill-left {{
  background: #F1F5F9;
  color: #0F172A;
  font-weight: 900;
  font-size: 26px;
  padding: 8px 18px;
  border-radius: 4px;
  box-shadow: 0 6px 14px rgba(0,0,0,0.45);
}}
.pill-right {{
  background: #FFD43B;
  color: #0F172A;
  font-weight: 900;
  font-size: 26px;
  padding: 8px 18px;
  border-radius: 4px;
  box-shadow: 0 6px 14px rgba(0,0,0,0.45);
}}
.left-val {{
  color: #FFFFFF;
  font-weight: 900;
  font-size: 90px;
  line-height: 1.20;
  paint-order: stroke fill;
  -webkit-text-stroke: 11px #0A0E14;
  text-shadow: 0 10px 24px rgba(0,0,0,0.88);
  white-space: nowrap;
  padding: 0.12em 0.08em;
  margin: -0.10em -0.08em;
}}
.vs-badge {{
  position: absolute;
  left: 50%;
  top: 52%;
  transform: translate(-50%, -50%);
  width: 82px;
  height: 82px;
  border-radius: 50%;
  background: linear-gradient(135deg, #E11D2E 0%, #9E0E17 100%);
  border: 5px solid #FFFFFF;
  box-shadow: 0 12px 28px rgba(0,0,0,0.72);
  z-index: 9;
  display: flex;
  align-items: center;
  justify-content: center;
}}
</style></head>
<body>
  <div class="canvas">
    <div class="half-left"><img src="{left_uri}" alt=""></div>
    <div class="half-right"><img src="{right_uri}" alt=""></div>
    <div class="scrim-top-bot"></div>
    <svg class="slash-svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">
      <line x1="{int(w*0.535)}" y1="0" x2="{int(w*0.465)}" y2="{h}" stroke="#FFFFFF" stroke-width="8"/>
    </svg>
    <div class="vs-badge">
      <svg width="38" height="38" viewBox="0 0 24 24" fill="none">
        <path d="M4 12H19M19 12L13 6M19 12L13 18" stroke="#FFFFFF" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round"/>
      </svg>
    </div>
    <div class="col-left">
      <div class="pill-left">{_esc(left_label)}</div>
      <div class="left-val" data-autofit="1" data-max-width="520" data-min-size="48">{_esc(left_metric)}</div>
    </div>
    <div class="col-right">
      <div class="pill-right">{_esc(right_label)}</div>
      <div class="stamp-box"><div class="stamp-text" data-autofit="1" data-max-width="480" data-min-size="40" style="font-size:{r_size}px;">{r_html}</div></div>
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


def _render_magazine_poster_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    metric: str,
    headline: str,
    font_css: str,
    grain_uri: str,
) -> str:
    hero_txt = metric or headline
    bar_txt = headline if metric else ""
    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
.top-veil {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background: linear-gradient(180deg, rgba(248,250,252,0.90) 0%, rgba(248,250,252,0.46) 36%, rgba(248,250,252,0.0) 64%);
}}
.stack {{
  position: absolute;
  top: 38px;
  left: 60px;
  right: 60px;
  z-index: 5;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
}}
.hero {{
  color: #C81228;
  font-weight: 900;
  font-size: 128px;
  line-height: 1.18;
  text-shadow: 0 4px 0 rgba(255,255,255,0.94), 0 12px 28px rgba(0,0,0,0.22);
  white-space: nowrap;
  padding: 0.10em 0.06em;
  margin: -0.08em -0.06em;
}}
.ribbon {{
  background: #162133;
  color: #FFFFFF;
  font-weight: 900;
  font-size: 60px;
  line-height: 1.20;
  padding: 14px 36px;
  transform: rotate(-1deg);
  box-shadow: 0 14px 30px rgba(0,0,0,0.34), 6px 6px 0 #C81228;
  white-space: nowrap;
}}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="top-veil"></div>
    <div class="stack">
      <div class="hero" data-autofit="1" data-max-width="1120" data-min-size="64">{_esc(hero_txt)}</div>
      {f'<div class="ribbon" data-autofit="1" data-max-width="1060" data-min-size="38">{_esc(bar_txt)}</div>' if bar_txt else ''}
    </div>
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


def _render_short_vertical_html(
    *,
    w: int,
    h: int,
    bg_uri: str,
    photo_filter: str,
    kicker: str,
    metric: str,
    headline: str,
    accent_hex: str,
    secondary_hex: str,
    market: str,
    style_variant: str,
    font_css: str,
    grain_uri: str,
) -> str:
    """
    Broadcast-grade Market-Localized Vertical 9:16 Studio Cover (`1080x1920`, supersampled 1.5x):
      - Keeps upper 50% (`0..940px`) and bottom 24% (`1460..1920px`) vivid & open (zero muddy full-frame scrim!).
      - Places hero typography strictly inside the Shorts Shelf & Player Safe Band (`y ~ 860..1420px`, `x = 60..1020px`).
      - Adapts visual DNA per market:
          * `ja` (`ja_jouhou_bold`): 0deg Heavy Gothic gold double-stroke metric + upright Japanese 二重枠 crimson box.
          * `pl` (`pl_yellow_bar`): Signal-Yellow `#FFE600` border + dark/neon price chip + `#FFE600` black-ink banner.
          * `vi` / default (`vi_vivid_impact`): 2-tone monumental 3D double-outlined stack + signal-yellow paradox pill.
    """
    hl_lines = _split_headline_lines(headline, max_lines=2)
    hl_html = "<br>".join(_esc(ln) for ln in hl_lines)
    mkt = (market or "").strip().lower()
    sv = (style_variant or "").strip().lower()

    is_ja_style = mkt == "ja" or sv == "ja_jouhou_bold" or _has_cjk(metric + headline)
    is_pl_bar = (mkt == "pl" and sv not in ("cosmic_awe_top", "visual_metaphor")) or sv == "pl_yellow_bar"
    rule_block = ""

    if is_ja_style:
        m_size = 96 if len(metric) <= 7 else 82
        hl_size = 64 if len(hl_lines) == 1 else 56
        k_clean = kicker.strip("【】[] ")
        kicker_block = (
            f'<div class="ja-v-tag" data-autofit="1" data-max-width="620" data-min-size="24">■ {_esc(k_clean)}</div>'
            if k_clean
            else ""
        )
        metric_block = (
            f'<div class="gold-metric-wrap"><div id="vBack" class="gold-metric-back ja-font" style="font-size:{m_size}px;">{_esc(metric)}</div>'
            f'<div class="gold-metric-front ja-font" data-autofit="1" data-max-width="640" data-min-size="48" data-sync-target="vBack" style="font-size:{m_size}px;">{_esc(metric)}</div></div>'
            if metric
            else ""
        )
        headline_block = (
            f'<div class="ja-v-double-box"><div class="ja-v-double-inner ja-font" data-autofit="1" data-max-width="600" data-min-size="40" style="font-size:{hl_size}px;">{hl_html}</div></div>'
            if hl_lines
            else ""
        )
        top_bar = '<div class="ja-v-top-bar"></div>'
        frame_border = ""
    elif is_pl_bar:
        m_size = 126 if len(metric) <= 9 else 102
        hl_size = 82 if len(hl_lines) == 1 else 68
        m_color = "#FF4D4F" if (metric.startswith("-") or "STRAT" in headline.upper()) else "#FFE600"
        kicker_block = f'<div class="pl-v-pill">{_esc(kicker)}</div>' if kicker else ""
        metric_block = (
            f'<div class="pl-v-chip"><span class="pl-v-chip-txt" data-autofit="1" data-max-width="860" data-min-size="56" style="font-size:{m_size}px;color:{m_color};">{_esc(metric)}</span></div>'
            if metric
            else ""
        )
        headline_block = (
            f'<div class="pl-v-yellow-bar"><div class="pl-v-yellow-txt" data-autofit="1" data-max-width="880" data-min-size="44" style="font-size:{hl_size}px;">{hl_html}</div></div>'
            if hl_lines
            else ""
        )
        top_bar = ""
        rule_block = ""
        frame_border = '<div class="pl-v-frame"></div>'
    else:
        met_color = (accent_hex or "#F5C542").strip()
        sec_clean = (secondary_hex or "").strip()
        hl_color = "#F4F6F8" if (not sec_clean or sec_clean.upper() == "#22C55E") else sec_clean
        m_size = 168 if len(metric) <= 7 else (142 if len(metric) <= 10 else 116)
        hl_size = 92 if len(hl_lines) == 1 else 78
        kicker_block = (
            f'<div class="vi-v-kicker" data-autofit="1" data-max-width="880" data-min-size="18">{_esc(kicker)}</div>'
            if kicker
            else ""
        )
        metric_block = (
            f'<div class="vi-v-metric" data-autofit="1" data-max-width="920" data-min-size="64" style="font-size:{m_size}px;color:{met_color};">{_esc(metric)}</div>'
            if metric
            else ""
        )
        rule_block = f'<div class="vi-v-rule" style="background:{met_color};"></div>' if (metric and hl_lines) else ""
        headline_block = (
            f'<div class="vi-v-head" data-autofit="1" data-max-width="920" data-min-size="48" style="font-size:{hl_size}px;color:{hl_color};">{hl_html}</div>'
            if hl_lines
            else ""
        )
        top_bar = f'<div style="position:absolute;top:0;left:0;right:0;height:6px;background:{met_color};z-index:12;"></div>'
        frame_border = ""

    return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><style>
{_common_base_css(font_css, grain_uri, w, h)}
.ja-font {{
  font-family: 'Yu Gothic UI', 'Yu Gothic', 'Meiryo', 'BeVietnamPro', sans-serif;
  font-weight: 900;
  letter-spacing: 0.01em;
}}
.bg-photo {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
  filter: {photo_filter};
  z-index: 1;
}}
/* Localized mid-band optical cushion ONLY — keeps top 50% and bottom 22% bright, sharp & vivid! */
.scrim {{
  position: absolute;
  inset: 0;
  z-index: 2;
  background:
    radial-gradient(ellipse 92% 24% at 50% 60%, rgba(7, 10, 18, 0.76) 0%, rgba(7, 10, 18, 0.34) 64%, rgba(7, 10, 18, 0.0) 100%),
    linear-gradient(180deg, rgba(7, 10, 18, 0.10) 0%, rgba(7, 10, 18, 0.0) 38%, rgba(7, 10, 18, 0.38) 62%, rgba(7, 10, 18, 0.18) 84%, rgba(7, 10, 18, 0.42) 100%);
}}
.safe-band {{
  position: absolute;
  left: {'64px' if is_ja_style else '52px'};
  right: {'168px' if is_ja_style else '76px'};
  top: {'44%' if is_ja_style else '56%'};
  transform: translateY(-50%);
  z-index: 6;
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  gap: 16px;
}}
.ja-v-top-bar {{
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 8px;
  background: linear-gradient(90deg, #1E3A5F 0%, #F0BD4F 50%, #38BDF8 100%);
  z-index: 12;
}}
.ja-v-tag {{
  background: rgba(12, 18, 32, 0.92);
  color: #FFD43B;
  border: 3px solid #FFD43B;
  border-radius: 4px;
  padding: 8px 22px;
  font-family: 'Yu Gothic UI', 'Meiryo', sans-serif;
  font-weight: 900;
  font-size: 32px;
  letter-spacing: 0.05em;
  box-shadow: 0 8px 20px rgba(0,0,0,0.68);
  white-space: nowrap;
}}
.ja-v-double-box {{
  display: inline-block;
  background: linear-gradient(180deg, #101B2E 0%, #09101D 100%);
  border: 4.5px solid #F8FAFC;
  border-left: 11px solid #F0BD4F;
  outline: 4.5px solid #05080F;
  border-radius: 3px;
  padding: 14px 28px 16px 24px;
  box-shadow: 0 16px 32px rgba(0,0,0,0.82), 8px 8px 0 #05080F;
}}
.ja-v-double-inner {{
  color: #FFFFFF;
  line-height: 1.18;
  text-shadow: 0 3px 0 #04070D, 0 6px 12px rgba(0,0,0,0.55);
  white-space: nowrap;
}}
.pl-v-frame {{
  position: absolute;
  inset: 0;
  border: 10px solid #FFE600;
  z-index: 14;
  pointer-events: none;
}}
.pl-v-pill {{
  background: #DC2626;
  color: #FFFFFF;
  font-weight: 900;
  font-size: 28px;
  letter-spacing: 0.06em;
  padding: 8px 22px;
  border-radius: 5px;
  border: 3px solid #FFFFFF;
  box-shadow: 0 8px 20px rgba(0,0,0,0.62);
  white-space: nowrap;
}}
.pl-v-chip {{
  display: inline-block;
  background: rgba(10, 14, 24, 0.95);
  border: 4.5px solid #FFFFFF;
  border-radius: 10px;
  padding: 12px 28px 14px 28px;
  box-shadow: 0 14px 30px rgba(0,0,0,0.78);
}}
.pl-v-chip-txt {{
  font-weight: 900;
  line-height: 1.16;
  letter-spacing: -0.02em;
  white-space: nowrap;
  display: inline-block;
}}
.pl-v-yellow-bar {{
  display: inline-block;
  background: #FFE600;
  border: 5px solid #090B0E;
  padding: 14px 30px 16px 30px;
  box-shadow: 8px 9px 0 #090B0E, 0 16px 32px rgba(0,0,0,0.68);
}}
.pl-v-yellow-txt {{
  color: #090B0E;
  font-weight: 900;
  line-height: 1.16;
  letter-spacing: -0.015em;
  white-space: nowrap;
}}
.vi-v-kicker {{
  font-family: 'InterTight', 'BeVietnamPro', sans-serif;
  font-weight: 700;
  font-size: 24px;
  letter-spacing: 0.16em;
  color: #E2E8F0;
  background: rgba(8, 11, 16, 0.62);
  border-left: 5px solid {accent_hex};
  padding: 8px 18px 8px 14px;
  border-radius: 2px;
  white-space: nowrap;
}}
.vi-v-metric {{
  font-family: 'BarlowCondensed', 'InterTight', sans-serif;
  font-weight: 800;
  line-height: 0.94;
  letter-spacing: -0.02em;
  font-variant-numeric: tabular-nums;
  text-shadow: 0 8px 28px rgba(0,0,0,0.82), 0 2px 6px rgba(0,0,0,0.62);
  white-space: nowrap;
}}
.vi-v-rule {{
  width: 72px;
  height: 4px;
  border-radius: 1px;
}}
.vi-v-head {{
  font-family: 'BarlowCondensed', 'InterTight', sans-serif;
  font-weight: 800;
  line-height: 1.18;
  letter-spacing: 0.01em;
  text-shadow: 0 6px 24px rgba(0,0,0,0.86), 0 2px 6px rgba(0,0,0,0.65);
  padding-top: 0.04em;
  white-space: nowrap;
}}
.vignette {{ display: none; }}
</style></head>
<body>
  <div class="canvas">
    <img class="bg-photo" src="{bg_uri}" alt="">
    <div class="scrim"></div>
    {top_bar}
    <div class="safe-band">
      {kicker_block}
      {metric_block}
      {rule_block}
      {headline_block}
    </div>
    {frame_border}
    <div class="grain-overlay"></div>
  </div>
  {_autofit_script()}
</body></html>"""


def _compose_html_for_spec(
    *,
    spec: dict[str, Any],
    plan: dict[str, Any],
    run_dir: Path,
    episode_root: Path,
    default_bg: Image.Image,
    is_long: bool,
    dna: dict[str, Any] | None = None,
) -> tuple[str, int, int, float]:
    channel_id = str(plan.get("channel_id") or (dna or {}).get("channel_id") or "goc_nhin_vu").strip()
    ch_profile = CHANNEL_STUDIO_PROFILES.get(channel_id, {})

    raw_tmpl = str(spec.get("template") or "").strip().lower()
    if not raw_tmpl:
        template = resolve_channel_default_template(channel_id, dna) if is_long else "short_vertical"
    elif raw_tmpl == "paradox_impact":
        template = resolve_channel_default_template(channel_id, dna) if is_long else "short_vertical"
    elif raw_tmpl == "before_after_split":
        template = "split_versus"
    elif raw_tmpl == "magazine_clean":
        template = "magazine_poster"
    else:
        template = raw_tmpl

    w, h = (1280, 720) if is_long else (1080, 1920)
    scale_factor = 1.5

    font_css = _build_font_css()
    grain_uri = _get_grain_uri()
    rough_js = _get_rough_js()

    kicker = str(spec.get("kicker") or "").strip().upper()
    metric = str(spec.get("highlight_metric") or "").strip()
    headline = str(spec.get("headline") or "").strip()
    if not _has_cjk(headline):
        headline = headline.upper()
    accent_hex = str(spec.get("accent_color") or ch_profile.get("accent_color") or "#FFD43B").strip()
    secondary_hex = str(spec.get("secondary_color") or ch_profile.get("secondary_color") or "#22C55E").strip()
    focal_xy = spec.get("focal_xy")
    trend_arrow = str(spec.get("trend_arrow") or "").strip().lower()

    bg_source_obj: Path | str | Image.Image = (
        spec["bg_image_path"] if (spec.get("bg_image_path") or "").strip() else default_bg
    )
    active_pil = _load_validated_pil(bg_source_obj, run_dir, episode_root)
    if bool(spec.get("auto_upscale_bg", True)) and (active_pil.width < w or active_pil.height < h):
        try:
            from image_studio_tools import upscale_pil_image

            active_pil, _ = upscale_pil_image(
                active_pil,
                cache_dir=run_dir / "_thumb_cache",
                min_width=w,
                min_height=h,
                max_dim=2400 if not is_long else 1920,
            )
        except Exception:
            pass
    if not is_long:
        active_pil = _prepare_vertical_bg_pil(active_pil, target_w=w, target_h=h)
    if template in ("ja_jouhou_bold", "ja_roudoku_senior"):
        photo_filter = _compute_adaptive_photo_filter(
            active_pil,
            base_sat=1.24 if template == "ja_roudoku_senior" else 1.26,
            target_luma=138.0 if template == "ja_roudoku_senior" else 130.0,
            is_long=is_long,
            min_brightness=1.12 if template == "ja_roudoku_senior" else 1.15,
            min_contrast=1.14 if template == "ja_roudoku_senior" else 1.18,
        )
    else:
        photo_filter = _compute_adaptive_photo_filter(active_pil, is_long=is_long)
    bg_uri = _pil_to_data_uri(active_pil, preserve_alpha=False, max_dim=2400 if not is_long else 1920)

    cutout_uri = ""
    if (spec.get("cutout_image_path") or "").strip():
        cutout_uri = _image_to_data_uri(
            spec["cutout_image_path"],
            run_dir,
            episode_root,
            preserve_alpha=True,
            max_dim=1400,
        )
    elif (spec.get("cutout_source_path") or "").strip():
        from project_isolation import check_media_path_in_episode

        raw_cs = str(spec["cutout_source_path"]).strip()
        src_p = Path(raw_cs)
        if not src_p.is_absolute():
            src_p = (run_dir / src_p).resolve()
        else:
            src_p = src_p.resolve()
        ok_cs, reason_cs = check_media_path_in_episode(src_p, episode_root, allow_shared_assets=True)
        if not ok_cs:
            raise RuntimeError(f"[playwright_thumbnail] BLOCKED cross-project cutout_source: {reason_cs}")
        if not src_p.exists() or src_p.stat().st_size <= 512:
            raise FileNotFoundError(f"Thumbnail cutout_source_path not found or empty: {src_p}")
        try:
            from image_studio_tools import DEFAULT_CUTOUT_MODEL, cutout_subject

            cutout_model = str(spec.get("cutout_model") or "").strip() or DEFAULT_CUTOUT_MODEL
            cut_res = cutout_subject(src_p, model=cutout_model, cache_dir=run_dir / "_thumb_cache")
            if cut_res.get("valid_cutout"):
                cutout_uri = _image_to_data_uri(
                    cut_res["path"],
                    run_dir,
                    episode_root,
                    preserve_alpha=True,
                    max_dim=1400,
                )
        except Exception:
            cutout_uri = ""
    elif bool(spec.get("auto_cutout", False)):
        try:
            import hashlib
            from image_studio_tools import DEFAULT_CUTOUT_MODEL, cutout_subject

            cdir = run_dir / "_thumb_cache"
            cdir.mkdir(parents=True, exist_ok=True)
            bg_hash = hashlib.sha256(active_pil.tobytes() + f"|{active_pil.size}".encode("utf-8")).hexdigest()[:16]
            tmp_bg_png = cdir / f"auto_cutout_src_{bg_hash}.png"
            if not tmp_bg_png.is_file():
                active_pil.convert("RGB").save(tmp_bg_png, format="PNG")
            cutout_model = str(spec.get("cutout_model") or "").strip() or DEFAULT_CUTOUT_MODEL
            cut_res = cutout_subject(tmp_bg_png, model=cutout_model, cache_dir=cdir, upscale_first_if_small=False)
            fg_ratio = float(cut_res.get("fg_ratio") or 0.0)
            if cut_res.get("valid_cutout") and 0.06 <= fg_ratio <= 0.75:
                cutout_uri = _image_to_data_uri(
                    cut_res["path"],
                    run_dir,
                    episode_root,
                    preserve_alpha=True,
                    max_dim=1400,
                )
        except Exception:
            cutout_uri = ""

    if not is_long:
        market = str(
            ch_profile.get("market")
            or (dna or {}).get("target_market")
            or plan.get("target_market")
            or plan.get("language")
            or "vi"
        ).strip().lower()
        style_variant = template if template != "short_vertical" else resolve_channel_default_template(channel_id, dna)
        html_doc = _render_short_vertical_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            secondary_hex=secondary_hex,
            market=market,
            style_variant=style_variant,
            font_css=font_css,
            grain_uri=grain_uri,
        )
        return html_doc, w, h, scale_factor

    if template == "vi_vivid_impact":
        html_doc = _render_vi_vivid_impact_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            secondary_hex=secondary_hex,
            focal_xy=focal_xy,
            trend_arrow=trend_arrow,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "ja_jouhou_bold":
        html_doc = _render_ja_jouhou_bold_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
            right_overlay=spec.get("right_overlay"),
        )
    elif template == "ja_roudoku_senior":
        html_doc = _render_ja_roudoku_senior_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "pl_yellow_bar":
        html_doc = _render_pl_yellow_bar_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "pl_sticky_map":
        html_doc = _render_pl_sticky_map_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            kicker=kicker,
            metric=metric,
            headline=headline,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "cosmic_awe_top":
        html_doc = _render_cosmic_awe_top_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "black_strip_callout":
        html_doc = _render_black_strip_callout_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "editorial_dossier":
        html_doc = _render_editorial_dossier_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            kicker=kicker,
            metric=metric,
            headline=headline,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
            rough_js=rough_js,
        )
    elif template == "visual_metaphor":
        html_doc = _render_visual_metaphor_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            kicker=kicker,
            metric=metric,
            headline=headline,
            force_kicker=bool(spec.get("force_kicker", False)),
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "split_versus":
        left_raw = (spec.get("bg_left_image") or "").strip()
        right_raw = (spec.get("bg_right_image") or "").strip()
        left_uri = _image_to_data_uri(left_raw, run_dir, episode_root, max_dim=1920) if left_raw else bg_uri
        right_uri = _image_to_data_uri(right_raw, run_dir, episode_root, max_dim=1920) if right_raw else bg_uri
        market = str(ch_profile.get("market") or "").lower()
        default_before = {"ja": "過去", "pl": "WCZEŚNIEJ", "de": "FRÜHER"}.get(market, "TRƯỚC ĐÂY")
        default_after = {"ja": "現在", "pl": "TERAZ", "de": "HEUTE"}.get(market, "HIỆN NAY")
        left_label = str(spec.get("left_label") or kicker or default_before).strip().upper()
        if "→" in metric:
            p0, p1 = [p.strip() for p in metric.split("→", 1)]
        else:
            p0, p1 = metric, headline
        left_metric = str(spec.get("left_metric") or p0 or "").strip().upper()
        right_label = str(spec.get("right_label") or default_after).strip().upper()
        right_metric = str(spec.get("right_metric") or p1 or headline).strip().upper()
        html_doc = _render_split_versus_html(
            w=w,
            h=h,
            left_uri=left_uri,
            right_uri=right_uri,
            photo_filter=photo_filter,
            left_label=left_label,
            left_metric=left_metric,
            right_label=right_label,
            right_metric=right_metric,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    elif template == "magazine_poster":
        html_doc = _render_magazine_poster_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            metric=metric,
            headline=headline,
            font_css=font_css,
            grain_uri=grain_uri,
        )
    else:
        html_doc = _render_cinematic_drama_html(
            w=w,
            h=h,
            bg_uri=bg_uri,
            photo_filter=photo_filter,
            cutout_uri=cutout_uri,
            kicker=kicker,
            metric=metric,
            headline=headline,
            accent_hex=accent_hex,
            focal_xy=focal_xy,
            font_css=font_css,
            grain_uri=grain_uri,
            rough_js=rough_js,
        )
    return html_doc, w, h, scale_factor


def _screenshot_html_to_rgb(page: Any, html_doc: str, w: int, h: int) -> Image.Image:
    page.set_content(html_doc, wait_until="domcontentloaded")
    page.evaluate("async () => { await document.fonts.ready; if (window.__autoFitAll) window.__autoFitAll(); }")
    png_bytes = page.screenshot(type="png")
    with Image.open(io.BytesIO(png_bytes)) as im:
        rgb = im.convert("RGB")
        if rgb.size != (w, h):
            rgb = rgb.resize((w, h), Image.Resampling.LANCZOS)
        return rgb


def _run_sync_playwright_isolated(fn: Any) -> Any:
    """
    Execute a sync_playwright callable on a clean worker thread so callers running
    inside an active asyncio event loop (e.g., video_builder) never hit
    'Playwright Sync API inside the asyncio loop'.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="pw_thumb") as pool:
        return pool.submit(fn).result()


def render_playwright_thumbnail(
    *,
    plan: dict[str, Any],
    run_dir: Path,
    out_path: Path,
    bg_raw: Image.Image,
    bg_source_desc: str,
    thumb_cfg: dict[str, Any],
    kicker: str,
    highlight_metric: str,
    headline: str,
    template: str = "",
    is_long: bool = True,
    dna: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render a single market-localized studio thumbnail via Playwright Chromium and save JPEG < 2 MB."""
    from playwright.sync_api import sync_playwright
    from project_isolation import resolve_episode_root

    episode_root = resolve_episode_root(run_dir)
    channel_id = str(plan.get("channel_id") or (dna or {}).get("channel_id") or "goc_nhin_vu").strip()
    resolved_tmpl = (template or str(thumb_cfg.get("template") or "")).strip().lower()
    if not resolved_tmpl:
        resolved_tmpl = resolve_channel_default_template(channel_id, dna) if is_long else "short_vertical"

    spec = dict(thumb_cfg)
    spec.update(
        {
            "template": resolved_tmpl,
            "kicker": kicker,
            "highlight_metric": highlight_metric,
            "headline": headline,
        }
    )
    html_doc, w, h, scale_factor = _compose_html_for_spec(
        spec=spec,
        plan=plan,
        run_dir=run_dir,
        episode_root=episode_root,
        default_bg=bg_raw,
        is_long=is_long,
        dna=dna,
    )

    def _job() -> Image.Image:
        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                ctx = browser.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale_factor)
                page = ctx.new_page()
                rgb = _screenshot_html_to_rgb(page, html_doc, w, h)
                ctx.close()
                return rgb
            finally:
                browser.close()

    final_rgb = _run_sync_playwright_isolated(_job)

    size_bytes = _save_jpeg_under_limit(final_rgb, out_path)
    return {
        "thumbnail_path": str(out_path.resolve()),
        "width": w,
        "height": h,
        "video_format": (plan.get("video_format") or ("long_16x9" if is_long else "short_9x16")).strip().lower(),
        "template": resolved_tmpl,
        "engine": "playwright_studio",
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "bg_source": bg_source_desc,
        "kicker": kicker,
        "highlight_metric": highlight_metric,
        "headline": headline,
        "subline": "",
        "_pil_rgb": final_rgb,
    }


def _build_ab_comparison_board(
    variants_rendered: list[dict[str, Any]],
    plan: dict[str, Any],
    out_board_path: Path,
    theme: dict[str, Any],
) -> Path:
    """Build a 1600x960 YouTube Studio Test & Compare A/B/C comparison board."""
    from thumbnail_builder import _load_font, _paste_rounded_thumb, _truncate_two_lines

    W, H = 1600, 960
    canvas = Image.new("RGBA", (W, H), (14, 16, 20, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")

    titles = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    primary_title = titles[0] if titles else str(plan.get("project_name") or "YouTube Test & Compare")
    handle_lbl = str(theme.get("brand_label") or theme.get("handle") or "CHANNEL").replace("｜", " · ").strip()

    draw.text((48, 28), "YOUTUBE TEST & COMPARE — A/B/C THUMBNAIL STUDIO", font=_load_font("extrabold", 24), fill=(248, 250, 252, 250))
    draw.text(
        (48, 62),
        f"Title #1: {primary_title[:96]}",
        font=_load_font("extrabold", 17, prefer_cjk=_has_cjk(primary_title)),
        fill=(255, 212, 59, 240),
    )

    col_w = 480
    gap = 32
    start_x = 48

    for idx, var in enumerate(variants_rendered[:3]):
        cx = start_x + idx * (col_w + gap)
        rgb: Image.Image = var["_pil_rgb"]
        label = var["variant_label"]
        tmpl = var["template"]

        # Dark card container (Row 1: 460x259 YouTube Feed + Title)
        draw.rounded_rectangle((cx, 108, cx + col_w, 496), radius=14, fill=(18, 20, 24, 255), outline=(52, 58, 70, 255), width=2)
        draw.text((cx + 18, 122), f"VARIANT {label} · {tmpl}", font=_load_font("mono", 15), fill=(255, 212, 59, 250))
        _paste_rounded_thumb(canvas, rgb, (cx + 18, 150), (444, 250), radius=10)

        f_t = _load_font("extrabold", 17, prefer_cjk=_has_cjk(primary_title))
        t_lines = _truncate_two_lines(draw, primary_title, f_t, 440)
        ty = 412
        for ln in t_lines:
            draw.text((cx + 18, ty), ln, font=f_t, fill=(241, 245, 249, 255))
            ty += 24
        draw.text(
            (cx + 18, ty + 4),
            f"{handle_lbl} · {var['size_kb']} KB",
            font=_load_font("default", 13, prefer_cjk=_has_cjk(handle_lbl)),
            fill=(148, 163, 184, 230),
        )

        # Row 2: Light Mode 168x94 + 0.2s Gaussian Blur Squint Test
        draw.rounded_rectangle((cx, 520, cx + col_w, 910), radius=14, fill=(24, 27, 34, 255), outline=(52, 58, 70, 255), width=2)
        draw.rounded_rectangle((cx + 16, 536, cx + col_w - 16, 666), radius=10, fill=(255, 255, 255, 255))
        _paste_rounded_thumb(canvas, rgb, (cx + 28, 554), (168, 94), radius=6)
        t_light = _truncate_two_lines(draw, primary_title, _load_font("extrabold", 15, prefer_cjk=_has_cjk(primary_title)), 234)
        lty = 556
        for ln in t_light:
            draw.text((cx + 210, lty), ln, font=_load_font("extrabold", 15, prefer_cjk=_has_cjk(ln)), fill=(15, 15, 15, 255))
            lty += 21
        draw.text((cx + 210, lty + 6), "168px Light Mode", font=_load_font("mono", 12), fill=(100, 116, 139, 255))

        draw.text((cx + 18, 682), "0.2s SQUINT TEST (BLUR r=3.5)", font=_load_font("mono", 12), fill=(148, 163, 184, 230))
        blurred = rgb.resize((320, 180), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=3.5)).convert("RGBA")
        b_mask = Image.new("L", (320, 180), 0)
        ImageDraw.Draw(b_mask).rounded_rectangle((0, 0, 319, 179), radius=8, fill=255)
        canvas.paste(blurred, (cx + 18, 706), b_mask)

        sx = cx + 350
        draw.text((sx, 710), f"Kicker:\n{var['kicker'][:12] or '(none)'}", font=_load_font("mono", 12, prefer_cjk=_has_cjk(var["kicker"])), fill=(203, 213, 225, 240))
        draw.text((sx, 764), f"Metric:\n{var['highlight_metric'][:12] or '(none)'}", font=_load_font("mono", 12, prefer_cjk=_has_cjk(var["highlight_metric"])), fill=(255, 212, 59, 240))
        draw.text((sx, 818), f"Head:\n{var['headline'][:12]}", font=_load_font("mono", 12, prefer_cjk=_has_cjk(var["headline"])), fill=(248, 113, 113, 245))

    _save_jpeg_under_limit(canvas.convert("RGB"), out_board_path, max_bytes=1_800_000)
    return out_board_path


def build_ab_test_pack(
    plan: dict[str, Any],
    run_dir: Path,
    variants: list[dict[str, Any]] | None = None,
    out_dir: Path | None = None,
    dna: dict[str, Any] | None = None,
    ignore_plan_variants: bool = False,
) -> dict[str, Any]:
    """Render up to 3 genuinely distinct market-localized studio thumbnail variants (A/B/C) + comparison board."""
    from playwright.sync_api import sync_playwright
    from project_isolation import resolve_episode_root
    from thumbnail_builder import CHANNEL_THEMES, _derive_short_headline, _resolve_background_image

    episode_root = resolve_episode_root(run_dir)
    dest_dir = out_dir or run_dir
    dest_dir.mkdir(parents=True, exist_ok=True)

    channel_id = (plan.get("channel_id") or (dna or {}).get("channel_id") or "goc_nhin_vu").strip()
    theme = dict(CHANNEL_THEMES.get(channel_id, CHANNEL_THEMES["goc_nhin_vu"]))
    if dna and dna.get("channel_name"):
        theme["brand_label"] = str(dna["channel_name"]).upper()

    base_thumb = dict(plan.get("thumbnail") or {})
    default_bg, _ = _resolve_background_image(plan=plan, run_dir=run_dir, thumb_cfg=base_thumb)

    ab_t0, ab_t1, ab_t2 = resolve_channel_ab_templates(channel_id, dna)
    raw_variants = list(variants or ([] if ignore_plan_variants else (plan.get("thumbnail_variants") or [])))
    if not raw_variants:
        base_kicker = str(base_thumb.get("kicker") or "").strip().upper()
        base_metric = str(base_thumb.get("highlight_metric") or "").strip()
        base_head = str(base_thumb.get("headline") or _derive_short_headline(plan)).strip()
        if not _has_cjk(base_head):
            base_head = base_head.upper()
        raw_variants = [
            {
                "label": "A",
                "template": ab_t0,
                "kicker": base_kicker,
                "highlight_metric": base_metric,
                "headline": base_head,
            },
            {
                "label": "B",
                "template": ab_t1,
                "kicker": base_kicker,
                "highlight_metric": base_metric,
                "headline": base_head,
            },
            {
                "label": "C",
                "template": ab_t2,
                "kicker": "" if ab_t2 == "visual_metaphor" else base_kicker,
                "highlight_metric": base_metric,
                "headline": base_head,
            },
        ]

    rendered: list[dict[str, Any]] = []
    labels = ("A", "B", "C")
    default_t_tuple = (ab_t0, ab_t1, ab_t2)
    prepared_specs: list[tuple[str, str, str, str, str, str, int, int]] = []
    for idx, v_raw in enumerate(raw_variants[:3]):
        v_label = str(v_raw.get("label") or labels[idx]).strip().upper()
        merged = dict(base_thumb)
        merged.update(v_raw)
        tmpl = str(merged.get("template") or default_t_tuple[idx]).strip().lower()
        kicker = str(merged.get("kicker") or "").strip().upper()
        metric = str(merged.get("highlight_metric") or "").strip()
        headline = str(merged.get("headline") or _derive_short_headline(plan)).strip()
        if not _has_cjk(headline):
            headline = headline.upper()
        merged["template"] = tmpl
        merged["kicker"] = kicker
        merged["highlight_metric"] = metric
        merged["headline"] = headline

        html_doc, w, h, _ = _compose_html_for_spec(
            spec=merged,
            plan=plan,
            run_dir=run_dir,
            episode_root=episode_root,
            default_bg=default_bg,
            is_long=True,
            dna=dna,
        )
        prepared_specs.append((v_label, tmpl, kicker, metric, headline, html_doc, w, h))

    def _ab_job() -> list[Image.Image]:
        out_imgs: list[Image.Image] = []
        with sync_playwright() as p:
            browser = _launch_browser(p)
            try:
                ctx = browser.new_context(viewport={"width": 1280, "height": 720}, device_scale_factor=1.5)
                page = ctx.new_page()
                for _, _, _, _, _, html_doc, w, h in prepared_specs:
                    out_imgs.append(_screenshot_html_to_rgb(page, html_doc, w, h))
                ctx.close()
                return out_imgs
            finally:
                browser.close()

    rgbs = _run_sync_playwright_isolated(_ab_job)
    for (v_label, tmpl, kicker, metric, headline, _, _, _), rgb in zip(prepared_specs, rgbs):
        v_out = dest_dir / f"thumbnail_variant_{v_label}.jpg"
        sz = _save_jpeg_under_limit(rgb, v_out)
        rendered.append(
            {
                "variant_label": v_label,
                "template": tmpl,
                "thumbnail_path": str(v_out.resolve()),
                "size_bytes": sz,
                "size_kb": round(sz / 1024.0, 1),
                "kicker": kicker,
                "highlight_metric": metric,
                "headline": headline,
                "_pil_rgb": rgb,
            }
        )

    board_path = dest_dir / "thumbnail_ab_comparison.jpg"
    _build_ab_comparison_board(rendered, plan, board_path, theme)

    summary_variants = [{k: v for k, v in item.items() if k != "_pil_rgb"} for item in rendered]
    return {
        "comparison_board_path": str(board_path.resolve()),
        "variants": summary_variants,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Playwright HTML/CSS/SVG Studio Thumbnail Generator & Market-Localized A/B/C Pack")
    parser.add_argument("--plan", required=True, help="Path to script_plan.json or script_draft.json")
    parser.add_argument("--template", choices=[*STUDIO_TEMPLATES, "short_vertical"], default="", help="Override studio template")
    parser.add_argument("--out", default="", help="Optional output JPEG path (single mode)")
    parser.add_argument("--ab-pack", action="store_true", help="Render 3-variant A/B/C pack + thumbnail_ab_comparison.jpg")
    parser.add_argument("--market-ab", action="store_true", help="Force channel's 3 market-localized A/B/C templates even if plan has legacy thumbnail_variants")
    args = parser.parse_args()

    plan_path = Path(args.plan).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    run_dir = plan_path.parent

    dna: dict[str, Any] | None = None
    try:
        from channel_manager import load_channel_dna

        dna = load_channel_dna((plan.get("channel_id") or "").strip())
    except Exception:
        dna = None

    if args.ab_pack or args.market_ab:
        res = build_ab_test_pack(plan=plan, run_dir=run_dir, dna=dna, ignore_plan_variants=bool(args.market_ab))
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    from thumbnail_builder import (
        CHANNEL_THEMES,
        _derive_short_headline,
        _resolve_background_image,
        build_feed_preview_sheet,
        build_short_feed_preview_sheet,
    )

    thumb_cfg = dict(plan.get("thumbnail") or {})
    is_long = (plan.get("video_format") or "long_16x9").strip().lower() == "long_16x9"
    channel_id = (plan.get("channel_id") or (dna or {}).get("channel_id") or "goc_nhin_vu").strip()
    tmpl = (args.template or str(thumb_cfg.get("template") or "") or resolve_channel_default_template(channel_id, dna)).strip().lower()
    out_p = Path(args.out).resolve() if args.out else (run_dir / ("thumbnail_16x9.jpg" if is_long else "thumbnail_9x16.jpg"))
    bg_raw, bg_src = _resolve_background_image(plan=plan, run_dir=run_dir, thumb_cfg=thumb_cfg)
    kicker = str(thumb_cfg.get("kicker") or "").strip().upper()
    metric = str(thumb_cfg.get("highlight_metric") or "").strip()
    headline = str(thumb_cfg.get("headline") or _derive_short_headline(plan)).strip()
    if not _has_cjk(headline):
        headline = headline.upper()

    info = render_playwright_thumbnail(
        plan=plan,
        run_dir=run_dir,
        out_path=out_p,
        bg_raw=bg_raw,
        bg_source_desc=bg_src,
        thumb_cfg=thumb_cfg,
        kicker=kicker,
        highlight_metric=metric,
        headline=headline,
        template=tmpl,
        is_long=is_long,
        dna=dna,
    )
    pil_rgb = info.pop("_pil_rgb", None)
    if pil_rgb is not None and not bool(thumb_cfg.get("skip_feed_preview", False)):
        theme = dict(CHANNEL_THEMES.get(channel_id, CHANNEL_THEMES["goc_nhin_vu"]))
        prev_out = out_p.with_name(f"{out_p.stem}_feed_preview.jpg")
        if is_long:
            build_feed_preview_sheet(pil_rgb, plan, prev_out, theme, thumb_meta=info)
        else:
            build_short_feed_preview_sheet(pil_rgb, plan, prev_out, theme, thumb_meta=info)
        info["feed_preview_path"] = str(prev_out.resolve())
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
