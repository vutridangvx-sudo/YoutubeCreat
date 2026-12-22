#!/usr/bin/env python3
r"""
Clean-Room Zero-Browser Rust Render Core Bridge (`rust_render_bridge.py`)

Connects `D:\social-video-pipeline` to the native `rust_render_core` crate (`MIT`):
  1. Zero-Chromium / Zero-Node native broadcast motion-graphics rendering (`< 50 ms`
     cold-start still PNG, multi-core `rayon` streaming straight into FFmpeg stdin
     with `0` temporary disk files, `timescale=30000` `yuv420p` MP4 or VP9-Alpha WebM).
  2. Optical 180-degree Linear-Light Shutter Motion Blur (`shutter_angle_deg=180.0`).
  3. Closed-Loop Perceptual Self-Heal (`self_heal=True`: WCAG 2.1 contrast repair,
     anti-neon `#FF0000` -> broadcast terracotta `#C84B31`, safe-zone overflow scaling).
  4. Parallel Perceptual Broadcast QA Telemetry (`broadcast_score`, `75/20/5` red budget,
     safe-margin border bleed, highlight clipping, temporal flicker, EBU R128 LUFS / dBTP).
  5. Exact 128-bit Rational Zero-Drift Audio Sample Boundary Planner (`< 1 sample` drift
     across 60+ minutes at `30`, `29.97`, `23.976`, `60` fps).
"""

from __future__ import annotations

import argparse
from functools import lru_cache
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Iterator

_DEFAULT_TIMEOUT_SEC = float(os.environ.get("SVP_RUST_TIMEOUT_SEC") or 300.0)


def _drain_stderr_bg(pipe: Any, sink: list[bytes]) -> threading.Thread:
    def _reader() -> None:
        if pipe is None:
            return
        try:
            sink.append(pipe.read())
        except Exception:
            pass

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    return t

ROOT_DIR = Path(__file__).resolve().parent.parent
RUST_CRATE_DIR = ROOT_DIR / "rust_render_core"
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
MAPS_DIR = ROOT_DIR / "assets" / "graphics" / "maps"

RUST_NATIVE_COMPOSITIONS = frozenset(
    {
        "KineticHeadline",
        "MetricCounter",
        "EditorialVersus",
        "QuoteCard",
        "TimelineMilestone",
    }
)

RUST_NATIVE_CHART_MODES = frozenset(
    {
        "bar_chart",
        "line_chart",
        "donut_breakdown",
        "sankey_flow",
    }
)

RUST_NATIVE_OVERLAY_MODES = frozenset(
    {
        "spec_counter",
        "versus_split",
        "floating_column_arc",
        "reticle_stat",
        "vexr_stat",
        "dossier_highlight",
    }
)


def _binary_candidates() -> list[Path]:
    exe_name = "rust_render_core.exe" if os.name == "nt" else "rust_render_core"
    return [
        RUST_CRATE_DIR / "target" / "release" / exe_name,
        RUST_CRATE_DIR / "target" / "debug" / exe_name,
    ]


@lru_cache(maxsize=4)
def _find_rust_binary_cached(env_override: str) -> Path | None:
    if env_override:
        cand = Path(env_override)
        if cand.is_file():
            return cand.resolve()
    for cand in _binary_candidates():
        if cand.is_file():
            return cand.resolve()
    return None


def find_rust_render_binary(*, auto_build: bool = False) -> Path | None:
    """Locates compiled `rust_render_core` binary (optionally building `--release` via `cargo`)."""
    env_override = os.environ.get("STUDIO_RUST_RENDER_BIN", "").strip()
    found = _find_rust_binary_cached(env_override)
    if found is not None:
        return found

    if auto_build and (RUST_CRATE_DIR / "Cargo.toml").is_file():
        cargo = shutil.which("cargo")
        if cargo:
            res = subprocess.run(
                [cargo, "build", "--release"],
                cwd=str(RUST_CRATE_DIR),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=_DEFAULT_TIMEOUT_SEC,
            )
            if res.returncode == 0:
                _find_rust_binary_cached.cache_clear()
                _is_rust_ready_cached.cache_clear()
                return _find_rust_binary_cached(env_override)
    return None


