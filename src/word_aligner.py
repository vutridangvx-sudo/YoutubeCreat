#!/usr/bin/env python3
"""
Acoustic Word-Level Forced Alignment Engine (`word_aligner.py`)

Uses `faster-whisper` (`ctranslate2` + `onnxruntime`) to extract real acoustic
word-level timestamps from voiceover audio and reconciles them against clean
Vietnamese script text (preserving `%`, `$`, numbers, and diacritics).

Provides:
  - `align_audio_words`: cached acoustic + reconciled word timeline
  - `find_anchor_timestamp`: 0.01s-accurate lookup for `spoken_anchor` & numbers
  - `refine_cues_with_words`: snaps SRT/ASS subtitle cues to acoustic word boundaries
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

from incremental_cache import atomic_write_json, file_content_sha256

_MODEL_CACHE: dict[tuple[str, str, str], Any] = {}


def _strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _norm_token(tok: str, *, strip_accents: bool = False) -> str:
    s = unicodedata.normalize("NFC", tok or "").lower()
    if strip_accents:
        s = _strip_accents(s)
    s = re.sub(r"[^\w]", "", s)
    return s


def _tokenize_reference(text: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for raw in re.split(r"\s+", unicodedata.normalize("NFC", text or "").strip()):
        if not raw:
            continue
        norm = _norm_token(raw, strip_accents=False)
        plain = _norm_token(raw, strip_accents=True)
        if not norm and not plain:
            continue
        out.append({"word": raw, "norm": norm or raw.lower(), "plain": plain or norm or raw.lower()})
    return out


def _probe_audio_duration(audio_path: Path) -> float:
    if not audio_path.exists():
        return 0.0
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
        check=False,
    )
    try:
        return max(0.0, float((res.stdout or "0").strip() or 0.0))
    except ValueError:
        return 0.0


def _decode_audio_16k_f32(audio_path: Path) -> np.ndarray:
    """Decode audio/video file to 16kHz mono float32 numpy array via FFmpeg (avoids PyAV 19 metadata_errors incompatibility)."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(audio_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "f32le",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, check=True)
    return np.frombuffer(res.stdout, dtype=np.float32)


def _get_whisper_model(model_size: str, device: str, compute_type: str) -> Any:
    from faster_whisper import WhisperModel

    key = (model_size, device, compute_type)
    if key not in _MODEL_CACHE:
        _MODEL_CACHE[key] = WhisperModel(model_size, device=device, compute_type=compute_type)
    return _MODEL_CACHE[key]


