#!/usr/bin/env python3
"""
Smart Scene Detection, Dead-Air Trim & Auto-Reframe 9:16 Engine (`smart_editor.py`)

Provides three local-first, offline capabilities integrated into `media_ingest.py`
and `video_builder.py`:
  1. `detect_scenes` & `extract_scene_aware_keyframes`:
     Uses PySceneDetect (`ContentDetector`) to find real visual shot boundaries
     instead of blind uniform sampling, extracting clean mid-scene keyframes.
  2. `compute_smart_reframe_crop`:
     Computes a stable 9:16 (or target aspect) FFmpeg `crop=...` window using
     OpenCV face Haar cascades + Sobel/motion saliency median tracking.
  3. `auto_trim_silence`:
     Trims silent/dead-air segments using `auto-editor` (with pure FFmpeg
     `silencedetect` fallback) while enforcing `project_isolation.py`.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from rich.console import Console

console = Console()


def _probe_video_basic(video_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration = float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0)
    width = int(v_stream.get("width") or 0)
    height = int(v_stream.get("height") or 0)
    fps_raw = str(v_stream.get("avg_frame_rate") or v_stream.get("r_frame_rate") or "30/1")
    fps = 30.0
    if "/" in fps_raw:
        num, den = fps_raw.split("/", 1)
        try:
            d_val = float(den)
            if d_val > 0:
                fps = float(num) / d_val
        except ValueError:
            pass
    else:
        try:
            fps = float(fps_raw)
        except ValueError:
            pass
    return {
        "duration": duration,
        "width": width,
        "height": height,
        "fps": fps if fps > 0 else 30.0,
        "has_audio": a_stream is not None,
    }


def _edge_ncc(a: np.ndarray, b: np.ndarray) -> float:
    a0 = a - float(np.mean(a))
    b0 = b - float(np.mean(b))
    denom = float(np.linalg.norm(a0) * np.linalg.norm(b0))
    return float(np.sum(a0 * b0) / denom) if denom > 1e-6 else 1.0


def refine_scenes_with_dissolve_scan(
    video_path: Path,
    scenes: list[dict[str, Any]],
    *,
    min_scene_len_sec: float = 0.8,
    scan_fps: int = 5,
) -> list[dict[str, Any]]:
    """
    Split or trim PySceneDetect intervals around gradual cross-dissolves, wipes,
    whip-blurs, and fades to black (`luma < 18`) using a fast 5fps `96x54` scan
    combining Sobel edge NCC and monotonic alpha-blend detection.
    """
    if not scenes:
        return scenes
    vp = Path(video_path).resolve()
    if not vp.is_file():
        return scenes

    w, h = 96, 54
    frame_bytes = w * h * 3
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                str(vp),
                "-vf",
                f"fps={scan_fps},scale={w}:{h}",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=180,
        )
    except Exception:
        return scenes

    nf = len(proc.stdout) // frame_bytes
    if nf < 6:
        return scenes

    frames = np.frombuffer(proc.stdout[: nf * frame_bytes], dtype=np.uint8).reshape((nf, h, w, 3))
    grays: list[np.ndarray] = []
    edges: list[np.ndarray] = []
    lumas = np.zeros(nf, dtype=np.float32)

    for i in range(nf):
        g = cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY).astype(np.float32)
        grays.append(g)
        lumas[i] = float(np.mean(g))
        gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
        gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
        edges.append(cv2.magnitude(gx, gy))

    m1_arr = np.zeros(nf, dtype=np.float32)
    m4_arr = np.zeros(nf, dtype=np.float32)
    mono_arr = np.zeros(nf, dtype=np.float32)
    encc1_arr = np.ones(nf, dtype=np.float32)
    encc4_arr = np.ones(nf, dtype=np.float32)

    for i in range(1, nf):
        m1_arr[i] = float(np.mean(np.abs(grays[i] - grays[i - 1])))
        encc1_arr[i] = _edge_ncc(edges[i - 1], edges[i])
    for i in range(4, nf):
        dt = np.abs(grays[i] - grays[i - 4])
        ss = sum(np.abs(grays[i - k] - grays[i - k - 1]) for k in range(4))
        m4_arr[i] = float(np.mean(dt))
        mono_arr[i] = float(np.sum(dt) / (np.sum(ss) + 1e-6))
        encc4_arr[i] = _edge_ncc(edges[i - 4], edges[i])

    bad_frames: set[int] = set()
    for i in range(nf):
        if lumas[i] < 18.0:
            bad_frames.add(i)
            continue
        w0, w1 = max(1, i - 15), min(nf, i + 16)
        base_m1 = max(2.5, float(np.median(m1_arr[w0:w1])))

        if i >= 1:
            if m1_arr[i] > 26.0 or (m1_arr[i] > max(12.0, 2.4 * base_m1) and encc1_arr[i] < 0.35):
                bad_frames.add(i)
                continue

        if i >= 4:
            is_dissolve_edge = m4_arr[i] >= 17.5 and mono_arr[i] >= 0.72 and encc4_arr[i] < 0.48
            is_sustained_blend = (
                m4_arr[i] >= 18.0
                and mono_arr[i] >= 0.83
                and mono_arr[i - 1] >= 0.81
                and encc4_arr[i] < 0.68
            )
            if is_dissolve_edge or is_sustained_blend:
                for k in range(i - 3, i + 1):
                    bad_frames.add(k)

    if not bad_frames:
        return scenes

    min_len = max(0.4, float(min_scene_len_sec))
    refined: list[dict[str, Any]] = []
    for sc in scenes:
        s0 = max(0.0, float(sc.get("start", 0.0)))
        e0 = max(s0, float(sc.get("end", 0.0)))
        if e0 - s0 < min_len:
            continue
        i_start = max(0, int(np.floor(s0 * scan_fps)))
        i_end = min(nf - 1, int(np.ceil(e0 * scan_fps)))
        cur_s = s0
        for idx in range(i_start, i_end + 1):
            if idx in bad_frames:
                t_bad = idx / float(scan_fps)
                seg_e = round(t_bad - 0.35, 3)
                if seg_e - cur_s >= min_len:
                    dur = round(seg_e - cur_s, 3)
                    refined.append(
                        {
                            "index": len(refined) + 1,
                            "start": round(cur_s, 3),
                            "end": seg_e,
                            "duration": dur,
                            "mid": round(cur_s + dur * 0.5, 3),
                        }
                    )
                cur_s = max(cur_s, round(t_bad + 0.40, 3))
        if e0 - cur_s >= min_len:
            dur = round(e0 - cur_s, 3)
            refined.append(
                {
                    "index": len(refined) + 1,
                    "start": round(cur_s, 3),
                    "end": round(e0, 3),
                    "duration": dur,
                    "mid": round(cur_s + dur * 0.5, 3),
                }
            )

    return refined if refined else scenes


def detect_scenes(
    video_path: Path,
    threshold: float = 27.0,
    min_scene_len_sec: float = 0.8,
    detect_dissolves: bool = True,
) -> list[dict[str, Any]]:
    """
    Detect shot boundaries via PySceneDetect ContentDetector + 5fps cross-dissolve / fade refiner.
    Always returns at least one scene `[0.0, duration]` if the video is valid.
    """
    from scenedetect import ContentDetector, SceneManager, open_video

    vp = Path(video_path).resolve()
    if not vp.exists():
        raise FileNotFoundError(f"Video not found: {vp}")

    info = _probe_video_basic(vp)
    total_dur = max(0.0, float(info["duration"]))
    fps = max(1.0, float(info["fps"]))

    video = open_video(str(vp))
    scene_manager = SceneManager()
    min_frames = max(1, int(round(fps * max(0.1, float(min_scene_len_sec)))))
    scene_manager.add_detector(ContentDetector(threshold=float(threshold), min_scene_len=min_frames))
    scene_manager.detect_scenes(video)
    raw_scenes = scene_manager.get_scene_list()

    if not raw_scenes:
        if total_dur <= 0:
            return []
        return [
            {
                "index": 1,
                "start": 0.0,
                "end": round(total_dur, 3),
                "duration": round(total_dur, 3),
                "mid": round(total_dur / 2.0, 3),
            }
        ]

    scenes: list[dict[str, Any]] = []
    for idx, (start_tc, end_tc) in enumerate(raw_scenes, 1):
        s_sec = float(start_tc.seconds)
        e_sec = float(end_tc.seconds)
        if e_sec <= s_sec:
            continue
        dur = e_sec - s_sec
        scenes.append(
            {
                "index": idx,
                "start": round(s_sec, 3),
                "end": round(e_sec, 3),
                "duration": round(dur, 3),
                "mid": round(s_sec + dur * 0.5, 3),
            }
        )
    if not scenes and total_dur > 0:
        scenes.append(
            {
                "index": 1,
                "start": 0.0,
                "end": round(total_dur, 3),
                "duration": round(total_dur, 3),
                "mid": round(total_dur / 2.0, 3),
            }
        )
    if detect_dissolves and scenes:
        scenes = refine_scenes_with_dissolve_scan(
            vp,
            scenes,
            min_scene_len_sec=min_scene_len_sec,
        )
    return scenes


def extract_scene_aware_keyframes(
    video_path: Path,
    duration: float,
    frames_dir: Path,
    max_frames: int = 12,
    threshold: float = 27.0,
    min_scene_len_sec: float = 0.8,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Detect scenes and extract crisp mid-scene keyframes (avoiding transition blur).
    Returns `(extracted_frames, detected_scenes)`.
    """
    vp = Path(video_path).resolve()
    frames_dir = Path(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)

    detected_scenes = detect_scenes(
        vp,
        threshold=threshold,
        min_scene_len_sec=min_scene_len_sec,
    )
    if not detected_scenes:
        return [], []

    # Prefer scenes >= 1.0s when selecting representative frames
    eligible = [s for s in detected_scenes if float(s["duration"]) >= 1.0]
    pool = eligible if eligible else detected_scenes

    cap_n = max(1, int(max_frames))
    if len(pool) <= cap_n:
        selected = pool
    else:
        idxs = np.linspace(0, len(pool) - 1, num=cap_n, dtype=int)
        seen: set[int] = set()
        selected = []
        for i in idxs:
            ii = int(i)
            if ii not in seen:
                seen.add(ii)
                selected.append(pool[ii])

    extracted: list[dict[str, Any]] = []
    for k_idx, sc in enumerate(selected, 1):
        ts = float(sc["mid"])
        if duration > 0:
            ts = max(0.0, min(ts, max(0.0, float(duration) - 0.05)))
        out_jpg = frames_dir / f"scene_{k_idx:02d}_{int(round(ts))}s.jpg"
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            f"{ts:.3f}",
            "-i",
            str(vp),
            "-frames:v",
            "1",
            "-vf",
            "scale='min(720,iw)':-2",
            "-q:v",
            "4",
            str(out_jpg),
        ]
        subprocess.run(cmd, capture_output=True, check=False)
        if out_jpg.exists():
            extracted.append(
                {
                    "index": k_idx,
                    "scene_index": int(sc["index"]),
                    "scene_start": float(sc["start"]),
                    "scene_end": float(sc["end"]),
                    "timestamp_sec": round(ts, 2),
                    "path": str(out_jpg.resolve()),
                }
            )
    return extracted, detected_scenes


