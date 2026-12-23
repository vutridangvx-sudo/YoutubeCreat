#!/usr/bin/env python3
"""
Universal Post-Render QA Gate (`post_render_qa.py`)

Runs empirical FFmpeg checks on any rendered MP4 across all channels:
  1. Video vs Audio duration sync (`abs(v_dur - a_dur) <= max_dur_diff_sec`)
  2. Black-frame detection (`blackdetect`, ignoring <=0.35s fade-in/out at boundaries)
  3. Freeze-frame detection (`freezedetect` >= `max_freeze_sec`)
  4. Renders a tactile-dark (`#141413` / `#EDE9DF` / `#D8A23A`) `qa_preview_sheet.jpg`
     and writes `qa_report.json`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from rust_render_bridge import run_rust_perceptual_audit

ROOT_DIR = Path(__file__).resolve().parent.parent
FONTS_DIR = ROOT_DIR / "assets" / "fonts"


def _probe_duration(media_path: Path) -> float:
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(media_path.resolve()),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        return float((res.stdout or "").strip() or 0.0)
    except Exception:
        return 0.0


def _run_ffmpeg_detect(video_path: Path, vf_expr: str) -> str:
    res = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(video_path.resolve()),
            "-an",
            "-sn",
            "-vf",
            vf_expr,
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return (res.stderr or "") + "\n" + (res.stdout or "")


def _parse_blackdetect(log: str, video_dur: float) -> list[dict[str, float]]:
    out: list[dict[str, float]] = []
    for m in re.finditer(
        r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)",
        log,
    ):
        st = float(m.group(1))
        en = float(m.group(2))
        dur = float(m.group(3))
        # Ignore intentional ultra-short <=0.35s fade-in at start or fade-out at tail
        if (st <= 0.15 and dur <= 0.35) or (video_dur > 1.0 and en >= video_dur - 0.15 and dur <= 0.35):
            continue
        out.append({"start": round(st, 3), "end": round(en, 3), "duration": round(dur, 3)})
    return out


def _parse_freezedetect(log: str, video_dur: float) -> list[dict[str, float]]:
    starts: list[float] = []
    durs: list[float] = []
    ends: list[float] = []
    for ln in log.splitlines():
        m_s = re.search(r"freeze_start:\s*([\d.]+)", ln)
        m_d = re.search(r"freeze_duration:\s*([\d.]+)", ln)
        m_e = re.search(r"freeze_end:\s*([\d.]+)", ln)
        if m_s:
            starts.append(float(m_s.group(1)))
        if m_d:
            durs.append(float(m_d.group(1)))
        if m_e:
            ends.append(float(m_e.group(1)))
    out: list[dict[str, float]] = []
    for i, st in enumerate(starts):
        en = ends[i] if i < len(ends) else video_dur
        dur = durs[i] if i < len(durs) else max(0.0, en - st)
        out.append({"start": round(st, 3), "end": round(en, 3), "duration": round(dur, 3)})
    return out


def _load_editorial_font(size: int = 18) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        FONTS_DIR / "BeVietnamPro-Bold.ttf",
        FONTS_DIR / "IBMPlexMono-Bold.ttf",
        Path(r"C:\Windows\Fonts\segoeuib.ttf"),
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
    ]
    for fp in candidates:
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _build_qa_preview_sheet(video_path: Path, video_dur: float, out_sheet: Path, n_frames: int = 12) -> Path | None:
    if video_dur <= 0.2:
        return None
    tmp_dir = out_sheet.parent / "_qa_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    cols = 4
    rows = (n_frames + cols - 1) // cols
    cell_w, cell_h = 480, 270
    # Tactile Doc Dark palette (#141413 ground, #EDE9DF ink, #D8A23A gold accent)
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (20, 20, 19))
    draw = ImageDraw.Draw(sheet)
    font = _load_editorial_font(18)

    for i in range(n_frames):
        ts = max(0.1, min(max(0.1, video_dur - 0.15), (i + 0.5) * (video_dur / n_frames)))
        fr_path = tmp_dir / f"qa_{i:02d}.jpg"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{ts:.2f}",
                "-i",
                str(video_path.resolve()),
                "-frames:v",
                "1",
                str(fr_path),
            ],
            capture_output=True,
            check=False,
        )
        if not fr_path.exists():
            continue
        with Image.open(fr_path) as raw_im:
            im = raw_im.convert("RGB")
            im.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
            cx = (i % cols) * cell_w + (cell_w - im.width) // 2
            cy = (i // cols) * cell_h + (cell_h - im.height) // 2
            sheet.paste(im, (cx, cy))
        bx = (i % cols) * cell_w + 8
        by = (i // cols) * cell_h + 8
        draw.rectangle([bx, by, bx + 98, by + 32], fill=(20, 20, 19), outline=(216, 162, 58), width=1)
        draw.text((bx + 10, by + 6), f"t={ts:.1f}s", font=font, fill=(237, 233, 223))

    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_sheet, "JPEG", quality=92)
    return out_sheet


def run_post_render_qa(
    video_path: Path,
    audio_path: Path | None,
    out_dir: Path,
    *,
    max_freeze_sec: float = 6.0,
    max_black_sec: float = 0.25,
    max_dur_diff_sec: float = 0.60,
    render_sheet: bool = True,
    enable_perceptual_audit: bool = True,
) -> dict[str, Any]:
    """
    Runs empirical FFmpeg QA (`blackdetect`, `freezedetect`, A/V duration diff) and saves
    `qa_report.json` + `qa_preview_sheet.jpg` inside `out_dir`.
    """
    v_path = Path(video_path).resolve()
    out_d = Path(out_dir).resolve()
    out_d.mkdir(parents=True, exist_ok=True)

    v_dur = _probe_duration(v_path)
    a_dur = _probe_duration(Path(audio_path).resolve()) if audio_path and Path(audio_path).exists() else v_dur
    dur_diff = abs(v_dur - a_dur)
    sync_ok = v_dur > 0.2 and dur_diff <= max_dur_diff_sec

    # Both detectors only read frames, so one decode serves both.
    detect_log = _run_ffmpeg_detect(
        v_path,
        f"blackdetect=d={max_black_sec:.2f}:pix_th=0.08,freezedetect=n=0.002:d={max_freeze_sec:.2f}",
    )
    black_events = _parse_blackdetect(detect_log, v_dur)
    freeze_events = _parse_freezedetect(detect_log, v_dur)

    sheet_path: Path | None = None
    if render_sheet:
        sheet_path = _build_qa_preview_sheet(v_path, v_dur, out_d / "qa_preview_sheet.jpg", n_frames=12)

    perceptual_audit: dict[str, Any] | None = None
    if enable_perceptual_audit and v_dur > 0.2:
        perceptual_audit = run_rust_perceptual_audit(v_path, audio_path, max_samples=16)

    violations: list[str] = []
    if v_dur <= 0.2:
        violations.append(f"Video đầu ra rỗng hoặc không đọc được thời lượng ({v_dur:.2f}s).")
    if not sync_ok:
        violations.append(
            f"Lệch thời lượng Video vs Audio quá ngưỡng ({v_dur:.2f}s vs {a_dur:.2f}s, diff={dur_diff:.2f}s > {max_dur_diff_sec:.2f}s)."
        )
    if black_events:
        violations.append(
            f"Phát hiện {len(black_events)} đoạn khung hình đen bất thường (ví dụ {black_events[0]['start']}s–{black_events[0]['end']}s)."
        )
    if freeze_events:
        violations.append(
            f"Phát hiện {len(freeze_events)} đoạn đứng hình >= {max_freeze_sec:.1f}s (ví dụ {freeze_events[0]['start']}s–{freeze_events[0]['end']}s)."
        )
    if perceptual_audit and not perceptual_audit.get("passed", True):
        for pv in perceptual_audit.get("violations") or []:
            violations.append(f"[Perceptual QA] {pv}")

    report = {
        "passed": len(violations) == 0,
        "video_path": str(v_path),
        "audio_path": str(Path(audio_path).resolve()) if audio_path else "",
        "video_duration_sec": round(v_dur, 3),
        "audio_duration_sec": round(a_dur, 3),
        "duration_diff_sec": round(dur_diff, 3),
        "duration_sync_ok": sync_ok,
        "black_frames_count": len(black_events),
        "black_events": black_events,
        "freeze_gt_limit_count": len(freeze_events),
        "freeze_limit_sec": float(max_freeze_sec),
        "freeze_events": freeze_events,
        "broadcast_score": float(perceptual_audit.get("broadcast_score", 100.0)) if perceptual_audit else 100.0,
        "perceptual_audit": perceptual_audit or {},
        "qa_preview_sheet": str(sheet_path.resolve()) if sheet_path else "",
        "violations": violations,
    }
    (out_d / "qa_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Universal Post-Render FFmpeg QA Gate")
    parser.add_argument("--video", required=True, help="Path to rendered MP4")
    parser.add_argument("--audio", default="", help="Optional path to mastered_audio.mp3")
    parser.add_argument("--out-dir", default="", help="Output dir for qa_report.json & qa_preview_sheet.jpg")
    parser.add_argument("--max-freeze", type=float, default=6.0)
    parser.add_argument("--strict-exit", action="store_true")
    args = parser.parse_args()

    v_p = Path(args.video).resolve()
    out_d = Path(args.out_dir).resolve() if args.out_dir else v_p.parent
    a_p = Path(args.audio).resolve() if args.audio else None
    rep = run_post_render_qa(v_p, a_p, out_d, max_freeze_sec=args.max_freeze)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    if args.strict_exit and not rep["passed"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
