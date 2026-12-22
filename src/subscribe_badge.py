#!/usr/bin/env python3
"""
Floating Subscribe Corner Badge & Channel Watermark Renderer (`subscribe_badge.py`)
===================================================================================
Renders a broadcast-grade, 2x-supersampled transparent RGBA floating Subscribe
pill badge featuring each channel's standout circular emblem logo (`logo_avatar_1x1.png`)
framed in a high-contrast luminous accent medallion + mini terracotta subscribe indicator.

Also generates each channel's official `150x150` YouTube Studio Branding Watermark PNG
(`assets/<channel_id>/watermark_150x150.png`) for clickable corner subscribe overlays.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

SUBSCRIBE_BADGE_VERSION = "sub_badge_v3_suite"

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
ASSETS_FONTS_DIR = ASSETS_DIR / "fonts"
CHANNELS_CONFIG_DIR = REPO_ROOT / "config" / "channels"
RUNS_DIR = REPO_ROOT / "runs"

SLEEP_SAFE_CHANNEL_IDS = frozenset({"kosmos_nauka_pl", "kosmos_wissen_de"})

MARKET_SUBSCRIBE_LABELS: dict[str, str] = {
    "vi": "Đăng ký",
    "ja": "チャンネル登録",
    "pl": "Subskrybuj",
    "de": "Abonnieren",
    "en": "Subscribe",
    "id": "Subscribe",
    "ko": "구독",
    "es": "Suscribirse",
    "fr": "S'abonner",
    "pt": "Inscrever-se",
}

MARKET_SUBSCRIBED_LABELS: dict[str, str] = {
    "vi": "Đã đăng ký",
    "ja": "登録済み",
    "pl": "Subskrybujesz",
    "de": "Abonniert",
    "en": "Subscribed",
    "id": "Subscribed",
    "ko": "구독중",
    "es": "Suscrito",
    "fr": "Abonné",
    "pt": "Inscrito",
}

VALID_CORNERS = frozenset({"bottom_right", "bottom_left", "top_left", "top_right"})
VALID_DISPLAY_MODES = frozenset({"always", "periodic", "outro"})


def _parse_hex_rgb(hex_str: str, fallback: tuple[int, int, int] = (245, 158, 11)) -> tuple[int, int, int]:
    s = str(hex_str or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def _pick_badge_font(target_market: str, size_px: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    mkt = (target_market or "vi").strip().lower().split("-")[0]
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

    if mkt == "ja":
        candidates = [
            win_fonts / "YuGothB.ttc",
            ASSETS_FONTS_DIR / "NotoSansJP-Black.ttf",
            win_fonts / "meiryob.ttc",
            win_fonts / "msgothic.ttc",
        ]
    elif mkt == "ko":
        candidates = [
            win_fonts / "malgunbd.ttf",
            win_fonts / "malgun.ttf",
            ASSETS_FONTS_DIR / "NotoSansKR-Bold.ttf",
            win_fonts / "segoeuib.ttf",
        ]
    else:
        candidates = [
            ASSETS_FONTS_DIR / "BeVietnamPro-Bold.ttf",
            ASSETS_FONTS_DIR / "InterTight-700.ttf",
            win_fonts / "segoeuib.ttf",
            win_fonts / "arialbd.ttf",
        ]

    for p in candidates:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size_px)
            except OSError:
                continue
    return ImageFont.load_default()


def resolve_channel_logo_path(channel_id: str = "", explicit_logo_path: str = "") -> Path | None:
    """Locate the channel's 1x1 emblem logo PNG across explicit config, `assets/`, or `runs/`."""
    candidates: list[Path] = []
    raw = str(explicit_logo_path or "").strip()
    if raw:
        p = Path(raw)
        candidates.append(p if p.is_absolute() else (REPO_ROOT / p))

    cid = str(channel_id or "").strip()
    if cid:
        candidates.extend(
            [
                ASSETS_DIR / cid / "logo_avatar_1x1.png",
                RUNS_DIR / cid / "_branding" / "logo_800x800.png",
                RUNS_DIR / cid / "_seo" / "channel_avatar_800x800.png",
            ]
        )

    for c in candidates:
        if c.is_file() and c.stat().st_size > 128:
            return c.resolve()
    return None


def resolve_subscribe_badge_config(
    plan: dict[str, Any] | None,
    dna: dict[str, Any] | None,
    *,
    video_format: str = "long_16x9",
    target_market: str = "",
    channel_id: str = "",
    archetype: str = "",
    duration_sec: float = 0.0,
) -> dict[str, Any]:
    """Resolve effective floating subscribe corner badge settings including standout channel logo."""
    plan = plan if isinstance(plan, dict) else {}
    dna = dna if isinstance(dna, dict) else {}
    vis_cfg = dna.get("visual_and_editing_rules") if isinstance(dna.get("visual_and_editing_rules"), dict) else {}
    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    thumb_style = vis_cfg.get("thumbnail_style") if isinstance(vis_cfg.get("thumbnail_style"), dict) else {}

    cid = (channel_id or plan.get("channel_id") or dna.get("channel_id") or "").strip()
    mkt = (target_market or plan.get("target_market") or dna.get("target_market") or "vi").strip().lower().split("-")[0]
    arch = (archetype or comp_policy.get("production_archetype") or "").strip().lower()
    is_sleep = cid in SLEEP_SAFE_CHANNEL_IDS or arch == "audio_first_ambient"

    default_accent = str(thumb_style.get("accent_color") or "#F59E0B").strip()
    # Keep ring color high-contrast luminous gold/cyan (never pure #FF0000)
    if default_accent.upper() in ("#FF0000", "#EF4444", "#DC2626", "#C84B31", "#B83B2A"):
        default_accent = "#F59E0B"

    dna_badge = vis_cfg.get("subscribe_corner_badge")
    plan_badge = plan.get("subscribe_corner_badge")

    cfg: dict[str, Any] = {
        "enabled": not is_sleep,
        "enabled_short": False,
        "corner": "bottom_right",
        "display_mode": "always",
        "label": MARKET_SUBSCRIBE_LABELS.get(mkt, "Subscribe"),
        "opacity": 0.92,
        "margin_x": 36,
        "margin_y": 32,
        "scale": 1.0,
        "logo_zoom": 1.25,
        "accent_color": default_accent,
        "logo_path": "",
        "channel_id": cid,
        "target_market": mkt,
        "duration_sec": float(duration_sec or 0.0),
    }

    for layer in (dna_badge, plan_badge):
        if isinstance(layer, bool):
            cfg["enabled"] = layer
        elif isinstance(layer, dict):
            for k, v in layer.items():
                if v is not None:
                    cfg[k] = v

    corner = str(cfg.get("corner") or "bottom_right").strip().lower()
    cfg["corner"] = corner if corner in VALID_CORNERS else "bottom_right"

    dmode = str(cfg.get("display_mode") or "always").strip().lower()
    cfg["display_mode"] = dmode if dmode in VALID_DISPLAY_MODES else "always"

    cfg["opacity"] = max(0.25, min(1.0, float(cfg.get("opacity", 0.92))))
    cfg["scale"] = max(0.65, min(1.5, float(cfg.get("scale", 1.0))))
    cfg["logo_zoom"] = max(1.0, min(1.55, float(cfg.get("logo_zoom", 1.25))))
    cfg["margin_x"] = max(12, int(cfg.get("margin_x", 36)))
    cfg["margin_y"] = max(12, int(cfg.get("margin_y", 32)))
    cfg["label"] = str(cfg.get("label") or MARKET_SUBSCRIBE_LABELS.get(mkt, "Subscribe")).strip()

    resolved_logo = resolve_channel_logo_path(cid, str(cfg.get("logo_path") or ""))
    cfg["resolved_logo_path"] = str(resolved_logo) if resolved_logo else ""

    is_short = str(video_format or "").strip().lower() == "short_9x16"
    cfg["active"] = bool(cfg.get("enabled_short", False)) if is_short else bool(cfg.get("enabled", True))
    return cfg


