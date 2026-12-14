#!/usr/bin/env python3
"""
Local Studio Image Enhancement & Cutout Engine (`image_studio_tools.py`)

Lightweight, project-isolated local media enhancers for `d:/social-video-pipeline`:
  1. `upscale_image` / `upscale_pil_image` — Upscales low-res archival photos & video frames
     using `realesrgan-ncnn-vulkan.exe` (Vulkan GPU) with deterministic per-folder caching
     and graceful Pillow LANCZOS + UnsharpMask fallback.
  2. `cutout_subject` / `extract_subject_alpha_mask` — Removes backgrounds using `rembg`
     (ONNX U2-Net) with lazy session caching, optional pre-upscaling for crisp edges,
     foreground-ratio sanity gating, and transparent-margin trimming.
  3. `probe_image_tools` & CLI (`status`, `upscale`, `cutout`) — Inspects tool availability
     and runs standalone image jobs.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter, ImageOps

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_REALESRGAN_EXE = ROOT_DIR / "tools" / "realesrgan" / "realesrgan-ncnn-vulkan.exe"
DEFAULT_CUTOUT_MODEL = "birefnet-general-lite"

_X4_ONLY_MODELS = frozenset({"realesrgan-x4plus", "realesrgan-x4plus-anime", "realesrnet-x4plus"})
_REMBG_SESSIONS: dict[str, Any] = {}


def find_realesrgan_binary() -> Path | None:
    """Locate `realesrgan-ncnn-vulkan` binary from env, local `tools/realesrgan/`, or PATH."""
    env_bin = os.environ.get("REALESRGAN_BIN", "").strip()
    if env_bin:
        p = Path(env_bin).expanduser().resolve()
        if p.is_file():
            return p

    if DEFAULT_REALESRGAN_EXE.is_file():
        return DEFAULT_REALESRGAN_EXE.resolve()

    which_bin = shutil.which("realesrgan-ncnn-vulkan") or shutil.which("realesrgan-ncnn-vulkan.exe")
    if which_bin:
        return Path(which_bin).resolve()

    return None


def _resolve_models_dir(bin_path: Path) -> Path:
    return (bin_path.parent / "models").resolve()


def _list_available_realesrgan_models(models_dir: Path) -> list[str]:
    if not models_dir.is_dir():
        return []
    names: set[str] = set()
    for p in models_dir.glob("*.param"):
        stem = p.stem
        if (models_dir / f"{stem}.bin").is_file():
            if stem.startswith("realesr-animevideov3"):
                names.add("realesr-animevideov3")
            else:
                names.add(stem)
    return sorted(names)


def probe_image_tools() -> dict[str, Any]:
    """Return structured availability and runtime details for `rembg` and `realesrgan`."""
    rembg_info: dict[str, Any] = {
        "available": False,
        "version": "",
        "onnx_providers": [],
    }
    try:
        import onnxruntime as ort  # type: ignore
        import rembg  # type: ignore  # noqa: F401

        try:
            ver = importlib.metadata.version("rembg")
        except Exception:
            ver = getattr(rembg, "__version__", "unknown")
        rembg_info = {
            "available": True,
            "version": str(ver),
            "onnx_providers": list(ort.get_available_providers()),
        }
    except Exception as exc:
        rembg_info["error"] = str(exc)

    bin_path = find_realesrgan_binary()
    if bin_path is not None:
        models_dir = _resolve_models_dir(bin_path)
        models = _list_available_realesrgan_models(models_dir)
        esrgan_info: dict[str, Any] = {
            "available": bool(models),
            "binary": str(bin_path),
            "models_dir": str(models_dir),
            "models": models,
        }
        if not models:
            esrgan_info["error"] = f"No valid .param/.bin models found in {models_dir}"
    else:
        esrgan_info = {
            "available": False,
            "binary": "",
            "models_dir": "",
            "models": [],
        }

    return {
        "rembg": rembg_info,
        "realesrgan": esrgan_info,
    }


def _atomic_save_png(img: Image.Image, target_path: Path) -> None:
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_img_", suffix=".png", dir=str(target_path.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        img.save(tmp_path, format="PNG", optimize=False)
        os.replace(tmp_path, target_path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise


def _has_meaningful_alpha(img: Image.Image) -> bool:
    if img.mode in ("RGBA", "LA", "PA"):
        alpha = img.getchannel("A")
        extrema = alpha.getextrema()
        return extrema[0] < 250
    if img.mode == "P" and "transparency" in img.info:
        rgba = img.convert("RGBA")
        extrema = rgba.getchannel("A").getextrema()
        return extrema[0] < 250
    return False


def _cap_max_dim(img: Image.Image, max_dim: int) -> Image.Image:
    if max_dim <= 0:
        return img
    w, h = img.size
    longest = max(w, h)
    if longest <= max_dim:
        return img
    ratio = max_dim / float(longest)
    nw = max(1, int(round(w * ratio)))
    nh = max(1, int(round(h * ratio)))
    return img.resize((nw, nh), Image.Resampling.LANCZOS)


def _pillow_upscale_fallback(
    img: Image.Image,
    *,
    min_width: int,
    min_height: int,
    max_dim: int,
) -> Image.Image:
    w, h = img.size
    scale = max(
        1.0,
        float(min_width) / max(1, w) if min_width > 0 else 1.0,
        float(min_height) / max(1, h) if min_height > 0 else 1.0,
    )
    if scale > 1.0:
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        if max_dim > 0 and max(nw, nh) > max_dim:
            cap_ratio = max_dim / float(max(nw, nh))
            nw = max(1, int(round(nw * cap_ratio)))
            nh = max(1, int(round(nh * cap_ratio)))
        up = img.resize((nw, nh), Image.Resampling.LANCZOS)
        if up.mode in ("RGB", "RGBA"):
            if up.mode == "RGBA":
                alpha = up.getchannel("A")
                rgb = up.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.0, percent=110, threshold=2))
                rgb.putalpha(alpha)
                return rgb
            return up.filter(ImageFilter.UnsharpMask(radius=1.0, percent=110, threshold=2))
        return up
    return _cap_max_dim(img, max_dim)


def upscale_image(
    input_path: Path,
    out_path: Path | None = None,
    *,
    min_width: int = 1280,
    min_height: int = 720,
    max_dim: int = 2560,
    model: str = "realesrgan-x4plus",
    scale: int = 4,
    force: bool = False,
    cache_dir: Path | None = None,
    strict: bool = False,
) -> dict[str, Any]:
    """
    Upscale a low-resolution image using `realesrgan-ncnn-vulkan` with per-project caching
    and Pillow LANCZOS fallback.
    """
    src_path = Path(input_path).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"Input image not found: {src_path}")

    with Image.open(src_path) as im_probe:
        im_oriented = ImageOps.exif_transpose(im_probe)
        orig_w, orig_h = im_oriented.size
        has_alpha = _has_meaningful_alpha(im_oriented)
        src_rgba_or_rgb = im_oriented.convert("RGBA" if has_alpha else "RGB")

    if not force and orig_w >= min_width and orig_h >= min_height:
        return {
            "path": str(src_path),
            "upscaled": False,
            "cached": False,
            "engine": "skipped_already_hd",
            "orig_size": [orig_w, orig_h],
            "out_size": [orig_w, orig_h],
        }

    stat = src_path.stat()
    eff_scale = 4 if model in _X4_ONLY_MODELS else (scale if scale in (2, 3, 4) else 4)
    key_raw = f"{src_path}|{stat.st_size}|{stat.st_mtime_ns}|{model}|{eff_scale}|{max_dim}"
    cache_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]

    resolved_cache_dir = Path(cache_dir).resolve() if cache_dir is not None else (src_path.parent / "_enhanced_cache")
    cache_png = resolved_cache_dir / f"{src_path.stem}_up_{cache_key}.png"
    target_path = Path(out_path).resolve() if out_path is not None else cache_png

    if not force and cache_png.is_file() and cache_png.stat().st_size > 128:
        try:
            with Image.open(cache_png) as cached_im:
                out_w, out_h = cached_im.size
            if target_path != cache_png:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache_png, target_path)
            return {
                "path": str(target_path),
                "upscaled": True,
                "cached": True,
                "engine": "cache_hit",
                "orig_size": [orig_w, orig_h],
                "out_size": [out_w, out_h],
                "model": model,
            }
        except Exception:
            pass

    bin_path = find_realesrgan_binary()
    warning_msg = ""
    engine_used = ""
    out_img: Image.Image | None = None

    if bin_path is not None:
        models_dir = _resolve_models_dir(bin_path)
        avail_models = _list_available_realesrgan_models(models_dir)
        active_model = model if model in avail_models else (avail_models[0] if avail_models else "")
        if active_model:
            active_scale = 4 if active_model in _X4_ONLY_MODELS else eff_scale
            with tempfile.TemporaryDirectory(prefix="esrgan_") as td:
                td_path = Path(td)
                tmp_in = td_path / "input.png"
                tmp_out = td_path / "output.png"
                rgb_in = src_rgba_or_rgb.convert("RGB")
                rgb_in.save(tmp_in, format="PNG")
                cmd = [
                    str(bin_path),
                    "-i",
                    str(tmp_in),
                    "-o",
                    str(tmp_out),
                    "-m",
                    str(models_dir),
                    "-n",
                    active_model,
                    "-s",
                    str(active_scale),
                    "-f",
                    "png",
                ]
                try:
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    if proc.returncode == 0 and tmp_out.is_file() and tmp_out.stat().st_size > 128:
                        with Image.open(tmp_out) as up_im:
                            up_rgb = up_im.convert("RGB")
                            up_rgb = _cap_max_dim(up_rgb, max_dim)
                            if has_alpha:
                                orig_alpha = src_rgba_or_rgb.getchannel("A")
                                up_alpha = orig_alpha.resize(up_rgb.size, Image.Resampling.LANCZOS)
                                up_rgba = up_rgb.convert("RGBA")
                                up_rgba.putalpha(up_alpha)
                                out_img = up_rgba
                            else:
                                out_img = up_rgb
                            engine_used = "realesrgan-ncnn-vulkan"
                            model = active_model
                    else:
                        err_txt = (proc.stderr or proc.stdout or "").strip()
                        warning_msg = f"realesrgan-ncnn-vulkan failed (rc={proc.returncode}): {err_txt[:240]}"
                except Exception as exc:
                    warning_msg = f"realesrgan-ncnn-vulkan execution error: {exc}"
        else:
            warning_msg = f"No Real-ESRGAN models found in {models_dir}"
    else:
        warning_msg = "realesrgan-ncnn-vulkan binary not found"

    if out_img is None:
        if strict:
            raise RuntimeError(warning_msg or "Real-ESRGAN upscaling failed in strict mode")
        out_img = _pillow_upscale_fallback(
            src_rgba_or_rgb,
            min_width=min_width,
            min_height=min_height,
            max_dim=max_dim,
        )
        engine_used = "pillow_lanczos_fallback"

    if out_path is None or cache_dir is not None:
        _atomic_save_png(out_img, cache_png)
        if target_path != cache_png:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cache_png, target_path)
    else:
        _atomic_save_png(out_img, target_path)

    res: dict[str, Any] = {
        "path": str(target_path),
        "upscaled": True,
        "cached": False,
        "engine": engine_used,
        "orig_size": [orig_w, orig_h],
        "out_size": [out_img.width, out_img.height],
        "model": model,
    }
    if warning_msg:
        res["warning"] = warning_msg
    return res


def upscale_pil_image(
    im: Image.Image,
    *,
    cache_dir: Path,
    min_width: int = 1280,
    min_height: int = 720,
    max_dim: int = 2560,
    model: str = "realesrgan-x4plus",
    force: bool = False,
) -> tuple[Image.Image, dict[str, Any]]:
    """Upscale an in-memory `PIL.Image` via `upscale_image`, using `cache_dir` for deduplication."""
    if not force and im.width >= min_width and im.height >= min_height:
        return im, {
            "upscaled": False,
            "cached": False,
            "engine": "skipped_already_hd",
            "orig_size": [im.width, im.height],
            "out_size": [im.width, im.height],
        }

    cdir = Path(cache_dir).resolve()
    cdir.mkdir(parents=True, exist_ok=True)
    raw_hash = hashlib.sha256(im.tobytes() + f"|{im.mode}|{im.size}".encode("utf-8")).hexdigest()[:16]
    src_png = cdir / f"pil_src_{raw_hash}.png"
    if not src_png.is_file():
        _atomic_save_png(im, src_png)

    info = upscale_image(
        src_png,
        min_width=min_width,
        min_height=min_height,
        max_dim=max_dim,
        model=model,
        force=force,
        cache_dir=cdir,
    )
    with Image.open(info["path"]) as out_im:
        loaded = out_im.copy()
    return loaded, info


def _get_rembg_session(model: str) -> Any:
    sess = _REMBG_SESSIONS.get(model)
    if sess is None:
        import rembg  # type: ignore

        sess = rembg.new_session(model)
        _REMBG_SESSIONS[model] = sess
    return sess


def cutout_subject(
    input_path: Path,
    out_path: Path | None = None,
    *,
    model: str = DEFAULT_CUTOUT_MODEL,
    alpha_matting: bool = False,
    decontaminate: bool = True,
    trim_transparent: bool = True,
    pad_px: int = 8,
    upscale_first_if_small: bool = True,
    min_subject_dim: int = 720,
    cache_dir: Path | None = None,
    force: bool = False,
    strict: bool = False,
) -> dict[str, Any]:
    """
    Segment foreground subject to a transparent RGBA PNG using `rembg` (ONNX),
    with optional pre-upscaling, edge decontamination, solidity gating, and border trimming.
    """
    src_path = Path(input_path).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"Input image not found: {src_path}")

    with Image.open(src_path) as im_probe:
        im_oriented = ImageOps.exif_transpose(im_probe)
        orig_w, orig_h = im_oriented.size

    stat = src_path.stat()
    key_raw = (
        f"v2|{src_path}|{stat.st_size}|{stat.st_mtime_ns}|{model}|"
        f"{int(alpha_matting)}|{int(decontaminate)}|{int(trim_transparent)}|{pad_px}|{int(upscale_first_if_small)}|{min_subject_dim}"
    )
    cache_key = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    resolved_cache_dir = Path(cache_dir).resolve() if cache_dir is not None else (src_path.parent / "_enhanced_cache")
    cache_png = resolved_cache_dir / f"{src_path.stem}_cutout_{cache_key}.png"
    meta_json = resolved_cache_dir / f"{src_path.stem}_cutout_{cache_key}.json"
    target_path = Path(out_path).resolve() if out_path is not None else cache_png

    if not force and cache_png.is_file() and cache_png.stat().st_size > 128 and meta_json.is_file():
        try:
            saved_meta = json.loads(meta_json.read_text(encoding="utf-8"))
            if target_path != cache_png:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(cache_png, target_path)
            saved_meta["path"] = str(target_path)
            saved_meta["cached"] = True
            return saved_meta
        except Exception:
            pass

    working_path = src_path
    if upscale_first_if_small and max(orig_w, orig_h) < min_subject_dim:
        up_res = upscale_image(
            src_path,
            min_width=min_subject_dim if orig_w >= orig_h else 0,
            min_height=min_subject_dim if orig_h > orig_w else 0,
            max_dim=1920,
            cache_dir=resolved_cache_dir,
            strict=False,
        )
        working_path = Path(up_res["path"])

    try:
        import rembg  # type: ignore

        session = _get_rembg_session(model)
        with Image.open(working_path) as work_im:
            work_rgb = ImageOps.exif_transpose(work_im).convert("RGB")
        use_decontam = bool(decontaminate) and (not alpha_matting)
        try:
            rgba_out = rembg.remove(
                work_rgb,
                session=session,
                alpha_matting=alpha_matting,
                decontaminate=use_decontam,
            )
        except Exception:
            if not use_decontam:
                raise
            rgba_out = rembg.remove(
                work_rgb,
                session=session,
                alpha_matting=alpha_matting,
                decontaminate=False,
            )
        if not isinstance(rgba_out, Image.Image):
            raise RuntimeError("rembg.remove did not return a PIL.Image")
        rgba_out = rgba_out.convert("RGBA")
    except Exception as exc:
        if strict:
            raise
        return {
            "path": str(src_path),
            "valid_cutout": False,
            "fg_ratio": 0.0,
            "solidity": 0.0,
            "orig_size": [orig_w, orig_h],
            "out_size": [orig_w, orig_h],
            "model": model,
            "cached": False,
            "error": str(exc),
        }

    alpha_arr = np.asarray(rgba_out.getchannel("A"), dtype=np.uint8).copy()
    alpha_arr[alpha_arr < 14] = 0
    alpha_arr[alpha_arr >= 240] = 255
    rgba_out.putalpha(Image.fromarray(alpha_arr, mode="L"))

    fg_ratio = float((alpha_arr > 24).mean())
    solid_ratio = float((alpha_arr >= 220).mean())
    solidity = float(solid_ratio / fg_ratio) if fg_ratio > 1e-6 else 0.0
    valid_cutout = (0.015 <= fg_ratio <= 0.96) and (solidity >= 0.60)

    if trim_transparent and valid_cutout:
        mask_bin = rgba_out.getchannel("A").point(lambda a: 255 if a > 16 else 0)
        bbox = mask_bin.getbbox()
        if bbox:
            x0 = max(0, bbox[0] - pad_px)
            y0 = max(0, bbox[1] - pad_px)
            x1 = min(rgba_out.width, bbox[2] + pad_px)
            y1 = min(rgba_out.height, bbox[3] + pad_px)
            if x1 > x0 and y1 > y0:
                rgba_out = rgba_out.crop((x0, y0, x1, y1))

    if out_path is None or cache_dir is not None:
        _atomic_save_png(rgba_out, cache_png)
        if target_path != cache_png:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cache_png, target_path)
    else:
        _atomic_save_png(rgba_out, target_path)

    res: dict[str, Any] = {
        "path": str(target_path),
        "valid_cutout": bool(valid_cutout),
        "fg_ratio": round(fg_ratio, 4),
        "solidity": round(solidity, 4),
        "orig_size": [orig_w, orig_h],
        "out_size": [rgba_out.width, rgba_out.height],
        "model": model,
        "cached": False,
    }
    if (0.015 <= fg_ratio <= 0.96) and (solidity < 0.60):
        res["warning"] = "low_opacity_ghost_mask"
    if out_path is None or cache_dir is not None:
        try:
            meta_json.parent.mkdir(parents=True, exist_ok=True)
            meta_json.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    return res


def extract_subject_alpha_mask(
    rgb_img: Image.Image,
    *,
    model: str = DEFAULT_CUTOUT_MODEL,
) -> tuple[np.ndarray | None, float]:
    """
    Extract a normalized `[0.0, 1.0]` float32 foreground subject mask for `depth_parallax.py`.
    Returns `(None, 0.0)` gracefully if `rembg` is unavailable or fails.
    """
    try:
        import rembg  # type: ignore

        session = _get_rembg_session(model)
        rgb = rgb_img.convert("RGB")
        rgba = rembg.remove(rgb, session=session, alpha_matting=False)
        if not isinstance(rgba, Image.Image):
            return None, 0.0
        alpha_arr = np.asarray(rgba.convert("RGBA").getchannel("A"), dtype=np.float32) / 255.0
        fg_ratio = float((alpha_arr > (24.0 / 255.0)).mean())
        return np.clip(alpha_arr, 0.0, 1.0), fg_ratio
    except Exception:
        return None, 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Studio Image Tools (Real-ESRGAN + rembg)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Inspect availability of rembg and realesrgan-ncnn-vulkan")

    p_up = sub.add_parser("upscale", help="Upscale a low-resolution image")
    p_up.add_argument("--input", required=True, help="Input image path")
    p_up.add_argument("--out", default="", help="Optional output PNG path")
    p_up.add_argument("--model", default="realesrgan-x4plus", help="Real-ESRGAN model name")
    p_up.add_argument("--min-width", type=int, default=1280)
    p_up.add_argument("--min-height", type=int, default=720)
    p_up.add_argument("--max-dim", type=int, default=2560)
    p_up.add_argument("--force", action="store_true")

    p_cut = sub.add_parser("cutout", help="Remove background from subject image")
    p_cut.add_argument("--input", required=True, help="Input image path")
    p_cut.add_argument("--out", default="", help="Optional output RGBA PNG path")
    p_cut.add_argument("--model", default=DEFAULT_CUTOUT_MODEL, help="rembg model name")
    p_cut.add_argument("--no-trim", action="store_true", help="Do not crop transparent margins")
    p_cut.add_argument("--force", action="store_true")

    args = parser.parse_args()
    if args.command == "status":
        print(json.dumps(probe_image_tools(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "upscale":
        res = upscale_image(
            Path(args.input),
            Path(args.out) if args.out else None,
            min_width=args.min_width,
            min_height=args.min_height,
            max_dim=args.max_dim,
            model=args.model,
            force=args.force,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.command == "cutout":
        res = cutout_subject(
            Path(args.input),
            Path(args.out) if args.out else None,
            model=args.model,
            trim_transparent=not args.no_trim,
            force=args.force,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
