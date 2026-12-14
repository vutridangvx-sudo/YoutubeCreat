#!/usr/bin/env python3
"""
Auto-Sync SRT Alignment Module (`align_srt.py`)
Khớp thời gian 17 cảnh (S01..S17) và các sub_beats theo `input/subtitles.srt` bằng fuzzy matching
không phân biệt hoa thường / dấu câu, xuất `storyboard_manifest.json` và in bảng kiểm tra 17 cảnh.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import re
import subprocess
import unicodedata
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from incremental_cache import parse_raw_srt_blocks
from vinaxuki_scenes import PROJECT_METADATA, get_17_scenes

console = Console()


def _strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")


def _normalize_tokens(text: str, *, strip_accents: bool = False) -> list[str]:
    clean = unicodedata.normalize("NFC", text or "").lower()
    if strip_accents:
        clean = _strip_accents(clean)
    clean = re.sub(r"[^\w\s]", " ", clean)
    return [tok for tok in clean.split() if tok]


def _probe_audio_duration(path: Path) -> float:
    if not path.exists():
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
            str(path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    try:
        return float((res.stdout or "0").strip() or 0.0)
    except ValueError:
        return 0.0


def _build_word_timeline(cues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    words: list[dict[str, Any]] = []
    for c in cues:
        st = float(c["start"])
        en = max(st + 0.05, float(c["end"]))
        toks = _normalize_tokens(c.get("text", ""), strip_accents=False)
        if not toks:
            continue
        step = (en - st) / len(toks)
        for idx, tok in enumerate(toks):
            words.append(
                {
                    "tok": tok,
                    "plain": _strip_accents(tok),
                    "start": st + idx * step,
                    "end": st + (idx + 1) * step,
                }
            )
    return words


def _find_anchor_in_range(
    anchor: str,
    words: list[dict[str, Any]],
    *,
    min_idx: int = 0,
    max_idx: int | None = None,
) -> tuple[int | None, float, float, str]:
    """
    Returns `(word_index, start_sec, score, method)` for the best match of `anchor`
    within `[min_idx, max_idx)`.
    """
    n_words = len(words)
    hi = n_words if max_idx is None else min(n_words, max_idx)
    if min_idx >= hi:
        return None, 0.0, 0.0, "empty_range"

    a_toks = _normalize_tokens(anchor, strip_accents=False)
    a_plain = _normalize_tokens(anchor, strip_accents=True)
    m = len(a_toks)
    if m == 0:
        return min_idx, words[min_idx]["start"], 1.0, "empty_anchor"

    # 1) Exact accented token sequence match
    for i in range(min_idx, max(min_idx + 1, hi - m + 1)):
        if all(words[i + j]["tok"] == a_toks[j] for j in range(m)):
            return i, float(words[i]["start"]), 1.0, "exact"

    # 2) Exact unaccented token sequence match
    for i in range(min_idx, max(min_idx + 1, hi - m + 1)):
        if all(words[i + j]["plain"] == a_plain[j] for j in range(m)):
            return i, float(words[i]["start"]), 0.96, "exact_plain"

    # 3) Sliding-window fuzzy match (SequenceMatcher on token slice)
    target_str = " ".join(a_toks)
    target_plain = " ".join(a_plain)
    best_idx: int | None = None
    best_score = 0.0
    win_sizes = sorted({max(1, m - 1), m, m + 1, m + 2})

    for i in range(min_idx, hi):
        # Quick first-word / second-word prefilter when long timeline
        w0 = words[i]["plain"]
        if (hi - min_idx) > 40 and w0 != a_plain[0] and (i + 1 >= hi or words[i + 1]["plain"] != a_plain[0]):
            sim0 = difflib.SequenceMatcher(None, w0, a_plain[0]).ratio()
            if sim0 < 0.65:
                continue
        for wlen in win_sizes:
            if i + wlen > hi:
                continue
            cand_str = " ".join(words[k]["tok"] for k in range(i, i + wlen))
            s1 = difflib.SequenceMatcher(None, target_str, cand_str).ratio()
            cand_plain = " ".join(words[k]["plain"] for k in range(i, i + wlen))
            s2 = difflib.SequenceMatcher(None, target_plain, cand_plain).ratio() * 0.97
            score = max(s1, s2)
            if score > best_score:
                best_score = score
                best_idx = i

    if best_idx is not None and best_score >= 0.70:
        return best_idx, float(words[best_idx]["start"]), round(best_score, 3), "fuzzy"

    return None, 0.0, round(best_score, 3), "unmatched"


def align_srt_to_manifest(
    *,
    srt_path: Path,
    audio_path: Path | None = None,
    out_manifest_path: Path | None = None,
    print_table: bool = True,
    whisper_model: str = "small",
    use_word_align: bool = True,
) -> dict[str, Any]:
    cues = parse_raw_srt_blocks(srt_path)
    if not cues:
        raise ValueError(f"SRT file empty or unreadable: {srt_path}")

    words: list[dict[str, Any]] = []
    if audio_path and audio_path.exists() and use_word_align:
        try:
            from word_aligner import align_audio_words

            ref_txt = " ".join(str(c.get("text") or "").strip() for c in cues if str(c.get("text") or "").strip())
            aligned_raw = align_audio_words(
                audio_path,
                reference_text=ref_txt or None,
                model_size=whisper_model,
                cache_dir=srt_path.parent / "_cache",
            )
            words = [
                {
                    "tok": str(w.get("norm") or ""),
                    "plain": str(w.get("plain") or ""),
                    "start": float(w["start"]),
                    "end": float(w["end"]),
                }
                for w in aligned_raw
                if str(w.get("norm") or "").strip()
            ]
        except Exception as exc:
            console.print(f"[yellow]⚠ word_aligner fallback to linear SRT ({exc})[/yellow]")
            words = []

    if not words:
        words = _build_word_timeline(cues)
    srt_end = max(float(c["end"]) for c in cues)
    audio_dur = _probe_audio_duration(audio_path) if audio_path else 0.0
    total_dur = max(srt_end, audio_dur)

    scenes = copy.deepcopy(get_17_scenes())
    cursor_idx = 0
    matched_records: list[dict[str, Any]] = []

    for idx, sc in enumerate(scenes):
        anchor = sc["start_anchor"]
        w_idx, st_sec, score, method = _find_anchor_in_range(anchor, words, min_idx=cursor_idx)
        if idx == 0 and w_idx is not None and st_sec < 1.5:
            # Anchor S01 at exact t=0.0 so cold open starts seamlessly with audio
            st_sec = 0.0
        matched = w_idx is not None
        if matched:
            cursor_idx = w_idx + 1
            start_word_idx = w_idx
        else:
            start_word_idx = cursor_idx
            st_sec = float(words[min(cursor_idx, len(words) - 1)]["start"]) if words else 0.0

        matched_records.append(
            {
                "scene_idx": idx,
                "scene_id": sc["scene_id"],
                "matched": matched,
                "score": score,
                "method": method,
                "start_word_idx": start_word_idx,
                "start_sec": round(st_sec, 3),
            }
        )

    # Second pass: compute end_sec = next scene's start_sec (last scene extends to total_dur)
    manifest_scenes: list[dict[str, Any]] = []
    for i, sc in enumerate(scenes):
        rec = matched_records[i]
        st_sec = rec["start_sec"]
        en_sec = matched_records[i + 1]["start_sec"] if i + 1 < len(scenes) else round(total_dur, 3)
        en_sec = max(st_sec + 0.5, en_sec)
        dur = round(en_sec - st_sec, 3)

        end_word_idx = (
            matched_records[i + 1]["start_word_idx"]
            if i + 1 < len(scenes)
            else len(words)
        )

        # Align sub_beats inside [start_word_idx, end_word_idx)
        sub_beats = sc.get("sub_beats") or []
        sub_cursor = rec["start_word_idx"]
        beat_starts: list[float] = []
        beat_matches: list[tuple[bool, float, str]] = []
        for bi, sb in enumerate(sub_beats):
            if bi == 0:
                beat_starts.append(st_sec)
                beat_matches.append((rec["matched"], rec["score"], rec["method"]))
                continue
            sub_anchor = sb.get("sub_anchor") or ""
            bw_idx, b_st, b_score, b_method = _find_anchor_in_range(
                sub_anchor,
                words,
                min_idx=sub_cursor,
                max_idx=max(sub_cursor + 1, end_word_idx),
            )
            if bw_idx is not None and b_st > beat_starts[-1] + 1.2:
                beat_starts.append(round(b_st, 3))
                beat_matches.append((True, b_score, b_method))
                sub_cursor = bw_idx + 1
            else:
                # Even fallback split inside scene
                frac = bi / max(1, len(sub_beats))
                beat_starts.append(round(st_sec + dur * frac, 3))
                beat_matches.append((False, b_score, "fallback_even"))

        # Populate sub-beat timestamps & auto dynamic pacing segments (3-6s)
        enriched_beats: list[dict[str, Any]] = []
        for bi, sb in enumerate(sub_beats):
            b_st = beat_starts[bi]
            b_en = beat_starts[bi + 1] if bi + 1 < len(sub_beats) else en_sec
            b_en = max(b_st + 0.5, b_en)
            b_dur = round(b_en - b_st, 3)

            sb_copy = copy.deepcopy(sb)
            sb_copy["start_sec"] = round(b_st, 3)
            sb_copy["end_sec"] = round(b_en, 3)
            sb_copy["duration_sec"] = b_dur
            sb_copy["sub_matched"] = beat_matches[bi][0]
            sb_copy["sub_match_score"] = beat_matches[bi][1]
            sb_copy["sub_match_method"] = beat_matches[bi][2]

            # If S03 has lower_third_anchor, compute exact offset relative to beat start
            lt_anchor = sb_copy.get("lower_third_anchor")
            if lt_anchor and isinstance(sb_copy.get("overlay_spec"), dict):
                _, lt_sec, _, _ = _find_anchor_in_range(
                    lt_anchor,
                    words,
                    min_idx=rec["start_word_idx"],
                    max_idx=max(rec["start_word_idx"] + 1, end_word_idx),
                )
                if lt_sec > b_st:
                    sb_copy["overlay_spec"]["lower_third_start"] = round(lt_sec - b_st, 3)

            # Generate 3-6s sub_cuts metadata for visual pacing audit
            n_cuts = max(1, int((b_dur + 4.99) // 5.0))
            cut_d = round(b_dur / n_cuts, 3)
            sb_copy["pacing_cuts"] = [
                {
                    "cut_index": ci + 1,
                    "start_sec": round(b_st + ci * cut_d, 3),
                    "end_sec": round(b_en if ci == n_cuts - 1 else b_st + (ci + 1) * cut_d, 3),
                }
                for ci in range(n_cuts)
            ]
            enriched_beats.append(sb_copy)

        manifest_scenes.append(
            {
                "scene_id": sc["scene_id"],
                "act": sc["act"],
                "act_name": sc["act_name"],
                "layer": sc["layer"],
                "start_anchor": sc["start_anchor"],
                "matched": rec["matched"],
                "match_score": rec["score"],
                "match_method": rec["method"],
                "start_sec": st_sec,
                "end_sec": en_sec,
                "duration_sec": dur,
                "expected_assets": sc.get("expected_assets") or [],
                "sub_beats": enriched_beats,
            }
        )

    unmatched_ids = [s["scene_id"] for s in manifest_scenes if not s["matched"]]
    manifest = {
        "project_name": PROJECT_METADATA["project_name"],
        "srt_path": str(Path(srt_path).resolve()),
        "audio_path": str(Path(audio_path).resolve()) if audio_path else "",
        "total_duration_sec": round(total_dur, 3),
        "srt_end_sec": round(srt_end, 3),
        "scenes_count": len(manifest_scenes),
        "matched_count": len(manifest_scenes) - len(unmatched_ids),
        "unmatched_scenes": unmatched_ids,
        "scenes": manifest_scenes,
    }

    if out_manifest_path is not None:
        out_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        out_manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    if print_table:
        tbl = Table(title="BẢNG KIỂM TRA KHỚP TIMESTAMP 17 CẢNH (AUTO-SYNC SRT)")
        tbl.add_column("Scene", style="bold cyan", no_wrap=True)
        tbl.add_column("Hồi", justify="center")
        tbl.add_column("Lớp hình ảnh", style="white")
        tbl.add_column("Start", justify="right")
        tbl.add_column("End", justify="right")
        tbl.add_column("Thời lượng", justify="right")
        tbl.add_column("Nhịp", justify="center")
        tbl.add_column("Score", justify="right")
        tbl.add_column("Trạng thái", justify="center")

        for s in manifest_scenes:
            status_txt = "[bold green]MATCHED[/]" if s["matched"] else "[bold red]UNMATCHED![/]"
            tbl.add_row(
                s["scene_id"],
                f"Hồi {s['act']}",
                s["layer"],
                f"{s['start_sec']:.2f}s",
                f"{s['end_sec']:.2f}s",
                f"{s['duration_sec']:.2f}s",
                str(len(s["sub_beats"])),
                f"{s['match_score']:.2f}",
                status_txt,
            )
        console.print(tbl)
        if unmatched_ids:
            console.print(f"[bold red]✖ CẢNH BÁO: Có {len(unmatched_ids)} cảnh không match được start_anchor: {unmatched_ids}[/bold red]")
        else:
            all_beats = [b for s in manifest_scenes for b in s["sub_beats"]]
            sub_ok = sum(1 for b in all_beats if b.get("sub_matched"))
            avg_b = total_dur / max(1, len(all_beats))
            console.print(
                f"[bold green]✔ Toàn bộ 17/17 cảnh khớp chính xác trong SRT ({len(all_beats)} nhịp hình, "
                f"sub-anchors matched {sub_ok}/{len(all_beats)}, trung bình {avg_b:.2f}s/nhịp, tổng {total_dur:.2f}s)[/bold green]"
            )

    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Auto-sync 17 scenes to subtitles.srt and output storyboard_manifest.json")
    parser.add_argument("--srt", default="input/subtitles.srt", help="Path to subtitles.srt")
    parser.add_argument("--audio", default="input/voiceover.wav", help="Optional path to voiceover audio for tail duration & acoustic word alignment")
    parser.add_argument("--whisper-model", default="small", choices=["tiny", "base", "small", "medium", "large-v3"], help="faster-whisper model for acoustic word alignment")
    parser.add_argument("--no-word-align", action="store_true", help="Disable acoustic word alignment and use linear SRT interpolation")
    parser.add_argument("--out", default="storyboard_manifest.json", help="Output manifest JSON path")
    args = parser.parse_args()

    align_srt_to_manifest(
        srt_path=Path(args.srt),
        audio_path=Path(args.audio) if args.audio and Path(args.audio).exists() else None,
        out_manifest_path=Path(args.out),
        print_table=True,
        whisper_model=args.whisper_model,
        use_word_align=not args.no_word_align,
    )


if __name__ == "__main__":
    main()