def reconcile_words_with_reference(
    asr_words: list[dict[str, Any]],
    reference_text: str,
    total_duration: float = 0.0,
) -> list[dict[str, Any]]:
    """
    Maps ASR acoustic word timestamps onto clean Vietnamese `reference_text`
    tokens via `difflib.SequenceMatcher` on accent-folded tokens, preserving
    clean symbols (`%`, `$`, numbers) and guaranteeing monotonic `start < end`.
    """
    ref_toks = _tokenize_reference(reference_text)
    if not ref_toks:
        return asr_words
    if not asr_words:
        dur = max(0.5, total_duration or len(ref_toks) * 0.32)
        step = dur / len(ref_toks)
        return [
            {
                "word": t["word"],
                "norm": t["norm"],
                "plain": t["plain"],
                "start": round(i * step, 3),
                "end": round((i + 1) * step, 3),
                "prob": 0.0,
                "source": "interpolated",
            }
            for i, t in enumerate(ref_toks)
        ]

    asr_plain = [w.get("plain") or _norm_token(w.get("word", ""), strip_accents=True) for w in asr_words]
    ref_plain = [t["plain"] for t in ref_toks]

    sm = difflib.SequenceMatcher(None, ref_plain, asr_plain, autojunk=False)
    aligned: list[dict[str, Any]] = [None] * len(ref_toks)  # type: ignore[list-item]

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        r_len = i2 - i1
        a_len = j2 - j1
        if tag == "equal" and r_len == a_len:
            for k in range(r_len):
                aw = asr_words[j1 + k]
                rt = ref_toks[i1 + k]
                aligned[i1 + k] = {
                    "word": rt["word"],
                    "norm": rt["norm"],
                    "plain": rt["plain"],
                    "start": float(aw["start"]),
                    "end": float(aw["end"]),
                    "prob": float(aw.get("prob", 1.0)),
                    "source": "acoustic",
                }
        elif tag == "replace" and r_len > 0 and a_len > 0:
            span_st = float(asr_words[j1]["start"])
            span_en = max(span_st + 0.04, float(asr_words[j2 - 1]["end"]))
            if r_len == a_len:
                for k in range(r_len):
                    aw = asr_words[j1 + k]
                    rt = ref_toks[i1 + k]
                    aligned[i1 + k] = {
                        "word": rt["word"],
                        "norm": rt["norm"],
                        "plain": rt["plain"],
                        "start": float(aw["start"]),
                        "end": float(aw["end"]),
                        "prob": float(aw.get("prob", 0.7)),
                        "source": "acoustic",
                    }
            else:
                step = (span_en - span_st) / r_len
                avg_prob = sum(float(asr_words[x].get("prob", 0.5)) for x in range(j1, j2)) / a_len
                for k in range(r_len):
                    rt = ref_toks[i1 + k]
                    aligned[i1 + k] = {
                        "word": rt["word"],
                        "norm": rt["norm"],
                        "plain": rt["plain"],
                        "start": span_st + k * step,
                        "end": span_st + (k + 1) * step,
                        "prob": round(avg_prob, 3),
                        "source": "interpolated",
                    }

    # Fill remaining unmatched (`delete` from ref) spans via interpolation between neighbors
    max_t = max(
        float(total_duration or 0.0),
        float(asr_words[-1]["end"]) if asr_words else 0.0,
        0.5,
    )
    n = len(aligned)
    idx = 0
    while idx < n:
        if aligned[idx] is not None:
            idx += 1
            continue
        gap_start = idx
        while idx < n and aligned[idx] is None:
            idx += 1
        gap_end = idx
        t0 = float(aligned[gap_start - 1]["end"]) if gap_start > 0 else 0.0
        t1 = float(aligned[gap_end]["start"]) if gap_end < n else max_t
        if t1 <= t0 + 0.02:
            t1 = min(max_t, t0 + 0.12 * (gap_end - gap_start))
            if t1 <= t0:
                t1 = t0 + 0.05 * (gap_end - gap_start)
        step = (t1 - t0) / (gap_end - gap_start)
        for k in range(gap_start, gap_end):
            rt = ref_toks[k]
            s_t = t0 + (k - gap_start) * step
            e_t = s_t + step
            aligned[k] = {
                "word": rt["word"],
                "norm": rt["norm"],
                "plain": rt["plain"],
                "start": s_t,
                "end": e_t,
                "prob": 0.0,
                "source": "interpolated",
            }

    # Enforce strict monotonic non-decreasing timestamps
    prev_end = 0.0
    for item in aligned:
        st = max(prev_end, float(item["start"]))
        en = max(st + 0.02, float(item["end"]))
        item["start"] = round(st, 3)
        item["end"] = round(en, 3)
        prev_end = en

    return aligned