@lru_cache(maxsize=4)
def _is_rust_ready_cached(bin_path_str: str, fonts_dir_str: str) -> tuple[bool, str]:
    bin_path = Path(bin_path_str)
    cmd = [bin_path_str, "check"]
    if fonts_dir_str and Path(fonts_dir_str).is_dir():
        cmd.extend(["--fonts-dir", fonts_dir_str])
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30.0,
    )
    if res.returncode != 0:
        return False, f"rust_render_core check failed (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
    try:
        info = json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        return False, f"Invalid JSON from rust_render_core check: {exc}"
    if not info.get("ready"):
        return False, f"rust_render_core loaded 0 font faces from {fonts_dir_str}"
    return True, f"READY ({bin_path.name} v{info.get('version', '0.1.0')}, {info.get('loaded_font_faces', 0)} fonts)"


def is_rust_render_ready(*, auto_build: bool = False) -> tuple[bool, str]:
    """Checks whether `rust_render_core` binary and local studio fonts are ready (LRU-cached)."""
    bin_path = find_rust_render_binary(auto_build=auto_build)
    if bin_path is None:
        return False, f"Missing compiled rust_render_core binary under {RUST_CRATE_DIR / 'target'}"
    return _is_rust_ready_cached(str(bin_path), str(FONTS_DIR) if FONTS_DIR.is_dir() else "")


def render_rust_composition(
    composition: str,
    props: dict[str, Any],
    duration: float,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    out_path: Path,
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 3,
    transparent: bool = False,
    self_heal: bool = True,
    force_cpu: bool = False,
) -> dict[str, Any]:
    """Renders a broadcast composition via `rust_render_core` directly to MP4 or VP9-Alpha WebM."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    comp = (composition or "").strip()
    if comp not in RUST_NATIVE_COMPOSITIONS:
        raise ValueError(
            f"[rust_render_bridge] Composition '{comp}' is not in RUST_NATIVE_COMPOSITIONS: "
            f"{sorted(RUST_NATIVE_COMPOSITIONS)}"
        )

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    clean_props = {k: v for k, v in (props or {}).items() if k != "_meta"}

    cmd = [
        str(bin_path),
        "render",
        "--composition",
        comp,
        "--props",
        json.dumps(clean_props, ensure_ascii=False),
        "--duration",
        f"{max(0.5, float(duration)):.3f}",
        "--width",
        str(int(width)),
        "--height",
        str(int(height)),
        "--fps",
        str(max(1, int(fps))),
        "--out",
        str(out_p),
        "--shutter-angle",
        f"{max(0.0, float(shutter_angle_deg)):.1f}",
        "--shutter-samples",
        str(max(1, int(shutter_samples))),
    ]
    if transparent:
        cmd.append("--transparent")
    if not self_heal:
        cmd.append("--no-self-heal")
    if force_cpu:
        cmd.append("--force-cpu")
    if FONTS_DIR.is_dir():
        cmd.extend(["--fonts-dir", str(FONTS_DIR)])

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=_DEFAULT_TIMEOUT_SEC,
    )
    if res.returncode != 0 or not out_p.is_file() or out_p.stat().st_size <= 512:
        raise RuntimeError(
            f"[rust_render_bridge] Failed rendering '{comp}' (rc={res.returncode}):\n"
            f"STDOUT: {(res.stdout or '')[-1000:]}\nSTDERR: {(res.stderr or '')[-1000:]}"
        )
    return json.loads(res.stdout)


def render_rust_still(
    composition: str,
    props: dict[str, Any],
    *,
    frame: int = 30,
    duration: float = 3.5,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    out_path: Path,
    shutter_angle_deg: float = 0.0,
    shutter_samples: int = 1,
    transparent: bool = False,
    self_heal: bool = True,
) -> dict[str, Any]:
    """Renders a single still PNG frame in `< 50 ms` via `rust_render_core still`."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    clean_props = {k: v for k, v in (props or {}).items() if k != "_meta"}

    cmd = [
        str(bin_path),
        "still",
        "--composition",
        (composition or "").strip(),
        "--props",
        json.dumps(clean_props, ensure_ascii=False),
        "--frame",
        str(max(0, int(frame))),
        "--duration",
        f"{max(0.5, float(duration)):.3f}",
        "--width",
        str(int(width)),
        "--height",
        str(int(height)),
        "--fps",
        str(max(1, int(fps))),
        "--out",
        str(out_p),
        "--shutter-angle",
        f"{max(0.0, float(shutter_angle_deg)):.1f}",
        "--shutter-samples",
        str(max(1, int(shutter_samples))),
    ]
    if transparent:
        cmd.append("--transparent")
    if not self_heal:
        cmd.append("--no-self-heal")
    if FONTS_DIR.is_dir():
        cmd.extend(["--fonts-dir", str(FONTS_DIR)])

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=_DEFAULT_TIMEOUT_SEC,
    )
    if res.returncode != 0 or not out_p.is_file():
        raise RuntimeError(
            f"[rust_render_bridge] Failed still render (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
        )
    return json.loads(res.stdout)


