#!/usr/bin/env python3
"""
TikTok -> YouTube Funnel Video Builder (`src/tiktok_funnel_builder.py`) — Shared Core.

Generates `<episode_root>/short/final_tiktok_funnel.mp4` from the clean YouTube Short
`<episode_root>/short/final_short.mp4` WITHOUT modifying `final_short.mp4`.

Key properties:
  - Uses Search-Intent Pull (no raw external URLs) via a sleek YouTube Search Cue card
    rendered on a 2x-supersampled transparent RGBA canvas (`1080x1920` reference).
  - Draws the magnifying glass and play badge as pure Pillow vectors so Japanese/CJK
    fonts never produce missing-glyph tofu boxes for emojis.
  - Respects TikTok UI safe zones (clears right icon column x >= 910 and bottom
    caption/controls zone y >= 1490) AND avoids overlapping burned-in YouTube Shorts
    telop subtitles (typically y ~ 1280..1460) by positioning the card at y ~ 1042..1246.
  - Smoothly fades in the card over the last `cue_duration_sec` (default 3.5s) via
    FFmpeg overlay with `-c:a copy` so audio loudness and sync remain byte-exact.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_FONTS_DIR = REPO_ROOT / "assets" / "fonts"

CHANNEL_NAME_SPLIT_RE = re.compile(r"[｜|【［—\-]")
REF_W = 1080
REF_H = 1920

# Safe zone layout in 1080x1920 coordinates:
# - Right action rail on TikTok occupies ~ x >= 910
# - Bottom username/caption/sound UI on TikTok starts ~ y >= 1490
# - Burned-in Shorts Japanese telop sits ~ y = 1280..1460
DEFAULT_CARD_X = 56
DEFAULT_CARD_W = 840
DEFAULT_CARD_Y = 1042
DEFAULT_CARD_H = 204
DEFAULT_CUE_DURATION_SEC = 3.5
DEFAULT_FADE_SEC = 0.35


def extract_short_channel_name(channel_name: str, explicit_name: str = "") -> str:
    """Return a short, searchable channel brand name (text before `｜` / `【` / `|`)."""
    raw_explicit = str(explicit_name or "").strip()
    if raw_explicit:
        return raw_explicit
    raw = str(channel_name or "").strip()
    if not raw:
        return ""
    part = CHANNEL_NAME_SPLIT_RE.split(raw, maxsplit=1)[0].strip()
    return part or raw


def _parse_hex_rgb(hex_str: str, fallback: tuple[int, int, int] = (255, 212, 0)) -> tuple[int, int, int]:
    s = str(hex_str or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            pass
    return fallback


def pick_overlay_font(
    market: str,
    size_px: int,
    *,
    bold: bool = True,
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Pick the cleanest installed font for the target market (`ja`, `ko`, or Latin/VI)."""
    mkt = (market or "ja").strip().lower().split("-")[0]
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"

    if mkt == "ja":
        candidates = (
            [
                win_fonts / "YuGothB.ttc",
                ASSETS_FONTS_DIR / "NotoSansJP-Black.ttf",
                win_fonts / "meiryob.ttc",
                win_fonts / "msgothic.ttc",
                ASSETS_FONTS_DIR / "NotoSansJP-Bold.ttf",
            ]
            if bold
            else [
                win_fonts / "YuGothM.ttc",
                win_fonts / "YuGothR.ttc",
                ASSETS_FONTS_DIR / "NotoSansJP-Black.ttf",
                win_fonts / "msgothic.ttc",
            ]
        )
    elif mkt == "ko":
        candidates = [
            win_fonts / ("malgunbd.ttf" if bold else "malgun.ttf"),
            ASSETS_FONTS_DIR / "NotoSansKR-Bold.ttf",
            win_fonts / "segoeuib.ttf",
        ]
    else:
        candidates = [
            ASSETS_FONTS_DIR / ("BeVietnamPro-Bold.ttf" if bold else "BeVietnamPro-Medium.ttf"),
            ASSETS_FONTS_DIR / "InterTight-700.ttf",
            win_fonts / ("segoeuib.ttf" if bold else "segoeui.ttf"),
            win_fonts / "arialbd.ttf",
        ]

    for cand in candidates:
        if cand.is_file():
            try:
                return ImageFont.truetype(str(cand), size_px)
            except OSError:
                continue
    return ImageFont.load_default()


def _fit_text_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    market: str,
    *,
    start_size: int,
    min_size: int,
    max_width: int,
    bold: bool = True,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    size = start_size
    while size >= min_size:
        font = pick_overlay_font(market, size, bold=bold)
        bb = draw.textbbox((0, 0), text, font=font)
        if (bb[2] - bb[0]) <= max_width:
            return font, text
        size -= 2

    font = pick_overlay_font(market, min_size, bold=bold)
    trimmed = text
    while len(trimmed) > 4:
        cand = trimmed + "…"
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_width:
            return font, cand
        trimmed = trimmed[:-1]
    return font, text


