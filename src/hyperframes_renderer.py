#!/usr/bin/env python3
"""
HyperFrames HTML/CSS/GSAP Motion Graphics Bridge (`hyperframes_renderer.py`)

Invokes the local HyperFrames CLI (Apache-2.0, HTML/CSS/GSAP -> deterministic frame-accurate
Chromium capture -> FFmpeg) to render:
  1. Full-frame MP4 clips (`render_format="mp4"`): normalized to `30fps`, `yuv420p`,
     `video_track_timescale=30000`, `-an` for seamless `concat -c:v copy` in `video_builder.py`.
  2. Transparent VP9 Alpha Overlays (`render_format="webm"`, `ALPHA_MODE=1`): composited
     directly over live moving B-roll in `video_builder.py` (`ffmpeg -c:v libvpx-vp9 -i ...`).

Channel-specific sovereignty policy:
  - Vietnam-market channels (`target_market="vi"` or unspecified): map templates/compositions
    are BLOCKED here and must continue using `map_animator.py` / `doc_renderer.py` (which enforce
    Hoàng Sa & Trường Sa per Decree 14/2022/NĐ-CP).
  - Foreign-market channels (`ja`, `pl`, `en`, `id`, `ko`, etc.): unrestricted for international
    maps, corridors, charts, and 2D/3D explainer motion graphics.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import mimetypes
import os
import re
import shutil
import socketserver
import subprocess
import tempfile
import threading
from functools import partial
from pathlib import Path
from typing import Any

from hw_accel import run_ffmpeg_encoded, video_encode_args

ROOT_DIR = Path(__file__).resolve().parent.parent
HYPERFRAMES_DIR = ROOT_DIR / "hyperframes"
TEMPLATES_DIR = HYPERFRAMES_DIR / "templates"
VENDOR_DIR = HYPERFRAMES_DIR / "vendor"
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
HYPERFRAMES_VERSION = "hyperframes_bridge_v2"
DEFAULT_CLI_VERSION = "0.10.15"

BUILTIN_TEMPLATES = frozenset(
    {
        "editorial_overlay_card",
        "metric_comparison",
        "intl_corridor_map",
        "cosmos_deep_card",
        "living_dossier_card",
        "causal_flow_diagram",
        "editorial_motion_story",
        "evidence_loupe_overlay",
        "sync_playhead_overlay",
        "hatsumei_archival_story",
        "hatsumei_era_card",
        "hatsumei_short_punch",
        "material_cutaway",
    }
)

MAP_ONLY_TEMPLATES = frozenset({"intl_corridor_map"})
_MAP_NAME_RE = re.compile(r"(?:^|[_\-/])(map|corridor|atlas|world|geo|cartography)(?:$|[_\-/.])", re.I)


def _normalize_market(target_market: str | None) -> str:
    raw = str(target_market or "vi").strip().lower()
    if not raw:
        return "vi"
    return raw.split("-")[0].split("_")[0]


def is_map_template_or_composition(
    template: str | None = None,
    composition_path: str | Path | None = None,
    *,
    is_map: bool = False,
) -> bool:
    if is_map:
        return True
    tpl = str(template or "").strip().lower()
    if tpl in MAP_ONLY_TEMPLATES:
        return True
    if tpl and _MAP_NAME_RE.search(tpl):
        return True
    if composition_path:
        p = Path(composition_path)
        if _MAP_NAME_RE.search(p.stem) or _MAP_NAME_RE.search(p.name):
            return True
    return False


def enforce_hyperframes_map_policy(
    *,
    target_market: str | None,
    template: str | None = None,
    composition_path: str | Path | None = None,
    is_map: bool = False,
) -> None:
    """
    Blocks HyperFrames map templates/compositions on Vietnam-market (`vi`) channels so that
    all Vietnamese/East Sea maps route strictly through `map_animator.py` / `doc_renderer.py`
    (with Hoàng Sa & Trường Sa sovereignty markers). Foreign markets (`ja`, `pl`, etc.) pass freely.
    """
    mkt = _normalize_market(target_market)
    if mkt == "vi" and is_map_template_or_composition(template, composition_path, is_map=is_map):
        target_name = str(template or composition_path or "map")
        raise ValueError(
            f"[hyperframes_renderer] BLOCKED map '{target_name}' cho thị trường Việt Nam (`target_market='vi'`). "
            "Bản đồ trên kênh tiếng Việt bắt buộc dùng `map_animator.py` hoặc `doc_renderer.py` "
            "(đảm bảo đầy đủ Quần đảo Hoàng Sa & Trường Sa theo NĐ 14/2022/NĐ-CP). "
            "Các kênh thị trường ngoại (`ja`, `pl`...) được phép dùng tự do."
        )


def is_hyperframes_overlay_spec(spec: dict[str, Any] | None) -> bool:
    """True when a `kinetic_overlay` spec requests HyperFrames transparent alpha overlay rendering."""
    if not isinstance(spec, dict) or not spec:
        return False
    eng = str(spec.get("engine") or "").strip().lower()
    mode = str(spec.get("mode") or spec.get("type") or "").strip().lower()
    return eng == "hyperframes" or mode in ("hyperframes", "hyperframes_overlay")


def _find_node() -> str | None:
    return shutil.which("node") or shutil.which("node.exe")


def _find_npx() -> str | None:
    return shutil.which("npx") or shutil.which("npx.cmd")


def _find_cached_hyperframes_mjs() -> Path | None:
    """Finds an already-downloaded `hyperframes.mjs` in local workspace or npm `_npx` cache."""
    candidates: list[Path] = [
        HYPERFRAMES_DIR / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs",
    ]
    env_bin = os.environ.get("HYPERFRAMES_CLI_BIN", "").strip()
    if env_bin:
        candidates.insert(0, Path(env_bin))

    for c in candidates:
        if c.exists():
            return c

    # Scan npm cache `_npx/*/node_modules/hyperframes/bin/hyperframes.mjs` to skip npx lookup latency
    cache_roots: list[Path] = []
    if os.environ.get("NPM_CONFIG_CACHE"):
        cache_roots.append(Path(os.environ["NPM_CONFIG_CACHE"]))
    home = Path.home()
    cache_roots.extend(
        [
            home / "scoop" / "persist" / "nodejs-lts" / "cache",
            home / "AppData" / "Local" / "npm-cache",
            home / ".npm",
        ]
    )
    found: list[Path] = []
    for root in cache_roots:
        npx_dir = root / "_npx"
        if npx_dir.exists():
            try:
                for p in npx_dir.glob("*/node_modules/hyperframes/bin/hyperframes.mjs"):
                    if p.exists():
                        found.append(p)
            except OSError:
                continue
    if found:
        found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return found[0]
    return None


def resolve_hyperframes_command() -> list[str] | None:
    """Returns the fastest working command prefix to invoke HyperFrames CLI."""
    node = _find_node()
    cached_mjs = _find_cached_hyperframes_mjs()
    if cached_mjs is not None:
        if cached_mjs.suffix.lower() in (".mjs", ".js") and node:
            return [node, str(cached_mjs)]
        if cached_mjs.suffix.lower() in (".cmd", ".exe", ".bat"):
            return [str(cached_mjs)]

    local_bin = HYPERFRAMES_DIR / "node_modules" / ".bin" / ("hyperframes.cmd" if os.name == "nt" else "hyperframes")
    if local_bin.exists():
        return [str(local_bin)]

    npx = _find_npx()
    if npx:
        return [npx, "--yes", f"hyperframes@{DEFAULT_CLI_VERSION}"]
    return None


def _node_major_version() -> int | None:
    node = _find_node()
    if not node:
        return None
    try:
        res = subprocess.run([node, "-v"], capture_output=True, text=True, check=False, timeout=5)
        m = re.match(r"^v?(\d+)", (res.stdout or "").strip())
        return int(m.group(1)) if m else None
    except Exception:
        return None


def is_hyperframes_ready() -> tuple[bool, str]:
    """Checks whether Node (>=22), FFmpeg, templates, and HyperFrames CLI are available."""
    node_major = _node_major_version()
    if node_major is None:
        return False, "`node` not found in PATH"
    if node_major < 22:
        return False, f"HyperFrames requires Node.js >= 22.19 (found v{node_major})"
    if not (shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")):
        return False, "`ffmpeg` not found in PATH"
    cmd = resolve_hyperframes_command()
    if not cmd:
        return False, "Neither cached HyperFrames CLI nor `npx` found"
    if not TEMPLATES_DIR.exists():
        return False, f"Missing HyperFrames templates directory: {TEMPLATES_DIR}"
    return True, f"READY ({' '.join(cmd)})"


def _probe_media(media_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        return {"ok": False, "duration": 0.0, "width": 0, "height": 0, "codec": "", "alpha_mode": ""}
    try:
        data = json.loads(res.stdout)
        streams = data.get("streams", [])
        vs = next((s for s in streams if s.get("codec_type") == "video"), {})
        dur = float(data.get("format", {}).get("duration") or vs.get("duration") or 0.0)
        tags = vs.get("tags") or {}
        alpha_mode = str(tags.get("alpha_mode") or tags.get("ALPHA_MODE") or "").strip()
        return {
            "ok": dur > 0.05 and int(vs.get("width") or 0) > 0,
            "duration": dur,
            "width": int(vs.get("width") or 0),
            "height": int(vs.get("height") or 0),
            "codec": str(vs.get("codec_name") or ""),
            "alpha_mode": alpha_mode,
        }
    except Exception:
        return {"ok": False, "duration": 0.0, "width": 0, "height": 0, "codec": "", "alpha_mode": ""}


def _resolve_template_html_path(template: str | None, composition_path: str | Path | None) -> tuple[Path, str]:
    if composition_path:
        cp = Path(composition_path).resolve()
        if not cp.exists():
            raise FileNotFoundError(f"[hyperframes_renderer] Composition HTML not found: {cp}")
        return cp, cp.stem

    tpl = str(template or "editorial_overlay_card").strip()
    if tpl.endswith(".html"):
        tpl = tpl[:-5]
    candidate = TEMPLATES_DIR / f"{tpl}.html"
    if not candidate.exists():
        raise FileNotFoundError(
            f"[hyperframes_renderer] Unknown template '{tpl}'. Available: {sorted(BUILTIN_TEMPLATES)}"
        )
    return candidate.resolve(), tpl


def compute_hyperframes_hash(
    *,
    template_id: str,
    html_source: str,
    props: dict[str, Any],
    duration: float,
    width: int,
    height: int,
    fps: int,
    render_format: str,
    target_market: str,
) -> str:
    payload = {
        "v": HYPERFRAMES_VERSION,
        "template_id": template_id,
        "html_sha": hashlib.sha256(html_source.encode("utf-8")).hexdigest()[:16],
        "props": props,
        "duration": round(float(duration), 3),
        "width": int(width),
        "height": int(height),
        "fps": int(fps),
        "render_format": render_format,
        "target_market": _normalize_market(target_market),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:24]


def _prepare_html_with_props(
    html_source: str,
    *,
    props: dict[str, Any],
    width: int,
    height: int,
    duration: float,
) -> str:
    resolved_props = dict(props or {})
    img_path_raw = str(resolved_props.get("image_path") or "").strip()
    if img_path_raw and not resolved_props.get("image_data_uri"):
        img_p = Path(img_path_raw)
        if img_p.is_file():
            mime, _ = mimetypes.guess_type(str(img_p))
            mime = mime or "image/jpeg"
            b64 = base64.b64encode(img_p.read_bytes()).decode("ascii")
            resolved_props["image_data_uri"] = f"data:{mime};base64,{b64}"

    safe_json = json.dumps(resolved_props, ensure_ascii=False).replace("</", "<\\/")
    inject_js = f"window.__HF_PROPS__ = {safe_json};"

    rendered = (
        html_source.replace("{{WIDTH}}", str(int(width)))
        .replace("{{HEIGHT}}", str(int(height)))
        .replace("{{DURATION}}", f"{float(duration):.3f}")
    )
    if "/*__HF_PROPS_INJECT__*/" in rendered:
        rendered = rendered.replace("/*__HF_PROPS_INJECT__*/", inject_js, 1)
    elif "<script>" in rendered:
        rendered = rendered.replace("<script>", f"<script>\n      {inject_js}\n", 1)
    return rendered


def _stage_local_fonts(dst_fonts_dir: Path) -> None:
    if not FONTS_DIR.exists():
        return
    dst_fonts_dir.mkdir(parents=True, exist_ok=True)
    for font_file in FONTS_DIR.glob("*.ttf"):
        shutil.copy2(font_file, dst_fonts_dir / font_file.name)


def _stage_local_vendor(dst_vendor_dir: Path) -> None:
    if not VENDOR_DIR.exists():
        return
    dst_vendor_dir.mkdir(parents=True, exist_ok=True)
    for js_file in VENDOR_DIR.glob("*.js"):
        shutil.copy2(js_file, dst_vendor_dir / js_file.name)


def default_sfx_events_for_hyperframes(
    template_id: str | None,
    props: dict[str, Any] | None = None,
    duration: float = 4.0,
) -> list[dict[str, Any]]:
    """
    Returns deterministic sub-second procedural micro-foley cues aligned with a
    HyperFrames template's GSAP timeline. Sleep-safe templates (`cosmos_deep_card`)
    always return `[]`.
    """
    tpl = str(template_id or "editorial_overlay_card").strip().lower()
    if tpl.endswith(".html"):
        tpl = tpl[:-5]
    if tpl == "cosmos_deep_card" or (isinstance(props, dict) and props.get("disable_sfx")):
        return []

    catalog: dict[str, list[dict[str, Any]]] = {
        "evidence_loupe_overlay": [
            {"offset_s": 0.14, "type": "loupe_glass", "gain": 0.44, "pan": -0.2},
            {"offset_s": 0.20, "type": "pencil_ring", "gain": 0.42, "pan": -0.15},
            {"offset_s": 0.56, "type": "marker_swipe", "gain": 0.46, "pan": 0.15},
        ],
        "sync_playhead_overlay": [
            {"offset_s": 0.15, "type": "line_draw", "gain": 0.40, "pan": -0.1},
            {"offset_s": 0.45, "type": "playhead_tick", "gain": 0.36, "pan": 0.0},
            {"offset_s": 0.85, "type": "playhead_tick", "gain": 0.36, "pan": 0.1},
            {"offset_s": 1.25, "type": "pop_metric", "gain": 0.45, "pan": 0.15},
        ],
        "intl_corridor_map": [
            {"offset_s": 0.50, "type": "line_draw", "gain": 0.44, "pan": 0.25},
            {"offset_s": 1.22, "type": "map_ping", "gain": 0.48, "pan": 0.0},
            {"offset_s": 1.65, "type": "ruler_snap", "gain": 0.40, "pan": -0.1},
        ],
        "living_dossier_card": [
            {"offset_s": 0.08, "type": "paper_slide", "gain": 0.42, "pan": -0.15},
            {"offset_s": 0.48, "type": "marker_swipe", "gain": 0.44, "pan": 0.15},
            {"offset_s": 0.88, "type": "stamp_subtle", "gain": 0.52, "pan": 0.1},
        ],
        "editorial_overlay_card": [
            {"offset_s": 0.10, "type": "soft_whoosh", "gain": 0.38, "pan": -0.15},
            {"offset_s": 0.32, "type": "pop_metric", "gain": 0.42, "pan": 0.1},
        ],
        "metric_comparison": [
            {"offset_s": 0.10, "type": "soft_whoosh", "gain": 0.38, "pan": 0.0},
            {"offset_s": 0.34, "type": "counter_tick", "gain": 0.42, "pan": 0.0},
        ],
        "causal_flow_diagram": [
            {"offset_s": 0.24, "type": "paper_slide", "gain": 0.38, "pan": -0.2},
            {"offset_s": 0.76, "type": "line_draw", "gain": 0.38, "pan": 0.0},
            {"offset_s": 1.28, "type": "pop_metric", "gain": 0.42, "pan": 0.2},
        ],
        "editorial_motion_story": [
            {"offset_s": 0.35, "type": "line_draw", "gain": 0.42, "pan": -0.1},
            {"offset_s": 1.15, "type": "pencil_ring", "gain": 0.40, "pan": 0.15},
        ],
    }
    raw = catalog.get(tpl, [])
    cutoff = max(0.2, float(duration) - 0.08)
    return [dict(ev) for ev in raw if float(ev["offset_s"]) < cutoff]


def render_hyperframes_clip(
    *,
    template: str | None = None,
    composition_path: str | Path | None = None,
    props: dict[str, Any] | None = None,
    duration: float = 4.0,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    render_format: str = "mp4",
    target_market: str = "vi",
    is_map: bool = False,
    out_path: Path | None = None,
    cache_dir: Path | None = None,
    use_cache: bool = True,
    workers: int | None = None,
    quality: str = "looks",
) -> Path:
    """
    Renders a HyperFrames HTML/CSS/GSAP template or custom HTML composition into:
      - `render_format="mp4"`: H.264 `yuv420p` normalized to `fps` & `video_track_timescale=30000`
        (no audio) compatible with `video_builder.py` concat stream-copy.
      - `render_format="webm"`: VP9 transparent alpha video (`ALPHA_MODE=1`) for compositing
        over live moving B-roll in `video_builder.py`.
    """
    fmt = str(render_format or "mp4").strip().lower()
    if fmt not in ("mp4", "webm"):
        raise ValueError(f"[hyperframes_renderer] Unsupported render_format='{fmt}' (expected 'mp4' or 'webm')")

    enforce_hyperframes_map_policy(
        target_market=target_market,
        template=template,
        composition_path=composition_path,
        is_map=is_map,
    )

    ready, reason = is_hyperframes_ready()
    if not ready:
        raise RuntimeError(f"[hyperframes_renderer] {reason}")

    src_html_path, tpl_id = _resolve_template_html_path(template, composition_path)
    html_source = src_html_path.read_text(encoding="utf-8")

    dur_sec = max(0.5, float(duration))
    fps_val = max(1, int(fps))
    w_val = int(width)
    h_val = int(height)

    clean_props = dict(props or {})
    if fmt == "webm":
        clean_props.setdefault("transparent", True)
    else:
        clean_props.setdefault("transparent", False)

    scene_hash = compute_hyperframes_hash(
        template_id=tpl_id,
        html_source=html_source,
        props=clean_props,
        duration=dur_sec,
        width=w_val,
        height=h_val,
        fps=fps_val,
        render_format=fmt,
        target_market=target_market,
    )

    target_cache_dir = Path(cache_dir) if cache_dir else (HYPERFRAMES_DIR / "out" / "_cache")
    target_cache_dir.mkdir(parents=True, exist_ok=True)
    cached_file = target_cache_dir / f"hf_{tpl_id}_{scene_hash}.{fmt}"

    if use_cache and cached_file.exists() and cached_file.stat().st_size > 1024:
        probe = _probe_media(cached_file)
        alpha_ok = True if fmt != "webm" else (probe["codec"] == "vp9" and probe["alpha_mode"] == "1")
        if probe["ok"] and probe["width"] == w_val and probe["height"] == h_val and alpha_ok:
            if out_path is not None:
                out_p = Path(out_path).resolve()
                out_p.parent.mkdir(parents=True, exist_ok=True)
                if out_p != cached_file.resolve():
                    shutil.copy2(cached_file, out_p)
                return out_p
            return cached_file.resolve()

    cli_prefix = resolve_hyperframes_command()
    assert cli_prefix is not None

    with tempfile.TemporaryDirectory(prefix="hf_render_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        proj_dir = tmp_dir / "proj"
        proj_dir.mkdir(parents=True, exist_ok=True)

        # Stage custom assets if rendering a custom HTML project alongside its own assets/
        if composition_path:
            custom_assets = src_html_path.parent / "assets"
            if custom_assets.exists() and custom_assets.is_dir():
                shutil.copytree(custom_assets, proj_dir / "assets", dirs_exist_ok=True)

        _stage_local_fonts(proj_dir / "assets" / "fonts")
        _stage_local_vendor(proj_dir / "assets" / "vendor")

        (proj_dir / "hyperframes.json").write_text(
            json.dumps(
                {"version": 1, "defaultFps": fps_val, "defaultWidth": w_val, "defaultHeight": h_val},
                indent=2,
            ),
            encoding="utf-8",
        )

        final_html = _prepare_html_with_props(
            html_source,
            props=clean_props,
            width=w_val,
            height=h_val,
            duration=dur_sec,
        )
        (proj_dir / "index.html").write_text(final_html, encoding="utf-8")

        raw_out = tmp_dir / f"raw_hf.{fmt}"
        cmd = [
            *cli_prefix,
            "render",
            "--fps",
            str(fps_val),
            "--quality",
            str(quality or "looks"),
            "--format",
            fmt,
            "--output",
            str(raw_out),
        ]
        if workers is not None and int(workers) > 0:
            cmd.extend(["--workers", str(int(workers))])

        env = os.environ.copy()
        env.setdefault("HYPERFRAMES_TELEMETRY", "0")

        res = subprocess.run(
            cmd,
            cwd=str(proj_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if res.returncode != 0 or not raw_out.exists() or raw_out.stat().st_size <= 1024:
            raise RuntimeError(
                f"[hyperframes_renderer] Failed rendering '{tpl_id}' ({fmt}, rc={res.returncode}):\n"
                f"STDOUT: {(res.stdout or '')[-1200:]}\nSTDERR: {(res.stderr or '')[-1200:]}"
            )

        if fmt == "mp4":
            norm_out = tmp_dir / "norm_hf.mp4"
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(raw_out),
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
                    str(norm_out),
                ],
                check=True,
            )
            final_artifact = norm_out
        else:
            final_artifact = raw_out

        probe = _probe_media(final_artifact)
        if not probe["ok"]:
            raise RuntimeError(f"[hyperframes_renderer] Output failed ffprobe validation: {final_artifact}")
        if fmt == "webm" and probe["alpha_mode"] != "1":
            raise RuntimeError(
                f"[hyperframes_renderer] WebM overlay missing alpha channel (ALPHA_MODE={probe['alpha_mode']!r}): "
                "ensure `html, body { background: transparent; }` in template."
            )

        tmp_cache = cached_file.with_name(f".{cached_file.name}.tmp.{os.getpid()}")
        shutil.copy2(final_artifact, tmp_cache)
        os.replace(tmp_cache, cached_file)

    if out_path is not None:
        out_p = Path(out_path).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        if out_p != cached_file.resolve():
            shutil.copy2(cached_file, out_p)
        return out_p
    return cached_file.resolve()


_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def _count_cjk_and_latin_chars(text: str) -> tuple[int, int]:
    cjk = 0
    other = 0
    for ch in text or "":
        if ch.isspace():
            continue
        if _CJK_CHAR_RE.match(ch):
            cjk += 1
        else:
            other += 1
    return cjk, other


class _QuietStaticHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def readcheck_hyperframes_clip(
    *,
    template: str | None = None,
    composition_path: str | Path | None = None,
    props: dict[str, Any] | None = None,
    duration: float = 4.0,
    width: int = 1920,
    height: int = 1080,
    step: float = 0.05,
    latin_cps: float = 15.0,
    cjk_cps: float = 4.5,
    pad_sec: float = 1.2,
    min_sec: float = 1.5,
    strict_hold: bool = True,
) -> dict[str, Any]:
    """
    Headless Playwright DOM read-time & overflow check inspired by Lemo-Opuscar's `readcheck.mjs`.

    Evaluates `window.TEXTS(t)` across `[0, duration]` in `step` increments and reports:
      - `overflow_violations`: text blocks clipped by an overflow container or out of viewport bounds.
      - `hold_time_violations`: readable blocks held on screen shorter than reading budget.
      - `events`: exported `window.EV` foley cues from the composition.
    """
    from playwright.sync_api import sync_playwright

    src_html_path, tpl_id = _resolve_template_html_path(template, composition_path)
    html_source = src_html_path.read_text(encoding="utf-8")
    dur_sec = max(0.5, float(duration))
    w_val = int(width)
    h_val = int(height)
    step_val = max(0.02, float(step))

    clean_props = dict(props or {})

    with tempfile.TemporaryDirectory(prefix="hf_readcheck_") as tmp_dir_str:
        proj_dir = Path(tmp_dir_str) / "proj"
        proj_dir.mkdir(parents=True, exist_ok=True)
        if composition_path:
            custom_assets = src_html_path.parent / "assets"
            if custom_assets.exists() and custom_assets.is_dir():
                shutil.copytree(custom_assets, proj_dir / "assets", dirs_exist_ok=True)
        _stage_local_fonts(proj_dir / "assets" / "fonts")
        _stage_local_vendor(proj_dir / "assets" / "vendor")

        final_html = _prepare_html_with_props(
            html_source,
            props=clean_props,
            width=w_val,
            height=h_val,
            duration=dur_sec,
        )
        (proj_dir / "index.html").write_text(final_html, encoding="utf-8")

        handler = partial(_QuietStaticHandler, directory=str(proj_dir))
        httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        port = httpd.server_address[1]
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()

        try:
            from web_graphics import launch_headless_browser

            with sync_playwright() as p:
                browser = launch_headless_browser(p)
                try:
                    page = browser.new_page(viewport={"width": w_val, "height": h_val})
                    page.goto(f"http://127.0.0.1:{port}/index.html", wait_until="load")
                    page.evaluate("() => document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve()")

                    ev_list = page.evaluate("() => Array.isArray(window.EV) ? window.EV : []") or []
                    has_texts = page.evaluate("() => typeof window.TEXTS === 'function'")
                    if not has_texts:
                        return {
                            "passed": False,
                            "template_id": tpl_id,
                            "error": "window.TEXTS(t) is not defined on page",
                            "overflow_violations": [{"reason": "missing_window_texts"}],
                            "hold_time_violations": [],
                            "seen": [],
                            "passing": [],
                            "events": ev_list,
                        }

                    active_runs: dict[tuple[str, str], dict[str, Any]] = {}
                    best_runs: dict[tuple[str, str], dict[str, Any]] = {}
                    clipped_items: dict[tuple[str, str], dict[str, Any]] = {}
                    partial_items: dict[tuple[str, str], dict[str, Any]] = {}
                    passing_items: dict[tuple[str, str], dict[str, Any]] = {}

                    t_vals: list[float] = []
                    cur_t = 0.0
                    while cur_t <= dur_sec + 1e-6:
                        t_vals.append(round(min(dur_sec, cur_t), 4))
                        cur_t += step_val

                    for t_cur in t_vals:
                        entries = page.evaluate("t => window.TEXTS(t) || []", t_cur) or []
                        vis_keys: set[tuple[str, str]] = set()
                        for entry in entries:
                            if not isinstance(entry, dict):
                                continue
                            tid = str(entry.get("id") or "")
                            txt = " ".join(str(entry.get("text") or "").split())
                            if not txt:
                                continue
                            key = (tid, txt)
                            if entry.get("pass"):
                                passing_items.setdefault(key, {"id": tid, "text": txt, "t0": t_cur})
                                continue

                            x0 = float(entry.get("x0", 0.0))
                            y0 = float(entry.get("y0", 0.0))
                            x1 = float(entry.get("x1", 0.0))
                            y1 = float(entry.get("y1", 0.0))
                            out_of_bounds = x0 < -2.0 or y0 < -2.0 or x1 > w_val + 2.0 or y1 > h_val + 2.0
                            is_clipped = bool(entry.get("clipped", False))

                            if is_clipped:
                                clipped_items.setdefault(
                                    key,
                                    {
                                        "id": tid,
                                        "text": txt,
                                        "t0": t_cur,
                                        "reason": "clipped_by_container",
                                        "box": [x0, y0, x1, y1],
                                    },
                                )
                            if out_of_bounds:
                                partial_items.setdefault(
                                    key,
                                    {
                                        "id": tid,
                                        "text": txt,
                                        "t0": t_cur,
                                        "reason": "out_of_viewport_bounds",
                                        "box": [x0, y0, x1, y1],
                                    },
                                )
                                continue

                            vis_keys.add(key)
                            run = active_runs.get(key)
                            if run is None:
                                active_runs[key] = {"id": tid, "text": txt, "t0": t_cur, "last_t": t_cur}
                            else:
                                run["last_t"] = t_cur

                        for k in list(active_runs.keys()):
                            if k not in vis_keys:
                                finished = active_runs.pop(k)
                                span = max(0.0, round(min(dur_sec, finished["last_t"] + step_val) - finished["t0"], 3))
                                prev = best_runs.get(k)
                                if prev is None or span > prev["got_sec"]:
                                    best_runs[k] = {
                                        "id": finished["id"],
                                        "text": finished["text"],
                                        "t0": finished["t0"],
                                        "got_sec": span,
                                    }

                    for k, finished in active_runs.items():
                        span = max(0.0, round(min(dur_sec, finished["last_t"] + step_val) - finished["t0"], 3))
                        prev = best_runs.get(k)
                        if prev is None or span > prev["got_sec"]:
                            best_runs[k] = {
                                "id": finished["id"],
                                "text": finished["text"],
                                "t0": finished["t0"],
                                "got_sec": span,
                            }
                finally:
                    browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()

    overflow_violations: list[dict[str, Any]] = list(clipped_items.values())
    for k, p_item in partial_items.items():
        if k not in best_runs and k not in clipped_items:
            overflow_violations.append(p_item)

    hold_time_violations: list[dict[str, Any]] = []
    seen_out: list[dict[str, Any]] = []

    for item in best_runs.values():
        cjk_n, lat_n = _count_cjk_and_latin_chars(item["text"])
        need_sec = round(max(float(min_sec), cjk_n / float(cjk_cps) + lat_n / float(latin_cps) + float(pad_sec)), 3)
        req_sec = need_sec if strict_hold else round(min(1.0, dur_sec * 0.35), 3)
        ok = (item["got_sec"] + 0.05) >= req_sec
        rec = {
            **item,
            "cjk_chars": cjk_n,
            "latin_chars": lat_n,
            "need_sec": need_sec,
            "required_sec": req_sec,
            "ok": ok,
        }
        seen_out.append(rec)
        if not ok:
            hold_time_violations.append(rec)

    passed = (
        len(overflow_violations) == 0
        and len(hold_time_violations) == 0
        and (len(seen_out) + len(passing_items) > 0)
    )
    return {
        "passed": passed,
        "template_id": tpl_id,
        "duration": dur_sec,
        "viewport": [w_val, h_val],
        "strict_hold": bool(strict_hold),
        "overflow_violations": overflow_violations,
        "hold_time_violations": hold_time_violations,
        "seen": seen_out,
        "passing": list(passing_items.values()),
        "events": ev_list,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="HyperFrames HTML/CSS/GSAP Motion Graphics Renderer CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="Check if HyperFrames CLI, Node >= 22, FFmpeg, and templates are ready")

    p_render = sub.add_parser("render", help="Render a HyperFrames template or custom HTML to MP4 or WebM alpha")
    p_render.add_argument("--template", default=None, help=f"Builtin template: {sorted(BUILTIN_TEMPLATES)}")
    p_render.add_argument("--html", default=None, help="Path to custom HyperFrames HTML composition")
    p_render.add_argument("--props", default="{}", help="JSON string or path to props JSON file")
    p_render.add_argument("--format", dest="render_format", choices=["mp4", "webm"], default="mp4")
    p_render.add_argument("--duration", type=float, default=4.0, help="Duration in seconds")
    p_render.add_argument("--width", type=int, default=1920)
    p_render.add_argument("--height", type=int, default=1080)
    p_render.add_argument("--fps", type=int, default=30)
    p_render.add_argument("--target-market", default="vi", help="Market code: vi, ja, pl, en...")
    p_render.add_argument("--is-map", action="store_true", help="Explicitly flag custom HTML as a map composition")
    p_render.add_argument("--workers", type=int, default=None)
    p_render.add_argument("--out", required=True, help="Output file path (.mp4 or .webm)")
    p_render.add_argument("--no-cache", action="store_true")

    p_rc = sub.add_parser("readcheck", help="Check text overflow & reading-time hold on a HyperFrames template/HTML")
    p_rc.add_argument("--template", default=None, help=f"Builtin template: {sorted(BUILTIN_TEMPLATES)}")
    p_rc.add_argument("--html", default=None, help="Path to custom HyperFrames HTML composition")
    p_rc.add_argument("--props", default="{}", help="JSON string or path to props JSON file")
    p_rc.add_argument("--duration", type=float, default=4.0, help="Duration in seconds")
    p_rc.add_argument("--width", type=int, default=1920)
    p_rc.add_argument("--height", type=int, default=1080)
    p_rc.add_argument("--step", type=float, default=0.05)
    p_rc.add_argument("--no-strict-hold", action="store_true", help="Only enforce overflow bounds & minimum presence")

    args = parser.parse_args()
    if args.cmd == "check":
        ok, msg = is_hyperframes_ready()
        print(
            json.dumps(
                {
                    "ready": ok,
                    "detail": msg,
                    "templates": sorted(BUILTIN_TEMPLATES),
                    "map_only_templates": sorted(MAP_ONLY_TEMPLATES),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        if not ok:
            raise SystemExit(1)
    elif args.cmd == "render":
        raw_p = (args.props or "").strip()
        if raw_p.endswith(".json") and Path(raw_p).exists():
            props_dict = json.loads(Path(raw_p).read_text(encoding="utf-8"))
        else:
            props_dict = json.loads(raw_p or "{}")
        out = render_hyperframes_clip(
            template=args.template,
            composition_path=args.html,
            props=props_dict,
            duration=args.duration,
            width=args.width,
            height=args.height,
            fps=args.fps,
            render_format=args.render_format,
            target_market=args.target_market,
            is_map=bool(args.is_map),
            out_path=Path(args.out),
            use_cache=not args.no_cache,
            workers=args.workers,
        )
        probe = _probe_media(out)
        print(json.dumps({"output": str(out), "probe": probe}, ensure_ascii=False, indent=2))
    elif args.cmd == "readcheck":
        raw_p = (args.props or "").strip()
        if raw_p.endswith(".json") and Path(raw_p).exists():
            props_dict = json.loads(Path(raw_p).read_text(encoding="utf-8"))
        else:
            props_dict = json.loads(raw_p or "{}")
        report = readcheck_hyperframes_clip(
            template=args.template,
            composition_path=args.html,
            props=props_dict,
            duration=args.duration,
            width=args.width,
            height=args.height,
            step=args.step,
            strict_hold=not args.no_strict_hold,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report.get("passed"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
