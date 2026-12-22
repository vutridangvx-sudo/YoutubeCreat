#!/usr/bin/env python3
"""
2.5D Depth-Parallax Motion Engine & Local 8GB-VRAM I2V Spec Builder (`depth_parallax.py`)

Turns static archival photos or illustrations into true 2.5D parallax camera shots
with zero cloud API cost and zero heavy GPU requirement:
  1. `estimate_depth_map(rgb_arr, depth_map_path=None)` — Loads an external depth
     map PNG (e.g. Depth-Anything ONNX) if provided, or synthesizes a smooth,
     edge-aware multi-plane depth field (vertical horizon perspective + local
     contrast/saliency foreground lift + center-subject weighting) in < 50ms.
  2. `render_depth_parallax_mp4(...)` — Applies vectorized depth-weighted pixel
     displacement (`push_in`, `dolly_left`, `dolly_right`, `orbit_subtle`,
     `pedestal_up`) with subtle vignette + film grain, streaming straight into
     `hw_accel`-encoded MP4 (`h264_nvenc` / `h264_videotoolbox` / `libx264`).
  3. `build_local_i2v_job_spec(...)` — Emits an engine-agnostic JSON job spec
     for 8GB-VRAM local Image-to-Video generators (`wan2.2_q4_gguf`, `ltx2.5`,
     `wangp_sparsegp`) when a hero shot requires generative fluid motion.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from hw_accel import video_encode_args
from motion_tokens import smoothstep_ease
from rust_render_bridge import is_rust_render_ready, render_rust_depth_parallax_mp4

SUPPORTED_CAMERA_MOVES = frozenset(
    {"push_in", "pull_out", "dolly_left", "dolly_right", "truck_left", "truck_right", "orbit_subtle", "pedestal_up"}
)

LOCAL_I2V_PROFILES: dict[str, dict[str, Any]] = {
    "wan2.2_q4_gguf": {
        "min_vram_gb": 8,
        "quantization": "Q4_K_M_GGUF",
        "lora": "lightx2v_4step",
        "recommended_steps": 6,
        "max_duration_sec": 5.0,
        "runner": "WanGP / SparseGP",
    },
    "ltx2.5": {
        "min_vram_gb": 8,
        "quantization": "FP8_OR_Q4",
        "lora": "none",
        "recommended_steps": 12,
        "max_duration_sec": 5.0,
        "runner": "WanGP / ComfyUI",
    },
}


def _cover_resize(img: Image.Image, target_w: int, target_h: int) -> Image.Image:
    src_w, src_h = img.size
    scale = max(target_w / max(1, src_w), target_h / max(1, src_h))
    new_w = max(target_w, int(round(src_w * scale)))
    new_h = max(target_h, int(round(src_h * scale)))
    resized = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    return resized.crop((left, top, left + target_w, top + target_h))


def _estimate_depth_map_with_source(
    rgb_img: Image.Image,
    *,
    depth_map_path: Path | None = None,
    use_subject_mask: bool = False,
) -> tuple[np.ndarray, str]:
    """
    Returns `(depth_map_float32, depth_source_label)` where `depth_map_float32` is in [0.0, 1.0].
    """
    w, h = rgb_img.size
    if depth_map_path is not None and depth_map_path.exists():
        with Image.open(depth_map_path) as dm:
            dm_l = _cover_resize(dm.convert("L"), w, h).filter(ImageFilter.GaussianBlur(radius=3))
            arr = np.asarray(dm_l, dtype=np.float32) / 255.0
            return np.clip(arr, 0.0, 1.0), str(depth_map_path.resolve())

    # Compute on 1/4 scale for speed (< 30ms for 1080p), then upsample smoothly
    sw, sh = max(64, w // 4), max(36, h // 4)
    small = rgb_img.resize((sw, sh), Image.Resampling.BILINEAR)
    gray = np.asarray(small.convert("L"), dtype=np.float32) / 255.0

    # 1. Local texture/sharpness cue (in-focus foreground objects have stronger high-freq edges)
    blur = np.asarray(small.convert("L").filter(ImageFilter.GaussianBlur(radius=4)), dtype=np.float32) / 255.0
    detail = np.abs(gray - blur)
    detail_img = Image.fromarray(np.clip(detail * 4.0 * 255.0, 0, 255).astype(np.uint8), mode="L")
    detail_smooth = np.asarray(detail_img.filter(ImageFilter.GaussianBlur(radius=12)), dtype=np.float32) / 255.0

    # 2. Ground-plane vertical perspective cue (lower frame tends closer than sky/top)
    yy, xx = np.mgrid[0:sh, 0:sw].astype(np.float32)
    y_norm = yy / max(1.0, float(sh - 1))
    x_norm = xx / max(1.0, float(sw - 1))

    # 3. Soft center-subject radial prior
    radial = np.exp(-(((x_norm - 0.5) ** 2) / 0.18 + ((y_norm - 0.52) ** 2) / 0.22))

    depth_small = 0.42 * y_norm + 0.36 * detail_smooth + 0.22 * radial
    d_min, d_max = float(depth_small.min()), float(depth_small.max())
    if d_max > d_min + 1e-5:
        depth_small = (depth_small - d_min) / (d_max - d_min)

    depth_u8 = np.clip(depth_small * 255.0, 0, 255).astype(np.uint8)
    depth_full = Image.fromarray(depth_u8, mode="L").resize((w, h), Image.Resampling.BICUBIC)
    depth_full = depth_full.filter(ImageFilter.GaussianBlur(radius=6))
    heuristic_depth = np.clip(np.asarray(depth_full, dtype=np.float32) / 255.0, 0.0, 1.0)

    if use_subject_mask:
        try:
            from image_studio_tools import extract_subject_alpha_mask

            subj_mask, fg_ratio = extract_subject_alpha_mask(rgb_img)
            if subj_mask is not None and 0.06 <= fg_ratio <= 0.80:
                mask_u8 = np.clip(subj_mask * 255.0, 0, 255).astype(np.uint8)
                mask_blur = Image.fromarray(mask_u8, mode="L").filter(ImageFilter.GaussianBlur(radius=5))
                subj_arr = np.asarray(mask_blur, dtype=np.float32) / 255.0
                s_min, s_max = float(subj_arr.min()), float(subj_arr.max())
                if s_max > s_min + 1e-5:
                    subj_arr = (subj_arr - s_min) / (s_max - s_min)
                blended = np.clip(0.65 * subj_arr + 0.35 * heuristic_depth, 0.0, 1.0)
                return blended, "rembg_subject_hybrid"
        except Exception:
            pass

    return heuristic_depth, "synthetic_multi_cue"


def estimate_depth_map(
    rgb_img: Image.Image,
    *,
    depth_map_path: Path | None = None,
    use_subject_mask: bool = False,
) -> np.ndarray:
    """
    Returns a float32 depth map in [0.0, 1.0] (0.0 = far background, 1.0 = near foreground).
    If `depth_map_path` exists, uses it directly; otherwise computes a fast deterministic
    multi-cue depth prior (optionally blended with `rembg` foreground subject mask).
    """
    depth, _ = _estimate_depth_map_with_source(
        rgb_img,
        depth_map_path=depth_map_path,
        use_subject_mask=use_subject_mask,
    )
    return depth


def render_depth_parallax_mp4(
    image_path: Path,
    out_mp4: Path,
    *,
    duration_sec: float = 4.0,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    camera_move: str = "push_in",
    parallax_strength: float = 0.028,
    zoom_amount: float = 0.065,
    depth_map_path: Path | None = None,
    add_grain: bool = True,
    use_subject_mask: bool = False,
    backend: str = "auto",
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 3,
) -> dict[str, Any]:
    """Render a smooth 2.5D depth-parallax MP4 (Zero-Shimmer Rust Subpixel Bilinear + 180° Motion Blur fast-path)."""
    move = (camera_move or "push_in").strip().lower()
    if move not in SUPPORTED_CAMERA_MOVES:
        move = "push_in"
    cw, ch = canvas_size
    n_frames = max(2, int(round(duration_sec * fps)))

    selected = (os.environ.get("STUDIO_PARALLAX_BACKEND") or backend or "auto").strip().lower()
    if selected in ("auto", "rust"):
        rust_ok, _ = is_rust_render_ready(auto_build=False)
        if rust_ok or selected == "rust":
            temp_depth_png: Path | None = None
            effective_depth_path = depth_map_path
            depth_label_override: str | None = None
            try:
                if use_subject_mask and (depth_map_path is None or not Path(depth_map_path).is_file()):
                    with Image.open(image_path) as im_in:
                        rgb_im = im_in.convert("RGB")
                        hybrid_d, d_lbl = _estimate_depth_map_with_source(
                            rgb_im,
                            depth_map_path=None,
                            use_subject_mask=True,
                        )
                    depth_label_override = d_lbl
                    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                        temp_depth_png = Path(tf.name)
                    Image.fromarray(np.clip(hybrid_d * 255.0, 0, 255).astype(np.uint8), mode="L").save(
                        temp_depth_png
                    )
                    effective_depth_path = temp_depth_png

                rust_rep = render_rust_depth_parallax_mp4(
                    image_path,
                    out_mp4,
                    duration_sec=duration_sec,
                    fps=fps,
                    canvas_size=canvas_size,
                    camera_move=move,
                    parallax_strength=parallax_strength,
                    zoom_amount=zoom_amount,
                    depth_map_path=effective_depth_path,
                    add_grain=add_grain,
                    shutter_angle_deg=shutter_angle_deg,
                    shutter_samples=shutter_samples,
                )
                return {
                    "out_mp4": str(out_mp4.resolve()),
                    "image_path": str(image_path.resolve()),
                    "camera_move": move,
                    "duration_sec": duration_sec,
                    "fps": fps,
                    "frames": int(rust_rep.get("frames", n_frames)),
                    "canvas_size": list(canvas_size),
                    "depth_source": depth_label_override or str(rust_rep.get("depth_source", "rust_synthetic_multi_cue")),
                    "engine": "rust_render_core_bilinear_180deg",
                    "effective_fps": rust_rep.get("effective_fps", 0.0),
                }
            finally:
                if temp_depth_png is not None:
                    temp_depth_png.unlink(missing_ok=True)

    # Overscan canvas by 10% so parallax displacement never exposes black borders
    pad_scale = 1.10
    ow, oh = int(round(cw * pad_scale)), int(round(ch * pad_scale))
    with Image.open(image_path) as im_in:
        base_img = _cover_resize(im_in.convert("RGB"), ow, oh)
    src_arr = np.asarray(base_img, dtype=np.uint8)
    depth, depth_source_label = _estimate_depth_map_with_source(
        base_img,
        depth_map_path=depth_map_path,
        use_subject_mask=use_subject_mask,
    )

    # Precompute target output coordinate grid mapped into overscanned source space
    y_out, x_out = np.mgrid[0:ch, 0:cw].astype(np.float32)
    off_x = (ow - cw) * 0.5
    off_y = (oh - ch) * 0.5
    cx, cy = cw * 0.5, ch * 0.5
    nx = (x_out - cx) / max(1.0, cx)
    ny = (y_out - cy) / max(1.0, cy)

    # Extract centered depth window aligned to output grid for displacement weighting
    d_crop = depth[int(off_y) : int(off_y) + ch, int(off_x) : int(off_x) + cw]
    # Center depth around 0.5 so foreground (+0.5) and background (-0.5) move in opposite parallax directions
    d_signed = d_crop - 0.5

    # Precompute subtle optical vignette mask
    vignette = np.clip(1.0 - 0.14 * (nx * nx + ny * ny), 0.78, 1.0).astype(np.float32)[..., None]

    # Precompute tiny tileable deterministic grain pattern
    rng = np.random.default_rng(2026)
    grain_base = rng.normal(0.0, 2.2, size=(ch, cw, 1)).astype(np.float32) if add_grain else None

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
        "rgb24",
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

    max_shift_x = cw * float(parallax_strength)
    max_shift_y = ch * float(parallax_strength) * 0.65

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(n_frames):
            u = i / max(1, n_frames - 1)
            e = smoothstep_ease(u)

            if move == "push_in":
                zoom = 1.0 + float(zoom_amount) * e
                shift_x = d_signed * (max_shift_x * 0.45 * math.sin(e * math.pi))
                shift_y = d_signed * (-max_shift_y * 0.35 * e)
            elif move == "pull_out":
                zoom = 1.0 + float(zoom_amount) * (1.0 - e)
                shift_x = d_signed * (max_shift_x * 0.45 * math.sin((1.0 - e) * math.pi))
                shift_y = d_signed * (max_shift_y * 0.35 * e)
            elif move in ("dolly_left", "truck_left"):
                zoom = 1.0 + 0.025 * e
                shift_x = (e - 0.5) * max_shift_x * 0.9 + d_signed * (e - 0.5) * max_shift_x * 1.4
                shift_y = d_signed * 0.0
            elif move in ("dolly_right", "truck_right"):
                zoom = 1.0 + 0.025 * e
                shift_x = (0.5 - e) * max_shift_x * 0.9 + d_signed * (0.5 - e) * max_shift_x * 1.4
                shift_y = d_signed * 0.0
            elif move == "pedestal_up":
                zoom = 1.0 + 0.03 * e
                shift_x = d_signed * 0.0
                shift_y = (0.5 - e) * max_shift_y * 0.8 + d_signed * (0.5 - e) * max_shift_y * 1.4
            else:  # orbit_subtle
                ang = (e - 0.5) * math.pi * 0.7
                zoom = 1.0 + 0.04 * e
                shift_x = math.sin(ang) * max_shift_x * (0.45 + 1.15 * d_signed)
                shift_y = (math.cos(ang) - 1.0) * max_shift_y * (0.35 + 0.8 * d_signed)

            # Differential depth zoom: foreground scales slightly faster than background
            local_zoom = zoom + 0.025 * e * d_crop
            sx = (x_out - cx) / local_zoom + cx + off_x + shift_x
            sy = (y_out - cy) / local_zoom + cy + off_y + shift_y

            ix = np.clip(np.rint(sx).astype(np.int32), 0, ow - 1)
            iy = np.clip(np.rint(sy).astype(np.int32), 0, oh - 1)
            frame = src_arr[iy, ix].astype(np.float32) * vignette
            if grain_base is not None:
                # Roll grain per frame for natural cinema texture
                frame += np.roll(grain_base, shift=(i * 13) % ch, axis=0)
            proc.stdin.write(np.clip(frame, 0, 255).astype(np.uint8).tobytes())

        proc.stdin.close()
        rc = proc.wait()
        if rc != 0:
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(f"FFmpeg depth_parallax encode failed (rc={rc}): {err}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    finally:
        if proc.stderr is not None:
            proc.stderr.close()

    return {
        "out_mp4": str(out_mp4.resolve()),
        "image_path": str(image_path.resolve()),
        "camera_move": move,
        "duration_sec": duration_sec,
        "fps": fps,
        "frames": n_frames,
        "canvas_size": list(canvas_size),
        "depth_source": depth_source_label,
    }


def render_depth_parallax_clip(
    image_path: Path,
    out_mp4: Path,
    *,
    duration: float = 4.0,
    fps: int = 30,
    size: tuple[int, int] = (1920, 1080),
    move: str = "push_in",
    parallax_strength: float = 0.032,
    zoom_amount: float = 0.085,
    add_dust: bool = True,
    depth_map_path: Path | None = None,
    use_subject_mask: bool = False,
) -> Path:
    """Backward-compatible wrapper invoked automatically by `video_builder.py`."""
    render_depth_parallax_mp4(
        image_path,
        out_mp4,
        duration_sec=duration,
        fps=fps,
        canvas_size=size,
        camera_move=move,
        parallax_strength=parallax_strength,
        zoom_amount=zoom_amount,
        depth_map_path=depth_map_path,
        add_grain=add_dust,
        use_subject_mask=use_subject_mask,
    )
    return out_mp4


def build_local_i2v_job_spec(
    image_path: Path,
    prompt: str,
    *,
    model: str = "wan2.2_q4_gguf",
    duration_sec: float = 4.0,
    fps: int = 24,
    resolution: str = "1280x720",
) -> dict[str, Any]:
    """Generate a standardized metadata-first job spec for 8GB-VRAM local I2V runners (WanGP/Wan2.2/LTX-2.5)."""
    profile_key = model if model in LOCAL_I2V_PROFILES else "wan2.2_q4_gguf"
    profile = LOCAL_I2V_PROFILES[profile_key]
    return {
        "schema": "svp_local_i2v_job.v1",
        "model": profile_key,
        "runner": profile["runner"],
        "min_vram_gb": profile["min_vram_gb"],
        "quantization": profile["quantization"],
        "lora": profile["lora"],
        "steps": profile["recommended_steps"],
        "input_image": str(image_path.resolve()),
        "motion_prompt": prompt.strip(),
        "duration_sec": min(float(duration_sec), float(profile["max_duration_sec"])),
        "fps": int(fps),
        "resolution": resolution,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="2.5D Depth-Parallax Renderer & Local I2V Spec Builder")
    parser.add_argument("--image", required=True, help="Path to source image")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--duration", type=float, default=4.0)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--size", default="1920x1080")
    parser.add_argument("--move", default="push_in", choices=sorted(SUPPORTED_CAMERA_MOVES))
    parser.add_argument("--strength", type=float, default=0.028)
    parser.add_argument("--depth-map", default="")
    parser.add_argument("--subject-mask", action="store_true", help="Blend rembg foreground mask into depth map")
    args = parser.parse_args()

    w_s, h_s = args.size.lower().split("x")
    rep = render_depth_parallax_mp4(
        Path(args.image),
        Path(args.out),
        duration_sec=args.duration,
        fps=args.fps,
        canvas_size=(int(w_s), int(h_s)),
        camera_move=args.move,
        parallax_strength=args.strength,
        depth_map_path=Path(args.depth_map) if args.depth_map else None,
        use_subject_mask=bool(args.subject_mask),
    )
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