def _draw_magnifying_glass(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    radius: int,
    color: tuple[int, int, int, int],
    stroke_w: int,
) -> None:
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), outline=color, width=stroke_w)
    h_start = int(radius * 0.72)
    h_end = int(radius * 1.48)
    draw.line(
        (cx + h_start, cy + h_start, cx + h_end, cy + h_end),
        fill=color,
        width=stroke_w,
    )


def _draw_play_badge(
    draw: ImageDraw.ImageDraw,
    x0: int,
    y0: int,
    badge_w: int,
    badge_h: int,
    *,
    bg_rgba: tuple[int, int, int, int] = (200, 75, 49, 255),
    icon_rgba: tuple[int, int, int, int] = (248, 250, 252, 255),
) -> None:
    radius = max(10, badge_h // 4)
    draw.rounded_rectangle((x0, y0, x0 + badge_w, y0 + badge_h), radius=radius, fill=bg_rgba)
    tri_cx = x0 + badge_w * 0.52
    tri_cy = y0 + badge_h * 0.50
    tri_h = badge_h * 0.36
    tri_w = badge_w * 0.24
    draw.polygon(
        [
            (tri_cx - tri_w * 0.45, tri_cy - tri_h * 0.55),
            (tri_cx - tri_w * 0.45, tri_cy + tri_h * 0.55),
            (tri_cx + tri_w * 0.65, tri_cy),
        ],
        fill=icon_rgba,
    )


def _localized_cue_copy(market: str) -> tuple[str, str]:
    mkt = (market or "ja").strip().lower().split("-")[0]
    if mkt == "ja":
        return "YouTubeで検索", "フル解説はプロフィールのアイコンからも視聴できます"
    if mkt == "vi":
        return "Tìm trên YouTube", "Xem bản phân tích đầy đủ qua nút YouTube trên hồ sơ"
    if mkt == "pl":
        return "Wyszukaj na YouTube", "Pełny materiał znajdziesz też w linku na profilu"
    if mkt == "de":
        return "Auf YouTube suchen", "Die ganze Analyse findest du auch im Profil"
    if mkt == "ko":
        return "YouTube에서 검색", "프로필 아이콘에서도 전체 영상을 볼 수 있습니다"
    return "Search on YouTube", "Full analysis also available via profile link"


def render_search_cue_overlay_png(
    out_png: Path,
    *,
    search_channel_name: str,
    search_keyword: str = "",
    market: str = "ja",
    accent_color: str = "#FFD400",
    canvas_w: int = REF_W,
    canvas_h: int = REF_H,
    card_y: int | None = None,
    subtext_override: str = "",
) -> Path:
    """
    Render a 2x-supersampled transparent RGBA overlay PNG containing a TikTok-safe
    YouTube Search Cue card (no URLs, pure vector icons).
    """
    mkt = (market or "ja").strip().lower().split("-")[0]
    scale = 2
    hi_w, hi_h = canvas_w * scale, canvas_h * scale
    sx = canvas_w / REF_W
    sy = canvas_h / REF_H

    img = Image.new("RGBA", (hi_w, hi_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    card_x = int(DEFAULT_CARD_X * sx * scale)
    card_w = int(DEFAULT_CARD_W * sx * scale)
    card_h = int(DEFAULT_CARD_H * sy * scale)
    eff_y_ref = DEFAULT_CARD_Y if card_y is None else card_y
    card_top = int(eff_y_ref * sy * scale)
    # Clamp strictly inside canvas
    card_top = max(int(80 * sy * scale), min(card_top, hi_h - card_h - int(60 * sy * scale)))
    card_right = card_x + card_w
    card_bottom = card_top + card_h

    accent_rgb = _parse_hex_rgb(accent_color, (255, 212, 0))
    card_radius = int(28 * min(sx, sy) * scale)
    pad_x = int(34 * sx * scale)
    bar_w = int(10 * sx * scale)

    # Soft drop shadow
    shadow_off = int(10 * sy * scale)
    draw.rounded_rectangle(
        (card_x + int(4 * sx * scale), card_top + shadow_off, card_right + int(4 * sx * scale), card_bottom + shadow_off),
        radius=card_radius,
        fill=(0, 0, 0, 120),
    )

    # Dark editorial solid card + left accent bar (opaque so light Shorts cards never ghost through)
    draw.rounded_rectangle(
        (card_x, card_top, card_right, card_bottom),
        radius=card_radius,
        fill=(11, 16, 24, 255),
        outline=(*accent_rgb, 235),
        width=max(2, int(3 * scale)),
    )
    draw.rounded_rectangle(
        (card_x + int(12 * sx * scale), card_top + int(22 * sy * scale), card_x + int(12 * sx * scale) + bar_w, card_bottom - int(22 * sy * scale)),
        radius=bar_w // 2,
        fill=(*accent_rgb, 255),
    )

    header_label, default_subtext = _localized_cue_copy(mkt)
    subtext = (subtext_override or default_subtext).strip()

    ch_clean = str(search_channel_name or "").strip()
    kw_clean = str(search_keyword or "").strip()
    query_core = f"{ch_clean} {kw_clean}".strip() if kw_clean else ch_clean
    if mkt == "ja":
        query_display = f"「{query_core}」"
    else:
        query_display = f"“{query_core}”"

    content_left = card_x + pad_x + bar_w + int(10 * sx * scale)
    content_right = card_right - pad_x
    content_w = max(200, content_right - content_left)

    # Row 1: Play badge + "YouTubeで検索"
    badge_h = int(38 * sy * scale)
    badge_w = int(54 * sx * scale)
    row1_y = card_top + int(24 * sy * scale)
    _draw_play_badge(draw, content_left, row1_y, badge_w, badge_h)

    f_label = pick_overlay_font(mkt, int(30 * min(sx, sy) * scale), bold=True)
    label_x = content_left + badge_w + int(16 * sx * scale)
    l_bb = draw.textbbox((0, 0), header_label, font=f_label)
    label_y = row1_y + (badge_h - (l_bb[3] - l_bb[1])) // 2 - l_bb[1]
    draw.text((label_x, label_y), header_label, font=f_label, fill=(*accent_rgb, 255))

    # Row 2: Search bar pill with vector magnifying glass + query text
    pill_top = row1_y + badge_h + int(16 * sy * scale)
    pill_h = int(68 * sy * scale)
    pill_bottom = pill_top + pill_h
    draw.rounded_rectangle(
        (content_left, pill_top, content_right, pill_bottom),
        radius=int(18 * min(sx, sy) * scale),
        fill=(248, 250, 252, 248),
    )

    icon_r = int(13 * min(sx, sy) * scale)
    icon_cx = content_left + int(30 * sx * scale)
    icon_cy = pill_top + pill_h // 2 - int(2 * sy * scale)
    _draw_magnifying_glass(
        draw,
        icon_cx,
        icon_cy,
        icon_r,
        color=(30, 41, 59, 255),
        stroke_w=max(2, int(4 * scale)),
    )

    query_x = icon_cx + int(34 * sx * scale)
    query_max_w = content_right - query_x - int(22 * sx * scale)
    f_query, fitted_query = _fit_text_font(
        draw,
        query_display,
        mkt,
        start_size=int(38 * min(sx, sy) * scale),
        min_size=int(22 * min(sx, sy) * scale),
        max_width=query_max_w,
        bold=True,
    )
    q_bb = draw.textbbox((0, 0), fitted_query, font=f_query)
    query_y = pill_top + (pill_h - (q_bb[3] - q_bb[1])) // 2 - q_bb[1]
    draw.text((query_x, query_y), fitted_query, font=f_query, fill=(15, 23, 42, 255))

    # Row 3: Subtle guidance footer (zero URLs)
    row3_y = pill_bottom + int(14 * sy * scale)
    f_sub, fitted_sub = _fit_text_font(
        draw,
        subtext,
        mkt,
        start_size=int(21 * min(sx, sy) * scale),
        min_size=int(16 * min(sx, sy) * scale),
        max_width=content_w,
        bold=False,
    )
    s_bb = draw.textbbox((0, 0), fitted_sub, font=f_sub)
    draw.text((content_left, row3_y - s_bb[1]), fitted_sub, font=f_sub, fill=(203, 213, 225, 240))

    final_img = img.resize((canvas_w, canvas_h), Image.Resampling.LANCZOS)
    out_png = Path(out_png).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    final_img.save(out_png, format="PNG")
    return out_png


def probe_video_stream(video_path: Path) -> dict[str, Any]:
    """Read width, height, duration, and audio presence using ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "stream=codec_type,codec_name,width,height,duration",
        "-show_entries",
        "format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout or "{}")
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    dur_raw = v_stream.get("duration") or (data.get("format") or {}).get("duration") or 0.0
    return {
        "width": int(v_stream.get("width") or REF_W),
        "height": int(v_stream.get("height") or REF_H),
        "duration": float(dur_raw),
        "has_audio": has_audio,
    }


def build_tiktok_funnel_video(
    short_mp4: Path,
    *,
    out_mp4: Path | None = None,
    search_channel_name: str,
    search_keyword: str = "",
    market: str = "ja",
    accent_color: str = "#FFD400",
    cue_duration_sec: float = DEFAULT_CUE_DURATION_SEC,
    fade_sec: float = DEFAULT_FADE_SEC,
    card_y: int | None = None,
    overwrite: bool = True,
) -> dict[str, Any]:
    """
    Create `final_tiktok_funnel.mp4` from `final_short.mp4` with a fade-in YouTube Search Cue
    card over the last `cue_duration_sec` seconds. Never modifies `short_mp4`.
    """
    src = Path(short_mp4).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"Không tìm thấy video Short gốc: {src}")

    dst = (Path(out_mp4) if out_mp4 else (src.parent / "final_tiktok_funnel.mp4")).resolve()
    if dst == src:
        raise ValueError("Từ chối ghi đè `final_short.mp4`! Bản YouTube Shorts phải được giữ sạch 100%.")
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Đã tồn tại {dst} (truyền overwrite=True hoặc --force để ghi đè).")

    meta = probe_video_stream(src)
    duration = meta["duration"]
    width, height = meta["width"], meta["height"]
    if duration <= 0.5:
        raise ValueError(f"Thời lượng video quá ngắn để chèn thẻ phễu TikTok ({duration:.2f}s): {src}")

    eff_cue = min(float(cue_duration_sec), max(1.0, duration * 0.4))
    start_t = max(0.0, duration - eff_cue)
    eff_fade = min(float(fade_sec), max(0.08, eff_cue * 0.25))

    dst.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="tiktok_funnel_") as tmp:
        overlay_png = Path(tmp) / "search_cue_overlay.png"
        render_search_cue_overlay_png(
            overlay_png,
            search_channel_name=search_channel_name,
            search_keyword=search_keyword,
            market=market,
            accent_color=accent_color,
            canvas_w=width,
            canvas_h=height,
            card_y=card_y,
        )

        # Render the transparent cue card as a looping RGBA stream so fade alpha applies smoothly.
        fc = (
            f"[1:v]format=rgba,"
            f"fade=t=in:st={start_t:.3f}:d={eff_fade:.3f}:alpha=1[cue];"
            f"[0:v][cue]overlay=0:0:enable='gte(t,{start_t:.3f})':shortest=1[vout]"
        )
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(src),
            "-loop",
            "1",
            "-i",
            str(overlay_png),
            "-filter_complex",
            fc,
            "-map",
            "[vout]",
        ]
        if meta["has_audio"]:
            cmd.extend(["-map", "0:a?", "-c:a", "copy"])
        cmd.extend(
            [
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "19",
                "-pix_fmt",
                "yuv420p",
                "-movflags",
                "+faststart",
                "-shortest",
                str(dst),
            ]
        )
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg lỗi khi dựng final_tiktok_funnel.mp4 (exit={proc.returncode}): {proc.stderr[-800:]}")

    out_meta = probe_video_stream(dst)
    if not dst.is_file() or dst.stat().st_size < 1024:
        raise RuntimeError(f"File đầu ra rỗng hoặc không tồn tại: {dst}")

    return {
        "passed": True,
        "source_mp4": str(src),
        "output_mp4": str(dst),
        "width": out_meta["width"],
        "height": out_meta["height"],
        "source_duration_sec": round(duration, 3),
        "output_duration_sec": round(out_meta["duration"], 3),
        "cue_start_sec": round(start_t, 3),
        "cue_duration_sec": round(eff_cue, 3),
        "search_channel_name": search_channel_name,
        "search_keyword": search_keyword,
        "market": market,
        "size_mb": round(dst.stat().st_size / (1024 * 1024), 2),
    }


def _build_cli() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build short/final_tiktok_funnel.mp4 from short/final_short.mp4")
    p.add_argument("--short-mp4", required=True, help="Clean YouTube Short MP4 input")
    p.add_argument("--out", default="", help="Output MP4 path (default: <parent>/final_tiktok_funnel.mp4)")
    p.add_argument("--channel-name", required=True, help="Channel display or short search name")
    p.add_argument("--keyword", default="", help="Concise search keyword appended to channel name")
    p.add_argument("--market", default="ja", help="Target market code (ja, vi, pl, de, ko...)")
    p.add_argument("--accent-color", default="#FFD400", help="Hex accent color for cue card")
    p.add_argument("--cue-sec", type=float, default=DEFAULT_CUE_DURATION_SEC, help="Overlay duration at end of video")
    p.add_argument("--card-y", type=int, default=None, help="Optional Y top coordinate in 1080x1920 reference space")
    p.add_argument("--no-overwrite", action="store_true")
    return p


def main() -> int:
    args = _build_cli().parse_args()
    out_p = Path(args.out) if args.out else None
    res = build_tiktok_funnel_video(
        Path(args.short_mp4),
        out_mp4=out_p,
        search_channel_name=extract_short_channel_name(args.channel_name),
        search_keyword=args.keyword,
        market=args.market,
        accent_color=args.accent_color,
        cue_duration_sec=args.cue_sec,
        card_y=args.card_y,
        overwrite=not args.no_overwrite,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
