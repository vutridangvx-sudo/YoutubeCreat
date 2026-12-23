#!/usr/bin/env python3
"""
Multilingual Shot-Level Semantic Indexer & Visual Matcher (`shot_indexer.py`)

Solves automated B-roll frame mismatch using local SigLIP 2 ONNX (109 languages,
prioritizing Vietnamese commentary first) + PySceneDetect atomic shot boundaries
+ OpenCV visual hygiene checks:
  1. Atomic Shot Indexing (`index_video_slot`):
     Splits each source video strictly inside PySceneDetect scene boundaries
     (`min_shot_sec` .. `max_shot_sec`), extracts 1-3 interior frames, computes
     visual hygiene (`brightness_mean`, `motion_score`, `is_talking_head`,
     `bottom_text_risk`), and caches normalized SigLIP 2 embeddings in
     `<source_dir>/shot_index.json` + `<source_dir>/shot_embeddings.npz`.
  2. Vietnamese-First Query Ensemble (`build_vietnamese_visual_queries`):
     Strips abstract commentary filler, combines cleaned Vietnamese beat text,
     `visual_intent` / `required_objects`, and optional English `search_queries`
     into one L2-normalized semantic query vector.
  3. Episode-Scoped Ranking & Visual Candidate Sheets (`query_sources`, `match_plan`):
     Enforces `project_isolation.py`, brand/country consistency, anti-duplicate-slice
     selection, and renders compact `candidate_sheets/matches_pXX.jpg` for rapid review.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import onnxruntime as ort
from huggingface_hub import hf_hub_download
from PIL import Image, ImageDraw
from rich.console import Console
from tokenizers import Tokenizer

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from project_isolation import RUNS_DIR, _is_subpath, resolve_episode_root  # noqa: E402
from smart_editor import _probe_video_basic, detect_scenes, refine_scenes_with_dissolve_scan  # noqa: E402
from visual_matcher import (  # noqa: E402
    AUTO_EV_BRAND_TOKENS,
    TECH_BRAND_TOKENS,
    _clip_label,
    _detect_brands,
    _detect_countries,
    _load_pil_font,
    _wrap_text_lines,
)

console = Console()

SCHEMA_VERSION = 2
DEFAULT_MODEL_ID = "onnx-community/siglip2-base-patch16-224-ONNX"
IMAGE_SIZE = 224
MAX_TEXT_LEN = 64
PAD_TOKEN_ID = 0
EOS_TOKEN_ID = 1

_FILLER_PATTERNS = (
    r"\bcó một chuyện khá thú vị\b",
    r"\bcó một sự thật khá thú vị\b",
    r"\bhôm nay,?\s*tôi không định\b",
    r"\bchào các bạn,?\s*đây là góc nhìn của vũ\b",
    r"\bnếu tạm gác cảm xúc sang một bên\b",
    r"\bchỉ tính theo đúng thực tế làm ăn\b",
    r"\bđằng sau đủ thứ tranh cãi trên mạng\b",
    r"\bdư luận lập tức\b",
    r"\bnhưng cứ nhắc tới\b",
    r"\bhễ nhắc tới\b",
    r"\bđể hiểu vì sao\b",
    r"\btại sao lại có sự khác nhau rõ rệt như vậy\b",
    r"\bcó phải vì\b",
    r"\bnói cách khác\b",
    r"\bthật ra mà nói\b",
    r"\btrên thực tế\b",
    r"\bkhông chỉ vậy\b",
    r"\bchẳng hạn như\b",
    r"\bthậm chí\b",
)
_FILLER_REGEXES = [re.compile(p, flags=re.IGNORECASE | re.UNICODE) for p in _FILLER_PATTERNS]

_PORTRAIT_INTENT_CUES = (
    "chân dung",
    "nhà sáng lập",
    "người sáng lập",
    "sáng lập",
    "ông ",
    "bà ",
    "giáo sư",
    "chuyên gia",
    "phát biểu",
    "phỏng vấn",
    "ceo",
    "chủ tịch",
    "tổng thống",
    "thủ tướng",
)

_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
_VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}


def _l2_normalize(arr: np.ndarray) -> np.ndarray:
    if arr.ndim == 1:
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 1e-12 else arr
    norms = np.linalg.norm(arr, axis=-1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    return arr / norms


class SigLIP2OnnxEncoder:
    """Lazy-loaded local ONNX encoder for multilingual SigLIP 2 (109 languages)."""

    def __init__(self, model_id: str = DEFAULT_MODEL_ID, quant: str = "int8") -> None:
        self.model_id = model_id
        self.quant = quant if quant in ("int8", "fp32") else "int8"
        self._vision_sess: ort.InferenceSession | None = None
        self._text_sess: ort.InferenceSession | None = None
        self._tokenizer: Tokenizer | None = None
        self._vision_in_name: str = ""
        self._vision_out_idx: int = 0
        self._text_in_names: list[str] = []
        self._text_out_idx: int = 0
        self.active_quant: str = self.quant

    @staticmethod
    def _pick_embed_output_idx(sess: ort.InferenceSession) -> int:
        outputs = sess.get_outputs()
        preferred = ("image_embeds", "text_embeds", "pooler_output")
        for pref in preferred:
            for idx, o in enumerate(outputs):
                if o.name == pref:
                    return idx
        for idx, o in enumerate(outputs):
            if o.shape and len(o.shape) == 2:
                return idx
        return len(outputs) - 1

    def _download_cached(self, filename: str) -> str:
        try:
            return hf_hub_download(self.model_id, filename, local_files_only=True)
        except Exception:
            return hf_hub_download(self.model_id, filename)

    def _create_session(self, filename: str, fallback_filename: str) -> tuple[ort.InferenceSession, str]:
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        local_path = self._download_cached(filename)
        try:
            sess = ort.InferenceSession(local_path, sess_options=opts, providers=["CPUExecutionProvider"])
            return sess, self.quant
        except Exception as exc:
            if filename != fallback_filename:
                console.print(
                    f"[yellow]⚠ Không nạp được {filename} trên CPUExecutionProvider ({exc}); fallback sang {fallback_filename}.[/yellow]"
                )
                fb_path = self._download_cached(fallback_filename)
                sess = ort.InferenceSession(fb_path, sess_options=opts, providers=["CPUExecutionProvider"])
                return sess, "fp32"
            raise

    def _ensure_vision(self) -> None:
        if self._vision_sess is not None:
            return
        vis_file = "onnx/vision_model_int8.onnx" if self.quant == "int8" else "onnx/vision_model.onnx"
        sess, used_q = self._create_session(vis_file, "onnx/vision_model.onnx")
        self._vision_sess = sess
        self.active_quant = used_q
        self._vision_in_name = sess.get_inputs()[0].name
        self._vision_out_idx = self._pick_embed_output_idx(sess)

    def _ensure_text(self) -> None:
        if self._text_sess is None:
            txt_file = "onnx/text_model_int8.onnx" if self.quant == "int8" else "onnx/text_model.onnx"
            sess, used_q = self._create_session(txt_file, "onnx/text_model.onnx")
            self._text_sess = sess
            self.active_quant = used_q
            self._text_in_names = [inp.name for inp in sess.get_inputs()]
            self._text_out_idx = self._pick_embed_output_idx(sess)
        if self._tokenizer is None:
            tok_path = self._download_cached("tokenizer.json")
            self._tokenizer = Tokenizer.from_file(tok_path)

    @staticmethod
    def _preprocess_pil(img: Image.Image) -> np.ndarray:
        rgb = img.convert("RGB").resize((IMAGE_SIZE, IMAGE_SIZE), Image.Resampling.BILINEAR)
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        arr = (arr - 0.5) / 0.5
        return np.transpose(arr, (2, 0, 1))

    def encode_images(self, images: list[Image.Image], batch_size: int = 16) -> np.ndarray:
        if not images:
            return np.zeros((0, 768), dtype=np.float32)
        self._ensure_vision()
        assert self._vision_sess is not None
        out_name = self._vision_sess.get_outputs()[self._vision_out_idx].name

        chunks: list[np.ndarray] = []
        bs = max(1, int(batch_size))
        for i in range(0, len(images), bs):
            batch_imgs = images[i : i + bs]
            pixel_values = np.stack([self._preprocess_pil(im) for im in batch_imgs], axis=0).astype(np.float32)
            out = self._vision_sess.run([out_name], {self._vision_in_name: pixel_values})[0]
            emb = np.asarray(out, dtype=np.float32)
            if emb.ndim == 3:
                emb = emb.mean(axis=1)
            chunks.append(_l2_normalize(emb))
        return np.concatenate(chunks, axis=0)

    def encode_texts(self, texts: list[str], max_length: int = MAX_TEXT_LEN) -> np.ndarray:
        if not texts:
            return np.zeros((0, 768), dtype=np.float32)
        self._ensure_text()
        assert self._text_sess is not None and self._tokenizer is not None

        ids_rows: list[list[int]] = []
        mask_rows: list[list[int]] = []
        for raw in texts:
            clean = re.sub(r"\s+", " ", (raw or "").strip().lower())
            enc = self._tokenizer.encode(clean)
            # Strip trailing pads to normalize EOS & length cleanly
            tokens = [int(t) for t in enc.ids if int(t) != PAD_TOKEN_ID]
            if not tokens or tokens[-1] != EOS_TOKEN_ID:
                if EOS_TOKEN_ID in tokens:
                    tokens = [t for t in tokens if t != EOS_TOKEN_ID]
                tokens.append(EOS_TOKEN_ID)
            if len(tokens) > max_length:
                tokens = tokens[: max_length - 1] + [EOS_TOKEN_ID]
            real_len = len(tokens)
            pad_len = max_length - real_len
            ids_rows.append(tokens + [PAD_TOKEN_ID] * pad_len)
            mask_rows.append([1] * real_len + [0] * pad_len)

        input_ids = np.asarray(ids_rows, dtype=np.int64)
        feed: dict[str, Any] = {}
        for name in self._text_in_names:
            if "mask" in name:
                feed[name] = np.asarray(mask_rows, dtype=np.int64)
            else:
                feed[name] = input_ids
        out_name = self._text_sess.get_outputs()[self._text_out_idx].name
        out = self._text_sess.run([out_name], feed)[0]
        emb = np.asarray(out, dtype=np.float32)
        if emb.ndim == 3:
            emb = emb[:, 0, :]
        return _l2_normalize(emb)


def _detect_face_cascade() -> cv2.CascadeClassifier | None:
    frontal_xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if not frontal_xml.exists():
        return None
    cas = cv2.CascadeClassifier(str(frontal_xml))
    return cas if not cas.empty() else None


def _detect_black_bars(bgr: np.ndarray) -> bool:
    """Detect 4:3 pillarbox (left+right) or letterbox (top+bottom) solid dark bars on a frame."""
    if bgr is None or bgr.size == 0:
        return False
    h, w = bgr.shape[:2]
    if h < 40 or w < 40:
        return False
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY) if bgr.ndim == 3 else bgr
    ch0, ch1 = int(h * 0.20), int(h * 0.80)
    cw0, cw1 = int(w * 0.20), int(w * 0.80)
    center = gray[ch0:ch1, cw0:cw1]
    if center.size == 0 or float(np.mean(center)) < 32.0:
        return False

    # Pillarbox check (left & right 6.5% strips)
    pw = max(3, int(w * 0.065))
    left_s, right_s = gray[:, :pw], gray[:, w - pw :]
    is_pillarbox = (
        float(np.mean(left_s)) < 18.0
        and float(np.mean(right_s)) < 18.0
        and float(np.std(left_s)) < 10.0
        and float(np.std(right_s)) < 10.0
    )

    # Letterbox check (top & bottom 7.5% strips)
    lh = max(3, int(h * 0.075))
    top_s, bot_s = gray[:lh, :], gray[h - lh :, :]
    is_letterbox = (
        float(np.mean(top_s)) < 18.0
        and float(np.mean(bot_s)) < 18.0
        and float(np.std(top_s)) < 10.0
        and float(np.std(bot_s)) < 10.0
    )
    return bool(is_pillarbox or is_letterbox)


def _compute_hygiene_metrics(
    frames_bgr: list[np.ndarray],
    face_cascade: cv2.CascadeClassifier | None,
    *,
    burst_bgr: list[np.ndarray] | None = None,
) -> dict[str, Any]:
    if not frames_bgr:
        return {
            "brightness_mean": 0.0,
            "motion_score": 0.0,
            "sharpness_score": 0.0,
            "camera_shake_score": 0.0,
            "jitter_accel_score": 0.0,
            "is_blurry": True,
            "is_shaky": False,
            "has_black_bars": False,
            "face_area_ratio": 0.0,
            "is_talking_head": False,
            "bottom_text_risk": False,
        }

    grays: list[np.ndarray] = []
    brightness_vals: list[float] = []
    sharpness_vals: list[float] = []
    face_ratios: list[float] = []
    face_hit_frames = 0
    black_bar_hits = 0

    for bgr in frames_bgr:
        h, w = bgr.shape[:2]
        scale = min(1.0, 480.0 / max(1, w))
        sw, sh = max(64, int(round(w * scale))), max(36, int(round(h * scale)))
        small = cv2.resize(bgr, (sw, sh), interpolation=cv2.INTER_AREA)
        if _detect_black_bars(small):
            black_bar_hits += 1
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        grays.append(gray)
        brightness_vals.append(float(np.mean(gray)))
        iy0, iy1 = int(sh * 0.12), max(int(sh * 0.12) + 1, int(sh * 0.88))
        ix0, ix1 = int(sw * 0.12), max(int(sw * 0.12) + 1, int(sw * 0.88))
        sharpness_vals.append(float(cv2.Laplacian(gray[iy0:iy1, ix0:ix1], cv2.CV_64F).var()))

        if face_cascade is not None:
            faces = face_cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(22, 22))
            if len(faces) > 0:
                best_area = max(float(fw * fh) / float(sw * sh) for (_, _, fw, fh) in faces)
                face_ratios.append(best_area)
                if best_area >= 0.035:
                    face_hit_frames += 1
            else:
                face_ratios.append(0.0)

    brightness_mean = float(np.mean(brightness_vals))
    sharpness_score = float(np.median(sharpness_vals)) if sharpness_vals else 0.0
    is_blurry = sharpness_score < 45.0
    has_black_bars = black_bar_hits >= max(1, (len(frames_bgr) + 1) // 2)

    if len(grays) >= 2:
        motion_diffs = [
            float(np.mean(cv2.absdiff(grays[i], grays[i + 1])))
            for i in range(len(grays) - 1)
        ]
        motion_score = float(np.mean(motion_diffs))
    else:
        motion_score = 5.0

    # Measure true high-frequency camera shake on short-interval burst frames (~0.12s apart)
    # so smooth tripod pans / passing trains are not falsely flagged as handheld shake.
    shake_source_grays: list[np.ndarray] = []
    if burst_bgr and len(burst_bgr) >= 2:
        for b_img in burst_bgr:
            if b_img is not None and b_img.size > 0:
                g_b = cv2.cvtColor(b_img, cv2.COLOR_BGR2GRAY) if b_img.ndim == 3 else b_img
                shake_source_grays.append(cv2.resize(g_b, (320, 180), interpolation=cv2.INTER_AREA).astype(np.float32))
    if len(shake_source_grays) < 2 and len(grays) >= 2:
        shake_source_grays = [
            cv2.resize(g, (320, 180), interpolation=cv2.INTER_AREA).astype(np.float32)
            for g in grays
        ]

    camera_shake_score = 0.0
    jitter_accel_score = 0.0
    vec_shifts: list[tuple[float, float]] = []
    mag_shifts: list[float] = []
    for i in range(len(shake_source_grays) - 1):
        try:
            (dx, dy), resp = cv2.phaseCorrelate(shake_source_grays[i], shake_source_grays[i + 1])
            if resp > 0.12:
                vec_shifts.append((float(dx), float(dy)))
                mag_shifts.append(float(np.hypot(dx, dy)))
        except Exception:
            pass
    if mag_shifts:
        camera_shake_score = float(np.mean(mag_shifts))
    if len(vec_shifts) >= 2:
        accels = [
            float(np.hypot(vec_shifts[i + 1][0] - vec_shifts[i][0], vec_shifts[i + 1][1] - vec_shifts[i][1]))
            for i in range(len(vec_shifts) - 1)
        ]
        jitter_accel_score = float(np.mean(accels))

    if len(vec_shifts) >= 2:
        is_shaky = (jitter_accel_score >= 4.2) or (camera_shake_score >= 18.0)
    else:
        is_shaky = camera_shake_score >= 16.0

    max_face_ratio = max(face_ratios) if face_ratios else 0.0
    is_talking_head = (max_face_ratio >= 0.045) or (face_hit_frames >= 2 and len(frames_bgr) >= 2)

    # Bottom burned-in subtitle / caption detector (y = 82%..98%)
    bottom_text_risk = False
    if len(grays) >= 2:
        norm_grays = [cv2.resize(g, (480, 270), interpolation=cv2.INTER_AREA).astype(np.float32) for g in grays]
        stack = np.stack(norm_grays, axis=0)
        med = np.median(stack, axis=0)
        std = np.std(stack, axis=0)
        y0, y1 = int(270 * 0.82), int(270 * 0.98)
        x0, x1 = int(480 * 0.12), int(480 * 0.88)
        band_med = med[y0:y1, x0:x1]
        band_std = std[y0:y1, x0:x1]
        gx = np.abs(np.diff(band_med, axis=1, prepend=band_med[:, :1]))
        gy = np.abs(np.diff(band_med, axis=0, prepend=band_med[:1, :]))
        static_text_edges = ((gx + gy) > 28.0) & (band_std < 14.0)
        edge_density = float(np.mean(static_text_edges))
        col_span = float(np.mean(np.any(static_text_edges, axis=0)))
        bottom_text_risk = (edge_density >= 0.032) and (col_span >= 0.25)

    return {
        "brightness_mean": round(brightness_mean, 2),
        "motion_score": round(motion_score, 2),
        "sharpness_score": round(sharpness_score, 2),
        "camera_shake_score": round(camera_shake_score, 2),
        "jitter_accel_score": round(jitter_accel_score, 2),
        "is_blurry": bool(is_blurry),
        "is_shaky": bool(is_shaky),
        "has_black_bars": bool(has_black_bars),
        "face_area_ratio": round(max_face_ratio, 4),
        "is_talking_head": bool(is_talking_head),
        "bottom_text_risk": bool(bottom_text_risk),
    }


def _extract_frames_cv2_or_ffmpeg(
    video_path: Path,
    timestamps: list[float],
    fps: float,
) -> list[np.ndarray | None]:
    results: list[np.ndarray | None] = [None] * len(timestamps)
    cap = cv2.VideoCapture(str(video_path))
    try:
        if cap.isOpened() and timestamps:
            eff_fps = max(1.0, fps)
            ordered = sorted(
                ((max(0, int(round(ts * eff_fps))), idx) for idx, ts in enumerate(timestamps)),
                key=lambda x: x[0],
            )
            cur_pos: int | None = None
            last_frame: np.ndarray | None = None
            for frame_idx, orig_idx in ordered:
                if cur_pos is not None and frame_idx == cur_pos - 1 and last_frame is not None:
                    results[orig_idx] = last_frame.copy()
                    continue
                if cur_pos is not None and 0 <= (frame_idx - cur_pos) <= 45:
                    for _ in range(frame_idx - cur_pos):
                        cap.grab()
                    ok, frame = cap.retrieve() if (frame_idx == cur_pos and False) else cap.read()
                    cur_pos = frame_idx + 1
                else:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                    ok, frame = cap.read()
                    cur_pos = frame_idx + 1
                if ok and frame is not None and frame.size > 0:
                    last_frame = frame
                    results[orig_idx] = frame
                else:
                    cur_pos = None
                    last_frame = None
    finally:
        cap.release()

    for idx, ts in enumerate(timestamps):
        if results[idx] is not None:
            continue
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-ss",
            f"{max(0.0, ts):.3f}",
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "pipe:1",
        ]
        res = subprocess.run(cmd, capture_output=True, check=False)
        if res.returncode == 0 and res.stdout:
            buf = np.frombuffer(res.stdout, dtype=np.uint8)
            img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            if img is not None and img.size > 0:
                results[idx] = img
    return results


def _build_atomic_shots(
    raw_scenes: list[dict[str, Any]],
    duration: float,
    min_shot_sec: float = 1.2,
    max_shot_sec: float = 10.0,
    target_sub_sec: float = 6.0,
) -> list[dict[str, Any]]:
    if not raw_scenes and duration > 0:
        raw_scenes = [{"index": 1, "start": 0.0, "end": round(duration, 3), "duration": round(duration, 3)}]

    atomic: list[dict[str, Any]] = []
    for sc in raw_scenes:
        s = max(0.0, float(sc.get("start", 0.0)))
        e = min(duration if duration > 0 else float(sc.get("end", 0.0)), float(sc.get("end", 0.0)))
        d = e - s
        if d < min_shot_sec:
            continue
        parent_idx = int(sc.get("index", 0) or 0)
        if d <= max_shot_sec:
            atomic.append(
                {
                    "parent_scene_index": parent_idx,
                    "start": round(s, 3),
                    "end": round(e, 3),
                    "duration": round(d, 3),
                }
            )
        else:
            n_parts = max(2, int(math.ceil(d / max(3.0, target_sub_sec))))
            step = d / n_parts
            for k in range(n_parts):
                ps = s + k * step
                pe = e if k == n_parts - 1 else s + (k + 1) * step
                if pe - ps >= min_shot_sec:
                    atomic.append(
                        {
                            "parent_scene_index": parent_idx,
                            "start": round(ps, 3),
                            "end": round(pe, 3),
                            "duration": round(pe - ps, 3),
                        }
                    )

    # Fallback if every detected scene was shorter than min_shot_sec
    if not atomic and raw_scenes:
        longest = max(raw_scenes, key=lambda x: float(x.get("end", 0.0)) - float(x.get("start", 0.0)))
        s = max(0.0, float(longest.get("start", 0.0)))
        e = float(longest.get("end", s + 1.0))
        atomic.append(
            {
                "parent_scene_index": int(longest.get("index", 1) or 1),
                "start": round(s, 3),
                "end": round(e, 3),
                "duration": round(max(0.2, e - s), 3),
            }
        )
    return atomic


def _read_manifest_safe(source_dir: Path) -> dict[str, Any]:
    mf_path = source_dir / "manifest.json"
    if not mf_path.is_file():
        return {}
    try:
        return json.loads(mf_path.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _resolve_slot_media(source_dir: Path, mf: dict[str, Any]) -> tuple[str, Path | None]:
    src_type = str(mf.get("source_type") or "").strip().lower()
    img_cand = str(mf.get("image_path") or "").strip()
    if src_type == "archival_photo" or (img_cand and Path(img_cand).is_file()):
        if img_cand and Path(img_cand).is_file():
            return "image", Path(img_cand).resolve()
        for p in sorted(source_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in _IMAGE_EXTS:
                return "image", p.resolve()

    vid_cand = str(mf.get("video_path") or "").strip()
    if vid_cand and Path(vid_cand).is_file():
        return "video", Path(vid_cand).resolve()
    raw_mp4 = source_dir / "raw_video.mp4"
    if raw_mp4.is_file():
        return "video", raw_mp4.resolve()
    for p in sorted(source_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in _VIDEO_EXTS:
            return "video", p.resolve()
    for p in sorted(source_dir.iterdir()):
        if p.is_file() and p.suffix.lower() in _IMAGE_EXTS:
            return "image", p.resolve()
    return "none", None


def _assert_same_episode_scope(path_a: Path, path_b: Path) -> None:
    if _is_subpath(path_a, RUNS_DIR) and _is_subpath(path_b, RUNS_DIR):
        ep_a = resolve_episode_root(path_a)
        ep_b = resolve_episode_root(path_b)
        if ep_a.resolve() != ep_b.resolve():
            raise RuntimeError(
                f"[shot_indexer] BLOCKED cross-project access: '{path_a}' thuộc tập '{ep_a.name}' "
                f"nhưng đang truy cập '{path_b}' thuộc tập '{ep_b.name}'."
            )


def index_video_slot(
    source_dir: Path,
    encoder: SigLIP2OnnxEncoder | None = None,
    *,
    force: bool = False,
    quant: str = "int8",
    min_shot_sec: float = 1.2,
    max_shot_sec: float = 10.0,
) -> dict[str, Any]:
    """
    Index one `<episode>/sources/<slot>` directory into atomic shots + SigLIP 2 embeddings.
    Uses incremental cache unless source media changed or `force=True`.
    """
    src_dir = Path(source_dir).resolve()
    if not src_dir.is_dir():
        raise FileNotFoundError(f"Source directory not found: {src_dir}")

    mf = _read_manifest_safe(src_dir)
    media_kind, media_path = _resolve_slot_media(src_dir, mf)
    if media_path is None or media_kind == "none":
        raise FileNotFoundError(f"No video or image media found inside {src_dir}")

    _assert_same_episode_scope(src_dir, media_path)

    st = media_path.stat()
    idx_json_path = src_dir / "shot_index.json"
    emb_npz_path = src_dir / "shot_embeddings.npz"

    if not force and idx_json_path.is_file() and emb_npz_path.is_file():
        try:
            cached = json.loads(idx_json_path.read_text(encoding="utf-8"))
            if (
                int(cached.get("schema_version") or 0) == SCHEMA_VERSION
                and cached.get("model_id") == (encoder.model_id if encoder else DEFAULT_MODEL_ID)
                and cached.get("quant") == quant
                and int(cached.get("media_size") or -1) == int(st.st_size)
                and abs(float(cached.get("media_mtime") or -1.0) - float(st.st_mtime)) < 0.05
            ):
                return cached
        except Exception:
            pass

    enc = encoder or SigLIP2OnnxEncoder(quant=quant)
    frames_out_dir = src_dir / "shot_index_frames"
    frames_out_dir.mkdir(parents=True, exist_ok=True)
    slot_name = src_dir.name

    shots_meta: list[dict[str, Any]] = []
    shot_embeddings: list[np.ndarray] = []

    if media_kind == "image":
        with Image.open(media_path) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            thumb = rgb.copy()
            if thumb.width > 480:
                nh = max(2, int(round(thumb.height * (480.0 / thumb.width))))
                thumb = thumb.resize((480, nh), Image.Resampling.LANCZOS)
            mid_jpg = frames_out_dir / "shot_0001_mid.jpg"
            thumb.save(mid_jpg, format="JPEG", quality=85)
            emb = enc.encode_images([rgb], batch_size=1)[0]
            bgr = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2BGR)
            hygiene = _compute_hygiene_metrics([bgr], _detect_face_cascade())
            hygiene["motion_score"] = 0.0
        shots_meta.append(
            {
                "shot_id": f"{slot_name}#0001",
                "slot": slot_name,
                "media_kind": "image",
                "source_path": str(media_path),
                "parent_scene_index": 1,
                "start": 0.0,
                "end": 5.0,
                "duration": 5.0,
                "mid_sec": 2.5,
                "mid_frame_path": str(mid_jpg.resolve()),
                "width": w,
                "height": h,
                **hygiene,
            }
        )
        shot_embeddings.append(emb)
    else:
        info = _probe_video_basic(media_path)
        duration = float(info["duration"])
        fps = float(info["fps"])
        width = int(info["width"])
        height = int(info["height"])

        raw_scenes = mf.get("scenes") if isinstance(mf.get("scenes"), list) and mf.get("scenes") else []
        if raw_scenes:
            raw_scenes = refine_scenes_with_dissolve_scan(
                media_path,
                raw_scenes,
                min_scene_len_sec=min(1.0, float(min_shot_sec)),
            )
        else:
            raw_scenes = detect_scenes(media_path, threshold=27.0, min_scene_len_sec=1.0, detect_dissolves=True)
        atomic_shots = _build_atomic_shots(
            raw_scenes, duration=duration, min_shot_sec=min_shot_sec, max_shot_sec=max_shot_sec
        )

        # Gather all sample timestamps + 4-frame micro-bursts for shake detection in a single sequential pass
        shot_sample_specs: list[tuple[int, dict[str, Any], list[float], int, list[float]]] = []
        all_timestamps: list[float] = []
        for s_idx, sh in enumerate(atomic_shots):
            s, e, d = float(sh["start"]), float(sh["end"]), float(sh["duration"])
            if d < 3.0:
                ts_list = [round(s + 0.5 * d, 3)]
                mid_pos = 0
            else:
                ts_list = [round(s + 0.3 * d, 3), round(s + 0.7 * d, 3)]
                mid_pos = 0
            burst_ts: list[float] = []
            if d >= 0.8:
                b_anchor = max(s + 0.05, min(s + 0.45 * d, e - 0.42))
                burst_ts = [round(b_anchor + k * 0.12, 3) for k in range(4) if (b_anchor + k * 0.12) <= (e - 0.02)]
            if duration > 0:
                max_valid_t = max(0.0, duration - 0.05)
                ts_list = [max(0.0, min(t, max_valid_t)) for t in ts_list]
                burst_ts = [max(0.0, min(t, max_valid_t)) for t in burst_ts]
            shot_sample_specs.append((s_idx, sh, ts_list, mid_pos, burst_ts))
            all_timestamps.extend(ts_list)
            all_timestamps.extend(burst_ts)

        decoded_frames = _extract_frames_cv2_or_ffmpeg(media_path, all_timestamps, fps=fps)

        # Group valid frames per shot and batch-encode with SigLIP 2 (burst frames are for shake CV only)
        per_shot_bgr: dict[int, list[np.ndarray]] = {i: [] for i in range(len(atomic_shots))}
        per_shot_burst_bgr: dict[int, list[np.ndarray]] = {i: [] for i in range(len(atomic_shots))}
        per_shot_mid_bgr: dict[int, np.ndarray | None] = {i: None for i in range(len(atomic_shots))}
        flat_pils: list[Image.Image] = []
        flat_shot_owner: list[int] = []

        cursor = 0
        for s_idx, sh, ts_list, mid_pos, burst_ts in shot_sample_specs:
            for j in range(len(ts_list)):
                bgr = decoded_frames[cursor]
                cursor += 1
                if bgr is None:
                    continue
                per_shot_bgr[s_idx].append(bgr)
                if j == mid_pos or per_shot_mid_bgr[s_idx] is None:
                    per_shot_mid_bgr[s_idx] = bgr
                rgb_arr = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                flat_pils.append(Image.fromarray(rgb_arr))
                flat_shot_owner.append(s_idx)
            for _ in range(len(burst_ts)):
                b_bgr = decoded_frames[cursor]
                cursor += 1
                if b_bgr is not None:
                    per_shot_burst_bgr[s_idx].append(b_bgr)

        flat_embs = enc.encode_images(flat_pils, batch_size=16) if flat_pils else np.zeros((0, 768), dtype=np.float32)
        shot_emb_buckets: dict[int, list[np.ndarray]] = {i: [] for i in range(len(atomic_shots))}
        for row_i, owner in enumerate(flat_shot_owner):
            shot_emb_buckets[owner].append(flat_embs[row_i])

        face_cascade = _detect_face_cascade()
        for s_idx, sh, ts_list, mid_pos, _ in shot_sample_specs:
            bgrs = per_shot_bgr[s_idx]
            embs = shot_emb_buckets[s_idx]
            if not bgrs or not embs:
                continue
            mid_cand = per_shot_mid_bgr[s_idx]
            mid_bgr = mid_cand if mid_cand is not None else bgrs[0]
            mh, mw = mid_bgr.shape[:2]
            if mw > 480:
                nh = max(2, int(round(mh * (480.0 / mw))))
                mid_small = cv2.resize(mid_bgr, (480, nh), interpolation=cv2.INTER_AREA)
            else:
                mid_small = mid_bgr
            shot_num = len(shots_meta) + 1
            mid_jpg = frames_out_dir / f"shot_{shot_num:04d}_mid.jpg"
            cv2.imwrite(str(mid_jpg), mid_small, [cv2.IMWRITE_JPEG_QUALITY, 85])

            mean_emb = _l2_normalize(np.mean(np.stack(embs, axis=0), axis=0))
            hygiene = _compute_hygiene_metrics(bgrs, face_cascade, burst_bgr=per_shot_burst_bgr[s_idx])
            shots_meta.append(
                {
                    "shot_id": f"{slot_name}#{shot_num:04d}",
                    "slot": slot_name,
                    "media_kind": "video",
                    "source_path": str(media_path),
                    "parent_scene_index": sh["parent_scene_index"],
                    "start": sh["start"],
                    "end": sh["end"],
                    "duration": sh["duration"],
                    "mid_sec": round(ts_list[min(mid_pos, len(ts_list) - 1)], 2),
                    "mid_frame_path": str(mid_jpg.resolve()),
                    "width": width,
                    "height": height,
                    **hygiene,
                }
            )
            shot_embeddings.append(mean_emb)

    if shot_embeddings:
        emb_matrix = np.stack(shot_embeddings, axis=0).astype(np.float16)
    else:
        emb_matrix = np.zeros((0, 768), dtype=np.float16)

    np.savez_compressed(emb_npz_path, embeddings=emb_matrix)

    payload = {
        "schema_version": SCHEMA_VERSION,
        "model_id": enc.model_id,
        "quant": enc.active_quant,
        "slot": slot_name,
        "media_kind": media_kind,
        "media_path": str(media_path),
        "media_size": int(st.st_size),
        "media_mtime": round(float(st.st_mtime), 3),
        "title": str(mf.get("title") or ""),
        "description": str(mf.get("description") or "")[:400],
        "shots_count": len(shots_meta),
        "embeddings_file": str(emb_npz_path.resolve()),
        "shots": shots_meta,
    }
    idx_json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload


def index_sources_dir(
    sources_dir: Path,
    *,
    slots: list[str] | None = None,
    force: bool = False,
    quant: str = "int8",
    min_shot_sec: float = 1.2,
    max_shot_sec: float = 10.0,
) -> dict[str, Any]:
    s_root = Path(sources_dir).resolve()
    if not s_root.is_dir():
        raise FileNotFoundError(f"Sources directory not found: {s_root}")

    slot_filter = set(slots) if slots else None
    candidates = [
        d for d in sorted(s_root.iterdir())
        if d.is_dir() and (not slot_filter or d.name in slot_filter)
    ]

    enc = SigLIP2OnnxEncoder(quant=quant)
    indexed: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    total_shots = 0
    t0 = time.perf_counter()

    for d in candidates:
        try:
            t_slot = time.perf_counter()
            res = index_video_slot(
                d,
                encoder=enc,
                force=force,
                quant=quant,
                min_shot_sec=min_shot_sec,
                max_shot_sec=max_shot_sec,
            )
            console.print(
                f"[dim]Indexed {d.name}: {res['shots_count']} shots ({round(time.perf_counter() - t_slot, 1)}s)[/dim]"
            )
            indexed.append(
                {
                    "slot": d.name,
                    "media_kind": res["media_kind"],
                    "shots_count": res["shots_count"],
                    "title": res.get("title", ""),
                }
            )
            total_shots += int(res["shots_count"])
        except FileNotFoundError:
            skipped.append({"slot": d.name, "reason": "no_media"})
        except Exception as exc:
            console.print(f"[yellow]⚠ Skipped {d.name}: {exc}[/yellow]")
            skipped.append({"slot": d.name, "reason": str(exc)})

    elapsed = round(time.perf_counter() - t0, 2)
    return {
        "sources_dir": str(s_root),
        "model_id": enc.model_id,
        "quant": enc.active_quant,
        "slots_indexed": len(indexed),
        "total_atomic_shots": total_shots,
        "elapsed_sec": elapsed,
        "slots": indexed,
        "skipped": skipped,
    }


def _clean_vietnamese_for_visual(text: str) -> str:
    s = re.sub(r"\[[^\]]+\]", " ", text or "")
    for rx in _FILLER_REGEXES:
        s = rx.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip(" ,.;:!?-")
    return s if len(s) >= 6 else re.sub(r"\s+", " ", (text or "").strip())


def _wants_portrait_or_speaker(text: str) -> bool:
    low = f" {(text or '').casefold()} "
    return any(cue in low for cue in _PORTRAIT_INTENT_CUES)


def build_vietnamese_visual_queries(
    spoken_text: str,
    visual_intent: str = "",
    required_objects: list[str] | None = None,
    search_queries: list[str] | None = None,
) -> dict[str, Any]:
    """
    Build weighted multilingual query parts for Vietnamese-first semantic shot retrieval.
    """
    cleaned_vi = _clean_vietnamese_for_visual(spoken_text)
    req_str = ", ".join(str(x).strip() for x in (required_objects or []) if str(x).strip())
    intent_str = re.sub(r"\s+", " ", (visual_intent or "").strip())
    vi_visual_desc = " ; ".join(x for x in (intent_str, req_str) if x).strip()
    en_qs = [str(q).strip() for q in (search_queries or []) if str(q).strip()]

    weighted_parts: list[tuple[str, float]] = []
    if vi_visual_desc and en_qs:
        weighted_parts.append((cleaned_vi, 0.40))
        weighted_parts.append((vi_visual_desc, 0.40))
        weighted_parts.append((" ; ".join(en_qs[:2]), 0.20))
    elif vi_visual_desc:
        weighted_parts.append((cleaned_vi, 0.48))
        weighted_parts.append((vi_visual_desc, 0.52))
    elif en_qs:
        weighted_parts.append((cleaned_vi, 0.65))
        weighted_parts.append((" ; ".join(en_qs[:2]), 0.35))
    else:
        weighted_parts.append((cleaned_vi, 1.0))

    return {
        "cleaned_vi": cleaned_vi,
        "vi_visual_desc": vi_visual_desc,
        "en_queries": en_qs[:2],
        "weighted_parts": [(q, w) for q, w in weighted_parts if q.strip()],
        "wants_portrait": _wants_portrait_or_speaker(f"{spoken_text} {visual_intent}"),
    }


def _encode_query_bundle(encoder: SigLIP2OnnxEncoder, bundle: dict[str, Any]) -> np.ndarray:
    parts = bundle["weighted_parts"]
    texts = [p[0] for p in parts]
    weights = np.asarray([p[1] for p in parts], dtype=np.float32)
    embs = encoder.encode_texts(texts)
    combined = np.sum(embs * weights[:, None], axis=0)
    return _l2_normalize(combined).astype(np.float32)


def _load_episode_shot_pool(
    sources_dir: Path,
    encoder: SigLIP2OnnxEncoder,
    *,
    slots: list[str] | None = None,
    quant: str = "int8",
) -> tuple[list[dict[str, Any]], np.ndarray]:
    s_root = Path(sources_dir).resolve()
    if not s_root.is_dir():
        raise FileNotFoundError(f"Sources directory not found: {s_root}")

    slot_filter = set(slots) if slots else None
    all_shots: list[dict[str, Any]] = []
    all_embs: list[np.ndarray] = []

    for d in sorted(s_root.iterdir()):
        if not d.is_dir():
            continue
        if slot_filter and d.name not in slot_filter:
            continue
        _assert_same_episode_scope(s_root, d)
        idx_p = d / "shot_index.json"
        emb_p = d / "shot_embeddings.npz"
        if not idx_p.is_file() or not emb_p.is_file():
            try:
                index_video_slot(d, encoder=encoder, quant=quant)
            except Exception:
                continue
        if not idx_p.is_file() or not emb_p.is_file():
            continue
        meta = json.loads(idx_p.read_text(encoding="utf-8"))
        with np.load(emb_p) as npz:
            mat = np.asarray(npz["embeddings"], dtype=np.float32)
        shots = meta.get("shots") or []
        if len(shots) == 0 or mat.shape[0] != len(shots):
            continue
        slot_title = str(meta.get("title") or "")
        slot_desc = str(meta.get("description") or "")
        slot_text_low = f"{d.name} {slot_title} {slot_desc}".casefold()
        for sh in shots:
            sh_copy = dict(sh)
            sh_copy["slot_title"] = slot_title
            sh_copy["slot_text_low"] = slot_text_low
            all_shots.append(sh_copy)
        all_embs.append(mat)

    if not all_shots:
        return [], np.zeros((0, 768), dtype=np.float32)
    return all_shots, np.concatenate(all_embs, axis=0)


def _rank_shots_for_query(
    query_vec: np.ndarray,
    query_text_low: str,
    wants_portrait: bool,
    all_shots: list[dict[str, Any]],
    emb_matrix: np.ndarray,
    *,
    top_k: int = 5,
    used_intervals: dict[str, list[tuple[float, float]]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    if len(all_shots) == 0:
        return [], None

    raw_sims = emb_matrix @ query_vec

    target_ev = _detect_brands(query_text_low, AUTO_EV_BRAND_TOKENS)
    target_tech = _detect_brands(query_text_low, TECH_BRAND_TOKENS)
    target_countries = _detect_countries(query_text_low)

    scored: list[dict[str, Any]] = []
    for i, sh in enumerate(all_shots):
        sim = float(raw_sims[i])
        adj = 0.0
        notes: list[str] = []

        slot_low = sh.get("slot_text_low", "")
        for b_map, t_brands in ((AUTO_EV_BRAND_TOKENS, target_ev), (TECH_BRAND_TOKENS, target_tech)):
            if t_brands:
                s_brands = _detect_brands(slot_low, b_map)
                if s_brands & t_brands:
                    adj += 0.025
                    notes.append("brand_match")
                elif s_brands:
                    adj -= 0.08
                    notes.append(f"brand_mismatch:{','.join(sorted(s_brands))}")

        if target_countries:
            s_ctry = _detect_countries(slot_low)
            if s_ctry & target_countries:
                adj += 0.015
                notes.append("country_match")
            elif s_ctry:
                adj -= 0.035
                notes.append(f"country_mismatch:{','.join(sorted(s_ctry))}")

        if float(sh.get("brightness_mean", 100.0)) < 18.0:
            adj -= 0.10
            notes.append("too_dark")
        if sh.get("media_kind") == "video" and float(sh.get("motion_score", 5.0)) < 2.0:
            adj -= 0.03
            notes.append("low_motion")
        if bool(sh.get("is_talking_head")) and not wants_portrait:
            adj -= 0.045
            notes.append("talking_head")
        if bool(sh.get("bottom_text_risk")):
            adj -= 0.025
            notes.append("bottom_text")
        if bool(sh.get("is_blurry")):
            adj -= 0.18
            notes.append("blurry")
        if bool(sh.get("is_shaky")):
            adj -= 0.20
            notes.append("shaky_camera")
        if bool(sh.get("has_black_bars")):
            adj -= 0.22
            notes.append("black_bars")

        src_path = str(sh.get("source_path") or "")
        s_t = float(sh.get("start", 0.0))
        e_t = float(sh.get("end", 0.0))
        already_used = False
        if used_intervals and src_path in used_intervals:
            for us, ue in used_intervals[src_path]:
                if min(e_t, ue) - max(s_t, us) > 0.4:
                    already_used = True
                    break

        scored.append(
            {
                "shot_id": sh["shot_id"],
                "slot": sh["slot"],
                "media_kind": sh["media_kind"],
                "source_path": src_path,
                "start": s_t,
                "end": e_t,
                "duration": float(sh.get("duration", 0.0)),
                "mid_sec": float(sh.get("mid_sec", 0.0)),
                "mid_frame_path": sh.get("mid_frame_path", ""),
                "slot_title": sh.get("slot_title", ""),
                "raw_cosine": round(sim, 4),
                "adjustment": round(adj, 4),
                "final_score": round(sim + adj, 4),
                "already_used": already_used,
                "is_talking_head": bool(sh.get("is_talking_head")),
                "bottom_text_risk": bool(sh.get("bottom_text_risk")),
                "is_blurry": bool(sh.get("is_blurry")),
                "is_shaky": bool(sh.get("is_shaky")),
                "has_black_bars": bool(sh.get("has_black_bars")),
                "motion_score": float(sh.get("motion_score", 0.0)),
                "brightness_mean": float(sh.get("brightness_mean", 0.0)),
                "notes": notes,
            }
        )

    scored.sort(key=lambda r: (r["final_score"], r["raw_cosine"]), reverse=True)
    top_candidates = scored[: max(1, int(top_k))]

    recommended: dict[str, Any] | None = None
    for cand in scored:
        if not cand["already_used"] and not (
            cand.get("is_blurry") or cand.get("is_shaky") or cand.get("has_black_bars")
        ):
            recommended = cand
            break
    if recommended is None:
        for cand in scored:
            if not cand["already_used"]:
                recommended = cand
                break
    if recommended is None and scored:
        recommended = scored[0]

    return top_candidates, recommended


def query_sources(
    sources_dir: Path,
    text: str,
    *,
    top_k: int = 5,
    slots: list[str] | None = None,
    quant: str = "int8",
    visual_intent: str = "",
) -> dict[str, Any]:
    enc = SigLIP2OnnxEncoder(quant=quant)
    all_shots, emb_matrix = _load_episode_shot_pool(sources_dir, enc, slots=slots, quant=quant)
    bundle = build_vietnamese_visual_queries(text, visual_intent=visual_intent)
    q_vec = _encode_query_bundle(enc, bundle)
    top_cands, rec = _rank_shots_for_query(
        q_vec,
        f"{text} {visual_intent}".casefold(),
        bundle["wants_portrait"],
        all_shots,
        emb_matrix,
        top_k=top_k,
    )
    return {
        "query": text,
        "cleaned_vi": bundle["cleaned_vi"],
        "pool_shots": len(all_shots),
        "recommended_shot": rec,
        "results": top_cands,
    }


def _extract_beats_from_plan(plan_path: Path, max_beats: int = 0) -> list[dict[str, Any]]:
    data = json.loads(plan_path.read_text(encoding="utf-8"))
    if isinstance(data.get("beats"), list) and data["beats"]:
        beats = []
        for idx, b in enumerate(data["beats"], 1):
            beats.append(
                {
                    "beat_num": int(b.get("shot_num") or idx),
                    "shot_id": str(b.get("shot_id") or f"beat_{idx:03d}"),
                    "scene_id": str(b.get("scene_id") or "scene_01"),
                    "spoken_text": str(b.get("spoken_text") or "").strip(),
                    "visual_intent": str(b.get("visual_intent") or "").strip(),
                    "required_objects": b.get("required_objects") or [],
                    "search_queries": b.get("search_queries") or [],
                }
            )
        return beats[:max_beats] if max_beats > 0 else beats

    scenes = data.get("scenes") or []
    if not scenes:
        raise ValueError(f"No 'beats' or 'scenes' found in {plan_path}")

    from shot_asset_hunter import _is_cjk, split_narration_to_beats

    speed = float(data.get("speed") or 1.0)
    beats_out: list[dict[str, Any]] = []
    num = 0
    for s_idx, sc in enumerate(scenes, 1):
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        narr = str(sc.get("narration") or "").strip()
        vis_intent = str(sc.get("visual_intent") or "").strip()
        exp_qs = sc.get("search_queries") or []
        chunks = split_narration_to_beats(narr, is_cjk=_is_cjk(narr), max_beat_sec=5.5, speed=speed)
        if not chunks and narr:
            chunks = [narr]
        for b_idx, ch in enumerate(chunks, 1):
            num += 1
            beats_out.append(
                {
                    "beat_num": num,
                    "shot_id": f"{sid}__b{b_idx:02d}",
                    "scene_id": sid,
                    "spoken_text": ch,
                    "visual_intent": vis_intent if b_idx == 1 else "",
                    "required_objects": [],
                    "search_queries": exp_qs if b_idx == 1 else [],
                }
            )
            if max_beats > 0 and len(beats_out) >= max_beats:
                return beats_out
    return beats_out


def render_candidate_sheets(
    matches: list[dict[str, Any]],
    out_dir: Path,
    *,
    per_page: int = 4,
) -> list[str]:
    """Render visual candidate sheets (4 beats/page, Top-3 thumbnails per beat) with Vietnamese fonts."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    if not matches:
        return []

    page_w = 1600
    margin = 24
    thumb_w, thumb_h = 460, 259
    row_h = 370
    header_h = 54
    sheet_paths: list[str] = []

    pages = [matches[i : i + per_page] for i in range(0, len(matches), per_page)]
    for p_idx, page_items in enumerate(pages, 1):
        canvas_h = header_h + len(page_items) * row_h + margin
        canvas = Image.new("RGB", (page_w, canvas_h), (18, 22, 28))
        dr = ImageDraw.Draw(canvas)
        title_txt = f"SIGLIP2 CANDIDATE SHOTS — PAGE {p_idx}/{len(pages)}"
        dr.rectangle([0, 0, page_w, header_h], fill=(28, 34, 44))
        dr.text((margin, 14), title_txt, font=_load_pil_font(22, bold=True, text=title_txt), fill=(255, 218, 90))

        for r_idx, item in enumerate(page_items):
            y0 = header_h + r_idx * row_h + 10
            dr.rounded_rectangle([margin, y0, page_w - margin, y0 + row_h - 16], radius=10, fill=(28, 33, 42), outline=(62, 74, 92), width=1)
            beat_hdr = f"#{item['beat_num']:02d} [{item['shot_id']}]  |  Clean VI: {_clip_label(item['cleaned_vi'], 72)}"
            dr.text((margin + 14, y0 + 10), beat_hdr, font=_load_pil_font(17, bold=True, text=beat_hdr), fill=(120, 210, 255))

            voice_lines = _wrap_text_lines(f"Thoại: {item['spoken_text']}", max_chars=125, max_lines=2)
            for l_i, ln in enumerate(voice_lines):
                dr.text((margin + 14, y0 + 36 + l_i * 22), ln, font=_load_pil_font(16, bold=False, text=ln), fill=(235, 240, 246))

            cands = (item.get("candidates") or [])[:3]
            rec_id = (item.get("recommended_shot") or {}).get("shot_id", "")
            for c_i, cand in enumerate(cands):
                cx = margin + 14 + c_i * (thumb_w + 36)
                cy = y0 + 86
                is_rec = cand.get("shot_id") == rec_id
                border_col = (72, 214, 128) if is_rec else (90, 102, 120)
                border_w = 3 if is_rec else 1

                fp = Path(str(cand.get("mid_frame_path") or ""))
                if fp.is_file():
                    try:
                        with Image.open(fp) as im:
                            thumb = im.convert("RGB").resize((thumb_w, thumb_h), Image.Resampling.LANCZOS)
                        canvas.paste(thumb, (cx, cy))
                    except Exception:
                        dr.rectangle([cx, cy, cx + thumb_w, cy + thumb_h], fill=(45, 45, 52))
                else:
                    dr.rectangle([cx, cy, cx + thumb_w, cy + thumb_h], fill=(45, 45, 52))
                dr.rectangle([cx, cy, cx + thumb_w, cy + thumb_h], outline=border_col, width=border_w)

                flags = []
                if cand.get("is_talking_head"):
                    flags.append("TH")
                if cand.get("bottom_text_risk"):
                    flags.append("SUB")
                if cand.get("is_shaky"):
                    flags.append("SHAKY")
                if cand.get("is_blurry"):
                    flags.append("BLUR")
                if cand.get("has_black_bars"):
                    flags.append("BARS")
                if cand.get("media_kind") == "video" and float(cand.get("motion_score", 5.0)) < 2.0:
                    flags.append("STATIC")
                if cand.get("already_used"):
                    flags.append("USED")
                flag_txt = f" [{'|'.join(flags)}]" if flags else ""
                tag = "★ REC" if is_rec else f"#{c_i + 1}"
                cap = f"{tag} {cand['slot']} ({cand['start']:.1f}-{cand['end']:.1f}s) | {cand['final_score']:.3f}{flag_txt}"
                dr.rectangle([cx, cy + thumb_h - 26, cx + thumb_w, cy + thumb_h], fill=(12, 16, 22))
                dr.text((cx + 8, cy + thumb_h - 22), _clip_label(cap, 60), font=_load_pil_font(14, bold=is_rec, text=cap), fill=(110, 240, 155) if is_rec else (240, 240, 240))

        out_jpg = out_dir / f"matches_p{p_idx:02d}.jpg"
        canvas.save(out_jpg, format="JPEG", quality=88)
        sheet_paths.append(str(out_jpg.resolve()))
    return sheet_paths


