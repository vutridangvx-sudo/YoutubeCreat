"""Unified VisualClipRenderer seam consolidating all visual clip & graphic
rendering engines behind a single narrow interface (`render_clip`).

Deepening #2 (Ports & Adapters):
- Hides 6 rendering engines (`HyperFrames`, `Remotion / Rust`, `DocGraphicsRenderer`,
  `ArchivalClean`, `Tactical / WebCharts / MapAnimator RGBA`, and `FFmpeg Media`)
  behind `VisualClipRenderer.render_clip(spec, out_path) -> RenderResult`.
- Houses `render_archival_clean_clip` so `video_builder.py` no longer imports
  `doc_builder.py` (permanently breaking the `video_builder <-> doc_builder` cycle).
- Supports adapter injection (`FakeClipAdapter`) for fast, zero-Chrome/zero-FFmpeg
  unit testing of routing and isolation invariants.
"""
from __future__ import annotations

import contextlib
import math
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from PIL import Image, ImageDraw, ImageFont

from hw_accel import get_active_encoder, run_ffmpeg_encoded, use_nvenc, video_encode_args
from incremental_cache import (
    atomic_tmp_media_path,
    canonical_json_hash,
    file_stat_fingerprint,
)

ROOT_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"


# ---------------------------------------------------------------------------
# Spec & Result Value Objects
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class VisualRenderSpec:
    clip_mode: str  # "hyperframes" | "remotion" | "doc_layer" | "synthetic_card" | "still_image" | "video"
    duration: float
    width: int
    height: int
    fps: int = 30
    target_market: str = "vi"
    episode_root: Path | None = None
    seg_dir: Path | None = None
    use_cache: bool = True
    spec: dict[str, Any] = field(default_factory=dict)
    source_path: Path | None = None
    source_start: float = 0.0
    vf: str = ""
    desired_out: float | None = None
    est_out_dur: float = 0.0
    seg_idx: int = 0

    @property
    def effective_duration(self) -> float:
        if self.desired_out is not None and float(self.desired_out) > 0:
            return float(self.desired_out)
        if float(self.duration) > 0:
            return float(self.duration)
        return max(0.1, float(self.est_out_dur))


@dataclass(frozen=True)
class RenderResult:
    output_path: Path
    engine: str
    backend: str
    cache_hit: bool = False
    duration_sec: float = 0.0
    overlay_path: Path | None = None


class GraphicEngineAdapter(Protocol):
    name: str

    def supports(self, spec: VisualRenderSpec) -> bool: ...

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult: ...


# ---------------------------------------------------------------------------
# Shared Helpers (Archival Clean moved here to break video_builder <-> doc_builder)
# ---------------------------------------------------------------------------


def _probe_media_duration(path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip() or 0.0)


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


