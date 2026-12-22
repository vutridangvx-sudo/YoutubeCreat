#!/usr/bin/env python3
"""
Hardware Acceleration & Parallel FFmpeg Helper (`hw_accel.py`)
Auto-detects and prioritizes GPU video encoders cross-platform:
  1. `h264_nvenc`        — NVIDIA GPU on Windows / Linux (e.g. RTX 5060 8GB, Colab T4/L4/A100)
  2. `h264_videotoolbox` — Apple Silicon / Intel GPU on macOS
  3. `libx264`           — Universal CPU fallback (automatic on missing/failed GPU)

Environment controls:
  - SVP_ENCODER = auto | nvenc | videotoolbox | cpu   (default: auto)
  - SVP_WORKERS = <int>                               (default: 4 on GPU, 2..4 on CPU)
  - SVP_NVENC_PRESET = p1..p7                         (default: p4)
  - SVP_ENCODE_PROFILE = standard | still              (default: standard; set per build
                                                      from the channel archetype)
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
from functools import lru_cache
from pathlib import Path
from typing import Callable


def _encoder_mode() -> str:
    return (os.environ.get("SVP_ENCODER") or "auto").strip().lower()


@lru_cache(maxsize=1)
def _probe_nvenc_runtime() -> bool:
    """Verify h264_nvenc actually initializes and encodes on the current machine."""
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=duration=0.2:size=640x360:rate=30",
        "-frames:v",
        "4",
        "-c:v",
        "h264_nvenc",
        "-preset",
        "p4",
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=10)
        return res.returncode == 0
    except Exception:
        return False


@lru_cache(maxsize=1)
def _probe_videotoolbox_runtime() -> bool:
    """Verify h264_videotoolbox actually initializes on macOS."""
    if sys.platform != "darwin":
        return False
    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc2=duration=0.2:size=640x360:rate=30",
        "-frames:v",
        "4",
        "-c:v",
        "h264_videotoolbox",
        "-pix_fmt",
        "yuv420p",
        "-f",
        "null",
        "-",
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=10)
        return res.returncode == 0
    except Exception:
        return False


def use_nvenc(force_cpu: bool = False) -> bool:
    """Return True when h264_nvenc should be used."""
    if force_cpu:
        return False
    mode = _encoder_mode()
    if mode in {"cpu", "x264", "libx264", "off", "0", "false", "videotoolbox", "vt", "mac"}:
        return False
    if mode in {"nvenc", "gpu", "cuda", "1", "true"}:
        return _probe_nvenc_runtime()
    return _probe_nvenc_runtime()


def use_videotoolbox(force_cpu: bool = False) -> bool:
    """Return True when h264_videotoolbox (macOS) should be used."""
    if force_cpu:
        return False
    mode = _encoder_mode()
    if mode in {"cpu", "x264", "libx264", "off", "0", "false", "nvenc", "cuda"}:
        return False
    if mode in {"videotoolbox", "vt", "mac"}:
        return _probe_videotoolbox_runtime()
    if use_nvenc(force_cpu=force_cpu):
        return False
    return _probe_videotoolbox_runtime()


def use_hardware_accel(force_cpu: bool = False) -> bool:
    """Return True when any GPU hardware encoder (NVENC or VideoToolbox) is active."""
    return use_nvenc(force_cpu=force_cpu) or use_videotoolbox(force_cpu=force_cpu)


def get_active_encoder(force_cpu: bool = False) -> str:
    if use_nvenc(force_cpu=force_cpu):
        return "h264_nvenc"
    if use_videotoolbox(force_cpu=force_cpu):
        return "h264_videotoolbox"
    return "libx264"


def get_parallel_workers(max_cap: int = 6) -> int:
    """Recommended concurrent FFmpeg workers for segment rendering."""
    raw = (os.environ.get("SVP_WORKERS") or "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return min(max_cap, int(raw))
    if use_nvenc():
        # Safe sweet spot for GeForce RTX 40/50 (up to 8 NVENC sessions) & Colab T4/L4
        return min(max_cap, 4)
    if use_videotoolbox():
        return min(max_cap, 3)
    cpu_cnt = os.cpu_count() or 4
    return min(max_cap, max(2, cpu_cnt // 4))


# Encode profiles: `still` is for slow Ken Burns over illustrations / ambient
# backgrounds, where CRF 15-17 with a 1s GOP wastes ~8 Mbps on near-identical frames.
ENCODE_PROFILES: dict[str, dict[str, int]] = {
    "standard": {"crf_offset": 0, "min_gop": 0},
    "still": {"crf_offset": 5, "min_gop": 180},
}
_STILL_ARCHETYPES = {"illustrated_storytelling", "audio_first_ambient"}


def encode_profile_for_archetype(archetype: str | None, override: str | None = None) -> str:
    """Pick the encode profile for a channel: explicit override wins, else by archetype."""
    ov = (override or "").strip().lower()
    if ov in ENCODE_PROFILES:
        return ov
    return "still" if (archetype or "").strip().lower() in _STILL_ARCHETYPES else "standard"


def get_encode_profile() -> str:
    name = (os.environ.get("SVP_ENCODE_PROFILE") or "standard").strip().lower()
    return name if name in ENCODE_PROFILES else "standard"


def set_encode_profile(name: str) -> str:
    """Activate a profile for this process (and FFmpeg helpers it spawns)."""
    name = (name or "standard").strip().lower()
    if name not in ENCODE_PROFILES:
        name = "standard"
    os.environ["SVP_ENCODE_PROFILE"] = name
    return name


def encoder_cache_tag(force_cpu: bool = False) -> str:
    """Encoder identity for cache keys: changes when the encode profile changes."""
    enc = get_active_encoder(force_cpu=force_cpu)
    prof = get_encode_profile()
    return enc if prof == "standard" else f"{enc}@{prof}"


def video_encode_args(
    crf: int = 16,
    cpu_preset: str = "fast",
    pix_fmt: str = "yuv420p",
    *,
    force_cpu: bool = False,
    gop: int | None = None,
    faststart: bool = False,
) -> list[str]:
    """
    Build H.264 encoder CLI arguments matching `crf` quality on NVENC, VideoToolbox, or libx264.
    """
    enc = get_active_encoder(force_cpu=force_cpu)
    prof = ENCODE_PROFILES[get_encode_profile()]
    crf = int(crf) + prof["crf_offset"]
    if prof["min_gop"]:
        gop = max(int(gop or 0), prof["min_gop"])
    args: list[str]
    if enc == "h264_nvenc":
        nv_preset = (os.environ.get("SVP_NVENC_PRESET") or "p4").strip()
        raw_cq = (os.environ.get("SVP_NVENC_CQ") or "").strip()
        if raw_cq.isdigit():
            cq = max(12, min(32, int(raw_cq)))
        else:
            # NVENC CQ scale runs ~2 points higher than x264 CRF for equivalent visual bitrate
            cq = max(14, min(28, int(crf) + 2))
        args = [
            "-c:v",
            "h264_nvenc",
            "-preset",
            nv_preset,
            "-tune",
            "hq",
            "-rc",
            "vbr",
            "-cq",
            str(cq),
            "-b:v",
            "0",
            "-spatial-aq",
            "1",
            "-temporal-aq",
            "1",
            "-pix_fmt",
            pix_fmt,
        ]
    elif enc == "h264_videotoolbox":
        # Map CRF (~15..24) to VideoToolbox q:v (higher = better, 1..100)
        vt_q = max(55, min(88, int(round(102 - int(crf) * 1.6))))
        args = [
            "-c:v",
            "h264_videotoolbox",
            "-q:v",
            str(vt_q),
            "-pix_fmt",
            pix_fmt,
        ]
    else:
        args = [
            "-c:v",
            "libx264",
            "-preset",
            cpu_preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            pix_fmt,
        ]
    if gop is not None and gop > 0:
        args.extend(["-g", str(gop)])
    if faststart:
        args.extend(["-movflags", "+faststart"])
    return args


def run_ffmpeg_encoded(
    cmd_builder: Callable[[bool], list[str]],
    *,
    cwd: Path | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """
    Execute an FFmpeg command built by `cmd_builder(force_cpu)`.
    If GPU accel (NVENC or VideoToolbox) is active and fails, transparently retries once with CPU `libx264`.
    """
    hw_try = use_hardware_accel()
    cmd = cmd_builder(not hw_try)
    res = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True)
    if res.returncode == 0 or not hw_try:
        if check and res.returncode != 0:
            raise subprocess.CalledProcessError(
                res.returncode, cmd, output=res.stdout, stderr=res.stderr
            )
        return res

    # Fallback once to CPU libx264
    cpu_cmd = cmd_builder(True)
    res_cpu = subprocess.run(cpu_cmd, cwd=str(cwd) if cwd else None, capture_output=True)
    if check and res_cpu.returncode != 0:
        raise subprocess.CalledProcessError(
            res_cpu.returncode, cpu_cmd, output=res_cpu.stdout, stderr=res_cpu.stderr
        )
    return res_cpu


def describe_accel() -> dict[str, object]:
    enc = get_active_encoder()
    return {
        "platform": platform.system(),
        "mode": _encoder_mode(),
        "encoder": enc,
        "nvenc_available": _probe_nvenc_runtime(),
        "videotoolbox_available": _probe_videotoolbox_runtime(),
        "workers": get_parallel_workers(),
        "nvenc_preset": (os.environ.get("SVP_NVENC_PRESET") or "p4").strip(),
        "encode_profile": get_encode_profile(),
    }


if __name__ == "__main__":
    import json

    print(json.dumps(describe_accel(), indent=2))