def run_rust_perceptual_audit(
    video_path: Path,
    audio_path: Path | None = None,
    *,
    max_samples: int = 16,
) -> dict[str, Any] | None:
    """Runs parallel Perceptual Broadcast QA via `rust_render_core audit` (returns None if binary absent)."""
    bin_path = find_rust_render_binary(auto_build=False)
    if bin_path is None or not Path(video_path).is_file():
        return None

    cmd = [
        str(bin_path),
        "audit",
        "--video",
        str(Path(video_path).resolve()),
        "--max-samples",
        str(max(1, int(max_samples))),
    ]
    if audio_path is not None and Path(audio_path).is_file():
        cmd.extend(["--audio", str(Path(audio_path).resolve())])

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=_DEFAULT_TIMEOUT_SEC,
    )
    if res.returncode != 0:
        return None
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return None


def compute_rust_audio_drift_plan(
    segments: list[int | float | dict[str, Any]],
    *,
    sample_rate: int = 48000,
    fps: float = 30.0,
    fps_num: int | None = None,
    fps_den: int | None = None,
) -> dict[str, Any]:
    """Computes exact rational telescoping audio sample boundaries (`< 1 sample` drift over 60+ min)."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    cmd = [
        str(bin_path),
        "audio-drift",
        "--segments",
        json.dumps(segments),
        "--sample-rate",
        str(int(sample_rate)),
        "--fps",
        f"{float(fps):.4f}",
    ]
    if fps_num is not None:
        cmd.extend(["--fps-num", str(int(fps_num))])
    if fps_den is not None:
        cmd.extend(["--fps-den", str(int(fps_den))])

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=_DEFAULT_TIMEOUT_SEC,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"[rust_render_bridge] audio-drift failed (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
        )
    return json.loads(res.stdout)


def render_rust_map_still(
    spec: dict[str, Any],
    out_png: Path,
    *,
    progress: float = 1.0,
    width: int = 1920,
    height: int = 1080,
) -> dict[str, Any]:
    """Renders an international/documentary 2.5D map preview PNG in `< 80 ms` via `rust_render_core map-still`."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_png).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)

    try:
        cmd = [
            str(bin_path),
            "map-still",
            "--spec",
            str(spec_file),
            "--progress",
            f"{max(0.0, min(1.0, float(progress))):.4f}",
            "--width",
            str(int(width)),
            "--height",
            str(int(height)),
            "--out",
            str(out_p),
        ]
        if MAPS_DIR.is_dir():
            cmd.extend(["--maps-dir", str(MAPS_DIR)])
        if FONTS_DIR.is_dir():
            cmd.extend(["--fonts-dir", str(FONTS_DIR)])

        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=_DEFAULT_TIMEOUT_SEC,
        )
        if res.returncode != 0 or not out_p.is_file():
            raise RuntimeError(
                f"[rust_render_bridge] map-still failed (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
            )
        return json.loads(res.stdout)
    finally:
        spec_file.unlink(missing_ok=True)


