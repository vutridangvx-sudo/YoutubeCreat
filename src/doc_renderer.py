#!/usr/bin/env python3
"""
Dark-Mode Documentary Graphics Renderer (`doc_renderer.py`)
Renders `chart`, `map`, `flow`, and `title_card` scenes into smooth 30fps MP4 clips
using Playwright (Headless Chrome/Edge/Chromium) + deterministic virtual-clock stepping
+ FFmpeg GPU/CPU encoding with SHA-256 content-hash caching.

Offline-first guarantees:
  - Embeds local `Be Vietnam Pro` TTF weights (`400..900`) from `assets/fonts/` via `@font-face`
    so Vietnamese diacritics render crisply with ZERO network dependency.
  - Embeds local Natural Earth `world_110m.geojson` from `src/doc_templates/world_110m.geojson`
    with accurate Vietnam sovereignty markers (Hoàng Sa & Trường Sa).
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any, Callable, TypeVar

T = TypeVar("T")

from hw_accel import get_active_encoder, use_hardware_accel, video_encode_args

RENDERER_VERSION = "dark_doc_v5_6mod_0d1117"
ROOT_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"
TEMPLATES_DIR = Path(__file__).resolve().parent / "doc_templates"
RENDERER_HTML_PATH = TEMPLATES_DIR / "renderer.html"
WORLD_GEOJSON_PATH = TEMPLATES_DIR / "world_110m.geojson"


def _enforce_doc_map_sovereignty(spec: dict[str, Any]) -> dict[str, Any]:
    """
    Mirrors `map_animator.py` sovereignty rules for `doc_renderer` `map` layers:
    - For Vietnam-market or unspecified market, raises `ValueError` if `show_vn_islands=False`
      and forces `show_vn_islands=True`.
    - Allows `show_vn_islands=False` only when explicit foreign market / international standard is set.
    """
    out = copy.deepcopy(spec or {})
    map_std = str(out.get("map_standard") or "").strip().lower()
    mkt = str(out.get("target_market") or out.get("lang") or "").strip().lower().split("-")[0]
    is_foreign = (
        map_std in ("international", "target_market", "global", "foreign")
        or (bool(mkt) and mkt != "vi")
    )
    if not is_foreign:
        if out.get("show_vn_islands") is False:
            raise ValueError(
                "Bản đồ Việt Nam / Biển Đông bắt buộc hiển thị Quần đảo Hoàng Sa & Trường Sa "
                "(show_vn_islands=False bị cấm theo quy tắc chủ quyền bản đồ Việt Nam)."
            )
        out["show_vn_islands"] = True
    return out


def _build_font_face_css() -> str:
    weight_map = [
        (400, "BeVietnamPro-Regular.ttf"),
        (500, "BeVietnamPro-Medium.ttf"),
        (600, "BeVietnamPro-SemiBold.ttf"),
        (700, "BeVietnamPro-Bold.ttf"),
        (800, "BeVietnamPro-ExtraBold.ttf"),
        (900, "BeVietnamPro-Black.ttf"),
    ]
    blocks: list[str] = []
    for weight, fname in weight_map:
        fpath = (FONTS_DIR / fname).resolve()
        if fpath.exists():
            uri = fpath.as_uri()
            blocks.append(
                f"@font-face {{\n"
                f"  font-family: 'Be Vietnam Pro';\n"
                f"  src: url('{uri}') format('truetype');\n"
                f"  font-weight: {weight};\n"
                f"  font-style: normal;\n"
                f"  font-display: block;\n"
                f"}}"
            )
    return "\n".join(blocks)


def compute_doc_scene_hash(
    *,
    layer_type: str,
    spec: dict[str, Any],
    duration: float,
    width: int,
    height: int,
    fps: int,
    encoder: str,
) -> str:
    payload = {
        "v": RENDERER_VERSION,
        "type": layer_type,
        "spec": spec,
        "duration": round(float(duration), 3),
        "width": int(width),
        "height": int(height),
        "fps": int(fps),
        "encoder": encoder,
        "tpl_mtime": int(RENDERER_HTML_PATH.stat().st_mtime) if RENDERER_HTML_PATH.exists() else 0,
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:20]


def _launch_playwright_browser(playwright_obj: Any) -> Any:
    """
    Launches headless Chromium browser in cross-platform order:
      1. System Google Chrome (`channel="chrome"`) — fast, zero extra download on Windows & macOS
      2. System Microsoft Edge (`channel="msedge"`) — built-in fallback on Windows
      3. Playwright bundled Chromium
    """
    launch_args = [
        "--disable-gpu-sandbox",
        "--allow-file-access-from-files",
        "--font-render-hinting=none",
        "--disable-lcd-text",
    ]
    last_err: Exception | None = None
    for kwargs in (
        {"channel": "chrome", "headless": True, "args": launch_args},
        {"channel": "msedge", "headless": True, "args": launch_args},
        {"headless": True, "args": launch_args},
    ):
        try:
            return playwright_obj.chromium.launch(**kwargs)
        except Exception as exc:
            last_err = exc
            continue
    raise RuntimeError(
        f"Không khởi chạy được trình duyệt headless qua Playwright (chrome/msedge/chromium): {last_err}"
    )


class DocGraphicsRenderer:
    """Reusable Playwright browser session for fast multi-scene Dark-Mode rendering with hash cache."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        use_cache: bool = True,
        image_format: str = "jpeg",
        jpeg_quality: int = 95,
    ) -> None:
        self.cache_dir = Path(cache_dir).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.use_cache = bool(use_cache)
        self.image_format = "png" if image_format.lower() == "png" else "jpeg"
        self.jpeg_quality = int(jpeg_quality)

        self._pw = None
        self._browser = None
        self._executor: ThreadPoolExecutor | None = None
        try:
            asyncio.get_running_loop()
            self._use_worker_thread = True
        except RuntimeError:
            self._use_worker_thread = False
        self._html_template = RENDERER_HTML_PATH.read_text(encoding="utf-8")
        self._font_css = _build_font_face_css()
        self._world_geojson_str: str | None = None
        self._tmp_html_files: list[Path] = []
        self._html_no_map: Path | None = None
        self._html_with_map: Path | None = None

        self.stats = {"hits": 0, "misses": 0}

    def _run_on_pw_thread(self, fn: Callable[[], T]) -> T:
        """
        Ensures Playwright Sync API never collides with an active asyncio event loop
        (e.g. when called from `async def build_documentary_video` or `video_builder.py`),
        while pinning ALL Playwright calls to one consistent OS thread for the entire session.
        """
        if not self._use_worker_thread:
            return fn()
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="svp_playwright")
        return self._executor.submit(fn).result()

    def __enter__(self) -> "DocGraphicsRenderer":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _ensure_browser(self) -> Any:
        if self._browser is None:
            from playwright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            self._browser = _launch_playwright_browser(self._pw)
        return self._browser

    def _get_html_path(self, include_map: bool) -> Path:
        if include_map:
            if self._html_with_map is None or not self._html_with_map.exists():
                if self._world_geojson_str is None:
                    self._world_geojson_str = (
                        WORLD_GEOJSON_PATH.read_text(encoding="utf-8")
                        if WORLD_GEOJSON_PATH.exists()
                        else '{"type":"FeatureCollection","features":[]}'
                    )
                html = (
                    self._html_template
                    .replace("__FONT_FACE_CSS__", self._font_css)
                    .replace("/*__WORLD_GEOJSON_DATA__*/null", self._world_geojson_str)
                )
                p = Path(tempfile.gettempdir()) / f"svp_doc_map_{os.getpid()}_{threading.get_ident()}.html"
                p.write_text(html, encoding="utf-8")
                self._html_with_map = p
                self._tmp_html_files.append(p)
            return self._html_with_map

        if self._html_no_map is None or not self._html_no_map.exists():
            html = (
                self._html_template
                .replace("__FONT_FACE_CSS__", self._font_css)
                .replace("/*__WORLD_GEOJSON_DATA__*/null", "null")
            )
            p = Path(tempfile.gettempdir()) / f"svp_doc_gfx_{os.getpid()}_{threading.get_ident()}.html"
            p.write_text(html, encoding="utf-8")
            self._html_no_map = p
            self._tmp_html_files.append(p)
        return self._html_no_map

    def _close_browser_impl(self) -> None:
        try:
            if self._browser is not None:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._pw is not None:
                self._pw.stop()
        except Exception:
            pass
        self._browser = None
        self._pw = None

    def close(self) -> None:
        if self._executor is not None:
            try:
                self._executor.submit(self._close_browser_impl).result(timeout=15)
            except Exception:
                pass
            self._executor.shutdown(wait=False)
            self._executor = None
        else:
            self._close_browser_impl()
        for p in self._tmp_html_files:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        self._tmp_html_files.clear()

    def render_scene_clip(
        self,
        *,
        layer_type: str,
        spec: dict[str, Any],
        duration: float,
        width: int = 1920,
        height: int = 1080,
        fps: int = 30,
        out_path: Path | None = None,
        transparent: bool = False,
        crf: int = 16,
    ) -> tuple[Path, bool]:
        """
        Renders a `chart` / `map` / `flow` / `title_card` / `placeholder` / `overlay_card`
        scene to a 30fps H.264 MP4 (or transparent PNG/ProRes MOV) clip.
        Returns `(clip_path, cache_hit)`.
        """
        dur = max(0.5, float(duration))
        if layer_type == "map":
            spec = _enforce_doc_map_sovereignty(spec)
        active_enc = "prores_ks" if transparent else get_active_encoder()
        scene_hash = compute_doc_scene_hash(
            layer_type=layer_type,
            spec=spec,
            duration=dur,
            width=width,
            height=height,
            fps=fps,
            encoder=active_enc,
        )
        ext = ".mov" if transparent else ".mp4"
        cached_mp4 = out_path if out_path is not None else (self.cache_dir / f"doc_{layer_type}_{scene_hash}{ext}")

        if self.use_cache and cached_mp4.exists() and cached_mp4.stat().st_size > 2048:
            self.stats["hits"] += 1
            return cached_mp4, True

        self.stats["misses"] += 1
        return self._run_on_pw_thread(
            lambda: self._render_scene_clip_impl(
                layer_type=layer_type,
                spec=spec,
                dur=dur,
                width=width,
                height=height,
                fps=fps,
                cached_mp4=cached_mp4,
                transparent=transparent,
                crf=crf,
            )
        )

    def _render_scene_clip_impl(
        self,
        *,
        layer_type: str,
        spec: dict[str, Any],
        dur: float,
        width: int,
        height: int,
        fps: int,
        cached_mp4: Path,
        transparent: bool = False,
        crf: int = 16,
    ) -> tuple[Path, bool]:
        browser = self._ensure_browser()
        page = browser.new_page(viewport={"width": int(width), "height": int(height)}, device_scale_factor=1)
        html_file = self._get_html_path(include_map=(layer_type == "map"))

        tid = threading.get_ident()
        tmp_mp4 = cached_mp4.with_name(f".{cached_mp4.stem}_{os.getpid()}_{tid}.tmp{cached_mp4.suffix}")
        err_log = cached_mp4.with_name(f".{cached_mp4.stem}_{os.getpid()}_{tid}.ff.log")
        n_frames = max(1, int(round(dur * fps)))

        try:
            page.goto(html_file.as_uri(), wait_until="load")
            page.evaluate("() => document.fonts.ready")
            # Inline local image paths (portrait_image / media_image) as data URIs for dossier_card & vhs_archive
            spec_resolved = dict(spec)
            for img_key in ("portrait_image", "media_image"):
                raw_img = str(spec_resolved.get(img_key) or "").strip()
                if raw_img and not raw_img.startswith(("data:", "http://", "https://", "file://")):
                    p_img = Path(raw_img)
                    if p_img.exists() and p_img.is_file():
                        import base64
                        ext = p_img.suffix.lower().lstrip(".") or "jpeg"
                        mime = "image/png" if ext == "png" else ("image/webp" if ext == "webp" else "image/jpeg")
                        b64 = base64.b64encode(p_img.read_bytes()).decode("ascii")
                        spec_resolved[img_key] = f"data:{mime};base64,{b64}"
            cfg_payload = {"type": layer_type, "spec": spec_resolved, "duration": dur, "transparent": bool(transparent)}
            page.evaluate("async ([cfg, w, h]) => await window.__DOC_INIT__(cfg, w, h)", [cfg_payload, int(width), int(height)])

            def _encode_frames(force_cpu: bool) -> int:
                use_png = transparent or (self.image_format == "png")
                vcodec_in = "png" if use_png else "mjpeg"
                enc_args = (
                    ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le"]
                    if transparent
                    else video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=int(fps), faststart=True)
                )
                cmd = [
                    "ffmpeg",
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "image2pipe",
                    "-vcodec",
                    vcodec_in,
                    "-framerate",
                    str(int(fps)),
                    "-i",
                    "-",
                    "-vf",
                    "setsar=1",
                    "-r",
                    str(int(fps)),
                    "-an",
                    *enc_args,
                    "-video_track_timescale",
                    str(int(fps) * 1000),
                    str(tmp_mp4),
                ]
                with open(err_log, "wb") as ef:
                    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=ef)
                    assert proc.stdin is not None
                    for fi in range(n_frames):
                        t_sec = fi / float(fps)
                        page.evaluate("([t, d]) => window.__DOC_RENDER__(t, d)", [t_sec, dur])
                        if use_png:
                            frame_bytes = page.screenshot(type="png", omit_background=bool(transparent))
                        else:
                            frame_bytes = page.screenshot(type="jpeg", quality=self.jpeg_quality)
                        try:
                            proc.stdin.write(frame_bytes)
                        except (BrokenPipeError, OSError):
                            break
                    try:
                        proc.stdin.close()
                    except Exception:
                        pass
                    return proc.wait()

            rc = _encode_frames(force_cpu=not use_hardware_accel())
            if rc != 0 and use_hardware_accel():
                rc = _encode_frames(force_cpu=True)
            if rc != 0 or not tmp_mp4.exists() or tmp_mp4.stat().st_size < 1024:
                err_txt = err_log.read_text(encoding="utf-8", errors="replace")[-1000:] if err_log.exists() else ""
                raise RuntimeError(f"FFmpeg encode failed for Dark-Mode '{layer_type}' scene (rc={rc}): {err_txt}")

            os.replace(tmp_mp4, cached_mp4)
            return cached_mp4, False
        finally:
            try:
                page.close()
            except Exception:
                pass
            tmp_mp4.unlink(missing_ok=True)
            err_log.unlink(missing_ok=True)

    def render_preview_png(
        self,
        *,
        layer_type: str,
        spec: dict[str, Any],
        t_sec: float,
        duration: float,
        out_png: Path,
        width: int = 1920,
        height: int = 1080,
    ) -> Path:
        """Captures a single crisp PNG frame at `t_sec` for visual inspection/audit."""
        if layer_type == "map":
            spec = _enforce_doc_map_sovereignty(spec)

        def _impl() -> Path:
            browser = self._ensure_browser()
            page = browser.new_page(viewport={"width": int(width), "height": int(height)}, device_scale_factor=1)
            html_file = self._get_html_path(include_map=(layer_type == "map"))
            try:
                page.goto(html_file.as_uri(), wait_until="load")
                page.evaluate("() => document.fonts.ready")
                cfg_payload = {"type": layer_type, "spec": spec, "duration": float(duration)}
                page.evaluate("async ([cfg, w, h]) => await window.__DOC_INIT__(cfg, w, h)", [cfg_payload, int(width), int(height)])
                page.evaluate("([t, d]) => window.__DOC_RENDER__(t, d)", [float(t_sec), float(duration)])
                out_png.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(out_png), type="png")
                return out_png
            finally:
                page.close()

        return self._run_on_pw_thread(_impl)

    def audit_dom_safe_margins(
        self,
        *,
        layer_type: str,
        spec: dict[str, Any],
        t_sec: float,
        duration: float,
        width: int = 1920,
        height: int = 1080,
        margin_pct: float = 5.0,
    ) -> dict[str, Any]:
        """Measures rendered text bounding boxes via Playwright to verify 5% safe-margin compliance."""
        if layer_type == "map":
            spec = _enforce_doc_map_sovereignty(spec)

        def _impl() -> dict[str, Any]:
            browser = self._ensure_browser()
            page = browser.new_page(viewport={"width": int(width), "height": int(height)}, device_scale_factor=1)
            html_file = self._get_html_path(include_map=(layer_type == "map"))
            try:
                page.goto(html_file.as_uri(), wait_until="load")
                page.evaluate("() => document.fonts.ready")
                cfg_payload = {"type": layer_type, "spec": spec, "duration": float(duration)}
                page.evaluate("async ([cfg, w, h]) => await window.__DOC_INIT__(cfg, w, h)", [cfg_payload, int(width), int(height)])
                page.evaluate("([t, d]) => window.__DOC_RENDER__(t, d)", [float(t_sec), float(duration)])
                return page.evaluate(
                    """([w, h, pct]) => {
                        const mx = w * (pct / 100.0);
                        const my = h * (pct / 100.0);
                        const root = document.getElementById('canvas-root');
                        const violations = [];
                        const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
                        let node;
                        while ((node = walker.nextNode())) {
                            if (!node.nodeValue || !node.nodeValue.trim()) continue;
                            const range = document.createRange();
                            range.selectNodeContents(node);
                            const rect = range.getBoundingClientRect();
                            if (rect.width <= 0 || rect.height <= 0) continue;
                            if (rect.left < mx - 4 || rect.right > w - mx + 4 || rect.top < my - 4 || rect.bottom > h - my + 4) {
                                violations.push({
                                    text: node.nodeValue.trim().slice(0, 60),
                                    left: Math.round(rect.left),
                                    right: Math.round(rect.right),
                                    top: Math.round(rect.top),
                                    bottom: Math.round(rect.bottom)
                                });
                            }
                        }
                        return { safe_bounds: { x0: Math.round(mx), x1: Math.round(w - mx), y0: Math.round(my), y1: Math.round(h - my) }, violations };
                    }""",
                    [int(width), int(height), float(margin_pct)],
                )
            finally:
                page.close()

        return self._run_on_pw_thread(_impl)
