#!/usr/bin/env python3
"""
Dark-Mode Documentary Video Builder (`doc_builder.py`)
for YouTube Channel "Góc Nhìn Của Vũ" (`@GocNhinCuaVu`).

End-to-end 4-layer assembly pipeline:
  1. Parses `.json` or `.md` Visual Cue Sheet (`doc_schema.py`) supporting:
       - `chart` (`line`, `bar`, `horizontal_bar`, `donut`, `ranking`)
       - `map` (offline vector dark map with smooth pan/zoom, highlights, routes, pins)
       - `flow` (nodes, animated dashed edges, green/red compare_boxes, punchline_text)
       - `broll` / `photo` (`safe_crop_zoom`, `credit`, anti-jitter Ken Burns)
       - Automatic minimalist `title_card` + `whoosh` SFX at Act transitions.
  2. Flexible aspect ratio: `16:9` (1920x1080 @ 30fps) or `9:16` (1080x1920 @ 30fps).
  3. Audio-driven sync & anti-monotone TTS:
       - Supports VieNeu-TTS 48kHz (`vndub.cmd`, per-scene cached), Edge-TTS fallback,
         or external recorded `--audio` + `--srt`.
       - Inserts natural `0.35s-0.55s` pauses at paragraph/punchline breaks.
       - Locks chart callouts & flow punchlines to spoken keyword timestamps.
  4. Visual Hygiene & Retention Pacing:
       - Warns & auto-splits `broll`/`photo` scenes > 6s into 3-6s sub-cuts.
       - Upscaled Lanczos -> `zoompan` Ken Burns (zero jitter on still photos).
       - `safe_crop_zoom` (default 1.08) + optional `crop_margins` to remove foreign logos/subs.
       - Top-right channel watermark (`logo_avatar_1x1.png` + "Góc Nhìn Của Vũ") &
         bottom-left `Credit: ...` badge rendered via crisp local Be Vietnam Pro PNG overlays.
  5. Documentary Audio Mastering (`-14 LUFS`, `-22..-25dB` sidechain ducking, `assets/sfx/`).
  6. Cross-platform GPU encoding (`h264_nvenc` -> `h264_videotoolbox` -> `libx264`).
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import math
import os
import re
import subprocess
import wave
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from rich.console import Console

from audio_mastering import build_documentary_master_audio
from doc_renderer import DocGraphicsRenderer
from doc_schema import audit_and_split_retention_pacing, load_documentary_project
from hw_accel import describe_accel, get_active_encoder, run_ffmpeg_encoded, video_encode_args
from incremental_cache import (
    BuildCacheManager,
    atomic_tmp_media_path,
    canonical_json_hash,
    file_stat_fingerprint,
    normalize_wav_to_48k_pcm,
    parse_raw_srt_blocks,
    read_wav_duration,
)
from vn_editorial import (
    build_runtime_pronunciation_dict,
    expand_special_symbols_for_tts,
    inject_documentary_pauses,
    sanitize_narration_and_extract_highlights,
)

console = Console()
ROOT_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
LOGO_PATH = ROOT_DIR / "assets" / "goc_nhin_vu" / "logo_avatar_1x1.png"
VOICE_SR = 48000


def _probe_duration(path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip() or 0.0)


def _format_srt_ts(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def _load_bvp_font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    mapping = {
        "black": "BeVietnamPro-Black.ttf",
        "semibold": "BeVietnamPro-SemiBold.ttf",
        "bold": "BeVietnamPro-Bold.ttf",
        "extrabold": "BeVietnamPro-ExtraBold.ttf",
        "regular": "BeVietnamPro-Regular.ttf",
        "medium": "BeVietnamPro-Medium.ttf",
    }
    cand = FONTS_DIR / mapping.get(weight, "BeVietnamPro-SemiBold.ttf")
    if cand.exists():
        return ImageFont.truetype(str(cand), size)
    for fallback in (Path(r"C:\Windows\Fonts\segoeuib.ttf"), Path(r"C:\Windows\Fonts\arialbd.ttf")):
        if fallback.exists():
            return ImageFont.truetype(str(fallback), size)
    return ImageFont.load_default()  # type: ignore[return-value]


def _make_watermark_png(
    out_png: Path,
    width: int,
    height: int,
    channel_name: str = "@GocNhinCuaVu",
    subscribe_badge_cfg: dict[str, Any] | None = None,
) -> Path:
    """
    Creates the fixed top-right @GocNhinCuaVu watermark PNG per Design System spec (Phần 3.1):
    `top: 36px; right: 48px`, font size `24px`, opacity `45%` (`#F0F6FC`),
    and optionally composites the floating corner Subscribe badge (`subscribe_badge.py`).
    """
    is_vert = height > width
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    raw_label = (channel_name or "").strip()
    if not raw_label or raw_label.lower() in ("góc nhìn của vũ", "goc nhin cua vu", "goc_nhin_vu"):
        label = "@GocNhinCuaVu"
    else:
        label = raw_label

    margin_r = 48 if not is_vert else 44
    margin_t = 36 if not is_vert else 72
    font = _load_bvp_font("semibold", 24 if not is_vert else 26)

    bb = draw.textbbox((0, 0), label, font=font)
    tw = bb[2] - bb[0]
    tx = width - margin_r - tw - bb[0]
    ty = margin_t - bb[1]

    draw.text((tx + 1, ty + 1), label, font=font, fill=(13, 17, 23, 76))
    draw.text((tx, ty), label, font=font, fill=(240, 246, 252, 115))

    if isinstance(subscribe_badge_cfg, dict) and subscribe_badge_cfg.get("active"):
        from subscribe_badge import compute_badge_position_px, render_subscribe_badge_png

        tmp_badge = out_png.parent / f"_tmp_sub_badge_{width}x{height}.png"
        render_subscribe_badge_png(tmp_badge, subscribe_badge_cfg, canvas_w=width, canvas_h=height)
        try:
            with Image.open(tmp_badge) as b_im:
                b_rgba = b_im.convert("RGBA")
                bx, by = compute_badge_position_px(
                    subscribe_badge_cfg,
                    canvas_w=width,
                    canvas_h=height,
                    badge_w=b_rgba.width,
                    badge_h=b_rgba.height,
                )
                img.alpha_composite(b_rgba, dest=(bx, by))
        finally:
            tmp_badge.unlink(missing_ok=True)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def _make_credit_png(out_png: Path, width: int, height: int, credit: str) -> Path:
    """Renders a clean >=26px `Nguồn: ...` badge PNG using local Be Vietnam Pro (zero text < 24px)."""
    is_vert = height > width
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    text = credit.strip()
    if text and not text.lower().startswith(("credit", "nguồn", "ảnh", "tư liệu")):
        text = f"Nguồn: {text}"
    font = _load_bvp_font("medium", 26 if not is_vert else 26)
    bb = draw.textbbox((0, 0), text, font=font)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    pad_x, pad_y = 18, 10
    x0 = 64 if not is_vert else 48
    y0 = (height - 44 - (th + pad_y * 2)) if not is_vert else (height - 390 - (th + pad_y * 2))

    draw.rounded_rectangle(
        [x0, y0, x0 + tw + pad_x * 2, y0 + th + pad_y * 2],
        radius=8,
        fill=(22, 27, 34, 224),
        outline=(48, 54, 61, 230),
        width=2,
    )
    draw.text((x0 + pad_x - bb[0], y0 + pad_y - bb[1]), text, font=font, fill=(139, 148, 158, 245))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def _build_dark_doc_thumbnail(thumb_cfg: dict[str, Any], run_dir: Path, is_long_fmt: bool = True) -> dict[str, Any]:
    """
    Renders a bespoke Dark-Mode `#0D1117` YouTube Thumbnail (`thumbnail_16x9.jpg` / `thumbnail_9x16.jpg`)
    obeying Pre-Publish Gate #4 (3-Second Rule):
      - 3-5 giant words occupying >= 1/3 frame (`#FFFFFF` White + `#F59E0B` Amber on `#0D1117` Dark Canvas)
      - Text-free diverging vector visual on right side (zero competing text clutter!)
      - Zero bottom `subline` (bottom-right duration badge safe zone 100% clear).
    """
    tw, th = (1280, 720) if is_long_fmt else (1080, 1920)
    img = Image.new("RGBA", (tw, th), (13, 17, 23, 255))
    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle #161B22 coordinate grid
    step = 64
    for gx in range(0, tw, step):
        draw.line([(gx, 0), (gx, th)], fill=(22, 27, 34, 210), width=1)
    for gy in range(0, th, step):
        draw.line([(0, gy), (tw, gy)], fill=(22, 27, 34, 210), width=1)

    # Text-free diverging graphic visual card (right side on 16:9, upper-mid on 9:16)
    if is_long_fmt:
        cx0, cy0, cx1, cy1 = 790, 88, 1222, 616
    else:
        cx0, cy0, cx1, cy1 = 84, 240, 996, 860

    draw.rounded_rectangle([cx0, cy0, cx1, cy1], radius=16, fill=(22, 27, 34, 255), outline=(48, 54, 61, 255), width=3)
    base_y = cy1 - 58
    draw.line([(cx0 + 40, base_y), (cx1 - 40, base_y)], fill=(139, 148, 158, 180), width=3)
    for frac in (0.33, 0.66):
        gy = int(base_y - (cy1 - cy0 - 130) * frac)
        draw.line([(cx0 + 40, gy), (cx1 - 40, gy)], fill=(48, 54, 61, 180), width=2)

    # Emerald bar (left) vs Surging Crimson bar (right) + Amber arrow
    bw = 118 if is_long_fmt else 210
    b1_x = cx0 + (72 if is_long_fmt else 160)
    b1_h = int((cy1 - cy0) * 0.36)
    b2_x = cx1 - (72 if is_long_fmt else 160) - bw
    b2_h = int((cy1 - cy0) * 0.72)
    draw.rounded_rectangle([b1_x, base_y - b1_h, b1_x + bw, base_y], radius=10, fill=(16, 185, 129, 255))
    draw.rounded_rectangle([b2_x, base_y - b2_h, b2_x + bw, base_y], radius=10, fill=(239, 68, 68, 255))

    # Upward Amber surge arrow between bars
    ax0, ay0 = b1_x + bw // 2, base_y - b1_h - 24
    ax1, ay1 = b2_x + bw // 2 - 12, base_y - b2_h - 22
    draw.line([(ax0, ay0), (ax1, ay1)], fill=(245, 158, 11, 255), width=7)
    draw.polygon([(ax1 + 14, ay1 - 8), (ax1 - 14, ay1 - 6), (ax1 + 2, ay1 + 18)], fill=(245, 158, 11, 255))

    # Prepare 2-tier high-impact copy (#FFFFFF + #F59E0B)
    kicker = str(thumb_cfg.get("kicker") or "").strip().upper()
    line1 = str(thumb_cfg.get("highlight_metric") or "").strip().upper()
    line2 = str(thumb_cfg.get("headline") or "").strip().upper()
    if not line1 and line2:
        words = line2.split()
        if len(words) >= 4:
            mid = len(words) // 2
            line1 = " ".join(words[:mid])
            line2 = " ".join(words[mid:])

    max_text_w = 690 if is_long_fmt else 912
    left_x = 64 if is_long_fmt else 84

    def _fit_font(txt: str, start_sz: int) -> ImageFont.FreeTypeFont:
        sz = start_sz
        while sz >= 52:
            f = _load_bvp_font("black", sz)
            bb = draw.textbbox((0, 0), txt, font=f)
            if (bb[2] - bb[0]) <= max_text_w:
                return f
            sz -= 4
        return _load_bvp_font("black", 52)

    blocks: list[tuple[str, ImageFont.FreeTypeFont, tuple[int, int, int, int]]] = []
    if kicker:
        fk = _load_bvp_font("extrabold", 34)
        blocks.append((kicker, fk, (139, 148, 158, 255)))
    if line1:
        f1 = _fit_font(line1, 118 if is_long_fmt else 132)
        blocks.append((line1, f1, (255, 255, 255, 255)))
    if line2:
        f2 = _fit_font(line2, 114 if is_long_fmt else 128)
        blocks.append((line2, f2, (245, 158, 11, 255)))

    heights = []
    for txt, fnt, _ in blocks:
        bb = draw.textbbox((0, 0), txt, font=fnt)
        heights.append((bb[3] - bb[1], bb))
    gap_y = 26
    total_h = sum(h for h, _ in heights) + gap_y * max(0, len(blocks) - 1)
    cur_y = ((th - total_h) // 2 - 12) if is_long_fmt else 960

    # Accent vertical bar beside giant copy
    draw.rounded_rectangle([left_x - 24, cur_y + 8, left_x - 12, cur_y + total_h - 4], radius=4, fill=(245, 158, 11, 255))

    for idx, (txt, fnt, col) in enumerate(blocks):
        bh, bb = heights[idx]
        tx = left_x - bb[0]
        ty = cur_y - bb[1]
        draw.text((tx + 4, ty + 6), txt, font=fnt, fill=(0, 0, 0, 210))
        draw.text((tx, ty), txt, font=fnt, fill=col)
        cur_y += bh + gap_y

    out_jpg = run_dir / ("thumbnail_16x9.jpg" if is_long_fmt else "thumbnail_9x16.jpg")
    img.convert("RGB").save(out_jpg, "JPEG", quality=95, optimize=True)
    return {
        "thumbnail_path": str(out_jpg.resolve()),
        "width": tw,
        "height": th,
        "engine": "dark_doc_0d1117",
    }


BANNED_METAPHOR_TOKENS = ("yacht", "du_thuyen", "sewing_machine", "may_khau", "us_suburb_house", "generic_traffic_loop")


def _probe_media_dimensions(path: Path) -> tuple[int, int]:
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        parts = (res.stdout.strip().splitlines() or [""])[0].split("x")
        if len(parts) >= 2:
            return int(parts[0]), int(parts[1])
    except Exception:
        pass
    return 1920, 1080


def _enforce_media_hygiene_quarantine(scene_id: str, spec: dict[str, Any], fp: Path) -> None:
    if bool(spec.get("mirror")) or bool(spec.get("hflip")) or "hflip" in str(spec.get("vf") or "").lower():
        raise ValueError(f"[Visual Hygiene Quarantine] Scene '{scene_id}' chứa cờ lật gương `hflip`/`mirror` bị cấm tuyệt đối!")
    combined_meta = f"{fp.name} {spec.get('keywords', '')} {spec.get('tags', '')} {spec.get('headline', '')}".lower()
    for banned in BANNED_METAPHOR_TOKENS:
        if banned in combined_meta:
            raise ValueError(f"[Visual Hygiene Quarantine] Scene '{scene_id}' vi phạm danh sách từ khóa ẩn dụ sáo rỗng bị cấm: '{banned}'!")


def _pad_and_trim_segment_wav(wav_path: Path, lead_pad_ms: int = 150, tail_pad_ms: int = 150) -> None:
    """
    Phần 5 Bước 1:
      - NEVER trims leading audio onset (0% risk of cutting first syllable).
      - Only trims trailing silence if < -50 dBFS (`|pcm| <= 104`) continuously for > 0.35s.
      - Prepends `lead_pad_ms` (150ms) and appends `tail_pad_ms` (150ms) clean silence at 48kHz.
    """
    import numpy as np

    with wave.open(str(wav_path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())

    if sw != 2 or not raw:
        return
    arr = np.frombuffer(raw, dtype=np.int16)
    if ch > 1:
        arr = arr.reshape(-1, ch)[:, 0]

    thresh = 104  # ~ -50 dBFS on int16
    non_silent = np.flatnonzero(np.abs(arr) > thresh)
    if non_silent.size > 0:
        last_active = int(non_silent[-1])
        tail_len = len(arr) - 1 - last_active
        if tail_len > int(0.35 * sr):
            keep_tail = int(0.04 * sr)
            arr = arr[: min(len(arr), last_active + 1 + keep_tail)]

    lead_samples = max(0, int(round((lead_pad_ms / 1000.0) * sr)))
    tail_samples = max(0, int(round((tail_pad_ms / 1000.0) * sr)))
    padded = np.concatenate(
        [
            np.zeros(lead_samples, dtype=np.int16),
            arr.astype(np.int16),
            np.zeros(tail_samples, dtype=np.int16),
        ]
    )
    tmp_p = wav_path.with_suffix(".pad.wav")
    with wave.open(str(tmp_p), "wb") as wf_out:
        wf_out.setnchannels(1)
        wf_out.setsampwidth(2)
        wf_out.setframerate(sr)
        wf_out.writeframes(padded.tobytes())
    os.replace(tmp_p, wav_path)


def _build_display_srt_cues(
    text_display: str,
    seg_start_s: float,
    spoken_dur_s: float,
    *,
    lead_pad_s: float = 0.15,
    tail_pad_s: float = 0.15,
    is_vertical: bool = False,
) -> list[dict[str, Any]]:
    """
    Maps `text_display` (preserving exact international proper nouns & crisp numbers)
    onto clean subtitle cues across `[seg_start_s + lead_pad_s, seg_start_s + spoken_dur_s - tail_pad_s]`.
    Uses 4-6 words/cue for 9:16 Shorts (Phần 5 Bước 3) and 8-13 words/cue for 16:9 `.srt`.
    """
    txt = " ".join((text_display or "").strip().split())
    if not txt:
        return []
    words = txt.split(" ")
    target_words = 5 if is_vertical else 10
    max_words = 6 if is_vertical else 13

    chunks: list[str] = []
    cur: list[str] = []
    for w in words:
        cur.append(w)
        ends_clause = w.endswith((".", ",", ";", ":", "?", "!"))
        if len(cur) >= max_words or (len(cur) >= target_words and ends_clause):
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        if chunks and len(cur) <= 2:
            chunks[-1] = chunks[-1] + " " + " ".join(cur)
        else:
            chunks.append(" ".join(cur))

    t0 = seg_start_s + min(lead_pad_s, spoken_dur_s * 0.15)
    t1 = seg_start_s + max(t0 - seg_start_s + 0.25, spoken_dur_s - min(tail_pad_s, spoken_dur_s * 0.12))
    span = max(0.25, t1 - t0)

    weights = [max(1, sum(max(1, len(tok)) for tok in ch_txt.split())) for ch_txt in chunks]
    total_w = float(sum(weights)) or 1.0

    cues: list[dict[str, Any]] = []
    acc = t0
    for i, ch_txt in enumerate(chunks):
        dur_i = span * (weights[i] / total_w)
        end_i = t1 if i == len(chunks) - 1 else (acc + dur_i)
        cues.append(
            {
                "start": round(acc, 3),
                "end": round(max(acc + 0.18, end_i), 3),
                "text": ch_txt,
            }
        )
        acc = end_i
    return cues


def _write_shorts_ass_subtitles(cues: list[dict[str, Any]], ass_path: Path, width: int = 1080, height: int = 1920) -> Path:
    """
    Phần 5 Bước 3 (Shorts 9:16):
      4-6 words/line, `margin-bottom: 380px` on 1920px frame, 64px Bold,
      highlighting numeric tokens in Amber `#F59E0B` (`&H000B9EF5&`).
    """
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: ShortsClean,Be Vietnam Pro,64,&H00FCF6F0,&H000B9EF5,&H0017110D,&H9617110D,"
        "-1,0,0,0,100,100,0,0,1,4,2,2,56,56,380,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    def _fmt_ass_ts(sec: float) -> str:
        cs_total = max(0, int(round(sec * 100)))
        h, rem = divmod(cs_total, 360000)
        m, rem = divmod(rem, 6000)
        s, cs = divmod(rem, 100)
        return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"

    def _color_numbers(txt: str) -> str:
        tokens = txt.split(" ")
        out_t: list[str] = []
        for tok in tokens:
            if re.search(r"\d", tok):
                out_t.append(r"{\c&H000B9EF5&}" + tok + r"{\c&H00FCF6F0&}")
            else:
                out_t.append(tok)
        return " ".join(out_t)

    ev_lines: list[str] = []
    for c in cues:
        ev_lines.append(
            f"Dialogue: 0,{_fmt_ass_ts(float(c['start']))},{_fmt_ass_ts(float(c['end']))},"
            f"ShortsClean,,0,0,380,,{_color_numbers(str(c['text']))}"
        )
    ass_path.write_text(header + "\n".join(ev_lines) + "\n", encoding="utf-8")
    return ass_path


async def _synth_edge_scene_wav(
    text: str,
    wav_out: Path,
    srt_out: Path,
    voice: str = "vi-VN-NamMinhNeural",
    rate: str = "+2%",
) -> None:
    import edge_tts

    tmp_mp3 = wav_out.with_suffix(".edge.mp3")
    audio_bytes = bytearray()
    events: list[dict[str, Any]] = []

    last_err: Exception | None = None
    for attempt in range(6):
        b_mode = "SentenceBoundary" if attempt < 4 else "WordBoundary"
        audio_bytes.clear()
        events.clear()
        comm = edge_tts.Communicate(text=text, voice=voice, rate=rate, boundary=b_mode)
        try:
            async for chunk in comm.stream():
                ctype = chunk.get("type")
                if ctype == "audio":
                    audio_bytes.extend(chunk["data"])
                elif ctype in ("WordBoundary", "SentenceBoundary"):
                    st = chunk["offset"] / 10_000_000.0
                    en = (chunk["offset"] + chunk["duration"]) / 10_000_000.0
                    events.append({"start": st, "end": en, "text": (chunk.get("text") or "").strip()})
            if audio_bytes:
                break
        except Exception as exc:
            last_err = exc
            await asyncio.sleep(0.7 * (attempt + 1))
            continue
    if not audio_bytes and last_err is not None:
        raise last_err

    tmp_mp3.write_bytes(bytes(audio_bytes))
    try:
        normalize_wav_to_48k_pcm(tmp_mp3, wav_out)
    finally:
        tmp_mp3.unlink(missing_ok=True)

    # Group words into clean ~6-word SRT cues for alignment & captions
    cues: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    for ev in events:
        if not ev["text"]:
            continue
        buf.append(ev)
        if len(buf) >= 6 or ev["text"].endswith((".", ",", "!", "?", ";", ":")):
            cues.append(
                {
                    "start": buf[0]["start"],
                    "end": max(buf[-1]["end"], buf[0]["start"] + 0.25),
                    "text": " ".join(x["text"] for x in buf),
                }
            )
            buf = []
    if buf:
        cues.append({"start": buf[0]["start"], "end": max(buf[-1]["end"], buf[0]["start"] + 0.3), "text": " ".join(x["text"] for x in buf)})

    if not cues:
        dur = read_wav_duration(wav_out)
        cues = [{"start": 0.0, "end": max(0.3, dur), "text": text}]

    lines = [
        f"{i}\n{_format_srt_ts(c['start'])} --> {_format_srt_ts(c['end'])}\n{c['text']}\n"
        for i, c in enumerate(cues, 1)
    ]
    srt_out.write_text("\n".join(lines), encoding="utf-8")


def _synth_vieneu_scene_wav(
    clean_text: str,
    directed_text: str,
    wav_out: Path,
    srt_out: Path,
    *,
    vndub_cmd: Path,
    voice: str,
    speed: float,
    lufs: float,
    cache_dir: Path,
    takes: int = 2,
    enable_qc: bool = True,
) -> None:
    tts_ready = expand_special_symbols_for_tts(directed_text)
    base_dict = ROOT_DIR / "config" / "pronunciation_vi.json"
    d_hash = canonical_json_hash({"text": clean_text}, length=12)
    dict_path = cache_dir / f"dict_{d_hash}.json"
    if not dict_path.exists():
        build_runtime_pronunciation_dict(clean_text, base_dict, dict_path)

    txt_in = wav_out.with_suffix(".txt")
    txt_in.write_text(tts_ready + "\n", encoding="utf-8")
    tmp_wav = atomic_tmp_media_path(wav_out, "vn")
    tmp_srt = tmp_wav.with_suffix(".srt")
    # Clamp VieNeu speed inside [0.94..1.06] so vndub NEVER crosses its >=7.5% WSOLA time-stretch threshold
    safe_speed = max(0.94, min(1.06, float(speed)))
    try:
        cmd = [
            str(vndub_cmd),
            "speak",
            "-f", str(txt_in.resolve()),
            "-o", str(tmp_wav.resolve()),
            "--engine", "vieneu",
            "--voice", voice,
            "--style", "podcast",
            "--speed", f"{safe_speed:.2f}",
            "--takes", str(max(1, int(takes))),
            "--lufs", str(min(-16.0, float(lufs))),
            "--qc", "on" if enable_qc else "off",
            "--cast", "off",
            "--no-gemini",
            "--dict", str(dict_path.resolve()),
        ]
        res = subprocess.run(cmd, cwd=str(vndub_cmd.parent), capture_output=True, text=True)
        if res.returncode != 0 or not tmp_wav.exists():
            raise RuntimeError(f"VieNeu vndub failed (rc={res.returncode}): {res.stderr or res.stdout}")
        normalize_wav_to_48k_pcm(tmp_wav, wav_out)
        if tmp_srt.exists():
            os.replace(tmp_srt, srt_out)
        else:
            dur = read_wav_duration(wav_out)
            srt_out.write_text(f"1\n00:00:00,000 --> {_format_srt_ts(dur)}\n{clean_text}\n", encoding="utf-8")
    finally:
        tmp_wav.unlink(missing_ok=True)
        tmp_srt.unlink(missing_ok=True)


def _find_keyword_ratio_in_cues(trigger: str, cues: list[dict[str, Any]], dur: float) -> float | None:
    if not trigger or not cues or dur <= 0.5:
        return None
    needle_tokens = [w for w in re.sub(r"[^\wÀ-ỹ\s]", " ", trigger.lower()).split() if w]
    if not needle_tokens:
        return None
    needle_str = " ".join(needle_tokens[:4])
    for c in cues:
        c_norm = " ".join(re.sub(r"[^\wÀ-ỹ\s]", " ", (c.get("text") or "").lower()).split())
        if needle_str in c_norm or any(tok in c_norm for tok in needle_tokens if re.search(r"\d", tok)):
            return max(0.15, min(0.85, float(c["start"]) / dur))
    return None


def _render_photo_clip(
    *,
    img_path: Path,
    duration: float,
    width: int,
    height: int,
    fps: int,
    safe_crop_zoom: float,
    crop_margins: dict[str, Any],
    ken_burns: str,
    credit: str,
    out_mp4: Path,
    cache_dir: Path,
    use_cache: bool,
) -> tuple[Path, bool]:
    """
    Renders a still photo with Visual Hygiene (`safe_crop_zoom` + optional margins)
    and anti-jitter Ken Burns (`upscale 2.5x Lanczos -> zoompan 1.00..1.07 @ 30fps`)
    plus bottom-left `Credit: ...` badge PNG overlay.
    """
    enc = get_active_encoder()
    h_key = canonical_json_hash(
        {
            "mode": "doc_photo_v1",
            "src": file_stat_fingerprint(img_path),
            "dur": round(duration, 3),
            "w": width,
            "h": height,
            "fps": fps,
            "zoom": round(safe_crop_zoom, 3),
            "margins": crop_margins,
            "kb": ken_burns,
            "credit": credit,
            "enc": enc,
        },
        length=20,
    )
    target = out_mp4 if out_mp4 else (cache_dir / f"photo_{h_key}.mp4")
    if use_cache and target.exists() and target.stat().st_size > 2048:
        return target, True

    n_frames = max(15, int(round(duration * fps)))
    lanczos = "flags=lanczos+accurate_rnd+full_chroma_int"

    # Build optional margin trim + safe_crop_zoom crop BEFORE upscale
    m_top = max(0.0, min(0.25, float(crop_margins.get("top", 0.0))))
    m_bot = max(0.0, min(0.25, float(crop_margins.get("bottom", 0.0))))
    m_left = max(0.0, min(0.25, float(crop_margins.get("left", 0.0))))
    m_right = max(0.0, min(0.25, float(crop_margins.get("right", 0.0))))

    pre_crops: list[str] = []
    if (m_top + m_bot + m_left + m_right) > 0.001:
        cw = max(0.5, 1.0 - m_left - m_right)
        ch = max(0.5, 1.0 - m_top - m_bot)
        pre_crops.append(f"crop=iw*{cw:.4f}:ih*{ch:.4f}:iw*{m_left:.4f}:ih*{m_top:.4f}")
    if safe_crop_zoom > 1.005:
        inv = 1.0 / safe_crop_zoom
        pre_crops.append(f"crop=iw*{inv:.4f}:ih*{inv:.4f}:(iw-ow)/2:(ih-oh)/2")
    crop_chain = (",".join(pre_crops) + ",") if pre_crops else ""

    # Upscale 2.5x before zoompan to completely eliminate sub-pixel Ken Burns jitter!
    up_w, up_h = int(width * 2.5), int(height * 2.5)
    kb = (ken_burns or "zoom_in").lower()
    if kb == "zoom_out":
        z_expr = f"max(1.0,1.07-0.07*on/{n_frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif kb == "pan_right":
        z_expr = "1.06"
        x_expr = f"(iw-iw/zoom)*on/{n_frames}"
        y_expr = "ih/2-(ih/zoom/2)"
    elif kb == "pan_left":
        z_expr = "1.06"
        x_expr = f"(iw-iw/zoom)*(1-on/{n_frames})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        # Default smooth zoom_in 1.00 -> 1.07
        z_expr = f"min(1.07,1.0+0.07*on/{n_frames})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    base_vf = (
        f"[0:v]{crop_chain}"
        f"scale={up_w}:{up_h}:force_original_aspect_ratio=increase:{lanczos},"
        f"crop={up_w}:{up_h},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={width}x{height}:fps={fps},"
        f"eq=contrast=1.04:brightness=-0.03:saturation=0.95,setsar=1"
    )

    credit_png: Path | None = None
    if credit.strip():
        credit_png = cache_dir / f"credit_{canonical_json_hash({'c': credit, 'w': width, 'h': height}, 12)}.png"
        if not credit_png.exists():
            _make_credit_png(credit_png, width, height, credit)

    tmp_mp4 = atomic_tmp_media_path(target, "photo")
    try:
        if credit_png is not None:
            fc = f"{base_vf}[v0];[v0][1:v]overlay=0:0:format=auto,setsar=1[v]"
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-framerate", str(fps), "-i", str(img_path.resolve()),
                    "-i", str(credit_png.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        else:
            fc = f"{base_vf}[v]"
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-framerate", str(fps), "-i", str(img_path.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        os.replace(tmp_mp4, target)
    finally:
        tmp_mp4.unlink(missing_ok=True)
    return target, False


def _make_archival_frame_overlay_png(
    out_png: Path,
    width: int,
    height: int,
    box_rect: tuple[int, int, int, int],
    credit: str,
    headline: str = "",
) -> Path:
    """
    Renders the crisp Dark-Mode `#0D1117` outer frame + `#30363D` card border
    and top-left `TƯ LIỆU / NGUỒN:` (>=26px) header badge for `MOD_ARCHIVAL_CLEAN`.
    """
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    x0, y0, x1, y1 = box_rect

    draw.rounded_rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], radius=12, fill=(0, 0, 0, 0), outline=(48, 54, 61, 255), width=2)

    raw_src = (credit or "").strip()
    if raw_src.lower().startswith(("nguồn:", "credit:", "tư liệu:")):
        raw_src = raw_src.split(":", 1)[1].strip()
    badge_txt = f"TƯ LIỆU / NGUỒN: {raw_src}" if raw_src else "TƯ LIỆU LƯU TRỮ"
    if headline.strip():
        badge_txt = f"{badge_txt}  —  {headline.strip()}"

    font_b = _load_bvp_font("semibold", 26)
    bb = draw.textbbox((0, 0), badge_txt, font=font_b)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    bx = x0 + 20
    by = max(18, y0 + 18)
    pad_x, pad_y = 18, 10
    dot_r = 6

    draw.rounded_rectangle(
        [bx, by, bx + pad_x * 2 + dot_r * 2 + 12 + tw, by + th + pad_y * 2],
        radius=8,
        fill=(13, 17, 23, 228),
        outline=(48, 54, 61, 240),
        width=2,
    )
    cy = by + (th + pad_y * 2) // 2
    draw.ellipse([bx + pad_x, cy - dot_r, bx + pad_x + dot_r * 2, cy + dot_r], fill=(245, 158, 11, 255))
    draw.text(
        (bx + pad_x + dot_r * 2 + 12 - bb[0], by + pad_y - bb[1]),
        badge_txt,
        font=font_b,
        fill=(240, 246, 252, 248),
    )
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def _render_archival_clean_clip(
    *,
    media_path: Path,
    duration: float,
    start: float,
    speed: float,
    width: int,
    height: int,
    fps: int,
    frame_area_pct: float,
    crop_margins: dict[str, Any],
    credit: str,
    headline: str,
    out_mp4: Path | None,
    cache_dir: Path,
    use_cache: bool,
) -> tuple[Path, bool]:
    """
    `MOD_ARCHIVAL_CLEAN` (Phần 3.2 & 3.3):
      - Places real archival video or photo inside an 84%-area bordered frame on `#0D1117` canvas.
      - Preserves true aspect ratio (`force_original_aspect_ratio=decrease`), ZERO stretching,
        ZERO blurred sidebars, ZERO `hflip`.
      - Adds crisp top-left `TƯ LIỆU / NGUỒN:` badge (>= 26px).
    """
    is_image = media_path.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".bmp")
    enc = get_active_encoder()
    area_ratio = max(0.64, min(0.90, float(frame_area_pct or 0.84)))
    lin_scale = math.sqrt(area_ratio)
    box_w = int(round((width * lin_scale) / 2.0) * 2)
    box_h = int(round((height * lin_scale) / 2.0) * 2)
    box_x = (width - box_w) // 2
    box_y = max(48, (height - box_h) // 2 + (10 if height < width else 0))
    if box_y + box_h > height - 24:
        box_y = (height - box_h) // 2

    h_key = canonical_json_hash(
        {
            "mode": "mod_archival_clean_v1",
            "src": file_stat_fingerprint(media_path),
            "start": round(start, 3),
            "dur": round(duration, 3),
            "spd": round(speed, 3),
            "w": width,
            "h": height,
            "fps": fps,
            "area": round(area_ratio, 3),
            "margins": crop_margins,
            "credit": credit,
            "headline": headline,
            "enc": enc,
        },
        length=20,
    )
    target = out_mp4 if out_mp4 else (cache_dir / f"archival_{h_key}.mp4")
    if use_cache and target.exists() and target.stat().st_size > 2048:
        return target, True

    m_top = max(0.0, min(0.25, float(crop_margins.get("top", 0.0))))
    m_bot = max(0.0, min(0.25, float(crop_margins.get("bottom", 0.0))))
    m_left = max(0.0, min(0.25, float(crop_margins.get("left", 0.0))))
    m_right = max(0.0, min(0.25, float(crop_margins.get("right", 0.0))))
    crop_in = ""
    if (m_top + m_bot + m_left + m_right) > 0.001:
        cw = max(0.5, 1.0 - m_left - m_right)
        ch = max(0.5, 1.0 - m_top - m_bot)
        crop_in = f"crop=iw*{cw:.4f}:ih*{ch:.4f}:iw*{m_left:.4f}:ih*{m_top:.4f},"

    ovr_png = cache_dir / f"arch_ovr_{canonical_json_hash({'w': width, 'h': height, 'r': [box_x, box_y, box_x + box_w, box_y + box_h], 'c': credit, 'hl': headline}, 14)}.png"
    if not ovr_png.exists():
        _make_archival_frame_overlay_png(ovr_png, width, height, (box_x, box_y, box_x + box_w, box_y + box_h), credit, headline)

    lanczos = "flags=lanczos+accurate_rnd+full_chroma_int"
    n_frames = max(15, int(round(duration * fps)))
    tmp_mp4 = atomic_tmp_media_path(target, "archival")

    try:
        if is_image:
            up_w, up_h = int(box_w * 2.0), int(box_h * 2.0)
            z_expr = f"min(1.045,1.0+0.045*on/{n_frames})"
            fc = (
                f"color=c=#0D1117:s={width}x{height}:r={fps}:d={duration:.3f},format=yuv420p[bg];"
                f"color=c=#161B22:s={box_w}x{box_h}:r={fps}:d={duration:.3f},format=yuv420p[card];"
                f"[bg][card]overlay={box_x}:{box_y}[bgc];"
                f"[0:v]{crop_in}scale={up_w}:{up_h}:force_original_aspect_ratio=decrease:{lanczos},"
                f"pad={up_w}:{up_h}:(ow-iw)/2:(oh-ih)/2:color=#161B22,"
                f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n_frames}:s={box_w}x{box_h}:fps={fps},"
                f"eq=contrast=1.04:brightness=-0.02:saturation=0.94,setsar=1[fg];"
                f"[bgc][fg]overlay={box_x}:{box_y}[v0];"
                f"[v0][1:v]overlay=0:0:format=auto,setsar=1[v]"
            )
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-loop", "1", "-framerate", str(fps), "-i", str(media_path.resolve()),
                    "-i", str(ovr_png.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        else:
            src_dur = max(0.5, _probe_duration(media_path))
            safe_st = max(0.0, min(start, max(0.0, src_dur - 0.5)))
            need_src = duration * speed
            loop_args = ["-stream_loop", "-1"] if (src_dur - safe_st) < (need_src + 0.25) else []
            pts_flt = f",setpts=PTS/{speed:.4f}" if abs(speed - 1.0) > 0.005 else ""
            fc = (
                f"color=c=#0D1117:s={width}x{height}:r={fps}:d={duration:.3f},format=yuv420p[bg];"
                f"color=c=#161B22:s={box_w}x{box_h}:r={fps}:d={duration:.3f},format=yuv420p[card];"
                f"[bg][card]overlay={box_x}:{box_y}[bgc];"
                f"[0:v]{crop_in}scale={box_w}:{box_h}:force_original_aspect_ratio=decrease:{lanczos},"
                f"pad={box_w}:{box_h}:(ow-iw)/2:(oh-ih)/2:color=#161B22,"
                f"eq=contrast=1.04:brightness=-0.02:saturation=0.95,setsar=1{pts_flt}[fg];"
                f"[bgc][fg]overlay={box_x}:{box_y}:shortest=1[v0];"
                f"[v0][1:v]overlay=0:0:format=auto,setsar=1[v]"
            )
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    *loop_args, "-ss", f"{safe_st:.3f}", "-i", str(media_path.resolve()),
                    "-i", str(ovr_png.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        os.replace(tmp_mp4, target)
    finally:
        tmp_mp4.unlink(missing_ok=True)
    return target, False


def _render_broll_clip(
    *,
    video_path: Path,
    start: float,
    duration: float,
    speed: float,
    width: int,
    height: int,
    fps: int,
    safe_crop_zoom: float,
    crop_margins: dict[str, Any],
    credit: str,
    out_mp4: Path,
    cache_dir: Path,
    use_cache: bool,
) -> tuple[Path, bool]:
    """
    Renders a B-roll footage clip with Visual Hygiene (`safe_crop_zoom` 1.05..1.12
    + optional edge `crop_margins` to eliminate foreign TV logos & hardcoded subtitles)
    and bottom-left `Credit: ...` badge PNG overlay.
    """
    enc = get_active_encoder()
    h_key = canonical_json_hash(
        {
            "mode": "doc_broll_v1",
            "src": file_stat_fingerprint(video_path),
            "start": round(start, 3),
            "dur": round(duration, 3),
            "spd": round(speed, 3),
            "w": width,
            "h": height,
            "fps": fps,
            "zoom": round(safe_crop_zoom, 3),
            "margins": crop_margins,
            "credit": credit,
            "enc": enc,
        },
        length=20,
    )
    target = out_mp4 if out_mp4 else (cache_dir / f"broll_{h_key}.mp4")
    if use_cache and target.exists() and target.stat().st_size > 2048:
        return target, True

    src_dur = max(0.5, _probe_duration(video_path))
    safe_st = max(0.0, min(start, max(0.0, src_dur - 0.5)))
    need_src = duration * speed
    loop_args = ["-stream_loop", "-1"] if (src_dur - safe_st) < (need_src + 0.25) else []

    m_top = max(0.0, min(0.25, float(crop_margins.get("top", 0.0))))
    m_bot = max(0.0, min(0.25, float(crop_margins.get("bottom", 0.0))))
    m_left = max(0.0, min(0.25, float(crop_margins.get("left", 0.0))))
    m_right = max(0.0, min(0.25, float(crop_margins.get("right", 0.0))))

    pre_crops: list[str] = []
    if (m_top + m_bot + m_left + m_right) > 0.001:
        cw = max(0.5, 1.0 - m_left - m_right)
        ch = max(0.5, 1.0 - m_top - m_bot)
        pre_crops.append(f"crop=iw*{cw:.4f}:ih*{ch:.4f}:iw*{m_left:.4f}:ih*{m_top:.4f}")
    if safe_crop_zoom > 1.005:
        inv = 1.0 / safe_crop_zoom
        pre_crops.append(f"crop=iw*{inv:.4f}:ih*{inv:.4f}:(iw-ow)/2:(ih-oh)/2")
    crop_chain = (",".join(pre_crops) + ",") if pre_crops else ""

    lanczos = "flags=lanczos+accurate_rnd+full_chroma_int"
    pts_flt = f",setpts=PTS/{speed:.4f}" if abs(speed - 1.0) > 0.005 else ""
    base_vf = (
        f"[0:v]{crop_chain}"
        f"scale={width}:{height}:force_original_aspect_ratio=increase:{lanczos},"
        f"crop={width}:{height}:(iw-{width})/2:(ih-{height})/2,"
        f"eq=contrast=1.04:brightness=-0.03:saturation=0.96,setsar=1{pts_flt}"
    )

    credit_png: Path | None = None
    if credit.strip():
        credit_png = cache_dir / f"credit_{canonical_json_hash({'c': credit, 'w': width, 'h': height}, 12)}.png"
        if not credit_png.exists():
            _make_credit_png(credit_png, width, height, credit)

    tmp_mp4 = atomic_tmp_media_path(target, "broll")
    try:
        if credit_png is not None:
            fc = f"{base_vf}[v0];[v0][1:v]overlay=0:0:format=auto,setsar=1[v]"
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    *loop_args, "-ss", f"{safe_st:.3f}", "-i", str(video_path.resolve()),
                    "-i", str(credit_png.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        else:
            fc = f"{base_vf}[v]"
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    *loop_args, "-ss", f"{safe_st:.3f}", "-i", str(video_path.resolve()),
                    "-filter_complex", fc,
                    "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                    "-video_track_timescale", str(fps * 1000),
                    str(tmp_mp4),
                ],
                check=True,
            )
        os.replace(tmp_mp4, target)
    finally:
        tmp_mp4.unlink(missing_ok=True)
    return target, False


def _splice_segments_with_transitions(
    segments: list[dict[str, Any]],
    out_visual: Path,
    watermark_png: Path,
    fps: int,
) -> Path:
    """
    Splices rendered scene clips with clean hard cuts or fast 0.2s-0.3s `xfade`
    crossfades (never breaking A/V sync) and applies the subtle top-right channel watermark.
    """
    if not segments:
        raise ValueError("No segments to splice")

    has_xfade = any(
        s.get("transition") == "crossfade" and float(s.get("transition_sec", 0.0)) >= 0.08
        for s in segments[1:]
    )

    tmp_out = atomic_tmp_media_path(out_visual, "splice")
    try:
        if not has_xfade or len(segments) == 1:
            concat_txt = out_visual.parent / "_doc_concat.txt"
            concat_txt.write_text(
                "\n".join(f"file '{Path(s['path']).resolve().as_posix()}'" for s in segments),
                encoding="utf-8",
            )
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(concat_txt.resolve()),
                    "-i", str(watermark_png.resolve()),
                    "-filter_complex", "[0:v][1:v]overlay=0:0:format=auto,setsar=1[v]",
                    "-map", "[v]", "-an", "-r", str(fps),
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps, faststart=True),
                    str(tmp_out),
                ],
                check=True,
            )
        else:
            inputs: list[str] = []
            for s in segments:
                inputs.extend(["-i", str(Path(s["path"]).resolve())])
            wm_idx = len(segments)
            inputs.extend(["-i", str(watermark_png.resolve())])

            filters: list[str] = []
            tb_expr = f"1/{fps * 1000}"
            for i in range(len(segments)):
                filters.append(f"[{i}:v]fps={fps},settb={tb_expr},setpts=PTS-STARTPTS,format=yuv420p,setsar=1[v{i}]")

            cur_lbl = "[v0]"
            acc_dur = float(segments[0]["actual_dur"])
            for i in range(1, len(segments)):
                seg = segments[i]
                next_lbl = f"[v{i}]"
                out_lbl = f"[vx{i}]"
                xf_d = float(seg.get("transition_sec", 0.25)) if seg.get("transition") == "crossfade" else 0.0
                xf_d = min(xf_d, max(0.0, acc_dur - 0.15), max(0.0, float(seg["actual_dur"]) - 0.15))
                if xf_d >= 0.08:
                    offset = max(0.0, acc_dur - xf_d)
                    filters.append(
                        f"{cur_lbl}{next_lbl}xfade=transition=fade:duration={xf_d:.3f}:offset={offset:.3f},"
                        f"settb={tb_expr},format=yuv420p{out_lbl}"
                    )
                    acc_dur = offset + float(seg["actual_dur"])
                else:
                    filters.append(
                        f"{cur_lbl}{next_lbl}concat=n=2:v=1:a=0,settb={tb_expr},format=yuv420p{out_lbl}"
                    )
                    acc_dur += float(seg["actual_dur"])
                cur_lbl = out_lbl

            filters.append(f"{cur_lbl}[{wm_idx}:v]overlay=0:0:format=auto,setsar=1[vout]")
            fc = ";".join(filters)
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    *inputs,
                    "-filter_complex", fc,
                    "-map", "[vout]", "-an", "-r", str(fps),
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps, faststart=True),
                    str(tmp_out),
                ],
                check=True,
            )
        os.replace(tmp_out, out_visual)
    finally:
        tmp_out.unlink(missing_ok=True)
    return out_visual


async def build_documentary_video(
    input_path: Path,
    *,
    out_dir: Path | None = None,
    aspect_override: str | None = None,
    tts_override: str | None = None,
    external_audio: Path | None = None,
    external_srt: Path | None = None,
    no_cache: bool = False,
) -> dict[str, Any]:
    proj = load_documentary_project(input_path, aspect_override=aspect_override)
    width = int(proj["width"])
    height = int(proj["height"])
    fps = int(proj["fps"])
    aspect_tag = "16x9" if width > height else "9x16"

    run_dir = (
        Path(out_dir).resolve()
        if out_dir is not None
        else (Path(input_path).resolve().parent / f"build_{Path(input_path).stem}_{aspect_tag}")
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    cache_mgr = BuildCacheManager(run_dir, enabled=not no_cache)
    doc_cache_dir = cache_mgr.cache_dir / "doc_graphics"
    doc_cache_dir.mkdir(parents=True, exist_ok=True)

    console.print(
        f"[bold cyan]Dark-Mode Documentary Builder — {proj['project_name']}[/bold cyan]\n"
        f"  [dim]Canvas: {width}x{height} ({proj['aspect_ratio']} @ {fps}fps) | Encoder: {get_active_encoder()} | Cache: {'ON' if not no_cache else 'OFF'}[/dim]"
    )

    # -------------------------------------------------------------------------
    # Step 1: Expand automatic Act Title Cards (minimalist divider + whoosh)
    # -------------------------------------------------------------------------
    raw_scenes = list(proj["scenes"])
    expanded_scenes: list[dict[str, Any]] = []
    auto_cards = bool(proj["pacing"]["auto_act_title_cards"])
    card_dur = float(proj["pacing"]["act_title_card_sec"])
    prev_act = ""

    for sc in raw_scenes:
        cur_act = (sc.get("act") or "").strip()
        if auto_cards and cur_act and prev_act and cur_act != prev_act and sc.get("type") != "title_card":
            expanded_scenes.append(
                {
                    "scene_id": f"act_card_{len(expanded_scenes) + 1:02d}",
                    "act": cur_act,
                    "type": "title_card",
                    "narration": "",
                    "duration": card_dur,
                    "transition": "cut",
                    "transition_sec": 0.0,
                    "sfx": "whoosh",
                    "sync_trigger_text": "",
                    "pause_after_s": 0.0,
                    "spec": {
                        "kicker": cur_act,
                        "title": sc.get("act_title") or cur_act,
                        "subtitle": "",
                    },
                }
            )
        expanded_scenes.append(sc)
        if cur_act:
            prev_act = cur_act

    # -------------------------------------------------------------------------
    # Step 2: Audio / Per-Scene TTS Synthesis + Natural Pause Pacing + Alignment
    # -------------------------------------------------------------------------
    tts_cfg = proj["tts"]
    tts_engine = (tts_override or tts_cfg["engine"] or "vieneu").strip().lower()
    vndub_cmd = Path(r"D:\vndub\vndub\vndub.cmd")
    voice_mp3 = run_dir / "voiceover.mp3"
    srt_path = run_dir / "subtitles.srt"

    all_srt_cues: list[dict[str, Any]] = []
    scene_wav_items: list[tuple[dict[str, Any], Path | None, float]] = []

    if external_audio is not None and external_audio.exists():
        console.print(f"[bold cyan]1. Using external audio track:[/bold cyan] {external_audio}")
        # Copy/convert to voiceover.mp3 for uniform downstream mastering
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(external_audio), "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k", str(voice_mp3)],
            capture_output=True,
            check=True,
        )
        total_audio_dur = _probe_duration(voice_mp3)
        ext_cues = parse_raw_srt_blocks(external_srt) if (external_srt and external_srt.exists()) else []
        all_srt_cues = ext_cues
        # Distribute durations cleanly when omitted
        fixed_durs = [float(s["duration"]) for s in expanded_scenes if s.get("duration")]
        rem_scenes = [s for s in expanded_scenes if not s.get("duration")]
        rem_dur = max(1.0, total_audio_dur - sum(fixed_durs))
        for sc in expanded_scenes:
            if not sc.get("duration"):
                sc["duration"] = round(rem_dur / max(1, len(rem_scenes)), 2)
    elif tts_engine == "none":
        console.print("[bold cyan]1. TTS disabled (--tts none) — using explicit scene durations...[/bold cyan]")
        voice_mp3 = None  # type: ignore[assignment]
        for sc in expanded_scenes:
            if not sc.get("duration"):
                sc["duration"] = 4.5
    else:
        use_vieneu = (tts_engine == "vieneu") and vndub_cmd.exists()
        actual_engine = "vieneu" if use_vieneu else "edge"
        edge_voice = tts_cfg["voice"] if str(tts_cfg["voice"]).startswith("vi-VN-") else "vi-VN-NamMinhNeural"
        console.print(
            f"[bold cyan]1. Per-scene TTS ({actual_engine}: "
            f"{tts_cfg['voice'] if use_vieneu else edge_voice}) with natural documentary pauses...[/bold cyan]"
        )
        voice_cache = cache_mgr.voice_dir
        voice_cache.mkdir(parents=True, exist_ok=True)

        stitched_wav = run_dir / "_stitched_vo_48k.wav"
        cursor_frames = 0

        with wave.open(str(stitched_wav), "wb") as w_out:
            w_out.setnchannels(1)
            w_out.setsampwidth(2)
            w_out.setframerate(VOICE_SR)

            for s_idx, sc in enumerate(expanded_scenes):
                disp_text = (sc.get("text_display") or sc.get("narration") or "").strip()
                explicit_tts = (sc.get("text_tts") or "").strip()
                if not disp_text and not explicit_tts:
                    sil_dur = float(sc.get("duration") or card_dur)
                    sc["duration"] = round(sil_dur, 3)
                    sil_frames = max(0, int(round(sil_dur * VOICE_SR)))
                    w_out.writeframes(b"\x00\x00" * sil_frames)
                    cursor_frames += sil_frames
                    continue

                clean_disp, _, _ = sanitize_narration_and_extract_highlights(disp_text or explicit_tts)
                if explicit_tts:
                    # Honor author's explicit phonetic TTS string (`text_tts`), preserving hyphenated phonetics
                    clean_tts_in = explicit_tts
                    directed_sc = explicit_tts
                else:
                    clean_tts_in = clean_disp
                    directed_sc = inject_documentary_pauses(
                        clean_disp,
                        pause_paragraph_sec=tts_cfg["pause_paragraph_sec"],
                        pause_emphasis_sec=tts_cfg["pause_emphasis_sec"],
                    )

                lead_pad_ms = int(tts_cfg.get("lead_pad_ms", 150))
                tail_pad_ms = int(tts_cfg.get("tail_pad_ms", 150))
                sc_hash = canonical_json_hash(
                    {
                        "v": "vo_clean_v3_pad150",
                        "engine": actual_engine,
                        "voice": tts_cfg["voice"] if use_vieneu else edge_voice,
                        "speed": round(tts_cfg["speed"], 3),
                        "takes": int(tts_cfg.get("takes", 2)),
                        "qc": bool(tts_cfg.get("enable_qc", True)),
                        "lead_ms": lead_pad_ms,
                        "tail_ms": tail_pad_ms,
                        "text": directed_sc if use_vieneu else clean_tts_in,
                    },
                    length=16,
                )
                wav_c = voice_cache / f"doc_vo_{sc_hash}.wav"
                srt_c = voice_cache / f"doc_vo_{sc_hash}.srt"

                if not (not no_cache and wav_c.exists() and wav_c.stat().st_size > 1024 and srt_c.exists()):
                    if use_vieneu:
                        try:
                            _synth_vieneu_scene_wav(
                                clean_tts_in,
                                directed_sc,
                                wav_c,
                                srt_c,
                                vndub_cmd=vndub_cmd,
                                voice=tts_cfg["voice"],
                                speed=tts_cfg["speed"],
                                lufs=tts_cfg["lufs"],
                                cache_dir=voice_cache,
                                takes=int(tts_cfg.get("takes", 2)),
                                enable_qc=bool(tts_cfg.get("enable_qc", True)),
                            )
                        except Exception as exc:
                            console.print(f"[yellow]⚠ VieNeu failed on {sc['scene_id']} ({exc}); falling back to edge-tts...[/yellow]")
                            await _synth_edge_scene_wav(clean_tts_in, wav_c, srt_c, voice=edge_voice)
                    else:
                        await _synth_edge_scene_wav(clean_tts_in, wav_c, srt_c, voice=edge_voice)
                    _pad_and_trim_segment_wav(wav_c, lead_pad_ms=lead_pad_ms, tail_pad_ms=tail_pad_ms)

                with wave.open(str(wav_c), "rb") as w_in:
                    n_fr = w_in.getnframes()
                    pcm = w_in.readframes(n_fr)

                st_s = cursor_frames / float(VOICE_SR)
                spoken_dur = n_fr / float(VOICE_SR)
                # Exact pause_after_ms / pause_after_s support (e.g. 400ms normal, 700ms pivot, 800ms act hold)
                raw_pause_s = float(sc.get("pause_after_s", 0.42))
                pause_s = max(0.0, min(2.5, raw_pause_s)) if s_idx < len(expanded_scenes) - 1 else max(0.35, min(1.5, raw_pause_s))

                min_scene_dur = spoken_dur + pause_s
                target_sc_dur = max(min_scene_dur, float(sc.get("duration") or 0.0))
                pad_s = max(0.0, target_sc_dur - spoken_dur)
                pad_frames = int(round(pad_s * VOICE_SR))

                w_out.writeframes(pcm)
                if pad_frames > 0:
                    w_out.writeframes(b"\x00\x00" * pad_frames)
                cursor_frames += n_fr + pad_frames

                sc["duration"] = round((n_fr + pad_frames) / float(VOICE_SR), 3)
                # Build `.srt` strictly from `text_display` (`clean_disp`) so hyphenated phonetics NEVER leak to captions!
                disp_cues = _build_display_srt_cues(
                    clean_disp,
                    st_s,
                    spoken_dur,
                    lead_pad_s=lead_pad_ms / 1000.0,
                    tail_pad_s=tail_pad_ms / 1000.0,
                    is_vertical=(height > width),
                )
                all_srt_cues.extend(disp_cues)

                trig = (sc.get("sync_trigger_text") or "").strip()
                if trig and disp_cues:
                    local_cues = [
                        {"start": max(0.0, c["start"] - st_s), "end": max(0.1, c["end"] - st_s), "text": c["text"]}
                        for c in disp_cues
                    ]
                    ratio = _find_keyword_ratio_in_cues(trig, local_cues, sc["duration"])
                    if ratio is not None:
                        if sc["type"] in ("chart", "chart_diverge"):
                            sc["spec"]["callout_at_ratio"] = round(ratio, 3)
                        elif sc["type"] in ("flow", "mechanism_flow"):
                            sc["spec"]["punchline_at_ratio"] = round(ratio, 3)

        # Encode stitched 48kHz voiceover MP3
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(stitched_wav), "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k",
                str(voice_mp3),
            ],
            capture_output=True,
            check=True,
        )
        stitched_wav.unlink(missing_ok=True)

        # Write full synced subtitles.srt
        srt_lines = [
            f"{i}\n{_format_srt_ts(c['start'])} --> {_format_srt_ts(c['end'])}\n{c['text']}\n"
            for i, c in enumerate(all_srt_cues, 1)
        ]
        srt_path.write_text("\n".join(srt_lines), encoding="utf-8")

    # -------------------------------------------------------------------------
    # Step 3: Retention Pacing Gate (3-6s rule for broll / photo)
    # -------------------------------------------------------------------------
    paced_scenes, pacing_warnings = audit_and_split_retention_pacing(
        expanded_scenes,
        max_broll_cut_sec=float(proj["pacing"]["max_broll_cut_sec"]),
        auto_split=bool(proj["pacing"]["auto_split_long_broll"]),
    )
    for w_msg in pacing_warnings:
        console.print(f"  [yellow]⚠ Pacing: {w_msg}[/yellow]")

    # Pre-compensate duration slightly on clip i when clip i+1 uses fast crossfade so A/V stays 100% locked
    for idx in range(len(paced_scenes) - 1):
        nxt = paced_scenes[idx + 1]
        if nxt.get("transition") == "crossfade":
            xf_d = max(0.2, min(0.3, float(nxt.get("transition_sec", 0.25))))
            nxt["transition_sec"] = xf_d
            paced_scenes[idx]["render_duration"] = round(float(paced_scenes[idx]["duration"]) + xf_d, 3)
        else:
            paced_scenes[idx]["render_duration"] = float(paced_scenes[idx]["duration"])
    if paced_scenes:
        paced_scenes[-1]["render_duration"] = float(paced_scenes[-1]["duration"])

    # -------------------------------------------------------------------------
    # Step 4: Render Dark-Mode 6-Module Layers (Playwright 30fps + 84% Archival)
    # -------------------------------------------------------------------------
    console.print(f"[bold cyan]2. Rendering {len(paced_scenes)} scene clips across Dark-Mode 6-Module engine...[/bold cyan]")
    rendered_segments: list[dict[str, Any]] = []
    sfx_events: list[dict[str, Any]] = []
    silence_drops: list[dict[str, float]] = []
    timeline_log: list[dict[str, Any]] = []
    seen_media_assets: set[str] = set()

    def _add_sfx(kind: str, at_time: float, gain: float = 1.0) -> None:
        k_clean = Path(kind).stem.lower() if kind else ""
        if not k_clean:
            return
        if any(ev["type"] == k_clean and abs(float(ev["time"]) - at_time) < 0.18 for ev in sfx_events):
            return
        sfx_events.append({"type": k_clean, "time": round(max(0.0, at_time), 3), "gain": round(gain, 3)})

    playwright_layers = (
        "chart",
        "chart_diverge",
        "press_highlight",
        "mechanism_flow",
        "ratio_grid",
        "dossier_card",
        "map",
        "flow",
        "title_card",
        "vhs_archive",
    )

    cursor_t = 0.0
    with DocGraphicsRenderer(doc_cache_dir, use_cache=not no_cache) as renderer:
        for i, sc in enumerate(paced_scenes):
            ltype = sc["type"]
            spec = sc["spec"]
            r_dur = float(sc["render_duration"])
            log_dur = float(sc["duration"])
            hit = False

            # Visual Hygiene Quarantine (#1, #3, #4, #5) on all real media clips
            if ltype in ("photo", "broll", "archival_clean"):
                fp = Path(spec["file_path"])
                if not fp.exists():
                    raise FileNotFoundError(f"Media asset missing for scene '{sc['scene_id']}': {fp}")
                _enforce_media_hygiene_quarantine(sc["scene_id"], spec, fp)
                asset_key = str(spec.get("asset_id") or fp.resolve()).lower()
                parent_id = str(sc.get("parent_scene_id") or "")
                if not sc.get("is_sub_cut") and asset_key in seen_media_assets:
                    raise ValueError(
                        f"[Visual Hygiene Quarantine] Trùng mã tư liệu '{fp.name}' tại scene '{sc['scene_id']}' "
                        "(mỗi clip chỉ được xuất hiện 1 lần duy nhất trong toàn bộ video)!"
                    )
                if not parent_id:
                    seen_media_assets.add(asset_key)
                # Quarantine Rule #3: Low-res < 1280x720 must be framed inside MOD_ARCHIVAL_CLEAN (never stretched fullscreen)
                if ltype in ("photo", "broll"):
                    mw, mh = _probe_media_dimensions(fp)
                    if max(mw, mh) < 1280 or min(mw, mh) < 720:
                        console.print(
                            f"  [yellow]⚠ Quarantine #3: '{fp.name}' ({mw}x{mh} < 1280x720) -> tự động bọc vào khung 84% MOD_ARCHIVAL_CLEAN.[/yellow]"
                        )
                        ltype = "archival_clean"
                        sc["type"] = "archival_clean"

            if ltype in playwright_layers:
                seg_mp4, hit = renderer.render_scene_clip(
                    layer_type=ltype,
                    spec=spec,
                    duration=r_dur,
                    width=width,
                    height=height,
                    fps=fps,
                )
            elif ltype == "archival_clean":
                fp = Path(spec["file_path"])
                seg_mp4, hit = _render_archival_clean_clip(
                    media_path=fp,
                    duration=r_dur,
                    start=float(spec.get("start", 0.0)),
                    speed=float(spec.get("speed", 1.0)),
                    width=width,
                    height=height,
                    fps=fps,
                    frame_area_pct=float(spec.get("archival_frame_pct", 0.84)),
                    crop_margins=spec.get("crop_margins") or {},
                    credit=str(spec.get("credit") or spec.get("source") or ""),
                    headline=str(spec.get("headline") or ""),
                    out_mp4=None,
                    cache_dir=cache_mgr.segments_dir,
                    use_cache=not no_cache,
                )
            elif ltype == "photo":
                fp = Path(spec["file_path"])
                seg_mp4, hit = _render_photo_clip(
                    img_path=fp,
                    duration=r_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    safe_crop_zoom=float(spec.get("safe_crop_zoom", 1.08)),
                    crop_margins=spec.get("crop_margins") or {},
                    ken_burns=str(spec.get("ken_burns") or "zoom_in"),
                    credit=str(spec.get("credit") or ""),
                    out_mp4=None,  # type: ignore[arg-type]
                    cache_dir=cache_mgr.segments_dir,
                    use_cache=not no_cache,
                )
            elif ltype == "broll":
                fp = Path(spec["file_path"])
                seg_mp4, hit = _render_broll_clip(
                    video_path=fp,
                    start=float(spec.get("start", 0.0)),
                    duration=r_dur,
                    speed=float(spec.get("speed", 1.0)),
                    width=width,
                    height=height,
                    fps=fps,
                    safe_crop_zoom=float(spec.get("safe_crop_zoom", 1.08)),
                    crop_margins=spec.get("crop_margins") or {},
                    credit=str(spec.get("credit") or ""),
                    out_mp4=None,  # type: ignore[arg-type]
                    cache_dir=cache_mgr.segments_dir,
                    use_cache=not no_cache,
                )
            else:
                raise ValueError(f"Unsupported layer type: {ltype}")

            actual_dur = _probe_duration(seg_mp4)
            console.print(
                f"   [{i + 1:02d}/{len(paced_scenes):02d}] {sc['scene_id']} ({ltype}, {actual_dur:.2f}s) "
                f"[{'green' if hit else 'cyan'}]{'CACHE HIT' if hit else 'RENDERED'}[/]"
            )

            # Schedule synced 6-Module SFX cues (Phần 3.2) + explicit sfx_cue
            sc_sfx = (sc.get("sfx") or "").strip().lower()
            if ltype == "title_card":
                _add_sfx("soft_whoosh", cursor_t + 0.05, 0.95)
                silence_drops.append({"start": round(cursor_t, 2), "end": round(cursor_t + log_dur, 2), "floor": 0.18})
            elif ltype == "dossier_card":
                _add_sfx(sc_sfx or "stamp_subtle", cursor_t + 0.10, 0.95)
            elif ltype == "chart_diverge":
                _add_sfx("line_draw", cursor_t + 0.12, 0.80)
                _add_sfx(sc_sfx or "pop_metric", cursor_t + min(log_dur - 0.25, max(0.85, log_dur * 0.44)), 0.95)
            elif ltype == "press_highlight":
                _add_sfx("paper_slide", cursor_t + 0.06, 0.80)
                _add_sfx(sc_sfx or "marker_swipe", cursor_t + 0.42, 0.95)
            elif ltype == "mechanism_flow":
                n_nodes = max(1, len(spec.get("nodes") or []))
                for ni in range(min(4, n_nodes)):
                    step_t = cursor_t + 0.12 + (log_dur * 0.62) * (ni / max(1, n_nodes))
                    _add_sfx("soft_whoosh", step_t, 0.82 if ni == 0 else 0.68)
            elif ltype == "ratio_grid":
                _add_sfx(sc_sfx or "counter_tick", cursor_t + 0.14, 0.92)
            elif ltype == "map":
                _add_sfx(sc_sfx or "map_ping", cursor_t + min(log_dur - 0.3, max(0.5, log_dur * 0.38)), 0.90)
            elif ltype == "chart" and spec.get("callout_text"):
                ratio = float(spec.get("callout_at_ratio", 0.56))
                _add_sfx("pop_metric", cursor_t + log_dur * ratio, 0.85)
            elif ltype == "flow" and spec.get("punchline_text"):
                ratio = float(spec.get("punchline_at_ratio", 0.62))
                _add_sfx("pop_metric", cursor_t + log_dur * ratio, 0.88)

            if sc_sfx:
                _add_sfx(sc_sfx, cursor_t + 0.12, 0.92)

            rendered_segments.append(
                {
                    "scene_id": sc["scene_id"],
                    "type": ltype,
                    "path": seg_mp4,
                    "actual_dur": actual_dur,
                    "transition": sc.get("transition", "cut"),
                    "transition_sec": float(sc.get("transition_sec", 0.25)),
                }
            )
            timeline_log.append(
                {
                    "scene_id": sc["scene_id"],
                    "act": sc.get("act", ""),
                    "type": ltype,
                    "visual_module": sc.get("visual_module", f"MOD_{ltype.upper()}"),
                    "start_s": round(cursor_t, 3),
                    "end_s": round(cursor_t + log_dur, 3),
                    "duration_s": round(log_dur, 3),
                    "narration": sc.get("text_display") or sc.get("narration", ""),
                    "cache_hit": hit,
                }
            )
            cursor_t += log_dur

    # -------------------------------------------------------------------------
    # Step 5: Splice Clean Visual Track + @GocNhinCuaVu Watermark (top:36, right:48)
    # -------------------------------------------------------------------------
    console.print("[bold cyan]3. Splicing scenes with crisp transitions, @GocNhinCuaVu watermark & Subscribe badge...[/bold cyan]")
    from subscribe_badge import resolve_subscribe_badge_config

    doc_badge_cfg = resolve_subscribe_badge_config(
        proj,
        None,
        video_format="short_9x16" if height > width else "long_16x9",
        target_market=str(proj.get("target_market") or "vi"),
        channel_id=str(proj.get("channel_id") or "goc_nhin_vu"),
    )
    wm_png = doc_cache_dir / f"watermark_v4_{width}x{height}.png"
    _make_watermark_png(
        wm_png,
        width,
        height,
        channel_name=proj.get("brand_tag") or "@GocNhinCuaVu",
        subscribe_badge_cfg=doc_badge_cfg,
    )

    clean_visual = run_dir / f"clean_visual_{aspect_tag}.mp4"
    _splice_segments_with_transitions(rendered_segments, clean_visual, wm_png, fps=fps)

    # Optional Shorts 9:16 burned-in safe-zone captions (Phần 5 Bước 3: 4-6 words, margin-bottom 380px, 64px Bold)
    burn_subs_flag = proj.get("burn_subtitles")
    if burn_subs_flag is None:
        burn_subs_flag = False  # Long 16:9 never burns sentence subtitles by default; Shorts opt-in via burn_subtitles=True
    visual_for_mux = clean_visual
    if bool(burn_subs_flag) and all_srt_cues:
        ass_file = run_dir / "subtitles_shorts.ass"
        _write_shorts_ass_subtitles(all_srt_cues, ass_file, width=width, height=height)
        subbed_visual = run_dir / f"subbed_visual_{aspect_tag}.mp4"
        ass_esc = ass_file.resolve().as_posix().replace(":", r"\:")
        fonts_esc = FONTS_DIR.resolve().as_posix().replace(":", r"\:")
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(clean_visual.resolve()),
                "-vf", f"ass='{ass_esc}':fontsdir='{fonts_esc}'",
                "-an", "-r", str(fps),
                *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, gop=fps, faststart=True),
                str(subbed_visual.resolve()),
            ],
            check=True,
        )
        visual_for_mux = subbed_visual

    visual_dur = _probe_duration(visual_for_mux)

    # -------------------------------------------------------------------------
    # Step 6: Master Documentary Audio (Warm Broadcast EQ -14 LUFS + -27dB BGM + -16dB SFX)
    # -------------------------------------------------------------------------
    console.print("[bold cyan]4. Mastering documentary audio (Warm Broadcast EQ -14 LUFS + -27dB Dark Ambient + SFX)...[/bold cyan]")
    aud_cfg = proj["audio"]
    audio_res = build_documentary_master_audio(
        voiceover_audio=voice_mp3 if (voice_mp3 and voice_mp3.exists()) else None,
        duration_sec=visual_dur,
        run_dir=run_dir,
        sfx_events=sfx_events,
        sfx_dir=Path(aud_cfg["sfx_dir"]),
        bgm_path=Path(aud_cfg["bgm_path"]) if aud_cfg.get("bgm_path") else None,
        bgm_mood=aud_cfg["bgm_mood"],
        target_lufs=float(aud_cfg["target_lufs"]),
        ducking_db=float(aud_cfg["ducking_db"]),
        warm_broadcast_eq=bool(aud_cfg.get("warm_broadcast_eq", True)),
        silence_drops=silence_drops or None,
    )

    # -------------------------------------------------------------------------
    # Step 7: Mux Final MP4 + Optional Metadata & Thumbnail Package
    # -------------------------------------------------------------------------
    final_mp4 = run_dir / f"final_doc_{aspect_tag}.mp4"
    console.print(f"[bold cyan]5. Muxing final {width}x{height} MP4 -> {final_mp4.name}...[/bold cyan]")
    tmp_final = atomic_tmp_media_path(final_mp4, "mux")
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(visual_for_mux.resolve()),
                "-i", str(audio_res["master_audio_path"].resolve()),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart",
                "-shortest",
                str(tmp_final.resolve()),
            ],
            capture_output=True,
            check=True,
        )
        os.replace(tmp_final, final_mp4)
    finally:
        tmp_final.unlink(missing_ok=True)

    final_dur = _probe_duration(final_mp4)
    (run_dir / "scene_sync_timeline.json").write_text(
        json.dumps(timeline_log, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Generate Thumbnail + post_package.md when metadata is provided (per AGENTS.md)
    thumb_info: dict[str, Any] | None = None
    post_md_path: str = ""
    meta = proj.get("metadata") or {}
    if meta.get("title_options") or (meta.get("thumbnail") or {}).get("headline"):
        try:
            from thumbnail_builder import build_thumbnail_from_plan
            from video_builder import write_post_package

            desc_txt = (meta.get("video_description") or "").strip()
            chapters_list = meta.get("chapters") or []
            is_long_fmt = str(proj["video_format"]).lower() == "long_16x9"
            safe_hashtags = [h for h in (meta.get("hashtags") or ["GocNhinCuaVu", "KinhTe", "PhanTich"]) if not (is_long_fmt and str(h).lower().lstrip("#") == "shorts")]
            if not desc_txt:
                lead_narr = " ".join(s.get("text_display") or s.get("narration") or "" for s in raw_scenes[:2]).strip()
                if is_long_fmt:
                    ch_block = ""
                    if chapters_list:
                        ch_lines = [f"{c.get('time', '00:00')} {c.get('label', '')}".strip() for c in chapters_list if isinstance(c, dict)]
                        ch_block = "\n\nNội dung chi tiết:\n" + "\n".join(ch_lines)
                    tags_tail = " ".join(f"#{str(h).lstrip('#')}" for h in safe_hashtags[:4])
                    desc_txt = (
                        f"{proj['project_name']}. {lead_narr}"
                        f"{ch_block}\n\n"
                        "Lưu ý: Nội dung mang góc nhìn phân tích kinh tế - tài chính cá nhân dựa trên dữ liệu công khai, "
                        "không phải bản tin thời sự báo chí hay khuyến nghị đầu tư.\n"
                        f"{tags_tail}"
                    ).strip()
                else:
                    desc_txt = f"{proj['project_name']}. {lead_narr}".strip()

            thumb_cfg = dict(meta.get("thumbnail") or {})
            if is_long_fmt:
                thumb_cfg["subline"] = ""  # Pre-Publish Gate #4: zero bottom subline on 16:9

            compat_plan = {
                "project_name": proj["project_name"],
                "channel_id": proj["channel_id"],
                "video_format": proj["video_format"],
                "voice": proj["tts"]["voice"],
                "title_options": meta.get("title_options") or [proj["project_name"]],
                "video_description": desc_txt,
                "caption": meta.get("caption") or "",
                "youtube_tags": meta.get("youtube_tags") or [],
                "hashtags": safe_hashtags,
                "pinned_comment": meta.get("pinned_comment") or "",
                "thumbnail": thumb_cfg,
                "youtube_category": meta.get("youtube_category"),
                "pillar": meta.get("pillar") or "",
                "publish_schedule": meta.get("publish_schedule") or {},
                "end_screen": meta.get("end_screen") or {},
                "info_cards": meta.get("info_cards") or [],
                "video_quizzes": meta.get("video_quizzes") or [],
                "youtube_studio_elements": meta.get("youtube_studio_elements") or {},
                "narration_text": "\n\n".join(s.get("text_display") or s.get("narration", "") for s in raw_scenes if (s.get("text_display") or s.get("narration"))),
            }
            doc_dna: dict[str, Any] | None = None
            try:
                from channel_manager import load_channel_dna

                if proj.get("channel_id"):
                    doc_dna = load_channel_dna(str(proj["channel_id"]))
            except Exception:
                doc_dna = None
            first_media_seg = next(
                (seg for seg in rendered_segments if seg.get("type") in ("photo", "broll", "archival_clean") and Path(seg["path"]).exists()),
                None,
            )
            if not compat_plan["thumbnail"].get("bg_image_path") and not compat_plan["thumbnail"].get("bg_video_path") and first_media_seg is None:
                thumb_info = _build_dark_doc_thumbnail(compat_plan["thumbnail"], run_dir, is_long_fmt=is_long_fmt)
            else:
                if not compat_plan["thumbnail"].get("bg_video_path") and not compat_plan["thumbnail"].get("bg_image_path") and first_media_seg is not None:
                    compat_plan["thumbnail"]["bg_video_path"] = str(Path(first_media_seg["path"]).resolve())
                thumb_info = build_thumbnail_from_plan(plan=compat_plan, run_dir=run_dir)
            post_md = run_dir / "post_package.md"
            write_post_package(
                compat_plan,
                final_mp4,
                final_dur,
                post_md,
                thumb_info=thumb_info,
                scene_timeline=timeline_log,
                dna=doc_dna,
            )
            post_md_path = str(post_md.resolve())
        except Exception as exc:
            console.print(f"  [yellow]⚠ Metadata/thumbnail generation skipped: {exc}[/yellow]")

    result = {
        "project_name": proj["project_name"],
        "source_file": proj["source_file"],
        "aspect_ratio": proj["aspect_ratio"],
        "width": width,
        "height": height,
        "fps": fps,
        "duration_sec": round(final_dur, 2),
        "scenes_count": len(paced_scenes),
        "pacing_warnings": pacing_warnings,
        "hw_accel": describe_accel(),
                "audio_mastering": {
            "bgm_source": audio_res["bgm_source"],
            "sfx_sources": audio_res["sfx_sources"],
            "target_lufs": audio_res["target_lufs"],
            "ducking_db": audio_res["ducking_db"],
            "measured_lufs": audio_res.get("measured_lufs"),
            "measured_tp": audio_res.get("measured_tp"),
            "master_audio_path": str(audio_res["master_audio_path"].resolve()),
        },
        "clean_visual_path": str(clean_visual.resolve()),
        "final_mp4_path": str(final_mp4.resolve()),
        "srt_path": str(srt_path.resolve()) if srt_path.exists() else "",
        "thumbnail_path": (thumb_info or {}).get("thumbnail_path", ""),
        "post_package_path": post_md_path,
        "timeline_path": str((run_dir / "scene_sync_timeline.json").resolve()),
    }
    (run_dir / "build_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(
        f"[bold green]✔ Build complete ({final_dur:.1f}s, {width}x{height} @ {fps}fps, encoder={result['hw_accel']['encoder']})[/bold green]\n"
        f"  MP4: {final_mp4.resolve()}"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build Dark-Mode Documentary video (chart/map/flow/broll/photo) from JSON or Markdown Visual Cue Sheet"
    )
    parser.add_argument("--input", required=True, help="Path to scenes.json / demo_psmh_style.json or Markdown .md Visual Cue Sheet")
    parser.add_argument("--out-dir", default=None, help="Output build directory (default: alongside input)")
    parser.add_argument("--aspect", choices=["16:9", "9:16"], default=None, help="Override output aspect ratio (16:9 or 9:16)")
    parser.add_argument("--tts", choices=["vieneu", "edge", "none"], default=None, help="TTS engine override")
    parser.add_argument("--audio", default=None, help="Optional pre-recorded voiceover audio file")
    parser.add_argument("--srt", default=None, help="Optional SRT alignment file matching --audio")
    parser.add_argument("--encoder", choices=["auto", "nvenc", "videotoolbox", "cpu"], default=None, help="Video encoder override")
    parser.add_argument("--no-cache", action="store_true", help="Disable graphic & voice cache and rebuild fresh")
    args = parser.parse_args()

    if args.encoder:
        os.environ["SVP_ENCODER"] = args.encoder

    asyncio.run(
        build_documentary_video(
            Path(args.input),
            out_dir=Path(args.out_dir) if args.out_dir else None,
            aspect_override=args.aspect,
            tts_override=args.tts,
            external_audio=Path(args.audio) if args.audio else None,
            external_srt=Path(args.srt) if args.srt else None,
            no_cache=args.no_cache,
        )
    )


if __name__ == "__main__":
    main()