def render_rust_map_mp4(
    spec: dict[str, Any],
    out_mp4: Path,
    *,
    duration_sec: float = 5.0,
    fps: int = 30,
    width: int = 1920,
    height: int = 1080,
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> dict[str, Any]:
    """Renders an international/documentary 2.5D animated map straight to H.264 MP4 (`timescale=30000`)."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_mp4).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)

    try:
        cmd = [
            str(bin_path),
            "map-render",
            "--spec",
            str(spec_file),
            "--duration",
            f"{max(0.5, float(duration_sec)):.3f}",
            "--fps",
            str(max(1, int(fps))),
            "--width",
            str(int(width)),
            "--height",
            str(int(height)),
            "--shutter-angle",
            f"{max(0.0, float(shutter_angle_deg)):.1f}",
            "--shutter-samples",
            str(max(1, int(shutter_samples))),
            "--out",
            str(out_p),
        ]
        if MAPS_DIR.is_dir():
            cmd.extend(["--maps-dir", str(MAPS_DIR)])
        if FONTS_DIR.is_dir():
            cmd.extend(["--fonts-dir", str(FONTS_DIR)])

        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=_DEFAULT_TIMEOUT_SEC,
        )
        if res.returncode != 0 or not out_p.is_file():
            raise RuntimeError(
                f"[rust_render_bridge] map-render failed (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
            )
        return json.loads(res.stdout)
    finally:
        spec_file.unlink(missing_ok=True)


def iter_rust_map_zoom_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    *,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> Iterator[bytes]:
    """Streams raw RGBA8 map frames directly from `rust_render_core map-raw` stdout pipe."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    cw = int(canvas_size[0]) & ~1
    ch = int(canvas_size[1]) & ~1
    frame_bytes = cw * ch * 4

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)

    cmd = [
        str(bin_path),
        "map-raw",
        "--spec",
        str(spec_file),
        "--duration",
        f"{max(0.5, float(duration_sec)):.3f}",
        "--fps",
        str(max(1, int(fps))),
        "--width",
        str(cw),
        "--height",
        str(ch),
        "--shutter-angle",
        f"{max(0.0, float(shutter_angle_deg)):.1f}",
        "--shutter-samples",
        str(max(1, int(shutter_samples))),
    ]
    if MAPS_DIR.is_dir():
        cmd.extend(["--maps-dir", str(MAPS_DIR)])
    if FONTS_DIR.is_dir():
        cmd.extend(["--fonts-dir", str(FONTS_DIR)])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    err_sink: list[bytes] = []
    err_thr = _drain_stderr_bg(proc.stderr, err_sink)
    try:
        while True:
            buf = bytearray(frame_bytes)
            view = memoryview(buf)
            read_total = 0
            while read_total < frame_bytes:
                chunk = proc.stdout.read(frame_bytes - read_total)
                if not chunk:
                    break
                view[read_total : read_total + len(chunk)] = chunk
                read_total += len(chunk)
            if read_total == frame_bytes:
                yield bytes(buf)
            else:
                break
        rc = proc.wait(timeout=_DEFAULT_TIMEOUT_SEC)
        err_thr.join(timeout=2.0)
        if rc != 0:
            err = b"".join(err_sink).decode("utf-8", errors="replace")
            raise RuntimeError(f"[rust_render_bridge] map-raw failed (rc={rc}): {err.strip()}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
        spec_file.unlink(missing_ok=True)


def render_rust_depth_parallax_mp4(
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
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 3,
) -> dict[str, Any]:
    """Renders a subpixel-bilinear 2.5D depth-parallax MP4 with 180° Linear-Light Motion Blur."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    img_p = Path(image_path).resolve()
    out_p = Path(out_mp4).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        str(bin_path),
        "parallax",
        "--image",
        str(img_p),
        "--out",
        str(out_p),
        "--duration",
        f"{max(0.2, float(duration_sec)):.3f}",
        "--fps",
        str(max(1, int(fps))),
        "--width",
        str(int(canvas_size[0])),
        "--height",
        str(int(canvas_size[1])),
        "--move",
        str(camera_move or "push_in"),
        "--strength",
        f"{float(parallax_strength):.4f}",
        "--zoom",
        f"{float(zoom_amount):.4f}",
        "--shutter-angle",
        f"{max(0.0, float(shutter_angle_deg)):.1f}",
        "--shutter-samples",
        str(max(1, int(shutter_samples))),
    ]
    if depth_map_path is not None and Path(depth_map_path).is_file():
        cmd.extend(["--depth-map", str(Path(depth_map_path).resolve())])
    if not add_grain:
        cmd.append("--no-grain")

    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=_DEFAULT_TIMEOUT_SEC,
    )
    if res.returncode != 0 or not out_p.is_file():
        raise RuntimeError(
            f"[rust_render_bridge] parallax failed (rc={res.returncode}): {(res.stderr or res.stdout).strip()}"
        )
    return json.loads(res.stdout)


def _stream_raw_spec_subcmd(
    subcmd: str,
    spec: dict[str, Any],
    duration_sec: float,
    *,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> Iterator[bytes]:
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    cw = int(canvas_size[0]) & ~1
    ch = int(canvas_size[1]) & ~1
    frame_bytes = cw * ch * 4

    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)

    cmd = [
        str(bin_path),
        subcmd,
        "--spec",
        str(spec_file),
        "--duration",
        f"{max(0.4, float(duration_sec)):.3f}",
        "--fps",
        str(max(1, int(fps))),
        "--width",
        str(cw),
        "--height",
        str(ch),
        "--shutter-angle",
        f"{max(0.0, float(shutter_angle_deg)):.1f}",
        "--shutter-samples",
        str(max(1, int(shutter_samples))),
    ]
    if FONTS_DIR.is_dir():
        cmd.extend(["--fonts-dir", str(FONTS_DIR)])

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdout is not None
    err_sink: list[bytes] = []
    err_thr = _drain_stderr_bg(proc.stderr, err_sink)
    try:
        while True:
            buf = bytearray(frame_bytes)
            view = memoryview(buf)
            read_total = 0
            while read_total < frame_bytes:
                chunk = proc.stdout.read(frame_bytes - read_total)
                if not chunk:
                    break
                view[read_total : read_total + len(chunk)] = chunk
                read_total += len(chunk)
            if read_total == frame_bytes:
                yield bytes(buf)
            else:
                break
        rc = proc.wait(timeout=_DEFAULT_TIMEOUT_SEC)
        err_thr.join(timeout=2.0)
        if rc != 0:
            err = b"".join(err_sink).decode("utf-8", errors="replace")
            raise RuntimeError(f"[rust_render_bridge] {subcmd} failed (rc={rc}): {err.strip()}")
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if proc.stdout is not None:
            proc.stdout.close()
        if proc.stderr is not None:
            proc.stderr.close()
        spec_file.unlink(missing_ok=True)


def iter_rust_chart_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    *,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> Iterator[bytes]:
    """Streams Strict Chart Grammar (`bar_chart`, `line_chart`, `donut_breakdown`, `sankey_flow`) raw RGBA8 frames."""
    yield from _stream_raw_spec_subcmd(
        "chart-raw",
        spec,
        duration_sec,
        fps=fps,
        canvas_size=canvas_size,
        shutter_angle_deg=shutter_angle_deg,
        shutter_samples=shutter_samples,
    )


def render_rust_chart_media(
    spec: dict[str, Any],
    out_media: Path,
    *,
    duration_sec: float = 4.0,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> dict[str, Any]:
    """Renders Strict Chart Grammar directly to H.264 MP4 (`timescale=30000`) or VP9-Alpha WebM."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_media).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)
    try:
        cmd = [
            str(bin_path),
            "chart-render",
            "--spec",
            str(spec_file),
            "--duration",
            f"{max(0.5, float(duration_sec)):.3f}",
            "--fps",
            str(max(1, int(fps))),
            "--width",
            str(int(canvas_size[0])),
            "--height",
            str(int(canvas_size[1])),
            "--shutter-angle",
            f"{max(0.0, float(shutter_angle_deg)):.1f}",
            "--shutter-samples",
            str(max(1, int(shutter_samples))),
            "--out",
            str(out_p),
        ]
        if FONTS_DIR.is_dir():
            cmd.extend(["--fonts-dir", str(FONTS_DIR)])
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=_DEFAULT_TIMEOUT_SEC)
        if res.returncode != 0 or not out_p.is_file():
            raise RuntimeError(f"[rust_render_bridge] chart-render failed: {(res.stderr or res.stdout).strip()}")
        return json.loads(res.stdout)
    finally:
        spec_file.unlink(missing_ok=True)


