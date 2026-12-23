#!/usr/bin/env python3
"""
Kinetic Data Overlay Engine V3 (`tactical_graphics.py`)
Replaces crude black-screen bullet-point slides with studio-grade RGBA motion graphics
composited directly OVER live moving 9:16 B-roll footage — modeled after:
  1. `spec_counter`      — Johnny Harris 3-tier floating spec tag + tabular neon tick-up counter
  2. `dossier_highlight` — Vox / WSJ tactile torn-edge archival newsprint card + yellow marker wipe
  3. `unit_grid`         — Tangible 2x6 vector UAV silhouette matrix lighting up N of M units
  4. `versus_split`      — Dual staggered frosted-glass country/metric face-off cards (-10,8% vs +54%)

Zero charts, zero bullet-point lists, zero black-screen cutaways.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from pathlib import Path
from typing import Any, Iterator

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from motion_tokens import is_calendar_year

FONT_DIR = Path(r"C:\Windows\Fonts")
PROJECT_FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"

# Broadcast Editorial Tokens (`tactile_doc_dark` — warm obsidian, ivory, brass/rust & neutral stone)
ED_OBSIDIAN = (20, 20, 19)
ED_SURFACE = (30, 29, 27)
ED_HAIRLINE = (74, 70, 62)
ED_IVORY = (237, 233, 223)
ED_MUTED = (164, 159, 149)
ED_BRASS = (216, 162, 58)
ED_RUST = (200, 75, 49)
ED_STONE_BAR = (118, 114, 105)


_HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
_CJK_RE = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")


def _has_hangul(text: str) -> bool:
    return bool(text and _HANGUL_RE.search(text))


def _has_cjk(text: str) -> bool:
    return bool(text and _CJK_RE.search(text))


def _load_hangul_font(size: int) -> ImageFont.FreeTypeFont | None:
    ko_paths = (
        PROJECT_FONT_DIR / "NotoSansKR-Bold.ttf",
        FONT_DIR / "malgunbd.ttf",
        FONT_DIR / "malgun.ttf",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
    )
    for p in ko_paths:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return None


def _load_cjk_font(size: int) -> ImageFont.FreeTypeFont | None:
    cjk_paths = (
        PROJECT_FONT_DIR / "NotoSansJP-Bold.ttf",
        PROJECT_FONT_DIR / "NotoSansJP-Regular.ttf",
        FONT_DIR / "YuGothB.ttc",
        FONT_DIR / "meiryob.ttc",
        FONT_DIR / "YuGothM.ttc",
        FONT_DIR / "msgothic.ttc",
        FONT_DIR / "YuGothR.ttc",
        Path("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc"),
        Path("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"),
        Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    )
    for p in cjk_paths:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return None


def _load_font(kind: str, size: int, text: str = "") -> ImageFont.FreeTypeFont:
    if _has_hangul(text):
        ko_font = _load_hangul_font(size)
        if ko_font is not None:
            return ko_font
    if _has_cjk(text):
        cjk_font = _load_cjk_font(size)
        if cjk_font is not None:
            return cjk_font
    if kind == "display_black":
        p_bvp = PROJECT_FONT_DIR / "BeVietnamPro-Black.ttf"
        if p_bvp.exists():
            return ImageFont.truetype(str(p_bvp), size)
    if kind == "display_eb":
        p_eb = PROJECT_FONT_DIR / "BeVietnamPro-ExtraBold.ttf"
        if p_eb.exists():
            return ImageFont.truetype(str(p_eb), size)
    if kind == "condensed":
        p = FONT_DIR / "bahnschrift.ttf"
        if p.exists():
            f = ImageFont.truetype(str(p), size)
            try:
                f.set_variation_by_axes([700, 85])
            except Exception:
                pass
            return f
        p_it = PROJECT_FONT_DIR / "InterTight-700.ttf"
        if p_it.exists():
            return ImageFont.truetype(str(p_it), size)
    if kind == "mono":
        for p in (
            FONT_DIR / "consolab.ttf",
            PROJECT_FONT_DIR / "IBMPlexMono-700.ttf",
            FONT_DIR / "bahnschrift.ttf",
            FONT_DIR / "segoeuib.ttf",
            Path("/System/Library/Fonts/Menlo.ttc"),
        ):
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    continue
    if kind == "serif":
        for p in (
            FONT_DIR / "timesbd.ttf",
            FONT_DIR / "palab.ttf",
            Path("/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf"),
            Path("/System/Library/Fonts/Supplemental/Georgia Bold.ttf"),
            FONT_DIR / "segoeuib.ttf",
        ):
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except Exception:
                    continue
    for p in (
        FONT_DIR / "segoeuib.ttf",
        FONT_DIR / "arialbd.ttf",
        PROJECT_FONT_DIR / "BeVietnamPro-Bold.ttf",
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
        Path("/System/Library/Fonts/Helvetica.ttc"),
    ):
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return ImageFont.load_default()  # type: ignore[return-value]


def _ease_out_cubic(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 3


def _ease_out_quart(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return 1.0 - (1.0 - x) ** 4


def _fmt_vn_num(
    val: float,
    decimals: int = 1,
    prefix: str = "",
    suffix: str = "",
    target_market: str = "vi",
) -> str:
    mkt = str(target_market or "vi").strip().lower()
    if is_calendar_year(val, decimals, prefix, suffix):
        return f"{prefix}{int(val)}{suffix}"
    if mkt in ("ja", "en", "ko", "zh"):
        num_s = f"{int(round(val)):,}" if decimals <= 0 else f"{val:,.{decimals}f}"
        return f"{prefix}{num_s}{suffix}"
    if decimals <= 0:
        num_s = f"{int(round(val)):,}".replace(",", ".")
    else:
        raw = f"{val:,.{decimals}f}"
        int_p, dec_p = raw.split(".")
        num_s = int_p.replace(",", ".") + "," + dec_p
    return f"{prefix}{num_s}{suffix}"


def _draw_centered_v(
    draw: ImageDraw.ImageDraw,
    x: int,
    box_y: int,
    box_h: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, ...],
    center_x_in_w: int | None = None,
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    dx = (x + (center_x_in_w - tw) // 2 - bbox[0]) if center_x_in_w is not None else (x - bbox[0])
    dy = box_y + (box_h - th) // 2 - bbox[1]
    draw.text((dx, dy), text, font=font, fill=fill)
    return (dx + bbox[0], dy + bbox[1], dx + bbox[2], dy + bbox[3])


def _fit_font_to_width(
    draw: ImageDraw.ImageDraw,
    kind: str,
    text: str,
    start_size: int,
    min_size: int,
    max_width: int,
    stroke_width: int = 0,
) -> ImageFont.FreeTypeFont:
    for sz in range(start_size, min_size - 1, -4):
        f = _load_font(kind, sz, text=text)
        bb = draw.textbbox((0, 0), text, font=f, stroke_width=stroke_width)
        if (bb[2] - bb[0]) <= max_width:
            return f
    return _load_font(kind, min_size, text=text)


def _coerce_numeric_overlay_value(
    s: dict[str, Any],
    val_key: str = "target_value",
    prefix_key: str = "prefix",
    suffix_key: str = "suffix",
) -> None:
    """Parse string values like '3mm', '273.3m', 'わずか8分', '5社直通' into numeric target + prefix/suffix."""
    raw = s.get(val_key)
    if raw is None or isinstance(raw, (int, float)):
        return
    raw_str = str(raw).strip()
    if not raw_str:
        s[val_key] = 0.0
        return
    try:
        s[val_key] = float(raw_str)
        return
    except ValueError:
        pass
    if str(s.get("target_market") or "").strip().lower() in ("ja", "en", "ko", "zh"):
        # "1,800億円" groups thousands in these markets; "," is never a decimal mark there.
        raw_str = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", raw_str)
    m = re.match(r"^([^\d+-]*?)([+-]?\d+(?:[.,]\d+)?)(.*)$", raw_str)
    if m:
        pre, num_str, suf = m.group(1), m.group(2), m.group(3)
        norm_num = num_str.replace(",", ".")
        s[val_key] = float(norm_num)
        if pre and not s.get(prefix_key):
            s[prefix_key] = pre
        if suf and not s.get(suffix_key):
            s[suffix_key] = suf
        if "decimals" not in s or s.get("decimals") is None:
            s["decimals"] = len(norm_num.split(".")[1]) if "." in norm_num else 0
    else:
        if not s.get("display_text"):
            s["display_text"] = raw_str
        s[val_key] = 0.0


_TEXT_KEY_ALIASES: dict[str, tuple[tuple[str, str], ...]] = {
    "spec_counter": (("suffix", "unit"),),
    "reticle_stat": (("suffix", "unit"),),
    "versus_split": (("left_suffix", "left_unit"), ("right_suffix", "right_unit")),
    "dossier_highlight": (
        ("kicker", "tag"),
        ("highlight_line", "highlight"),
        ("highlight_line", "highlight_phrase"),
        ("line1", "headline"),
        ("line3", "body"),
    ),
    "donut_breakdown": (("center_value", "center_stat"),),
}

# Free-text keys no renderer draws for these modes; `audit-scenes` warns so the text is moved.
_UNDRAWN_TEXT_KEYS: dict[str, tuple[str, ...]] = {
    "spec_counter": ("tag", "body", "note", "description", "caption"),
    "reticle_stat": ("tag", "body", "note", "description", "caption"),
    "versus_split": ("tag", "body", "note", "description", "caption"),
    "dossier_highlight": ("note", "description", "caption"),
}


def undrawn_overlay_text(spec: dict[str, Any]) -> list[str]:
    """Keys carrying text that would never appear on screen for this overlay mode."""
    norm = normalize_kinetic_overlay_spec(spec)
    return [k for k in _UNDRAWN_TEXT_KEYS.get(norm["mode"], ()) if str(norm.get(k) or "").strip()]


def normalize_kinetic_overlay_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """
    Canonicalizes `kinetic_overlay` specs & common LLM alias keys (`type` -> `mode`,
    `value` -> `target_value`, `sub` -> `sublabel`, `left_label` -> `left_tag`, etc.),
    and NEVER overwrites explicit empty strings (`""`) with bogus defaults like `"%"` or `"+"`.
    """
    s = dict(spec or {})
    mode = str(s.get("mode") or s.get("type") or "spec_counter").strip().lower()
    s["mode"] = mode

    # Text that plans commonly write under a sibling key must reach the screen, not vanish silently.
    for canonical, alias in _TEXT_KEY_ALIASES.get(mode, ()):
        if s.get(canonical) in (None, "") and s.get(alias) not in (None, ""):
            s[canonical] = s[alias]

    if mode == "spec_counter":
        s["label"] = str(s.get("label") or s.get("title") or "").strip()
        if "target_value" not in s or s.get("target_value") is None:
            if s.get("value") is not None:
                s["target_value"] = s["value"]
        s["sublabel"] = str(s.get("sublabel") or s.get("sub") or s.get("subtitle") or "").strip()
        s["prefix"] = str(s.get("prefix") if s.get("prefix") is not None else "")
        s["suffix"] = str(s.get("suffix") if s.get("suffix") is not None else "")
        _coerce_numeric_overlay_value(s, "target_value", "prefix", "suffix")
    elif mode in ("versus_split", "floating_column_arc"):
        s["left_tag"] = str(s.get("left_tag") or s.get("left_label") or "").strip()
        s["right_tag"] = str(s.get("right_tag") or s.get("right_label") or "").strip()
        if "left_val" not in s or s.get("left_val") is None:
            if s.get("left_value") is not None:
                s["left_val"] = s["left_value"]
        if "right_val" not in s or s.get("right_val") is None:
            if s.get("right_value") is not None:
                s["right_val"] = s["right_value"]
        s["left_prefix"] = str(s.get("left_prefix") if s.get("left_prefix") is not None else "")
        s["left_suffix"] = str(s.get("left_suffix") if s.get("left_suffix") is not None else "")
        s["right_prefix"] = str(s.get("right_prefix") if s.get("right_prefix") is not None else "")
        s["right_suffix"] = str(s.get("right_suffix") if s.get("right_suffix") is not None else "")
        s["left_sub"] = str(s.get("left_sub") or s.get("left_subtitle") or "").strip()
        s["right_sub"] = str(s.get("right_sub") or s.get("right_subtitle") or "").strip()
    elif mode in ("reticle_stat", "vexr_stat"):
        s["label"] = str(s.get("label") or s.get("title") or "").strip()
        if not s.get("display_text") and s.get("text"):
            s["display_text"] = s["text"]
        if "target_value" not in s or s.get("target_value") is None:
            if s.get("value") is not None:
                s["target_value"] = s["value"]
        s["prefix"] = str(s.get("prefix") if s.get("prefix") is not None else "")
        s["suffix"] = str(s.get("suffix") if s.get("suffix") is not None else "")
        _coerce_numeric_overlay_value(s, "target_value", "prefix", "suffix")
    elif mode == "dossier_highlight":
        s["kicker"] = str(s.get("kicker") or s.get("title") or "").strip()
        s["highlight_line"] = str(s.get("highlight_line") or "").strip()
        title = str(s.get("title") or "").strip()
        if title and not s.get("line1") and title not in (s["kicker"], s["highlight_line"]):
            s["line1"] = title
        s["style"] = str(s.get("style") or "dossier").strip().lower()
    elif mode == "unit_grid":
        s["title"] = str(s.get("title") or s.get("label") or "").strip()
        s["subtitle"] = str(s.get("subtitle") or s.get("sub") or s.get("sublabel") or "").strip()
    elif mode == "chapter_card":
        s["style"] = str(s.get("style") or "cd_black").strip().lower()
        s["title"] = str(s.get("title") or s.get("headline") or "").strip()
        s["subtitle"] = str(s.get("subtitle") or s.get("sub") or s.get("subline") or "").strip()
        s["chapter_number"] = str(s.get("chapter_number") or s.get("number") or "").strip()
    elif mode == "dossier_profile":
        s["name"] = str(s.get("name") or s.get("title") or "").strip()
        s["role"] = str(s.get("role") or s.get("subtitle") or s.get("position") or "").strip()
        s["thesis"] = str(s.get("thesis") or s.get("quote") or s.get("note") or "").strip()
        s["image_path"] = str(s.get("image_path") or s.get("avatar_path") or "").strip()
    elif mode == "flow_chain":
        s["layout"] = str(s.get("layout") or s.get("style") or "chain").strip().lower()
        s["kicker"] = str(s.get("kicker") or s.get("badge") or "").strip()
        s["title"] = str(s.get("title") or s.get("headline") or "").strip()
        raw_nodes = s.get("nodes") or s.get("items") or []
        norm_nodes: list[dict[str, Any]] = []
        for n in raw_nodes[:4]:
            nd = dict(n) if isinstance(n, dict) else {"title": str(n)}
            if not nd.get("subtitle"):
                nd["subtitle"] = str(nd.get("sub") or nd.get("detail") or "").strip()
            norm_nodes.append(nd)
        s["nodes"] = norm_nodes
    elif mode == "timeline_bar":
        s["start_year"] = str(s.get("start_year") or s.get("from") or "").strip()
        s["start_label"] = str(s.get("start_label") or "").strip()
        s["end_year"] = str(s.get("end_year") or s.get("to") or "").strip()
        s["end_label"] = str(s.get("end_label") or "").strip()
        s["headline"] = str(s.get("headline") or s.get("title") or "").strip()
        s["subline"] = str(s.get("subline") or s.get("subtitle") or "").strip()
    elif mode == "parchment_diagram":
        s["style"] = str(s.get("style") or "transition").strip().lower()
        s["top_title"] = str(s.get("top_title") or s.get("from_title") or "").strip()
        s["top_sub"] = str(s.get("top_sub") or s.get("year") or "").strip()
        s["bottom_title"] = str(s.get("bottom_title") or s.get("to_title") or "").strip()
        s["bottom_sub"] = str(s.get("bottom_sub") or "").strip()
        s["center_label"] = str(s.get("center_label") or "").strip()
    elif mode in ("bar_chart", "line_chart", "sankey_flow", "donut_breakdown"):
        s["theme"] = str(s.get("theme") or "dark_editorial").strip().lower()
        s["title"] = str(s.get("title") or "").strip()
        s["subtitle"] = str(s.get("subtitle") or "").strip()
        s["kicker"] = str(s.get("kicker") or "").strip()
    elif mode == "map_zoom":
        s["theme"] = str(s.get("theme") or "editorial_parchment").strip().lower()
        s["title"] = str(s.get("title") or "").strip()
        s["kicker"] = str(s.get("kicker") or "").strip()
    return s


FULL_CANVAS_MODES = frozenset({"chapter_card", "parchment_diagram", "map_zoom"})


def is_full_canvas_kinetic_spec(spec: dict[str, Any] | None) -> bool:
    """Returns True if a kinetic_overlay renders its own full-frame opaque background (needs no B-roll)."""
    if not isinstance(spec, dict) or not spec:
        return False
    norm = normalize_kinetic_overlay_spec(spec)
    if norm["mode"] in FULL_CANVAS_MODES:
        return True
    if norm["mode"] == "dossier_highlight" and norm.get("style") == "article_zoom":
        return True
    from web_graphics import is_full_canvas_web_chart

    if is_full_canvas_web_chart(norm):
        return True
    return bool(norm.get("full_frame", False))


def _make_soft_vignette_band(
    y_center: int,
    band_h: int,
    max_alpha: int = 115,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Image.Image:
    """Creates a smooth vertical darkening gradient band ONLY on 9:16; 16:9 stays 100% clean transparent."""
    cw, ch = canvas_size
    if cw > ch:
        # On 16:9 widescreen, NEVER paint a full-height/box vignette seam; cards use clean drop shadows instead!
        return Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    y = np.arange(ch, dtype=np.float32)
    sigma = max(120.0, band_h * 0.55)
    profile = np.exp(-0.5 * ((y - y_center) / sigma) ** 2) * max_alpha
    alpha_col = np.clip(profile, 0, 255).astype(np.uint8)[:, None]
    rgba = np.zeros((ch, cw, 4), dtype=np.uint8)
    rgba[:, :, 3] = np.repeat(alpha_col, cw, axis=1)
    return Image.fromarray(rgba, mode="RGBA")


def _build_uav_icon(size: int, fill_rgba: tuple[int, int, int, int], glow: bool = False) -> Image.Image:
    """Draws a crisp 2x-supersampled delta-wing tactical UAV silhouette."""
    ss = size * 2
    canvas = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(canvas)
    cx = ss * 0.5
    pts = [
        (cx, ss * 0.10),          # sharp nose cone
        (cx + ss * 0.09, ss * 0.34),
        (cx + ss * 0.42, ss * 0.74),  # right delta wingtip
        (cx + ss * 0.42, ss * 0.84),  # wingtip stabilizer
        (cx + ss * 0.12, ss * 0.78),
        (cx + ss * 0.06, ss * 0.88),  # rear engine shroud
        (cx - ss * 0.06, ss * 0.88),
        (cx - ss * 0.12, ss * 0.78),
        (cx - ss * 0.42, ss * 0.84),
        (cx - ss * 0.42, ss * 0.74),  # left delta wingtip
        (cx - ss * 0.09, ss * 0.34),
    ]
    if glow:
        glow_layer = Image.new("RGBA", (ss, ss), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow_layer)
        gd.polygon(pts, fill=(fill_rgba[0], fill_rgba[1], fill_rgba[2], 145))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=12))
        canvas = Image.alpha_composite(canvas, glow_layer)
        d = ImageDraw.Draw(canvas)
    d.polygon(pts, fill=fill_rgba, outline=(255, 255, 255, 190 if glow else 85))
    return canvas.resize((size, size), Image.Resampling.LANCZOS)


# ==============================================================================
# MODE 1: JOHNNY HARRIS 3-TIER SPEC TAG + ROLLING NEON COUNTER (`spec_counter`)
# ==============================================================================
def _iter_spec_counter(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv

    label = (spec.get("label") or "").upper()
    prefix = spec.get("prefix", "")
    suffix = spec.get("suffix", "")
    target_val = float(spec.get("target_value") if spec.get("target_value") is not None else 0.0)
    decimals = int(spec.get("decimals", 1))
    sublabel = (spec.get("sublabel") or "").upper()
    accent = tuple(spec.get("accent_rgb") or ED_BRASS)
    target_market = str(spec.get("target_market") or "vi").strip().lower()

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_box_w = 880 if is_wide else 880
    f_label = _fit_font_to_width(dummy, "mono", label or "A", 24 if is_wide else 24, 16, max_box_w - 48)
    final_str = _fmt_vn_num(target_val, decimals=decimals, prefix=prefix, suffix=suffix, target_market=target_market)
    f_num = _fit_font_to_width(dummy, "mono", final_str, 74 if is_wide else 78, 42, max_box_w - 72)
    f_sub = _fit_font_to_width(dummy, "sans", sublabel or "A", 21, 15, max_box_w - 48)

    lb_w = min(max_box_w, ((dummy.textbbox((0, 0), label, font=f_label)[2] - dummy.textbbox((0, 0), label, font=f_label)[0]) + 68)) if label else 0
    num_w = min(max_box_w, max(460 if is_wide else 500, (dummy.textbbox((0, 0), final_str, font=f_num)[2] - dummy.textbbox((0, 0), final_str, font=f_num)[0]) + 84))
    sub_w = min(max_box_w, ((dummy.textbbox((0, 0), sublabel, font=f_sub)[2] - dummy.textbbox((0, 0), sublabel, font=f_sub)[0]) + 68)) if sublabel else 0
    cluster_w = max(lb_w, num_w, sub_w)

    base_x = 88 if is_wide else 68
    base_y = 600 if is_wide else 790
    box_h = 114 if is_wide else 124
    plate_h = (50 if label else 0) + box_h + (48 if sublabel else 14)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0

        p_plate = _ease_out_cubic(t / 0.24)
        p_in2 = _ease_out_cubic((t - 0.06) / 0.24)
        p_in3 = _ease_out_cubic((t - 0.14) / 0.24)

        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        if p_plate > 0.01:
            xp = int(base_x - (1.0 - p_plate) * 44)
            ap = int(224 * p_plate * fade_out)
            # Single clean warm-obsidian editorial plate with hairline border + left brass accent rule
            d.rounded_rectangle(
                [xp, base_y, xp + cluster_w, base_y + plate_h],
                radius=2,
                fill=(*ED_OBSIDIAN, ap),
                outline=(*ED_HAIRLINE, int(195 * p_plate * fade_out)),
                width=1,
            )
            d.rectangle(
                [xp, base_y, xp + 6, base_y + plate_h],
                fill=(accent[0], accent[1], accent[2], int(255 * p_plate * fade_out)),
            )

            cur_y = base_y + 8
            if label:
                _draw_centered_v(d, xp + 28, cur_y, 40, label, f_label, (*ED_MUTED, int(245 * p_plate * fade_out)))
                d.line(
                    [(xp + 28, cur_y + 42), (xp + cluster_w - 24, cur_y + 42)],
                    fill=(*ED_HAIRLINE, int(130 * p_plate * fade_out)),
                    width=1,
                )
                cur_y += 46

            if p_in2 > 0.01:
                p_cnt = _ease_out_quart((t - 0.08) / 1.05)
                is_year = is_calendar_year(target_val, decimals, prefix, suffix)
                cur_val = target_val if is_year else target_val * p_cnt
                cur_txt = _fmt_vn_num(cur_val, decimals=decimals, prefix=prefix, suffix=suffix, target_market=target_market)
                _draw_centered_v(
                    d,
                    xp + 28,
                    cur_y + 2,
                    box_h - 10,
                    cur_txt,
                    f_num,
                    (accent[0], accent[1], accent[2], int(255 * p_in2 * fade_out)),
                )
                cur_y += box_h - 6

            if sublabel and p_in3 > 0.01:
                _draw_centered_v(
                    d,
                    xp + 28,
                    cur_y,
                    40,
                    sublabel,
                    f_sub,
                    (*ED_IVORY, int(220 * p_in3 * fade_out)),
                )

        yield ov



_KANA_KANJI_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")
# Keep numbers with their unit, Latin words and Katakana loanwords in one piece.
_CJK_TOKEN_RE = re.compile(
    r"[0-9０-９][0-9０-９.,．，]*(?:[兆億万千百]*[%％円年月日人件社店戸棟室倍割]|[兆億万千百]+)?"
    r"|[A-Za-z][A-Za-z0-9.&'\-]*|[ァ-ヺー]+|\s+|."
)
_KINSOKU_NO_START = "、。，．・：；？！?!,.:;)）」』】〕］｝〉》”’ー〜～…々ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮ%％"
_KINSOKU_NO_END = "(（「『【〔［｛〈《“‘"


def _wrap_cjk_lines_pil(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int,
) -> list[str]:
    """Japanese/Chinese wrap: character-level breaks, kinsoku rules, no 1–2 character orphan line."""

    def fits(s: str) -> bool:
        bb = draw.textbbox((0, 0), s, font=font)
        return (bb[2] - bb[0]) <= max_width

    # Units = tokens glued to the punctuation that may not start / end a line.
    units: list[str] = []
    for tok in _CJK_TOKEN_RE.findall(" ".join(text.split())):
        pieces = [tok] if fits(tok) else list(tok)
        for pc in pieces:
            if units and (pc[0] in _KINSOKU_NO_START or units[-1][-1] in _KINSOKU_NO_END):
                units[-1] += pc
            else:
                units.append(pc)

    rows: list[list[str]] = [[]]
    for u in units:
        if rows[-1] and not fits("".join(rows[-1] + [u]).strip()):
            rows.append([])
        if rows[-1] or u.strip():
            rows[-1].append(u)

    if len(rows) > max_lines:
        rows = rows[:max_lines]
        last = "".join(rows[-1]).rstrip()
        while last and not fits(last + "…"):
            last = last[:-1]
        rows[-1] = [last + "…"]
    elif len(rows) >= 2:
        while len("".join(rows[-1]).strip()) <= 2 and len(rows[-2]) >= 2:
            if not fits((rows[-2][-1] + "".join(rows[-1])).strip()):
                break
            rows[-1].insert(0, rows[-2].pop())
    return [ln for ln in ("".join(r).strip() for r in rows) if ln]


def _wrap_lines_pil(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    if _KANA_KANJI_RE.search(text or ""):
        return _wrap_cjk_lines_pil(draw, text, font, max_width, max_lines)
    words = (text or "").split()
    if not words:
        return []
    lines: list[str] = []
    cur: list[str] = []
    for w in words:
        cand = " ".join(cur + [w])
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_width or not cur:
            cur.append(w)
        else:
            lines.append(" ".join(cur))
            cur = [w]
            if len(lines) >= max_lines - 1:
                break
    if cur and len(lines) < max_lines:
        used = sum(len(ln.split()) for ln in lines)
        rem = words[used:]
        lines.append(" ".join(rem))
    return lines


def _load_rounded_portrait(
    image_path: str,
    size: tuple[int, int],
    radius: int = 2,
    grayscale: bool = False,
) -> Image.Image | None:
    if not image_path:
        return None
    p = Path(image_path)
    if not p.exists():
        return None
    try:
        im = Image.open(p).convert("RGB")
        if grayscale:
            im = im.convert("L").convert("RGB")
        tw, th = size
        sw, sh = im.size
        scale = max(tw / max(1, sw), th / max(1, sh))
        nw, nh = max(tw, int(round(sw * scale))), max(th, int(round(sh * scale)))
        im = im.resize((nw, nh), Image.Resampling.LANCZOS)
        left = (nw - tw) // 2
        top = max(0, int((nh - th) * 0.25))  # bias slightly upward for portraits
        im = im.crop((left, top, left + tw, top + th)).convert("RGBA")
        mask = Image.new("L", (tw, th), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, tw - 1, th - 1], radius=radius, fill=255)
        out = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        out.paste(im, (0, 0), mask)
        return out
    except Exception:
        return None


def _iter_article_zoom(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    """CD Media 05:00 style: crisp Vietnamese newsprint page tilted slightly + smooth zoom + vivid yellow marker wipe."""
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv
    target_market = str(spec.get("target_market") or "vi").strip().lower()
    _def_art_kicker = (
        "一次資料・引用"
        if target_market == "ja"
        else ("CYTAT ŹRÓDŁOWY" if target_market == "pl" else ("QUELLENAUSZUG" if target_market == "de" else ("TRÍCH DẪN TƯ LIỆU" if target_market == "vi" else "SOURCE EXCERPT")))
    )
    kicker = (spec.get("kicker") or _def_art_kicker).upper()
    line1 = spec.get("line1") or ""
    hl_line = spec.get("highlight_line") or ""
    line3 = spec.get("line3") or ""
    source = (spec.get("source") or spec.get("stamp") or "").strip()

    # Build a high-res newsprint sheet slightly oversized so Ken Burns zoom stays razor sharp
    pw, ph = (int(cw_canv * 1.18), int(ch_canv * 1.18))
    rng = np.random.default_rng(202612)
    noise = rng.integers(-5, 6, size=(ph, pw, 1), dtype=np.int16)
    base_rgb = np.array([[[248, 247, 243]]], dtype=np.int16) + noise
    paper_arr = np.zeros((ph, pw, 4), dtype=np.uint8)
    paper_arr[:, :, :3] = np.clip(base_rgb, 0, 255).astype(np.uint8)
    paper_arr[:, :, 3] = 255
    paper_base = Image.fromarray(paper_arr, mode="RGBA")

    ink_layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(ink_layer)
    margin_x = int(pw * (0.14 if is_wide else 0.10))
    col_w = pw - 2 * margin_x

    # Header rule + publication masthead
    head_y = int(ph * 0.15)
    f_kick = _load_font("mono", 28 if is_wide else 24, text=kicker)
    d.text((margin_x, head_y - 42), kicker, font=f_kick, fill=(140, 38, 32, 235))
    d.line([(margin_x, head_y), (pw - margin_x, head_y)], fill=(40, 42, 46, 220), width=3)
    d.line([(margin_x, head_y + 7), (pw - margin_x, head_y + 7)], fill=(40, 42, 46, 120), width=1)

    # Decorative faded context lines above & below so it feels like a real printed report page
    f_body = _load_font("serif", 46 if is_wide else 36, text=f"{line1}{hl_line}{line3}")
    f_src = _load_font("sans", 26 if is_wide else 22, text=source)
    cur_y = head_y + 52
    for ghost_w_ratio in (0.94, 0.86):
        d.rounded_rectangle(
            [margin_x, cur_y, margin_x + int(col_w * ghost_w_ratio), cur_y + 20],
            radius=4,
            fill=(195, 194, 188, 165),
        )
        cur_y += 38
    cur_y += 26

    # Context line 1
    if line1:
        for ln in _wrap_lines_pil(d, line1, f_body, col_w, max_lines=2):
            d.text((margin_x, cur_y), ln, font=f_body, fill=(38, 42, 48, 225))
            cur_y += 66 if is_wide else 54
        cur_y += 12

    # Highlighted line(s) — record exact bounding boxes for animated neon marker wipe!
    hl_boxes: list[tuple[int, int, int, int]] = []
    if hl_line:
        hl_lines = _wrap_lines_pil(d, hl_line, f_body, col_w, max_lines=2)
        for ln in hl_lines:
            bb = d.textbbox((margin_x, cur_y), ln, font=f_body)
            hl_boxes.append((bb[0] - 10, bb[1] - 6, bb[2] + 12, bb[3] + 10))
            d.text((margin_x, cur_y), ln, font=f_body, fill=(14, 16, 20, 255))
            cur_y += 70 if is_wide else 56
        cur_y += 14

    # Context line 3
    if line3:
        for ln in _wrap_lines_pil(d, line3, f_body, col_w, max_lines=2):
            d.text((margin_x, cur_y), ln, font=f_body, fill=(46, 50, 56, 220))
            cur_y += 66 if is_wide else 54

    cur_y += 26
    for ghost_w_ratio in (0.91, 0.72):
        if cur_y + 24 < ph - 90:
            d.rounded_rectangle(
                [margin_x, cur_y, margin_x + int(col_w * ghost_w_ratio), cur_y + 20],
                radius=4,
                fill=(195, 194, 188, 155),
            )
            cur_y += 38

    if source:
        _mkt_s = str(spec.get("target_market") or "vi").strip().lower()
        _src_pre = "出典: " if _mkt_s == "ja" else ("Źródło: " if _mkt_s == "pl" else ("Quelle: " if _mkt_s == "de" else ("Nguồn: " if _mkt_s == "vi" else "Source: ")))
        d.text((margin_x, ph - int(ph * 0.14)), f"{_src_pre}{source}", font=f_src, fill=(95, 100, 108, 235))

    # Subtle edge vignette to give editorial paper depth
    yy = np.linspace(-1.0, 1.0, ch_canv, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, cw_canv, dtype=np.float32)[None, :]
    rad = np.sqrt(xx * xx + yy * yy)
    vig_a = np.clip((rad - 0.72) * 125.0, 0, 88).astype(np.uint8)
    vig_arr = np.zeros((ch_canv, cw_canv, 4), dtype=np.uint8)
    vig_arr[:, :, 3] = vig_a
    vig_img = Image.fromarray(vig_arr, mode="RGBA")

    total_hl_w = sum(max(1, b[2] - b[0]) for b in hl_boxes) or 1
    for idx in range(n_frames):
        t = idx / fps
        prog_vid = idx / max(1, n_frames - 1)
        p_hl = _ease_out_cubic((t - 0.25) / 1.05)

        page = paper_base.copy()
        if hl_boxes and p_hl > 0.01:
            hl_layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            hd = ImageDraw.Draw(hl_layer)
            rem_px = p_hl * total_hl_w
            for bx0, by0, bx1, by1 in hl_boxes:
                bw_box = max(1, bx1 - bx0)
                if rem_px <= 0:
                    break
                take = min(bw_box, rem_px)
                rem_px -= bw_box
                poly = [(bx0 + 4, by0), (bx0 + take, by0 + 2), (bx0 + take - 4, by1), (bx0, by1 - 2)]
                hd.polygon(poly, fill=(255, 234, 42, 225))
            page = Image.alpha_composite(page, hl_layer)

        page = Image.alpha_composite(page, ink_layer)

        # Gentle continuous Ken Burns zoom (1.00 -> 1.07) + editorial -1.2 deg tilt
        zoom = 1.0 + 0.07 * prog_vid
        crop_w = int(cw_canv / zoom)
        crop_h = int(ch_canv / zoom)
        cx = pw // 2
        cy = ph // 2 - int(18 * prog_vid)
        cropped = page.crop((cx - crop_w // 2, cy - crop_h // 2, cx + crop_w // 2, cy + crop_h // 2))
        resized = cropped.resize((cw_canv, ch_canv), Image.Resampling.BICUBIC)
        frame = Image.alpha_composite(resized, vig_img)
        yield frame


# ==============================================================================
# MODE 2: VOX / WSJ ARCHIVAL PAPER TEAR + MARKER HIGHLIGHT (`dossier_highlight`)
# ==============================================================================
def _iter_dossier_highlight(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    if spec.get("style") == "article_zoom":
        yield from _iter_article_zoom(spec, n_frames, fps, canvas_size=canvas_size)
        return
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv
    target_market = str(spec.get("target_market") or "vi").strip().lower()
    theme = str(spec.get("theme") or "archival_dossier").strip().lower()
    is_dark_paper = theme in ("tactile_doc_dark", "dark", "dark_editorial", "transparent_overlay")

    _def_kicker = (
        "一次資料ファイル"
        if target_market == "ja"
        else ("AKTA DANYCH" if target_market == "pl" else ("DATENAKTE" if target_market == "de" else ("HỒ SƠ DỮ LIỆU" if target_market == "vi" else "DATA DOSSIER")))
    )
    kicker = (spec.get("kicker") or _def_kicker).upper()
    line1 = spec.get("line1") or ""
    hl_line = spec.get("highlight_line") or ""
    line3 = spec.get("line3") or ""
    stamp = (spec.get("stamp") or "").upper()

    _raw_acc = spec.get("accent_rgb")
    if isinstance(_raw_acc, (list, tuple)) and len(_raw_acc) == 3:
        accent_rgb = tuple(int(max(0, min(255, c))) for c in _raw_acc)
    elif is_dark_paper:
        accent_rgb = (216, 162, 58)  # Warm editorial brass gold (75/20/5 anti-red-overuse)
    else:
        accent_rgb = (182, 36, 30)

    cw, ch = (1040, 410) if is_wide else (890, 430)
    rng = np.random.default_rng(2027)

    noise = rng.integers(-7, 8, size=(ch, cw, 1), dtype=np.int16)
    base_rgb = (
        np.array([[[26, 25, 23]]], dtype=np.int16)
        if is_dark_paper
        else np.array([[[246, 241, 228]]], dtype=np.int16)
    ) + noise
    paper_arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    paper_arr[:, :, :3] = np.clip(base_rgb, 0, 255).astype(np.uint8)

    rule_rgb = [46, 44, 40] if is_dark_paper else [218, 212, 198]
    for ry in range(115, ch - 30, 56):
        paper_arr[ry : ry + 1, 45 : cw - 45, :3] = rule_rgb

    xs = np.arange(cw, dtype=np.float32)
    top_tear = 10.0 + 4.5 * np.sin(xs * 0.045) + 2.8 * np.sin(xs * 0.13 + 1.2) + rng.normal(0, 1.2, cw)
    bot_tear = (ch - 11.0) + 4.5 * np.sin(xs * 0.038 + 2.1) + 2.8 * np.sin(xs * 0.11) + rng.normal(0, 1.2, cw)
    ys = np.arange(ch, dtype=np.float32)[:, None]
    mask = (ys >= top_tear[None, :]) & (ys <= bot_tear[None, :]) & (xs[None, :] >= 6) & (xs[None, :] <= cw - 7)
    paper_arr[:, :, 3] = np.where(mask, 246 if is_dark_paper else 252, 0).astype(np.uint8)
    paper_base = Image.fromarray(paper_arr, mode="RGBA").filter(ImageFilter.SMOOTH_MORE)

    card_shadow = Image.new("RGBA", (cw + 80, ch + 80), (0, 0, 0, 0))
    alpha_mask = paper_base.split()[3]
    sh_solid = Image.new("RGBA", (cw, ch), (0, 0, 0, 195 if is_dark_paper else 165))
    sh_solid.putalpha(alpha_mask)
    card_shadow.paste(sh_solid, (48, 54))
    card_shadow = card_shadow.filter(ImageFilter.GaussianBlur(radius=20))

    ink_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    idraw = ImageDraw.Draw(ink_layer)
    f_kick = _fit_font_to_width(idraw, "sans", kicker or "A", 24, 16, cw - 240)
    f_stamp = _load_font("condensed", 30 if _has_cjk(stamp) else 34, text=stamp)
    longest_body = max((line1, hl_line, line3), key=len) or "A"
    f_serif = _fit_font_to_width(idraw, "serif", longest_body, 40 if _has_cjk(longest_body) else 42, 24, cw - 110)

    idraw.ellipse([48, 42, 64, 58], fill=(*accent_rgb, 255))
    _draw_centered_v(idraw, 78, 30, 40, kicker, f_kick, (*accent_rgb, 255))
    divider_rgba = (*accent_rgb, 130) if is_dark_paper else (45, 42, 38, 170)
    idraw.line([(48, 82), (cw - 48, 82)], fill=divider_rgba, width=2)

    if stamp:
        st_box = idraw.textbbox((0, 0), stamp, font=f_stamp)
        st_w = st_box[2] - st_box[0] + 28
        idraw.rounded_rectangle([cw - st_w - 48, 28, cw - 48, 72], radius=4, outline=(*accent_rgb, 215), width=2)
        _draw_centered_v(idraw, cw - st_w - 48, 28, 44, stamp, f_stamp, (*accent_rgb, 235), center_x_in_w=st_w)

    body_rgba = (237, 233, 223, 240) if is_dark_paper else (26, 28, 32, 245)
    hl_text_rgba = (252, 250, 244, 255) if is_dark_paper else (14, 15, 18, 255)
    if line1:
        _draw_centered_v(idraw, 52, 114, 66, line1, f_serif, body_rgba)
    hl_bbox = _draw_centered_v(idraw, 52, 194, 72, hl_line, f_serif, hl_text_rgba) if hl_line else (52, 194, 52, 260)
    if line3:
        _draw_centered_v(idraw, 52, 274, 66, line3, f_serif, body_rgba)

    center_y = 415 if is_wide else 655
    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0
        p_in = _ease_out_cubic(t / 0.28)
        p_hl = _ease_out_cubic((t - 0.26) / 0.95)

        card = paper_base.copy()
        if hl_line and p_hl > 0.01:
            hl_layer = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            hd = ImageDraw.Draw(hl_layer)
            full_w = (hl_bbox[2] - hl_bbox[0]) + 28
            cur_w = max(8, int(full_w * p_hl))
            x0 = hl_bbox[0] - 12
            y0 = hl_bbox[1] - 8
            y1 = hl_bbox[3] + 10
            poly = [(x0 + 6, y0), (x0 + cur_w, y0 + 2), (x0 + cur_w - 6, y1), (x0, y1 - 2)]
            if is_dark_paper:
                hd.polygon(poly, fill=(*accent_rgb, 96))
                hd.line([(x0 + 2, y1 - 1), (x0 + cur_w - 4, y1)], fill=(*accent_rgb, 235), width=3)
            else:
                hd.polygon(poly, fill=(255, 224, 42, 215))
            card = Image.alpha_composite(card, hl_layer)

        card = Image.alpha_composite(card, ink_layer)
        comp_card = card_shadow.copy()
        comp_card.alpha_composite(card, dest=(38, 36))

        scale = (0.94 + 0.06 * p_in) + 0.02 * min(1.0, t / 3.0)
        nw = int(comp_card.width * scale)
        nh = int(comp_card.height * scale)
        scaled = comp_card.resize((nw, nh), Image.Resampling.BICUBIC)
        rotated = scaled.rotate(1.8 if is_wide else 2.3, resample=Image.Resampling.BICUBIC, expand=True)

        if fade_out < 0.999 or p_in < 0.999:
            alpha_mul = p_in * fade_out
            r, g, b, a = rotated.split()
            a = a.point(lambda px: int(px * alpha_mul))
            rotated = Image.merge("RGBA", (r, g, b, a))

        frame = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        px = (cw_canv - rotated.width) // 2
        py = center_y - rotated.height // 2 + int((1.0 - p_in) * 30)
        frame.alpha_composite(rotated, dest=(px, py))
        yield frame


# ==============================================================================
# MODE 3: TANGIBLE SILHOUETTE MATRIX (`unit_grid` — e.g. 6 / 12 units)
# ==============================================================================
def _iter_unit_grid(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv

    active_n = int(spec.get("active_count", 6))
    total_n = max(1, int(spec.get("total_count", 12)))
    cols = max(1, int(spec.get("cols", 6)))
    title = (spec.get("title") or "").upper()
    subtitle = (spec.get("subtitle") or "").upper()

    icon_sz = 84
    icon_dim = _build_uav_icon(icon_sz, (*ED_STONE_BAR, 150), glow=False)
    icon_lit = _build_uav_icon(icon_sz, (*ED_BRASS, 255), glow=False)

    bw, bh = (1080, 410) if is_wide else (920, 425)
    bx = (cw_canv - bw) // 2
    by = 195 if is_wide else 310

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    f_big = _load_font("sans", 74)
    f_tot = _load_font("sans", 44)
    f_ttl = _fit_font_to_width(dummy, "condensed", title or "A", 33, 20, bw - 320)
    f_sub = _fit_font_to_width(dummy, "sans", subtitle or "A", 21, 15, bw - 320)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0
        p_in = _ease_out_cubic(t / 0.26)
        alpha_f = p_in * fade_out

        frame = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        cy = by + int((1.0 - p_in) * 24)

        d.rounded_rectangle(
            [bx, cy, bx + bw, cy + bh],
            radius=2,
            fill=(*ED_OBSIDIAN, int(224 * alpha_f)),
            outline=(*ED_HAIRLINE, int(190 * alpha_f)),
            width=1,
        )
        d.rectangle([bx, cy, bx + bw, cy + 4], fill=(*ED_BRASS, int(255 * alpha_f)))

        lit_float = max(0.0, min(float(active_n), (t - 0.18) / 0.16))
        lit_now = int(math.floor(lit_float))
        shown_n = min(active_n, max(1 if t > 0.15 else 0, lit_now))
        b1 = _draw_centered_v(d, bx + 42, cy + 26, 92, str(shown_n), f_big, (*ED_BRASS, int(255 * alpha_f)))
        _draw_centered_v(d, b1[2] + 12, cy + 36, 82, f"/ {total_n}", f_tot, (*ED_MUTED, int(235 * alpha_f)))

        div_x = bx + 255
        d.line([(div_x, cy + 34), (div_x, cy + 114)], fill=(*ED_HAIRLINE, int(160 * alpha_f)), width=1)
        if title:
            _draw_centered_v(d, div_x + 28, cy + 28, 48, title, f_ttl, (*ED_IVORY, int(255 * alpha_f)))
        if subtitle:
            _draw_centered_v(d, div_x + 28, cy + 76, 36, subtitle, f_sub, (*ED_MUTED, int(235 * alpha_f)))

        d.line([(bx + 36, cy + 134), (bx + bw - 36, cy + 134)], fill=(*ED_HAIRLINE, int(140 * alpha_f)), width=1)

        grid_w = bw - 88
        cell_w = grid_w // cols
        cell_h = 122 if is_wide else 128
        start_gx = bx + 44
        start_gy = cy + 146

        for k in range(total_n):
            r_i = k // cols
            c_i = k % cols
            ix = start_gx + c_i * cell_w + (cell_w - icon_sz) // 2
            iy = start_gy + r_i * cell_h + (cell_h - icon_sz) // 2

            is_lit = k < lit_now
            ic = icon_lit if is_lit else icon_dim
            local_age = lit_float - k
            if is_lit and 0.0 <= local_age < 0.85:
                pop = 1.0 + 0.14 * math.sin(min(1.0, local_age / 0.85) * math.pi)
                psz = int(icon_sz * pop)
                ic_pop = ic.resize((psz, psz), Image.Resampling.BICUBIC)
                ov.alpha_composite(ic_pop, dest=(ix - (psz - icon_sz) // 2, iy - (psz - icon_sz) // 2))
            else:
                ov.alpha_composite(ic, dest=(ix, iy))

        if alpha_f < 0.999:
            r, g, b, a = ov.split()
            a = a.point(lambda px: int(px * alpha_f))
            ov = Image.merge("RGBA", (r, g, b, a))

        yield Image.alpha_composite(frame, ov)


# ==============================================================================
# MODE 4: BROADCAST EDITORIAL PROPORTIONAL BAR COMPARISON (`versus_split`)
# ==============================================================================
def _iter_versus_split(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    """
    FT / Economist / WSJ proportional zero-baseline horizontal bar comparison plate:
      - Zero twin neon KPI cards! Renders on one architectural translucent warm-obsidian plate (`radius=2`).
      - Bars encode real numeric proportion cleanly (`20%` bar is literally 50% width of `40%` bar).
      - Strictly <= 1 Hero Accent (`ED_RUST` risk when higher_is_worse=True else `ED_BRASS`) + Neutral Warm Stone (`ED_STONE_BAR`) benchmark.
    """
    spec = normalize_kinetic_overlay_spec(spec)
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv

    l_tag = (spec.get("left_tag") or "").upper()
    l_val = float(spec.get("left_val") if spec.get("left_val") is not None else 0.0)
    l_dec = int(spec.get("left_decimals", 1))
    l_pre = spec.get("left_prefix", "")
    l_suf = spec.get("left_suffix", "")
    l_sub = str(spec.get("left_sub") or "").strip()

    r_tag = (spec.get("right_tag") or "").upper()
    r_val = float(spec.get("right_val") if spec.get("right_val") is not None else 0.0)
    r_dec = int(spec.get("right_decimals", 1))
    r_pre = spec.get("right_prefix", "")
    r_suf = spec.get("right_suffix", "")
    r_sub = str(spec.get("right_sub") or "").strip()
    target_market = str(spec.get("target_market") or "vi").strip().lower()
    higher_is_worse = bool(spec.get("higher_is_worse"))
    _def_kicker = (
        "データ比較"
        if target_market == "ja"
        else (
            "데이터 비교"
            if target_market == "ko"
            else ("PORÓWNANIE" if target_market == "pl" else ("VERGLEICH" if target_market == "de" else ("ĐỐI CHIẾU TỶ LỆ" if target_market == "vi" else "COMPARISON")))
        )
    )
    kicker = (spec.get("kicker") or _def_kicker).upper()
    source_note = str(spec.get("source") or "").strip()

    final_l = _fmt_vn_num(l_val, decimals=l_dec, prefix=l_pre, suffix=l_suf, target_market=target_market)
    final_r = _fmt_vn_num(r_val, decimals=r_dec, prefix=r_pre, suffix=r_suf, target_market=target_market)

    abs_l = abs(l_val)
    abs_r = abs(r_val)
    scale_max = max(abs_l, abs_r, 1e-6)
    ratio_badge = ""
    same_unit = (str(l_pre).strip() == str(r_pre).strip()) and (str(l_suf).strip() == str(r_suf).strip())
    if spec.get("show_ratio", True) and same_unit and min(abs_l, abs_r) > 0:
        mul = max(abs_l, abs_r) / min(abs_l, abs_r)
        if mul >= 1.25:
            if target_market == "ja":
                mul_num = _fmt_vn_num(mul, decimals=1, suffix="", target_market=target_market)
                ratio_badge = f"約{mul_num}倍"
            elif target_market == "vi":
                mul_str = _fmt_vn_num(mul, decimals=1, suffix="x", target_market=target_market)
                ratio_badge = f"GẤP {mul_str}"
            else:
                ratio_badge = _fmt_vn_num(mul, decimals=1, suffix="x", target_market=target_market)

    # Single Hero Accent + Neutral Warm Stone Benchmark (zero neon green/red duality)
    hero_accent = ED_RUST if higher_is_worse else ED_BRASS
    l_is_primary = abs_l >= abs_r
    l_bar_col = hero_accent if l_is_primary else ED_STONE_BAR
    r_bar_col = hero_accent if not l_is_primary else ED_STONE_BAR

    # Broadcast safe-zone plate dimensions (unified high-contrast Design System for 16:9 TV & 9:16 Mobile)
    plate_w = 1180 if is_wide else 980
    pad_x = 46 if is_wide else 40
    px = (cw_canv - plate_w) // 2
    inner_w = plate_w - pad_x * 2

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    f_kick = _fit_font_to_width(dummy, "display_eb" if target_market == "ja" else "mono", kicker or "A", 26 if is_wide else 28, 16, inner_w - 160)
    f_ratio = _load_font("display_eb" if target_market == "ja" else "mono", 24)
    f_tag = _fit_font_to_width(dummy, "display_eb", (l_tag if len(l_tag) >= len(r_tag) else r_tag) or "A", 34 if is_wide else 36, 22, int(inner_w * 0.62))
    f_sub = _fit_font_to_width(dummy, "sans", (l_sub if len(l_sub) >= len(r_sub) else r_sub) or "A", 25 if is_wide else 26, 18, int(inner_w * 0.55))
    f_val = _fit_font_to_width(dummy, "display_black" if target_market == "ja" else "mono", final_l if len(final_l) >= len(final_r) else final_r, 52 if is_wide else 54, 32, 260)

    val_col_w = max(
        dummy.textbbox((0, 0), final_l, font=f_val)[2],
        dummy.textbbox((0, 0), final_r, font=f_val)[2],
    ) + 28
    track_w = max(240, inner_w - val_col_w)

    head_h = 64 if is_wide else 68
    row_gap = 36 if is_wide else 40
    bar_h = 56 if is_wide else 62
    row_h = (50 if is_wide else 54) + bar_h + 14
    foot_h = 34 if source_note else 24
    plate_h = 28 + head_h + 26 + row_h * 2 + row_gap + foot_h
    py = max(160, (ch_canv - plate_h) // 2 - 20) if is_wide else max(380, (ch_canv - plate_h) // 2 - 80)

    rows_data = [
        (l_tag, l_sub, abs_l, l_val, l_dec, l_pre, l_suf, l_bar_col, 0.08, True if l_is_primary else False),
        (r_tag, r_sub, abs_r, r_val, r_dec, r_pre, r_suf, r_bar_col, 0.30, False if l_is_primary else True),
    ]

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0
        p_in = _ease_out_cubic(t / 0.25)

        ov = Image.new("RGBA", (cw_canv, ch_canv), (21, 28, 40, int(238 * p_in * fade_out)))
        d = ImageDraw.Draw(ov)

        if p_in > 0.01:
            cy = py + int((1.0 - p_in) * 22)
            ap = int(248 * p_in * fade_out)

            # Unified Navy Slate plate with crisp bright border (identical across 16:9 & 9:16)
            d.rounded_rectangle(
                [px, cy, px + plate_w, cy + plate_h],
                radius=6,
                fill=(34, 43, 59, ap),
                outline=(108, 126, 154, int(235 * p_in * fade_out)),
                width=2,
            )
            # Top editorial rule in single hero accent
            d.rectangle(
                [px, cy, px + plate_w, cy + 6],
                fill=(*hero_accent, int(255 * p_in * fade_out)),
            )

            # Editorial Masthead
            hx = px + pad_x
            hy = cy + 24
            _draw_centered_v(d, hx, hy, 44, kicker, f_kick, (*hero_accent, int(255 * p_in * fade_out)))
            if ratio_badge:
                rbb = d.textbbox((0, 0), ratio_badge, font=f_ratio)
                rw = (rbb[2] - rbb[0]) + 24
                rx = px + plate_w - pad_x - rw
                d.rounded_rectangle(
                    [rx, hy + 2, rx + rw, hy + 36],
                    radius=2,
                    fill=(*hero_accent, int(235 * p_in * fade_out)),
                )
                _draw_centered_v(d, rx, hy + 2, 34, ratio_badge, f_ratio, (*ED_OBSIDIAN, int(255 * p_in * fade_out)), center_x_in_w=rw)

            rule_y = hy + head_h - 6
            d.line(
                [(hx, rule_y), (px + plate_w - pad_x, rule_y)],
                fill=(*ED_HAIRLINE, int(185 * p_in * fade_out)),
                width=1,
            )

            # Zero-baseline axis & 50%/100% subtle vertical benchmark ticks
            bars_top = rule_y + 18
            bars_bot = bars_top + row_h * 2 + row_gap - 10
            for frac in (0.0, 0.5, 1.0):
                tx_tick = hx + int(track_w * frac)
                col_tick = (*ED_IVORY, int(125 * p_in * fade_out)) if frac == 0.0 else (*ED_HAIRLINE, int(90 * p_in * fade_out))
                d.line([(tx_tick, bars_top), (tx_tick, bars_bot)], fill=col_tick, width=1)

            # Staggered proportional horizontal bars
            for r_idx, (tag_s, sub_s, abs_v, raw_v, dec_i, pre_s, suf_s, b_col, delay_s, is_hero) in enumerate(rows_data):
                p_row = _ease_out_cubic((t - delay_s) / 0.24)
                p_bar = _ease_out_quart((t - delay_s - 0.04) / 0.65)
                if p_row <= 0.01:
                    continue
                ry = bars_top + r_idx * (row_h + row_gap)
                al_r = int(255 * p_row * fade_out)

                # Category label left + sub-caption right of baseline
                b_tag = _draw_centered_v(d, hx + 10, ry, 34, tag_s, f_tag, (*ED_IVORY, al_r))
                if sub_s:
                    _draw_centered_v(d, b_tag[2] + 16, ry + 2, 32, sub_s, f_sub, (*ED_MUTED, int(230 * p_row * fade_out)))

                # Bar track background (bare surface trough) + proportional solid bar
                by0 = ry + 40
                d.rectangle(
                    [hx + 1, by0, hx + track_w, by0 + bar_h],
                    fill=(*ED_SURFACE, int(190 * p_row * fade_out)),
                )
                target_w = max(8, int(round(track_w * (abs_v / scale_max))))
                cur_w = max(4, int(round(target_w * p_bar)))
                d.rectangle(
                    [hx + 1, by0, hx + cur_w, by0 + bar_h],
                    fill=(*b_col, int(248 * p_row * fade_out)),
                )

                cur_num = raw_v if is_calendar_year(raw_v, dec_i, pre_s, suf_s) else raw_v * p_bar
                num_txt = _fmt_vn_num(cur_num, decimals=dec_i, prefix=pre_s, suffix=suf_s, target_market=target_market)
                num_col = (*hero_accent, al_r) if is_hero else (*ED_IVORY, al_r)
                _draw_centered_v(d, hx + cur_w + 16, by0, bar_h, num_txt, f_val, num_col)

            if source_note:
                _draw_centered_v(
                    d,
                    hx,
                    cy + plate_h - 32,
                    24,
                    source_note,
                    f_ratio,
                    (*ED_MUTED, int(200 * p_in * fade_out)),
                )

        yield ov


# ==============================================================================
# MODE 5: KINETIC STUDIOS MINIMAL RETICLE STAT (`reticle_stat` — [ 69,3° ])
# ==============================================================================
def _iter_reticle_stat(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    """
    Minimalist corner-reticle HUD (aspect-native for BOTH 1920x1080 and 1080x1920):
      - ZERO rectangular dark stripe blocking the footage!
      - 4 golden corner reticle brackets [   ] locking inward around 1 oversized yellow stat
      - Crisp frosted pill underneath, auto-sized to stay inside broadcast safe-zone.
    """
    spec = normalize_kinetic_overlay_spec(spec)
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv
    cx = cw_canv // 2

    label = (spec.get("label") or "").upper()
    display_text = spec.get("display_text")
    prefix = spec.get("prefix", "")
    suffix = spec.get("suffix", "")
    target_val = float(spec.get("target_value") if spec.get("target_value") is not None else 0.0)
    start_val = float(spec.get("start_value", 0.0))
    decimals = int(spec.get("decimals", 1))
    target_market = str(spec.get("target_market") or "vi").strip().lower()
    default_cy = 270 if is_wide else 470
    cy = int(spec.get("center_y", default_cy))
    if is_wide and cy > 680:
        cy = default_cy
    gold = tuple(spec.get("accent_rgb") or ED_BRASS)

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    ref_str = str(display_text) if display_text else _fmt_vn_num(target_val, decimals=decimals, prefix=prefix, suffix=suffix, target_market=target_market)
    max_num_w = int(cw_canv * (0.64 if is_wide else 0.76))
    start_fs = int(spec.get("font_size", 76 if is_wide else 78))
    f_num = _fit_font_to_width(dummy, "mono", ref_str, start_fs, 36, max_num_w)
    f_lbl = _fit_font_to_width(dummy, "mono", label or "A", 24 if is_wide else 22, 15, int(cw_canv * 0.76))

    nb = dummy.textbbox((0, 0), ref_str, font=f_num)
    lb = dummy.textbbox((0, 0), label, font=f_lbl) if label else (0, 0, 0, 0)
    box_w = min(cw_canv - 120, max(360, (nb[2] - nb[0]) + 84, (lb[2] - lb[0]) + 84))
    box_h = max(116, (nb[3] - nb[1]) + 46 + (48 if label else 14))

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.20) if rem < 0.20 else 1.0
        p_in = _ease_out_cubic(t / 0.24)
        alpha_f = p_in * fade_out

        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        if alpha_f > 0.01:
            x0 = cx - box_w // 2
            y0 = cy - box_h // 2 + int((1.0 - p_in) * 18)
            x1 = x0 + box_w
            y1 = y0 + box_h
            a_int = int(255 * alpha_f)

            d.rounded_rectangle(
                [x0, y0, x1, y1],
                radius=2,
                fill=(*ED_OBSIDIAN, int(222 * alpha_f)),
                outline=(*ED_HAIRLINE, int(195 * alpha_f)),
                width=1,
            )
            d.rectangle([x0, y0, x0 + 6, y1], fill=(*gold, a_int))

            if display_text:
                cur_str = str(display_text).replace("→", "-")
            else:
                p_cnt = _ease_out_quart(t / 0.90)
                val_now = start_val + (target_val - start_val) * p_cnt
                if is_calendar_year(target_val, decimals, prefix, suffix):
                    val_now = target_val
                cur_str = _fmt_vn_num(val_now, decimals=decimals, prefix=prefix, suffix=suffix, target_market=target_market)

            val_h = box_h - (52 if label else 12)
            _draw_centered_v(d, x0 + 16, y0 + 8, val_h, cur_str, f_num, (*gold, a_int), center_x_in_w=box_w - 24)

            if label:
                ly0 = y0 + val_h + 6
                d.line([(x0 + 28, ly0 - 2), (x1 - 24, ly0 - 2)], fill=(*ED_HAIRLINE, int(145 * alpha_f)), width=1)
                _draw_centered_v(d, x0 + 16, ly0, 42, label, f_lbl, (*ED_IVORY, int(238 * alpha_f)), center_x_in_w=box_w - 24)

        yield ov


# ==============================================================================
# MODE 6: KINETIC STUDIOS RED TARGET RING (`target_circle`)
# ==============================================================================
def _iter_target_circle(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    cw_canv, ch_canv = canvas_size
    cx = int(spec.get("cx", cw_canv // 2))
    cy = int(spec.get("cy", ch_canv // 2))
    rx = int(spec.get("rx", 190))
    ry = int(spec.get("ry", 125))
    tag = (spec.get("tag") or "").upper()
    f_tag = _load_font("condensed", 34)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0
        sweep = _ease_out_cubic(t / 0.42) * 360.0
        pulse = 1.0 + 0.03 * math.sin(t * 7.0)
        crx = int(rx * pulse)
        cry = int(ry * pulse)

        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)
        bbox = [cx - crx, cy - cry, cx + crx, cy + cry]
        if sweep > 2.0:
            glow = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
            ImageDraw.Draw(glow).arc(bbox, start=-90, end=-90 + sweep, fill=(255, 68, 56, int(150 * fade_out)), width=18)
            glow = glow.filter(ImageFilter.GaussianBlur(radius=8))
            ov = Image.alpha_composite(ov, glow)
            d = ImageDraw.Draw(ov)
            d.arc(bbox, start=-90, end=-90 + sweep, fill=(255, 82, 68, int(250 * fade_out)), width=8)

        if tag and t > 0.20:
            p_t = _ease_out_cubic((t - 0.20) / 0.22) * fade_out
            tb = d.textbbox((0, 0), tag, font=f_tag, stroke_width=5)
            tw = tb[2] - tb[0]
            d.text(
                (cx - tw // 2, cy - cry - 54),
                tag,
                font=f_tag,
                fill=(255, 224, 64, int(255 * p_t)),
                stroke_width=5,
                stroke_fill=(0, 0, 0, int(240 * p_t)),
            )
        yield ov


def _draw_vexr_badge(
    ov: Image.Image,
    top_label: str,
    bot_value: str,
    x0: int = 56,
    y0: int = 210,
    p_top: float = 1.0,
    p_bot: float = 1.0,
    fade_out: float = 1.0,
) -> None:
    """
    Renders VEXR-style architectural two-tone stacked upper-left spec pill:
      - Top bar: Solid crisp white (#FAFBFC) + matte black Be Vietnam Pro Black label
      - Bottom bar: Solid obsidian black (#0B0E13) flush underneath + crisp white metric
      - Left-to-right broadcast Chyron wipe reveal + subtle drop shadow for bright-sky separation
    """
    f_top = _load_font("display_black", 26, text=top_label)
    f_bot = _load_font("display_black", 40, text=bot_value)
    dummy = ImageDraw.Draw(ov)

    tb_top = dummy.textbbox((0, 0), top_label, font=f_top)
    tw_top = tb_top[2] - tb_top[0]
    w_top = tw_top + 32
    h_top = 46

    tb_bot = dummy.textbbox((0, 0), bot_value, font=f_bot)
    tw_bot = tb_bot[2] - tb_bot[0]
    w_bot = tw_bot + 36
    h_bot = 64

    tile_w = max(w_top, w_bot) + 28
    tile_h = h_top + h_bot + 28
    pad = 12

    # Soft outer shadow so the white top bar stays crisp even against white sky/smoke
    sh = Image.new("RGBA", (tile_w, tile_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    if p_top > 0.02:
        cw_t = max(2, int(w_top * p_top))
        sd.rectangle([pad, pad + 3, pad + cw_t, pad + h_top + 3], fill=(0, 0, 0, int(95 * fade_out)))
    if p_bot > 0.02:
        cw_b = max(2, int(w_bot * p_bot))
        sd.rectangle([pad, pad + h_top + 3, pad + cw_b, pad + h_top + h_bot + 4], fill=(0, 0, 0, int(115 * fade_out)))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=5))
    ov.alpha_composite(sh, dest=(max(0, x0 - pad), max(0, y0 - pad)))

    # Top bar (White box + Black uppercase category) with horizontal Chyron wipe
    if p_top > 0.02:
        top_full = Image.new("RGBA", (w_top, h_top), (250, 251, 253, int(248 * fade_out)))
        td = ImageDraw.Draw(top_full)
        _draw_centered_v(td, 16, 0, h_top, top_label, f_top, (11, 14, 19, int(255 * fade_out)))
        cw_t = max(1, int(round(w_top * p_top)))
        ov.alpha_composite(top_full.crop((0, 0, cw_t, h_top)), dest=(x0, y0))

    # Bottom bar (Obsidian black box + White uppercase metric) flush underneath
    if p_bot > 0.02:
        bot_full = Image.new("RGBA", (w_bot, h_bot), (11, 14, 19, int(244 * fade_out)))
        bd = ImageDraw.Draw(bot_full)
        _draw_centered_v(bd, 18, 0, h_bot, bot_value, f_bot, (255, 255, 255, int(255 * fade_out)))
        cw_b = max(1, int(round(w_bot * p_bot)))
        ov.alpha_composite(bot_full.crop((0, 0, cw_b, h_bot)), dest=(x0, y0 + h_top))


def _iter_vexr_stat(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    """
    MODE 8: VEXR Upper-Left Two-Tone Spec Pill (`vexr_stat`).
    Unobstructed cinema frame (zero center/bottom clutter), high-contrast monochrome stacked bars.
    Supports fixed `display_text` OR smooth tick-up counter (`start_value` -> `target_value`).
    """
    spec = normalize_kinetic_overlay_spec(spec)
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv

    top_label = (spec.get("label") or "THÔNG SỐ").upper()
    display_text = spec.get("display_text")
    start_val = float(spec.get("start_value", 0.0))
    target_val = float(spec.get("target_value") if spec.get("target_value") is not None else 0.0)
    decimals = int(spec.get("decimals", 0))
    prefix = str(spec.get("prefix", ""))
    suffix = str(spec.get("suffix", ""))
    x0 = int(spec.get("x", 64 if is_wide else 56))
    y0 = int(spec.get("y", 118 if is_wide else 210))

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.20) if rem < 0.20 else 1.0
        p_top = _ease_out_cubic(t / 0.18)
        p_bot = _ease_out_cubic(max(0.0, t - 0.05) / 0.19)

        if display_text:
            cur_val = str(display_text).upper()
        else:
            p_cnt = _ease_out_quart(max(0.0, t - 0.06) / 0.78)
            val_now = start_val + (target_val - start_val) * p_cnt
            cur_val = _fmt_vn_num(val_now, decimals=decimals, prefix=prefix, suffix=suffix).upper()

        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        _draw_vexr_badge(ov, top_label, cur_val, x0=x0, y0=y0, p_top=p_top, p_bot=p_bot, fade_out=fade_out)
        yield ov


# ==============================================================================
# MODE 7: TRANSLUCENT BALLISTIC SALVO ARCS OVER REAL FOOTAGE (`salvo_arcs`)
# ==============================================================================
def _iter_salvo_arcs(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[Image.Image]:
    """
    Draws staggered multi-angle ballistic trajectories directly OVER real field/range footage
    (100% transparent RGBA, ZERO black cartoon background!) converging onto a real target point.
    """
    cw_canv, ch_canv = canvas_size
    is_wide = cw_canv > ch_canv
    sx = int(spec.get("start_x", 240 if is_wide else 130))
    sy = int(spec.get("start_y", 760 if is_wide else 1120))
    tx = int(spec.get("target_x", 1480 if is_wide else 760))
    ty = int(spec.get("target_y", 640 if is_wide else 910))
    label = (spec.get("label") or "HỘI TỤ ĐỒNG LOẠT // 40 KM").upper()
    f_lbl = _load_font("condensed", 30)
    f_ang = _load_font("mono", 28)

    total_dur = max(1.6, n_frames / fps)
    t_hit = max(1.1, total_dur * 0.72)
    # 4 staggered arcs (high steep arc launched first -> flatter fast arcs catch up at t_hit)
    arcs = (
        [
            (0.06, -40, "68°"),
            (0.24 * t_hit, 120, "56°"),
            (0.42 * t_hit, 280, "45°"),
            (0.58 * t_hit, 420, "35°"),
        ]
        if is_wide
        else [
            (0.06, -120, "68°"),
            (0.24 * t_hit, 120, "56°"),
            (0.42 * t_hit, 330, "45°"),
            (0.58 * t_hit, 510, "35°"),
        ]
    )
    vig = _make_soft_vignette_band(y_center=580, band_h=520, max_alpha=64, canvas_size=canvas_size)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.22) if rem < 0.22 else 1.0

        frame = vig.copy()
        ov = Image.new("RGBA", (cw_canv, ch_canv), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        # Upper-left VEXR two-tone spec badge (unified across all tactical shots!)
        p_in = _ease_out_cubic(t / 0.25) * fade_out
        top_lbl = (spec.get("top_label") or "TẦM BẮN HỘI TỤ").upper()
        p_top = _ease_out_cubic(t / 0.18)
        p_bot = _ease_out_cubic(max(0.0, t - 0.05) / 0.19)
        _draw_vexr_badge(
            ov, top_lbl, label, x0=64 if is_wide else 56, y0=118 if is_wide else 210, p_top=p_top, p_bot=p_bot, fade_out=fade_out
        )
        d = ImageDraw.Draw(ov)

        # Target ring on real landscape
        d.ellipse([tx - 58, ty - 24, tx + 58, ty + 24], outline=(255, 78, 62, int(235 * p_in)), width=5)
        d.ellipse([tx - 12, ty - 5, tx + 12, ty + 5], fill=(255, 92, 72, int(245 * p_in)))

        for t_fire, ctrl_y, ang_txt in arcs:
            if t < t_fire:
                continue
            prog = min(1.0, (t - t_fire) / max(0.18, t_hit - t_fire))
            pts = []
            n_seg = max(2, int(prog * 64))
            for k in range(n_seg + 1):
                u = k / 64.0
                px = (1 - u) ** 2 * sx + 2 * (1 - u) * u * ((sx + tx) * 0.48) + u ** 2 * tx
                py = (1 - u) ** 2 * sy + 2 * (1 - u) * u * ctrl_y + u ** 2 * ty
                pts.append((px, py))
            if len(pts) >= 2:
                # Dark contrast under-stroke + bright gold trajectory arc so it reads clearly on bright snow/sky!
                d.line(pts, fill=(8, 12, 16, int(190 * fade_out)), width=9)
                d.line(pts, fill=(255, 224, 68, int(240 * fade_out)), width=5)
                mx, my = pts[min(len(pts) - 1, 16)]
                if prog > 0.25:
                    d.text((mx - 24, my - 34), ang_txt, font=f_ang, fill=(255, 244, 180, int(235 * fade_out)), stroke_width=4, stroke_fill=(0, 0, 0, int(220 * fade_out)))
                hx, hy = pts[-1]
                if prog < 1.0:
                    d.ellipse([hx - 10, hy - 10, hx + 10, hy + 10], fill=(255, 250, 210, int(255 * fade_out)), outline=(15, 15, 15, int(220 * fade_out)), width=2)

        # Simultaneous impact shockwave ring over real hillside smoke
        if t >= t_hit:
            dt = t - t_hit
            if dt < 1.2:
                p_imp = _ease_out_cubic(dt / 0.9)
                al_imp = int(250 * max(0.0, 1.0 - dt / 1.1) * fade_out)
                rx_s = int(28 + 165 * p_imp)
                ry_s = int(12 + 68 * p_imp)
                d.ellipse([tx - rx_s, ty - ry_s, tx + rx_s, ty + ry_s], outline=(255, 218, 64, al_imp), width=7)

        yield Image.alpha_composite(frame, ov)


# ==============================================================================
# PROCEDURAL 9:16 3D BALLISTIC RADAR & MRSI CATCH-UP SIMULATION (`mrsi-sim`)
# ==============================================================================
def render_mrsi_radar_simulation(out_mp4: Path) -> Path:
    """
    Renders a 100% original 24.0s (720 frames @ 30fps, 1080x1920) ballistic physics video:
      - 0.0s - 6.0s  (Seg A): 6 sleek 155mm shells with supersonic contrails diving in formation
      - 6.0s - 14.0s (Seg B): 3D perspective polar radar dome — Shell #1 climbs steep at 70 deg to 12 km airliner altitude
      - 14.0s - 24.0s (Seg C): 3D polar radar dome — 6 staggered parabolic arcs (70 deg -> 36 deg) catch up & detonate simultaneously at 40 KM!
    """
    import subprocess

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    fps = 30
    total_dur = 24.0
    n_total = int(total_dur * fps)

    # Pre-bake sky backdrop for Seg A (0..6s)
    ys = np.linspace(0.0, 1.0, 1920, dtype=np.float32)[:, None]
    sky_r = (38 + 78 * ys).astype(np.uint8)
    sky_g = (78 + 104 * ys).astype(np.uint8)
    sky_b = (128 + 88 * ys).astype(np.uint8)
    sky_rgb = np.concatenate([np.repeat(sky_r, 1080, 1)[..., None], np.repeat(sky_g, 1080, 1)[..., None], np.repeat(sky_b, 1080, 1)[..., None]], axis=2)
    sky_base = Image.fromarray(sky_rgb, mode="RGB")

    # Pre-bake 3D perspective polar radar dome for Seg B & C (6..24s)
    radar_bg = Image.new("RGB", (1080, 1920), (8, 11, 10))
    rd = ImageDraw.Draw(radar_bg, "RGBA")
    # Horizon glow around y=1080
    yg = np.arange(1920, dtype=np.float32)[:, None]
    ground_mask = yg >= 1040
    g_prog = np.clip((yg - 1040) / 880.0, 0.0, 1.0)
    rad_arr = np.zeros((1920, 1080, 3), dtype=np.uint8)
    rad_arr[:, :, 0] = np.where(ground_mask, (22 + 24 * (1 - g_prog)).astype(np.uint8), (6 + 12 * np.exp(-((yg - 1040) / 180.0) ** 2)).astype(np.uint8))
    rad_arr[:, :, 1] = np.where(ground_mask, (28 + 30 * (1 - g_prog)).astype(np.uint8), (9 + 16 * np.exp(-((yg - 1040) / 180.0) ** 2)).astype(np.uint8))
    rad_arr[:, :, 2] = np.where(ground_mask, (20 + 22 * (1 - g_prog)).astype(np.uint8), (8 + 13 * np.exp(-((yg - 1040) / 180.0) ** 2)).astype(np.uint8))
    radar_bg = Image.fromarray(rad_arr, mode="RGB")
    rd = ImageDraw.Draw(radar_bg, "RGBA")

    # Foreshortened concentric radar ellipses + radial spokes centered at (540, 1290)
    rcx, rcy = 540, 1290
    for r_i in range(1, 11):
        rx = r_i * 98
        ry = int(r_i * 34)
        alpha_g = 115 if r_i % 2 == 0 else 65
        rd.ellipse([rcx - rx, rcy - ry, rcx + rx, rcy + ry], outline=(168, 192, 165, alpha_g), width=2)
    for ang_deg in range(0, 360, 20):
        rad = math.radians(ang_deg)
        x_end = int(rcx + math.cos(rad) * 1100)
        y_end = int(rcy + math.sin(rad) * 380)
        rd.line([(rcx, rcy), (x_end, y_end)], fill=(155, 178, 152, 62), width=2)

    from hw_accel import video_encode_args

    f_tag = _load_font("condensed", 34)
    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1920", "-r", str(fps), "-i", "-",
        *video_encode_args(crf=18, cpu_preset="fast", faststart=True),
        str(out_mp4.resolve()),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    # 6 shell offsets for Seg A (0..6s)
    shell_offsets = [(-220, -60), (20, -170), (250, -95), (-95, 115), (145, 70), (55, 255)]

    for f_i in range(n_total):
        t = f_i / fps
        if t < 6.0:
            # SEG A: 6 155mm shells streaking downward in formation with supersonic vapor trails
            im = sky_base.convert("RGBA")
            d = ImageDraw.Draw(im, "RGBA")
            drift_y = int((t / 6.0) * 140) - 70
            drift_x = int((t / 6.0) * -60) + 30
            for s_idx, (ox, oy) in enumerate(shell_offsets):
                wobble = int(5.0 * math.sin(t * 4.2 + s_idx * 1.3))
                sx = 540 + ox + drift_x + wobble
                sy = 880 + oy + drift_y
                # Supersonic white vapor trail angled up-right (26 deg)
                dx_u, dy_u = 0.42, -0.91
                for step_k in range(1, 18):
                    tx0 = sx + dx_u * (step_k * 16)
                    ty0 = sy + dy_u * (step_k * 16)
                    tx1 = sx + dx_u * ((step_k + 1) * 16)
                    ty1 = sy + dy_u * ((step_k + 1) * 16)
                    al = int(175 * (1.0 - step_k / 18.0) ** 1.6)
                    d.line([(tx0, ty0), (tx1, ty1)], fill=(242, 248, 255, al), width=max(2, 20 - step_k))
                # Olive-drab 155mm projectile body + brass band + silver fuze
                ang = math.radians(25)
                ca, sa = math.cos(ang), math.sin(ang)
                def rot_pt(px: float, py: float) -> tuple[float, float]:
                    return (sx + px * ca - py * sa, sy + px * sa + py * ca)
                body = [rot_pt(0, 48), rot_pt(16, 12), rot_pt(17, -42), rot_pt(-17, -42), rot_pt(-16, 12)]
                nose = [rot_pt(0, 66), rot_pt(10, 38), rot_pt(-10, 38)]
                d.polygon(body, fill=(92, 108, 72, 255), outline=(28, 34, 22, 255))
                d.polygon(nose, fill=(215, 220, 225, 255), outline=(40, 45, 50, 255))
                d.line([rot_pt(-17, -24), rot_pt(17, -24)], fill=(218, 152, 54, 255), width=6)
            rgb_out = im.convert("RGB")

        elif t < 14.0:
            # SEG B: High 70-deg shot climbing to 12 km airliner ceiling on 3D polar radar dome
            lt = t - 6.0
            im = radar_bg.convert("RGBA")
            d = ImageDraw.Draw(im, "RGBA")
            gx, gy = 175, 1265
            # Draw sleek Archer 6x6 silhouette at gx, gy (barrel raised 70 deg!)
            d.rounded_rectangle([gx - 52, gy - 16, gx + 42, gy + 8], radius=4, fill=(96, 114, 88, 255))
            d.line([(gx + 10, gy - 12), (gx + 38, gy - 88)], fill=(175, 195, 165, 255), width=7)

            # Commercial airliner reference line at y=520 (11-12 km ceiling)
            d.line([(120, 545), (960, 545)], fill=(180, 210, 235, 75), width=2)
            ax = int(820 - lt * 48)
            d.polygon([(ax - 28, 545), (ax + 24, 545), (ax + 34, 537), (ax + 12, 542), (ax - 4, 526), (ax - 12, 542)], fill=(225, 238, 250, 195))

            # High ballistic parabola from (gx+38, gy-88) -> peak (535, 430) -> target (895, 1265)
            p = min(1.0, lt / 6.8)
            pts_arc = []
            steps = max(2, int(p * 90))
            for k in range(steps + 1):
                u = (k / 90.0)
                px = (1 - u) ** 2 * (gx + 38) + 2 * (1 - u) * u * 535 + u ** 2 * 895
                py = (1 - u) ** 2 * (gy - 88) + 2 * (1 - u) * u * (-380) + u ** 2 * 1265
                pts_arc.append((px, py))
            if len(pts_arc) >= 2:
                d.line(pts_arc, fill=(255, 232, 120, 235), width=6)
                hx, hy = pts_arc[-1]
                d.ellipse([hx - 10, hy - 10, hx + 10, hy + 10], fill=(255, 245, 180, 255))
            rgb_out = im.convert("RGB")

        else:
            # SEG C: 6 staggered MRSI parabolic arcs catching up & hitting 40 KM target at EXACT same instant!
            lt = t - 14.0
            im = radar_bg.convert("RGBA")
            d = ImageDraw.Draw(im, "RGBA")
            gx, gy = 150, 1275
            tx_t, ty_t = 885, 1275

            # Glowing red target ring at 40 KM
            d.ellipse([tx_t - 46, ty_t - 18, tx_t + 46, ty_t + 18], outline=(255, 82, 64, 235), width=5)
            d.ellipse([tx_t - 12, ty_t - 5, tx_t + 12, ty_t + 5], fill=(255, 95, 72, 240))
            d.text((tx_t - 48, ty_t + 28), "40 KM", font=f_tag, fill=(255, 225, 85, 245), stroke_width=4, stroke_fill=(0, 0, 0, 230))

            # 6 shells: launch times staggered, ALL impact at t_hit = 6.8s!
            t_hit = 6.8
            arcs_cfg = [
                (0.15, -360),
                (1.10, -140),
                (2.00, 70),
                (2.85, 260),
                (3.65, 430),
                (4.40, 580),
            ]
            # Barrel angle lowers as shells fire
            cur_ang_deg = 70.0
            for t_fire, _ in arcs_cfg:
                if lt >= t_fire:
                    cur_ang_deg -= 5.8
            ang_r = math.radians(cur_ang_deg)
            d.rounded_rectangle([gx - 50, gy - 16, gx + 40, gy + 8], radius=4, fill=(96, 114, 88, 255))
            bx_tip = gx + 12 + math.cos(ang_r) * 74
            by_tip = gy - 12 - math.sin(ang_r) * 74
            d.line([(gx + 12, gy - 12), (bx_tip, by_tip)], fill=(185, 205, 175, 255), width=7)

            for s_i, (t_fire, ctrl_y) in enumerate(arcs_cfg):
                if lt < t_fire:
                    continue
                prog = min(1.0, (lt - t_fire) / max(0.2, t_hit - t_fire))
                pts = []
                n_seg = max(2, int(prog * 70))
                for k in range(n_seg + 1):
                    u = k / 70.0
                    px = (1 - u) ** 2 * (gx + 34) + 2 * (1 - u) * u * 520 + u ** 2 * tx_t
                    py = (1 - u) ** 2 * (gy - 46) + 2 * (1 - u) * u * ctrl_y + u ** 2 * ty_t
                    pts.append((px, py))
                if len(pts) >= 2:
                    d.line(pts, fill=(245, 238, 195, 185), width=4)
                    hx, hy = pts[-1]
                    if prog < 1.0:
                        d.ellipse([hx - 9, hy - 9, hx + 9, hy + 9], fill=(255, 224, 68, 255))

            # Simultaneous 6-shell impact shockwave at lt >= t_hit!
            if lt >= t_hit:
                dt_imp = lt - t_hit
                if dt_imp < 2.4:
                    p_imp = _ease_out_cubic(dt_imp / 1.6)
                    al_imp = int(250 * max(0.0, 1.0 - dt_imp / 2.2))
                    rx_s = int(24 + 240 * p_imp)
                    ry_s = int(10 + 92 * p_imp)
                    d.ellipse([tx_t - rx_s, ty_t - ry_s, tx_t + rx_s, ty_t + ry_s], outline=(255, 210, 75, al_imp), width=7)
                    if dt_imp < 0.55:
                        fl_r = int(95 * (1.0 - dt_imp / 0.55))
                        d.ellipse([tx_t - fl_r, ty_t - fl_r, tx_t + fl_r, ty_t + fl_r], fill=(255, 235, 140, int(235 * (1.0 - dt_imp / 0.55))))
            rgb_out = im.convert("RGB")

        try:
            proc.stdin.write(rgb_out.tobytes())
        except (BrokenPipeError, OSError):
            break

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"mrsi-sim ffmpeg failed ({rc}): {err[-600:]}")

    manifest = {
        "source_type": "generated_ballistic_sim",
        "original_url": f"local_ballistic_sim:{out_mp4.parent.parent.name}",
        "title": "Procedural 9:16 3D Polar Radar & MRSI Ballistic Catch-Up Simulation",
        "uploader": "BanCoTacChien_SimEngine",
        "video_path": str(out_mp4.resolve()),
    }
    (out_mp4.parent / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_mp4


# ==============================================================================
# MODE 8: EDITORIAL CHAPTER TITLE CARD (`chapter_card` — CD Media / Khối Cê / Duong Dia Ly)
# ==============================================================================
def _iter_chapter_card(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw, ch = canvas_size
    is_wide = cw > ch
    style = spec.get("style") or "cd_black"
    _mkt_c = str(spec.get("target_market") or "vi").strip().lower()
    _def_ctitle = (
        "次の章"
        if _mkt_c == "ja"
        else ("KOLEJNA CZĘŚĆ" if _mkt_c == "pl" else ("NÄCHSTER ABSCHNITT" if _mkt_c == "de" else ("PHẦN TIẾP THEO" if _mkt_c == "vi" else "NEXT SECTION")))
    )
    title = (spec.get("title") or _def_ctitle).upper()
    subtitle = (spec.get("subtitle") or "").upper()
    chap_num = (spec.get("chapter_number") or "").upper()
    accent = tuple(spec.get("accent_rgb") or (255, 212, 59))

    # Build static base canvas once per shot
    if style == "blueprint_grid":
        base = Image.new("RGBA", (cw, ch), (11, 18, 32, 255))
        bd = ImageDraw.Draw(base)
        step = 56 if is_wide else 48
        for gx in range(0, cw, step):
            bd.line([(gx, 0), (gx, ch)], fill=(56, 120, 195, 24), width=1)
        for gy in range(0, ch, step):
            bd.line([(0, gy), (cw, gy)], fill=(56, 120, 195, 24), width=1)
        bd.rectangle([0, 0, cw, 8], fill=(accent[0], accent[1], accent[2], 255))
    elif style == "navy_countdown":
        bg_c = tuple(spec.get("bg_rgb") or (20, 26, 92))
        base = Image.new("RGBA", (cw, ch), (bg_c[0], bg_c[1], bg_c[2], 255))
    else:
        # Unified Navy Slate velvet backdrop matching web_graphics & flow_chain (#151C28 -> #232E42)
        yy = np.linspace(-1.0, 1.0, ch, dtype=np.float32)[:, None]
        xx = np.linspace(-1.0, 1.0, cw, dtype=np.float32)[None, :]
        glow = np.exp(-2.0 * (xx * xx + yy * yy))
        arr = np.zeros((ch, cw, 4), dtype=np.uint8)
        arr[:, :, 0] = np.clip(21 + glow * 15, 0, 255).astype(np.uint8)
        arr[:, :, 1] = np.clip(28 + glow * 19, 0, 255).astype(np.uint8)
        arr[:, :, 2] = np.clip(40 + glow * 26, 0, 255).astype(np.uint8)
        arr[:, :, 3] = 255
        base = Image.fromarray(arr, mode="RGBA")

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    max_tw = int(cw * (0.78 if is_wide else 0.86))
    f_title = _fit_font_to_width(dummy, "display_black", title, 76 if is_wide else 62, 38, max_tw)
    title_lines = _wrap_lines_pil(dummy, title, f_title, max_tw, max_lines=2)
    f_sub = _fit_font_to_width(dummy, "sans", subtitle or "A", 34 if is_wide else 28, 20, max_tw)
    sub_lines = _wrap_lines_pil(dummy, subtitle, f_sub, max_tw, max_lines=2) if subtitle else []
    f_num = _load_font("display_black" if _mkt_c == "ja" else "mono", 28 if is_wide else 26)
    f_badge = _load_font("display_black", 46 if is_wide else 42)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.32) if rem < 0.32 else 1.0
        p1 = _ease_out_cubic(t / 0.42)
        p_rule = _ease_out_quart((t - 0.18) / 0.55)
        p2 = _ease_out_cubic((t - 0.38) / 0.45)

        ov = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(ov)

        # Compute total vertical cluster height to center optically
        line_h_t = int(f_title.size * 1.24)
        line_h_s = int(f_sub.size * 1.32) if sub_lines else 0
        num_h = 84 if chap_num else 0
        rule_h = 34 if (sub_lines or style != "navy_countdown") else 12
        total_h = num_h + len(title_lines) * line_h_t + rule_h + len(sub_lines) * line_h_s
        y = (ch - total_h) // 2

        if chap_num:
            a_n = int(255 * p1 * fade_out)
            if style == "navy_countdown":
                r_c = 42
                cx = cw // 2
                cy = y + 36
                d.ellipse([cx - r_c, cy - r_c, cx + r_c, cy + r_c], fill=(208, 34, 42, a_n))
                _draw_centered_v(d, cx - r_c, cy - r_c, r_c * 2, chap_num, f_badge, (255, 255, 255, a_n), center_x_in_w=r_c * 2)
            else:
                if chap_num.isdigit():
                    if _mkt_c == "ja":
                        k_txt = f"第{int(chap_num)}章"
                    elif _mkt_c == "pl":
                        k_txt = f"CZĘŚĆ {chap_num}"
                    elif _mkt_c == "de":
                        k_txt = f"TEIL {chap_num}"
                    elif _mkt_c == "vi":
                        k_txt = f"PHẦN {chap_num}"
                    else:
                        k_txt = f"PART {chap_num}"
                else:
                    k_txt = chap_num
                bb = d.textbbox((0, 0), k_txt, font=f_num)
                kw = bb[2] - bb[0] + 34
                kx = (cw - kw) // 2
                d.rounded_rectangle([kx, y + 6, kx + kw, y + 48], radius=6, fill=(accent[0], accent[1], accent[2], int(235 * p1 * fade_out)))
                _draw_centered_v(d, kx, y + 6, 42, k_txt, f_num, (10, 14, 20, a_n), center_x_in_w=kw)
            y += num_h

        # Main title
        a_t = int(255 * p1 * fade_out)
        dy_t = int((1.0 - p1) * 22)
        for ln in title_lines:
            _draw_centered_v(d, 0, y + dy_t, line_h_t, ln, f_title, (245, 248, 252, a_t), center_x_in_w=cw)
            y += line_h_t

        # Growing hairline accent rule
        if style != "navy_countdown" and p_rule > 0.01:
            rw = int((340 if is_wide else 240) * p_rule)
            rx = (cw - rw) // 2
            ry = y + 14
            d.rounded_rectangle([rx, ry, rx + rw, ry + 4], radius=2, fill=(accent[0], accent[1], accent[2], int(230 * p_rule * fade_out)))
        y += rule_h

        # Subtitle
        if sub_lines and p2 > 0.01:
            a_s = int(218 * p2 * fade_out)
            dy_s = int((1.0 - p2) * 14)
            for ln in sub_lines:
                _draw_centered_v(d, 0, y + dy_s, line_h_s, ln, f_sub, (186, 198, 214, a_s), center_x_in_w=cw)
                y += line_h_s

        yield Image.alpha_composite(base, ov)


# ==============================================================================
# MODE 9: BATTLECRY MODULAR DOSSIER PROFILE CARD (`dossier_profile`)
# ==============================================================================
def _iter_dossier_profile(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw, ch = canvas_size
    is_wide = cw > ch

    name = (spec.get("name") or "NHÂN VẬT").replace("★", " SAO").upper()
    role = str(spec.get("role") or "").replace("★", " SAO")
    thesis = str(spec.get("thesis") or "").replace("★", " SAO")
    image_path = spec.get("image_path") or ""
    accent = tuple(spec.get("accent_rgb") or ED_RUST)
    dim_backdrop = bool(spec.get("dim_backdrop", True))

    av_size = (340, 340) if is_wide else (300, 300)
    portrait = _load_rounded_portrait(image_path, av_size, radius=4)
    if portrait is None:
        # Clean editorial monogram dossier badge fallback
        portrait = Image.new("RGBA", av_size, (0, 0, 0, 0))
        pd = ImageDraw.Draw(portrait)
        pd.rounded_rectangle([0, 0, av_size[0] - 1, av_size[1] - 1], radius=4, fill=(ED_SURFACE[0], ED_SURFACE[1], ED_SURFACE[2], 238), outline=(ED_HAIRLINE[0], ED_HAIRLINE[1], ED_HAIRLINE[2], 220), width=2)
        initials = "".join(w[0] for w in name.split()[:2] if w) or "ID"
        f_ini = _load_font("display_black", 116)
        _draw_centered_v(pd, 0, 0, av_size[1], initials, f_ini, (accent[0], accent[1], accent[2], 245), center_x_in_w=av_size[0])
    else:
        pd = ImageDraw.Draw(portrait)
        pd.rounded_rectangle([1, 1, av_size[0] - 2, av_size[1] - 2], radius=4, outline=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], 200), width=2)

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    right_max_w = (960 if is_wide else 880)
    f_name = _fit_font_to_width(dummy, "display_black", name, 54 if is_wide else 46, 30, right_max_w)
    f_role = _fit_font_to_width(dummy, "sans", role or "A", 30 if is_wide else 26, 18, right_max_w - 44)
    f_thesis = _load_font("sans", 28 if is_wide else 26)
    thesis_lines = _wrap_lines_pil(dummy, thesis, f_thesis, right_max_w - 48, max_lines=3) if thesis else []

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.24) if rem < 0.24 else 1.0
        p_bg = _ease_out_cubic(t / 0.22)
        p_av = _ease_out_cubic(t / 0.30)
        p_tx = _ease_out_cubic((t - 0.14) / 0.32)
        p_th = _ease_out_cubic((t - 0.30) / 0.32)

        frame = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        if dim_backdrop:
            frame = Image.new("RGBA", (cw, ch), (ED_OBSIDIAN[0], ED_OBSIDIAN[1], ED_OBSIDIAN[2], int(136 * p_bg * fade_out)))
        d = ImageDraw.Draw(frame)

        if is_wide:
            av_x = 260 - int((1.0 - p_av) * 70)
            av_y = (ch - av_size[1]) // 2
            tx_x = av_x + av_size[0] + 54
            tx_y = av_y + 24
        else:
            av_x = (cw - av_size[0]) // 2
            av_y = 330 + int((1.0 - p_av) * 35)
            tx_x = 100
            tx_y = av_y + av_size[1] + 46

        if p_av > 0.01:
            av_img = portrait.copy()
            r, g, b, a = av_img.split()
            a = a.point(lambda px: int(px * p_av * fade_out))
            av_img = Image.merge("RGBA", (r, g, b, a))
            frame.alpha_composite(av_img, dest=(av_x, av_y))

        if p_tx > 0.01:
            al = int(255 * p_tx * fade_out)
            dx = int((1.0 - p_tx) * 44)
            d.text((tx_x + dx, tx_y), name, font=f_name, fill=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], al))
            cur_y = tx_y + int(f_name.size * 1.35)
            if role:
                rbb = d.textbbox((0, 0), role, font=f_role)
                rw = min(right_max_w, (rbb[2] - rbb[0]) + 40)
                rh = (rbb[3] - rbb[1]) + 26
                d.rounded_rectangle([tx_x + dx, cur_y, tx_x + dx + rw, cur_y + rh], radius=2, fill=(accent[0], accent[1], accent[2], int(238 * p_tx * fade_out)))
                _draw_centered_v(d, tx_x + dx + 20, cur_y, rh, role, f_role, (ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], al))
                cur_y += rh + 24

            if thesis_lines and p_th > 0.01:
                al2 = int(245 * p_th * fade_out)
                line_h = int(f_thesis.size * 1.42)
                max_lw = max((d.textbbox((0, 0), ln, font=f_thesis)[2] - d.textbbox((0, 0), ln, font=f_thesis)[0]) for ln in thesis_lines)
                tw = min(right_max_w, max_lw + 48)
                th = len(thesis_lines) * line_h + 24
                d.rounded_rectangle(
                    [tx_x + dx, cur_y, tx_x + dx + tw, cur_y + th],
                    radius=2,
                    fill=(ED_OBSIDIAN[0], ED_OBSIDIAN[1], ED_OBSIDIAN[2], int(235 * p_th * fade_out)),
                    outline=(ED_HAIRLINE[0], ED_HAIRLINE[1], ED_HAIRLINE[2], int(210 * p_th * fade_out)),
                    width=1,
                )
                d.rectangle(
                    [tx_x + dx, cur_y, tx_x + dx + 4, cur_y + th],
                    fill=(accent[0], accent[1], accent[2], int(240 * p_th * fade_out)),
                )
                for li, ln in enumerate(thesis_lines):
                    d.text((tx_x + dx + 24, cur_y + 12 + li * line_h), ln, font=f_thesis, fill=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], al2))

        yield frame


# ==============================================================================
# MODE 10: BATTLECRY POWER CHAIN / 3-PILLAR FORMULA / TAKEAWAYS (`flow_chain`)
# ==============================================================================
def _iter_flow_chain(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw, ch = canvas_size
    is_wide = cw > ch
    layout = spec.get("layout") or "chain"
    kicker = (spec.get("kicker") or "").replace("→", " - ").upper()
    title = (spec.get("title") or "").replace("→", " - ").upper()
    nodes = spec.get("nodes") or [{"title": "BƯỚC 1", "subtitle": ""}, {"title": "BƯỚC 2", "subtitle": ""}]
    accent = tuple(spec.get("accent_rgb") or ED_BRASS)
    n_nodes = max(1, len(nodes))

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    all_node_titles = " ".join(str(nd.get("title") or "") for nd in nodes)
    all_node_subs = " ".join(str(nd.get("subtitle") or nd.get("sub") or "") for nd in nodes)
    f_kick = _load_font("display_eb", 26 if is_wide else 28, text=kicker)
    f_head = _fit_font_to_width(dummy, "display_black", title or "A", 56 if is_wide else 50, 32, int(cw * 0.88))
    f_nt = _load_font("display_eb", 34 if is_wide else 38, text=all_node_titles)
    f_ns = _load_font("sans", 26 if is_wide else 28, text=all_node_subs)
    f_num = _load_font("display_black", 34)

    # Preload any node portraits once
    node_imgs: list[Image.Image | None] = []
    for nd in nodes:
        ip = str(nd.get("image_path") or "").strip()
        node_imgs.append(_load_rounded_portrait(ip, (220, 220), radius=4) if ip else None)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.25) if rem < 0.25 else 1.0
        p_bg = _ease_out_cubic(t / 0.22)
        p_hd = _ease_out_cubic(t / 0.30)

        # Unified Navy Slate editorial backdrop across both 16:9 & 9:16
        bg_rgb = (21, 28, 40)
        bg_alpha = int(242 * p_bg * fade_out)
        frame = Image.new("RGBA", (cw, ch), (bg_rgb[0], bg_rgb[1], bg_rgb[2], bg_alpha))
        d = ImageDraw.Draw(frame)

        # Header cluster
        top_y = 120 if is_wide else 220
        if kicker:
            bb = d.textbbox((0, 0), kicker, font=f_kick)
            kw = bb[2] - bb[0] + 40
            kx = (cw - kw) // 2
            kh = 48
            d.rounded_rectangle(
                [kx, top_y, kx + kw, top_y + kh],
                radius=4,
                fill=(38, 49, 68, int(248 * p_hd * fade_out)),
                outline=(accent[0], accent[1], accent[2], int(225 * p_hd * fade_out)),
                width=2,
            )
            _draw_centered_v(d, kx, top_y, kh, kicker, f_kick, (accent[0], accent[1], accent[2], int(255 * p_hd * fade_out)), center_x_in_w=kw)
            top_y += kh + 24
        if title:
            _draw_centered_v(
                d, 0, top_y, 74 if not is_wide else 68, title, f_head,
                (255, 255, 255, int(255 * p_hd * fade_out)),
                center_x_in_w=cw,
            )
            top_y += 120 if not is_wide else 108

        if layout == "takeaways" or (not is_wide and layout == "chain"):
            # Vertical stacked high-contrast cards on 9:16 (large legible text for 40-70yo viewers)
            row_w = int(cw * (0.68 if is_wide else 0.90))
            row_h = 128 if is_wide else 176
            row_gap_v = 26 if is_wide else 46
            rx = (cw - row_w) // 2
            for i, nd in enumerate(nodes):
                p_n = _ease_out_cubic((t - 0.16 - i * 0.36) / 0.32)
                if p_n <= 0.01:
                    continue
                al = int(255 * p_n * fade_out)
                col = tuple(nd.get("badge_rgb") or accent)
                ry = top_y + i * (row_h + row_gap_v) + int((1.0 - p_n) * 24)
                d.rounded_rectangle(
                    [rx, ry, rx + row_w, ry + row_h],
                    radius=8 if not is_wide else 2,
                    fill=(34, 43, 59, int(250 * p_n * fade_out)) if not is_wide else (ED_OBSIDIAN[0], ED_OBSIDIAN[1], ED_OBSIDIAN[2], int(238 * p_n * fade_out)),
                    outline=(110, 128, 156, int(235 * p_n * fade_out)) if not is_wide else (ED_HAIRLINE[0], ED_HAIRLINE[1], ED_HAIRLINE[2], int(215 * p_n * fade_out)),
                    width=2 if not is_wide else 1,
                )
                d.rectangle([rx, ry, rx + (8 if not is_wide else 5), ry + row_h], fill=(col[0], col[1], col[2], al))
                # Sharp tabular index badge
                b_sz = 64 if not is_wide else 56
                bx, by = rx + 30, ry + (row_h - b_sz) // 2
                d.rounded_rectangle([bx, by, bx + b_sz, by + b_sz], radius=6 if not is_wide else 2, fill=(col[0], col[1], col[2], al))
                _draw_centered_v(d, bx, by, b_sz, f"0{i + 1}", f_num, (16, 22, 32, al), center_x_in_w=b_sz)
                nt = str(nd.get("title") or "").replace("→", " - ").strip()
                ns = str(nd.get("subtitle") or nd.get("sub") or "").replace("→", " - ").strip()
                tx = rx + (120 if not is_wide else 108)
                d.text((tx, ry + (34 if (ns and not is_wide) else (24 if ns else 44))), nt, font=f_nt, fill=(255, 255, 255, al))
                if ns:
                    d.text((tx, ry + (96 if not is_wide else 74)), ns, font=f_ns, fill=(224, 232, 245, int(250 * p_n * fade_out)))
                if not is_wide and i < n_nodes - 1:
                    # Downward flow arrow between stacked cards
                    ax = cw // 2
                    ay = ry + row_h + 10
                    d.polygon([(ax - 16, ay), (ax + 16, ay), (ax, ay + 24)], fill=(col[0], col[1], col[2], int(235 * p_n * fade_out)))
        else:
            # Horizontal `chain` (with crisp connectors) or `pillars`
            gap = 90 if (layout == "chain" and is_wide) else 40
            margin = 120 if is_wide else 50
            card_w = min(460 if is_wide else 310, (cw - 2 * margin - gap * (n_nodes - 1)) // n_nodes)
            card_h = 390 if (layout == "chain" and any(node_imgs)) else (340 if is_wide else 280)
            total_w = n_nodes * card_w + (n_nodes - 1) * gap
            start_x = (cw - total_w) // 2
            card_y = max(top_y + 20, (ch - card_h) // 2 + 40)

            for i, nd in enumerate(nodes):
                p_n = _ease_out_cubic((t - 0.18 - i * 0.45) / 0.36)
                if p_n <= 0.01:
                    continue
                al = int(255 * p_n * fade_out)
                cx = start_x + i * (card_w + gap)
                cy = card_y + int((1.0 - p_n) * 28)
                col = tuple(nd.get("badge_rgb") or accent)

                fill_rgba = (34, 43, 59, int(250 * p_n * fade_out))
                out_rgba = (110, 128, 156, int(235 * p_n * fade_out))
                d.rounded_rectangle([cx, cy, cx + card_w, cy + card_h], radius=8, fill=fill_rgba, outline=out_rgba, width=2)
                d.rectangle([cx, cy, cx + card_w, cy + 6], fill=(col[0], col[1], col[2], al))

                nt = str(nd.get("title") or "").replace("→", " - ").upper()
                ns = str(nd.get("subtitle") or nd.get("sub") or "").replace("→", " - ")
                img_nd = node_imgs[i]
                if img_nd is not None:
                    im_c = img_nd.copy()
                    r, g, b, a = im_c.split()
                    a = a.point(lambda px: int(px * p_n * fade_out))
                    im_c = Image.merge("RGBA", (r, g, b, a))
                    ix = cx + (card_w - im_c.width) // 2
                    frame.alpha_composite(im_c, dest=(ix, cy + 20))
                    ty = cy + im_c.height + 36
                else:
                    # Unified 01/02/03 gold index badge matching 9:16 vertical cards
                    b_sz = 52
                    bx = cx + (card_w - b_sz) // 2
                    by = cy + 26
                    d.rounded_rectangle([bx, by, bx + b_sz, by + b_sz], radius=6, fill=(col[0], col[1], col[2], al))
                    _draw_centered_v(d, bx, by, b_sz, f"0{i + 1}", f_num, (16, 22, 32, al), center_x_in_w=b_sz)
                    ty = by + b_sz + 24

                for ln in _wrap_lines_pil(d, nt, f_nt, card_w - 36, max_lines=2):
                    _draw_centered_v(d, cx + 18, ty, 44, ln, f_nt, (255, 255, 255, al), center_x_in_w=card_w - 36)
                    ty += 46
                if ns:
                    ty += 12
                    for ln in _wrap_lines_pil(d, ns, f_ns, card_w - 36, max_lines=3):
                        _draw_centered_v(d, cx + 18, ty, 36, ln, f_ns, (224, 232, 245, int(250 * p_n * fade_out)), center_x_in_w=card_w - 36)
                        ty += 38

                # Animated crisp gold arrow connecting node i -> i+1 in `chain` mode
                if layout == "chain" and i < n_nodes - 1:
                    p_arr = _ease_out_cubic((t - 0.40 - i * 0.45) / 0.25)
                    if p_arr > 0.05:
                        ax0 = cx + card_w + 14
                        ax1 = cx + card_w + int((gap - 28) * p_arr)
                        ay = cy + card_h // 2
                        a_arr = int(245 * p_arr * fade_out)
                        d.line([(ax0, ay), (ax1, ay)], fill=(col[0], col[1], col[2], a_arr), width=5)
                        d.polygon([(ax1 + 12, ay), (ax1 - 6, ay - 11), (ax1 - 6, ay + 11)], fill=(col[0], col[1], col[2], a_arr))

        yield frame


# ==============================================================================
# MODE 11: BATTLECRY HORIZONTAL ARCHIVAL TIMELINE (`timeline_bar`)
# ==============================================================================
def _iter_timeline_bar(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw, ch = canvas_size
    is_wide = cw > ch

    start_y = str(spec.get("start_year") or "1971").replace("→", " - ")
    start_l = str(spec.get("start_label") or "").replace("→", " - ")
    end_y = str(spec.get("end_year") or "NAY").replace("→", " - ")
    end_l = str(spec.get("end_label") or "").replace("→", " - ")
    headline = str(spec.get("headline") or "").replace("→", " - ").upper()
    subline = str(spec.get("subline") or "").replace("→", " - ")
    milestones = spec.get("milestones") or []
    accent = tuple(spec.get("accent_rgb") or ED_BRASS)
    rail_rgb = tuple(spec.get("rail_rgb") or ED_BRASS)

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    all_yr_txt = f"{start_y} {end_y} " + " ".join(str(m.get("year") or "") for m in milestones if isinstance(m, dict))
    all_lbl_txt = f"{start_l} {end_l} " + " ".join(str(m.get("label") or "") for m in milestones if isinstance(m, dict))
    f_yr = _load_font("mono", 38 if is_wide else 32, text=all_yr_txt)
    f_lbl = _load_font("sans", 24 if is_wide else 20, text=all_lbl_txt)
    f_hl = _fit_font_to_width(dummy, "display_black", headline or "A", 92 if is_wide else 68, 44, int(cw * 0.78))
    f_sub = _fit_font_to_width(dummy, "sans", subline or "A", 36 if is_wide else 28, 22, int(cw * 0.78))

    band_w = int(cw * (0.78 if is_wide else 0.90))
    band_h = 460 if is_wide else 490
    bx0 = (cw - band_w) // 2
    by0 = (ch - band_h) // 2 - (0 if is_wide else 40)

    for idx in range(n_frames):
        t = idx / fps
        rem = (n_frames - 1 - idx) / fps
        fade_out = min(1.0, rem / 0.24) if rem < 0.24 else 1.0
        p_bg = _ease_out_cubic(t / 0.22)
        p_rail = _ease_out_quart((t - 0.10) / 0.85)
        p_hl = _ease_out_cubic((t - 0.35) / 0.38)

        frame = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(frame)

        # Broadcast editorial plate over live B-roll
        d.rounded_rectangle(
            [bx0, by0, bx0 + band_w, by0 + band_h],
            radius=2,
            fill=(ED_OBSIDIAN[0], ED_OBSIDIAN[1], ED_OBSIDIAN[2], int(238 * p_bg * fade_out)),
            outline=(ED_HAIRLINE[0], ED_HAIRLINE[1], ED_HAIRLINE[2], int(215 * p_bg * fade_out)),
            width=1,
        )
        d.rectangle(
            [bx0, by0, bx0 + band_w, by0 + 4],
            fill=(accent[0], accent[1], accent[2], int(245 * p_bg * fade_out)),
        )

        rail_x0 = bx0 + int(band_w * 0.10)
        rail_x1 = bx0 + int(band_w * 0.90)
        rail_y = by0 + int(band_h * 0.33)

        # Background baseline hairline track
        d.line([(rail_x0, rail_y), (rail_x1, rail_y)], fill=(ED_HAIRLINE[0], ED_HAIRLINE[1], ED_HAIRLINE[2], int(220 * p_bg * fade_out)), width=4)
        # Growing active brass editorial rail
        cur_x1 = rail_x0 + int((rail_x1 - rail_x0) * p_rail)
        if cur_x1 > rail_x0:
            d.line([(rail_x0, rail_y), (cur_x1, rail_y)], fill=(rail_rgb[0], rail_rgb[1], rail_rgb[2], int(250 * fade_out)), width=5)

        # Start & end nodes (crisp architectural tick marks)
        al_n = int(255 * p_bg * fade_out)
        d.rectangle([rail_x0 - 4, rail_y - 12, rail_x0 + 4, rail_y + 12], fill=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], al_n))
        d.text((rail_x0 - 12, rail_y - 62), start_y, font=f_yr, fill=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], al_n))
        if start_l:
            d.text((rail_x0 - 12, rail_y + 22), start_l, font=f_lbl, fill=(ED_MUTED[0], ED_MUTED[1], ED_MUTED[2], int(235 * p_bg * fade_out)))

        if p_rail > 0.04:
            # Crisp brass cursor notch (no glowing halo)
            d.rectangle([cur_x1 - 5, rail_y - 14, cur_x1 + 5, rail_y + 14], fill=(accent[0], accent[1], accent[2], int(255 * fade_out)))

        if p_rail > 0.82:
            a_end = int(255 * min(1.0, (p_rail - 0.82) / 0.18) * fade_out)
            ebb = d.textbbox((0, 0), end_y, font=f_yr)
            ew = ebb[2] - ebb[0]
            d.rectangle([rail_x1 - 4, rail_y - 12, rail_x1 + 4, rail_y + 12], fill=(accent[0], accent[1], accent[2], a_end))
            d.text((rail_x1 - ew + 12, rail_y - 62), end_y, font=f_yr, fill=(ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], a_end))
            if end_l:
                d.text((rail_x1 - ew + 12, rail_y + 22), end_l, font=f_lbl, fill=(ED_MUTED[0], ED_MUTED[1], ED_MUTED[2], a_end))

        # Optional intermediate milestones
        for ms in milestones:
            if not isinstance(ms, dict):
                continue
            pos = max(0.05, min(0.95, float(ms.get("pos", 0.5))))
            if p_rail >= pos:
                mx = rail_x0 + int((rail_x1 - rail_x0) * pos)
                d.rectangle([mx - 4, rail_y - 10, mx + 4, rail_y + 10], fill=(accent[0], accent[1], accent[2], int(245 * fade_out)))
                mlbl = str(ms.get("label") or "").replace("→", " - ").strip()
                if mlbl:
                    mbb = d.textbbox((0, 0), mlbl, font=f_lbl)
                    d.text((mx - (mbb[2] - mbb[0]) // 2, rail_y - 44), mlbl, font=f_lbl, fill=(accent[0], accent[1], accent[2], int(240 * fade_out)))

        # Crisp editorial takeaway inside bottom half of band
        if headline and p_hl > 0.01:
            hy = rail_y + 92 + int((1.0 - p_hl) * 20)
            _draw_centered_v(d, bx0 + 24, hy, 108, headline, f_hl, (accent[0], accent[1], accent[2], int(255 * p_hl * fade_out)), center_x_in_w=band_w - 48)
            if subline:
                _draw_centered_v(d, bx0 + 24, hy + 114, 52, subline, f_sub, (ED_IVORY[0], ED_IVORY[1], ED_IVORY[2], int(240 * p_hl * fade_out)), center_x_in_w=band_w - 48)

        yield frame


# ==============================================================================
# MODE 12: CD MEDIA / VOX PARCHMENT PAPER EXPLAINER (`parchment_diagram`)
# ==============================================================================
def _iter_parchment_diagram(
    spec: dict[str, Any],
    n_frames: int,
    fps: int,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Iterator[Image.Image]:
    spec = normalize_kinetic_overlay_spec(spec)
    cw, ch = canvas_size
    is_wide = cw > ch
    style = spec.get("style") or "transition"

    # Procedural warm parchment kraft paper texture (zero external files!)
    rng = np.random.default_rng(1932)
    fine = rng.integers(-9, 10, size=(ch, cw, 1), dtype=np.int16)
    coarse_h, coarse_w = max(8, ch // 16), max(8, cw // 16)
    coarse_arr = rng.integers(-10, 11, size=(coarse_h, coarse_w), dtype=np.int16)
    coarse_img = Image.fromarray((coarse_arr + 128).astype(np.uint8), mode="L").resize((cw, ch), Image.Resampling.BILINEAR)
    coarse = (np.asarray(coarse_img, dtype=np.int16) - 128)[:, :, None]

    yy = np.linspace(-1.0, 1.0, ch, dtype=np.float32)[:, None]
    xx = np.linspace(-1.0, 1.0, cw, dtype=np.float32)[None, :]
    vig = (np.clip((np.sqrt(xx * xx + yy * yy) - 0.55) * 34.0, 0.0, 38.0)).astype(np.int16)[:, :, None]

    base_rgb = np.array([[[230, 214, 186]]], dtype=np.int16) + fine + coarse - vig
    arr = np.zeros((ch, cw, 4), dtype=np.uint8)
    arr[:, :, :3] = np.clip(base_rgb, 0, 255).astype(np.uint8)
    arr[:, :, 3] = 255
    paper_bg = Image.fromarray(arr, mode="RGBA")

    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    if style == "triad":
        hubs = [str(x).upper() for x in (spec.get("hubs") or ["QUỐC HỘI", "HOÀNG GIA", "QUÂN ĐỘI"])[:3]]
        center_label = (spec.get("center_label") or "TRỤC QUYỀN LỰC").upper()
        f_hub = _load_font("display_eb", 28 if is_wide else 24)
        f_ctr = _load_font("display_black", 36 if is_wide else 30)

        for idx in range(n_frames):
            t = idx / fps
            rem = (n_frames - 1 - idx) / fps
            fade_out = min(1.0, rem / 0.24) if rem < 0.24 else 1.0
            ov = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)

            cx = cw // 2
            top_y = int(ch * 0.34)
            bot_y = int(ch * 0.68)
            spread = 360 if is_wide else 290
            xs = [cx - spread, cx, cx + spread] if len(hubs) == 3 else ([cx - spread // 2, cx + spread // 2] if len(hubs) == 2 else [cx])

            # Connecting stems
            p_stem = _ease_out_cubic((t - 0.35) / 0.35)
            if p_stem > 0.01:
                stem_y1 = top_y + int((bot_y - top_y) * p_stem)
                for hx in xs:
                    d.line([(hx, top_y + 92), (cx, stem_y1)], fill=(255, 255, 255, int(230 * p_stem * fade_out)), width=7)

            # Top circular badges
            r_b = 92 if is_wide else 78
            for i, htxt in enumerate(hubs):
                p_h = _ease_out_cubic((t - 0.08 - i * 0.22) / 0.30)
                if p_h <= 0.01:
                    continue
                hx = xs[i]
                al = int(255 * p_h * fade_out)
                # Drop shadow
                d.ellipse([hx - r_b + 5, top_y - r_b + 8, hx + r_b + 5, top_y + r_b + 8], fill=(60, 48, 32, int(85 * p_h * fade_out)))
                d.ellipse([hx - r_b, top_y - r_b, hx + r_b, top_y + r_b], fill=(252, 250, 246, al), outline=(45, 42, 38, int(90 * p_h * fade_out)), width=3)
                h_lines = _wrap_lines_pil(d, htxt, f_hub, r_b * 2 - 28, max_lines=2)
                lh = 34
                sy = top_y - (len(h_lines) * lh) // 2
                for ln in h_lines:
                    _draw_centered_v(d, hx - r_b, sy, lh, ln, f_hub, (22, 26, 34, al), center_x_in_w=r_b * 2)
                    sy += lh

            # Bottom central hub
            p_c = _ease_out_cubic((t - 0.65) / 0.35)
            if p_c > 0.01:
                rc = 112 if is_wide else 96
                al_c = int(255 * p_c * fade_out)
                d.ellipse([cx - rc + 6, bot_y - rc + 10, cx + rc + 6, bot_y + rc + 10], fill=(60, 48, 32, int(95 * p_c * fade_out)))
                d.ellipse([cx - rc, bot_y - rc, cx + rc, bot_y + rc], fill=(178, 38, 42, al_c), outline=(255, 212, 59, al_c), width=6)
                c_lines = _wrap_lines_pil(d, center_label, f_ctr, rc * 2 - 30, max_lines=2)
                lh = 40
                sy = bot_y - (len(c_lines) * lh) // 2
                for ln in c_lines:
                    _draw_centered_v(d, cx - rc, sy, lh, ln, f_ctr, (255, 252, 245, al_c), center_x_in_w=rc * 2)
                    sy += lh

            yield Image.alpha_composite(paper_bg, ov)
    else:
        # CD Media 00:48 -> 00:54 Transition Explainer: Top card -> Crimson X slam -> Dotted arrow -> Bottom label!
        top_title = (spec.get("top_title") or "TRẠNG THÁI CŨ").upper()
        top_sub = (spec.get("top_sub") or "").upper()
        bottom_title = (spec.get("bottom_title") or "TRẠNG THÁI MỚI").upper()
        bottom_sub = (spec.get("bottom_sub") or "").upper()
        strike_top = bool(spec.get("strike_top", True))
        top_img = _load_rounded_portrait(str(spec.get("top_image_path") or ""), (290, 260), radius=4, grayscale=True)

        f_top = _fit_font_to_width(dummy, "display_black", top_title, 48 if is_wide else 40, 26, (680 if top_img is None else int(cw * 0.72)))
        f_sub = _load_font("mono", 28 if is_wide else 24, text=f"{top_sub} {bottom_sub}")
        f_bot = _fit_font_to_width(dummy, "display_black", bottom_title, 58 if is_wide else 46, 32, int(cw * 0.80))

        for idx in range(n_frames):
            t = idx / fps
            rem = (n_frames - 1 - idx) / fps
            fade_out = min(1.0, rem / 0.24) if rem < 0.24 else 1.0
            p_top = _ease_out_cubic(t / 0.30)
            p_x = _ease_out_quart((t - 0.55) / 0.28)
            p_arr = _ease_out_cubic((t - 0.82) / 0.36)
            p_bot = _ease_out_cubic((t - 1.12) / 0.35)

            ov = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            cx = cw // 2

            # Top archival frame
            box_w, box_h = (360, 250) if top_img is not None else (780, 196)
            bx0 = cx - box_w // 2
            by0 = int(ch * 0.16) + int((1.0 - p_top) * 24)
            al_t = int(255 * p_top * fade_out)

            if top_img is not None:
                im_c = top_img.copy()
                r, g, b, a = im_c.split()
                a = a.point(lambda px: int(px * p_top * fade_out))
                im_c = Image.merge("RGBA", (r, g, b, a))
                ov.alpha_composite(im_c, dest=(cx - im_c.width // 2, by0))
                lbl_y = by0 + im_c.height + 16
                _draw_centered_v(d, 0, lbl_y, 58, top_title, f_top, (28, 26, 24, al_t), center_x_in_w=cw)
                top_bot_y = lbl_y + 68
            else:
                d.rounded_rectangle([bx0 + 4, by0 + 6, bx0 + box_w + 4, by0 + box_h + 6], radius=2, fill=(72, 58, 40, int(65 * p_top * fade_out)))
                d.rounded_rectangle([bx0, by0, bx0 + box_w, by0 + box_h], radius=2, fill=(248, 243, 232, al_t), outline=(48, 44, 38, int(185 * p_top * fade_out)), width=3)
                if top_sub:
                    _draw_centered_v(d, bx0, by0 + 22, 36, top_sub, f_sub, (150, 42, 38, al_t), center_x_in_w=box_w)
                _draw_centered_v(d, bx0 + 20, by0 + (68 if top_sub else 56), 72, top_title, f_top, (24, 24, 26, al_t), center_x_in_w=box_w - 40)
                top_bot_y = by0 + box_h + 18

            # Bold hand-painted crimson X slamming over top box
            if strike_top and p_x > 0.01:
                x_pad = 36
                x0, y0 = bx0 + x_pad, by0 - 12
                x1, y1 = bx0 + box_w - x_pad, by0 + box_h + 12
                a_x = int(238 * fade_out)
                # Stroke 1 (top-left -> bottom-right)
                p_s1 = min(1.0, p_x * 1.8)
                d.line([(x0, y0), (x0 + (x1 - x0) * p_s1, y0 + (y1 - y0) * p_s1)], fill=(208, 24, 28, a_x), width=22)
                # Stroke 2 (top-right -> bottom-left)
                if p_x > 0.45:
                    p_s2 = min(1.0, (p_x - 0.45) / 0.55)
                    d.line([(x1, y0), (x1 - (x1 - x0) * p_s2, y0 + (y1 - y0) * p_s2)], fill=(208, 24, 28, a_x), width=22)

            # Vertical dotted chevron arrow cascade (▼)
            arr_y0 = top_bot_y + 22
            arr_y1 = int(ch * 0.70)
            n_chev = 6
            if p_arr > 0.01:
                lit_c = int(math.ceil(p_arr * n_chev))
                for k in range(lit_c):
                    cy_k = arr_y0 + int(k * (arr_y1 - arr_y0) / max(1, n_chev))
                    d.polygon([(cx - 12, cy_k), (cx + 12, cy_k), (cx, cy_k + 15)], fill=(26, 26, 30, int(235 * fade_out)))

            # Bottom new state reveal (bold royal navy-blue like CD Media 00:54!)
            if p_bot > 0.01:
                al_b = int(255 * p_bot * fade_out)
                by_b = arr_y1 + 26 + int((1.0 - p_bot) * 22)
                _draw_centered_v(d, 0, by_b, 72, bottom_title, f_bot, (26, 46, 178, al_b), center_x_in_w=cw)
                if bottom_sub:
                    _draw_centered_v(d, 0, by_b + 78, 42, bottom_sub, f_sub, (62, 58, 52, al_b), center_x_in_w=cw)

            yield Image.alpha_composite(paper_bg, ov)


def iter_kinetic_overlay_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Iterator[bytes]:
    """Yields raw RGBA frame bytes (`canvas_size` = `(1920, 1080)` for 16:9 or `(1080, 1920)` for 9:16)."""
    norm = normalize_kinetic_overlay_spec(spec)
    mode = norm["mode"]

    from web_graphics import is_web_chart_mode, iter_web_chart_rgba
    from map_animator import is_map_anim_mode, iter_map_zoom_rgba
    from broadcast_overlays import is_broadcast_overlay_mode, iter_broadcast_overlay_rgba
    from rust_render_bridge import (
        RUST_NATIVE_OVERLAY_MODES,
        is_rust_render_ready,
        iter_rust_overlay_rgba,
    )

    if is_web_chart_mode(mode):
        yield from iter_web_chart_rgba(norm, duration_sec, fps=fps, canvas_size=canvas_size)
        return
    if is_map_anim_mode(mode):
        yield from iter_map_zoom_rgba(norm, duration_sec, fps=fps, canvas_size=canvas_size)
        return
    explicit_renderer = str(norm.get("renderer") or "").strip().lower()
    if mode in RUST_NATIVE_OVERLAY_MODES and explicit_renderer not in ("pillow", "playwright") and norm.get("style") != "article_zoom":
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or explicit_renderer == "rust":
            yield from iter_rust_overlay_rgba(norm, duration_sec, fps=fps, canvas_size=canvas_size)
            return
    if is_broadcast_overlay_mode(mode, norm):
        try:
            yield from iter_broadcast_overlay_rgba(norm, duration_sec, fps=fps, canvas_size=canvas_size)
            return
        except Exception as _bc_exc:
            print(f"[tactical_graphics] broadcast_overlays fallback to Pillow for {mode}: {_bc_exc}")

    n_frames = max(2, int(math.ceil(duration_sec * fps)) + 2)
    if mode == "dossier_highlight":
        gen = _iter_dossier_highlight(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "unit_grid":
        gen = _iter_unit_grid(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "versus_split":
        gen = _iter_versus_split(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "reticle_stat":
        gen = _iter_reticle_stat(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "target_circle":
        gen = _iter_target_circle(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "salvo_arcs":
        gen = _iter_salvo_arcs(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "vexr_stat":
        gen = _iter_vexr_stat(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "chapter_card":
        gen = _iter_chapter_card(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "dossier_profile":
        gen = _iter_dossier_profile(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "flow_chain":
        gen = _iter_flow_chain(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "timeline_bar":
        gen = _iter_timeline_bar(norm, n_frames, fps, canvas_size=canvas_size)
    elif mode == "parchment_diagram":
        gen = _iter_parchment_diagram(norm, n_frames, fps, canvas_size=canvas_size)
    else:
        gen = _iter_spec_counter(norm, n_frames, fps, canvas_size=canvas_size)

    for img in gen:
        yield img.tobytes()


def render_preview_png(
    spec: dict[str, Any],
    timestamp_sec: float,
    out_png: Path,
    canvas_size: tuple[int, int] = (1080, 1920),
) -> Path:
    norm = normalize_kinetic_overlay_spec(spec)
    mode = norm["mode"]

    from web_graphics import is_web_chart_mode, render_web_chart_preview_png
    from map_animator import is_map_anim_mode, render_map_preview_png
    from rust_render_bridge import (
        RUST_NATIVE_OVERLAY_MODES,
        is_rust_render_ready,
        render_rust_overlay_still,
    )

    if is_web_chart_mode(mode):
        return render_web_chart_preview_png(norm, out_png, progress=min(1.0, max(0.1, timestamp_sec / 2.0)), canvas_size=canvas_size)
    if is_map_anim_mode(mode):
        return render_map_preview_png(norm, out_png, progress=min(1.0, max(0.1, timestamp_sec / 2.0)), canvas_size=canvas_size)
    explicit_renderer = str(norm.get("renderer") or "").strip().lower()
    if mode in RUST_NATIVE_OVERLAY_MODES and explicit_renderer not in ("pillow", "playwright") and norm.get("style") != "article_zoom":
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or explicit_renderer == "rust":
            render_rust_overlay_still(norm, out_png, timestamp_sec=timestamp_sec, canvas_size=canvas_size)
            return out_png

    fps = 30
    target_idx = max(0, int(round(timestamp_sec * fps)))
    n_frames = max(target_idx + 10, 60)
    mode = norm["mode"]
    gen_map = {
        "spec_counter": _iter_spec_counter,
        "dossier_highlight": _iter_dossier_highlight,
        "unit_grid": _iter_unit_grid,
        "versus_split": _iter_versus_split,
        "reticle_stat": _iter_reticle_stat,
        "target_circle": _iter_target_circle,
        "salvo_arcs": _iter_salvo_arcs,
        "vexr_stat": _iter_vexr_stat,
        "chapter_card": _iter_chapter_card,
        "dossier_profile": _iter_dossier_profile,
        "flow_chain": _iter_flow_chain,
        "timeline_bar": _iter_timeline_bar,
        "parchment_diagram": _iter_parchment_diagram,
    }
    gen = gen_map.get(mode, _iter_spec_counter)(norm, n_frames, fps, canvas_size=canvas_size)
    img = None
    for i, frame in enumerate(gen):
        img = frame
        if i >= target_idx:
            break
    assert img is not None
    bg = Image.new("RGBA", canvas_size, (24, 30, 38, 255))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    Image.alpha_composite(bg, img).save(out_png)
    return out_png


def main() -> None:
    parser = argparse.ArgumentParser(description="Kinetic Data Overlay V3 Preview & Engine")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_prev = sub.add_parser("preview", help="Render a single preview PNG of a kinetic_overlay spec")
    p_prev.add_argument("--spec-json", required=True, help="Inline JSON string or path to JSON file")
    p_prev.add_argument("--time", type=float, default=1.6)
    p_prev.add_argument("--size", default="1920x1080", help="Canvas size WxH (default 1920x1080 or 1080x1920)")
    p_prev.add_argument("--out", required=True)

    p_sim = sub.add_parser("mrsi-sim", help="Render 100% original 24s 9:16 3D Polar Radar & MRSI Trajectory video")
    p_sim.add_argument("--out", required=True)
    args = parser.parse_args()

    if args.cmd == "preview":
        raw = args.spec_json.strip()
        spec = json.loads(Path(raw).read_text("utf-8-sig")) if Path(raw).exists() else json.loads(raw)
        w_s, h_s = args.size.lower().split("x")
        p = render_preview_png(spec, args.time, Path(args.out), canvas_size=(int(w_s), int(h_s)))
        print(f"Saved preview -> {p}")
    elif args.cmd == "mrsi-sim":
        p = render_mrsi_radar_simulation(Path(args.out))
        print(f"Rendered MRSI radar simulation -> {p}")


if __name__ == "__main__":
    main()