def align_audio_words(
    audio_path: Path,
    reference_text: str | None = None,
    language: str = "vi",
    model_size: str = "small",
    device: str = "cpu",
    compute_type: str = "int8",
    cache_dir: Path | None = None,
) -> list[dict[str, Any]]:
    """
    Transcribes `audio_path` with `faster-whisper` (`word_timestamps=True`) and
    returns word-level timestamps reconciled against `reference_text` (if supplied).
    Results are SHA-256 cached in `cache_dir` when provided.
    """
    ap = Path(audio_path).resolve()
    if not ap.exists():
        raise FileNotFoundError(f"Audio file not found: {ap}")

    audio_sha = file_content_sha256(ap, length=24)
    ref_sha = hashlib.sha256((reference_text or "").encode("utf-8")).hexdigest()[:16]
    cache_key = hashlib.sha256(
        f"{audio_sha}|{language}|{model_size}|{ref_sha}".encode("utf-8")
    ).hexdigest()[:24]

    cache_file = (Path(cache_dir) / f"word_align_{cache_key}.json") if cache_dir else None
    if cache_file is not None and cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if isinstance(cached, dict) and isinstance(cached.get("words"), list):
                return cached["words"]
        except Exception:
            pass

    model = _get_whisper_model(model_size=model_size, device=device, compute_type=compute_type)
    audio_f32 = _decode_audio_16k_f32(ap)
    raw_words: list[dict[str, Any]] = []

    def _run_transcribe(use_vad: bool) -> list[dict[str, Any]]:
        segments, _ = model.transcribe(
            audio_f32,
            language=language,
            word_timestamps=True,
            vad_filter=use_vad,
        )
        words_acc: list[dict[str, Any]] = []
        for seg in segments:
            for w in getattr(seg, "words", None) or []:
                w_txt = unicodedata.normalize("NFC", (w.word or "").strip())
                if not w_txt:
                    continue
                norm = _norm_token(w_txt, strip_accents=False)
                plain = _norm_token(w_txt, strip_accents=True)
                st = float(w.start)
                en = max(st + 0.02, float(w.end))
                words_acc.append(
                    {
                        "word": w_txt,
                        "norm": norm or w_txt.lower(),
                        "plain": plain or norm or w_txt.lower(),
                        "start": round(st, 3),
                        "end": round(en, 3),
                        "prob": round(float(getattr(w, "probability", 1.0) or 1.0), 3),
                        "source": "acoustic",
                    }
                )
        return words_acc

    try:
        raw_words = _run_transcribe(use_vad=True)
    except Exception:
        raw_words = []
    if not raw_words:
        raw_words = _run_transcribe(use_vad=False)

    audio_dur = _probe_audio_duration(ap)
    if reference_text and reference_text.strip():
        result_words = reconcile_words_with_reference(
            raw_words,
            reference_text=reference_text.strip(),
            total_duration=audio_dur,
        )
    else:
        result_words = raw_words

    if cache_file is not None:
        atomic_write_json(
            cache_file,
            {
                "audio_sha": audio_sha,
                "model_size": model_size,
                "language": language,
                "duration_sec": round(audio_dur, 3),
                "words": result_words,
            },
        )

    return result_words


def find_anchor_timestamp(
    anchor_text: str,
    word_timeline: list[dict[str, Any]],
    v_st: float,
    v_en: float,
) -> float | None:
    """
    Finds the exact acoustic start timestamp of `anchor_text` within `[v_st, v_en]`
    (with 0.15s tolerance on window edges, clamped to `[v_st, v_en - 0.3]`).
    """
    if not anchor_text or not word_timeline:
        return None
    a_toks = _tokenize_reference(anchor_text)
    if not a_toks:
        return None

    win_words = [
        w
        for w in word_timeline
        if float(w.get("end", 0.0)) >= v_st - 0.15 and float(w.get("start", 0.0)) <= v_en + 0.15
    ]
    if not win_words:
        return None

    a_norms = [t["norm"] for t in a_toks]
    a_plains = [t["plain"] for t in a_toks]

    # 1) Exact prefix sequence match (prefer 5 -> 3 -> 2 -> 1 tokens)
    cand_lens = sorted({min(len(a_toks), k) for k in (5, 3, 2, 1)}, reverse=True)
    for plen in cand_lens:
        if plen <= 0 or plen > len(win_words):
            continue
        p_norm = a_norms[:plen]
        p_plain = a_plains[:plen]
        # Accented
        for i in range(len(win_words) - plen + 1):
            if all(win_words[i + j].get("norm") == p_norm[j] for j in range(plen)):
                t = float(win_words[i]["start"])
                return round(max(v_st, min(v_en - 0.3, t)), 3)
        # Unaccented
        for i in range(len(win_words) - plen + 1):
            if all(win_words[i + j].get("plain") == p_plain[j] for j in range(plen)):
                t = float(win_words[i]["start"])
                return round(max(v_st, min(v_en - 0.3, t)), 3)

    # 2) Sliding-window token overlap fallback
    target_set = set(a_plains[:6])
    win_sz = max(2, min(6, len(a_plains)))
    best_ov = 0.0
    best_t: float | None = None
    for i in range(len(win_words)):
        chunk = win_words[i : i + win_sz]
        c_set = {w.get("plain", "") for w in chunk}
        ov = len(target_set & c_set) / max(1, len(target_set))
        if ov > best_ov:
            best_ov = ov
            best_t = float(win_words[i]["start"])
    if best_ov >= 0.55 and best_t is not None:
        return round(max(v_st, min(v_en - 0.3, best_t)), 3)

    return None