def _even_int(val: float, minimum: int = 2, maximum: int | None = None) -> int:
    v = int(round(val))
    if v % 2 != 0:
        v -= 1
    v = max(minimum, v)
    if maximum is not None:
        max_even = maximum if maximum % 2 == 0 else maximum - 1
        v = min(v, max(minimum, max_even))
    return v


def compute_smart_reframe_crop(
    video_path: Path,
    start: float = 0.0,
    end: float | None = None,
    target_w: int = 1080,
    target_h: int = 1920,
    sample_count: int = 7,
) -> dict[str, Any]:
    """
    Computes a stable FFmpeg `crop=w:h:x:y` expression for reframing landscape video
    to vertical (or another target aspect ratio) using:
      1) OpenCV frontal + profile face Haar cascades (largest face center)
      2) Sobel edge + inter-frame motion saliency centroid fallback
      3) Center fallback if video frames lack clear features
    """
    vp = Path(video_path).resolve()
    if not vp.exists():
        raise FileNotFoundError(f"Video not found: {vp}")

    info = _probe_video_basic(vp)
    iw = int(info["width"])
    ih = int(info["height"])
    total_dur = max(0.1, float(info["duration"]))
    fps = max(1.0, float(info["fps"]))

    if iw <= 0 or ih <= 0:
        raise ValueError(f"Invalid video dimensions for {vp}: {iw}x{ih}")

    target_aspect = float(target_w) / max(1.0, float(target_h))
    src_aspect = float(iw) / max(1.0, float(ih))

    if abs(src_aspect - target_aspect) < 0.03:
        return {
            "crop_expr": f"crop={_even_int(iw, 2, iw)}:{_even_int(ih, 2, ih)}:0:0",
            "cx_ratio": 0.5,
            "cy_ratio": 0.5,
            "method": "center",
            "faces_detected": 0,
            "src_size": [iw, ih],
            "crop_size": [_even_int(iw, 2, iw), _even_int(ih, 2, ih)],
        }

    if src_aspect > target_aspect:
        # Landscape -> vertical crop (full height, narrowed width)
        crop_h = _even_int(ih, 2, ih)
        crop_w = _even_int(crop_h * target_aspect, 2, iw)
    else:
        # Narrower than target -> full width, shortened height
        crop_w = _even_int(iw, 2, iw)
        crop_h = _even_int(crop_w / target_aspect, 2, ih)

    t_start = max(0.0, float(start))
    t_end = total_dur if end is None else min(total_dur, max(t_start + 0.1, float(end)))
    n_samples = max(1, int(sample_count))
    timestamps = (
        [0.5 * (t_start + t_end)]
        if n_samples == 1
        else list(np.linspace(t_start + 0.05, max(t_start + 0.05, t_end - 0.05), num=n_samples))
    )

    frontal_xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    profile_xml = Path(cv2.data.haarcascades) / "haarcascade_profileface.xml"
    frontal_cascade = cv2.CascadeClassifier(str(frontal_xml)) if frontal_xml.exists() else None
    profile_cascade = cv2.CascadeClassifier(str(profile_xml)) if profile_xml.exists() else None

    face_cx_ratios: list[float] = []
    face_cy_ratios: list[float] = []
    saliency_cx_ratios: list[float] = []
    saliency_cy_ratios: list[float] = []
    faces_total = 0

    cap = cv2.VideoCapture(str(vp))
    prev_small_gray: np.ndarray | None = None
    try:
        for ts in timestamps:
            frame_idx = max(0, int(round(ts * fps)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue

            fh, fw = frame.shape[:2]
            det_scale = min(1.0, 640.0 / max(1, fw))
            dw = max(64, int(round(fw * det_scale)))
            dh = max(64, int(round(fh * det_scale)))
            small = cv2.resize(frame, (dw, dh), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

            # Tier 1: Face detection (frontal then profile)
            faces_list: list[tuple[int, int, int, int]] = []
            if frontal_cascade is not None and not frontal_cascade.empty():
                det = frontal_cascade.detectMultiScale(
                    gray, scaleFactor=1.12, minNeighbors=5, minSize=(24, 24)
                )
                if len(det) > 0:
                    faces_list.extend((int(x), int(y), int(w), int(h)) for x, y, w, h in det)
            if not faces_list and profile_cascade is not None and not profile_cascade.empty():
                det_p = profile_cascade.detectMultiScale(
                    gray, scaleFactor=1.12, minNeighbors=5, minSize=(24, 24)
                )
                if len(det_p) > 0:
                    faces_list.extend((int(x), int(y), int(w), int(h)) for x, y, w, h in det_p)

            if faces_list:
                faces_total += len(faces_list)
                fx, fy, fbw, fbh = max(faces_list, key=lambda b: b[2] * b[3])
                face_cx_ratios.append((fx + fbw * 0.5) / float(dw))
                face_cy_ratios.append((fy + fbh * 0.5) / float(dh))
                prev_small_gray = gray
                continue

            # Tier 2: Sobel edge energy + inter-frame motion energy
            gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
            gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
            edge_energy = cv2.magnitude(gx, gy)
            if prev_small_gray is not None and prev_small_gray.shape == gray.shape:
                motion = cv2.absdiff(gray, prev_small_gray).astype(np.float32)
                saliency = edge_energy * 0.65 + motion * 1.4
            else:
                saliency = edge_energy
            prev_small_gray = gray

            total_mass = float(np.sum(saliency))
            if total_mass > 1e-3:
                # Suppress extreme edge noise using threshold at 70th percentile
                thresh = float(np.percentile(saliency, 70))
                mask = np.where(saliency >= thresh, saliency, 0.0)
                mask_sum = float(np.sum(mask))
                if mask_sum > 1e-3:
                    xs = np.arange(dw, dtype=np.float32)[None, :]
                    ys = np.arange(dh, dtype=np.float32)[:, None]
                    cx_r = float(np.sum(mask * xs) / mask_sum) / float(dw)
                    cy_r = float(np.sum(mask * ys) / mask_sum) / float(dh)
                    saliency_cx_ratios.append(cx_r)
                    saliency_cy_ratios.append(cy_r)
    finally:
        cap.release()

    if face_cx_ratios:
        cx_ratio = float(np.median(face_cx_ratios))
        cy_ratio = float(np.median(face_cy_ratios))
        method = "face"
    elif saliency_cx_ratios:
        cx_ratio = float(np.median(saliency_cx_ratios))
        cy_ratio = float(np.median(saliency_cy_ratios))
        method = "saliency"
    else:
        cx_ratio = 0.5
        cy_ratio = 0.5
        method = "center"

    cx_ratio = max(0.0, min(1.0, cx_ratio))
    cy_ratio = max(0.0, min(1.0, cy_ratio))

    cx_px = cx_ratio * float(iw)
    cy_px = cy_ratio * float(ih)
    x0 = max(0, min(iw - crop_w, int(round(cx_px - crop_w * 0.5))))
    y0 = max(0, min(ih - crop_h, int(round(cy_px - crop_h * 0.5))))

    return {
        "crop_expr": f"crop={crop_w}:{crop_h}:{x0}:{y0}",
        "cx_ratio": round(cx_ratio, 4),
        "cy_ratio": round(cy_ratio, 4),
        "method": method,
        "faces_detected": int(faces_total),
        "src_size": [iw, ih],
        "crop_size": [crop_w, crop_h],
        "offset": [x0, y0],
    }


def _find_auto_editor_exe() -> str | None:
    venv_exe = Path(sys.executable).parent / "auto-editor.exe"
    if venv_exe.exists():
        return str(venv_exe)
    venv_bin = Path(sys.executable).parent / "auto-editor"
    if venv_bin.exists():
        return str(venv_bin)
    return shutil.which("auto-editor")


def _ffmpeg_silence_trim_fallback(
    video_path: Path,
    out_path: Path,
    margin_sec: float,
    silent_threshold: float,
    duration: float,
) -> None:
    """Pure FFmpeg silencedetect + trim/atrim fallback if auto-editor fails."""
    db_thresh = -30.0 if silent_threshold <= 0.0 else max(-60.0, min(-10.0, 20.0 * float(np.log10(silent_threshold))))
    detect_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-i",
        str(video_path),
        "-af",
        f"silencedetect=noise={db_thresh:.1f}dB:d=0.35",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(detect_cmd, capture_output=True, text=True, check=False)
    stderr = res.stderr or ""

    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in stderr.splitlines():
        m_st = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_st:
            cur_start = float(m_st.group(1))
            continue
        m_en = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_en and cur_start is not None:
            silences.append((cur_start, float(m_en.group(1))))
            cur_start = None
    if cur_start is not None and duration > cur_start:
        silences.append((cur_start, duration))

    if not silences:
        shutil.copy2(video_path, out_path)
        return

    # Invert silences (with margin) to active speech intervals
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s_st, s_en in silences:
        seg_end = min(duration, s_st + margin_sec)
        if seg_end > cursor + 0.15:
            keep.append((cursor, seg_end))
        cursor = max(cursor, s_en - margin_sec)
    if duration > cursor + 0.15:
        keep.append((cursor, duration))

    if not keep or (len(keep) == 1 and keep[0][0] <= 0.05 and keep[0][1] >= duration - 0.05):
        shutil.copy2(video_path, out_path)
        return

    info = _probe_video_basic(video_path)
    has_audio = bool(info["has_audio"])

    filter_parts: list[str] = []
    concat_inputs: list[str] = []
    for idx, (st, en) in enumerate(keep):
        filter_parts.append(f"[0:v]trim=start={st:.3f}:end={en:.3f},setpts=PTS-STARTPTS[v{idx}]")
        if has_audio:
            filter_parts.append(f"[0:a]atrim=start={st:.3f}:end={en:.3f},asetpts=PTS-STARTPTS[a{idx}]")
            concat_inputs.append(f"[v{idx}][a{idx}]")
        else:
            concat_inputs.append(f"[v{idx}]")

    if has_audio:
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(keep)}:v=1:a=1[vout][aout]")
        maps = ["-map", "[vout]", "-map", "[aout]", "-c:a", "aac", "-b:a", "160k"]
    else:
        filter_parts.append(f"{''.join(concat_inputs)}concat=n={len(keep)}:v=1:a=0[vout]")
        maps = ["-map", "[vout]", "-an"]

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as tf:
        tf.write(";\n".join(filter_parts))
        script_path = Path(tf.name)

    try:
        from hw_accel import run_ffmpeg_encoded, video_encode_args

        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(video_path),
                "-filter_complex_script",
                str(script_path),
                *maps,
                *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                str(out_path),
            ],
            check=True,
        )
    finally:
        script_path.unlink(missing_ok=True)