def render_rust_chart_still(
    spec: dict[str, Any],
    out_png: Path,
    *,
    progress: float = 1.0,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> dict[str, Any]:
    """Renders Strict Chart Grammar single still PNG in `< 50 ms`."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_png).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)
    try:
        cmd = [
            str(bin_path),
            "chart-still",
            "--spec",
            str(spec_file),
            "--progress",
            f"{max(0.0, min(1.0, float(progress))):.4f}",
            "--width",
            str(int(canvas_size[0])),
            "--height",
            str(int(canvas_size[1])),
            "--out",
            str(out_p),
        ]
        if FONTS_DIR.is_dir():
            cmd.extend(["--fonts-dir", str(FONTS_DIR)])
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=_DEFAULT_TIMEOUT_SEC)
        if res.returncode != 0 or not out_p.is_file():
            raise RuntimeError(f"[rust_render_bridge] chart-still failed: {(res.stderr or res.stdout).strip()}")
        return json.loads(res.stdout)
    finally:
        spec_file.unlink(missing_ok=True)


def iter_rust_overlay_rgba(
    spec: dict[str, Any],
    duration_sec: float,
    *,
    fps: int = 30,
    canvas_size: tuple[int, int] = (1920, 1080),
    shutter_angle_deg: float = 180.0,
    shutter_samples: int = 2,
) -> Iterator[bytes]:
    """Streams broadcast RGBA tactical/editorial overlay frames directly from `rust_render_core overlay-raw`."""
    yield from _stream_raw_spec_subcmd(
        "overlay-raw",
        spec,
        duration_sec,
        fps=fps,
        canvas_size=canvas_size,
        shutter_angle_deg=shutter_angle_deg,
        shutter_samples=shutter_samples,
    )


def render_rust_overlay_still(
    spec: dict[str, Any],
    out_png: Path,
    *,
    timestamp_sec: float = 1.5,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> dict[str, Any]:
    """Renders broadcast RGBA tactical/editorial overlay single still PNG in `< 50 ms`."""
    bin_path = find_rust_render_binary(auto_build=True)
    if bin_path is None:
        raise RuntimeError(f"[rust_render_bridge] Binary not available in {RUST_CRATE_DIR}")

    out_p = Path(out_png).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(spec or {}, tf, ensure_ascii=False)
        spec_file = Path(tf.name)
    try:
        cmd = [
            str(bin_path),
            "overlay-still",
            "--spec",
            str(spec_file),
            "--timestamp",
            f"{max(0.0, float(timestamp_sec)):.3f}",
            "--width",
            str(int(canvas_size[0])),
            "--height",
            str(int(canvas_size[1])),
            "--out",
            str(out_p),
        ]
        if FONTS_DIR.is_dir():
            cmd.extend(["--fonts-dir", str(FONTS_DIR)])
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=_DEFAULT_TIMEOUT_SEC)
        if res.returncode != 0 or not out_p.is_file():
            raise RuntimeError(f"[rust_render_bridge] overlay-still failed: {(res.stderr or res.stdout).strip()}")
        return json.loads(res.stdout)
    finally:
        spec_file.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean-Room Rust Render Core Bridge CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="Verify rust_render_core binary and local font database")

    p_ren = sub.add_parser("render", help="Render broadcast composition to MP4 or VP9-Alpha WebM")
    p_ren.add_argument("--composition", required=True)
    p_ren.add_argument("--props", default="{}")
    p_ren.add_argument("--duration", type=float, default=3.5)
    p_ren.add_argument("--width", type=int, default=1080)
    p_ren.add_argument("--height", type=int, default=1920)
    p_ren.add_argument("--fps", type=int, default=30)
    p_ren.add_argument("--shutter-angle", type=float, default=180.0)
    p_ren.add_argument("--shutter-samples", type=int, default=3)
    p_ren.add_argument("--transparent", action="store_true")
    p_ren.add_argument("--no-self-heal", action="store_true")
    p_ren.add_argument("--out", required=True)

    p_st = sub.add_parser("still", help="Render single frame PNG still")
    p_st.add_argument("--composition", required=True)
    p_st.add_argument("--props", default="{}")
    p_st.add_argument("--frame", type=int, default=30)
    p_st.add_argument("--duration", type=float, default=3.5)
    p_st.add_argument("--width", type=int, default=1080)
    p_st.add_argument("--height", type=int, default=1920)
    p_st.add_argument("--fps", type=int, default=30)
    p_st.add_argument("--transparent", action="store_true")
    p_st.add_argument("--out", required=True)

    p_aud = sub.add_parser("audit", help="Run Perceptual Broadcast QA on MP4/PNG")
    p_aud.add_argument("--video", required=True)
    p_aud.add_argument("--audio", default="")
    p_aud.add_argument("--max-samples", type=int, default=16)

    p_dr = sub.add_parser("audio-drift", help="Compute exact rational zero-drift audio sample plan")
    p_dr.add_argument("--segments", required=True, help="JSON array e.g. '[90, 120, 150]'")
    p_dr.add_argument("--sample-rate", type=int, default=48000)
    p_dr.add_argument("--fps", type=float, default=30.0)

    args = parser.parse_args()
    if args.cmd == "check":
        ok, detail = is_rust_render_ready(auto_build=True)
        print(
            json.dumps(
                {"ready": ok, "detail": detail, "compositions": sorted(RUST_NATIVE_COMPOSITIONS)},
                ensure_ascii=False,
                indent=2,
            )
        )
        if not ok:
            raise SystemExit(1)
    elif args.cmd == "render":
        raw_p = (args.props or "").strip()
        props_dict = (
            json.loads(Path(raw_p).read_text(encoding="utf-8"))
            if raw_p.endswith(".json") and Path(raw_p).is_file()
            else json.loads(raw_p or "{}")
        )
        rep = render_rust_composition(
            args.composition,
            props_dict,
            args.duration,
            width=args.width,
            height=args.height,
            fps=args.fps,
            out_path=Path(args.out),
            shutter_angle_deg=args.shutter_angle,
            shutter_samples=args.shutter_samples,
            transparent=args.transparent,
            self_heal=not args.no_self_heal,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "still":
        raw_p = (args.props or "").strip()
        props_dict = (
            json.loads(Path(raw_p).read_text(encoding="utf-8"))
            if raw_p.endswith(".json") and Path(raw_p).is_file()
            else json.loads(raw_p or "{}")
        )
        rep = render_rust_still(
            args.composition,
            props_dict,
            frame=args.frame,
            duration=args.duration,
            width=args.width,
            height=args.height,
            fps=args.fps,
            out_path=Path(args.out),
            transparent=args.transparent,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "audit":
        rep = run_rust_perceptual_audit(
            Path(args.video),
            Path(args.audio) if args.audio else None,
            max_samples=args.max_samples,
        )
        print(json.dumps(rep or {"ok": False}, ensure_ascii=False, indent=2))
    elif args.cmd == "audio-drift":
        segs = json.loads(args.segments)
        rep = compute_rust_audio_drift_plan(segs, sample_rate=args.sample_rate, fps=args.fps)
        print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
