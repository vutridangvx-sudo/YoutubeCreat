#!/usr/bin/env python3
"""
Studio Thumbnail Compositor (`thumbnail_builder.py`)
Generates high-CTR, broadcast-grade Vietnamese thumbnails for ALL channels
(`goc_nhin_vu`, `tech_decode`, `conflict_osint`, and custom channels):
  - `long_16x9`  -> `thumbnail_16x9.jpg` (`1280x720`, guaranteed < 2 MB YouTube limit)
  - `short_9x16` -> `thumbnail_9x16.jpg` (`1080x1920`, Shorts/Reels/TikTok safe-zone cover)

Supports:
  1. Explicit custom background image (`thumbnail.bg_image_path` or `--bg-image`)
     — ideal when pairing a text-free AI-generated visual with crisp Pillow Vietnamese text.
  2. Explicit video frame (`thumbnail.bg_video_path` + `thumbnail.bg_timestamp`).
  3. Automatic smart keyframe selection from `clean_visual_*.mp4` / `final_*.mp4` / first B-roll
     clip (evaluates multiple timestamps and picks the sharpest, best-exposed frame).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
FONT_DIR_WIN = Path(r"C:\Windows\Fonts")
PROJECT_FONT_DIR = ROOT_DIR / "assets" / "fonts"

CHANNEL_THEMES: dict[str, dict[str, Any]] = {
    "goc_nhin_vu": {
        "brand_label": "GÓC NHÌN CỦA VŨ",
        "handle": "@GocNhinCuaVu",
        "ink": (10, 14, 20),          # #0A0E14 Obsidian Ink
        "card_bg": (18, 24, 32),      # #121820 Slate Charcoal
        "text_main": (248, 250, 252), # #F8FAFC Editorial White
        "accent": (255, 212, 59),     # #FFD43B Amber Gold
        "alert": (255, 123, 84),      # #FF7B54 Warm Coral
        "logo_path": ROOT_DIR / "assets" / "goc_nhin_vu" / "logo_avatar_1x1.png",
    },
    "tech_decode": {
        "brand_label": "GIẢI MÃ CÔNG NGHỆ",
        "handle": "@GiaiMaCongNghe",
        "ink": (8, 13, 22),
        "card_bg": (15, 23, 38),
        "text_main": (248, 250, 252),
        "accent": (56, 189, 248),     # #38BDF8 Tech Cyan
        "alert": (255, 212, 59),      # #FFD43B Amber Gold
        "logo_path": None,
    },
    "conflict_osint": {
        "brand_label": "BÀN CỜ TÁC CHIẾN",
        "handle": "@BanCoTacChien",
        "ink": (12, 14, 18),
        "card_bg": (22, 26, 32),
        "text_main": (248, 250, 252),
        "accent": (255, 212, 59),     # #FFD43B Tactical Gold
        "alert": (239, 68, 68),       # #EF4444 Tactical Red
        "logo_path": None,
    },
    "map_keizai_jp": {
        "brand_label": "地図で解く世界経済",
        "handle": "@ChizuKeizaiJP",
        "ink": (16, 21, 30),          # #10151E Deep Maritime Ink
        "card_bg": (24, 33, 48),      # #182130 Atlas Slate
        "text_main": (248, 245, 240), # #F8F5F0 Editorial Cream
        "accent": (234, 179, 8),      # #EAB308 Brass Compass Gold
        "alert": (200, 75, 49),       # #C84B31 Chokepoint Terracotta
        "logo_path": ROOT_DIR / "assets" / "map_keizai_jp" / "logo_avatar_1x1.png",
    },
    "conflict_osint_jp": {
        "brand_label": "戦術ファイル・兵器解説",
        "handle": "@SenjutsuFileJP",
        "ink": (12, 14, 18),
        "card_bg": (22, 26, 32),
        "text_main": (248, 250, 252),
        "accent": (255, 212, 59),
        "alert": (239, 68, 68),
        "logo_path": None,
    },
    "hokai_keizai_jp": {
        "brand_label": "崩壊の構造",
        "handle": "@HokaiKozoJP",
        "ink": (18, 16, 15),
        "card_bg": (28, 25, 23),
        "text_main": (248, 245, 240),
        "accent": (234, 179, 8),
        "alert": (220, 38, 38),
        "logo_path": ROOT_DIR / "assets" / "hokai_keizai_jp" / "logo_avatar_1x1.png",
    },
    "mapa_ekonomii_pl": {
        "brand_label": "MAPA EKONOMII",
        "handle": "@MapaEkonomiiPL",
        "ink": (10, 14, 24),
        "card_bg": (18, 24, 38),
        "text_main": (248, 250, 252),
        "accent": (255, 212, 59),
        "alert": (220, 38, 38),
        "logo_path": None,
    },
    "kosmos_nauka_pl": {
        "brand_label": "CISZA KOSMOSU",
        "handle": "@CiszaKosmosuPL",
        "ink": (8, 12, 22),
        "card_bg": (14, 20, 34),
        "text_main": (244, 247, 252),
        "accent": (125, 211, 252),
        "alert": (234, 179, 8),
        "logo_path": None,
    },
    "kosmos_wissen_de": {
        "brand_label": "STILLE DES KOSMOS",
        "handle": "@StilleDesKosmosDE",
        "ink": (8, 12, 22),
        "card_bg": (14, 20, 34),
        "text_main": (244, 247, 252),
        "accent": (125, 211, 252),
        "alert": (234, 179, 8),
        "logo_path": None,
    },
    "rozsadny_portfel_pl": {
        "brand_label": "ROZSĄDNY PORTFEL",
        "handle": "@RozsadnyPortfelPL",
        "ink": (10, 14, 22),
        "card_bg": (18, 24, 34),
        "text_main": (248, 250, 252),
        "accent": (255, 230, 0),
        "alert": (220, 38, 38),
        "logo_path": None,
    },
}


def _hex_to_rgb(hex_color: str, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    s = (hex_color or "").strip().lstrip("#")
    if len(s) == 6 and re.fullmatch(r"[0-9a-fA-F]{6}", s):
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    return fallback


def _has_cjk(text: str) -> str:
    s = text or ""
    if re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", s):
        return "ko"
    if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", s):
        return "ja"
    return ""


def _load_font(weight: str, size: int, prefer_cjk: bool | str = False) -> ImageFont.FreeTypeFont:
    candidates: list[Path] = []
    if prefer_cjk == "ko":
        candidates.extend(
            [
                PROJECT_FONT_DIR / "NotoSansKR-Bold.ttf",
                FONT_DIR_WIN / "malgunbd.ttf",
                FONT_DIR_WIN / "malgun.ttf",
                Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
                Path("/System/Library/Fonts/AppleSDGothicNeo.ttc"),
            ]
        )
    elif prefer_cjk:
        candidates.extend(
            [
                PROJECT_FONT_DIR / "NotoSansJP-Bold.ttf",
                FONT_DIR_WIN / "YuGothB.ttc",
                FONT_DIR_WIN / "YuGothM.ttc",
                FONT_DIR_WIN / "msgothic.ttc",
                Path("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc"),
                Path("/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc"),
                Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
                Path("/System/Library/Fonts/Supplemental/Arial Unicode.ttf"),
                Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
            ]
        )
    if weight == "black":
        candidates.extend(
            [
                PROJECT_FONT_DIR / "BeVietnamPro-Black.ttf",
                PROJECT_FONT_DIR / "BeVietnamPro-ExtraBold.ttf",
                FONT_DIR_WIN / "segoeuib.ttf",
                FONT_DIR_WIN / "arialbd.ttf",
                Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            ]
        )
    elif weight == "extrabold":
        candidates.extend(
            [
                PROJECT_FONT_DIR / "BeVietnamPro-ExtraBold.ttf",
                PROJECT_FONT_DIR / "BeVietnamPro-Black.ttf",
                FONT_DIR_WIN / "segoeuib.ttf",
                FONT_DIR_WIN / "arialbd.ttf",
                Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            ]
        )
    elif weight == "mono":
        candidates.extend(
            [
                FONT_DIR_WIN / "consolab.ttf",
                PROJECT_FONT_DIR / "IBMPlexMono-700.ttf",
                PROJECT_FONT_DIR / "BeVietnamPro-ExtraBold.ttf",
                FONT_DIR_WIN / "segoeuib.ttf",
                Path("/System/Library/Fonts/Menlo.ttc"),
            ]
        )
    else:
        candidates.extend(
            [
                FONT_DIR_WIN / "segoeuib.ttf",
                PROJECT_FONT_DIR / "BeVietnamPro-ExtraBold.ttf",
                FONT_DIR_WIN / "arialbd.ttf",
                Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
            ]
        )
    for p in candidates:
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    return ImageFont.load_default()  # type: ignore[return-value]


def _probe_duration(video_path: Path) -> float:
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return max(0.0, float(res.stdout.strip() or 0.0))
    except Exception:
        return 0.0


def _extract_frame(video_path: Path, timestamp_s: float, out_jpg: Path) -> bool:
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{max(0.0, timestamp_s):.2f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(out_jpg),
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        return out_jpg.exists() and out_jpg.stat().st_size > 1024
    except Exception:
        return False


def _score_frame_visual_quality(img: Image.Image) -> float:
    """Prefer well-exposed, detailed, non-black, non-washed-out frames."""
    small = img.convert("RGB").resize((320, 180), Image.Resampling.BILINEAR)
    arr = np.asarray(small, dtype=np.float32)
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    mean_l = float(np.mean(lum))
    std_l = float(np.std(lum))
    # Edge sharpness proxy (gradient magnitude)
    gx = np.abs(np.diff(lum, axis=1))
    gy = np.abs(np.diff(lum, axis=0))
    sharpness = float(np.mean(gx) + np.mean(gy))
    # Penalize near-black or overexposed frames
    exposure_penalty = 0.0
    if mean_l < 28.0:
        exposure_penalty = (28.0 - mean_l) * 3.0
    elif mean_l > 225.0:
        exposure_penalty = (mean_l - 225.0) * 3.0
    return (sharpness * 1.8) + (std_l * 0.7) - exposure_penalty


def _fit_cover(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
    nw = max(target_w, int(round(src_w * scale)))
    nh = max(target_h, int(round(src_h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.LANCZOS)
    top = (nh - target_h) // 2
    if target_h > target_w and src_w > src_h * 0.72 and nw > target_w + 24:
        # Smart focal window for vertical 9:16 when given a landscape source
        best_left = (nw - target_w) // 2
        best_sc = -1e9
        max_x = nw - target_w
        for frac in (0.0, 0.17, 0.33, 0.50, 0.67, 0.83, 1.0):
            cx = int(round(max_x * frac))
            cand = resized.crop((cx, top, cx + target_w, top + target_h))
            sc = _score_frame_visual_quality(cand)
            if sc > best_sc:
                best_sc = sc
                best_left = cx
        out = resized.crop((best_left, top, best_left + target_w, top + target_h))
    else:
        left = (nw - target_w) // 2
        out = resized.crop((left, top, left + target_w, top + target_h))
    if scale > 1.15:
        out = out.filter(ImageFilter.UnsharpMask(radius=1.1, percent=95, threshold=2))
    return out


def _resolve_background_image(
    plan: dict[str, Any],
    run_dir: Path,
    thumb_cfg: dict[str, Any],
    override_bg_image: Path | None = None,
    override_bg_video: Path | None = None,
    override_timestamp: float | None = None,
) -> tuple[Image.Image, str]:
    from project_isolation import check_media_path_in_episode, resolve_episode_root

    episode_root = resolve_episode_root(run_dir)

    # 1. Explicit image path (allow current episode folder or shared brand assets/)
    img_candidates: list[Path] = []
    if override_bg_image:
        img_candidates.append(override_bg_image)
    cfg_bg_img = (thumb_cfg.get("bg_image_path") or "").strip()
    if cfg_bg_img:
        p = Path(cfg_bg_img)
        if not p.is_absolute():
            p = (run_dir / p).resolve()
        img_candidates.append(p)
    for img_p in img_candidates:
        if img_p.exists() and img_p.stat().st_size > 1024:
            ok_img, reason = check_media_path_in_episode(img_p, episode_root, allow_shared_assets=True)
            if not ok_img:
                raise RuntimeError(f"[thumbnail_builder] BLOCKED cross-project bg_image: {reason}")
            return Image.open(img_p).convert("RGB"), f"image:{img_p.name}"

    # 2. Explicit video + timestamp (must stay inside current episode_root)
    vid_path: Path | None = None
    explicit_ts: float | None = override_timestamp
    if override_bg_video and override_bg_video.exists():
        ok_v, reason = check_media_path_in_episode(override_bg_video, episode_root, allow_shared_assets=False)
        if not ok_v:
            raise RuntimeError(f"[thumbnail_builder] BLOCKED cross-project bg_video: {reason}")
        vid_path = override_bg_video
    elif (thumb_cfg.get("bg_video_path") or "").strip():
        p = Path(thumb_cfg["bg_video_path"])
        if not p.is_absolute():
            p = (run_dir / p).resolve()
        if p.exists():
            ok_v, reason = check_media_path_in_episode(p, episode_root, allow_shared_assets=False)
            if not ok_v:
                raise RuntimeError(f"[thumbnail_builder] BLOCKED cross-project bg_video: {reason}")
            vid_path = p
            if explicit_ts is None and thumb_cfg.get("bg_timestamp") is not None:
                explicit_ts = float(thumb_cfg["bg_timestamp"])

    # 3. Auto fallback: PRIORITIZE clean raw B-roll shots WITHOUT kinetic_overlay (strictly inside episode_root)
    # (prevents kinetic HUD text from colliding with thumbnail typography!)
    if vid_path is None:
        raw_shot_candidates: list[tuple[Path, float, int]] = []
        for sc_idx, sc in enumerate(plan.get("scenes") or []):
            for sh in sc.get("shots") or []:
                sp = (sh.get("source_video_path") or "").strip()
                if not sp:
                    continue
                p_obj = Path(sp)
                if not p_obj.exists():
                    continue
                ok_sh, _ = check_media_path_in_episode(p_obj, episode_root, allow_shared_assets=False)
                if not ok_sh:
                    continue
                # Skip self-generated HUD slides if real B-roll exists
                if "source_hud" in p_obj.parent.name.lower():
                    continue
                has_overlay = bool(sh.get("kinetic_overlay"))
                st = float(sh.get("start", 0.0))
                en = float(sh.get("end", st + 4.0))
                mid = (st + en) / 2.0
                priority = 0 if not has_overlay else 1
                raw_shot_candidates.append((p_obj, mid, priority))
                if len(raw_shot_candidates) >= 12:
                    break
            if len(raw_shot_candidates) >= 12:
                break

        raw_shot_candidates.sort(key=lambda x: x[2])
        clean_only = [c for c in raw_shot_candidates if c[2] == 0] or raw_shot_candidates
        if clean_only:
            # Evaluate up to 5 distinct clean B-roll shots and pick sharpest/best-lit frame
            sampled: list[tuple[Path, float]] = []
            seen_keys: set[str] = set()
            for p_obj, mid, _ in clean_only:
                k = f"{p_obj.name}:{int(mid)}"
                if k not in seen_keys:
                    seen_keys.add(k)
                    sampled.append((p_obj, mid))
                if len(sampled) >= 5:
                    break
            with tempfile.TemporaryDirectory(prefix="svp_thumb_raw_") as tmpd:
                tmp_dir = Path(tmpd)
                best_img: Image.Image | None = None
                best_score = -1e9
                best_label = ""
                for idx, (sp_obj, ts_val) in enumerate(sampled):
                    out_j = tmp_dir / f"raw_{idx}.jpg"
                    if _extract_frame(sp_obj, ts_val, out_j):
                        im = Image.open(out_j).convert("RGB")
                        sc_val = _score_frame_visual_quality(im)
                        if sc_val > best_score:
                            best_score = sc_val
                            best_img = im.copy()
                            best_label = f"broll:{sp_obj.parent.name}/{sp_obj.name}@{ts_val:.1f}s"
                if best_img is not None:
                    return best_img, best_label

    video_format = (plan.get("video_format") or "short_9x16").strip().lower()
    if vid_path is None:
        preferred_names = (
            ["clean_visual_16x9.mp4", "final_long_16x9.mp4", "clean_visual_9x16.mp4", "final_short.mp4"]
            if video_format == "long_16x9"
            else ["clean_visual_9x16.mp4", "final_short.mp4", "clean_visual_16x9.mp4", "final_long_16x9.mp4"]
        )
        for name in preferred_names:
            cand = run_dir / name
            if cand.exists() and cand.stat().st_size > 4096:
                vid_path = cand
                break

    if vid_path is not None and vid_path.exists():
        dur = _probe_duration(vid_path)
        with tempfile.TemporaryDirectory(prefix="svp_thumb_") as tmpd:
            tmp_dir = Path(tmpd)
            if explicit_ts is not None:
                ts_list = [max(0.0, min(explicit_ts, max(0.0, dur - 0.5)) if dur > 0 else explicit_ts)]
            else:
                ratios = [0.06, 0.16, 0.30, 0.48, 0.68]
                ts_list = [max(0.5, dur * r) for r in ratios] if dur > 3.0 else [0.5]

            best_img: Image.Image | None = None
            best_score = -1e9
            best_ts = ts_list[0]
            for idx, ts in enumerate(ts_list):
                out_j = tmp_dir / f"cand_{idx}.jpg"
                if _extract_frame(vid_path, ts, out_j):
                    im = Image.open(out_j).convert("RGB")
                    sc_val = _score_frame_visual_quality(im)
                    if sc_val > best_score:
                        best_score = sc_val
                        best_img = im.copy()
                        best_ts = ts
            if best_img is not None:
                return best_img, f"video:{vid_path.name}@{best_ts:.1f}s"

    # 4. Graceful dark editorial gradient fallback (never fails)
    fallback_bg = Image.new("RGB", (1280, 720), (14, 20, 30))
    return fallback_bg, "generated:editorial_dark"


def _extract_auto_metric(plan: dict[str, Any]) -> str:
    for term in plan.get("highlight_terms") or []:
        t = str(term).strip()
        if re.search(r"\d", t) and len(t) <= 14:
            return t.upper()
    title_blob = " ".join(plan.get("title_options") or [plan.get("title") or ""])
    m = re.search(r"(?:[$€£¥₫]?\d+(?:[.,xX]\d+)*(?:\s*(?:%|TỶ|TRIỆU|NGHÌN|NĂM|LẦN|KM))?)", title_blob, flags=re.IGNORECASE)
    if m:
        return m.group(0).strip().upper()
    return ""


def _derive_short_headline(plan: dict[str, Any]) -> str:
    hb = (plan.get("hook_banner") or "").strip()
    if hb and 2 <= len(hb.split()) <= 7:
        return hb
    raw_title = (
        (plan.get("title_options") or [None])[0]
        or plan.get("title")
        or plan.get("project_name")
        or "GÓC NHÌN THỰC CHỨNG"
    )
    t = str(raw_title).strip()
    # Prefer the punchier half before/after colon if it's crisp
    if ":" in t:
        left, right = [p.strip() for p in t.split(":", 1)]
        chosen = right if 2 <= len(right.split()) <= 7 else left
        t = chosen
    words = t.split()
    if len(words) > 7:
        words = words[:7]
    return " ".join(words).strip(" .,:;—-")


def _wrap_text_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    clean_t = (text or "").strip()
    if not clean_t:
        return []
    words = clean_t.split()
    has_wide_single = any((draw.textbbox((0, 0), w, font=font)[2] - draw.textbbox((0, 0), w, font=font)[0]) > max_width for w in words)
    if _has_cjk(clean_t) or has_wide_single:
        lines: list[str] = []
        cur = ""
        for ch in clean_t:
            trial = f"{cur}{ch}"
            bb = draw.textbbox((0, 0), trial, font=font)
            if cur and (bb[2] - bb[0]) > max_width:
                lines.append(cur)
                cur = ch.lstrip()
            else:
                cur = trial
        if cur:
            lines.append(cur)
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            lines[-1] = lines[-1].rstrip(",;:-、。")
        return lines

    lines = []
    cur = words[0]
    for w in words[1:]:
        trial = f"{cur} {w}"
        bb = draw.textbbox((0, 0), trial, font=font)
        if (bb[2] - bb[0]) <= max_width:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if not lines[-1].endswith(("?", "!", ".")):
            lines[-1] = lines[-1].rstrip(",;:-")
    return lines


def _fit_font_and_wrap(
    draw: ImageDraw.ImageDraw,
    text: str,
    weight: str,
    start_size: int,
    min_size: int,
    max_width: int,
    max_lines: int,
) -> tuple[ImageFont.FreeTypeFont, list[str]]:
    prefer_cjk = _has_cjk(text)
    for sz in range(start_size, min_size - 1, -4):
        f = _load_font(weight, sz, prefer_cjk=prefer_cjk)
        lines = _wrap_text_to_width(draw, text, f, max_width, max_lines=max_lines + 1)
        if len(lines) <= max_lines:
            widest = max((draw.textbbox((0, 0), ln, font=f)[2] - draw.textbbox((0, 0), ln, font=f)[0]) for ln in lines) if lines else 0
            if widest <= max_width:
                return f, lines
    f = _load_font(weight, min_size, prefer_cjk=prefer_cjk)
    return f, _wrap_text_to_width(draw, text, f, max_width, max_lines=max_lines)


def _draw_text_with_shadow(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    stroke_width: int = 0,
    stroke_fill: tuple[int, int, int] = (0, 0, 0),
    shadow_offset: tuple[int, int] = (4, 5),
) -> tuple[int, int, int, int]:
    x, y = xy
    sx, sy = shadow_offset
    if sx or sy:
        draw.text((x + sx, y + sy), text, font=font, fill=(0, 0, 0, 215))
    draw.text(
        (x, y),
        text,
        font=font,
        fill=(*fill, 255),
        stroke_width=stroke_width,
        stroke_fill=(*stroke_fill, 255) if stroke_width > 0 else None,
    )
    return draw.textbbox((x, y), text, font=font)


def _apply_editorial_grade(bg: Image.Image) -> Image.Image:
    graded = ImageEnhance.Contrast(bg).enhance(1.18)
    graded = ImageEnhance.Color(graded).enhance(1.10)
    graded = ImageEnhance.Brightness(graded).enhance(0.96)
    return graded


def _make_scrim_16x9(
    w: int,
    h: int,
    ink: tuple[int, int, int],
    max_x_ratio: float = 0.58,
    max_alpha: float = 206.0,
) -> Image.Image:
    # Atmospheric left editorial scrim leaving right 50-55% subject vivid + subtle bottom vignette
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)
    span = max(0.1, float(max_x_ratio))
    left_alpha = (np.clip((span - xs) / span, 0.0, 1.0) ** 1.35) * float(max_alpha)
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
    bottom_alpha = (np.clip((ys - 0.68) / 0.32, 0.0, 1.0) ** 1.45) * 115.0
    alpha = np.maximum(left_alpha[None, :], bottom_alpha[:, None]).clip(0, 235).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = ink[0]
    rgba[:, :, 1] = ink[1]
    rgba[:, :, 2] = ink[2]
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba, mode="RGBA")


def _make_scrim_9x16(w: int, h: int, ink: tuple[int, int, int]) -> Image.Image:
    # Top + heavy lower-center/bottom scrim leaving mid-top subject clearly visible
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
    top_alpha = np.clip((0.18 - ys) / 0.18, 0.0, 1.0) ** 1.4 * 155.0
    bottom_alpha = np.clip((ys - 0.44) / 0.34, 0.0, 1.0) ** 1.35 * 208.0
    alpha = np.maximum(top_alpha, bottom_alpha).clip(0, 215).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = ink[0]
    rgba[:, :, 1] = ink[1]
    rgba[:, :, 2] = ink[2]
    rgba[:, :, 3] = alpha[:, None]
    return Image.fromarray(rgba, mode="RGBA")


def _paste_channel_logo(canvas: Image.Image, logo_path: Path | None, x: int, y: int, size: int) -> bool:
    if not logo_path or not logo_path.exists():
        return False
    try:
        logo = Image.open(logo_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 5, fill=255)
        canvas.paste(logo, (x, y), mask)
        return True
    except Exception:
        return False


def _save_jpeg_under_limit(img_rgb: Image.Image, out_path: Path, max_bytes: int = 1_900_000) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for q in (94, 90, 86, 82, 76):
        img_rgb.save(out_path, format="JPEG", quality=q, optimize=True, progressive=True)
        sz = out_path.stat().st_size
        if sz <= max_bytes:
            return sz
    return out_path.stat().st_size


def _load_episode_safe_image(
    path_str: str,
    run_dir: Path,
    episode_root: Path,
    fallback_img: Image.Image,
    target_w: int,
    target_h: int,
) -> Image.Image:
    """Resolve and validate split/custom image paths against episode isolation rules."""
    from project_isolation import check_media_path_in_episode

    raw = (path_str or "").strip()
    if raw:
        p = Path(raw)
        if not p.is_absolute():
            p = (run_dir / p).resolve()
        ok, reason = check_media_path_in_episode(p, episode_root, allow_shared_assets=True)
        if not ok:
            raise RuntimeError(f"[thumbnail_builder] BLOCKED cross-project split image: {reason}")
        if p.exists() and p.stat().st_size > 1024:
            return _fit_cover(Image.open(p).convert("RGB"), target_w, target_h)
    return _fit_cover(fallback_img, target_w, target_h)


def _measure_ink_lines(
    draw: ImageDraw.ImageDraw,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    stroke_width: int = 0,
    line_gap: int = 14,
) -> tuple[list[tuple[int, int, int, int]], int, int]:
    """Measure exact ink bboxes so Vietnamese stacked diacritics (Ố, Ử, Đ) never clip."""
    bboxes: list[tuple[int, int, int, int]] = []
    max_w = 0
    total_h = 0
    for idx, ln in enumerate(lines):
        bb = draw.textbbox((0, 0), ln, font=font, stroke_width=stroke_width)
        bboxes.append(bb)
        lw = max(0, bb[2] - bb[0])
        lh = max(0, bb[3] - bb[1])
        max_w = max(max_w, lw)
        total_h += lh + (line_gap if idx > 0 else 0)
    return bboxes, max_w, total_h


def _draw_ink_aligned_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
    stroke_width: int = 0,
    stroke_fill: tuple[int, int, int] = (0, 0, 0),
    shadow_offset: tuple[int, int] = (4, 6),
    bb_rel: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, int, int]:
    """Draw text whose top-left ink pixel lands exactly at `xy`."""
    if bb_rel is None:
        bb_rel = draw.textbbox((0, 0), text, font=font, stroke_width=stroke_width)
    tx = xy[0] - bb_rel[0]
    ty = xy[1] - bb_rel[1]
    sx, sy = shadow_offset
    if sx or sy:
        draw.text(
            (tx + sx, ty + sy),
            text,
            font=font,
            fill=(0, 0, 0, 215),
            stroke_width=stroke_width,
            stroke_fill=(0, 0, 0, 215) if stroke_width > 0 else None,
        )
    draw.text(
        (tx, ty),
        text,
        font=font,
        fill=(*fill, 255),
        stroke_width=stroke_width,
        stroke_fill=(*stroke_fill, 255) if stroke_width > 0 else None,
    )
    return (xy[0], xy[1], xy[0] + (bb_rel[2] - bb_rel[0]), xy[1] + (bb_rel[3] - bb_rel[1]))


def _draw_stamp_box_lines(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    lines: list[str],
    font: ImageFont.FreeTypeFont,
    box_fill: tuple[int, int, int] = (198, 22, 28),
    border_color: tuple[int, int, int] = (255, 255, 255),
    text_fill: tuple[int, int, int] = (255, 255, 255),
    pad_x: int = 24,
    pad_y: int = 16,
    line_gap: int = 14,
) -> tuple[int, int, int, int]:
    """Draw a high-impact solid crimson stamp rectangle with crisp white border & aligned lines."""
    bboxes, max_w, total_h = _measure_ink_lines(draw, lines, font, stroke_width=0, line_gap=line_gap)
    bw = max_w + pad_x * 2
    bh = total_h + pad_y * 2
    # Drop shadow
    draw.rectangle((x + 6, y + 8, x + bw + 6, y + bh + 8), fill=(0, 0, 0, 190))
    # Main stamp box + white border
    draw.rectangle(
        (x, y, x + bw, y + bh),
        fill=(*box_fill, 248),
        outline=(*border_color, 255),
        width=4,
    )
    cy = y + pad_y
    for ln, bb in zip(lines, bboxes):
        lh = max(0, bb[3] - bb[1])
        _draw_ink_aligned_text(
            draw,
            (x + pad_x, cy),
            ln,
            font,
            fill=text_fill,
            stroke_width=0,
            shadow_offset=(2, 3),
            bb_rel=bb,
        )
        cy += lh + line_gap
    return (x, y, x + bw, y + bh)


def _draw_three_tier_stack(
    draw: ImageDraw.ImageDraw,
    *,
    pad_x: int,
    canvas_h: int,
    text_max_w: int,
    kicker: str,
    highlight_metric: str,
    headline: str,
    accent_rgb: tuple[int, int, int],
    ink_rgb: tuple[int, int, int],
    stamp_style: str = "solid_red_box",
) -> None:
    """Shared 3-tier winner typography stack (White Kicker -> Gold Metric -> Crimson Stamp Headline)."""
    is_box = stamp_style != "red_stroke"
    tiers: list[tuple[str, ImageFont.FreeTypeFont, list[str], list[tuple[int, int, int, int]], int, int]] = []

    if kicker:
        f_k, k_lines = _fit_font_and_wrap(draw, kicker, "black", start_size=48, min_size=32, max_width=text_max_w, max_lines=1)
        k_bbs, _, k_h = _measure_ink_lines(draw, k_lines, f_k, stroke_width=4, line_gap=10)
        tiers.append(("kicker", f_k, k_lines, k_bbs, k_h, 0))

    if highlight_metric:
        f_m, m_lines = _fit_font_and_wrap(
            draw, highlight_metric, "black", start_size=132, min_size=74, max_width=text_max_w, max_lines=1
        )
        m_bbs, _, m_h = _measure_ink_lines(draw, m_lines, f_m, stroke_width=5, line_gap=10)
        tiers.append(("metric", f_m, m_lines, m_bbs, m_h, 0))

    if headline:
        hl_max_w = (text_max_w - 48) if is_box else text_max_w
        hl_start = 92 if is_box else 104
        f_h, h_lines = _fit_font_and_wrap(
            draw, headline, "black", start_size=hl_start, min_size=50, max_width=hl_max_w, max_lines=2
        )
        h_stroke = 0 if is_box else 6
        h_bbs, _, h_h = _measure_ink_lines(draw, h_lines, f_h, stroke_width=h_stroke, line_gap=14)
        extra_h = 32 if is_box else 0
        tiers.append(("headline", f_h, h_lines, h_bbs, h_h + extra_h, h_stroke))

    tier_gap = 22
    total_stack_h = sum(t[4] for t in tiers) + max(0, len(tiers) - 1) * tier_gap
    cur_y = max(56, (canvas_h - total_stack_h) // 2)

    for kind, fnt, lines, bbs, tier_h, sw in tiers:
        if kind == "kicker":
            _draw_ink_aligned_text(
                draw,
                (pad_x, cur_y),
                lines[0],
                fnt,
                fill=(255, 255, 255),
                stroke_width=4,
                stroke_fill=ink_rgb,
                shadow_offset=(4, 6),
                bb_rel=bbs[0],
            )
            cur_y += tier_h + tier_gap
        elif kind == "metric":
            _draw_ink_aligned_text(
                draw,
                (pad_x, cur_y),
                lines[0],
                fnt,
                fill=accent_rgb,
                stroke_width=5,
                stroke_fill=ink_rgb,
                shadow_offset=(5, 8),
                bb_rel=bbs[0],
            )
            cur_y += tier_h + tier_gap
        else:
            if is_box:
                _draw_stamp_box_lines(
                    draw,
                    pad_x,
                    cur_y,
                    lines,
                    fnt,
                    box_fill=(198, 22, 28),
                    border_color=(255, 255, 255),
                    text_fill=(255, 255, 255),
                    pad_x=24,
                    pad_y=16,
                    line_gap=14,
                )
            else:
                ly = cur_y
                for ln, bb in zip(lines, bbs):
                    lh = max(0, bb[3] - bb[1])
                    _draw_ink_aligned_text(
                        draw,
                        (pad_x, ly),
                        ln,
                        fnt,
                        fill=(222, 28, 34),
                        stroke_width=6,
                        stroke_fill=(255, 255, 255),
                        shadow_offset=(6, 8),
                        bb_rel=bb,
                    )
                    ly += lh + 14
            cur_y += tier_h + tier_gap


def _draw_right_arrow(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    half_len: int = 16,
    fill: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> None:
    """Draw a bold crisp geometric right arrow centered at (cx, cy)."""
    pts = [
        (cx - half_len, cy - 5),
        (cx + 2, cy - 5),
        (cx + 2, cy - 13),
        (cx + half_len, cy),
        (cx + 2, cy + 13),
        (cx + 2, cy + 5),
        (cx - half_len, cy + 5),
    ]
    draw.polygon(pts, fill=fill)


def _truncate_two_lines(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
) -> list[str]:
    """Simulate YouTube mobile 2-line title wrap with ellipsis truncation on overflow."""
    clean = (text or "").strip()
    if not clean:
        return ["(Chưa có tiêu đề)"]
    lines = _wrap_text_to_width(draw, clean, font, max_width, max_lines=3)
    if len(lines) <= 2:
        return lines
    second = lines[1].rstrip(" ,.;:-—")
    while second:
        cand = f"{second}..."
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_width:
            return [lines[0], cand]
        second = second[:-1].rstrip()
    return [lines[0], "..."]


def _paste_rounded_thumb(
    canvas: Image.Image,
    thumb_rgb: Image.Image,
    xy: tuple[int, int],
    size: tuple[int, int],
    radius: int = 12,
    duration_label: str = "12:48",
) -> None:
    """Resize thumbnail and paste with rounded corners + YouTube bottom-right duration pill."""
    tw, th = size
    resized = thumb_rgb.resize((tw, th), Image.Resampling.LANCZOS).convert("RGBA")
    mask = Image.new("L", (tw, th), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, tw - 1, th - 1), radius=radius, fill=255)
    canvas.paste(resized, xy, mask)

    d_draw = ImageDraw.Draw(canvas, "RGBA")
    f_dur = _load_font("extrabold", 12 if tw < 220 else 13)
    dbb = d_draw.textbbox((0, 0), duration_label, font=f_dur)
    dw = (dbb[2] - dbb[0]) + 10
    dh = (dbb[3] - dbb[1]) + 8
    dx = xy[0] + tw - dw - 8
    dy = xy[1] + th - dh - 8
    d_draw.rounded_rectangle((dx, dy, dx + dw, dy + dh), radius=4, fill=(0, 0, 0, 220))
    d_draw.text((dx + 5 - dbb[0], dy + 4 - dbb[1]), duration_label, font=f_dur, fill=(255, 255, 255, 255))


def build_feed_preview_sheet(
    thumb_rgb: Image.Image,
    plan: dict[str, Any],
    out_preview_path: Path,
    theme: dict[str, Any],
    thumb_meta: dict[str, Any] | None = None,
) -> Path:
    """
    Generate a 1280x720 Mobile Feed & Peripheral Squint-Test Preview Sheet:
      - Panel A: YouTube Dark Mobile Feed Card (384x216 + duration pill + 2-line title truncation)
      - Panel B: YouTube Light Suggested Row (168x94 + duration pill + dark ink title)
      - Panel C: 0.2s Peripheral Squint / Gaussian Blur Test (360x202) + Packaging Diagnostics
    """
    W, H = 1280, 720
    canvas = Image.new("RGBA", (W, H), (15, 17, 21, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")

    titles = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    primary_title = titles[0] if titles else str(plan.get("project_name") or "Chưa đặt tiêu đề")
    handle_lbl = str(theme.get("brand_label") or theme.get("handle") or "CHANNEL").strip()

    f_hdr = _load_font("extrabold", 18)
    f_sub = _load_font("mono", 14)
    draw.text((48, 28), "MOBILE FEED & SQUINT-TEST PREVIEW", font=f_hdr, fill=(248, 250, 252, 240))
    draw.text((440, 31), "0.5s Glance Verification (Dark 384px + Light 168px + Blur Saliency)", font=f_sub, fill=(148, 163, 184, 230))

    # --- Panel A: YouTube Dark Mobile Card ---
    ax, ay, aw, ah = 48, 72, 420, 378
    draw.rounded_rectangle((ax, ay, ax + aw, ay + ah), radius=16, fill=(15, 15, 15, 255), outline=(45, 52, 64, 255), width=2)
    draw.text((ax + 18, ay + 12), "A. YOUTUBE DARK MOBILE FEED (384x216)", font=_load_font("mono", 12), fill=(148, 163, 184, 220))
    _paste_rounded_thumb(canvas, thumb_rgb, (ax + 18, ay + 36), (384, 216), radius=12)

    # Channel avatar circle + 2-line truncated title
    av_x, av_y = ax + 18, ay + 268
    draw.ellipse((av_x, av_y, av_x + 36, av_y + 36), fill=(*theme.get("accent", (255, 212, 59)), 255))
    initial = (handle_lbl[:1] or "V").upper()
    f_init = _load_font("black", 18)
    ibb = draw.textbbox((0, 0), initial, font=f_init)
    draw.text((av_x + 18 - (ibb[2] - ibb[0]) // 2 - ibb[0], av_y + 18 - (ibb[3] - ibb[1]) // 2 - ibb[1]), initial, font=f_init, fill=(15, 15, 15, 255))

    f_t_dark = _load_font("extrabold", 17, prefer_cjk=_has_cjk(primary_title))
    t_lines_dark = _truncate_two_lines(draw, primary_title, f_t_dark, 332)
    ty = ay + 266
    for ln in t_lines_dark:
        draw.text((ax + 66, ty), ln, font=f_t_dark, fill=(241, 241, 241, 255))
        ty += 24
    f_meta = _load_font("default", 13, prefer_cjk=_has_cjk(handle_lbl))
    draw.text((ax + 66, ty + 6), f"{handle_lbl} · 142K views · 3h ago", font=f_meta, fill=(170, 170, 170, 240))

    # --- Panel B: YouTube Light Suggested / Search Row ---
    bx, by, bw, bh = 510, 72, 722, 168
    draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=14, fill=(255, 255, 255, 255))
    draw.text((bx + 20, by + 12), "B. YOUTUBE LIGHT SUGGESTED / SEARCH (168x94)", font=_load_font("mono", 12), fill=(100, 116, 139, 240))
    _paste_rounded_thumb(canvas, thumb_rgb, (bx + 20, by + 40), (168, 94), radius=8)

    f_t_light = _load_font("extrabold", 17, prefer_cjk=_has_cjk(primary_title))
    t_lines_light = _truncate_two_lines(draw, primary_title, f_t_light, 495)
    lty = by + 42
    for ln in t_lines_light:
        draw.text((bx + 204, lty), ln, font=f_t_light, fill=(15, 15, 15, 255))
        lty += 24
    draw.text((bx + 204, lty + 8), f"{handle_lbl} · 142K views", font=f_meta, fill=(96, 96, 96, 255))

    # --- Panel C: 0.2s Peripheral Squint / Blur Saliency Test ---
    cx, cy, cw, ch = 510, 266, 722, 286
    draw.rounded_rectangle((cx, cy, cx + cw, cy + ch), radius=14, fill=(22, 26, 34, 255), outline=(45, 52, 64, 255), width=2)
    draw.text((cx + 20, cy + 14), "C. 0.2s PERIPHERAL SQUINT TEST (GAUSSIAN BLUR r=3.8)", font=_load_font("mono", 12), fill=(148, 163, 184, 230))
    blurred = thumb_rgb.resize((360, 202), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=3.8)).convert("RGBA")
    b_mask = Image.new("L", (360, 202), 0)
    ImageDraw.Draw(b_mask).rounded_rectangle((0, 0, 359, 201), radius=10, fill=255)
    canvas.paste(blurred, (cx + 20, cy + 46), b_mask)

    # Diagnostics readout beside blur preview
    meta = thumb_meta or {}
    hl_txt = str(meta.get("headline") or "").strip()
    km_txt = str(meta.get("highlight_metric") or "").strip()
    kk_txt = str(meta.get("kicker") or "").strip()
    all_thumb_words = len(" ".join(x for x in (kk_txt, km_txt, hl_txt) if x).split())
    diag_lines = [
        f"Template:   {meta.get('template', 'paradox_impact')}",
        f"Kicker:     {kk_txt or '(none)'}",
        f"Metric:     {km_txt or '(none)'}",
        f"Headline:   {hl_txt or '(none)'}",
        f"Thumb load: {all_thumb_words} words",
        f"Title #1:   {len(primary_title)} chars",
        f"Subline:    {'ON' if meta.get('subline') else 'OFF (clean)'}",
    ]
    dx = cx + 402
    dy = cy + 48
    f_diag = _load_font("mono", 14, prefer_cjk=_has_cjk(" ".join(diag_lines)))
    draw.text((dx, dy), "PACKAGING DIAGNOSTICS", font=_load_font("extrabold", 14), fill=(255, 212, 59, 255))
    dy += 28
    for dl in diag_lines:
        draw.text((dx, dy), dl[:34], font=f_diag, fill=(226, 232, 240, 245))
        dy += 24

    # Footer checklist reminder
    draw.rounded_rectangle((48, 578, 1232, 676), radius=12, fill=(22, 26, 34, 255), outline=(45, 52, 64, 255), width=1)
    check_msg = "0.5s GLANCE CHECK:  [1] Crimson/gold shape pops in Panel C?  [2] Readable at 168px in Panel B?  [3] Title != Thumbnail?"
    f_chk, chk_lines = _fit_font_and_wrap(draw, check_msg, "default", start_size=15, min_size=11, max_width=1144, max_lines=1)
    draw.text((68, 596), chk_lines[0], font=f_chk, fill=(203, 213, 225, 240))
    f_t1, t1_lines = _fit_font_and_wrap(
        draw, f"Title #1: {primary_title[:92]}", "extrabold", start_size=16, min_size=12, max_width=1144, max_lines=1
    )
    draw.text((68, 630), t1_lines[0], font=f_t1, fill=(255, 212, 59, 245))

    _save_jpeg_under_limit(canvas.convert("RGB"), out_preview_path, max_bytes=1_500_000)
    return out_preview_path


def build_short_feed_preview_sheet(
    thumb_rgb: Image.Image,
    plan: dict[str, Any],
    out_preview_path: Path,
    theme: dict[str, Any],
    thumb_meta: dict[str, Any] | None = None,
) -> Path:
    """
    Build a 1280x760 YouTube Shorts Shelf + Shorts Player Safe-Zone + 0.2s Squint Preview sheet
    for `thumbnail_9x16.jpg` so cropped subjects or UI collisions are caught immediately.
    """
    W, H = 1280, 760
    canvas = Image.new("RGBA", (W, H), (15, 17, 21, 255))
    draw = ImageDraw.Draw(canvas, "RGBA")

    titles = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    primary_title = titles[0] if titles else str(plan.get("project_name") or "Shorts Video")
    handle_lbl = str(theme.get("handle") or theme.get("brand_label") or "@Channel").strip()

    draw.text((44, 24), "SHORTS 9:16 SHELF & SAFE-ZONE PREVIEW", font=_load_font("extrabold", 19), fill=(248, 250, 252, 245))
    draw.text((488, 28), "Mobile Shelf Card (270x480) + Player UI Chrome + 0.2s Squint Check", font=_load_font("mono", 13), fill=(148, 163, 184, 230))

    # Panel A: YouTube Home Shorts Shelf Card (270x480)
    ax, ay, aw, ah = 44, 68, 326, 560
    draw.rounded_rectangle((ax, ay, ax + aw, ay + ah), radius=16, fill=(20, 23, 30, 255), outline=(48, 56, 70, 255), width=2)
    draw.text((ax + 18, ay + 12), "A. SHORTS SHELF CARD (9:16)", font=_load_font("mono", 12), fill=(148, 163, 184, 230))
    _paste_rounded_thumb(canvas, thumb_rgb, (ax + 28, ay + 40), (270, 480), radius=14)
    # Simulate YouTube Shorts shelf bottom gradient + 2-line white title overlay
    draw.rounded_rectangle((ax + 28, ay + 422, ax + 298, ay + 520), radius=14, fill=(8, 10, 14, 178))
    f_sh_t = _load_font("extrabold", 14, prefer_cjk=_has_cjk(primary_title))
    sh_lines = _truncate_two_lines(draw, primary_title, f_sh_t, 246)
    sty = ay + 444
    for ln in sh_lines:
        draw.text((ax + 40, sty), ln, font=f_sh_t, fill=(248, 250, 252, 255))
        sty += 20
    draw.text((ax + 40, ay + 494), "128K views", font=_load_font("default", 12), fill=(203, 213, 225, 235))

    # Panel B: Shorts Player Safe-Zone Chrome Check (270x480)
    bx, by, bw, bh = 398, 68, 326, 560
    draw.rounded_rectangle((bx, by, bx + bw, by + bh), radius=16, fill=(20, 23, 30, 255), outline=(48, 56, 70, 255), width=2)
    draw.text((bx + 18, by + 12), "B. PLAYER UI SAFE-ZONE CHECK", font=_load_font("mono", 12), fill=(148, 163, 184, 230))
    _paste_rounded_thumb(canvas, thumb_rgb, (bx + 28, by + 40), (270, 480), radius=14)
    # Top bar & right action rail & bottom caption danger zones
    draw.rectangle((bx + 28, by + 40, bx + 298, by + 84), fill=(239, 68, 68, 58))
    draw.rectangle((bx + 250, by + 275, bx + 298, by + 430), fill=(239, 68, 68, 68))
    draw.rectangle((bx + 28, by + 412, bx + 298, by + 520), fill=(239, 68, 68, 76))
    draw.rectangle((bx + 42, by + 230, bx + 284, by + 392), outline=(34, 197, 94, 210), width=2)
    draw.text((bx + 48, by + 212), "SAFE TEXT ZONE", font=_load_font("mono", 11), fill=(74, 222, 128, 245))

    # Panel C: 0.2s Squint Blur + Packaging Diagnostics
    cx, cy, cw, ch = 752, 68, 484, 560
    draw.rounded_rectangle((cx, cy, cx + cw, cy + ch), radius=16, fill=(20, 23, 30, 255), outline=(48, 56, 70, 255), width=2)
    draw.text((cx + 20, cy + 12), "C. 0.2s SQUINT TEST & DIAGNOSTICS", font=_load_font("mono", 12), fill=(148, 163, 184, 230))
    blurred = thumb_rgb.resize((180, 320), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=3.5)).convert("RGBA")
    b_mask = Image.new("L", (180, 320), 0)
    ImageDraw.Draw(b_mask).rounded_rectangle((0, 0, 179, 319), radius=10, fill=255)
    canvas.paste(blurred, (cx + 20, cy + 44), b_mask)

    meta = thumb_meta or {}
    diag_lines = [
        f"Engine:   {meta.get('engine', 'playwright_studio')}",
        f"Template: {meta.get('template', 'short_vertical')}",
        f"Source:   {str(meta.get('bg_source', ''))[:24]}",
        f"Kicker:   {meta.get('kicker') or '(none)'}",
        f"Metric:   {meta.get('highlight_metric') or '(none)'}",
        f"Headline: {meta.get('headline') or '(none)'}",
        f"Size:     {meta.get('size_kb', 0)} KB (1080x1920)",
    ]
    dx, dy = cx + 216, cy + 48
    f_diag = _load_font("mono", 13, prefer_cjk=_has_cjk(" ".join(diag_lines)))
    draw.text((dx, dy), "SHORT COVER AUDIT", font=_load_font("extrabold", 14), fill=(255, 212, 59, 255))
    dy += 28
    for dl in diag_lines:
        draw.text((dx, dy), dl[:28], font=f_diag, fill=(226, 232, 240, 245))
        dy += 26

    draw.rounded_rectangle((44, 648, 1236, 732), radius=12, fill=(22, 26, 34, 255), outline=(45, 52, 64, 255), width=1)
    f_t1, t1_lines = _fit_font_and_wrap(
        draw, f"{handle_lbl} · Title #1: {primary_title[:86]}", "extrabold", start_size=16, min_size=12, max_width=1150, max_lines=1
    )
    draw.text((64, 678), t1_lines[0], font=f_t1, fill=(255, 212, 59, 245))

    _save_jpeg_under_limit(canvas.convert("RGB"), out_preview_path, max_bytes=1_500_000)
    return out_preview_path


def _make_split_paradox_bg(
    bg_default: Image.Image,
    canvas_w: int,
    canvas_h: int,
    left_path: str = "",
    right_path: str = "",
    run_dir: Path | None = None,
    episode_root: Path | None = None,
) -> Image.Image:
    """CD Media warm-chaos Left vs cool-prosperity Right split backdrop with soft vertical feather."""
    if run_dir is not None and episode_root is not None:
        left_im = _load_episode_safe_image(left_path, run_dir, episode_root, bg_default, canvas_w, canvas_h)
        right_im = _load_episode_safe_image(right_path, run_dir, episode_root, bg_default, canvas_w, canvas_h)
    else:
        left_im = _fit_cover(Image.open(left_path).convert("RGB"), canvas_w, canvas_h) if left_path and Path(left_path).exists() else _fit_cover(bg_default, canvas_w, canvas_h)
        right_im = _fit_cover(Image.open(right_path).convert("RGB"), canvas_w, canvas_h) if right_path and Path(right_path).exists() else _fit_cover(bg_default, canvas_w, canvas_h)

    # Warm crimson/amber dramatic tint on Left (conflict/chaos)
    l_arr = np.asarray(ImageEnhance.Contrast(left_im).enhance(1.22), dtype=np.float32)
    l_arr[:, :, 0] = np.clip(l_arr[:, :, 0] * 1.18 + 16, 0, 255)
    l_arr[:, :, 1] = np.clip(l_arr[:, :, 1] * 0.86, 0, 255)
    l_arr[:, :, 2] = np.clip(l_arr[:, :, 2] * 0.72, 0, 255)

    # Cool electric-blue clarity tint on Right (prosperity/solution)
    r_arr = np.asarray(ImageEnhance.Contrast(right_im).enhance(1.18), dtype=np.float32)
    r_arr[:, :, 0] = np.clip(r_arr[:, :, 0] * 0.82, 0, 255)
    r_arr[:, :, 1] = np.clip(r_arr[:, :, 1] * 0.96, 0, 255)
    r_arr[:, :, 2] = np.clip(r_arr[:, :, 2] * 1.24 + 18, 0, 255)

    xs = np.linspace(0.0, 1.0, canvas_w, dtype=np.float32)
    blend = np.clip((xs - 0.38) / 0.24, 0.0, 1.0)
    blend = (blend * blend * (3.0 - 2.0 * blend))[None, :, None]  # smoothstep feather across center
    out = np.clip(l_arr * (1.0 - blend) + r_arr * blend, 0, 255).astype(np.uint8)
    return Image.fromarray(out, mode="RGB")


def _make_bottom_scrim_16x9(w: int, h: int, ink: tuple[int, int, int]) -> Image.Image:
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)
    alpha = (np.clip((ys - 0.40) / 0.50, 0.0, 1.0) ** 1.35 * 244.0).clip(0, 246).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = ink[0]
    rgba[:, :, 1] = ink[1]
    rgba[:, :, 2] = ink[2]
    rgba[:, :, 3] = alpha[:, None]
    return Image.fromarray(rgba, mode="RGBA")


def _draw_pointer_arrow(
    draw: ImageDraw.ImageDraw,
    start_xy: tuple[float, float],
    end_xy: tuple[float, float],
    shaft_w: float = 9.0,
    head_len: float = 28.0,
    head_w: float = 26.0,
    fill: tuple[int, int, int, int] = (239, 52, 52, 255),
    outline: tuple[int, int, int, int] = (255, 255, 255, 255),
) -> None:
    """Draw a bold directional pointer arrow with crisp white outline from start_xy to end_xy."""
    import math

    sx, sy = start_xy
    ex, ey = end_xy
    dx, dy = ex - sx, ey - sy
    dist = math.hypot(dx, dy)
    if dist < 12.0:
        return
    ux, uy = dx / dist, dy / dist
    px, py = -uy, ux

    # Outer dark drop shadow, then white halo, then crimson fill
    for expand, color in ((6.0, (0, 0, 0, 175)), (3.5, outline), (0.0, fill)):
        hw = (head_w / 2.0) + expand
        hl = head_len + expand * 1.3
        sw = (shaft_w / 2.0) + expand
        tip_x, tip_y = ex + ux * expand, ey + uy * expand
        base_x, base_y = tip_x - ux * hl, tip_y - uy * hl
        tail_x, tail_y = sx - ux * expand, sy - uy * expand
        poly = [
            (tail_x + px * sw, tail_y + py * sw),
            (base_x + px * sw, base_y + py * sw),
            (base_x + px * hw, base_y + py * hw),
            (tip_x, tip_y),
            (base_x - px * hw, base_y - py * hw),
            (base_x - px * sw, base_y - py * sw),
            (tail_x - px * sw, tail_y - py * sw),
        ]
        draw.polygon(poly, fill=color)


def build_thumbnail_from_plan(
    plan: dict[str, Any],
    run_dir: Path,
    out_path: Path | None = None,
    override_bg_image: Path | None = None,
    override_bg_video: Path | None = None,
    override_timestamp: float | None = None,
    dna: dict[str, Any] | None = None,
    override_template: str | None = None,
    override_cutout_source: Path | None = None,
    auto_cutout: bool | None = None,
    auto_upscale_bg: bool | None = None,
) -> dict[str, Any]:
    from project_isolation import resolve_episode_root

    episode_root = resolve_episode_root(run_dir)
    channel_id = (plan.get("channel_id") or (dna or {}).get("channel_id") or "goc_nhin_vu").strip()
    video_format = (plan.get("video_format") or "short_9x16").strip().lower()
    is_long = video_format == "long_16x9"
    canvas_w, canvas_h = (1280, 720) if is_long else (1080, 1920)

    if out_path is None:
        out_path = run_dir / ("thumbnail_16x9.jpg" if is_long else "thumbnail_9x16.jpg")

    theme = dict(CHANNEL_THEMES.get(channel_id, CHANNEL_THEMES["goc_nhin_vu"]))
    if dna:
        if dna.get("channel_name"):
            theme["brand_label"] = str(dna["channel_name"]).upper()
        if dna.get("brand_tag"):
            theme["handle"] = str(dna["brand_tag"])

    thumb_cfg = dict(plan.get("thumbnail") or {})
    if override_cutout_source is not None:
        thumb_cfg["cutout_source_path"] = str(Path(override_cutout_source).resolve())
    if auto_cutout is not None:
        thumb_cfg["auto_cutout"] = bool(auto_cutout)
    if auto_upscale_bg is not None:
        thumb_cfg["auto_upscale_bg"] = bool(auto_upscale_bg)
    engine_pref = str(thumb_cfg.get("engine") or "").strip().lower()
    if engine_pref == "pillow":
        default_long_tmpl = "paradox_impact"
    else:
        try:
            from playwright_thumbnail import resolve_channel_default_template

            default_long_tmpl = resolve_channel_default_template(channel_id, dna)
        except Exception:
            default_long_tmpl = "cinematic_drama"
    template = str(override_template or thumb_cfg.get("template") or (default_long_tmpl if is_long else "short_vertical")).strip().lower()
    accent_rgb = _hex_to_rgb(str(thumb_cfg.get("accent_color") or ""), theme["accent"])
    alert_rgb = _hex_to_rgb(str(thumb_cfg.get("alert_color") or ""), theme["alert"])
    ink_rgb = theme["ink"]
    white_rgb = theme["text_main"]

    if "kicker" in thumb_cfg:
        kicker = str(thumb_cfg.get("kicker") or "").strip().upper()
    elif thumb_cfg.get("sub_badge"):
        kicker = str(thumb_cfg.get("sub_badge") or "").strip().upper()
    elif template == "editorial":
        kicker = str(theme["brand_label"]).strip().upper()
    else:
        kicker = ""

    highlight_metric = str(thumb_cfg.get("highlight_metric") or "").strip()
    if not highlight_metric and thumb_cfg.get("highlight_metric") is None:
        highlight_metric = _extract_auto_metric(plan)
    headline = str(thumb_cfg.get("headline") or _derive_short_headline(plan)).strip().upper()
    raw_subline = str(thumb_cfg.get("subline") or "").strip()
    show_subline = bool(thumb_cfg.get("show_subline", False))
    subline = raw_subline if show_subline else ""
    show_watermark = (not is_long) or bool(thumb_cfg.get("show_watermark", False))

    bg_raw, bg_source_desc = _resolve_background_image(
        plan=plan,
        run_dir=run_dir,
        thumb_cfg=thumb_cfg,
        override_bg_image=override_bg_image,
        override_bg_video=override_bg_video,
        override_timestamp=override_timestamp,
    )

    playwright_studio_templates = {
        "short_vertical",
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
    }
    use_playwright = engine_pref != "pillow" and (
        template in playwright_studio_templates
        or (not is_long and template in ("", "short_vertical", "editorial"))
        or (template == "paradox_impact" and engine_pref == "playwright")
    )
    if use_playwright:
        try:
            from playwright_thumbnail import render_playwright_thumbnail

            pw_info = render_playwright_thumbnail(
                plan=plan,
                run_dir=run_dir,
                out_path=out_path,
                bg_raw=bg_raw,
                bg_source_desc=bg_source_desc,
                thumb_cfg=thumb_cfg,
                kicker=kicker,
                highlight_metric=highlight_metric,
                headline=headline,
                template=template,
                is_long=is_long,
                dna=dna,
            )
            pw_rgb = pw_info.pop("_pil_rgb", None)
            pw_info["feed_preview_path"] = ""
            if pw_rgb is not None and not bool(thumb_cfg.get("skip_feed_preview", False)):
                preview_out = out_path.with_name(f"{out_path.stem}_feed_preview.jpg")
                if is_long:
                    build_feed_preview_sheet(pw_rgb, plan, preview_out, theme, thumb_meta=pw_info)
                else:
                    build_short_feed_preview_sheet(pw_rgb, plan, preview_out, theme, thumb_meta=pw_info)
                pw_info["feed_preview_path"] = str(preview_out.resolve())
            return pw_info
        except Exception as exc:
            if "BLOCKED cross-project" in str(exc):
                raise
            # Graceful fallback to Pillow if Playwright/Chromium is unavailable
            template = "paradox_impact" if is_long else "editorial"

    if bool(thumb_cfg.get("auto_upscale_bg", True)) and (bg_raw.width < canvas_w or bg_raw.height < canvas_h):
        try:
            from image_studio_tools import upscale_pil_image

            bg_raw, _ = upscale_pil_image(
                bg_raw,
                cache_dir=run_dir / "_thumb_cache",
                min_width=canvas_w,
                min_height=canvas_h,
                max_dim=2400 if not is_long else 1920,
            )
        except Exception:
            pass

    if is_long and template == "paradox_impact":
        # High-CTR 3-Tier Winner Layout (Paradoxa 599K / 404K Style)
        bg_fitted = _apply_editorial_grade(_fit_cover(bg_raw, canvas_w, canvas_h))
        canvas = bg_fitted.convert("RGBA")
        canvas = Image.alpha_composite(
            canvas,
            _make_scrim_16x9(canvas_w, canvas_h, ink_rgb, max_x_ratio=0.58, max_alpha=204.0),
        )
        draw = ImageDraw.Draw(canvas, "RGBA")
        stamp_style = str(thumb_cfg.get("stamp_style") or "solid_red_box").strip().lower()
        _draw_three_tier_stack(
            draw,
            pad_x=58,
            canvas_h=canvas_h,
            text_max_w=640,
            kicker=kicker,
            highlight_metric=highlight_metric,
            headline=headline,
            accent_rgb=accent_rgb,
            ink_rgb=ink_rgb,
            stamp_style=stamp_style,
        )
        if show_watermark:
            _paste_channel_logo(canvas, theme.get("logo_path"), canvas_w - 96, 28, 58)
    elif is_long and template == "before_after_split":
        # 50/50 Split + White Divider + Center Crimson Arrow `->` (Winner #3 Style)
        half_w = canvas_w // 2
        left_p_str = str(thumb_cfg.get("bg_left_image") or "")
        right_p_str = str(thumb_cfg.get("bg_right_image") or "")
        left_im = _load_episode_safe_image(left_p_str, run_dir, episode_root, bg_raw, half_w, canvas_h)
        right_im = _load_episode_safe_image(right_p_str, run_dir, episode_root, bg_raw, canvas_w - half_w, canvas_h)
        if left_p_str or right_p_str:
            bg_source_desc = f"before_after_split:{Path(left_p_str).name if left_p_str else 'auto'}+{Path(right_p_str).name if right_p_str else 'auto'}"

        left_graded = ImageEnhance.Brightness(
            ImageEnhance.Contrast(ImageEnhance.Color(left_im).enhance(0.22)).enhance(1.24)
        ).enhance(0.88)
        right_vivid = ImageEnhance.Color(ImageEnhance.Contrast(right_im).enhance(1.22)).enhance(1.18)
        r_arr = np.asarray(right_vivid, dtype=np.float32)
        r_arr[:, :, 0] = np.clip(r_arr[:, :, 0] * 1.12 + 8, 0, 255)
        r_arr[:, :, 1] = np.clip(r_arr[:, :, 1] * 0.94, 0, 255)
        r_arr[:, :, 2] = np.clip(r_arr[:, :, 2] * 0.88, 0, 255)
        right_graded = Image.fromarray(r_arr.astype(np.uint8), mode="RGB")

        split_rgb = Image.new("RGB", (canvas_w, canvas_h))
        split_rgb.paste(left_graded, (0, 0))
        split_rgb.paste(right_graded, (half_w, 0))
        canvas = split_rgb.convert("RGBA")

        # Top + bottom readability scrim across both halves
        ys = np.linspace(0.0, 1.0, canvas_h, dtype=np.float32)
        top_a = (np.clip((0.38 - ys) / 0.38, 0.0, 1.0) ** 1.3 * 195.0)
        bot_a = (np.clip((ys - 0.68) / 0.32, 0.0, 1.0) ** 1.35 * 165.0)
        scrim_a = np.maximum(top_a, bot_a).clip(0, 215).astype(np.uint8)
        scrim = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
        scrim[:, :, 0] = ink_rgb[0]
        scrim[:, :, 1] = ink_rgb[1]
        scrim[:, :, 2] = ink_rgb[2]
        scrim[:, :, 3] = scrim_a[:, None]
        canvas = Image.alpha_composite(canvas, Image.fromarray(scrim, mode="RGBA"))
        draw = ImageDraw.Draw(canvas, "RGBA")

        # 6px vertical white divider + center circular crimson arrow badge
        draw.rectangle((half_w - 3, 0, half_w + 3, canvas_h), fill=(255, 255, 255, 255))
        cx, cy, rad = half_w, 380, 34
        draw.ellipse((cx - rad + 4, cy - rad + 6, cx + rad + 4, cy + rad + 6), fill=(0, 0, 0, 195))
        draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(206, 22, 30, 255), outline=(255, 255, 255, 255), width=4)
        _draw_right_arrow(draw, cx, cy, half_len=16)

        # Left side: label pill + bold white value
        left_label = str(thumb_cfg.get("left_label") or kicker or "TRƯỚC ĐÂY").strip().upper()
        if "→" in highlight_metric:
            parts = [p.strip() for p in highlight_metric.split("→", 1)]
            auto_l, auto_r = parts[0], parts[1]
        else:
            auto_l, auto_r = highlight_metric, headline
        left_val = str(thumb_cfg.get("left_metric") or auto_l or "").strip().upper()
        right_label = str(thumb_cfg.get("right_label") or "HIỆN NAY").strip().upper()
        right_val = str(thumb_cfg.get("right_metric") or auto_r or headline).strip().upper()

        f_lbl = _load_font("black", 28, prefer_cjk=_has_cjk(left_label + right_label))
        if left_label:
            lbb = draw.textbbox((0, 0), left_label, font=f_lbl)
            lw_p, lh_p = (lbb[2] - lbb[0]) + 28, (lbb[3] - lbb[1]) + 16
            draw.rounded_rectangle((44, 52, 44 + lw_p, 52 + lh_p), radius=6, fill=(241, 245, 249, 245))
            draw.text((44 + 14 - lbb[0], 52 + 8 - lbb[1]), left_label, font=f_lbl, fill=(15, 23, 42, 255))
        if left_val:
            f_lv, lv_lines = _fit_font_and_wrap(draw, left_val, "black", start_size=96, min_size=54, max_width=540, max_lines=2)
            ly = 124
            for ln in lv_lines:
                bb_r = draw.textbbox((0, 0), ln, font=f_lv, stroke_width=4)
                res_bb = _draw_ink_aligned_text(
                    draw, (44, ly), ln, f_lv, fill=(255, 255, 255), stroke_width=4, stroke_fill=ink_rgb, shadow_offset=(5, 7), bb_rel=bb_r
                )
                ly = res_bb[3] + 16

        # Right side: gold label pill + solid crimson stamp box
        rx = half_w + 44
        if right_label:
            rbb = draw.textbbox((0, 0), right_label, font=f_lbl)
            rw_p, rh_p = (rbb[2] - rbb[0]) + 28, (rbb[3] - rbb[1]) + 16
            draw.rounded_rectangle((rx, 52, rx + rw_p, 52 + rh_p), radius=6, fill=(*accent_rgb, 255))
            draw.text((rx + 14 - rbb[0], 52 + 8 - rbb[1]), right_label, font=f_lbl, fill=(15, 23, 42, 255))
        if right_val:
            f_rv, rv_lines = _fit_font_and_wrap(draw, right_val, "black", start_size=94, min_size=50, max_width=548 - 48, max_lines=2)
            _draw_stamp_box_lines(
                draw,
                rx,
                120,
                rv_lines,
                f_rv,
                box_fill=(198, 22, 28),
                border_color=(255, 255, 255),
                text_fill=(255, 255, 255),
                pad_x=22,
                pad_y=16,
                line_gap=12,
            )

        if thumb_cfg.get("right_metric") and headline and headline != right_val:
            f_cap, cap_lines = _fit_font_and_wrap(draw, headline, "black", start_size=46, min_size=30, max_width=548, max_lines=1)
            bb_c = draw.textbbox((0, 0), cap_lines[0], font=f_cap, stroke_width=4)
            _draw_ink_aligned_text(
                draw, (rx, 595), cap_lines[0], f_cap, fill=(255, 255, 255), stroke_width=4, stroke_fill=ink_rgb, shadow_offset=(4, 6), bb_rel=bb_c
            )
    elif is_long and template == "focal_callout":
        # Focal Target Circle + Directional Pointer Arrow + Compact Left 3-Tier Stack
        bg_fitted = _apply_editorial_grade(_fit_cover(bg_raw, canvas_w, canvas_h))
        canvas = bg_fitted.convert("RGBA")
        canvas = Image.alpha_composite(
            canvas,
            _make_scrim_16x9(canvas_w, canvas_h, ink_rgb, max_x_ratio=0.50, max_alpha=190.0),
        )
        draw = ImageDraw.Draw(canvas, "RGBA")

        focal_xy = thumb_cfg.get("focal_xy") or [0.74, 0.48]
        fx = int(canvas_w * float(focal_xy[0]))
        fy = int(canvas_h * float(focal_xy[1]))
        fr = int(thumb_cfg.get("focal_radius") or 108)
        draw.ellipse((fx - fr, fy - fr, fx + fr, fy + fr), outline=(0, 0, 0, 170), width=13)
        draw.ellipse((fx - fr, fy - fr, fx + fr, fy + fr), outline=(255, 255, 255, 240), width=10)
        draw.ellipse((fx - fr, fy - fr, fx + fr, fy + fr), outline=(239, 52, 52, 255), width=7)
        _draw_pointer_arrow(draw, (fx - fr - 95, fy - 42), (fx - fr - 12, fy - 6))

        stamp_style = str(thumb_cfg.get("stamp_style") or "solid_red_box").strip().lower()
        _draw_three_tier_stack(
            draw,
            pad_x=54,
            canvas_h=canvas_h,
            text_max_w=590,
            kicker=kicker,
            highlight_metric=highlight_metric,
            headline=headline,
            accent_rgb=accent_rgb,
            ink_rgb=ink_rgb,
            stamp_style=stamp_style,
        )
    elif is_long and template == "split_paradox":
        # CD Media - Why? Split-World Paradox Template
        left_p_str = str(thumb_cfg.get("bg_left_image") or "")
        right_p_str = str(thumb_cfg.get("bg_right_image") or "")
        bg_split = _make_split_paradox_bg(
            bg_raw,
            canvas_w,
            canvas_h,
            left_path=left_p_str,
            right_path=right_p_str,
            run_dir=run_dir,
            episode_root=episode_root,
        )
        if left_p_str or right_p_str:
            bg_source_desc = f"split_paradox:{Path(left_p_str).name if left_p_str else 'auto'}+{Path(right_p_str).name if right_p_str else 'auto'}"
        canvas = bg_split.convert("RGBA")
        canvas = Image.alpha_composite(canvas, _make_bottom_scrim_16x9(canvas_w, canvas_h, ink_rgb))
        draw = ImageDraw.Draw(canvas, "RGBA")

        if show_watermark:
            _paste_channel_logo(canvas, theme.get("logo_path"), 34, 28, 62)

        # Optional glowing hero metric in upper-right quadrant (e.g., "GDP +6%", "$5.259")
        if highlight_metric:
            f_m = _load_font("black", 86, prefer_cjk=_has_cjk(highlight_metric))
            m_bb = draw.textbbox((0, 0), highlight_metric, font=f_m)
            mw = m_bb[2] - m_bb[0]
            mx = min(canvas_w - mw - 58, max(canvas_w // 2 + 40, int(canvas_w * 0.62)))
            _draw_text_with_shadow(
                draw,
                (mx, 118),
                highlight_metric,
                f_m,
                fill=accent_rgb,
                stroke_width=4,
                stroke_fill=ink_rgb,
                shadow_offset=(5, 7),
            )

        # Bottom massive 2-line typography with inline yellow pill badge `[KICKER]` + Line 1, then Line 2
        pad_x = 62
        full_w = canvas_w - 2 * pad_x
        pill_txt = kicker or theme["brand_label"]
        f_pill = _load_font("black", 50, prefer_cjk=_has_cjk(pill_txt))
        p_bb = draw.textbbox((0, 0), pill_txt, font=f_pill)
        pw_box = (p_bb[2] - p_bb[0]) + 34
        ph_box = (p_bb[3] - p_bb[1]) + 24

        words = headline.split()
        if len(words) >= 4:
            split_i = max(2, len(words) // 2)
            l1_txt = " ".join(words[:split_i])
            l2_txt = " ".join(words[split_i:])
        else:
            l1_txt = headline
            l2_txt = subline.upper()

        f_l1, _ = _fit_font_and_wrap(draw, l1_txt, "black", start_size=82, min_size=50, max_width=max(260, full_w - pw_box - 26), max_lines=1)
        f_l2, _ = _fit_font_and_wrap(draw, l2_txt or " ", "black", start_size=90, min_size=52, max_width=full_w, max_lines=1)

        l1_bb = draw.textbbox((0, 0), l1_txt, font=f_l1)
        l1_w = l1_bb[2] - l1_bb[0]
        row1_w = pw_box + 22 + l1_w
        row1_x = max(pad_x, (canvas_w - row1_w) // 2)
        row1_y = 466 if l2_txt else 540

        draw.rounded_rectangle((row1_x, row1_y + 8, row1_x + pw_box, row1_y + 8 + ph_box), radius=6, fill=(*accent_rgb, 255))
        draw.text((row1_x + 17 - p_bb[0], row1_y + 20 - p_bb[1]), pill_txt, font=f_pill, fill=(10, 14, 20, 255))

        _draw_text_with_shadow(
            draw,
            (row1_x + pw_box + 22, row1_y),
            l1_txt,
            f_l1,
            fill=white_rgb,
            stroke_width=4,
            stroke_fill=ink_rgb,
            shadow_offset=(5, 7),
        )
        if l2_txt:
            l2_bb = draw.textbbox((0, 0), l2_txt, font=f_l2)
            l2_x = max(pad_x, (canvas_w - (l2_bb[2] - l2_bb[0])) // 2)
            _draw_text_with_shadow(
                draw,
                (l2_x, 574),
                l2_txt,
                f_l2,
                fill=white_rgb,
                stroke_width=4,
                stroke_fill=ink_rgb,
                shadow_offset=(5, 7),
            )
    elif is_long and template == "magazine_clean":
        # Duong Dia Ly Ultra-Clean Magazine Template (bright open frame, zero muddy shadows!)
        bg_clean = ImageEnhance.Contrast(_fit_cover(bg_raw, canvas_w, canvas_h)).enhance(1.10)
        bg_clean = ImageEnhance.Color(bg_clean).enhance(1.08)
        canvas = bg_clean.convert("RGBA")
        ys = np.linspace(0.0, 1.0, canvas_h, dtype=np.float32)
        top_lift = (np.clip((0.52 - ys) / 0.52, 0.0, 1.0) ** 1.4 * 90.0).astype(np.uint8)
        veil = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
        veil[:, :, :3] = [248, 250, 252]
        veil[:, :, 3] = top_lift[:, None]
        canvas = Image.alpha_composite(canvas, Image.fromarray(veil, mode="RGBA"))
        draw = ImageDraw.Draw(canvas, "RGBA")

        hero_top = (highlight_metric or kicker or headline).upper()
        hero_rgb = _hex_to_rgb(str(thumb_cfg.get("hero_color") or ""), (202, 18, 42))
        bar_rgb = _hex_to_rgb(str(thumb_cfg.get("bar_color") or ""), (28, 32, 74))

        pad_x = 90
        max_w = canvas_w - 2 * pad_x
        f_top, top_lines = _fit_font_and_wrap(draw, hero_top, "black", start_size=148, min_size=82, max_width=max_w, max_lines=1)
        t_txt = top_lines[0]
        t_bb = draw.textbbox((0, 0), t_txt, font=f_top)
        tx = (canvas_w - (t_bb[2] - t_bb[0])) // 2
        draw.text((tx - t_bb[0], 54 - t_bb[1]), t_txt, font=f_top, fill=(*hero_rgb, 255))

        f_bar, bar_lines = _fit_font_and_wrap(draw, headline, "black", start_size=76, min_size=44, max_width=max_w - 64, max_lines=1)
        b_txt = bar_lines[0]
        b_bb = draw.textbbox((0, 0), b_txt, font=f_bar)
        bw = (b_bb[2] - b_bb[0]) + 72
        bh = (b_bb[3] - b_bb[1]) + 40
        bx = (canvas_w - bw) // 2
        by = 216
        draw.rectangle((bx, by, bx + bw, by + bh), fill=(*bar_rgb, 252))
        draw.text((bx + 36 - b_bb[0], by + 20 - b_bb[1]), b_txt, font=f_bar, fill=(255, 255, 255, 255))
    elif is_long:
        bg_fitted = _apply_editorial_grade(_fit_cover(bg_raw, canvas_w, canvas_h))
        canvas = bg_fitted.convert("RGBA")
        canvas = Image.alpha_composite(canvas, _make_scrim_16x9(canvas_w, canvas_h, ink_rgb))
        draw = ImageDraw.Draw(canvas, "RGBA")

        if show_watermark:
            draw.rectangle((0, 0, 14, canvas_h), fill=(*accent_rgb, 255))

        pad_x = 64
        text_max_w = 770
        cur_y = 64

        if kicker:
            f_kicker = _load_font("extrabold", 24, prefer_cjk=_has_cjk(kicker))
            k_bb = draw.textbbox((0, 0), kicker, font=f_kicker)
            kw = k_bb[2] - k_bb[0]
            kh = k_bb[3] - k_bb[1]
            pill_x1, pill_y1 = pad_x, 54
            pill_x2, pill_y2 = pill_x1 + kw + 36, pill_y1 + kh + 20
            draw.rounded_rectangle(
                (pill_x1, pill_y1, pill_x2, pill_y2),
                radius=8,
                fill=(*alert_rgb, 235),
            )
            draw.text(
                (pill_x1 + 18 - k_bb[0], pill_y1 + 10 - k_bb[1]),
                kicker,
                font=f_kicker,
                fill=(10, 14, 20, 255),
            )
            cur_y = pill_y2 + 34

        if show_watermark:
            logo_ok = _paste_channel_logo(canvas, theme.get("logo_path"), canvas_w - 112, 42, 64)
            f_handle = _load_font("mono", 22)
            h_text = theme["handle"]
            h_bb = draw.textbbox((0, 0), h_text, font=f_handle)
            hx = (canvas_w - 128 - (h_bb[2] - h_bb[0])) if logo_ok else (canvas_w - 48 - (h_bb[2] - h_bb[0]))
            hy = 62
            draw.rounded_rectangle(
                (hx - 14, hy - 8, hx + (h_bb[2] - h_bb[0]) + 14, hy + (h_bb[3] - h_bb[1]) + 12),
                radius=6,
                fill=(*ink_rgb, 175),
            )
            draw.text((hx - h_bb[0], hy - h_bb[1]), h_text, font=f_handle, fill=(248, 250, 252, 220))

        if highlight_metric:
            f_metric, m_lines = _fit_font_and_wrap(
                draw, highlight_metric, "black", start_size=126, min_size=72, max_width=text_max_w, max_lines=1
            )
            m_txt = m_lines[0]
            m_bb = _draw_text_with_shadow(
                draw,
                (pad_x, cur_y),
                m_txt,
                f_metric,
                fill=accent_rgb,
                stroke_width=4,
                stroke_fill=ink_rgb,
                shadow_offset=(5, 7),
            )
            cur_y = m_bb[3] + 24

        hl_start = 76 if highlight_metric else 90
        f_hl, hl_lines = _fit_font_and_wrap(
            draw, headline, "black", start_size=hl_start, min_size=46, max_width=text_max_w, max_lines=3
        )
        for ln in hl_lines:
            bb = _draw_text_with_shadow(
                draw,
                (pad_x, cur_y),
                ln,
                f_hl,
                fill=white_rgb,
                stroke_width=3,
                stroke_fill=ink_rgb,
                shadow_offset=(4, 6),
            )
            cur_y = bb[3] + 28

        if subline:
            f_sub, s_lines = _fit_font_and_wrap(
                draw, subline, "extrabold", start_size=28, min_size=22, max_width=text_max_w, max_lines=1
            )
            sub_y = min(canvas_h - 68, cur_y + 18)
            _draw_text_with_shadow(
                draw,
                (pad_x, sub_y),
                s_lines[0],
                f_sub,
                fill=(226, 232, 240),
                stroke_width=2,
                stroke_fill=ink_rgb,
                shadow_offset=(2, 3),
            )
    else:
        # 9:16 Vertical Cover (`1080x1920`) — respects Reels/TikTok/Shorts safe zones
        bg_fitted = _apply_editorial_grade(_fit_cover(bg_raw, canvas_w, canvas_h))
        canvas = bg_fitted.convert("RGBA")
        canvas = Image.alpha_composite(canvas, _make_scrim_9x16(canvas_w, canvas_h, ink_rgb))
        draw = ImageDraw.Draw(canvas, "RGBA")

        draw.rectangle((0, 0, canvas_w, 14), fill=(*accent_rgb, 255))

        pad_x = 96
        text_max_w = canvas_w - (pad_x * 2)

        header_y = 140
        logo_ok = _paste_channel_logo(canvas, theme.get("logo_path"), pad_x, header_y, 72)
        if kicker:
            f_kicker = _load_font("extrabold", 28, prefer_cjk=_has_cjk(kicker))
            kx = pad_x + (92 if logo_ok else 0)
            k_bb = draw.textbbox((0, 0), kicker, font=f_kicker)
            draw.rounded_rectangle(
                (kx, header_y + 8, kx + (k_bb[2] - k_bb[0]) + 34, header_y + 62),
                radius=10,
                fill=(*alert_rgb, 235),
            )
            draw.text(
                (kx + 17 - k_bb[0], header_y + 20 - k_bb[1]),
                kicker,
                font=f_kicker,
                fill=(10, 14, 20, 255),
            )

        # Keep main typography strictly inside the vertical middle-third safe zone (y ~ 680..1240)
        # so YouTube Shorts / Reels / TikTok bottom UI & channel-card side crops never clip or cover text.
        cur_y = 700
        if highlight_metric:
            f_metric, m_lines = _fit_font_and_wrap(
                draw, highlight_metric, "black", start_size=136, min_size=80, max_width=text_max_w, max_lines=1
            )
            m_txt = m_lines[0]
            m_bb_raw = draw.textbbox((0, 0), m_txt, font=f_metric)
            mx = (canvas_w - (m_bb_raw[2] - m_bb_raw[0])) // 2
            m_bb = _draw_text_with_shadow(
                draw,
                (mx, cur_y),
                m_txt,
                f_metric,
                fill=accent_rgb,
                stroke_width=5,
                stroke_fill=ink_rgb,
                shadow_offset=(6, 8),
            )
            cur_y = m_bb[3] + 34

        f_hl, hl_lines = _fit_font_and_wrap(
            draw, headline, "black", start_size=82 if highlight_metric else 94, min_size=52, max_width=text_max_w, max_lines=3
        )
        for ln in hl_lines:
            raw_bb = draw.textbbox((0, 0), ln, font=f_hl)
            lx = (canvas_w - (raw_bb[2] - raw_bb[0])) // 2
            bb = _draw_text_with_shadow(
                draw,
                (lx, cur_y),
                ln,
                f_hl,
                fill=white_rgb,
                stroke_width=4,
                stroke_fill=ink_rgb,
                shadow_offset=(5, 7),
            )
            cur_y = bb[3] + 28

        if subline:
            f_sub, s_lines = _fit_font_and_wrap(
                draw, subline, "extrabold", start_size=32, min_size=24, max_width=text_max_w, max_lines=2
            )
            cur_y += 12
            for sln in s_lines:
                raw_bb = draw.textbbox((0, 0), sln, font=f_sub)
                sx = (canvas_w - (raw_bb[2] - raw_bb[0])) // 2
                bb = _draw_text_with_shadow(
                    draw,
                    (sx, cur_y),
                    sln,
                    f_sub,
                    fill=(226, 232, 240),
                    stroke_width=2,
                    stroke_fill=ink_rgb,
                    shadow_offset=(2, 4),
                )
                cur_y = bb[3] + 10

        plan_mkt = str(plan.get("target_market") or plan.get("language") or "vi").strip().lower().split("-")[0]
        raw_handle = thumb_cfg.get("handle")
        if raw_handle is None:
            raw_handle = ""
        handle_txt = str(raw_handle or "").strip()
        if handle_txt:
            f_handle = _load_font("mono", 26, prefer_cjk=_has_cjk(handle_txt))
            h_bb = draw.textbbox((0, 0), handle_txt, font=f_handle)
            hx = (canvas_w - (h_bb[2] - h_bb[0])) // 2
            draw.text((hx, min(cur_y + 28, 1280)), handle_txt, font=f_handle, fill=(248, 250, 252, 185))

    final_rgb = canvas.convert("RGB")
    size_bytes = _save_jpeg_under_limit(final_rgb, out_path)
    result_info: dict[str, Any] = {
        "thumbnail_path": str(out_path.resolve()),
        "width": canvas_w,
        "height": canvas_h,
        "video_format": video_format,
        "template": template,
        "size_bytes": size_bytes,
        "size_kb": round(size_bytes / 1024.0, 1),
        "bg_source": bg_source_desc,
        "kicker": kicker,
        "highlight_metric": highlight_metric,
        "headline": headline,
        "subline": subline,
        "feed_preview_path": "",
    }
    if is_long and not bool(thumb_cfg.get("skip_feed_preview", False)):
        preview_out = out_path.with_name(f"{out_path.stem}_feed_preview.jpg")
        build_feed_preview_sheet(final_rgb, plan, preview_out, theme, thumb_meta=result_info)
        result_info["feed_preview_path"] = str(preview_out.resolve())
    return result_info


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 16:9 or 9:16 Studio Thumbnail from script_plan.json")
    parser.add_argument("--plan", required=True, help="Path to script_plan.json or script_draft.json")
    parser.add_argument("--out", default="", help="Optional output JPEG path")
    parser.add_argument("--bg-image", default="", help="Optional custom background image path")
    parser.add_argument("--bg-video", default="", help="Optional custom background video path")
    parser.add_argument("--timestamp", type=float, default=None, help="Optional timestamp (sec) for --bg-video")
    parser.add_argument("--cutout-source", default="", help="Optional raw subject image to auto-cutout via rembg")
    parser.add_argument("--auto-cutout", action="store_true", help="Auto-extract foreground cutout from background")
    parser.add_argument("--no-upscale-bg", action="store_true", help="Disable auto-upscaling low-res backgrounds")
    parser.add_argument(
        "--template",
        choices=[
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
            "paradox_impact",
            "before_after_split",
            "focal_callout",
            "editorial",
            "split_paradox",
            "magazine_clean",
        ],
        default="",
        help="Override 16:9 thumbnail template",
    )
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

    info = build_thumbnail_from_plan(
        plan=plan,
        run_dir=run_dir,
        out_path=Path(args.out).resolve() if args.out else None,
        override_bg_image=Path(args.bg_image).resolve() if args.bg_image else None,
        override_bg_video=Path(args.bg_video).resolve() if args.bg_video else None,
        override_timestamp=args.timestamp,
        dna=dna,
        override_template=(args.template or None),
        override_cutout_source=Path(args.cutout_source).resolve() if args.cutout_source else None,
        auto_cutout=True if args.auto_cutout else None,
        auto_upscale_bg=False if args.no_upscale_bg else None,
    )
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