def refine_cues_with_words(
    cues: list[dict[str, Any]],
    word_timeline: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """
    Snaps SRT/ASS cue `[start, end]` timestamps to exact acoustic word boundaries
    while preserving clean cue text and strict monotonic ordering.
    """
    if not cues or not word_timeline:
        return cues

    refined: list[dict[str, Any]] = []
    cursor = 0
    n_words = len(word_timeline)
    prev_end = 0.0

    for c in cues:
        orig_st = float(c["start"])
        orig_en = max(orig_st + 0.15, float(c["end"]))
        txt = str(c.get("text") or "")
        c_toks = _tokenize_reference(txt)

        if not c_toks or cursor >= n_words:
            st = max(prev_end, orig_st)
            en = max(st + 0.16, orig_en)
            refined.append({**c, "start": round(st, 3), "end": round(en, 3)})
            prev_end = en
            continue

        c_plains = [t["plain"] for t in c_toks]
        m = len(c_plains)
        # Search forward within reasonable neighborhood around cursor
        search_hi = min(n_words, cursor + max(18, m * 4))
        matched_start_idx: int | None = None
        matched_end_idx: int | None = None

        # Exact/prefix start match
        for i in range(cursor, max(cursor + 1, search_hi - min(m, 2) + 1)):
            probe_len = min(m, 3, search_hi - i)
            if probe_len >= 1 and all(
                word_timeline[i + k].get("plain") == c_plains[k] for k in range(probe_len)
            ):
                # Guard against jumping far from original timestamp (> 4.0s)
                if abs(float(word_timeline[i]["start"]) - orig_st) <= 4.0:
                    matched_start_idx = i
                    matched_end_idx = min(n_words - 1, i + m - 1)
                    break

        if matched_start_idx is not None and matched_end_idx is not None:
            new_st = float(word_timeline[matched_start_idx]["start"])
            new_en = float(word_timeline[matched_end_idx]["end"])
            cursor = matched_end_idx + 1
        else:
            new_st = orig_st
            new_en = orig_en

        new_st = max(prev_end, new_st)
        new_en = max(new_st + 0.16, new_en)
        refined.append({**c, "start": round(new_st, 3), "end": round(new_en, 3)})
        prev_end = new_en

    return refined


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Acoustic Word-Level Forced Alignment (faster-whisper + Vietnamese script reconciliation)"
    )
    parser.add_argument("--audio", required=True, help="Input WAV/MP3 audio path")
    parser.add_argument("--text", default="", help="Optional reference Vietnamese script text")
    parser.add_argument("--text-file", default="", help="Optional UTF-8 file containing reference script text")
    parser.add_argument("--out", default="", help="Optional output JSON path")
    parser.add_argument("--language", default="vi", help="Whisper language code (default: vi)")
    parser.add_argument(
        "--model",
        default="small",
        choices=["tiny", "base", "small", "medium", "large-v3"],
        help="faster-whisper model size (default: small)",
    )
    parser.add_argument("--device", default="cpu", choices=["cpu", "cuda", "auto"])
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--cache-dir", default="", help="Optional directory to cache word alignments")
    args = parser.parse_args()

    ref_text = args.text
    if args.text_file and Path(args.text_file).exists():
        ref_text = Path(args.text_file).read_text(encoding="utf-8")

    c_dir = Path(args.cache_dir).resolve() if args.cache_dir else None
    words = align_audio_words(
        Path(args.audio),
        reference_text=ref_text or None,
        language=args.language,
        model_size=args.model,
        device=args.device,
        compute_type=args.compute_type,
        cache_dir=c_dir,
    )
    payload = {"audio": str(Path(args.audio).resolve()), "word_count": len(words), "words": words}
    if args.out:
        atomic_write_json(Path(args.out), payload)
    print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
