#!/usr/bin/env python3
"""
Remotion Motion Graphics Bridge (`remotion_renderer.py`)

Invokes the local `remotion/` workspace (`npx remotion render` / `studio`) to
render React/TypeScript motion-graphics compositions (`KineticHeadline`,
`MetricCounter`, `QuoteCard`, `TimelineMilestone`) offline with local
`BeVietnamPro` fonts, SHA-256 caching, and FFmpeg timescale normalization
(`30000`, `30fps`, `yuv420p`, `-an`) for seamless `concat -c:v copy` in
`video_builder.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from hw_accel import run_ffmpeg_encoded, video_encode_args

ROOT_DIR = Path(__file__).resolve().parent.parent
REMOTION_DIR = ROOT_DIR / "remotion"
REMOTION_VERSION = "remotion_bridge_v4_broadcast"

AVAILABLE_COMPOSITIONS = frozenset(
    {
        "KineticHeadline",
        "MetricCounter",
        "EditorialVersus",
        "QuoteCard",
        "TimelineMilestone",
    }
)


def _find_npx() -> str | None:
    return shutil.which("npx") or shutil.which("npx.cmd")


def is_remotion_ready() -> tuple[bool, str]:
    """Checks whether Node/npx, `remotion/` project, and `node_modules` are ready."""
    if not REMOTION_DIR.exists():
        return False, f"Missing remotion directory: {REMOTION_DIR}"
    if not (REMOTION_DIR / "package.json").exists():
        return False, f"Missing {REMOTION_DIR / 'package.json'}"
    if not (REMOTION_DIR / "node_modules" / "remotion").exists():
        return False, f"Missing Remotion dependencies in {REMOTION_DIR / 'node_modules'} (run `npm install` inside remotion/)"
    npx = _find_npx()
    if not npx:
        return False, "`npx` not found in PATH"
    return True, f"READY ({REMOTION_DIR})"


def compute_remotion_hash(
    composition: str,
    props: dict[str, Any],
    duration: float,
    width: int,
    height: int,
    fps: int = 30,
) -> str:
    payload = {
        "v": REMOTION_VERSION,
        "composition": str(composition),
        "props": props,
        "duration": round(float(duration), 3),
        "width": int(width),
        "height": int(height),
        "fps": int(fps),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def _probe_mp4(mp4_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(mp4_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return {"ok": False, "duration": 0.0, "width": 0, "height": 0}
    try:
        data = json.loads(res.stdout)
        streams = data.get("streams", [])
        vs = next((s for s in streams if s.get("codec_type") == "video"), {})
        dur = float(data.get("format", {}).get("duration") or vs.get("duration") or 0.0)
        return {
            "ok": dur > 0.05 and int(vs.get("width") or 0) > 0,
            "duration": dur,
            "width": int(vs.get("width") or 0),
            "height": int(vs.get("height") or 0),
        }
    except Exception:
        return {"ok": False, "duration": 0.0, "width": 0, "height": 0}


def render_remotion_clip(
    composition: str,
    props: dict[str, Any],
    duration: float,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    out_path: Path | None = None,
    cache_dir: Path | None = None,
    use_cache: bool = True,
) -> Path:
    """
    Renders a Remotion composition to an H.264 `yuv420p` MP4 normalized to
    `fps` & `video_track_timescale=30000` (no audio stream) compatible with
    `video_builder.py` concat stream-copy.
    """
    ready, reason = is_remotion_ready()
    if not ready:
        raise RuntimeError(f"[remotion_renderer] {reason}")

    comp = (composition or "").strip()
    if not comp:
        raise ValueError("Remotion composition name is required")

    dur_sec = max(0.5, float(duration))
    fps_val = max(1, int(fps))
    w_val = int(width)
    h_val = int(height)
    duration_in_frames = max(15, int(round(dur_sec * fps_val)))

    clean_props = {k: v for k, v in (props or {}).items() if k != "_meta"}
    scene_hash = compute_remotion_hash(comp, clean_props, dur_sec, w_val, h_val, fps_val)

    target_cache_dir = Path(cache_dir) if cache_dir else (REMOTION_DIR / "out" / "_cache")
    target_cache_dir.mkdir(parents=True, exist_ok=True)
    cached_mp4 = target_cache_dir / f"remotion_{comp}_{scene_hash}.mp4"

    if use_cache and cached_mp4.exists() and cached_mp4.stat().st_size > 1024:
        probe = _probe_mp4(cached_mp4)
        if probe["ok"] and probe["width"] == w_val and probe["height"] == h_val:
            if out_path is not None:
                out_p = Path(out_path).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                if out_p != cached_mp4.resolve():
                    shutil.copy2(cached_mp4, out_p)
                return out_p
            return cached_mp4.resolve()

    npx = _find_npx()
    assert npx is not None

    payload = {
        **clean_props,
        "_meta": {
            "width": w_val,
            "height": h_val,
            "fps": fps_val,
            "durationInFrames": duration_in_frames,
        },
    }

    with tempfile.TemporaryDirectory(prefix="remotion_render_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        props_file = tmp_dir / "props.json"
        raw_mp4 = tmp_dir / "raw_remotion.mp4"
        norm_mp4 = tmp_dir / "norm_remotion.mp4"
        props_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        cmd = [
            npx,
            "remotion",
            "render",
            "src/index.ts",
            comp,
            str(raw_mp4),
            f"--props={props_file}",
            "--codec=h264",
            "--pixel-format=yuv420p",
            "--log=error",
        ]
        res = subprocess.run(
            cmd,
            cwd=str(REMOTION_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res.returncode != 0 or not raw_mp4.exists() or raw_mp4.stat().st_size <= 1024:
            raise RuntimeError(
                f"[remotion_renderer] Failed rendering '{comp}' (rc={res.returncode}):\n"
                f"STDOUT: {(res.stdout or '')[-1200:]}\nSTDERR: {(res.stderr or '')[-1200:]}"
            )

        # Normalize to exact 30fps, timescale=30000, yuv420p (limited range), setsar=1, matching video_builder segments
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(raw_mp4),
                "-vf",
                "setsar=1,scale=in_range=full:out_range=tv,format=yuv420p",
                "-color_range",
                "tv",
                "-an",
                "-r",
                str(fps_val),
                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=fps_val),
                "-video_track_timescale",
                "30000",
                "-t",
                f"{dur_sec:.3f}",
                str(norm_mp4),
            ],
            check=True,
        )

        probe = _probe_mp4(norm_mp4)
        if not probe["ok"]:
            raise RuntimeError(f"[remotion_renderer] Normalized MP4 failed ffprobe validation: {norm_mp4}")

        tmp_cache = cached_mp4.with_name(f".{cached_mp4.name}.tmp.{os.getpid()}")
        shutil.copy2(norm_mp4, tmp_cache)
        os.replace(tmp_cache, cached_mp4)

    if out_path is not None:
        out_p = Path(out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if out_p != cached_mp4.resolve():
            shutil.copy2(cached_mp4, out_p)
        return out_p
    return cached_mp4.resolve()


def main() -> None:
    parser = argparse.ArgumentParser(description="Remotion Motion Graphics Renderer & Studio CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="Check if Remotion workspace and Node dependencies are ready")

    p_studio = sub.add_parser("studio", help="Launch interactive Remotion Studio in browser")
    p_studio.add_argument("--port", type=int, default=3000)

    p_render = sub.add_parser("render", help="Render a Remotion composition to MP4")
    p_render.add_argument("--composition", required=True, help="Composition ID (e.g. KineticHeadline, MetricCounter, QuoteCard, TimelineMilestone)")
    p_render.add_argument("--props", default="{}", help="JSON string or path to props JSON file")
    p_render.add_argument("--duration", type=float, default=3.5, help="Duration in seconds")
    p_render.add_argument("--width", type=int, default=1080)
    p_render.add_argument("--height", type=int, default=1920)
    p_render.add_argument("--fps", type=int, default=30)
    p_render.add_argument("--out", required=True, help="Output MP4 path")
    p_render.add_argument("--no-cache", action="store_true")

    args = parser.parse_args()
    if args.cmd == "check":
        ok, msg = is_remotion_ready()
        print(json.dumps({"ready": ok, "detail": msg, "compositions": sorted(AVAILABLE_COMPOSITIONS)}, ensure_ascii=False, indent=2))
        if not ok:
            raise SystemExit(1)
    elif args.cmd == "studio":
        ok, msg = is_remotion_ready()
        if not ok:
            raise SystemExit(msg)
        npx = _find_npx()
        assert npx is not None
        subprocess.run([npx, "remotion", "studio", "src/index.ts", "--port", str(args.port)], cwd=str(REMOTION_DIR), check=True)
    elif args.cmd == "render":
        raw_p = (args.props or "").strip()
        if raw_p.endswith(".json") and Path(raw_p).exists():
            props_dict = json.loads(Path(raw_p).read_text(encoding="utf-8"))
        else:
            props_dict = json.loads(raw_p or "{}")
        out = render_remotion_clip(
            composition=args.composition,
            props=props_dict,
            duration=args.duration,
            width=args.width,
            height=args.height,
            fps=args.fps,
            out_path=Path(args.out),
            use_cache=not args.no_cache,
        )
        probe = _probe_mp4(out)
        print(json.dumps({"output": str(out), "probe": probe}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