def make_archival_frame_overlay_png(
    out_png: Path,
    width: int,
    height: int,
    box_rect: tuple[int, int, int, int],
    credit: str,
    headline: str = "",
) -> Path:
    """Render Dark-Mode `#0D1117` outer frame + `#30363D` card border and
    top-left `TƯ LIỆU / NGUỒN:` (>=26px) header badge for `MOD_ARCHIVAL_CLEAN`."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    x0, y0, x1, y1 = box_rect

    draw.rounded_rectangle(
        [x0 - 2, y0 - 2, x1 + 2, y1 + 2],
        radius=12,
        fill=(0, 0, 0, 0),
        outline=(48, 54, 61, 255),
        width=2,
    )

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


def render_archival_clean_clip(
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
    """`MOD_ARCHIVAL_CLEAN`: 84%-area bordered archival frame on `#0D1117` canvas
    with zero stretching, zero blurred sidebars, zero `hflip`."""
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

    ovr_png = (
        cache_dir
        / f"arch_ovr_{canonical_json_hash({'w': width, 'h': height, 'r': [box_x, box_y, box_x + box_w, box_y + box_h], 'c': credit, 'hl': headline}, 14)}.png"
    )
    if not ovr_png.exists():
        make_archival_frame_overlay_png(
            ovr_png,
            width,
            height,
            (box_x, box_y, box_x + box_w, box_y + box_h),
            credit,
            headline,
        )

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
            src_dur = max(0.5, _probe_media_duration(media_path))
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


# ---------------------------------------------------------------------------
# Engine Adapters
# ---------------------------------------------------------------------------


def _assert_hyperframes_html_isolated(hf_html: Any, episode_root: Path | None, label: str) -> None:
    if not hf_html or episode_root is None:
        return
    from hyperframes_renderer import HYPERFRAMES_DIR
    from project_isolation import check_media_path_in_episode

    hf_html_p = Path(str(hf_html)).resolve()
    if not str(hf_html_p).startswith(str(HYPERFRAMES_DIR.resolve())):
        ok_iso, iso_reason = check_media_path_in_episode(
            hf_html_p,
            episode_root,
            allow_shared_assets=True,
        )
        if not ok_iso:
            raise RuntimeError(f"[visual_clip_renderer] BLOCKED cross-project {label}: {iso_reason}")


def _media_input_args(spec: VisualRenderSpec) -> list[str]:
    if spec.clip_mode == "still_image":
        return ["-loop", "1", "-framerate", str(spec.fps), "-i", str(spec.source_path)]
    return ["-ss", f"{max(0.0, spec.source_start - 1.5):.2f}", "-i", str(spec.source_path)]


class HyperFramesAdapter:
    name = "hyperframes"

    def supports(self, spec: VisualRenderSpec) -> bool:
        if spec.clip_mode == "hyperframes":
            return True
        if spec.clip_mode in ("video", "still_image") and isinstance(spec.spec, dict) and spec.spec:
            from hyperframes_renderer import is_hyperframes_overlay_spec

            return bool(is_hyperframes_overlay_spec(spec.spec))
        return False

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        from hyperframes_renderer import render_hyperframes_clip

        k_spec = spec.spec or {}
        cache_dir = (spec.seg_dir or out_path.parent) / "hyperframes_cache"
        hf_mkt = str(k_spec.get("target_market") or spec.target_market or "vi").strip()
        dur = spec.effective_duration

        if spec.clip_mode == "hyperframes":
            hf_tpl = k_spec.get("template")
            hf_html = k_spec.get("composition_path") or k_spec.get("html")
            _assert_hyperframes_html_isolated(hf_html, spec.episode_root, "HyperFrames HTML")
            hf_props = (
                k_spec.get("props")
                if isinstance(k_spec.get("props"), dict)
                else {
                    k: v
                    for k, v in k_spec.items()
                    if k not in ("type", "engine", "template", "composition_path", "html", "target_market", "is_map", "workers", "quality")
                }
            )
            render_hyperframes_clip(
                template=str(hf_tpl).strip() if hf_tpl else None,
                composition_path=hf_html,
                props=hf_props,
                duration=dur,
                width=spec.width,
                height=spec.height,
                fps=spec.fps,
                render_format="mp4",
                target_market=hf_mkt,
                is_map=bool(k_spec.get("is_map", False)),
                out_path=out_path,
                cache_dir=cache_dir,
                use_cache=spec.use_cache,
                workers=k_spec.get("workers"),
                quality=str(k_spec.get("quality") or "looks"),
            )
            return RenderResult(output_path=out_path, engine="hyperframes", backend="playwright", duration_sec=dur)

        # Transparent WebM overlay composited over video or still_image
        hf_tpl = k_spec.get("template") or "editorial_overlay_card"
        hf_html = k_spec.get("composition_path") or k_spec.get("html")
        _assert_hyperframes_html_isolated(hf_html, spec.episode_root, "HyperFrames overlay HTML")
        hf_props = (
            dict(k_spec["props"])
            if isinstance(k_spec.get("props"), dict)
            else {
                k: v
                for k, v in k_spec.items()
                if k not in ("type", "mode", "engine", "template", "composition_path", "html", "target_market", "is_map", "workers", "quality")
            }
        )
        hf_props["transparent"] = True
        ov_webm = render_hyperframes_clip(
            template=str(hf_tpl).strip() if not hf_html else None,
            composition_path=hf_html,
            props=hf_props,
            duration=dur,
            width=spec.width,
            height=spec.height,
            fps=spec.fps,
            render_format="webm",
            target_market=hf_mkt,
            is_map=bool(k_spec.get("is_map", False)),
            cache_dir=cache_dir,
            use_cache=spec.use_cache,
            workers=k_spec.get("workers"),
            quality=str(k_spec.get("quality") or "looks"),
        )
        vf_hf = spec.vf[:-3] + "[vbase];[vbase][1:v]overlay=0:0:shortest=1:format=auto,setsar=1[v]"

        def _build_hf_ov_cmd(force_cpu: bool) -> list[str]:
            return [
                "ffmpeg",
                "-y",
                *_media_input_args(spec),
                "-c:v",
                "libvpx-vp9",
                "-i",
                str(ov_webm),
                "-filter_complex",
                vf_hf,
                "-map",
                "[v]",
                "-an",
                "-r",
                str(spec.fps),
                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=spec.fps),
                "-video_track_timescale",
                str(spec.fps * 1000),
                *(["-t", f"{spec.desired_out:.2f}"] if spec.desired_out is not None else []),
                str(out_path),
            ]

        run_ffmpeg_encoded(_build_hf_ov_cmd, check=True)
        return RenderResult(
            output_path=out_path,
            engine="hyperframes_overlay",
            backend="playwright+ffmpeg",
            duration_sec=dur,
            overlay_path=Path(ov_webm),
        )


class RemotionAdapter:
    name = "remotion"

    def supports(self, spec: VisualRenderSpec) -> bool:
        return spec.clip_mode == "remotion"

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        from remotion_renderer import render_remotion_clip

        k_spec = spec.spec or {}
        comp_id = str(k_spec.get("composition") or k_spec.get("id") or "KineticHeadline").strip()
        comp_props = (
            k_spec.get("props")
            if isinstance(k_spec.get("props"), dict)
            else {k: v for k, v in k_spec.items() if k not in ("type", "composition", "id")}
        )
        cache_dir = (spec.seg_dir or out_path.parent) / "remotion_cache"
        dur = spec.effective_duration
        render_remotion_clip(
            composition=comp_id,
            props=comp_props,
            duration=dur,
            width=spec.width,
            height=spec.height,
            fps=spec.fps,
            out_path=out_path,
            cache_dir=cache_dir,
            use_cache=spec.use_cache,
        )
        return RenderResult(output_path=out_path, engine="remotion", backend="rust_or_node", duration_sec=dur)


class DocLayerAdapter:
    name = "doc_layer"

    def supports(self, spec: VisualRenderSpec) -> bool:
        return spec.clip_mode == "doc_layer"

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        from doc_renderer import DocGraphicsRenderer
        from doc_schema import normalize_scene

        cache_dir = (spec.seg_dir or out_path.parent) / "doc_graphics"
        dur = spec.effective_duration
        norm_sc = normalize_scene(spec.spec, spec.seg_idx, base_dir=spec.episode_root)
        if norm_sc["type"] == "archival_clean":
            sp_a = norm_sc["spec"]
            d_mp4, hit = render_archival_clean_clip(
                media_path=Path(sp_a["file_path"]),
                duration=dur,
                start=float(sp_a.get("start", 0.0)),
                speed=float(sp_a.get("speed", 1.0)),
                width=spec.width,
                height=spec.height,
                fps=spec.fps,
                frame_area_pct=float(sp_a.get("archival_frame_pct", 0.84)),
                crop_margins=sp_a.get("crop_margins") or {},
                credit=str(sp_a.get("credit") or sp_a.get("source") or ""),
                headline=str(sp_a.get("headline") or ""),
                out_mp4=out_path,
                cache_dir=cache_dir,
                use_cache=spec.use_cache,
            )
            if d_mp4 != out_path:
                shutil.copy2(d_mp4, out_path)
            return RenderResult(
                output_path=out_path,
                engine="archival_clean",
                backend="ffmpeg",
                cache_hit=hit,
                duration_sec=dur,
            )

        with DocGraphicsRenderer(cache_dir, use_cache=spec.use_cache) as d_ren:
            d_mp4, hit = d_ren.render_scene_clip(
                layer_type=norm_sc["type"],
                spec=norm_sc["spec"],
                duration=dur,
                width=spec.width,
                height=spec.height,
                fps=spec.fps,
                out_path=out_path,
            )
        if d_mp4 != out_path:
            shutil.copy2(d_mp4, out_path)
        return RenderResult(
            output_path=out_path,
            engine="doc_renderer",
            backend="playwright",
            cache_hit=hit,
            duration_sec=dur,
        )


class TacticalAndChartAdapter:
    name = "tactical_rgba"

    def supports(self, spec: VisualRenderSpec) -> bool:
        if spec.clip_mode == "synthetic_card":
            return True
        return spec.clip_mode in ("video", "still_image") and isinstance(spec.spec, dict) and bool(spec.spec)

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        from tactical_graphics import iter_kinetic_overlay_rgba

        k_canvas = (spec.width, spec.height)
        k_size_str = f"{spec.width}x{spec.height}"
        seg_dir = spec.seg_dir or out_path.parent
        err_log = seg_dir / f"seg_{spec.seg_idx:03d}_ff.log"
        pipe_dur = float(spec.est_out_dur) if float(spec.est_out_dur) > 0 else spec.effective_duration

        if spec.clip_mode == "synthetic_card":

            def _run_synth(force_cpu: bool) -> int:
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgba",
                    "-s",
                    k_size_str,
                    "-r",
                    str(spec.fps),
                    "-i",
                    "-",
                    "-vf",
                    spec.vf,
                    "-an",
                    "-r",
                    str(spec.fps),
                    *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=spec.fps),
                    "-video_track_timescale",
                    str(spec.fps * 1000),
                    *(["-t", f"{spec.desired_out:.2f}"] if spec.desired_out is not None else []),
                    str(out_path),
                ]
                with open(err_log, "wb") as ef:
                    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=ef)
                    assert proc.stdin is not None
                    for raw_rgba in iter_kinetic_overlay_rgba(spec.spec, pipe_dur, fps=spec.fps, canvas_size=k_canvas):
                        try:
                            proc.stdin.write(raw_rgba)
                        except (BrokenPipeError, OSError):
                            break
                    with contextlib.suppress(OSError):
                        proc.stdin.close()
                    return proc.wait()

            rc = _run_synth(force_cpu=not use_nvenc())
            if rc != 0 and use_nvenc():
                rc = _run_synth(force_cpu=True)
            if rc != 0:
                raise RuntimeError(
                    f"FFmpeg synthetic_card encode failed (seg {spec.seg_idx}, code {rc}): "
                    + err_log.read_text(encoding="utf-8", errors="replace")[-800:]
                )
            err_log.unlink(missing_ok=True)
            return RenderResult(output_path=out_path, engine="synthetic_card", backend="rust_or_pillow", duration_sec=pipe_dur)

        # Overlay kinetic RGBA frames onto video / still_image
        vf_kin = spec.vf[:-3] + "[vbase];[vbase][1:v]overlay=0:0:shortest=1:format=auto,setsar=1[v]"

        def _run_kinetic(force_cpu: bool) -> int:
            cmd = [
                "ffmpeg",
                "-y",
                *_media_input_args(spec),
                "-f",
                "rawvideo",
                "-pix_fmt",
                "rgba",
                "-s",
                k_size_str,
                "-r",
                str(spec.fps),
                "-i",
                "-",
                "-filter_complex",
                vf_kin,
                "-map",
                "[v]",
                "-an",
                "-r",
                str(spec.fps),
                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=spec.fps),
                "-video_track_timescale",
                str(spec.fps * 1000),
                *(["-t", f"{spec.desired_out:.2f}"] if spec.desired_out is not None else []),
                str(out_path),
            ]
            with open(err_log, "wb") as ef:
                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=ef)
                assert proc.stdin is not None
                for raw_rgba in iter_kinetic_overlay_rgba(spec.spec, pipe_dur, fps=spec.fps, canvas_size=k_canvas):
                    try:
                        proc.stdin.write(raw_rgba)
                    except (BrokenPipeError, OSError):
                        break
                with contextlib.suppress(OSError):
                    proc.stdin.close()
                return proc.wait()

        rc = _run_kinetic(force_cpu=not use_nvenc())
        if rc != 0 and use_nvenc():
            rc = _run_kinetic(force_cpu=True)
        if rc != 0:
            raise RuntimeError(
                f"FFmpeg kinetic_overlay encode failed (seg {spec.seg_idx}, code {rc}): "
                + err_log.read_text(encoding="utf-8", errors="replace")[-800:]
            )
        err_log.unlink(missing_ok=True)
        return RenderResult(output_path=out_path, engine="tactical_overlay", backend="rust_or_pillow+ffmpeg", duration_sec=pipe_dur)


class FFmpegMediaAdapter:
    name = "ffmpeg_media"

    def supports(self, spec: VisualRenderSpec) -> bool:
        return spec.clip_mode in ("video", "still_image")

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        def _build_seg_cmd(force_cpu: bool) -> list[str]:
            return [
                "ffmpeg",
                "-y",
                *_media_input_args(spec),
                "-filter_complex",
                spec.vf,
                "-map",
                "[v]",
                "-an",
                "-r",
                str(spec.fps),
                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=spec.fps),
                "-video_track_timescale",
                str(spec.fps * 1000),
                *(["-t", f"{spec.desired_out:.2f}"] if spec.desired_out is not None else []),
                str(out_path),
            ]

        run_ffmpeg_encoded(_build_seg_cmd, check=True)
        return RenderResult(output_path=out_path, engine="ffmpeg_media", backend="ffmpeg", duration_sec=spec.effective_duration)


class FakeClipAdapter:
    """Deterministic in-memory/file stub adapter for unit testing VisualClipRenderer."""

    name = "fake_clip"

    def __init__(self, *, supported_modes: set[str] | None = None) -> None:
        self.supported_modes = supported_modes
        self.calls: list[tuple[VisualRenderSpec, Path]] = []

    def supports(self, spec: VisualRenderSpec) -> bool:
        if self.supported_modes is None:
            return True
        return spec.clip_mode in self.supported_modes

    def render(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        self.calls.append((spec, out_path))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"FAKE_MP4_" + spec.clip_mode.encode("ascii", errors="ignore"))
        return RenderResult(output_path=out_path, engine="fake", backend="stub", duration_sec=spec.effective_duration)


# ---------------------------------------------------------------------------
# VisualClipRenderer Facade
# ---------------------------------------------------------------------------


class VisualClipRenderer:
    """Single entry point dispatching any visual clip job to the right engine adapter."""

    def __init__(self, adapters: list[GraphicEngineAdapter] | None = None) -> None:
        self.adapters: list[GraphicEngineAdapter] = (
            list(adapters)
            if adapters is not None
            else [
                HyperFramesAdapter(),
                RemotionAdapter(),
                DocLayerAdapter(),
                TacticalAndChartAdapter(),
                FFmpegMediaAdapter(),
            ]
        )

    def select_adapter(self, spec: VisualRenderSpec) -> GraphicEngineAdapter:
        for adapter in self.adapters:
            if adapter.supports(spec):
                return adapter
        raise ValueError(f"No VisualClipRenderer adapter supports clip_mode={spec.clip_mode!r}")

    def render_clip(self, spec: VisualRenderSpec, out_path: Path) -> RenderResult:
        adapter = self.select_adapter(spec)
        return adapter.render(spec, out_path)

    @staticmethod
    def probe_backends() -> dict[str, Any]:
        """Unified read-only status snapshot across native Rust, NVENC, and browser engines."""
        from rust_render_bridge import is_rust_render_ready

        rust_ok, rust_detail = is_rust_render_ready(auto_build=False)
        return {
            "rust_ready": bool(rust_ok),
            "rust_detail": str(rust_detail),
            "active_encoder": get_active_encoder(),
            "nvenc_enabled": bool(use_nvenc()),
        }
