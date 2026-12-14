#!/usr/bin/env python3
"""
Zero-Token Whisper/SRT Compactor & Zero-Gap Timeline Stitcher (`compact_transcript.py`)

Converts verbose Whisper `transcript.json` (tens of thousands of word-level lines)
or `subtitles.srt` into a lightweight `segments_compact.txt` (~2-6 KB, 85-95%
fewer tokens for AI Coding Agents):
  - Probes exact voiceover duration via `ffprobe` (when audio file is provided).
  - Closes micro silence gaps between consecutive sentences (`seg[i].end = seg[i+1].start`).
  - Pins first segment to `0.00` and last segment to exact audio duration (`Zero-Gap`).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path
from typing import Any

_SRT_BLOCK_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*\n(.*?)(?=\n\s*\n|\Z)",
    re.S,
)


def probe_audio_duration(audio_path: Path) -> float:
    """Measure exact audio duration in seconds via ffprobe."""
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip())


def _parse_srt_segments(srt_text: str) -> list[dict[str, Any]]:
    segs: list[dict[str, Any]] = []
    for m in _SRT_BLOCK_RE.finditer(srt_text.replace("\r\n", "\n")):
        h1, m1, s1, ms1, h2, m2, s2, ms2, body = m.groups()
        start = int(h1) * 3600 + int(m1) * 60 + int(s1) + int(ms1) / 1000.0
        end = int(h2) * 3600 + int(m2) * 60 + int(s2) + int(ms2) / 1000.0
        clean = " ".join(ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().isdigit())
        if clean:
            segs.append({"start": start, "end": end, "text": clean})
    return segs


def load_segments(source_path: Path) -> list[dict[str, Any]]:
    """Load segments from either Whisper JSON or SRT subtitle file."""
    text = source_path.read_text(encoding="utf-8-sig")
    if source_path.suffix.lower() == ".json":
        raw = json.loads(text)
        raw_segs = raw.get("segments") if isinstance(raw, dict) else raw
        segs: list[dict[str, Any]] = []
        for s in raw_segs or []:
            if not isinstance(s, dict):
                continue
            txt = " ".join(str(s.get("text") or "").split())
            if txt:
                segs.append({"start": float(s.get("start", 0.0)), "end": float(s.get("end", 0.0)), "text": txt})
        return segs
    return _parse_srt_segments(text)


def compact_transcript_to_file(
    source_path: Path,
    out_path: Path,
    *,
    audio_path: Path | None = None,
) -> dict[str, Any]:
    """Generate Zero-Gap `segments_compact.txt` and return compression metrics."""
    segs = load_segments(source_path)
    if not segs:
        raise ValueError(f"No valid segments found in {source_path}")

    if audio_path is not None and audio_path.is_file():
        exact_dur = probe_audio_duration(audio_path)
    else:
        exact_dur = max(float(s["end"]) for s in segs)

    lines: list[str] = [f"# EXACT_AUDIO_DURATION_SEC: {exact_dur:.2f}"]
    stitched: list[dict[str, Any]] = []
    for idx, seg in enumerate(segs):
        start = 0.0 if idx == 0 else round(float(seg["start"]), 2)
        if idx < len(segs) - 1:
            end = round(float(segs[idx + 1]["start"]), 2)
            if end < start:
                end = round(float(seg["end"]), 2)
        else:
            end = round(exact_dur, 2)
        stitched.append({"start": start, "end": end, "text": seg["text"]})
        lines.append(f"[{start:06.2f} -> {end:06.2f}] {seg['text']}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_text = "\n".join(lines) + "\n"
    out_path.write_text(out_text, encoding="utf-8")

    raw_bytes = source_path.stat().st_size
    compact_bytes = out_path.stat().st_size
    reduction_pct = round(max(0.0, (1.0 - compact_bytes / max(1, raw_bytes)) * 100.0), 1)
    return {
        "source_path": str(source_path.resolve()),
        "out_path": str(out_path.resolve()),
        "segments_count": len(stitched),
        "exact_duration_sec": round(exact_dur, 2),
        "raw_bytes": raw_bytes,
        "compact_bytes": compact_bytes,
        "reduction_pct": reduction_pct,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Compact Whisper JSON / SRT into Zero-Gap segments_compact.txt")
    parser.add_argument("--input", required=True, help="Path to transcript.json or subtitles.srt")
    parser.add_argument("--audio", default="", help="Optional voiceover MP3/WAV path for exact ffprobe duration")
    parser.add_argument("--out", default="", help="Output path (default: <input_dir>/segments_compact.txt)")
    args = parser.parse_args()

    src = Path(args.input).resolve()
    out = Path(args.out).resolve() if args.out else (src.parent / "segments_compact.txt")
    aud = Path(args.audio).resolve() if args.audio else None
    rep = compact_transcript_to_file(src, out, audio_path=aud)
    print(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