def badge_cache_fingerprint(cfg: dict[str, Any], canvas_w: int, canvas_h: int) -> str:
    logo_sig = ""
    lp = str(cfg.get("resolved_logo_path") or "").strip()
    if lp and Path(lp).is_file():
        st = Path(lp).stat()
        logo_sig = f"{Path(lp).name}:{st.st_size}:{int(st.st_mtime)}"

    payload = {
        "v": SUBSCRIBE_BADGE_VERSION,
        "active": bool(cfg.get("active")),
        "corner": cfg.get("corner"),
        "display_mode": cfg.get("display_mode"),
        "label": cfg.get("label"),
        "opacity": round(float(cfg.get("opacity", 0.92)), 3),
        "margin_x": int(cfg.get("margin_x", 36)),
        "margin_y": int(cfg.get("margin_y", 32)),
        "scale": round(float(cfg.get("scale", 1.0)), 3),
        "logo_zoom": round(float(cfg.get("logo_zoom", 1.12)), 3),
        "accent_color": str(cfg.get("accent_color") or "#F59E0B"),
        "logo_sig": logo_sig,
        "channel_id": str(cfg.get("channel_id") or ""),
        "target_market": cfg.get("target_market"),
        "w": int(canvas_w),
        "h": int(canvas_h),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _render_circular_logo_medallion(
    logo_path: Path | None,
    diameter: int,
    accent_rgb: tuple[int, int, int],
    *,
    zoom: float = 1.12,
    fallback_letter: str = "S",
) -> Image.Image:
    """Render a high-contrast circular channel logo medallion with luminous accent ring."""
    med = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
    draw = ImageDraw.Draw(med)

    ring_w = max(2, int(round(diameter * 0.055)))
    sep_w = max(1, int(round(diameter * 0.025)))

    # Outer luminous accent ring
    draw.ellipse([0, 0, diameter - 1, diameter - 1], fill=(*accent_rgb, 255))
    # Inner dark obsidian separator
    in0 = ring_w
    draw.ellipse([in0, in0, diameter - 1 - in0, diameter - 1 - in0], fill=(11, 15, 22, 255))

    art0 = ring_w + sep_w
    art_d = max(8, diameter - art0 * 2)

    if logo_path is not None and logo_path.is_file():
        with Image.open(logo_path) as raw_im:
            im = raw_im.convert("RGBA")
            w, h = im.size
            side = min(w, h)
            crop_side = max(16, int(round(side / max(1.0, zoom))))
            cx0 = (w - crop_side) // 2
            cy0 = (h - crop_side) // 2
            cropped = im.crop((cx0, cy0, cx0 + crop_side, cy0 + crop_side))
            art = cropped.resize((art_d, art_d), Image.Resampling.LANCZOS)
    else:
        art = Image.new("RGBA", (art_d, art_d), (15, 21, 32, 255))
        ad = ImageDraw.Draw(art)
        fnt = _pick_badge_font("en", max(14, int(round(art_d * 0.54))))
        ch = (fallback_letter or "S")[0].upper()
        bb = ad.textbbox((0, 0), ch, font=fnt)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        ad.text(((art_d - tw) // 2 - bb[0], (art_d - th) // 2 - bb[1]), ch, font=fnt, fill=(248, 250, 252, 255))

    mask = Image.new("L", (art_d, art_d), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, art_d - 1, art_d - 1], fill=255)
    med.paste(art, (art0, art0), mask)
    return med


def render_subscribe_badge_png(
    out_png: Path,
    cfg: dict[str, Any],
    *,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
) -> Path:
    """
    Render a 2x-supersampled transparent RGBA floating Subscribe badge featuring
    the channel's standout protruding circular emblem logo + mini subscribe badge dot.
    """
    out_png.parent.mkdir(parents=True, exist_ok=True)

    ref_scale = (min(canvas_w, canvas_h) / 1080.0) * float(cfg.get("scale", 1.0))
    ss = 2  # 2x supersampling
    s = ref_scale * ss

    label = str(cfg.get("label") or "Subscribe").strip() or "Subscribe"
    mkt = str(cfg.get("target_market") or "vi").strip().lower()
    cid = str(cfg.get("channel_id") or "").strip()
    accent_rgb = _parse_hex_rgb(str(cfg.get("accent_color") or "#F59E0B"))

    logo_path_str = str(cfg.get("resolved_logo_path") or "").strip()
    logo_path = Path(logo_path_str) if logo_path_str else resolve_channel_logo_path(cid, str(cfg.get("logo_path") or ""))

    font_px = max(16, int(round(21 * s)))
    font = _pick_badge_font(mkt, font_px)

    tmp_img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    tb = ImageDraw.Draw(tmp_img).textbbox((0, 0), label, font=font)
    text_w = max(1, tb[2] - tb[0])
    text_h = max(1, tb[3] - tb[1])

    # Protruding standout medallion geometry: medallion (58px) > pill height (46px)
    med_d = max(44, int(round(58 * s)))
    pill_h = max(36, int(round(46 * s)))
    overlap_x = int(round(med_d * 0.48))
    gap = int(round(13 * s))
    pad_r = int(round(20 * s))

    pill_x0_rel = med_d - overlap_x
    pill_w = overlap_x + gap + text_w + pad_r
    total_w = pill_x0_rel + pill_w
    total_h = med_d

    shadow_pad = int(round(16 * s))
    shadow_dy = int(round(4 * s))
    img_w = total_w + shadow_pad * 2
    img_h = total_h + shadow_pad * 2 + shadow_dy

    canvas = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))

    med_x0 = shadow_pad
    med_y0 = shadow_pad
    pill_x0 = shadow_pad + pill_x0_rel
    pill_y0 = shadow_pad + (med_d - pill_h) // 2
    pill_x1 = pill_x0 + pill_w
    pill_y1 = pill_y0 + pill_h
    pill_radius = pill_h // 2

    # 1. Soft floating drop shadow + subtle warm accent halo behind logo medallion
    shadow_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    s_draw = ImageDraw.Draw(shadow_layer)
    s_draw.rounded_rectangle(
        [pill_x0, pill_y0 + shadow_dy, pill_x1, pill_y1 + shadow_dy],
        radius=pill_radius,
        fill=(0, 0, 0, 145),
    )
    s_draw.ellipse(
        [med_x0 - int(2 * s), med_y0 - int(2 * s), med_x0 + med_d + int(2 * s), med_y0 + med_d + int(2 * s)],
        fill=(*accent_rgb, 95),
    )
    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=max(2, int(round(6.5 * s)))))
    canvas.alpha_composite(shadow_layer)

    # 2. Sleek dark obsidian pill body with warm accent-tinted border
    pill_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    p_draw = ImageDraw.Draw(pill_layer)
    border_w = max(1, int(round(1.8 * s)))
    p_draw.rounded_rectangle(
        [pill_x0, pill_y0, pill_x1, pill_y1],
        radius=pill_radius,
        fill=(13, 18, 26, 232),
        outline=(*accent_rgb, 145),
        width=border_w,
    )

    # 3. Crisp localized Subscribe text
    tx = med_x0 + med_d + gap - tb[0]
    ty = pill_y0 + (pill_h - text_h) // 2 - tb[1]
    p_draw.text((tx, ty), label, font=font, fill=(248, 250, 252, 255))
    canvas.alpha_composite(pill_layer)

    # 4. Prominent protruding circular channel logo medallion
    fallback_ch = (cid[:1] if cid else label[:1]) or "S"
    med_img = _render_circular_logo_medallion(
        logo_path,
        med_d,
        accent_rgb,
        zoom=float(cfg.get("logo_zoom", 1.12)),
        fallback_letter=fallback_ch,
    )
    canvas.alpha_composite(med_img, dest=(med_x0, med_y0))

    # 5. Mini standout terracotta-crimson '+' subscribe badge at bottom-right rim of logo medallion
    dot_d = max(14, int(round(19 * s)))
    dot_x0 = med_x0 + med_d - dot_d + int(round(2 * s))
    dot_y0 = med_y0 + med_d - dot_d + int(round(1 * s))
    dot_layer = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    d_draw = ImageDraw.Draw(dot_layer)
    dot_sep = max(1, int(round(2 * s)))
    d_draw.ellipse([dot_x0 - dot_sep, dot_y0 - dot_sep, dot_x0 + dot_d + dot_sep, dot_y0 + dot_d + dot_sep], fill=(13, 18, 26, 255))
    d_draw.ellipse([dot_x0, dot_y0, dot_x0 + dot_d, dot_y0 + dot_d], fill=(200, 75, 49, 255))

    # Crisp white '+' inside mini dot
    cx = dot_x0 + dot_d / 2.0
    cy = dot_y0 + dot_d / 2.0
    arm = dot_d * 0.24
    stroke = max(2, int(round(2.2 * s)))
    d_draw.line([(cx - arm, cy), (cx + arm, cy)], fill=(255, 255, 255, 255), width=stroke)
    d_draw.line([(cx, cy - arm), (cx, cy + arm)], fill=(255, 255, 255, 255), width=stroke)
    canvas.alpha_composite(dot_layer)

    # Global opacity
    opacity = float(cfg.get("opacity", 0.92))
    if opacity < 0.999:
        r, g, b, a = canvas.split()
        a = a.point(lambda px: int(round(px * opacity)))
        canvas = Image.merge("RGBA", (r, g, b, a))

    final_w = max(2, img_w // ss)
    final_h = max(2, img_h // ss)
    canvas = canvas.resize((final_w, final_h), Image.Resampling.LANCZOS)
    canvas.save(out_png, "PNG")
    return out_png


def render_youtube_watermark_150_png(
    out_png: Path,
    channel_id: str,
    *,
    logo_path: Path | None = None,
    accent_color: str = "#F59E0B",
    zoom: float = 1.25,
) -> Path:
    """
    Render official 150x150 YouTube Studio Branding Watermark PNG (< 1 MB, transparent corners)
    featuring the channel's standout circular logo medallion + mini '+' subscribe indicator.
    """
    out_png.parent.mkdir(parents=True, exist_ok=True)
    resolved = logo_path if (logo_path and logo_path.is_file()) else resolve_channel_logo_path(channel_id)
    accent_rgb = _parse_hex_rgb(accent_color)

    ss = 2
    size = 150 * ss
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    med_d = int(round(138 * ss))
    med_img = _render_circular_logo_medallion(
        resolved,
        med_d,
        accent_rgb,
        zoom=zoom,
        fallback_letter=(channel_id[:1] or "S"),
    )
    canvas.alpha_composite(med_img, dest=(int(3 * ss), int(3 * ss)))

    # Prominent bottom-right '+' subscribe indicator dot
    dot_d = int(round(40 * ss))
    dx0 = size - dot_d - int(4 * ss)
    dy0 = size - dot_d - int(4 * ss)
    d_draw = ImageDraw.Draw(canvas)
    sep = int(3 * ss)
    d_draw.ellipse([dx0 - sep, dy0 - sep, dx0 + dot_d + sep, dy0 + dot_d + sep], fill=(11, 15, 22, 255))
    d_draw.ellipse([dx0, dy0, dx0 + dot_d, dy0 + dot_d], fill=(200, 75, 49, 255))
    cx = dx0 + dot_d / 2.0
    cy = dy0 + dot_d / 2.0
    arm = dot_d * 0.25
    sw = max(3, int(round(4.5 * ss)))
    d_draw.line([(cx - arm, cy), (cx + arm, cy)], fill=(255, 255, 255, 255), width=sw)
    d_draw.line([(cx, cy - arm), (cx, cy + arm)], fill=(255, 255, 255, 255), width=sw)

    final = canvas.resize((150, 150), Image.Resampling.LANCZOS)
    final.save(out_png, "PNG", optimize=True)
    return out_png


def compute_badge_position_px(
    cfg: dict[str, Any],
    *,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    badge_w: int = 240,
    badge_h: int = 72,
) -> tuple[int, int]:
    """Compute (x, y) pixel placement for the badge on a canvas."""
    ref_scale = min(canvas_w, canvas_h) / 1080.0
    mx = int(round(int(cfg.get("margin_x", 36)) * ref_scale))
    my = int(round(int(cfg.get("margin_y", 32)) * ref_scale))
    corner = str(cfg.get("corner") or "bottom_right").strip().lower()

    if corner == "bottom_left":
        return mx, max(0, canvas_h - badge_h - my)
    if corner == "top_left":
        return mx, my
    if corner == "top_right":
        return max(0, canvas_w - badge_w - mx), my
    return max(0, canvas_w - badge_w - mx), max(0, canvas_h - badge_h - my)


def build_overlay_expr(
    cfg: dict[str, Any],
    *,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    duration_sec: float = 0.0,
    seg_offset_s: float = 0.0,
) -> str:
    """Build FFmpeg `overlay=...` filter string for the floating Subscribe badge."""
    ref_scale = min(canvas_w, canvas_h) / 1080.0
    mx = int(round(int(cfg.get("margin_x", 36)) * ref_scale))
    my = int(round(int(cfg.get("margin_y", 32)) * ref_scale))
    corner = str(cfg.get("corner") or "bottom_right").strip().lower()

    if corner == "bottom_left":
        x_expr, y_expr = f"{mx}", f"H-h-{my}"
    elif corner == "top_left":
        x_expr, y_expr = f"{mx}", f"{my}"
    elif corner == "top_right":
        x_expr, y_expr = f"W-w-{mx}", f"{my}"
    else:
        x_expr, y_expr = f"W-w-{mx}", f"H-h-{my}"

    dmode = str(cfg.get("display_mode") or "always").strip().lower()
    dur = float(duration_sec or cfg.get("duration_sec") or 0.0)
    t_var = f"(t+{seg_offset_s:.3f})" if seg_offset_s > 0.001 else "t"

    enable_expr = ""
    if dmode == "outro" and dur > 18.0:
        start_t = max(0.0, dur - 18.0)
        enable_expr = f":enable='gte({t_var},{start_t:.2f})'"
    elif dmode == "periodic" and dur > 45.0:
        mid_start = max(20.0, dur * 0.45)
        mid_end = min(dur - 20.0, mid_start + 10.0)
        outro_start = max(mid_end + 5.0, dur - 18.0)
        enable_expr = (
            f":enable='between({t_var},5,15)+between({t_var},{mid_start:.2f},{mid_end:.2f})"
            f"+gte({t_var},{outro_start:.2f})'"
        )

    return f"overlay={x_expr}:{y_expr}:format=auto{enable_expr}"


def _pick_secondary_font(target_market: str, size_px: int, *, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    mkt = (target_market or "vi").strip().lower().split("-")[0]
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    if mono:
        candidates = [
            ASSETS_FONTS_DIR / "IBMPlexMono-500.ttf",
            ASSETS_FONTS_DIR / "IBMPlexMono-400.ttf",
            ASSETS_FONTS_DIR / "BeVietnamPro-Medium.ttf",
            win_fonts / "consola.ttf",
            win_fonts / "segoeui.ttf",
        ]
    elif mkt == "ja":
        candidates = [
            win_fonts / "YuGothM.ttc",
            win_fonts / "YuGothB.ttc",
            ASSETS_FONTS_DIR / "NotoSansJP-Black.ttf",
        ]
    elif mkt == "ko":
        candidates = [
            win_fonts / "malgun.ttf",
            win_fonts / "malgunbd.ttf",
        ]
    else:
        candidates = [
            ASSETS_FONTS_DIR / "BeVietnamPro-Medium.ttf",
            ASSETS_FONTS_DIR / "InterTight-500.ttf",
            win_fonts / "segoeui.ttf",
        ]

    for p in candidates:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size_px)
            except OSError:
                continue
    return _pick_badge_font(mkt, size_px)


def short_channel_display_name(raw_name: str, fallback_id: str = "") -> str:
    """Extract clean primary channel title before subtitle separators (`｜`, `|`, `【`, `—`)."""
    name = str(raw_name or "").strip()
    if not name:
        return fallback_id or "Channel"
    for sep in ("｜", " | ", "|", "【", " — ", " - "):
        if sep in name:
            head = name.split(sep, 1)[0].strip()
            if len(head) >= 2:
                name = head
                break
    return name


def _cubic_bezier_ease_out(t: float) -> float:
    """Smooth broadcast entrance/glide curve approximating `cubic-bezier(0.22, 1.0, 0.36, 1.0)`."""
    u = max(0.0, min(1.0, float(t)))
    inv = 1.0 - u
    return 1.0 - (inv * inv * inv * (1.0 - 0.35 * u))


def _ease_in_cubic(t: float) -> float:
    u = max(0.0, min(1.0, float(t)))
    return u * u * u


def _lerp_rgb(c0: tuple[int, int, int], c1: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    u = max(0.0, min(1.0, float(t)))
    return (
        int(round(c0[0] + (c1[0] - c0[0]) * u)),
        int(round(c0[1] + (c1[1] - c0[1]) * u)),
        int(round(c0[2] + (c1[2] - c0[2]) * u)),
    )


def _draw_vector_checkmark(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    size: float,
    color: tuple[int, int, int, int],
    stroke: int,
) -> None:
    p0 = (cx - size * 0.44, cy + size * 0.02)
    p1 = (cx - size * 0.10, cy + size * 0.36)
    p2 = (cx + size * 0.46, cy - size * 0.34)
    draw.line([p0, p1], fill=color, width=stroke)
    draw.line([p1, p2], fill=color, width=stroke)
    r = max(1.0, stroke * 0.45)
    for px, py in (p0, p1, p2):
        draw.ellipse([px - r, py - r, px + r, py + r], fill=color)


def _render_bell_icon_patch(
    patch_size: int,
    color: tuple[int, int, int, int],
    *,
    active: bool = False,
    angle_deg: float = 0.0,
    chime_alpha: float = 0.0,
) -> Image.Image:
    """Render a crisp 2x vector notification bell (outline when inactive, filled + chime arcs when active)."""
    patch = Image.new("RGBA", (patch_size, patch_size), (0, 0, 0, 0))
    bell_layer = Image.new("RGBA", (patch_size, patch_size), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bell_layer)

    cx = patch_size / 2.0
    cy = patch_size / 2.0
    r = patch_size * 0.23
    stroke = max(2, int(round(patch_size * 0.055)))

    # Top hanger nub
    nub_r = max(2.0, patch_size * 0.038)
    bd.ellipse([cx - nub_r, cy - r * 1.18 - nub_r, cx + nub_r, cy - r * 1.18 + nub_r], fill=color)

    # Dome + skirt polygon
    dome_top = cy - r * 1.05
    skirt_y = cy + r * 0.68
    pts: list[tuple[float, float]] = []
    for i in range(13):
        ang = math.pi + (math.pi * i / 12.0)  # pi -> 2*pi (top semicircle)
        pts.append((cx + math.cos(ang) * r * 0.78, (cy - r * 0.28) + math.sin(ang) * r * 0.78))
    pts.append((cx + r * 0.78, cy + r * 0.22))
    pts.append((cx + r * 1.06, skirt_y))
    pts.append((cx - r * 1.06, skirt_y))
    pts.append((cx - r * 0.78, cy + r * 0.22))

    if active:
        bd.polygon(pts, fill=color)
    else:
        bd.polygon(pts, outline=color, width=stroke)

    # Bottom clapper
    clap_r = max(2.5, r * 0.28)
    bd.pieslice(
        [cx - clap_r, skirt_y - clap_r * 0.35, cx + clap_r, skirt_y + clap_r * 1.55],
        start=0,
        end=180,
        fill=color,
    )

    if abs(angle_deg) > 0.15:
        pivot = (cx, cy - r * 1.1)
        bell_layer = bell_layer.rotate(
            angle_deg,
            resample=Image.Resampling.BICUBIC,
            center=pivot,
        )
    patch.alpha_composite(bell_layer)

    if active and chime_alpha > 0.02:
        cd = ImageDraw.Draw(patch)
        ca = int(round(max(0.0, min(1.0, chime_alpha)) * color[3]))
        arc_col = (color[0], color[1], color[2], ca)
        for mult, w_scale in ((1.38, 1.0), (1.72, 0.72)):
            ar = r * mult
            ac = (color[0], color[1], color[2], int(round(ca * w_scale)))
            bbox = [cx - ar, cy - ar * 0.92, cx + ar, cy + ar * 0.92]
            cd.arc(bbox, start=-36, end=36, fill=ac, width=max(2, stroke - 1))
            cd.arc(bbox, start=144, end=216, fill=ac, width=max(2, stroke - 1))

    return patch


def _render_cursor_patch(size_px: int, *, press_scale: float = 1.0) -> Image.Image:
    """Render a crisp vector pointer arrow cursor with obsidian border and soft shadow."""
    pad = max(8, size_px // 4)
    w = size_px + pad * 2
    h = size_px + pad * 2
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    L = size_px * max(0.75, min(1.1, press_scale))
    ox = float(pad)
    oy = float(pad)
    poly = [
        (ox, oy),
        (ox, oy + L * 0.86),
        (ox + L * 0.24, oy + L * 0.66),
        (ox + L * 0.41, oy + L * 0.98),
        (ox + L * 0.54, oy + L * 0.91),
        (ox + L * 0.37, oy + L * 0.59),
        (ox + L * 0.66, oy + L * 0.59),
    ]

    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh_poly = [(x + L * 0.05, y + L * 0.08) for (x, y) in poly]
    ImageDraw.Draw(sh).polygon(sh_poly, fill=(0, 0, 0, 130))
    sh = sh.filter(ImageFilter.GaussianBlur(radius=max(2, size_px // 14)))
    im.alpha_composite(sh)

    d = ImageDraw.Draw(im)
    d.polygon(poly, fill=(250, 250, 252, 255), outline=(15, 20, 28, 255), width=max(2, size_px // 16))
    return im


def _compose_cta_card_frame(
    *,
    channel_id: str,
    display_name: str,
    brand_tag: str,
    target_market: str,
    accent_rgb: tuple[int, int, int],
    logo_path: Path | None,
    logo_zoom: float = 1.25,
    sub_progress: float = 0.0,
    btn_scale: float = 1.0,
    bell_active_progress: float = 0.0,
    bell_angle_deg: float = 0.0,
    bell_chime_alpha: float = 0.0,
    ripple_progress: float = -1.0,
    ripple_target: str = "button",
    cursor_xy: tuple[float, float] | None = None,
    cursor_alpha: float = 0.0,
    cursor_press: float = 1.0,
) -> tuple[Image.Image, dict[str, tuple[float, float]]]:
    """
    Render a single 2x-supersampled RGBA Editorial Lower-Third Subscribe CTA Card frame
    (`tactile_doc_dark` #141413, terracotta #C84B31 CTA <= 4.5% canvas area, zero #FF0000).
    Returns `(final_1x_rgba_image, layout_anchors_in_1x_coords)`.
    """
    ss = 2
    mkt = (target_market or "vi").strip().lower().split("-")[0]
    sub_label = MARKET_SUBSCRIBE_LABELS.get(mkt, "Subscribe")
    subbed_label = MARKET_SUBSCRIBED_LABELS.get(mkt, "Subscribed")

    title_font = _pick_badge_font(mkt, 22 * ss)
    handle_font = _pick_secondary_font(mkt, 14 * ss, mono=True)
    btn_font = _pick_badge_font(mkt, 17 * ss)

    probe = ImageDraw.Draw(Image.new("RGBA", (16, 16), (0, 0, 0, 0)))
    tb_title = probe.textbbox((0, 0), display_name, font=title_font)
    tb_handle = probe.textbbox((0, 0), brand_tag, font=handle_font)
    tb_sub = probe.textbbox((0, 0), sub_label, font=btn_font)
    tb_subbed = probe.textbbox((0, 0), subbed_label, font=btn_font)

    title_w = tb_title[2] - tb_title[0]
    title_h = tb_title[3] - tb_title[1]
    handle_w = tb_handle[2] - tb_handle[0]
    handle_h = tb_handle[3] - tb_handle[1]

    check_reserve = 22 * ss
    btn_text_w = max(tb_sub[2] - tb_sub[0], (tb_subbed[2] - tb_subbed[0]) + check_reserve)
    btn_w = max(132 * ss, btn_text_w + 36 * ss)
    btn_h = 44 * ss

    bell_box = 44 * ss
    med_d = 68 * ss

    pad_l = 20 * ss
    pad_r = 20 * ss
    gap_logo_text = 16 * ss
    gap_text_btn = 24 * ss
    gap_btn_bell = 10 * ss

    text_col_w = max(168 * ss, min(360 * ss, max(title_w, handle_w)))
    card_w = pad_l + med_d + gap_logo_text + text_col_w + gap_text_btn + btn_w + gap_btn_bell + bell_box + pad_r
    card_h = 100 * ss

    margin_x = 28 * ss
    margin_y = 34 * ss
    raw_w = (card_w + margin_x * 2) // ss
    raw_h = (card_h + margin_y * 2) // ss
    # Guarantee even dimensions for yuva420p VP9 encoding
    out_w = raw_w + (raw_w % 2)
    out_h = raw_h + (raw_h % 2)
    img_w = out_w * ss
    img_h = out_h * ss

    canvas = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    card_x0 = (img_w - card_w) // 2
    card_y0 = (img_h - card_h) // 2 - 4 * ss
    card_x1 = card_x0 + card_w
    card_y1 = card_y0 + card_h
    card_radius = 10 * ss  # Editorial sharp-calm radius (<= 10px, never >= 20px glassmorphism)

    # 1. Grounded editorial drop shadow
    sh = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh)
    sh_d.rounded_rectangle(
        [card_x0 + 2 * ss, card_y0 + 6 * ss, card_x1 + 2 * ss, card_y1 + 8 * ss],
        radius=card_radius,
        fill=(0, 0, 0, 155),
    )
    sh = sh.filter(ImageFilter.GaussianBlur(radius=8 * ss))
    canvas.alpha_composite(sh)

    # 2. Tactile obsidian card body (#141413) + crisp 1.5px accent-slate hairline border
    body = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(body)
    border_rgb = _lerp_rgb((56, 65, 82), accent_rgb, 0.42)
    bd.rounded_rectangle(
        [card_x0, card_y0, card_x1, card_y1],
        radius=card_radius,
        fill=(20, 20, 19, 244),
        outline=(*border_rgb, 185),
        width=max(2, int(round(1.5 * ss))),
    )
    # Subtle left editorial accent bar (3px)
    bar_h = 46 * ss
    bar_y0 = card_y0 + (card_h - bar_h) // 2
    bd.rounded_rectangle(
        [card_x0, bar_y0, card_x0 + 4 * ss, bar_y0 + bar_h],
        radius=2 * ss,
        fill=(*accent_rgb, 235),
    )
    canvas.alpha_composite(body)

    # 3. Circular channel emblem logo medallion
    med_x0 = card_x0 + pad_l
    med_y0 = card_y0 + (card_h - med_d) // 2
    med_img = _render_circular_logo_medallion(
        logo_path,
        med_d,
        accent_rgb,
        zoom=logo_zoom,
        fallback_letter=(channel_id[:1] or "S"),
    )
    canvas.alpha_composite(med_img, dest=(med_x0, med_y0))

    # 4. Channel Display Name + @Handle (clipped cleanly to text_col_w)
    text_x0 = med_x0 + med_d + gap_logo_text
    line_gap = 7 * ss
    block_h = title_h + line_gap + handle_h
    title_y = card_y0 + (card_h - block_h) // 2 - tb_title[1]
    handle_y = card_y0 + (card_h - block_h) // 2 + title_h + line_gap - tb_handle[1]

    txt_layer = Image.new("RGBA", (text_col_w + 8 * ss, card_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(txt_layer)
    td.text((-tb_title[0], title_y - card_y0), display_name, font=title_font, fill=(245, 243, 238, 255))
    td.text((-tb_handle[0], handle_y - card_y0), brand_tag, font=handle_font, fill=(156, 163, 175, 255))
    canvas.alpha_composite(txt_layer, dest=(text_x0, card_y0))

    # 5. Subscribe / Subscribed Button (Terracotta #C84B31 -> Subscribed Slate #252A34)
    u = max(0.0, min(1.0, float(sub_progress)))
    btn_cx = text_x0 + text_col_w + gap_text_btn + btn_w / 2.0
    btn_cy = card_y0 + card_h / 2.0

    cur_bw = max(20, int(round(btn_w * btn_scale)))
    cur_bh = max(16, int(round(btn_h * btn_scale)))
    bx0 = int(round(btn_cx - cur_bw / 2.0))
    by0 = int(round(btn_cy - cur_bh / 2.0))

    btn_patch = Image.new("RGBA", (btn_w, btn_h), (0, 0, 0, 0))
    bpd = ImageDraw.Draw(btn_patch)
    fill_rgb = _lerp_rgb((200, 75, 49), (36, 41, 51), u)  # #C84B31 -> #242933
    out_rgb = _lerp_rgb((218, 96, 70), accent_rgb, u)
    out_alpha = int(round(120 + 105 * u))
    bpd.rounded_rectangle(
        [0, 0, btn_w - 1, btn_h - 1],
        radius=6 * ss,
        fill=(*fill_rgb, 255),
        outline=(*out_rgb, out_alpha),
        width=max(2, int(round(1.5 * ss))),
    )

    if u < 0.5:
        lbl_alpha = int(round((1.0 - u * 2.0) * 255))
        tw = tb_sub[2] - tb_sub[0]
        th = tb_sub[3] - tb_sub[1]
        tx = (btn_w - tw) // 2 - tb_sub[0]
        ty = (btn_h - th) // 2 - tb_sub[1]
        bpd.text((tx, ty), sub_label, font=btn_font, fill=(252, 250, 247, lbl_alpha))
    else:
        lbl_alpha = int(round(((u - 0.5) * 2.0) * 255))
        tw = tb_subbed[2] - tb_subbed[0]
        th = tb_subbed[3] - tb_subbed[1]
        chk_sz = 13 * ss
        chk_gap = 8 * ss
        tot = chk_sz + chk_gap + tw
        start_x = (btn_w - tot) // 2
        _draw_vector_checkmark(
            bpd,
            start_x + chk_sz * 0.5,
            btn_h * 0.52,
            chk_sz,
            (*accent_rgb, lbl_alpha),
            stroke=max(2, int(round(2.3 * ss))),
        )
        tx = int(round(start_x + chk_sz + chk_gap - tb_subbed[0]))
        ty = (btn_h - th) // 2 - tb_subbed[1]
        bpd.text((tx, ty), subbed_label, font=btn_font, fill=(237, 233, 223, lbl_alpha))

    if abs(btn_scale - 1.0) > 0.004:
        btn_patch = btn_patch.resize((cur_bw, cur_bh), Image.Resampling.LANCZOS)
    canvas.alpha_composite(btn_patch, dest=(bx0, by0))

    # 6. Notification Bell Box
    bell_x0 = int(round(text_x0 + text_col_w + gap_text_btn + btn_w + gap_btn_bell))
    bell_y0 = card_y0 + (card_h - bell_box) // 2
    bell_cx = bell_x0 + bell_box / 2.0
    bell_cy = bell_y0 + bell_box / 2.0

    bu = max(0.0, min(1.0, float(bell_active_progress)))
    bell_bg = Image.new("RGBA", (bell_box, bell_box), (0, 0, 0, 0))
    bbd = ImageDraw.Draw(bell_bg)
    bell_border_rgb = _lerp_rgb((55, 63, 78), accent_rgb, bu)
    bbd.rounded_rectangle(
        [0, 0, bell_box - 1, bell_box - 1],
        radius=6 * ss,
        fill=(30, 34, 43, 255),
        outline=(*bell_border_rgb, int(round(135 + 95 * bu))),
        width=max(2, int(round(1.4 * ss))),
    )
    canvas.alpha_composite(bell_bg, dest=(bell_x0, bell_y0))

    bell_col = _lerp_rgb((156, 163, 175), accent_rgb, bu)
    bell_icon = _render_bell_icon_patch(
        bell_box,
        (*bell_col, 255),
        active=(bu >= 0.45),
        angle_deg=bell_angle_deg,
        chime_alpha=bell_chime_alpha,
    )
    canvas.alpha_composite(bell_icon, dest=(bell_x0, bell_y0))

    # 7. Optional subtle tactile click ripple ring
    if 0.0 <= ripple_progress <= 1.0:
        rcx, rcy = (bell_cx, bell_cy) if ripple_target == "bell" else (btn_cx, btn_cy)
        r_rad = (16 + 36 * ripple_progress) * ss
        r_alpha = int(round((1.0 - ripple_progress) * 175))
        if r_alpha > 4:
            rip = Image.new("RGBA", (img_w, img_h), (0, 0, 0, 0))
            ImageDraw.Draw(rip).ellipse(
                [rcx - r_rad, rcy - r_rad, rcx + r_rad, rcy + r_rad],
                outline=(*accent_rgb, r_alpha),
                width=max(2, int(round(2.0 * ss))),
            )
            canvas.alpha_composite(rip)

    # 8. Optional minimalist vector pointer cursor
    if cursor_xy is not None and cursor_alpha > 0.01:
        cur_patch = _render_cursor_patch(28 * ss, press_scale=cursor_press)
        if cursor_alpha < 0.995:
            cr, cg, cb, ca = cur_patch.split()
            ca = ca.point(lambda px: int(round(px * max(0.0, min(1.0, cursor_alpha)))))
            cur_patch = Image.merge("RGBA", (cr, cg, cb, ca))
        pad_off = (28 * ss) // 4
        cx_px = int(round(cursor_xy[0] * ss)) - pad_off
        cy_px = int(round(cursor_xy[1] * ss)) - pad_off
        canvas.alpha_composite(cur_patch, dest=(cx_px, cy_px))

    final = canvas.resize((out_w, out_h), Image.Resampling.LANCZOS)
    anchors = {
        "button_center": (btn_cx / ss, btn_cy / ss),
        "bell_center": (bell_cx / ss, bell_cy / ss),
        "canvas_size": (float(out_w), float(out_h)),
    }
    return final, anchors


def render_subscribe_cta_card_png(
    out_png: Path,
    channel_id: str,
    dna: dict[str, Any] | None = None,
    *,
    subscribed: bool = False,
) -> Path:
    """
    Render a static 2x-supersampled Editorial Lower-Third Subscribe CTA Card RGBA PNG
    (either default Subscribe state or active Subscribed + Bell state).
    """
    out_png.parent.mkdir(parents=True, exist_ok=True)
    dna = dna if isinstance(dna, dict) else _load_channel_dna(channel_id)
    cfg = resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=channel_id)

    raw_name = str(dna.get("channel_name") or dna.get("display_name") or channel_id)
    disp_name = short_channel_display_name(raw_name, fallback_id=channel_id)
    brand_tag = str(dna.get("brand_tag") or dna.get("youtube_handle") or f"@{channel_id}").strip()
    if brand_tag and not brand_tag.startswith("@"):
        brand_tag = f"@{brand_tag}"

    logo_p = Path(cfg["resolved_logo_path"]) if cfg.get("resolved_logo_path") else resolve_channel_logo_path(channel_id)
    accent_rgb = _parse_hex_rgb(str(cfg.get("accent_color") or "#F59E0B"))

    im, _ = _compose_cta_card_frame(
        channel_id=channel_id,
        display_name=disp_name,
        brand_tag=brand_tag,
        target_market=str(cfg.get("target_market") or "vi"),
        accent_rgb=accent_rgb,
        logo_path=logo_p,
        logo_zoom=float(cfg.get("logo_zoom", 1.25)),
        sub_progress=1.0 if subscribed else 0.0,
        bell_active_progress=1.0 if subscribed else 0.0,
        bell_chime_alpha=0.85 if subscribed else 0.0,
    )
    im.save(out_png, "PNG", optimize=True)
    return out_png


def render_subscribe_cta_anim_webm(
    out_webm: Path,
    channel_id: str,
    dna: dict[str, Any] | None = None,
    *,
    fps: int = 30,
    duration_sec: float = 4.2,
) -> Path:
    """
    Render a broadcast-grade transparent VP9 RGBA (`yuva420p`) Animated Subscribe CTA
    lower-third overlay (`subscribe_cta_anim.webm`) with smooth entrance, cursor glide,
    tactile Subscribe click, Bell activation chime, and faster exit.
    """
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("Không tìm thấy `ffmpeg` trong PATH để xuất subscribe_cta_anim.webm.")

    out_webm.parent.mkdir(parents=True, exist_ok=True)
    dna = dna if isinstance(dna, dict) else _load_channel_dna(channel_id)
    cfg = resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=channel_id)

    raw_name = str(dna.get("channel_name") or dna.get("display_name") or channel_id)
    disp_name = short_channel_display_name(raw_name, fallback_id=channel_id)
    brand_tag = str(dna.get("brand_tag") or dna.get("youtube_handle") or f"@{channel_id}").strip()
    if brand_tag and not brand_tag.startswith("@"):
        brand_tag = f"@{brand_tag}"

    logo_p = Path(cfg["resolved_logo_path"]) if cfg.get("resolved_logo_path") else resolve_channel_logo_path(channel_id)
    accent_rgb = _parse_hex_rgb(str(cfg.get("accent_color") or "#F59E0B"))
    mkt = str(cfg.get("target_market") or "vi")
    zoom = float(cfg.get("logo_zoom", 1.25))

    # Probe exact layout dimensions and anchor coordinates from frame 0
    base_unclicked, anchors = _compose_cta_card_frame(
        channel_id=channel_id,
        display_name=disp_name,
        brand_tag=brand_tag,
        target_market=mkt,
        accent_rgb=accent_rgb,
        logo_path=logo_p,
        logo_zoom=zoom,
        sub_progress=0.0,
        bell_active_progress=0.0,
    )
    base_subscribed, _ = _compose_cta_card_frame(
        channel_id=channel_id,
        display_name=disp_name,
        brand_tag=brand_tag,
        target_market=mkt,
        accent_rgb=accent_rgb,
        logo_path=logo_p,
        logo_zoom=zoom,
        sub_progress=1.0,
        bell_active_progress=1.0,
        bell_chime_alpha=0.0,
    )

    w, h = base_unclicked.size
    btn_cx, btn_cy = anchors["button_center"]
    bell_cx, bell_cy = anchors["bell_center"]
    total_frames = max(30, int(round(duration_sec * fps)))

    cmd = [
        ffmpeg_bin,
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgba",
        "-s",
        f"{w}x{h}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libvpx-vp9",
        "-pix_fmt",
        "yuva420p",
        "-b:v",
        "0",
        "-crf",
        "22",
        "-row-mt",
        "1",
        "-auto-alt-ref",
        "0",
        str(out_webm),
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None

    start_cur_x, start_cur_y = btn_cx + 74.0, h + 12.0
    end_cur_x, end_cur_y = bell_cx + 38.0, h + 10.0

    try:
        for fi in range(total_frames):
            t = fi / float(fps)

            # Card entrance (0.00-0.45s) & faster exit (duration-0.35s .. duration)
            enter_t = 0.45
            exit_t = 0.34
            card_alpha = 1.0
            card_dy = 0
            if t < enter_t:
                e = _cubic_bezier_ease_out(t / enter_t)
                card_alpha = e
                card_dy = int(round((1.0 - e) * 22.0))
            elif t > duration_sec - exit_t:
                e = _ease_in_cubic((t - (duration_sec - exit_t)) / exit_t)
                card_alpha = max(0.0, 1.0 - e)
                card_dy = int(round(e * 16.0))

            # Cursor trajectory & click choreography
            cursor_xy: tuple[float, float] | None = None
            cursor_alpha = 0.0
            cursor_press = 1.0

            if 1.15 <= t < 1.70:
                u = _cubic_bezier_ease_out((t - 1.15) / 0.55)
                cursor_xy = (
                    start_cur_x + (btn_cx + 6.0 - start_cur_x) * u,
                    start_cur_y + (btn_cy + 4.0 - start_cur_y) * u,
                )
                cursor_alpha = min(1.0, (t - 1.15) / 0.18)
            elif 1.70 <= t < 1.98:
                cursor_xy = (btn_cx + 6.0, btn_cy + 4.0)
                cursor_alpha = 1.0
                press_u = math.sin(max(0.0, min(1.0, (t - 1.72) / 0.20)) * math.pi)
                cursor_press = 1.0 - 0.12 * press_u
            elif 1.98 <= t < 2.34:
                u = _cubic_bezier_ease_out((t - 1.98) / 0.36)
                cursor_xy = (
                    (btn_cx + 6.0) + (bell_cx + 4.0 - (btn_cx + 6.0)) * u,
                    (btn_cy + 4.0) + (bell_cy + 4.0 - (btn_cy + 4.0)) * u,
                )
                cursor_alpha = 1.0
            elif 2.34 <= t < 2.56:
                cursor_xy = (bell_cx + 4.0, bell_cy + 4.0)
                cursor_alpha = 1.0
                press_u = math.sin(max(0.0, min(1.0, (t - 2.35) / 0.18)) * math.pi)
                cursor_press = 1.0 - 0.12 * press_u
            elif 2.56 <= t < 2.92:
                u = _ease_in_cubic((t - 2.56) / 0.36)
                cursor_xy = (
                    (bell_cx + 4.0) + (end_cur_x - (bell_cx + 4.0)) * u,
                    (bell_cy + 4.0) + (end_cur_y - (bell_cy + 4.0)) * u,
                )
                cursor_alpha = max(0.0, 1.0 - u)

            # Subscribe button press & morph
            btn_scale = 1.0
            if 1.72 <= t <= 1.94:
                btn_scale = 1.0 - 0.065 * math.sin(((t - 1.72) / 0.22) * math.pi)
            sub_prog = 0.0 if t < 1.80 else (1.0 if t >= 2.04 else (t - 1.80) / 0.24)

            # Bell activation & damped chime oscillation
            bell_prog = 0.0 if t < 2.40 else (1.0 if t >= 2.58 else (t - 2.40) / 0.18)
            bell_angle = 0.0
            chime_alpha = 0.0
            if 2.42 <= t <= 3.35:
                dt = t - 2.42
                bell_angle = 16.0 * math.exp(-3.6 * dt) * math.sin(22.0 * dt)
                chime_alpha = math.sin(min(1.0, dt / 0.85) * math.pi) * 0.95

            # Click ripple
            rip_prog = -1.0
            rip_target = "button"
            if 1.76 <= t <= 2.12:
                rip_prog = (t - 1.76) / 0.36
                rip_target = "button"
            elif 2.38 <= t <= 2.74:
                rip_prog = (t - 2.38) / 0.36
                rip_target = "bell"

            # Fast path reuse for pure static hold frames without cursor/ripple/chime
            is_Dynamic = (
                cursor_alpha > 0.01
                or abs(btn_scale - 1.0) > 0.002
                or (0.0 < sub_prog < 1.0)
                or (0.0 < bell_prog < 1.0)
                or abs(bell_angle) > 0.15
                or chime_alpha > 0.02
                or rip_prog >= 0.0
            )
            if not is_Dynamic:
                frame = base_subscribed if sub_prog >= 1.0 else base_unclicked
            else:
                frame, _ = _compose_cta_card_frame(
                    channel_id=channel_id,
                    display_name=disp_name,
                    brand_tag=brand_tag,
                    target_market=mkt,
                    accent_rgb=accent_rgb,
                    logo_path=logo_p,
                    logo_zoom=zoom,
                    sub_progress=sub_prog,
                    btn_scale=btn_scale,
                    bell_active_progress=bell_prog,
                    bell_angle_deg=bell_angle,
                    bell_chime_alpha=chime_alpha,
                    ripple_progress=rip_prog,
                    ripple_target=rip_target,
                    cursor_xy=cursor_xy,
                    cursor_alpha=cursor_alpha,
                    cursor_press=cursor_press,
                )

            if card_dy != 0 or card_alpha < 0.999:
                shifted = Image.new("RGBA", (w, h), (0, 0, 0, 0))
                src = frame
                if card_alpha < 0.999:
                    fr, fg, fb, fa = src.split()
                    fa = fa.point(lambda px: int(round(px * card_alpha)))
                    src = Image.merge("RGBA", (fr, fg, fb, fa))
                shifted.alpha_composite(src, dest=(0, card_dy))
                frame = shifted

            proc.stdin.write(frame.tobytes())

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(f"FFmpeg libvpx-vp9 lỗi (exit {rc}): {stderr_bytes.decode('utf-8', errors='replace')[:400]}")
    finally:
        if proc.poll() is None:
            proc.kill()

    return out_webm


def _load_channel_dna(channel_id: str) -> dict[str, Any]:
    cfg_path = CHANNELS_CONFIG_DIR / f"{channel_id}.json"
    if cfg_path.is_file():
        return json.loads(cfg_path.read_text(encoding="utf-8"))
    return {"channel_id": channel_id}


def generate_channel_subscribe_assets(
    channel_id: str,
    *,
    include_anim: bool = True,
    out_dir: Path | None = None,
) -> dict[str, Any]:
    """
    Generate the complete Subscribe Button Suite for `channel_id` into `assets/<channel_id>/`:
      1. `watermark_150x150.png` — Official 150x150 YouTube Studio Branding Watermark
      2. `subscribe_badge_corner.png` — 1080p floating corner Subscribe pill badge
      3. `subscribe_cta_card.png` — Editorial lower-third Subscribe CTA card (default)
      4. `subscribe_cta_card_subscribed.png` — Editorial lower-third card (subscribed + active bell)
      5. `subscribe_cta_anim.webm` — Transparent VP9 RGBA animated lower-third CTA overlay
    """
    dna = _load_channel_dna(channel_id)
    cfg = resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=channel_id)
    target_dir = out_dir if out_dir is not None else (ASSETS_DIR / channel_id)
    target_dir.mkdir(parents=True, exist_ok=True)

    logo_p = Path(cfg["resolved_logo_path"]) if cfg.get("resolved_logo_path") else resolve_channel_logo_path(channel_id)
    accent = str(cfg.get("accent_color") or "#F59E0B")
    zoom = float(cfg.get("logo_zoom", 1.25))

    wm_png = render_youtube_watermark_150_png(
        target_dir / "watermark_150x150.png",
        channel_id,
        logo_path=logo_p,
        accent_color=accent,
        zoom=zoom,
    )
    corner_png = render_subscribe_badge_png(
        target_dir / "subscribe_badge_corner.png",
        cfg,
        canvas_w=1920,
        canvas_h=1080,
    )
    cta_png = render_subscribe_cta_card_png(
        target_dir / "subscribe_cta_card.png",
        channel_id,
        dna,
        subscribed=False,
    )
    cta_sub_png = render_subscribe_cta_card_png(
        target_dir / "subscribe_cta_card_subscribed.png",
        channel_id,
        dna,
        subscribed=True,
    )
    anim_webm: Path | None = None
    if include_anim:
        anim_webm = render_subscribe_cta_anim_webm(
            target_dir / "subscribe_cta_anim.webm",
            channel_id,
            dna,
        )

    return {
        "channel_id": channel_id,
        "target_market": cfg.get("target_market"),
        "label": cfg.get("label"),
        "subscribed_label": MARKET_SUBSCRIBED_LABELS.get(str(cfg.get("target_market") or "vi"), "Subscribed"),
        "corner_enabled_default": bool(cfg.get("active")),
        "watermark_png": str(wm_png),
        "corner_badge_png": str(corner_png),
        "cta_card_png": str(cta_png),
        "cta_card_subscribed_png": str(cta_sub_png),
        "cta_anim_webm": str(anim_webm) if anim_webm else "",
    }


def render_all_channels_preview_sheet(out_png: Path, channel_ids: list[str] | None = None) -> Path:
    """Render a clean 2-column visual verification contact sheet across all channels."""
    if not channel_ids:
        channel_ids = sorted(p.stem for p in CHANNELS_CONFIG_DIR.glob("*.json"))

    rows = (len(channel_ids) + 1) // 2
    cell_w, cell_h = 920, 210
    sheet = Image.new("RGBA", (cell_w * 2, rows * cell_h), (30, 34, 42, 255))
    sd = ImageDraw.Draw(sheet)
    lbl_font = _pick_secondary_font("en", 15, mono=True)

    for idx, cid in enumerate(channel_ids):
        col = idx % 2
        row = idx // 2
        x0 = col * cell_w
        y0 = row * cell_h
        sd.rectangle([x0 + 6, y0 + 6, x0 + cell_w - 6, y0 + cell_h - 6], fill=(40, 46, 56, 255), outline=(64, 73, 88, 255))

        dna = _load_channel_dna(cid)
        mkt = str(dna.get("target_market") or "vi")
        en = cid not in SLEEP_SAFE_CHANNEL_IDS
        sd.text((x0 + 18, y0 + 12), f"{cid} [{mkt}] (corner={'ON' if en else 'OFF/sleep'})", font=lbl_font, fill=(210, 218, 230, 255))

        ch_dir = ASSETS_DIR / cid
        cta_p = ch_dir / "subscribe_cta_card.png"
        corner_p = ch_dir / "subscribe_badge_corner.png"
        wm_p = ch_dir / "watermark_150x150.png"

        if cta_p.is_file():
            with Image.open(cta_p) as im:
                im_rgba = im.convert("RGBA")
                scale = min(1.0, 560.0 / max(1, im_rgba.width))
                resized = im_rgba.resize(
                    (max(1, int(im_rgba.width * scale)), max(1, int(im_rgba.height * scale))),
                    Image.Resampling.LANCZOS,
                )
                sheet.alpha_composite(resized, dest=(x0 + 12, y0 + 36))

        if corner_p.is_file():
            with Image.open(corner_p) as im:
                im_rgba = im.convert("RGBA")
                scale = min(1.0, 210.0 / max(1, im_rgba.width))
                resized = im_rgba.resize(
                    (max(1, int(im_rgba.width * scale)), max(1, int(im_rgba.height * scale))),
                    Image.Resampling.LANCZOS,
                )
                sheet.alpha_composite(resized, dest=(x0 + 585, y0 + 58))

        if wm_p.is_file():
            with Image.open(wm_p) as im:
                im_rgba = im.convert("RGBA").resize((76, 76), Image.Resampling.LANCZOS)
                sheet.alpha_composite(im_rgba, dest=(x0 + 818, y0 + 56))

    out_png.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert("RGB").save(out_png, "PNG", optimize=True)
    return out_png


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Subscribe Button Suite across studio channels.")
    parser.add_argument("--channel", default="", help="Specific channel_id to generate.")
    parser.add_argument("--all", action="store_true", help="Generate subscribe buttons for all channels in config/channels/*.json.")
    parser.add_argument("--no-anim", action="store_true", help="Skip VP9 RGBA animated .webm generation.")
    parser.add_argument("--preview-sheet", default="", help="Optional path to save visual verification contact sheet PNG.")
    args = parser.parse_args()

    if args.all or not args.channel:
        cids = sorted(p.stem for p in CHANNELS_CONFIG_DIR.glob("*.json"))
    else:
        cids = [args.channel.strip()]

    results = []
    for cid in cids:
        res = generate_channel_subscribe_assets(cid, include_anim=not args.no_anim)
        results.append(res)
        print(
            f"[OK] {cid:22s} | mkt={res['target_market']:3s} | "
            f"{res['label']} -> {res['subscribed_label']} | anim={bool(res['cta_anim_webm'])}"
        )

    if args.preview_sheet:
        sp = render_all_channels_preview_sheet(Path(args.preview_sheet), cids)
        print(f"[SHEET] {sp}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
