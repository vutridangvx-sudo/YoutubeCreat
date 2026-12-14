#!/usr/bin/env python3
"""
Automated QA Verification Script (`qa_verify.py`)
Kiểm tra:
  1. Sai số thời lượng Video vs Audio (< 0.5s)
  2. Không có khung hình đen (blackdetect)
  3. Không có đoạn đứng hình quá 6 giây (freezedetect d=6.0)
  4. Chữ tiếng Việt không tràn ngoài safe-margin 5% (kiểm tra DOM bounding-box via Playwright)
  5. Xuất lưới ảnh `qa_preview_sheet.jpg` để nghiệm thu trực quan bằng `read_file`.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from rich.console import Console

from doc_builder import _load_bvp_font, _probe_duration
from doc_renderer import DocGraphicsRenderer
from doc_schema import _normalize_chart_spec, _normalize_map_spec
from vinaxuki_pipeline import _attach_visual_assets_to_spec

console = Console()
ROOT_DIR = Path(__file__).resolve().parent.parent


def _run_ffmpeg_detect(video_path: Path, vf_expr: str) -> str:
    res = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video_path.resolve()), "-vf", vf_expr, "-f", "null", "-"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return (res.stderr or "") + "\n" + (res.stdout or "")


def _parse_blackdetect(log: str) -> list[dict[str, float]]:
    out: list[dict[str, float]] = []
    for m in re.finditer(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", log):
        out.append({"start": float(m.group(1)), "end": float(m.group(2)), "duration": float(m.group(3))})
    return out


def _parse_freezedetect(log: str) -> list[dict[str, float]]:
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
        out.append(
            {
                "start": st,
                "end": ends[i] if i < len(ends) else st + (durs[i] if i < len(durs) else 0.0),
                "duration": durs[i] if i < len(durs) else 0.0,
            }
        )
    return out


def _check_safe_margins(manifest: dict[str, Any], act: int | None, margin_pct: float = 5.0) -> list[dict[str, Any]]:
    scenes = [sc for sc in (manifest.get("scenes") or []) if act is None or int(sc["act"]) == int(act)]
    issues: list[dict[str, Any]] = []
    cache_tmp = ROOT_DIR / "output" / "_cache" / "qa_tmp"
    cache_tmp.mkdir(parents=True, exist_ok=True)
    with DocGraphicsRenderer(cache_tmp, use_cache=True) as renderer:
        for sc in scenes:
            for bt in sc.get("sub_beats") or []:
                kind = bt.get("kind")
                if kind not in ("map", "chart", "flow"):
                    continue
                spec = copy.deepcopy(bt.get("spec") or {})
                if kind == "map":
                    spec = _normalize_map_spec(spec)
                elif kind == "chart":
                    spec = _normalize_chart_spec(spec)
                dur = float(bt.get("duration_sec") or 10.0)
                if isinstance(spec.get("counter_beats"), dict):
                    spec["counter_beats"]["split_at"] = round(dur * float(spec["counter_beats"].get("split_ratio", 0.42)), 3)
                if "split_ratio" in spec:
                    spec["split_at"] = round(dur * float(spec["split_ratio"]), 3)
                if "beat2_ratio" in spec:
                    spec["beat2_at"] = round(dur * float(spec["beat2_ratio"]), 3)
                if isinstance(spec.get("cards"), list):
                    for cd in spec["cards"]:
                        if "ratio" in cd and "appear_at" not in cd:
                            cd["appear_at"] = round(dur * float(cd["ratio"]), 3)
                _attach_visual_assets_to_spec(spec, ROOT_DIR / "assets" / "broll")
                for frac in (0.35, 0.78):
                    res = renderer.audit_dom_safe_margins(
                        layer_type=kind,
                        spec=spec,
                        t_sec=dur * frac,
                        duration=dur,
                        width=1920,
                        height=1080,
                        margin_pct=margin_pct,
                    )
                    if res["violations"]:
                        issues.append({"beat_id": bt["id"], "t_sec": round(dur * frac, 2), "violations": res["violations"]})
    return issues


def _build_contact_sheet(video_path: Path, video_dur: float, out_sheet: Path, n_frames: int = 16) -> Path:
    tmp_dir = out_sheet.parent / "_qa_frames"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    cols = 4 if n_frames >= 12 else 3
    rows = (n_frames + cols - 1) // cols
    cell_w, cell_h = (480, 270) if cols == 4 else (640, 360)
    sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), (13, 17, 23))
    draw = ImageDraw.Draw(sheet)
    font = _load_bvp_font("bold", 18 if cols == 4 else 20)

    for i in range(n_frames):
        ts = max(0.2, min(video_dur - 0.3, (i + 0.5) * (video_dur / n_frames)))
        fr_path = tmp_dir / f"f_{i:02d}.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{ts:.2f}", "-i", str(video_path), "-frames:v", "1", str(fr_path)],
            capture_output=True,
            check=True,
        )
        im = Image.open(fr_path).convert("RGB").resize((cell_w, cell_h), Image.Resampling.LANCZOS)
        cx = (i % cols) * cell_w
        cy = (i // cols) * cell_h
        sheet.paste(im, (cx, cy))
        draw.rectangle([cx + 8, cy + 8, cx + 102, cy + 34], fill=(13, 17, 23))
        draw.text((cx + 14, cy + 11), f"t={ts:.1f}s", font=font, fill=(56, 189, 248))

    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_sheet, "JPEG", quality=92)
    return out_sheet


def main() -> None:
    parser = argparse.ArgumentParser(description="QA verification for Dark-Mode Documentary build")
    parser.add_argument("--video", required=True)
    parser.add_argument("--audio", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--act", type=int, default=None)
    parser.add_argument("--out-json", default="output/qa_report.json")
    parser.add_argument("--out-sheet", default="output/qa_preview_sheet.jpg")
    args = parser.parse_args()

    video_path = Path(args.video).resolve()
    audio_path = Path(args.audio).resolve()
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))

    v_dur = _probe_duration(video_path)
    a_dur = _probe_duration(audio_path)
    dur_diff = abs(v_dur - a_dur)

    black_log = _run_ffmpeg_detect(video_path, "blackdetect=d=0.12:pix_th=0.08")
    black_events = _parse_blackdetect(black_log)

    freeze_log = _run_ffmpeg_detect(video_path, "freezedetect=n=0.002:d=6.0")
    freeze_events = _parse_freezedetect(freeze_log)

    margin_issues = _check_safe_margins(manifest, args.act, margin_pct=5.0)
    sheet_path = _build_contact_sheet(video_path, v_dur, Path(args.out_sheet).resolve(), n_frames=16)

    target_beats = [
        bt
        for sc in (manifest.get("scenes") or [])
        if (args.act is None or int(sc["act"]) == int(args.act))
        for bt in (sc.get("sub_beats") or [])
    ]
    beat_durs = [float(b.get("duration_sec") or 0.0) for b in target_beats]
    avg_beat_dur = round(sum(beat_durs) / max(1, len(beat_durs)), 3)
    max_beat_dur = round(max(beat_durs) if beat_durs else 0.0, 3)

    passed = (dur_diff < 0.5) and (len(black_events) == 0) and (len(freeze_events) == 0) and (len(margin_issues) == 0)
    report = {
        "passed": passed,
        "video_path": str(video_path),
        "audio_path": str(audio_path),
        "video_duration_sec": round(v_dur, 3),
        "audio_duration_sec": round(a_dur, 3),
        "duration_diff_sec": round(dur_diff, 3),
        "duration_sync_ok": dur_diff < 0.5,
        "beats_count": len(target_beats),
        "avg_beat_duration_sec": avg_beat_dur,
        "max_beat_duration_sec": max_beat_dur,
        "black_frames_count": len(black_events),
        "black_events": black_events,
        "freeze_gt_6s_count": len(freeze_events),
        "freeze_events": freeze_events,
        "safe_margin_5pct_issues": margin_issues,
        "qa_preview_sheet": str(sheet_path),
    }

    out_json = Path(args.out_json).resolve()
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    console.print(
        f"[bold {'green' if passed else 'red'}]QA REPORT: {'PASSED' if passed else 'FAILED'}[/]\n"
        f"  Duration Sync : {v_dur:.3f}s vs {a_dur:.3f}s (diff={dur_diff:.3f}s < 0.5s -> {dur_diff < 0.5})\n"
        f"  Pacing Beats  : {len(target_beats)} shots (avg={avg_beat_dur:.2f}s/shot, max={max_beat_dur:.2f}s)\n"
        f"  Black Frames  : {len(black_events)}\n"
        f"  Freeze > 6.0s : {len(freeze_events)}\n"
        f"  Safe Margin 5%: {len(margin_issues)} issues\n"
        f"  Preview Sheet : {sheet_path}"
    )
    if not passed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