def auto_trim_silence(
    video_path: Path,
    out_path: Path,
    margin: str = "0.15sec",
    silent_threshold: float = 0.04,
    episode_root: Path | None = None,
) -> dict[str, Any]:
    """
    Trims dead-air/silent intervals from `video_path` into `out_path` using `auto-editor`
    (falling back to FFmpeg `silencedetect` if needed).
    Enforces `project_isolation.check_media_path_in_episode` when `episode_root` is provided
    or when `video_path` resides under `runs/`.
    """
    from project_isolation import RUNS_DIR, _is_subpath, check_media_path_in_episode, resolve_episode_root

    in_p = Path(video_path).resolve()
    out_p = Path(out_path).resolve()
    if not in_p.exists():
        raise FileNotFoundError(f"Input video not found: {in_p}")

    enforced_root: Path | None = episode_root.resolve() if episode_root is not None else None
    if enforced_root is None and _is_subpath(in_p, RUNS_DIR):
        enforced_root = resolve_episode_root(in_p)

    if enforced_root is not None:
        ok_in, reason_in = check_media_path_in_episode(in_p, enforced_root, allow_shared_assets=False)
        if not ok_in:
            raise RuntimeError(f"[smart_editor] BLOCKED cross-project input: {reason_in}")
        ok_out, reason_out = check_media_path_in_episode(out_p, enforced_root, allow_shared_assets=False)
        if not ok_out:
            raise RuntimeError(f"[smart_editor] BLOCKED cross-project output: {reason_out}")

    out_p.parent.mkdir(parents=True, exist_ok=True)
    in_info = _probe_video_basic(in_p)
    in_dur = float(in_info["duration"])

    m_num = re.search(r"([0-9]+(?:\.[0-9]+)?)", str(margin))
    margin_sec = float(m_num.group(1)) if m_num else 0.15

    backend = "auto-editor"
    ae_exe = _find_auto_editor_exe()
    tmp_out = out_p.with_name(f".{out_p.stem}.trim_tmp{out_p.suffix or '.mp4'}")
    tmp_out.unlink(missing_ok=True)

    ran_ok = False
    if ae_exe:
        edit_expr = f"audio:threshold={float(silent_threshold):.4f}"
        cmd = [
            ae_exe,
            str(in_p),
            "--edit",
            edit_expr,
            "--margin",
            str(margin),
            "-o",
            str(tmp_out),
            "--no-open",
            "-q",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode == 0 and tmp_out.exists() and tmp_out.stat().st_size > 1024:
            ran_ok = True

    if not ran_ok:
        backend = "ffmpeg_fallback"
        tmp_out.unlink(missing_ok=True)
        _ffmpeg_silence_trim_fallback(
            in_p,
            tmp_out,
            margin_sec=margin_sec,
            silent_threshold=float(silent_threshold),
            duration=in_dur,
        )

    if not tmp_out.exists() or tmp_out.stat().st_size <= 0:
        raise RuntimeError(f"auto_trim_silence failed to produce output for {in_p}")

    tmp_out.replace(out_p)
    out_dur = float(_probe_video_basic(out_p)["duration"])
    saved = max(0.0, round(in_dur - out_dur, 3))
    return {
        "input": str(in_p),
        "output": str(out_p),
        "in_duration": round(in_dur, 3),
        "out_duration": round(out_dur, 3),
        "saved_sec": saved,
        "backend": backend,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Smart Scene Detection, Auto-Reframe 9:16 & Dead-Air Silence Trimmer"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scenes = sub.add_parser("scenes", help="Detect visual scene cuts using PySceneDetect")
    p_scenes.add_argument("--input", required=True, help="Input video path")
    p_scenes.add_argument("--threshold", type=float, default=27.0, help="ContentDetector threshold")
    p_scenes.add_argument("--min-len", type=float, default=0.8, help="Minimum scene length in seconds")
    p_scenes.add_argument("--frames-dir", default="", help="Optional directory to extract mid-scene keyframes")
    p_scenes.add_argument("--max-frames", type=int, default=12, help="Max keyframes to extract")

    p_reframe = sub.add_parser("reframe", help="Compute smart 9:16 crop expression (face + saliency)")
    p_reframe.add_argument("--input", required=True, help="Input video path")
    p_reframe.add_argument("--start", type=float, default=0.0, help="Window start in seconds")
    p_reframe.add_argument("--end", type=float, default=None, help="Window end in seconds")
    p_reframe.add_argument("--target-w", type=int, default=1080)
    p_reframe.add_argument("--target-h", type=int, default=1920)
    p_reframe.add_argument("--samples", type=int, default=7)

    p_trim = sub.add_parser("trim", help="Trim silence / dead-air from video")
    p_trim.add_argument("--input", required=True, help="Input video path")
    p_trim.add_argument("--output", required=True, help="Output trimmed MP4 path")
    p_trim.add_argument("--margin", default="0.15sec", help="Padding margin around active audio")
    p_trim.add_argument("--threshold", type=float, default=0.04, help="Audio silence threshold")
    p_trim.add_argument("--episode-root", default="", help="Optional episode root for isolation check")

    args = parser.parse_args()
    if args.cmd == "scenes":
        vp = Path(args.input).resolve()
        if args.frames_dir:
            dur = _probe_video_basic(vp)["duration"]
            frames, scenes = extract_scene_aware_keyframes(
                vp,
                dur,
                Path(args.frames_dir),
                max_frames=args.max_frames,
                threshold=args.threshold,
                min_scene_len_sec=args.min_len,
            )
            print(json.dumps({"scenes": scenes, "keyframes": frames}, ensure_ascii=False, indent=2))
        else:
            scenes = detect_scenes(vp, threshold=args.threshold, min_scene_len_sec=args.min_len)
            print(json.dumps({"scenes": scenes}, ensure_ascii=False, indent=2))
    elif args.cmd == "reframe":
        res = compute_smart_reframe_crop(
            Path(args.input),
            start=args.start,
            end=args.end,
            target_w=args.target_w,
            target_h=args.target_h,
            sample_count=args.samples,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "trim":
        ep_root = Path(args.episode_root).resolve() if args.episode_root else None
        res = auto_trim_silence(
            Path(args.input),
            Path(args.output),
            margin=args.margin,
            silent_threshold=args.threshold,
            episode_root=ep_root,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