def match_plan_to_sources(
    plan_path: Path,
    sources_dir: Path,
    *,
    out_path: Path | None = None,
    top_k: int = 5,
    max_beats: int = 0,
    slots: list[str] | None = None,
    quant: str = "int8",
    render_sheets: bool = False,
    sheets_dir: Path | None = None,
) -> dict[str, Any]:
    plan_p = Path(plan_path).resolve()
    src_p = Path(sources_dir).resolve()
    _assert_same_episode_scope(plan_p, src_p)

    enc = SigLIP2OnnxEncoder(quant=quant)
    all_shots, emb_matrix = _load_episode_shot_pool(src_p, enc, slots=slots, quant=quant)
    beats = _extract_beats_from_plan(plan_p, max_beats=max_beats)

    used_intervals: dict[str, list[tuple[float, float]]] = {}
    matched_beats: list[dict[str, Any]] = []

    for b in beats:
        bundle = build_vietnamese_visual_queries(
            b["spoken_text"],
            visual_intent=b.get("visual_intent", ""),
            required_objects=b.get("required_objects"),
            search_queries=b.get("search_queries"),
        )
        q_vec = _encode_query_bundle(enc, bundle)
        q_low = f"{b['spoken_text']} {b.get('visual_intent', '')}".casefold()
        top_cands, rec = _rank_shots_for_query(
            q_vec,
            q_low,
            bundle["wants_portrait"],
            all_shots,
            emb_matrix,
            top_k=top_k,
            used_intervals=used_intervals,
        )
        if rec is not None:
            sp = rec["source_path"]
            used_intervals.setdefault(sp, []).append((float(rec["start"]), float(rec["end"])))
        matched_beats.append(
            {
                **b,
                "cleaned_vi": bundle["cleaned_vi"],
                "wants_portrait": bundle["wants_portrait"],
                "recommended_shot": rec,
                "candidates": top_cands,
            }
        )

    sheet_paths: list[str] = []
    if render_sheets:
        s_dir = Path(sheets_dir) if sheets_dir else (out_path.parent / "candidate_sheets" if out_path else plan_p.parent / "candidate_sheets")
        sheet_paths = render_candidate_sheets(matched_beats, s_dir, per_page=4)

    result = {
        "schema_version": SCHEMA_VERSION,
        "plan_path": str(plan_p),
        "sources_dir": str(src_p),
        "model_id": enc.model_id,
        "quant": enc.active_quant,
        "pool_shots": len(all_shots),
        "beats_matched": len(matched_beats),
        "candidate_sheets": sheet_paths,
        "matches": matched_beats,
    }
    if out_path is not None:
        out_p = Path(out_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Multilingual SigLIP 2 ONNX Shot Indexer & Visual Matcher")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_iv = sub.add_parser("index-video", help="Index one source slot directory into atomic shots")
    p_iv.add_argument("--source-dir", "--video", dest="source_dir", required=True, help="Source slot dir or video path")
    p_iv.add_argument("--force", action="store_true")
    p_iv.add_argument("--quant", default="int8", choices=["int8", "fp32"])
    p_iv.add_argument("--min-shot-sec", type=float, default=1.2)
    p_iv.add_argument("--max-shot-sec", type=float, default=10.0)

    p_is = sub.add_parser("index-sources", help="Index all source slots under an episode's sources/ directory")
    p_is.add_argument("--sources-dir", required=True)
    p_is.add_argument("--slots", nargs="*", default=None)
    p_is.add_argument("--force", action="store_true")
    p_is.add_argument("--quant", default="int8", choices=["int8", "fp32"])
    p_is.add_argument("--min-shot-sec", type=float, default=1.2)
    p_is.add_argument("--max-shot-sec", type=float, default=10.0)

    p_q = sub.add_parser("query", help="Search atomic shots with a Vietnamese (or any language) text query")
    p_q.add_argument("--sources-dir", required=True)
    p_q.add_argument("--text", required=True)
    p_q.add_argument("--visual-intent", default="")
    p_q.add_argument("--top-k", type=int, default=5)
    p_q.add_argument("--slots", nargs="*", default=None)
    p_q.add_argument("--quant", default="int8", choices=["int8", "fp32"])
    p_q.add_argument("--out", default="")

    p_mp = sub.add_parser("match-plan", help="Match beats/scenes in shot_sheet.json or script_plan.json against episode sources")
    p_mp.add_argument("--plan", required=True)
    p_mp.add_argument("--sources-dir", required=True)
    p_mp.add_argument("--out", required=True)
    p_mp.add_argument("--top-k", type=int, default=5)
    p_mp.add_argument("--max-beats", type=int, default=0)
    p_mp.add_argument("--slots", nargs="*", default=None)
    p_mp.add_argument("--quant", default="int8", choices=["int8", "fp32"])
    p_mp.add_argument("--render-sheets", action="store_true")
    p_mp.add_argument("--sheets-dir", default="")

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    if args.cmd == "index-video":
        target = Path(args.source_dir)
        slot_dir = target.parent if target.is_file() else target
        res = index_video_slot(
            slot_dir,
            force=bool(args.force),
            quant=args.quant,
            min_shot_sec=args.min_shot_sec,
            max_shot_sec=args.max_shot_sec,
        )
        print(json.dumps({k: v for k, v in res.items() if k != "shots"}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "index-sources":
        res = index_sources_dir(
            Path(args.sources_dir),
            slots=args.slots,
            force=bool(args.force),
            quant=args.quant,
            min_shot_sec=args.min_shot_sec,
            max_shot_sec=args.max_shot_sec,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "query":
        res = query_sources(
            Path(args.sources_dir),
            args.text,
            top_k=args.top_k,
            slots=args.slots,
            quant=args.quant,
            visual_intent=args.visual_intent,
        )
        txt = json.dumps(res, ensure_ascii=False, indent=2)
        if args.out:
            Path(args.out).write_text(txt, encoding="utf-8")
        print(txt)
        return 0

    if args.cmd == "match-plan":
        res = match_plan_to_sources(
            Path(args.plan),
            Path(args.sources_dir),
            out_path=Path(args.out),
            top_k=args.top_k,
            max_beats=args.max_beats,
            slots=args.slots,
            quant=args.quant,
            render_sheets=bool(args.render_sheets),
            sheets_dir=Path(args.sheets_dir) if args.sheets_dir else None,
        )
        summary = {
            "plan_path": res["plan_path"],
            "pool_shots": res["pool_shots"],
            "beats_matched": res["beats_matched"],
            "candidate_sheets": res["candidate_sheets"],
            "out": str(Path(args.out).resolve()),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
