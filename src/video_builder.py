#!/usr/bin/env python3
"""
Stage 3: Transformative Short Video Builder (TTS + SRT/ASS + 9:16 FFmpeg Render + Post Copy)
- Synthesizes natural Vietnamese voiceover via edge-tts
- Generates word-synced punchy short-form SRT + ASS subtitles
- Transforms source clips (9:16 reframing with blurred background or smart crop,
  optional horizontal mirror, subtle color grade, speed adjustment) to prevent
  Reused Content / duplicate hash detection
- Outputs BOTH:
  1. clean_visual_9x16.mp4 (for multi-track CapCut Desktop draft editing)
  2. final_short.mp4 (ready-to-upload MP4 with burned-in Hook banner & dynamic subtitles)
  3. post_package.md (SEO titles, caption, hashtags, monetization/affiliate CTA)
"""

from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import math
import os
import re
import subprocess
import threading
from pathlib import Path
from typing import Any

import edge_tts
from rich.console import Console

from hw_accel import (
    describe_accel,
    encode_profile_for_archetype,
    encoder_cache_tag,
    get_parallel_workers,
    run_ffmpeg_encoded,
    set_encode_profile,
    use_nvenc,
    video_encode_args,
)
from incremental_cache import (
    INTER_SCENE_PAUSE_DEFAULT_SEC,
    BuildCacheManager,
    atomic_tmp_media_path,
    canonical_json_hash,
    compute_edge_scene_tts_hash,
    compute_full_tts_hash,
    compute_hardsub_seg_hash,
    compute_scene_tts_hash,
    compute_sfx_hash,
    compute_shot_hash,
    file_content_sha256,
    file_stat_fingerprint,
    normalize_wav_to_48k_pcm,
    parse_ass_document,
    parse_raw_srt_blocks,
    read_or_probe_duration,
    slice_ass_signature_for_window,
    stitch_scene_wavs_and_srts,
)

from vn_editorial import (
    PROTECTED_PHRASES_VI,
    build_runtime_pronunciation_dict,
    expand_special_symbols_for_tts,
    format_ass_phrase_highlight,
    restore_display_symbols_for_subtitles,
    sanitize_narration_and_extract_highlights,
    split_clause_into_balanced_chunks,
    split_srt_block_smart,
    verify_clean_subtitles,
)

from project_isolation import resolve_effective_ai_disclosure

console = Console()


def probe_duration(media_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(media_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(res.stdout.strip() or 0.0)


def probe_video_info(video_path: Path) -> dict[str, Any]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    return {
        "width": int(v_stream.get("width") or 1080),
        "height": int(v_stream.get("height") or 1920),
        "has_audio": a_stream is not None,
        "duration": float(data.get("format", {}).get("duration") or v_stream.get("duration") or 0.0),
    }


def format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def format_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hrs, rem = divmod(cs_total, 360_000)
    mins, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hrs:d}:{mins:02d}:{secs:02d}.{cs:02d}"


def _is_cjk_language(voice: str = "", text: str = "", target_market: str = "") -> bool:
    mkt = (target_market or "").strip().lower().split("-")[0]
    if mkt in ("ja", "zh", "ko"):
        return True
    if (voice or "").strip().lower().startswith(("ja-", "zh-", "ko-")):
        return True
    return bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", text or ""))


from ja_editorial import (
    load_ja_pronunciation_config,
    normalize_reading_notes,
    prepare_ja_tts_text,
    restore_ja_word_events_to_display,
    split_ja_for_pauses,
    split_ja_turns_for_pauses,
)
from pl_editorial import prepare_pl_tts_text


async def synthesize_voice_and_cues(
    text: str,
    audio_out: Path,
    voice: str = "vi-VN-HoaiMyNeural",
    rate: str = "+10%",
    max_words_per_cue: int = 6,
    aspect_mode: str = "short_9x16",
    voice_firmness: bool = False,
    ja_extra_readings: dict[str, str] | None = None,
    pitch: str = "+0Hz",
) -> list[dict[str, Any]]:
    voice_low = (voice or "").strip().lower()
    is_ja_voice = voice_low.startswith("ja-")
    is_pl_voice = voice_low.startswith("pl-")
    tts_input_text = text
    active_ja_map: list[tuple[str, str]] = []
    active_pl_map: list[tuple[str, str]] = []
    if is_ja_voice and text:
        tts_input_text, active_ja_map, _ = prepare_ja_tts_text(text, extra_entries=ja_extra_readings)
        try:
            (audio_out.parent / "narration_directed.txt").write_text(tts_input_text + "\n", encoding="utf-8")
        except Exception:
            pass
    elif is_pl_voice and text:
        tts_input_text, active_pl_map, _ = prepare_pl_tts_text(text)
        try:
            (audio_out.parent / "narration_directed.txt").write_text(tts_input_text + "\n", encoding="utf-8")
        except Exception:
            pass

    comm = edge_tts.Communicate(text=tts_input_text, voice=voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    word_events: list[dict[str, Any]] = []
    audio_bytes = bytearray()

    async for chunk in comm.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            audio_bytes.extend(chunk["data"])
        elif ctype in ("WordBoundary", "SentenceBoundary"):
            start_s = chunk["offset"] / 10_000_000.0
            end_s = (chunk["offset"] + chunk["duration"]) / 10_000_000.0
            word_events.append({"start": start_s, "end": end_s, "text": chunk["text"].strip()})

    if voice_firmness and len(audio_bytes) > 0:
        tmp_edge_raw = atomic_tmp_media_path(audio_out, "edge_raw")
        try:
            tmp_edge_raw.write_bytes(bytes(audio_bytes))
            _encode_voiceover_mp3_from_wav(tmp_edge_raw, audio_out, voice_firmness=True)
        finally:
            tmp_edge_raw.unlink(missing_ok=True)
    else:
        audio_out.write_bytes(bytes(audio_bytes))

    # Fallback if WordBoundary yielded nothing on a particular voice
    if not word_events:
        comm_sent = edge_tts.Communicate(
            text=tts_input_text, voice=voice, rate=rate, boundary="SentenceBoundary"
        )
        async for chunk in comm_sent.stream():
            if chunk.get("type") == "SentenceBoundary":
                start_s = chunk["offset"] / 10_000_000.0
                end_s = (chunk["offset"] + chunk["duration"]) / 10_000_000.0
                word_events.append({"start": start_s, "end": end_s, "text": chunk["text"].strip()})

    if is_ja_voice and text and word_events:
        word_events = restore_ja_word_events_to_display(text, active_ja_map, word_events)

    if active_pl_map and word_events:
        # Restore Polish display formatting (e.g. `10000` -> `10 000`, `złotych` -> `zł`) in SRT tokens
        pl_num_restore = {tts_tok: disp_tok for disp_tok, tts_tok in active_pl_map if " " not in tts_tok}
        restored_pl: list[dict[str, Any]] = []
        i_pl = 0
        n_pl = len(word_events)
        while i_pl < n_pl:
            ev_cur = dict(word_events[i_pl])
            txt_cur = ev_cur["text"]
            # Restore `10000` + `złotych` -> `10 000 zł` when split across 2 adjacent word events
            if i_pl + 1 < n_pl and word_events[i_pl + 1]["text"].lower() in ("złoty", "złote", "złotych", "złotego"):
                if re.fullmatch(r"\d+(?:[.,]\d+)?", txt_cur):
                    disp_num = pl_num_restore.get(txt_cur, txt_cur)
                    restored_pl.append(
                        {
                            "start": ev_cur["start"],
                            "end": word_events[i_pl + 1]["end"],
                            "text": f"{disp_num} zł",
                        }
                    )
                    i_pl += 2
                    continue
            if txt_cur in pl_num_restore:
                ev_cur["text"] = pl_num_restore[txt_cur]
            restored_pl.append(ev_cur)
            i_pl += 1
        word_events = restored_pl

    is_cjk = _is_cjk_language(voice=voice, text=text)
    if is_cjk and not is_ja_voice and word_events:
        raw_no_ws = re.sub(r"\s+", "", text or "")
        cursor = 0
        # Kinsoku-aware punctuation: opening brackets attach FORWARD to the next word,
        # closing brackets & punctuation attach BACKWARD to the preceding word!
        open_brackets = set("「『（(【〔［[")
        close_punct = set("。、！？．,.!?;:」』）)】〕］]…—")
        aligned_events: list[dict[str, Any]] = []
        for ev in word_events:
            tok_raw = ev["text"]
            tok_clean = re.sub(r"\s+", "", tok_raw)
            if not tok_clean:
                continue
            pos = raw_no_ws.find(tok_clean, cursor)
            if pos != -1 and (pos - cursor) <= 24:
                between = raw_no_ws[cursor:pos]
                # Attach any skipped closing punctuation onto previous event so next cue never starts with `、`
                lead_open = "".join(ch for ch in between if ch in open_brackets)
                stray_close = "".join(ch for ch in between if ch in close_punct)
                if stray_close and aligned_events:
                    aligned_events[-1]["text"] += stray_close
                cursor = pos + len(tok_clean)
                trail: list[str] = []
                while cursor < len(raw_no_ws) and raw_no_ws[cursor] in close_punct:
                    trail.append(raw_no_ws[cursor])
                    cursor += 1
                tok_final = lead_open + tok_clean + "".join(trail)
            else:
                tok_final = tok_clean
            aligned_events.append({**ev, "text": tok_final})
        word_events = aligned_events

    cues: list[dict[str, Any]] = []
    buf: list[dict[str, Any]] = []
    punct_breaks = (".", ",", "!", "?", ";", ":", "—", "。", "、", "！", "？", "…", "」")
    sentence_end_punct = ("。", "！", "？", ".", "!", "?")
    clause_end_punct = ("、", ",", "」", "…", "：", ":")

    def _split_cjk_sentence(ev_txt: str, st: float, en: float, max_chars: int = 22) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        raw_t = ev_txt.strip()
        if not raw_t:
            return out
        n_total = len(raw_t)
        dur = max(en - st, 0.4)
        idx = 0
        while idx < n_total:
            end_idx = min(n_total, idx + max_chars)
            if end_idx < n_total:
                # Prefer breaking at Japanese punctuation near the end of the slice
                best_p = max(
                    raw_t.rfind("、", idx + 8, end_idx + 1),
                    raw_t.rfind("。", idx + 8, end_idx + 1),
                    raw_t.rfind("！", idx + 8, end_idx + 1),
                    raw_t.rfind("？", idx + 8, end_idx + 1),
                )
                if best_p > idx:
                    end_idx = best_p + 1
            seg = raw_t[idx:end_idx]
            out.append(
                {
                    "start": st + dur * (idx / n_total),
                    "end": st + dur * (end_idx / n_total),
                    "text": seg,
                }
            )
            idx = end_idx
        return out

    is_long_cjk = (aspect_mode or "").strip().lower() == "long_16x9"
    cjk_max_chars = 22 if is_long_cjk else 13
    cjk_clause_min = 10 if is_long_cjk else 6

    for ev in word_events:
        if not ev["text"]:
            continue
        if is_cjk:
            if len(ev["text"]) > cjk_max_chars + 3:
                if buf:
                    cues.append(
                        {
                            "start": buf[0]["start"],
                            "end": max(buf[-1]["end"], buf[0]["start"] + 0.35),
                            "text": "".join(x["text"] for x in buf),
                        }
                    )
                    buf = []
                cues.extend(_split_cjk_sentence(ev["text"], ev["start"], ev["end"], max_chars=cjk_max_chars))
                continue
            buf.append(ev)
            buf_chars = sum(len(x["text"]) for x in buf)
            is_sent_end = ev["text"].endswith(sentence_end_punct)
            is_clause_end = ev["text"].endswith(clause_end_punct)
            if is_sent_end or (is_clause_end and buf_chars >= cjk_clause_min) or buf_chars >= cjk_max_chars:
                cues.append(
                    {
                        "start": buf[0]["start"],
                        "end": max(buf[-1]["end"], buf[0]["start"] + 0.35),
                        "text": "".join(x["text"] for x in buf),
                    }
                )
                buf = []
            continue

        # Space-delimited languages (VI / EN / ID / ES): crisp 5-7 word cues
        tokens = ev["text"].split()
        if len(tokens) > max_words_per_cue + 2:
            dur = max(ev["end"] - ev["start"], 0.4)
            step = dur / len(tokens)
            for i in range(0, len(tokens), max_words_per_cue):
                sl = tokens[i : i + max_words_per_cue]
                cues.append(
                    {
                        "start": ev["start"] + i * step,
                        "end": ev["start"] + min(len(tokens), i + max_words_per_cue) * step,
                        "text": " ".join(sl),
                    }
                )
            continue

        buf.append(ev)
        ends_with_punct = ev["text"].endswith(punct_breaks)
        if len(buf) >= max_words_per_cue or (ends_with_punct and len(buf) >= 3):
            cues.append(
                {
                    "start": buf[0]["start"],
                    "end": max(buf[-1]["end"], buf[0]["start"] + 0.35),
                    "text": " ".join(x["text"] for x in buf),
                }
            )
            buf = []

    if buf:
        joiner = "" if is_cjk else " "
        cues.append(
            {
                "start": buf[0]["start"],
                "end": max(buf[-1]["end"], buf[0]["start"] + 0.4),
                "text": joiner.join(x["text"] for x in buf),
            }
        )

    # Anti-orphan pass for CJK Telop: never strand verb endings ('ます。', 'た。', 'ん。', 'するのです。') or particles ('に...', 'は...', 'が...')
    if is_cjk and len(cues) >= 2:
        cjk_suffix_starts = (
            "ます", "た。", "た、", "ん。", "ん、", "です", "だ。", "する", "した", "して",
            "いる", "でいる", "れる", "せる", "ない", "ません", "は", "が", "を", "に", "で", "と", "へ", "も",
        )
        healed_cjk: list[dict[str, Any]] = []
        for c in cues:
            t_cur = c["text"].strip()
            t_bare = re.sub(r"[。、！？…「」\s]", "", t_cur)
            if healed_cjk:
                prev = healed_cjk[-1]
                prev_txt = prev["text"].strip()
                gap_s = float(c["start"]) - float(prev["end"])
                prev_ended_sent = prev_txt.endswith(("。", "！", "？"))
                is_orphan = len(t_bare) <= 4 or any(t_cur.startswith(pfx) for pfx in cjk_suffix_starts)
                if not prev_ended_sent and gap_s <= 0.30 and is_orphan and (len(prev_txt) + len(t_cur)) <= 19:
                    prev["text"] = prev_txt + t_cur
                    prev["end"] = c["end"]
                    continue
                # Pull trailing single particle at start of cur? No, if cur starts with particle ('は一歩も...'),
                # move just that leading particle onto prev if prev doesn't end with punctuation!
                if not prev_ended_sent and gap_s <= 0.20 and len(t_cur) >= 4 and t_cur[0] in "はがをにでとへも" and len(prev_txt) <= 15:
                    shift = max(0.06, (float(c["end"]) - float(c["start"])) / max(2, len(t_cur)))
                    prev["text"] = prev_txt + t_cur[0]
                    prev["end"] = min(float(c["end"]) - 0.12, float(c["start"]) + shift)
                    c = {"start": prev["end"], "end": c["end"], "text": t_cur[1:]}
            healed_cjk.append(c)
            # Enforce Japanese Kinsoku Shori (`禁則処理`): never leave opening quotes dangling at end of cue
            # and never start a cue with `、` / `。` / `」`
            for k_i in range(len(healed_cjk) - 1):
                cur_t_k = healed_cjk[k_i]["text"]
                nxt_t_k = healed_cjk[k_i + 1]["text"]
                while cur_t_k and cur_t_k[-1] in "「『（(【":
                    nxt_t_k = cur_t_k[-1] + nxt_t_k
                    cur_t_k = cur_t_k[:-1]
                while nxt_t_k and nxt_t_k[0] in "。、！？）」』】,.!?":
                    cur_t_k = cur_t_k + nxt_t_k[0]
                    nxt_t_k = nxt_t_k[1:]
                healed_cjk[k_i]["text"] = cur_t_k
                healed_cjk[k_i + 1]["text"] = nxt_t_k
            cues = [c_k for c_k in healed_cjk if c_k["text"].strip()]

    # Prevent tiny overlaps between consecutive cues
    for i in range(len(cues) - 1):
        if cues[i]["end"] > cues[i + 1]["start"]:
            cues[i]["end"] = max(cues[i]["start"] + 0.2, cues[i + 1]["start"] - 0.02)

    if voice_firmness and audio_out.exists() and audio_out.stat().st_size > 1024:
        firm_tmp = audio_out.with_name("edge_firm_tmp.mp3")
        firm_af = (
            "highpass=f=65,"
            "equalizer=f=132:t=q:w=1.1:g=2.4,"
            "equalizer=f=380:t=q:w=1.6:g=-1.2,"
            "equalizer=f=2850:t=q:w=1.3:g=1.6,"
            "acompressor=threshold=-19dB:ratio=3.0:attack=6:release=85:makeup=2.0,"
            "alimiter=limit=0.95"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(audio_out.resolve()),
                "-af", firm_af, "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k",
                str(firm_tmp.resolve()),
            ],
            capture_output=True,
            check=True,
        )
        firm_tmp.replace(audio_out)

    return cues


def parse_srt_and_split_short_cues(
    srt_file: Path,
    max_words_per_cue: int = 6,
    aspect_mode: str = "short_9x16",
    reference_plain_text: str = "",
) -> list[dict[str, Any]]:
    raw = srt_file.read_text(encoding="utf-8-sig", errors="ignore")
    blocks = re.split(r"\n\s*\n", raw.strip())
    ts_re = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)")
    raw_blocks: list[dict[str, Any]] = []

    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[0])
        txt_idx = 1
        if not m and len(lines) >= 3:
            m = ts_re.search(lines[1])
            txt_idx = 2
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        st = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        en = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        raw_join = "".join(lines[txt_idx:]).strip() if _is_cjk_language(text="".join(lines[txt_idx:])) else " ".join(lines[txt_idx:]).strip()
        if raw_join and en > st:
            raw_blocks.append({"start": st, "end": en, "text": raw_join})

    is_srt_cjk = _is_cjk_language(text=reference_plain_text or "".join(rb["text"] for rb in raw_blocks[:6]))
    if is_srt_cjk:
        # Preserve native CJK phrase/kinsoku boundaries from raw_blocks without injecting ASCII spaces!
        cjk_cues: list[dict[str, Any]] = []
        max_cjk_ch = 22 if (aspect_mode or "").strip().lower() == "long_16x9" else 14
        for rb in raw_blocks:
            cleaned_rb = re.sub(r"(?<=[\u3040-\u30ff\u4e00-\u9fff])\s+(?=[\u3040-\u30ff\u4e00-\u9fff0-9A-Za-z「『（])", "", rb["text"])
            cleaned_rb = re.sub(r"(?<=[0-9%％万円])\s+(?=[\u3040-\u30ff\u4e00-\u9fff])", "", cleaned_rb).strip()
            if not cleaned_rb:
                continue
            if len(cleaned_rb) <= max_cjk_ch + 3:
                cjk_cues.append({"start": rb["start"], "end": rb["end"], "text": cleaned_rb})
            else:
                dur = max(0.25, rb["end"] - rb["start"])
                n_tot = len(cleaned_rb)
                idx_c = 0
                while idx_c < n_tot:
                    end_c = min(n_tot, idx_c + max_cjk_ch)
                    if end_c < n_tot:
                        bp = max(
                            cleaned_rb.rfind("、", idx_c + 5, end_c + 1),
                            cleaned_rb.rfind("。", idx_c + 5, end_c + 1),
                            cleaned_rb.rfind("」", idx_c + 5, end_c + 1),
                        )
                        if bp > idx_c:
                            end_c = bp + 1
                        while end_c > idx_c + 4 and end_c < n_tot and cleaned_rb[end_c - 1] in "「『（(【":
                            end_c -= 1
                        while end_c < n_tot and cleaned_rb[end_c] in "。、！？）」』】":
                            end_c += 1
                    cjk_cues.append(
                        {
                            "start": rb["start"] + dur * (idx_c / n_tot),
                            "end": rb["start"] + dur * (end_c / n_tot),
                            "text": cleaned_rb[idx_c:end_c],
                        }
                    )
                    idx_c = end_c
        for i in range(len(cjk_cues) - 1):
            while cjk_cues[i]["text"] and cjk_cues[i]["text"][-1] in "「『（(【":
                cjk_cues[i + 1]["text"] = cjk_cues[i]["text"][-1] + cjk_cues[i + 1]["text"]
                cjk_cues[i]["text"] = cjk_cues[i]["text"][:-1]
            while cjk_cues[i + 1]["text"] and cjk_cues[i + 1]["text"][0] in "。、！？）」』】":
                cjk_cues[i]["text"] += cjk_cues[i + 1]["text"][0]
                cjk_cues[i + 1]["text"] = cjk_cues[i + 1]["text"][1:]
            if cjk_cues[i]["end"] > cjk_cues[i + 1]["start"]:
                cjk_cues[i]["end"] = max(cjk_cues[i]["start"] + 0.16, cjk_cues[i + 1]["start"] - 0.02)
        cleaned_cjk = [c for c in cjk_cues if c["text"].strip()]
        # Merge tiny CJK orphan cues (e.g. "ということ。", "ね。", "。") into adjacent cue within gap <= 0.8s
        merge_max_ch = max_cjk_ch + 8
        merged_cjk: list[dict[str, Any]] = []
        idx_m = 0
        while idx_m < len(cleaned_cjk):
            cur = dict(cleaned_cjk[idx_m])
            txt = cur["text"].strip()
            is_punct_only = bool(re.fullmatch(r"[。、！？…・\s「『』」（）()【】]+", txt))
            if is_punct_only and merged_cjk:
                merged_cjk[-1]["text"] += txt
                merged_cjk[-1]["end"] = max(merged_cjk[-1]["end"], cur["end"])
                idx_m += 1
                continue
            if len(txt) <= 5:
                prev_ok = (
                    merged_cjk
                    and (cur["start"] - merged_cjk[-1]["end"]) <= 0.8
                    and len(merged_cjk[-1]["text"]) + len(txt) <= merge_max_ch
                )
                next_ok = (
                    idx_m + 1 < len(cleaned_cjk)
                    and (cleaned_cjk[idx_m + 1]["start"] - cur["end"]) <= 0.8
                    and len(txt) + len(cleaned_cjk[idx_m + 1]["text"].strip()) <= merge_max_ch
                )
                if prev_ok and (not next_ok or not merged_cjk[-1]["text"].endswith(("。", "！", "？"))):
                    merged_cjk[-1]["text"] += txt
                    merged_cjk[-1]["end"] = max(merged_cjk[-1]["end"], cur["end"])
                    idx_m += 1
                    continue
                if next_ok:
                    cleaned_cjk[idx_m + 1] = {
                        "start": cur["start"],
                        "end": cleaned_cjk[idx_m + 1]["end"],
                        "text": txt + cleaned_cjk[idx_m + 1]["text"].strip(),
                    }
                    idx_m += 1
                    continue
            merged_cjk.append(cur)
            idx_m += 1
        return merged_cjk

    # Join consecutive raw vndub blocks belonging to the SAME unclosed sentence (gap <= 0.45s)
    # while keeping exact piecewise-linear time segments so 84-char wraps NEVER split compounds
    # ("tài sản" / "đảm bảo", "15" / "phần trăm") or chop clauses mid-phrase!
    sentence_groups: list[dict[str, Any]] = []
    for rb in raw_blocks:
        w_cnt = max(1, len(rb["text"].split()))
        if (
            sentence_groups
            and not sentence_groups[-1]["text"].endswith((".", "!", "?"))
            and (rb["start"] - sentence_groups[-1]["end"]) <= 0.45
        ):
            grp = sentence_groups[-1]
            prev_w = grp["total_w"]
            grp["text"] = f"{grp['text']} {rb['text']}"
            grp["end"] = rb["end"]
            grp["total_w"] = prev_w + w_cnt
            grp["segments"].append((float(prev_w), float(prev_w + w_cnt), rb["start"], rb["end"]))
        else:
            sentence_groups.append(
                {
                    "start": rb["start"],
                    "end": rb["end"],
                    "text": rb["text"],
                    "total_w": w_cnt,
                    "segments": [(0.0, float(w_cnt), rb["start"], rb["end"])],
                }
            )

    is_long = (aspect_mode or "").strip().lower() == "long_16x9"
    if is_long:
        target_syl, max_syl, max_ch = 7, 9, 48
    else:
        max_syl = max(5, min(7, int(max_words_per_cue)))
        target_syl = max(4, max_syl - 1)
        max_ch = 36

    cues: list[dict[str, Any]] = []
    for grp in sentence_groups:
        cues.extend(
            split_srt_block_smart(
                grp["text"],
                grp["start"],
                grp["end"],
                target_syllables=target_syl,
                max_syllables=max_syl,
                max_chars=max_ch,
                reference_plain_text=reference_plain_text,
                time_segments=grp["segments"],
            )
        )

    for i in range(len(cues) - 1):
        if cues[i]["end"] > cues[i + 1]["start"]:
            cues[i]["end"] = max(cues[i]["start"] + 0.16, cues[i + 1]["start"] - 0.02)
    return cues


def synthesize_vieneu_and_cues(
    text: str,
    audio_out: Path,
    vndub_cmd: str = r"D:\vndub\vndub\vndub.cmd",
    voice: str = "Thiện Minh",
    speed: float = 1.00,
    vndub_style: str = "podcast",
    lufs: float = -16.0,
    max_words_per_cue: int = 6,
    enable_qc: bool = True,
    voice_firmness: bool = False,
    takes: int = 1,
    aspect_mode: str = "short_9x16",
    reference_plain_text: str = "",
) -> list[dict[str, Any]]:
    run_dir = audio_out.parent.resolve()
    clean_plain, directed_text, _ = sanitize_narration_and_extract_highlights(text)
    tts_ready_text = expand_special_symbols_for_tts(directed_text)
    txt_in = run_dir / "narration_directed.txt"
    txt_in.write_text(tts_ready_text + "\n", encoding="utf-8")

    base_dict_json = Path(__file__).resolve().parent.parent / "config" / "pronunciation_vi.json"
    runtime_dict_json = build_runtime_pronunciation_dict(
        clean_plain, base_dict_json, run_dir / "pronunciation_merged.json"
    )
    # Output lossless 48kHz WAV from vndub first to avoid multi-generation MP3 sibilance smear
    raw_vo_wav = audio_out.with_name("voiceover_raw_48k.wav")
    cmd = [
        vndub_cmd,
        "speak",
        "-f",
        str(txt_in),
        "-o",
        str(raw_vo_wav.resolve()),
        "--engine",
        "vieneu",
        "--voice",
        voice,
        "--style",
        vndub_style,
        "--speed",
        f"{speed:.2f}",
        "--takes",
        str(max(1, int(takes))),
        "--lufs",
        str(min(-15.5, float(lufs))),
        "--qc",
        "on" if enable_qc else "off",
        "--cast",
        "off",
        "--no-gemini",
        "--dict",
        str(runtime_dict_json),
    ]

    res = subprocess.run(cmd, cwd=str(Path(vndub_cmd).parent), capture_output=True, text=True)
    if res.returncode != 0 or not raw_vo_wav.exists():
        raise RuntimeError(f"VieNeu vndub speak failed ({res.returncode}): {res.stderr or res.stdout}")
    if res.stdout:
        for ln in res.stdout.splitlines():
            if "QC Whisper" in ln or "Sửa đuôi" in ln:
                console.print(f"   [dim]{ln.strip()}[/dim]")

    # Keep generated .srt synced to audio_out stem
    raw_srt = raw_vo_wav.with_suffix(".srt")
    target_srt = audio_out.with_suffix(".srt")
    if raw_srt.exists():
        raw_srt.replace(target_srt)

    _encode_voiceover_mp3_from_wav(raw_vo_wav, audio_out, voice_firmness=voice_firmness)
    raw_vo_wav.unlink(missing_ok=True)

    generated_srt = audio_out.with_suffix(".srt")
    if generated_srt.exists():
        cues = parse_srt_and_split_short_cues(
            generated_srt,
            max_words_per_cue=max_words_per_cue,
            aspect_mode=aspect_mode,
            reference_plain_text=reference_plain_text or clean_plain,
        )
        if cues:
            return cues

    # Proportional fallback if .srt was not written
    total_dur = probe_duration(audio_out)
    chunks = split_clause_into_balanced_chunks(clean_plain, target_syllables=5, max_syllables=6)
    total_w = sum(max(1, len(c.split())) for c in chunks) or 1
    fallback_cues: list[dict[str, Any]] = []
    cur = 0.0
    for ch in chunks:
        dur = total_dur * (max(1, len(ch.split())) / total_w)
        fallback_cues.append({"start": cur, "end": min(total_dur, cur + dur), "text": ch})
        cur += dur
    return fallback_cues


def _encode_voiceover_mp3_from_wav(
    raw_vo_wav: Path,
    audio_out: Path,
    *,
    voice_firmness: bool = False,
    voice_eq_preset: str = "",
) -> None:
    tmp_mp3 = atomic_tmp_media_path(audio_out, "vo")
    try:
        eq_preset = (voice_eq_preset or "").strip().lower()
        if eq_preset == "warm_roudoku":
            # Warm Japanese storytelling EQ: +2.4dB 185Hz chest warmth, -1.8dB 3.4kHz synthetic glare dip
            roudoku_af = (
                "highpass=f=70,"
                "equalizer=f=185:t=q:w=1.1:g=2.4,"
                "equalizer=f=3400:t=q:w=1.4:g=-1.8,"
                "acompressor=threshold=-20dB:ratio=2.0:attack=18:release=180"
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(raw_vo_wav.resolve()),
                    "-af", roudoku_af, "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k",
                    str(tmp_mp3.resolve()),
                ],
                capture_output=True,
                check=True,
            )
        elif voice_firmness:
            # Pure Passive Linear EQ (ZERO dynamic de-esser modulation, ZERO double-compression, ZERO distortion!):
            # Gentle +1.0dB 240Hz warmth, -2.2dB 3.15kHz glare dip, -3.2dB >6.2kHz silk shelf, 12.5kHz smooth rolloff
            warm_af = (
                "highpass=f=75,"
                "equalizer=f=320:t=q:w=1.4:g=-1.5,"
                "equalizer=f=2800:t=q:w=1.2:g=0.8,"
                "treble=f=9500:t=s:w=0.7:g=0.6"
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(raw_vo_wav.resolve()),
                    "-af", warm_af, "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k",
                    str(tmp_mp3.resolve()),
                ],
                capture_output=True,
                check=True,
            )
        else:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(raw_vo_wav.resolve()),
                    "-ar", "48000", "-c:a", "libmp3lame", "-b:a", "256k",
                    str(tmp_mp3.resolve()),
                ],
                capture_output=True,
                check=True,
            )
        os.replace(tmp_mp3, audio_out)
    finally:
        tmp_mp3.unlink(missing_ok=True)


def synthesize_vieneu_per_scene_cached(
    scenes_cfg: list[dict[str, Any]],
    audio_out: Path,
    cache_mgr: BuildCacheManager,
    *,
    vndub_cmd: str = r"D:\vndub\vndub\vndub.cmd",
    voice: str = "Thiện Minh",
    speed: float = 1.00,
    vndub_style: str = "podcast",
    lufs: float = -16.0,
    max_words_per_cue: int = 6,
    enable_qc: bool = True,
    voice_firmness: bool = False,
    takes: int = 1,
    aspect_mode: str = "short_9x16",
    reference_plain_text: str = "",
    default_inter_scene_pause_sec: float = INTER_SCENE_PAUSE_DEFAULT_SEC,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Incremental Per-Scene VieNeu TTS:
    - Hashes each scene independently (text + voice + speed + style + scene-local pronunciation dict).
    - Re-synthesizes ONLY modified scenes; reuses lossless 48kHz WAV + SRT for unchanged scenes.
    - Returns `(cues, scene_audio_spans)` with exact sample-level scene boundaries.
    """
    base_dict_json = Path(__file__).resolve().parent.parent / "config" / "pronunciation_vi.json"
    cache_mgr.stats["voice_mode"] = "per_scene"
    scene_items: list[dict[str, Any]] = []
    stitch_sig_items: list[dict[str, Any]] = []
    all_directed_parts: list[str] = []

    for s_idx, sc in enumerate(scenes_cfg):
        raw_narr = (sc.get("narration") or "").strip()
        if not raw_narr:
            continue
        clean_sc, directed_sc, _ = sanitize_narration_and_extract_highlights(raw_narr)
        tts_ready_sc = expand_special_symbols_for_tts(directed_sc)
        all_directed_parts.append(tts_ready_sc)

        # Scene-local pronunciation dict so editing Scene N never invalidates Scenes 1..N-1
        dict_key = canonical_json_hash({"text": clean_sc, "base": file_stat_fingerprint(base_dict_json)}, length=16)
        scene_dict_path = cache_mgr.voice_dir / f"dict_{dict_key}.json"
        if not scene_dict_path.exists():
            build_runtime_pronunciation_dict(clean_sc, base_dict_json, scene_dict_path)
        pron_hash = file_content_sha256(scene_dict_path)

        sc_hash = compute_scene_tts_hash(
            tts_ready_text=tts_ready_sc,
            voice=voice,
            speed=speed,
            vndub_style=vndub_style,
            lufs=lufs,
            enable_qc=enable_qc,
            takes=takes,
            pron_dict_hash=pron_hash,
        )
        wav_c = cache_mgr.voice_dir / f"scene_{sc_hash[:16]}.wav"
        srt_c = cache_mgr.voice_dir / f"scene_{sc_hash[:16]}.srt"
        txt_c = cache_mgr.voice_dir / f"scene_{sc_hash[:16]}.txt"
        pause_after = float(sc.get("pause_after_s", default_inter_scene_pause_sec))

        if wav_c.exists() and wav_c.stat().st_size > 1024 and srt_c.exists():
            cache_mgr.stats["voice_hits"] += 1
        else:
            cache_mgr.stats["voice_misses"] += 1
            txt_c.write_text(tts_ready_sc + "\n", encoding="utf-8")
            tmp_raw_wav = atomic_tmp_media_path(wav_c, f"raw_{s_idx}")
            tmp_raw_srt = tmp_raw_wav.with_suffix(".srt")
            cmd = [
                vndub_cmd,
                "speak",
                "-f",
                str(txt_c.resolve()),
                "-o",
                str(tmp_raw_wav.resolve()),
                "--engine",
                "vieneu",
                "--voice",
                voice,
                "--style",
                vndub_style,
                "--speed",
                f"{speed:.2f}",
                "--takes",
                str(max(1, int(takes))),
                "--lufs",
                str(min(-15.5, float(lufs))),
                "--qc",
                "on" if enable_qc else "off",
                "--cast",
                "off",
                "--no-gemini",
                "--dict",
                str(scene_dict_path.resolve()),
            ]
            try:
                res = subprocess.run(cmd, cwd=str(Path(vndub_cmd).parent), capture_output=True, text=True)
                if res.returncode != 0 or not tmp_raw_wav.exists():
                    raise RuntimeError(
                        f"VieNeu vndub speak failed on scene #{s_idx + 1} ({sc.get('scene_id', '')}, rc={res.returncode}): "
                        f"{res.stderr or res.stdout}"
                    )
                if res.stdout:
                    for ln in res.stdout.splitlines():
                        if "QC Whisper" in ln or "Sửa đuôi" in ln:
                            console.print(f"   [dim][{sc.get('scene_id', f's{s_idx+1}')}] {ln.strip()}[/dim]")
                normalize_wav_to_48k_pcm(tmp_raw_wav, wav_c)
                if tmp_raw_srt.exists():
                    os.replace(tmp_raw_srt, srt_c)
                else:
                    srt_c.write_text("", encoding="utf-8")
            finally:
                tmp_raw_wav.unlink(missing_ok=True)
                tmp_raw_srt.unlink(missing_ok=True)

        cache_mgr.mark_active(wav_c)
        cache_mgr.mark_active(srt_c)
        cache_mgr.mark_active(scene_dict_path)
        scene_items.append(
            {
                "scene_idx": s_idx,
                "scene_id": str(sc.get("scene_id") or f"scene_{s_idx + 1}"),
                "wav_path": wav_c,
                "srt_path": srt_c,
                "clean_text": clean_sc,
                "pause_after": pause_after,
            }
        )
        stitch_sig_items.append({"hash": sc_hash, "pause_after": round(pause_after, 3)})

    # Keep run_dir/narration_directed.txt up to date for inspection/auditing
    (audio_out.parent / "narration_directed.txt").write_text(
        "\n\n".join(all_directed_parts) + "\n", encoding="utf-8"
    )

    target_srt = audio_out.with_suffix(".srt")
    stitch_hash = canonical_json_hash(
        {
            "scenes": stitch_sig_items,
            "voice_firmness": bool(voice_firmness),
        }
    )
    cached_spans = cache_mgr.get("scene_audio_spans")
    if (
        audio_out.exists()
        and audio_out.stat().st_size > 1024
        and target_srt.exists()
        and cache_mgr.get("voice_stitch_hash") == stitch_hash
        and isinstance(cached_spans, list)
        and len(cached_spans) == len(scene_items)
    ):
        scene_audio_spans = cached_spans
    else:
        stitched_wav = audio_out.with_name("voiceover_stitched_48k.wav")
        try:
            scene_audio_spans = stitch_scene_wavs_and_srts(scene_items, stitched_wav, target_srt)
            _encode_voiceover_mp3_from_wav(stitched_wav, audio_out, voice_firmness=voice_firmness)
        finally:
            stitched_wav.unlink(missing_ok=True)
        cache_mgr.set("voice_stitch_hash", stitch_hash)
        cache_mgr.set("scene_audio_spans", scene_audio_spans)

    console.print(
        f"   [dim]Voice Scene Cache: {cache_mgr.stats['voice_hits']}/{len(scene_items)} reused, "
        f"{cache_mgr.stats['voice_misses']} synthesized[/dim]"
    )

    cues = parse_srt_and_split_short_cues(
        target_srt,
        max_words_per_cue=max_words_per_cue,
        aspect_mode=aspect_mode,
        reference_plain_text=reference_plain_text,
    )
    if cues:
        return cues, scene_audio_spans

    total_dur = probe_duration(audio_out)
    chunks = split_clause_into_balanced_chunks(reference_plain_text, target_syllables=5, max_syllables=6)
    total_w = sum(max(1, len(c.split())) for c in chunks) or 1
    fallback_cues: list[dict[str, Any]] = []
    cur = 0.0
    for ch in chunks:
        dur = total_dur * (max(1, len(ch.split())) / total_w)
        fallback_cues.append({"start": cur, "end": min(total_dur, cur + dur), "text": ch})
        cur += dur
    return fallback_cues, scene_audio_spans


def _trim_pcm_wav_edges(wav_path: Path, threshold: int = 250, keep_sec: float = 0.04) -> float:
    """
    Trim leading/trailing near-silence of a 16-bit mono PCM WAV in place so inserted
    punctuation pauses are exact (Edge pads every utterance). Returns seconds cut from the head.
    """
    import array
    import wave as _wave

    with _wave.open(str(wav_path), "rb") as w_in:
        params = w_in.getparams()
        frames = w_in.readframes(w_in.getnframes())
    if params.sampwidth != 2 or params.nchannels != 1 or not frames:
        return 0.0
    samples = array.array("h", frames)
    n = len(samples)
    first = next((i for i in range(n) if abs(samples[i]) > threshold), None)
    if first is None:
        return 0.0
    last = next(i for i in range(n - 1, -1, -1) if abs(samples[i]) > threshold)
    keep = int(keep_sec * params.framerate)
    start = max(0, first - keep)
    end = min(n, last + keep + 1)
    if start == 0 and end == n:
        return 0.0
    with _wave.open(str(wav_path), "wb") as w_out:
        w_out.setnchannels(1)
        w_out.setsampwidth(2)
        w_out.setframerate(params.framerate)
        w_out.writeframes(samples[start:end].tobytes())
    return start / float(params.framerate)


async def _synthesize_ja_paused_scene(
    clean_text: str,
    wav_out: Path,
    srt_out: Path,
    cache_mgr: BuildCacheManager,
    *,
    voice: str,
    rate: str,
    engine_tag: str,
    max_words_per_cue: int,
    aspect_mode: str,
    pause_profile: dict[str, Any],
    ja_extra_readings: dict[str, str] | None,
    aivis_client: Any = None,
    aivis_cast: Any = None,
    dialogue_turns: list[dict[str, Any]] | None = None,
    edge_voice_cast: dict[str, dict[str, Any]] | None = None,
    base_engine_tag: str = "",
) -> None:
    """Synthesize one Japanese scene sentence-by-sentence (optionally role-cast per turn) and join with pauses (間)."""
    use_aivis = aivis_client is not None or aivis_cast is not None
    if dialogue_turns:
        sanitized_turns: list[dict[str, Any]] = []
        for t in dialogue_turns:
            if not isinstance(t, dict):
                continue
            t_clean, _, _ = sanitize_narration_and_extract_highlights(str(t.get("text") or ""))
            if t_clean.strip():
                sanitized_turns.append(
                    {
                        "speaker": str(t.get("speaker") or "narrator").strip() or "narrator",
                        "style": str(t.get("style") or "").strip(),
                        "text": t_clean.strip(),
                    }
                )
        turn_segments = split_ja_turns_for_pauses(sanitized_turns, pause_profile)
    else:
        turn_segments = [
            {"text": s, "pause": p, "speaker": "narrator", "style": ""}
            for s, p in split_ja_for_pauses(clean_text, pause_profile)
        ]

    seg_items: list[dict[str, Any]] = []
    prefix = "aivis_seg" if use_aivis else "edge_seg"
    pause_fp = canonical_json_hash(pause_profile or {})[:10]
    for g_idx, item in enumerate(turn_segments):
        seg_text = item["text"]
        seg_pause = float(item["pause"])
        spk_role = item.get("speaker") or "narrator"
        style_ovr = item.get("style") or ""

        seg_aivis = aivis_cast.client_for(spk_role, style_ovr) if aivis_cast is not None else aivis_client
        seg_voice = voice
        seg_rate = rate
        seg_pitch = "+0Hz"
        cast_edge_spec = aivis_cast.edge_spec_for(spk_role) if aivis_cast is not None else None
        if cast_edge_spec is not None:
            seg_aivis = None
            seg_voice = str(cast_edge_spec.get("voice") or voice)
            seg_rate = str(cast_edge_spec.get("rate") or "-6%")
            seg_pitch = str(cast_edge_spec.get("pitch") or "+0Hz")
        elif not use_aivis and edge_voice_cast and spk_role in edge_voice_cast:
            ev_spec = edge_voice_cast[spk_role]
            seg_voice = str(ev_spec.get("voice") or ev_spec.get("speaker") or voice)
            seg_rate = str(ev_spec.get("rate") or rate)
            seg_pitch = str(ev_spec.get("pitch") or "+0Hz")

        seg_prefix = "aivis_seg" if seg_aivis is not None else "edge_seg"
        if cast_edge_spec is not None:
            seg_tag = (
                f"edge_hybrid_{seg_pitch}_{base_engine_tag or engine_tag}"
                f"_japause_{pause_fp}_seg_trim_v1"
            )
        elif aivis_cast is not None and seg_aivis is not None:
            seg_tag = (
                f"aivis_{canonical_json_hash(seg_aivis.signature())[:12]}_{base_engine_tag or engine_tag}"
                f"_japause_{pause_fp}_seg_trim_v1"
            )
        else:
            seg_tag = f"{engine_tag}_{seg_pitch}_seg_trim_v1" if seg_pitch != "+0Hz" else f"{engine_tag}_seg_trim_v1"

        seg_hash = compute_edge_scene_tts_hash(
            text=seg_text, voice=seg_voice, rate=seg_rate, aspect_mode=aspect_mode, engine_tag=seg_tag
        )
        seg_wav = cache_mgr.voice_dir / f"{seg_prefix}_{seg_hash[:16]}.wav"
        seg_srt = cache_mgr.voice_dir / f"{seg_prefix}_{seg_hash[:16]}.srt"
        if seg_aivis is not None and not (seg_wav.exists() and seg_wav.stat().st_size > 512 and seg_srt.exists()):
            from aivis_tts import proportional_cues

            # Words enforced by the engine user dictionary keep their Kanji (preserving BERT expressive prosody!);
            # only non-eligible multi-word/punctuation entries in `tts_reading_notes` fall back to kana replacements.
            dict_skip = set(getattr(seg_aivis, "dict_surfaces", ()) or ())
            tts_text, _, _ = prepare_ja_tts_text(seg_text, extra_entries=ja_extra_readings, skip_surfaces=dict_skip)
            raw_wav = atomic_tmp_media_path(seg_wav, f"aivis_{g_idx}").with_suffix(".wav")
            try:
                raw_wav.write_bytes(await asyncio.to_thread(seg_aivis.synthesize_wav, tts_text))
                import wave as _wave

                normalize_wav_to_48k_pcm(raw_wav, seg_wav)
                _trim_pcm_wav_edges(seg_wav)
                with _wave.open(str(seg_wav), "rb") as w_seg:
                    seg_dur = w_seg.getnframes() / float(w_seg.getframerate())
                write_srt(proportional_cues(seg_text, seg_dur), seg_srt)
            finally:
                raw_wav.unlink(missing_ok=True)
        elif not (seg_wav.exists() and seg_wav.stat().st_size > 512 and seg_srt.exists()):
            tmp_mp3 = atomic_tmp_media_path(seg_wav, f"seg_{g_idx}").with_suffix(".mp3")
            try:
                cues = await synthesize_voice_and_cues(
                    seg_text,
                    tmp_mp3,
                    voice=seg_voice,
                    rate=seg_rate,
                    pitch=seg_pitch,
                    max_words_per_cue=max_words_per_cue,
                    aspect_mode=aspect_mode,
                    voice_firmness=False,
                    ja_extra_readings=ja_extra_readings,
                )
                normalize_wav_to_48k_pcm(tmp_mp3, seg_wav)
                lead_cut = _trim_pcm_wav_edges(seg_wav)
                shifted = [
                    {**c, "start": max(0.0, float(c["start"]) - lead_cut), "end": max(0.02, float(c["end"]) - lead_cut)}
                    for c in cues
                ]
                write_srt(shifted, seg_srt)
            finally:
                tmp_mp3.unlink(missing_ok=True)
        cache_mgr.mark_active(seg_wav)
        cache_mgr.mark_active(seg_srt)
        seg_items.append(
            {"scene_idx": g_idx, "scene_id": f"seg_{g_idx}", "wav_path": seg_wav, "srt_path": seg_srt, "pause_after": seg_pause}
        )
    stitch_scene_wavs_and_srts(seg_items, wav_out, srt_out, lead_pad_sec=0.0, tail_pad_sec=0.0)


async def synthesize_edge_per_scene_cached(
    scenes_cfg: list[dict[str, Any]],
    audio_out: Path,
    cache_mgr: BuildCacheManager,
    *,
    voice: str,
    rate: str = "+4%",
    engine_tag: str = "edge_phonetic_v2",
    max_words_per_cue: int = 6,
    voice_firmness: bool = False,
    aspect_mode: str = "long_16x9",
    default_inter_scene_pause_sec: float = INTER_SCENE_PAUSE_DEFAULT_SEC,
    pause_profile: dict[str, Any] | None = None,
    ja_extra_readings: dict[str, str] | None = None,
    aivis_client: Any = None,
    aivis_cast: Any = None,
    edge_voice_cast: dict[str, dict[str, Any]] | None = None,
    voice_eq_preset: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Incremental Per-Scene Edge-TTS / AivisSpeech (`ja`, `pl`, `de`, ...):
    - Synthesizes each scene independently into cached 48kHz mono PCM WAV + SRT (supporting role-based `dialogue_turns`).
    - Stitches scenes via `stitch_scene_wavs_and_srts` with 140ms lead pad, natural
      inter-scene breathing pauses (`pause_after_s` / `inter_scene_pause_sec`),
      and sample-accurate `scene_audio_spans` for zero-drift visual lock.
    - Encodes final 48kHz 256kbps MP3 with optional Linear Warm Broadcast EQ (`voice_firmness`).
    """
    raw_base_engine_tag = engine_tag
    effective_engine_tag = (
        f"{engine_tag}_pl_numeral_v1"
        if (voice or "").strip().lower().startswith("pl-") and "pl_numeral" not in engine_tag
        else engine_tag
    )
    use_aivis = aivis_client is not None or aivis_cast is not None
    if aivis_cast is not None:
        pause_profile = pause_profile or {}
        effective_engine_tag = (
            f"aivis_cast_{canonical_json_hash(aivis_cast.signature())[:12]}_{engine_tag}"
            f"_japause_{canonical_json_hash(pause_profile)[:10]}"
        )
    elif aivis_client is not None:
        # AivisSpeech is always synthesized sentence-by-sentence (cues come from sentence spans)
        pause_profile = pause_profile or {}
        effective_engine_tag = (
            f"aivis_{canonical_json_hash(aivis_client.signature())[:12]}_{engine_tag}"
            f"_japause_{canonical_json_hash(pause_profile)[:10]}"
        )
    elif pause_profile and (voice or "").strip().lower().startswith("ja-"):
        effective_engine_tag += "_japause_" + canonical_json_hash(pause_profile)[:10]
        if edge_voice_cast:
            effective_engine_tag += "_cast_" + canonical_json_hash(edge_voice_cast)[:10]
    cache_mgr.stats["voice_mode"] = "aivis_cast_per_scene" if aivis_cast is not None else ("aivis_per_scene" if use_aivis else "edge_per_scene")
    scene_items: list[dict[str, Any]] = []
    stitch_sig_items: list[dict[str, Any]] = []
    all_clean_parts: list[str] = []

    for s_idx, sc in enumerate(scenes_cfg):
        raw_narr = (sc.get("narration") or "").strip()
        if not raw_narr:
            continue
        clean_sc, _, _ = sanitize_narration_and_extract_highlights(raw_narr)
        all_clean_parts.append(clean_sc)
        sc_turns = sc.get("dialogue_turns") if isinstance(sc.get("dialogue_turns"), list) and sc.get("dialogue_turns") else None
        hash_text = (
            clean_sc + "\n__turns__:" + json.dumps(sc_turns, ensure_ascii=False, sort_keys=True)
            if sc_turns and (aivis_cast is not None or edge_voice_cast)
            else clean_sc
        )
        sc_hash = compute_edge_scene_tts_hash(
            text=hash_text,
            voice=voice,
            rate=rate,
            aspect_mode=aspect_mode,
            engine_tag=effective_engine_tag,
        )
        wav_c = cache_mgr.voice_dir / f"edge_scene_{sc_hash[:16]}.wav"
        srt_c = cache_mgr.voice_dir / f"edge_scene_{sc_hash[:16]}.srt"
        pause_after = float(sc.get("pause_after_s", default_inter_scene_pause_sec))

        use_ja_pauses = use_aivis or (
            bool(pause_profile) and (voice or "").strip().lower().startswith("ja-")
        ) or bool(sc_turns and edge_voice_cast)
        if wav_c.exists() and wav_c.stat().st_size > 1024 and srt_c.exists():
            cache_mgr.stats["voice_hits"] += 1
        elif use_ja_pauses:
            cache_mgr.stats["voice_misses"] += 1
            await _synthesize_ja_paused_scene(
                clean_sc,
                wav_c,
                srt_c,
                cache_mgr,
                voice=voice,
                rate=rate,
                engine_tag=effective_engine_tag,
                max_words_per_cue=max_words_per_cue,
                aspect_mode=aspect_mode,
                pause_profile=pause_profile or {},
                ja_extra_readings=ja_extra_readings,
                aivis_client=aivis_client,
                aivis_cast=aivis_cast,
                dialogue_turns=sc_turns,
                edge_voice_cast=edge_voice_cast,
                base_engine_tag=raw_base_engine_tag,
            )
        else:
            cache_mgr.stats["voice_misses"] += 1
            tmp_mp3 = atomic_tmp_media_path(wav_c, f"edge_{s_idx}").with_suffix(".mp3")
            try:
                scene_cues = await synthesize_voice_and_cues(
                    clean_sc,
                    tmp_mp3,
                    voice=voice,
                    rate=rate,
                    max_words_per_cue=max_words_per_cue,
                    aspect_mode=aspect_mode,
                    voice_firmness=False,
                    **({"ja_extra_readings": ja_extra_readings} if ja_extra_readings else {}),
                )
                normalize_wav_to_48k_pcm(tmp_mp3, wav_c)
                write_srt(scene_cues, srt_c)
            finally:
                tmp_mp3.unlink(missing_ok=True)

        cache_mgr.mark_active(wav_c)
        cache_mgr.mark_active(srt_c)
        scene_items.append(
            {
                "scene_idx": s_idx,
                "scene_id": str(sc.get("scene_id") or f"scene_{s_idx + 1}"),
                "wav_path": wav_c,
                "srt_path": srt_c,
                "clean_text": clean_sc,
                "pause_after": pause_after,
            }
        )
        stitch_sig_items.append({"hash": sc_hash, "pause_after": round(pause_after, 3)})

    target_srt = audio_out.with_suffix(".srt")
    stitch_hash = canonical_json_hash(
        {
            "scenes": stitch_sig_items,
            "voice_firmness": bool(voice_firmness),
            **({"voice_eq_preset": voice_eq_preset} if voice_eq_preset else {}),
            "engine": engine_tag,
        }
    )
    cached_spans = cache_mgr.get("scene_audio_spans")
    if (
        audio_out.exists()
        and audio_out.stat().st_size > 1024
        and target_srt.exists()
        and cache_mgr.get("edge_voice_stitch_hash") == stitch_hash
        and isinstance(cached_spans, list)
        and len(cached_spans) == len(scene_items)
    ):
        scene_audio_spans = cached_spans
    else:
        stitched_wav = audio_out.with_name("voiceover_edge_stitched_48k.wav")
        try:
            scene_audio_spans = stitch_scene_wavs_and_srts(scene_items, stitched_wav, target_srt)
            _encode_voiceover_mp3_from_wav(
                stitched_wav, audio_out, voice_firmness=voice_firmness, voice_eq_preset=voice_eq_preset
            )
        finally:
            stitched_wav.unlink(missing_ok=True)
        cache_mgr.set("edge_voice_stitch_hash", stitch_hash)
        cache_mgr.set("scene_audio_spans", scene_audio_spans)

    console.print(
        f"   [dim]Edge Voice Scene Cache: {cache_mgr.stats['voice_hits']}/{len(scene_items)} reused, "
        f"{cache_mgr.stats['voice_misses']} synthesized[/dim]"
    )
    cues = parse_raw_srt_blocks(target_srt)
    if cues:
        return cues, scene_audio_spans

    total_dur = probe_duration(audio_out)
    joined_clean = " ".join(all_clean_parts).strip()
    if not joined_clean:
        return [], scene_audio_spans
    return [{"start": 0.0, "end": max(0.3, total_dur), "text": joined_clean}], scene_audio_spans


def write_srt(cues: list[dict[str, Any]], srt_path: Path) -> None:
    blocks: list[str] = []
    for idx, c in enumerate(cues, 1):
        blocks.append(
            f"{idx}\n{format_srt_time(c['start'])} --> {format_srt_time(c['end'])}\n{c['text']}\n"
        )
    srt_path.write_text("\n".join(blocks), encoding="utf-8")


def escape_ass_text(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


HIGHLIGHT_POWER_WORDS = {
    "nhưng",
    "bí",
    "mật",
    "sự",
    "thật",
    "nguyên",
    "lý",
    "cơ",
    "chế",
    "nổ",
    "cấm",
    "đắt",
    "giá",
    "đột",
    "phá",
    "tử",
    "huyệt",
    "sốc",
    "không",
    "tưởng",
}


def format_ass_smart_highlight(raw_cue: str) -> str:
    """
    Modern viral subtitle styling (Zack D. Films / Cleo Abram / Spiderum pattern):
    - Crisp White (#FFFFFF) primary text so eyes never fatigue
    - Selective Gold/Yellow (&H0000EAFF&) ONLY on numbers/units or *starred* / power words
    - Subtle 75ms scale pop-in animation
    """
    tokens = raw_cue.strip().split()
    styled_parts: list[str] = []
    for tok in tokens:
        starred = tok.startswith("*") and tok.endswith("*") and len(tok) > 2
        clean_tok = tok[1:-1] if starred else tok
        esc = escape_ass_text(clean_tok)
        has_digit = bool(re.search(r"\d", clean_tok))
        norm_w = re.sub(r"[^\w]", "", clean_tok.lower())
        if starred or has_digit or norm_w in HIGHLIGHT_POWER_WORDS:
            styled_parts.append(r"{\c&H0000EAFF&}" + esc + r"{\c&H00FFFFFF&}")
        else:
            styled_parts.append(esc)
    pop_tag = r"{\fscx93\fscy93\t(0,75,\fscx100\fscy100)}"
    return pop_tag + " ".join(styled_parts)


def write_ass(
    cues: list[dict[str, Any]],
    hook_banner: str,
    total_dur: float,
    ass_path: Path,
    brand_tag: str = "",
    show_hook_banner: bool = False,
    callouts: list[dict[str, Any]] | None = None,
    highlight_phrases: list[str] | None = None,
    impact_phrases: list[str] | None = None,
    loc_spans: list[dict[str, Any]] | None = None,
    clean_kinetic: bool = False,
    aspect_mode: str = "short_9x16",
    burn_subtitles: bool = True,
    target_market: str = "vi",
    subtitle_font: str = "",
    hook_banner_duration_sec: float | None = None,
    chapter_cards: list[dict[str, Any]] | None = None,
    senior_roudoku_telop: bool = False,
) -> int:
    is_long_16x9 = aspect_mode == "long_16x9"
    play_w, play_h = (1920, 1080) if is_long_16x9 else (1080, 1920)
    mkt = (target_market or "vi").strip().lower().split("-")[0]
    base_font = (subtitle_font or "").strip() or ("Yu Gothic" if mkt == "ja" else "Segoe UI")
    loc_font = (subtitle_font or "").strip() or ("Yu Gothic" if mkt == "ja" else "Consolas")
    is_senior_ja = bool(is_long_16x9 and mkt == "ja" and (senior_roudoku_telop or "mincho" in base_font.lower()))
    wrap_style = 2 if (mkt == "ja" and is_long_16x9) else 0
    if is_long_16x9:
        if is_senior_ja:
            # Senior-friendly 16:9 Roudoku Telop (55-75+ eyes): 76px Mincho on warm dark band, crisp legibility
            sub_style_line = (
                f"Style: SubStyle,{base_font},76,&H00ECF6FA,&H000000FF,&H3214100D,&H3214100D,"
                "-1,0,0,0,100,100,0.8,0,3,18,0,2,96,96,44,1"
            )
        else:
            # Documentary 16:9 hardsub fallback: +25% font size (65px), 7-9 words/line, 75% opacity #0D1117 dark strip
            sub_style_line = (
                f"Style: SubStyle,{base_font},65,&H00FAF8F5,&H000000FF,&H4017110D,&H4017110D,"
                "-1,0,0,0,100,100,0.4,0,3,16,0,2,140,140,48,1"
            )
        hook_style_line = (
            f"Style: HookBanner,{base_font},54,&H00FFFFFF,&H000000FF,&H001818D6,&HCC1818D6,"
            "-1,0,0,0,100,100,1,0,3,16,0,8,60,60,170,1"
        )
        callout_fs, callout_mv = 42, 50
        loc_fs, loc_mv = 26, 36
        brand_fs, brand_mr, brand_mv = 28, 52, 36
    else:
        # Modern 9:16 Shorts / Reels style centered in safe-zone above UI chrome
        if mkt == "ja":
            # High-contrast Japanese Shorts Telop: bold 76px on #0D1117 80% dark strip, clear of right buttons & bottom UI
            sub_margin_v = 475
            sub_fs = 76
            sub_margin_l, sub_margin_r = 52, 136
            sub_style_line = (
                f"Style: SubStyle,{base_font},{sub_fs},&H00FAF8F5,&H000000FF,&H3317110D,&H3317110D,"
                f"-1,0,0,0,100,100,0.4,0,3,16,0,2,{sub_margin_l},{sub_margin_r},{sub_margin_v},1"
            )
            # Top Hook Banner (1/3 upper safe-zone, 0-6s default) for mute-scroll stop power on Japanese Shorts Feed
            hook_style_line = (
                f"Style: HookBanner,{base_font},62,&H00FFFFFF,&H000000FF,&H2416110D,&H2416110D,"
                "-1,0,0,0,100,100,1.0,0,3,18,0,8,56,56,175,1"
            )
        else:
            sub_margin_v = 505 if clean_kinetic else 485
            sub_fs = 74 if clean_kinetic else 70
            sub_outline = 6.0 if clean_kinetic else 5.0
            sub_margin_l, sub_margin_r = 64, 64
            sub_style_line = (
                f"Style: SubStyle,{base_font},{sub_fs},&H00FAF8F5,&H000000FF,&H00000000,&H98000000,"
                f"-1,0,0,0,100,100,0.4,0,1,{sub_outline},4.0,2,{sub_margin_l},{sub_margin_r},{sub_margin_v},1"
            )
            hook_style_line = (
                f"Style: HookBanner,{base_font},56,&H00FFFFFF,&H000000FF,&H001818D6,&HCC1818D6,"
                "-1,0,0,0,100,100,1,0,3,16,0,8,60,60,175,1"
            )
        callout_fs, callout_mv = 52, 195
        loc_fs, loc_mv = 29, 80
        brand_fs, brand_mr, brand_mv = 32, 44, 82

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {play_w}
PlayResY: {play_h}
WrapStyle: {wrap_style}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{sub_style_line}
Style: CalloutCard,{base_font},{callout_fs},&H0038FFAA,&H000000FF,&H00121810,&HB8121810,-1,0,0,0,100,100,0.8,0,3,14,0,8,70,70,{callout_mv},1
Style: ChapterCard,{base_font},62,&H0078C8F2,&H000000FF,&H2216120E,&H2216120E,-1,0,0,0,100,100,2.2,0,3,22,0,8,120,120,96,1
Style: LocBadge,{loc_font},{loc_fs},&H00E6F2EA,&H000000FF,&H000E1612,&HB00E1612,-1,0,0,0,100,100,1.4,0,3,10,0,7,42,42,{loc_mv},1
{hook_style_line}
Style: BrandTag,{base_font},{brand_fs},&H45FFFFFF,&H000000FF,&H75000000,&H80000000,-1,0,0,0,100,100,0.6,0,1,2.5,1,9,40,{brand_mr},{brand_mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    if brand_tag.strip() and not clean_kinetic:
        events.append(
            f"Dialogue: 3,0:00:00.00,{format_ass_time(total_dur)},BrandTag,,0,0,0,,{escape_ass_text(brand_tag.strip())}"
        )
    for ls in loc_spans or []:
        l_txt = re.sub(r"[*_~`|<>{}]+", "", (ls.get("loc_tag") or "")).strip()
        l_st = float(ls.get("start", 0.0))
        l_en = float(ls.get("end", 0.0))
        if l_txt and l_en > l_st + 0.3:
            events.append(
                f"Dialogue: 3,{format_ass_time(l_st)},{format_ass_time(l_en)},LocBadge,,0,0,0,,{{\\fad(100,100)}}{escape_ass_text(l_txt.upper())}"
            )
    if show_hook_banner and hook_banner.strip():
        default_hb_dur = 6.0 if not is_long_16x9 else 4.0
        req_hb_dur = default_hb_dur if hook_banner_duration_sec is None else float(hook_banner_duration_sec)
        hook_end = total_dur if req_hb_dur <= 0 else min(total_dur, req_hb_dur)
        hb_raw = hook_banner.strip()
        hb_parts = [p.strip() for p in re.split(r"[|｜\n]+", hb_raw) if p.strip()]
        if not is_long_16x9 and mkt == "ja" and len(hb_parts) >= 2:
            # Two-tier Japanese Shorts Hook Banner: instant 100% opacity at frame 0 (no fade-in) + Brass Gold / Crisp White
            hb_text = (
                r"{\fad(0,180)\c&H004FBDF0&}"
                + escape_ass_text(hb_parts[0])
                + r"\N{\c&H00FFFFFF&}"
                + escape_ass_text(" ".join(hb_parts[1:]))
            )
        else:
            hb_disp = hb_raw if mkt == "ja" else hb_raw.upper()
            hb_text = r"{\fad(0,180)}" + escape_ass_text(hb_disp)
        events.append(
            f"Dialogue: 2,0:00:00.00,{format_ass_time(hook_end)},HookBanner,,0,0,0,,{hb_text}"
        )
    for co in callouts or []:
        c_txt = re.sub(r"[*_~`|<>{}]+", "", (co.get("text") or "")).strip()
        c_st = float(co.get("start", 0.0))
        c_en = float(co.get("end", c_st + 3.5))
        if c_txt and c_en > c_st:
            pop = r"{\fscx90\fscy90\t(0,110,\fscx100\fscy100)}"
            events.append(
                f"Dialogue: 2,{format_ass_time(c_st)},{format_ass_time(c_en)},CalloutCard,,0,0,0,,{pop}{escape_ass_text(c_txt.upper())}"
            )
    for cc in chapter_cards or []:
        cc_txt = re.sub(r"[*_~`|<>{}]+", "", str(cc.get("title") or "")).strip()
        cc_st = max(0.0, float(cc.get("start_s", 0.0)))
        cc_en = min(total_dur, cc_st + float(cc.get("duration_s", 3.6)))
        if cc_txt and cc_en > cc_st + 0.6:
            events.append(
                f"Dialogue: 2,{format_ass_time(cc_st)},{format_ass_time(cc_en)},ChapterCard,,0,0,0,,{{\\fad(320,480)}}{escape_ass_text(cc_txt)}"
            )
    from ja_editorial import wrap_ja_telop_two_lines

    for c in cues:
        clean_plain = re.sub(r"[*_~`|<>{}]+", "", c["text"]).strip()
        c["text"] = clean_plain
        if burn_subtitles:
            if mkt == "ja":
                clean_plain = re.sub(
                    r"(?<=[\u3040-\u30ff\u4e00-\u9fff])\s+(?=[\u3040-\u30ff\u4e00-\u9fff0-9A-Za-z「『（])",
                    "",
                    clean_plain,
                )
            disp_txt = clean_plain.lstrip("。、").rstrip("。、") if (mkt == "ja" and not is_long_16x9) else clean_plain
            if mkt == "ja" and is_long_16x9 and "\n" not in disp_txt:
                disp_txt = wrap_ja_telop_two_lines(disp_txt, max_line_chars=18 if is_senior_ja else 22)
            elif mkt == "ja" and not is_long_16x9 and "\n" not in disp_txt and len(disp_txt) > 13:
                # Auto-wrap Japanese Shorts Telop cleanly at <=12 chars/line so 76px text never clips edges
                lines_ja: list[str] = []
                rem = disp_txt
                while len(rem) > 13:
                    split_at = 12
                    for p_idx in range(min(13, len(rem) - 1), 6, -1):
                        if rem[p_idx - 1] in "、。！？）」』・":
                            split_at = p_idx
                            break
                    lines_ja.append(rem[:split_at])
                    rem = rem[split_at:]
                if rem:
                    lines_ja.append(rem)
                disp_txt = "\n".join(lines_ja[:2])
            if disp_txt:
                events.append(
                    f"Dialogue: 1,{format_ass_time(c['start'])},{format_ass_time(c['end'])},SubStyle,,0,0,0,,{format_ass_phrase_highlight(disp_txt, highlight_phrases, impact_phrases, is_long_16x9=is_long_16x9)}"
                )
    full_ass_content = header + "\n".join(events) + "\n"
    verify_clean_subtitles(cues, full_ass_content)
    ass_path.write_text(full_ass_content, encoding="utf-8-sig")
    return len(events)


def _norm_sync_words(text: str) -> list[str]:
    clean = re.sub(r"\[[^\]]+\]", " ", text or "")
    # Canonicalize symbols identically on BOTH script narration and SRT cues (e.g. '70 phần trăm' == '70%')
    clean = restore_display_symbols_for_subtitles(clean)
    clean = re.sub(r"[^\wÀ-ỹ\s]", " ", clean.lower())
    if _is_cjk_language(text=clean):
        return re.findall(r"[a-z0-9_]+|[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", clean)
    return [w for w in clean.split() if w]


def _extract_overlay_sync_numbers(kin_spec: dict[str, Any] | None) -> list[str]:
    """Extracts salient numeric tokens from a kinetic_overlay to auto-lock metric overlays to speech."""
    if not isinstance(kin_spec, dict) or not kin_spec:
        return []
    from tactical_graphics import normalize_kinetic_overlay_spec

    norm = normalize_kinetic_overlay_spec(kin_spec)
    raw_vals: list[str] = []
    for k in ("display_text", "target_value", "left_val", "right_val", "active_count"):
        v = norm.get(k)
        if v is not None and str(v).strip():
            raw_vals.append(str(v))
    blob = " ".join(raw_vals)
    nums = re.findall(r"\d+(?:[.,]\d+)*", blob)
    # Prefer multi-digit or decimal numbers (ignore bare '0' or '1' unless sole number)
    salient = [n for n in nums if len(re.sub(r"\D", "", n)) >= 2 or "," in n or "." in n]
    return salient or nums[:2]


def _anchor_pos_in_narration(anchor_norm: str, narr_norm: str) -> float | None:
    if not anchor_norm or not narr_norm:
        return None
    idx = narr_norm.find(anchor_norm)
    if idx >= 0:
        return idx / max(1, len(narr_norm))
    a_words = anchor_norm.split()
    for n in (min(5, len(a_words)), min(3, len(a_words))):
        if n >= 2:
            sub = " ".join(a_words[:n])
            idx = narr_norm.find(sub)
            if idx >= 0:
                return idx / max(1, len(narr_norm))
    return None


def _find_spoken_anchor_time(
    anchor_text: str,
    scene_cues: list[dict[str, Any]],
    scene_narr: str,
    v_st: float,
    v_en: float,
    word_timeline: list[dict[str, Any]] | None = None,
) -> float | None:
    if word_timeline:
        from word_aligner import find_anchor_timestamp

        exact_wt = find_anchor_timestamp(anchor_text, word_timeline, v_st, v_en)
        if exact_wt is not None:
            return exact_wt

    a_words = _norm_sync_words(anchor_text)
    if not a_words:
        return None
    anchor_norm = " ".join(a_words)

    if scene_cues:
        # 1. Exact/prefix match inside scene cues (with intra-cue character offset interpolation)
        for prefix_len in (min(5, len(a_words)), min(3, len(a_words)), min(2, len(a_words))):
            if prefix_len < 1:
                continue
            needle = " ".join(a_words[:prefix_len])
            for c in scene_cues:
                c_norm = " ".join(_norm_sync_words(c.get("text") or ""))
                pos = c_norm.find(needle)
                if pos >= 0:
                    frac = pos / max(1, len(c_norm))
                    c_st = float(c["start"])
                    c_en = float(c["end"])
                    return max(v_st, min(v_en - 0.3, c_st + frac * max(0.0, c_en - c_st)))

        # 2. Cross-cue sliding window token overlap
        best_score = 0.0
        best_t: float | None = None
        a_set = set(a_words[:6])
        for i, c in enumerate(scene_cues):
            window_txt = " ".join((x.get("text") or "") for x in scene_cues[i : i + 2])
            w_set = set(_norm_sync_words(window_txt))
            if not w_set:
                continue
            ov = len(a_set & w_set) / max(1, len(a_set))
            if ov > best_score:
                best_score = ov
                best_t = float(c["start"])
        if best_score >= 0.55 and best_t is not None:
            return max(v_st, min(v_en - 0.3, best_t))

    # 3. Fallback: proportional character offset inside scene narration
    narr_norm = " ".join(_norm_sync_words(scene_narr))
    rel = _anchor_pos_in_narration(anchor_norm, narr_norm)
    if rel is not None:
        return max(v_st, min(v_en - 0.3, v_st + rel * max(0.5, v_en - v_st)))
    return None


_SCENE_GRID_CACHE: dict[str, list[tuple[float, float]]] = {}


def _get_safe_scene_end(clip_src: Path | None, start: float, end: float, src_dur: float | None = None) -> float:
    """Finds the uncut end of the single detected scene containing `[start, end]` from
    `<clip_src.parent>/shot_grid/grid_index.json` so short source windows can extend cleanly
    without crossing a scene boundary or triggering freeze frames."""
    base_end = float(end)
    if clip_src is None:
        return base_end
    key = str(clip_src.resolve())
    scenes = _SCENE_GRID_CACHE.get(key)
    if scenes is None:
        scenes = []
        grid_json = clip_src.parent / "shot_grid" / "grid_index.json"
        if grid_json.exists():
            try:
                data = json.loads(grid_json.read_text(encoding="utf-8"))
                for sc in data.get("detected_scenes") or []:
                    s0, s1 = float(sc.get("start", 0.0)), float(sc.get("end", 0.0))
                    if s1 > s0:
                        scenes.append((s0, s1))
            except Exception:
                scenes = []
        _SCENE_GRID_CACHE[key] = scenes
    mid = 0.5 * (start + end)
    for s0, s1 in scenes:
        if s0 - 0.15 <= start and mid <= s1 + 0.15:
            cand = max(base_end, s1 - 0.12)
            if src_dur is not None:
                cand = min(cand, max(base_end, src_dur - 0.08))
            return round(cand, 3)
    return base_end


def compile_scene_locked_clips(
    scenes: list[dict[str, Any]],
    cues: list[dict[str, Any]],
    target_dur: float,
    existing_callouts: list[dict[str, Any]] | None = None,
    scene_audio_spans: list[dict[str, Any]] | None = None,
    word_timeline: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Maps each `scene["narration"]` to its exact spoken timestamp window `[vis_start, vis_end]`
    derived from per-scene audio spans (when available from incremental TTS) or monotone
    text-anchored alignment on `cues`, and locks each scene's `shots` to either explicit
    `spoken_anchor` cue timestamps or duration-weighted spans with ZERO drift!
    Returns `(locked_clips, merged_callouts, scene_timeline_log)`.
    """
    if not scenes or not cues:
        return [], list(existing_callouts or []), []

    span_by_idx: dict[int, dict[str, Any]] = {}
    if scene_audio_spans:
        for sp in scene_audio_spans:
            if isinstance(sp, dict) and "scene_idx" in sp:
                span_by_idx[int(sp["scene_idx"])] = sp
    use_exact_spans = len(span_by_idx) == len(scenes) and all(i in span_by_idx for i in range(len(scenes)))

    start_cues: list[int] = [0]
    vis_spans: list[tuple[float, float]] = []
    exact_durs: list[float] = []

    if use_exact_spans:
        exact_bounds: list[tuple[float, float]] = []
        for k in range(len(scenes)):
            sp = span_by_idx[k]
            v_st_e = 0.0 if k == 0 else exact_bounds[k - 1][1]
            if k == len(scenes) - 1:
                v_en_e = float(target_dur)
            else:
                mid_e = float(sp["audio_end"]) + float(sp.get("pause_after", 0.0)) / 2.0
                v_en_e = max(v_st_e + 0.5, min(float(target_dur) - 0.4, mid_e))
            exact_bounds.append((v_st_e, v_en_e))
            vis_spans.append((round(v_st_e, 2), round(v_en_e, 2)))
            exact_durs.append(max(0.5, round(v_en_e - v_st_e, 2)))
    else:
        scene_word_lists: list[list[str]] = []
        scene_syls: list[int] = []
        for sc in scenes:
            clean_sc, _, _ = sanitize_narration_and_extract_highlights(sc.get("narration") or "")
            wlist = _norm_sync_words(clean_sc)
            scene_word_lists.append(wlist)
            syl = len(wlist) if _is_cjk_language(text=clean_sc) else len(clean_sc.split())
            scene_syls.append(max(1, syl))

        total_plan_syl = sum(scene_syls) or 1
        cue_word_lists = [_norm_sync_words(c.get("text") or "") for c in cues]
        cue_syls = [
            max(1, len(cw) if _is_cjk_language(text=(c.get("text") or "")) else len((c.get("text") or "").split()))
            for c, cw in zip(cues, cue_word_lists)
        ]
        total_cue_syl = sum(cue_syls) or 1

        # 1. Proportional baseline cue start indices for each scene
        prop_start_cues: list[int] = [0]
        cum_plan = 0
        cum_cue = 0
        c_ptr = 0
        for s_idx in range(len(scenes) - 1):
            cum_plan += scene_syls[s_idx]
            target_cum = round((cum_plan / total_plan_syl) * total_cue_syl)
            while c_ptr < len(cues) - 1 and cum_cue + cue_syls[c_ptr] <= target_cum:
                cum_cue += cue_syls[c_ptr]
                c_ptr += 1
            if c_ptr == prop_start_cues[-1] and c_ptr < len(cues) - 1:
                cum_cue += cue_syls[c_ptr]
                c_ptr += 1
            prop_start_cues.append(min(c_ptr, len(cues) - 1))

        # 2. Refine scene boundary cue indices using widened monotone text-anchored search
        search_rad = max(8, int(len(cues) * 0.16))
        for s_idx in range(1, len(scenes)):
            prev_tail = set(scene_word_lists[s_idx - 1][-6:])
            curr_head = scene_word_lists[s_idx][:6]
            curr_head_set = set(curr_head)
            base_c = prop_start_cues[s_idx]
            min_c = start_cues[-1] + 1
            max_c = len(cues) - (len(scenes) - s_idx)
            if min_c > max_c:
                start_cues.append(min(len(cues) - 1, start_cues[-1] + 1))
                continue

            lo = max(min_c, base_c - search_rad)
            hi = min(max_c, base_c + search_rad)
            best_c = max(min_c, min(max_c, base_c))
            best_score = -1.0
            head_str = " ".join(curr_head[:4])
            head_str3 = " ".join(curr_head[:3])

            for cand in range(lo, hi + 1):
                cand_win = " ".join(" ".join(cue_word_lists[k]) for k in range(cand, min(len(cues), cand + 3)))
                cand_set = set(cue_word_lists[cand]) | (set(cue_word_lists[cand + 1]) if cand + 1 < len(cues) else set())
                prev_win_set = set(cue_word_lists[cand - 1]) if cand - 1 >= 0 else set()

                head_ov = len(curr_head_set & cand_set) / max(1, len(curr_head_set))
                exact_bonus = 0.65 if (head_str and head_str in cand_win) else (0.35 if (head_str3 and head_str3 in cand_win) else 0.0)
                tail_ov = len(prev_tail & prev_win_set) / max(1, len(prev_tail)) if prev_tail else 0.0
                dist_pen = 0.025 * abs(cand - base_c) / max(1, search_rad)
                sc_val = head_ov + exact_bonus + 0.35 * tail_ov - dist_pen
                if sc_val > best_score:
                    best_score = sc_val
                    best_c = cand

            # Keep proportional boundary if text alignment score is too weak
            if best_score < 0.36:
                best_c = max(min_c, min(max_c, base_c))
            start_cues.append(best_c)

        raw_spans: list[tuple[float, float]] = []
        for s_idx in range(len(scenes)):
            st_c = start_cues[s_idx]
            en_c = (start_cues[s_idx + 1] - 1) if s_idx < len(scenes) - 1 else (len(cues) - 1)
            en_c = max(st_c, en_c)
            st_time = float(cues[st_c]["start"])
            en_time = float(cues[en_c]["end"])
            raw_spans.append((st_time, max(st_time + 0.4, en_time)))

        # Stitch inter-scene pause gaps cleanly at midpoints so sum(durations) == target_dur
        for k in range(len(scenes)):
            v_st = 0.0 if k == 0 else vis_spans[k - 1][1]
            if k == len(scenes) - 1:
                v_en = target_dur
            else:
                mid = round((raw_spans[k][1] + raw_spans[k + 1][0]) / 2.0, 2)
                v_en = max(v_st + 0.6, min(target_dur - 0.5, mid))
            vis_spans.append((round(v_st, 2), round(v_en, 2)))
            exact_durs.append(max(0.5, round(v_en - v_st, 2)))

    locked_clips: list[dict[str, Any]] = []
    auto_callouts: list[dict[str, Any]] = list(existing_callouts or [])
    timeline_log: list[dict[str, Any]] = []

    for s_idx, (sc, (v_st, v_en)) in enumerate(zip(scenes, vis_spans)):
        sc_dur = exact_durs[s_idx]
        shots = sc.get("shots") or []
        if not shots:
            continue

        if sc.get("callout"):
            auto_callouts.append(
                {
                    "start": round(v_st + 0.25, 2),
                    "end": round(min(v_en - 0.15, v_st + 4.3), 2),
                    "text": sc["callout"],
                }
            )

        if use_exact_spans:
            sp = span_by_idx[s_idx]
            a_st = float(sp["audio_start"]) - 0.06
            a_en = float(sp["audio_end"]) + 0.06
            scene_cues = [
                c for c in cues
                if ((float(c["start"]) + float(c["end"])) * 0.5) >= a_st
                and ((float(c["start"]) + float(c["end"])) * 0.5) <= a_en
            ]
        else:
            st_c = start_cues[s_idx]
            en_c = (start_cues[s_idx + 1] - 1) if s_idx < len(scenes) - 1 else (len(cues) - 1)
            scene_cues = cues[st_c : max(st_c + 1, en_c + 1)]
        sc_narr = (sc.get("narration") or "").strip()

        # Helper: enforce minimum on-screen dwell time for charts/diagrams/maps/HUDs
        # so viewers can actually read data visuals before the next spoken_anchor cuts away.
        _FULLSCREEN_CHART_MODES = {
            "bar_chart", "line_chart", "donut_breakdown", "map_zoom",
            "dossier_highlight", "stacked_bar", "flow", "ranking",
        }
        _HUD_METRIC_MODES = {"spec_counter", "reticle_stat", "versus_split"}

        def _min_dwell_for_shot(sh_obj: dict[str, Any]) -> float:
            ko_m = str((sh_obj.get("kinetic_overlay") or {}).get("mode") or "").strip().lower()
            is_chart = (
                bool(sh_obj.get("synthetic_card"))
                or isinstance(sh_obj.get("visual_layer"), dict)
                or isinstance(sh_obj.get("remotion"), dict)
                or ko_m in _FULLSCREEN_CHART_MODES
            )
            if is_chart:
                plan_d = max(0.0, float(sh_obj.get("end", 0.0)) - float(sh_obj.get("start", 0.0)))
                return round(min(6.0, max(4.8, plan_d)), 2)
            if ko_m in _HUD_METRIC_MODES:
                return 3.0
            return 0.55

        # Check if shots use `spoken_anchor` OR carry a `kinetic_overlay` metric we can auto-lock to speech
        has_anchors = any(
            (sh.get("spoken_anchor") or "").strip() or bool(_extract_overlay_sync_numbers(sh.get("kinetic_overlay")))
            for sh in shots
        )
        shot_windows: list[tuple[float, float]] = []
        if has_anchors:
            anchor_starts: list[float] = []
            for j, sh in enumerate(shots):
                if j == 0:
                    anchor_starts.append(v_st)
                    continue
                anc = (sh.get("spoken_anchor") or "").strip()
                t_anc = _find_spoken_anchor_time(anc, scene_cues, sc_narr, v_st, v_en, word_timeline=word_timeline) if anc else None
                if t_anc is None and sh.get("kinetic_overlay"):
                    # Auto-lock metric overlay to the exact cue where the narrator speaks that number!
                    ov_nums = _extract_overlay_sync_numbers(sh.get("kinetic_overlay"))
                    for n_tok in ov_nums:
                        t_num = _find_spoken_anchor_time(n_tok, scene_cues, sc_narr, v_st, v_en, word_timeline=word_timeline)
                        if t_num is not None:
                            t_anc = max(v_st, t_num - 0.25)
                            break
                prev_t = anchor_starts[-1]
                # Guarantee readable dwell time for the previous shot if it is a chart/diagram/HUD
                rem_after = len(shots) - j
                max_safe_start = v_en - 0.85 * rem_after
                min_prev_dwell = _min_dwell_for_shot(shots[j - 1])
                eff_min_dwell = min(min_prev_dwell, max(0.55, max_safe_start - prev_t))
                min_allowed_t = prev_t + eff_min_dwell

                if t_anc is not None and t_anc >= min_allowed_t and t_anc < max_safe_start:
                    anchor_starts.append(round(t_anc, 2))
                elif t_anc is not None and t_anc < min_allowed_t and min_allowed_t < max_safe_start:
                    # Previous shot was a chart/diagram/HUD whose dwell was cut short by early next anchor -> hold chart!
                    anchor_starts.append(round(min_allowed_t, 2))
                else:
                    # Monotone fallback split for remaining shots
                    rem_slots = rem_after + 1
                    est = prev_t + (v_en - prev_t) / rem_slots
                    anchor_starts.append(round(min(max_safe_start, max(min_allowed_t, est)), 2))

            # If the final shot itself is a chart/diagram and got squeezed < 4.5s, borrow time from preceding non-chart shot
            if len(shots) >= 2:
                last_min = _min_dwell_for_shot(shots[-1])
                if last_min >= 4.5 and (v_en - anchor_starts[-1]) < last_min:
                    prev_floor = anchor_starts[-2] + max(1.2, _min_dwell_for_shot(shots[-2]))
                    wanted_start = max(prev_floor, v_en - last_min)
                    if wanted_start < anchor_starts[-1]:
                        anchor_starts[-1] = round(wanted_start, 2)

            for j in range(len(shots)):
                sh_st_out = anchor_starts[j]
                sh_en_out = v_en if j == len(shots) - 1 else max(sh_st_out + 0.45, anchor_starts[j + 1])
                shot_windows.append((round(sh_st_out, 2), round(sh_en_out, 2)))
        else:
            weights: list[float] = []
            for sh in shots:
                sh_spd = max(0.5, float(sh.get("speed", 1.04)))
                w = max(0.8, (float(sh.get("end", 4.0)) - float(sh.get("start", 0.0))) / sh_spd)
                weights.append(w)
            sum_w = sum(weights) or 1.0
            cursor = v_st
            for j, (sh, w) in enumerate(zip(shots, weights)):
                out_d = round(v_en - cursor, 2) if j == len(shots) - 1 else round(sc_dur * (w / sum_w), 2)
                out_d = max(0.45, out_d)
                shot_windows.append((round(cursor, 2), round(cursor + out_d, 2)))
                cursor = round(cursor + out_d, 2)

        rendered_shots_meta: list[dict[str, Any]] = []
        for sh, (sh_s, sh_e) in zip(shots, shot_windows):
            out_d = max(0.45, round(sh_e - sh_s, 2))
            sh_copy = dict(sh)
            sh_copy["exact_out_dur"] = out_d
            locked_clips.append(sh_copy)

            sh_spd = max(0.5, float(sh.get("speed", 1.04)))
            sh_src_p = Path(sh["source_video_path"]).resolve() if sh.get("source_video_path") else None
            sh_st_v = float(sh.get("start", 0.0))
            sh_en_v = float(sh.get("end", 4.0))
            safe_en_v = _get_safe_scene_end(sh_src_p, sh_st_v, sh_en_v)
            if safe_en_v > sh_en_v + 0.05 and (sh_en_v - sh_st_v) / sh_spd < out_d:
                need_end = min(safe_en_v, round(sh_st_v + out_d * sh_spd, 3))
                if need_end > sh_en_v:
                    sh_copy["end"] = need_end
                    sh_en_v = need_end
            src_win_out = max(0.4, (sh_en_v - sh_st_v) / sh_spd)
            # Also account for clean gentle slow-down down to 0.72x before flagging true overrun
            max_clean_out = (sh_en_v - sh_st_v) / 0.72
            overrun_s = round(max(0.0, out_d - max(src_win_out, max_clean_out)), 2)

            overlapping_cues = [
                (c.get("text") or "").strip()
                for c in cues
                if float(c["end"]) > sh_s + 0.05 and float(c["start"]) < sh_e - 0.05
            ]
            src_label = (
                Path(sh["source_video_path"]).parent.name
                if sh.get("source_video_path")
                else (
                    Path(sh["source_image_path"]).name
                    if sh.get("source_image_path")
                    else f"graphic:{(sh.get('kinetic_overlay') or {}).get('mode', 'card')}"
                )
            )
            rendered_shots_meta.append(
                {
                    "shot_start_s": sh_s,
                    "shot_end_s": sh_e,
                    "source": src_label,
                    "src_window": f"{sh.get('start', 0)}s-{sh.get('end', out_d)}s",
                    "window_overrun_sec": overrun_s,
                    "spoken_anchor": (sh.get("spoken_anchor") or "").strip(),
                    "spoken_text_at_shot": " ".join(overlapping_cues),
                    "visual_verified": sh.get("visual_verified", ""),
                }
            )

        timeline_log.append(
            {
                "scene_id": sc.get("scene_id", ""),
                "start_s": v_st,
                "end_s": v_en,
                "duration_s": sc_dur,
                "narration": sc_narr,
                "shots": rendered_shots_meta,
            }
        )

    return locked_clips, auto_callouts, timeline_log


def render_clean_9x16_clips(
    default_source_video: Path | None,
    clips: list[dict[str, Any]],
    target_duration: float,
    mirror_default: bool,
    out_visual: Path,
    work_dir: Path,
    enable_field_audio: bool = False,
    aspect_mode: str = "short_9x16",
    episode_root: Path | None = None,
    cache_mgr: BuildCacheManager | None = None,
    target_market: str = "vi",
    transition_mode: str = "",
    xfade_duration_sec: float = 0.30,
    chapter_xfade_sec: float = 0.42,
) -> tuple[Path, int, list[dict[str, Any]], Path | None, list[dict[str, Any]]]:
    from project_isolation import check_media_path_in_episode, resolve_episode_root

    enforced_root = (episode_root or resolve_episode_root(work_dir)).resolve()
    is_long_16x9 = aspect_mode == "long_16x9"
    probed_cache: dict[str, dict[str, Any]] = {}
    use_cache = cache_mgr is not None and cache_mgr.enabled

    def get_info(p: Path) -> dict[str, Any]:
        ok_iso, iso_reason = check_media_path_in_episode(p, enforced_root, allow_shared_assets=False)
        if not ok_iso:
            raise RuntimeError(f"[video_builder] BLOCKED cross-project video source: {iso_reason}")
        key = str(p.resolve())
        if key not in probed_cache:
            if not p.exists():
                raise FileNotFoundError(f"Source video not found: {p}")
            probed_cache[key] = probe_video_info(p)
        return probed_cache[key]

    if not clips:
        if default_source_video is None:
            raise ValueError("Either top-level source_video_path or per-clip source_video_path is required")
        d_info = get_info(default_source_video)
        clips = [{"start": 0.0, "end": min(max(d_info["duration"], 1.0), target_duration)}]

    seg_dir = (cache_mgr.segments_dir if (use_cache and cache_mgr is not None) else (work_dir / "_segments"))
    seg_dir.mkdir(parents=True, exist_ok=True)
    if not use_cache:
        for old_seg in seg_dir.glob("seg_*.mp4"):
            old_seg.unlink(missing_ok=True)
        for old_wav in seg_dir.glob("sfx_*.wav"):
            old_wav.unlink(missing_ok=True)
    seg_files: list[Path] = []
    sfx_wav_files: list[Path] = []
    loc_spans: list[dict[str, Any]] = []
    seg_jobs: list[dict[str, Any]] = []
    planned_acc = 0.0
    seg_idx = 0

    from tactical_graphics import is_full_canvas_kinetic_spec

    est_one_pass = sum(
        max(
            0.5,
            float(
                c.get("exact_out_dur")
                or c.get("duration")
                or (float(c.get("end", 5.0)) - float(c.get("start", 0.0)))
            ),
        )
        for c in clips
    )
    max_passes = max(1, math.ceil(target_duration / max(0.5, est_one_pass)) + 1)

    for _ in range(max_passes):
        for clip in clips:
            if planned_acc >= target_duration:
                break
            kin_spec_raw = clip.get("kinetic_overlay") if isinstance(clip.get("kinetic_overlay"), dict) else None
            doc_layer_raw = clip.get("visual_layer") if isinstance(clip.get("visual_layer"), dict) else None
            remotion_raw = clip.get("remotion") if isinstance(clip.get("remotion"), dict) else None
            if remotion_raw is None and doc_layer_raw and str(doc_layer_raw.get("type") or "").strip().lower() == "remotion":
                remotion_raw = dict(doc_layer_raw)
            hyperframes_raw = clip.get("hyperframes") if isinstance(clip.get("hyperframes"), dict) else None
            if hyperframes_raw is None and doc_layer_raw and str(doc_layer_raw.get("type") or "").strip().lower() == "hyperframes":
                hyperframes_raw = dict(doc_layer_raw)
            clip_img_raw = (clip.get("source_image_path") or "").strip()
            clip_src_raw = (clip.get("source_video_path") or "").strip()
            is_synthetic_card = bool(clip.get("synthetic_card", False)) or (
                not clip_src_raw and not clip_img_raw and remotion_raw is None and hyperframes_raw is None and is_full_canvas_kinetic_spec(kin_spec_raw)
            )

            needed = target_duration - planned_acc
            exact_out = clip.get("exact_out_dur")
            fade_in_s = max(0.0, float(clip.get("fade_in_sec", 0.0)))
            fade_out_s = max(0.0, float(clip.get("fade_out_sec", 0.0)))
            bg_blur = bool(clip.get("bg_blur", False))
            cam_motion = (clip.get("camera_motion") or "").strip().lower()
            framing = (clip.get("framing") or "auto").strip().lower()
            lanczos_flags = "flags=lanczos+accurate_rnd+full_chroma_int"

            if hyperframes_raw and (hyperframes_raw.get("template") or hyperframes_raw.get("composition_path") or hyperframes_raw.get("html")):
                seg_idx += 1
                seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"
                raw_dur = float(
                    exact_out
                    if exact_out is not None
                    else (clip.get("duration") or (float(clip.get("end", 4.0)) - float(clip.get("start", 0.0))))
                )
                desired_out = max(0.5, min(raw_dur, needed + 0.15) if exact_out is None else raw_dur)
                est_out_dur = desired_out
                seg_jobs.append(
                    {
                        "seg_idx": seg_idx,
                        "seg_path": seg_path,
                        "clip": clip,
                        "clip_mode": "hyperframes",
                        "clip_src": None,
                        "start": 0.0,
                        "speed": 1.0,
                        "actual_source_len": est_out_dur,
                        "desired_out": desired_out,
                        "est_out_dur": est_out_dur,
                        "vf": "hyperframes",
                        "kin_spec": hyperframes_raw,
                        "kin_canvas": (1920, 1080) if is_long_16x9 else (1080, 1920),
                        "ovr": None,
                        "keep_fa": False,
                        "sfx_src": None,
                        "sfx_info": {"has_audio": False, "duration": 0.0},
                        "l_tag": (clip.get("loc_tag") or "").strip(),
                    }
                )
                planned_acc += est_out_dur
                continue

            if remotion_raw and (remotion_raw.get("composition") or remotion_raw.get("id")):
                seg_idx += 1
                seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"
                raw_dur = float(
                    exact_out
                    if exact_out is not None
                    else (clip.get("duration") or (float(clip.get("end", 4.0)) - float(clip.get("start", 0.0))))
                )
                desired_out = max(0.5, min(raw_dur, needed + 0.15) if exact_out is None else raw_dur)
                est_out_dur = desired_out
                seg_jobs.append(
                    {
                        "seg_idx": seg_idx,
                        "seg_path": seg_path,
                        "clip": clip,
                        "clip_mode": "remotion",
                        "clip_src": None,
                        "start": 0.0,
                        "speed": 1.0,
                        "actual_source_len": est_out_dur,
                        "desired_out": desired_out,
                        "est_out_dur": est_out_dur,
                        "vf": "remotion",
                        "kin_spec": remotion_raw,
                        "kin_canvas": (1920, 1080) if is_long_16x9 else (1080, 1920),
                        "ovr": None,
                        "keep_fa": False,
                        "sfx_src": None,
                        "sfx_info": {"has_audio": False, "duration": 0.0},
                        "l_tag": (clip.get("loc_tag") or "").strip(),
                    }
                )
                planned_acc += est_out_dur
                continue

            if doc_layer_raw and str(doc_layer_raw.get("type") or doc_layer_raw.get("visual_module") or "").strip().lower() in (
                "chart", "chart_diverge", "press_highlight", "mechanism_flow", "ratio_grid", "dossier_card",
                "map", "geo_map", "flow", "title_card", "vhs_archive", "archival_clean",
                "mod_chart_diverge", "mod_press_highlight", "mod_mechanism_flow", "mod_ratio_grid",
                "mod_dossier_card", "mod_geo_map", "mod_archival_clean",
            ):
                seg_idx += 1
                seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"
                raw_dur = float(
                    exact_out
                    if exact_out is not None
                    else (clip.get("duration") or (float(clip.get("end", 5.0)) - float(clip.get("start", 0.0))))
                )
                desired_out = max(0.5, min(raw_dur, needed + 0.15) if exact_out is None else raw_dur)
                est_out_dur = desired_out
                seg_jobs.append(
                    {
                        "seg_idx": seg_idx,
                        "seg_path": seg_path,
                        "clip": clip,
                        "clip_mode": "doc_layer",
                        "clip_src": None,
                        "start": 0.0,
                        "speed": 1.0,
                        "actual_source_len": est_out_dur,
                        "desired_out": desired_out,
                        "est_out_dur": est_out_dur,
                        "vf": "doc_layer",
                        "kin_spec": doc_layer_raw,
                        "kin_canvas": (1920, 1080) if is_long_16x9 else (1080, 1920),
                        "ovr": None,
                        "keep_fa": False,
                        "sfx_src": None,
                        "sfx_info": {"has_audio": False, "duration": 0.0},
                        "l_tag": (clip.get("loc_tag") or "").strip(),
                    }
                )
                planned_acc += est_out_dur
                continue

            if is_synthetic_card:
                if not kin_spec_raw:
                    raise ValueError("synthetic_card clip requires a kinetic_overlay spec")
                seg_idx += 1
                seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"
                raw_dur = float(
                    exact_out
                    if exact_out is not None
                    else (clip.get("duration") or (float(clip.get("end", 3.2)) - float(clip.get("start", 0.0))))
                )
                desired_out = max(0.5, min(raw_dur, needed + 0.15) if exact_out is None else raw_dur)
                est_out_dur = desired_out
                vf_card = "format=yuv420p"
                if fade_in_s > 0.02:
                    vf_card += f",fade=t=in:st=0:d={fade_in_s:.3f}"
                if fade_out_s > 0.02 and est_out_dur > fade_out_s + 0.08:
                    vf_card += f",fade=t=out:st={max(0.0, est_out_dur - fade_out_s):.3f}:d={fade_out_s:.3f}"
                seg_jobs.append(
                    {
                        "seg_idx": seg_idx,
                        "seg_path": seg_path,
                        "clip": clip,
                        "clip_mode": "synthetic_card",
                        "clip_src": None,
                        "start": 0.0,
                        "speed": 1.0,
                        "actual_source_len": est_out_dur,
                        "desired_out": desired_out,
                        "est_out_dur": est_out_dur,
                        "vf": vf_card,
                        "kin_spec": kin_spec_raw,
                        "kin_canvas": (1920, 1080) if is_long_16x9 else (1080, 1920),
                        "ovr": None,
                        "keep_fa": False,
                        "sfx_src": None,
                        "sfx_info": {"has_audio": False, "duration": 0.0},
                        "l_tag": (clip.get("loc_tag") or "").strip(),
                    }
                )
                planned_acc += est_out_dur
                continue

            if clip_img_raw:
                img_path = Path(clip_img_raw).resolve()
                ok_iso, iso_reason = check_media_path_in_episode(img_path, enforced_root, allow_shared_assets=True)
                if not ok_iso:
                    raise RuntimeError(f"[video_builder] BLOCKED cross-project image source: {iso_reason}")
                if not img_path.exists():
                    raise FileNotFoundError(f"Source image not found: {img_path}")
                seg_idx += 1
                seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"
                raw_dur = float(
                    exact_out
                    if exact_out is not None
                    else (clip.get("duration") or (float(clip.get("end", 4.5)) - float(clip.get("start", 0.0))))
                )
                desired_out = max(0.5, min(raw_dur, needed + 0.15) if exact_out is None else raw_dur)
                est_out_dur = desired_out
                out_w, out_h = (1920, 1080) if is_long_16x9 else (1080, 1920)
                if bool(clip.get("auto_upscale", True)):
                    try:
                        from PIL import Image as _PILImage
                        from image_studio_tools import upscale_image

                        with _PILImage.open(img_path) as _im_sz:
                            _iw, _ih = _im_sz.size
                        _thresh_w = min(out_w, 1280) if is_long_16x9 else min(out_w, 960)
                        _thresh_h = min(out_h, 720) if is_long_16x9 else min(out_h, 1280)
                        if _iw < _thresh_w or _ih < _thresh_h:
                            _up_res = upscale_image(
                                img_path,
                                min_width=out_w,
                                min_height=out_h,
                                max_dim=max(out_w, out_h) + 320,
                                cache_dir=seg_dir / "upscale_cache",
                                strict=False,
                            )
                            _up_p = Path(str(_up_res.get("path") or "")).resolve()
                            if _up_p.is_file():
                                img_path = _up_p
                    except Exception:
                        pass

                n_fr = max(15, int(round(est_out_dur * 30)))
                blur_post = ",boxblur=16:3,eq=brightness=-0.18:saturation=0.58" if bg_blur else ""

                _raw_pmove = str(clip.get("parallax_move") or "").strip().lower()
                _use_parallax = bool(clip.get("depth_parallax")) or bool(_raw_pmove and _raw_pmove != "none")
                _valid_pmoves = ("push_in", "orbit_subtle", "truck_left", "truck_right", "pull_out")
                if _use_parallax and framing != "blurred_frame":
                    import hashlib
                    from depth_parallax import render_depth_parallax_clip

                    pmove = _raw_pmove if _raw_pmove in _valid_pmoves else "push_in"
                    p_strength = float(clip.get("parallax_strength", 0.032))
                    p_zoom = float(clip.get("parallax_zoom", 0.085))
                    p_dust = bool(clip.get("parallax_dust", True))
                    p_subj_mask = bool(clip.get("parallax_subject_mask", True))
                    img_stat = img_path.stat()
                    p_key = hashlib.sha256(
                        f"{img_path.resolve()}|{img_stat.st_size}|{img_stat.st_mtime_ns}|{out_w}x{out_h}|"
                        f"{est_out_dur:.3f}|{pmove}|{p_strength:.4f}|{p_zoom:.4f}|{p_dust}|{int(p_subj_mask)}".encode("utf-8")
                    ).hexdigest()[:16]
                    p_cache_dir = seg_dir / "parallax_cache"
                    p_mp4 = p_cache_dir / f"px_{p_key}.mp4"
                    if not (p_mp4.exists() and p_mp4.stat().st_size > 10000):
                        render_depth_parallax_clip(
                            img_path,
                            p_mp4,
                            duration=est_out_dur,
                            fps=30,
                            size=(out_w, out_h),
                            move=pmove,
                            parallax_strength=p_strength,
                            zoom_amount=p_zoom,
                            add_dust=p_dust,
                            use_subject_mask=p_subj_mask,
                        )
                    vf_img = f"[0:v]setsar=1{blur_post}[v]"
                    if fade_in_s > 0.02:
                        vf_img = vf_img[:-3] + f",fade=t=in:st=0:d={fade_in_s:.3f}[v]"
                    if fade_out_s > 0.02 and est_out_dur > fade_out_s + 0.08:
                        vf_img = vf_img[:-3] + f",fade=t=out:st={max(0.0, est_out_dur - fade_out_s):.3f}:d={fade_out_s:.3f}[v]"
                    img_ovr = clip.get("field_sfx_override") if isinstance(clip.get("field_sfx_override"), dict) else None
                    img_keep_fa = img_ovr is not None and bool(img_ovr.get("source_video_path"))
                    img_sfx_src: Path | None = None
                    img_sfx_info: dict[str, Any] = {"has_audio": False, "duration": 0.0}
                    if enable_field_audio and img_keep_fa and img_ovr:
                        cand_sfx = Path(str(img_ovr["source_video_path"])).resolve()
                        ok_sfx_iso, sfx_iso_reason = check_media_path_in_episode(
                            cand_sfx, enforced_root, allow_shared_assets=True
                        )
                        if not ok_sfx_iso:
                            raise RuntimeError(f"[video_builder] BLOCKED cross-project SFX source: {sfx_iso_reason}")
                        if cand_sfx.exists():
                            img_sfx_src = cand_sfx
                            img_sfx_info = get_info(cand_sfx)
                    seg_jobs.append(
                        {
                            "seg_idx": seg_idx,
                            "seg_path": seg_path,
                            "clip": clip,
                            "clip_mode": "video",
                            "clip_src": p_mp4,
                            "start": 0.0,
                            "speed": 1.0,
                            "actual_source_len": est_out_dur,
                            "desired_out": desired_out,
                            "est_out_dur": est_out_dur,
                            "vf": vf_img,
                            "kin_spec": kin_spec_raw,
                            "kin_canvas": (out_w, out_h),
                            "ovr": img_ovr,
                            "keep_fa": img_keep_fa,
                            "sfx_src": img_sfx_src,
                            "sfx_info": img_sfx_info,
                            "l_tag": (clip.get("loc_tag") or "").strip(),
                        }
                    )
                    planned_acc += est_out_dur
                    continue

                if framing == "blurred_frame":
                    # Duong Dia Ly archival document/map/flag framing over matching-color blurred backdrop
                    inner_w, inner_h = int(out_w * 0.84), int(out_h * 0.84)
                    vf_img = (
                        f"[0:v]split=2[bg][fg];"
                        f"[bg]scale={out_w}:{out_h}:force_original_aspect_ratio=increase:{lanczos_flags},"
                        f"crop={out_w}:{out_h},boxblur=32:6,eq=brightness=-0.12:saturation=0.90[bg2];"
                        f"[fg]scale={inner_w}:{inner_h}:force_original_aspect_ratio=decrease:{lanczos_flags}[fg2];"
                        f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2,setsar=1{blur_post}[v]"
                    )
                else:
                    img_crop_expr = (clip.get("crop_expr") or "").strip()
                    if img_crop_expr.startswith("crop="):
                        img_crop_expr = img_crop_expr[5:].strip()
                    pre_crop = f"crop={img_crop_expr}," if img_crop_expr else ""
                    n1 = max(1, n_fr - 1)
                    effective_cam = cam_motion
                    if effective_cam in ("", "auto"):
                        effective_cam = (
                            "zoom_in_slow",
                            "auto_drift_lr",
                            "zoom_out_slow",
                            "auto_drift_rl",
                        )[(seg_idx - 1) % 4]
                    if effective_cam in ("zoom_out", "zoom_out_slow"):
                        z_expr = f"max(1.0,1.10-0.10*on/{n1})"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam == "auto_drift_lr":
                        z_expr = "1.10"
                        x_expr = f"(iw-iw/zoom)*0.15+(iw-iw/zoom)*0.70*on/{n1}"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam == "auto_drift_rl":
                        z_expr = "1.10"
                        x_expr = f"(iw-iw/zoom)*0.85-(iw-iw/zoom)*0.70*on/{n1}"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam in ("pan_left_to_right", "pan_right"):
                        z_expr = "1.12"
                        x_expr = f"(iw-iw/zoom)*on/{n1}"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam in ("pan_right_to_left", "pan_left"):
                        z_expr = "1.12"
                        x_expr = f"(iw-iw/zoom)*(1-on/{n1})"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam in ("story_hold_in", "story_hold_out"):
                        # Story channels: consecutive shots sharing one illustration ping-pong 1.0 <-> kb_zoom_to,
                        # so the end frame of one shot equals the start frame of the next (no visible jump).
                        kb_to = min(1.20, max(1.01, float(clip.get("kb_zoom_to") or 1.06)))
                        kb_d = kb_to - 1.0
                        if effective_cam == "story_hold_in":
                            z_expr = f"min({kb_to:.4f},1.0+{kb_d:.4f}*on/{n1})"
                        else:
                            z_expr = f"max(1.0,{kb_to:.4f}-{kb_d:.4f}*on/{n1})"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"
                    elif effective_cam in ("zoom_in_slow", "zoom_in_editorial"):
                        # Calm TV Tokyo / PIVOT precision zoom (1.000 -> 1.040 over 12-18s on 3840x2160 upscaled plate)
                        z_expr = f"min(1.040,1.0+0.040*on/{n1})"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"
                    else:
                        # Standard Ken Burns zoom_in (1.00 -> 1.10)
                        z_expr = f"min(1.10,1.0+0.10*on/{n1})"
                        x_expr = "iw/2-(iw/zoom/2)"
                        y_expr = "ih/2-(ih/zoom/2)"
                    vf_img = (
                        f"[0:v]{pre_crop}scale={out_w*2}:{out_h*2}:force_original_aspect_ratio=increase:{lanczos_flags},"
                        f"crop={out_w*2}:{out_h*2},"
                        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_fr}:s={out_w}x{out_h}:fps=30,"
                        f"setsar=1{blur_post}[v]"
                    )
                if fade_in_s > 0.02:
                    vf_img = vf_img[:-3] + f",fade=t=in:st=0:d={fade_in_s:.3f}[v]"
                if fade_out_s > 0.02 and est_out_dur > fade_out_s + 0.08:
                    vf_img = vf_img[:-3] + f",fade=t=out:st={max(0.0, est_out_dur - fade_out_s):.3f}:d={fade_out_s:.3f}[v]"
                img_ovr = clip.get("field_sfx_override") if isinstance(clip.get("field_sfx_override"), dict) else None
                img_keep_fa = img_ovr is not None and bool(img_ovr.get("source_video_path"))
                img_sfx_src: Path | None = None
                img_sfx_info: dict[str, Any] = {"has_audio": False, "duration": 0.0}
                if enable_field_audio and img_keep_fa and img_ovr:
                    cand_sfx = Path(str(img_ovr["source_video_path"])).resolve()
                    ok_sfx_iso, sfx_iso_reason = check_media_path_in_episode(
                        cand_sfx, enforced_root, allow_shared_assets=True
                    )
                    if not ok_sfx_iso:
                        raise RuntimeError(f"[video_builder] BLOCKED cross-project SFX source: {sfx_iso_reason}")
                    if cand_sfx.exists():
                        img_sfx_src = cand_sfx
                        img_sfx_info = get_info(cand_sfx)
                seg_jobs.append(
                    {
                        "seg_idx": seg_idx,
                        "seg_path": seg_path,
                        "clip": clip,
                        "clip_mode": "still_image",
                        "clip_src": img_path,
                        "start": 0.0,
                        "speed": 1.0,
                        "actual_source_len": est_out_dur,
                        "desired_out": desired_out,
                        "est_out_dur": est_out_dur,
                        "vf": vf_img,
                        "kin_spec": kin_spec_raw,
                        "kin_canvas": (out_w, out_h),
                        "ovr": img_ovr,
                        "keep_fa": img_keep_fa,
                        "sfx_src": img_sfx_src,
                        "sfx_info": img_sfx_info,
                        "l_tag": (clip.get("loc_tag") or "").strip(),
                    }
                )
                planned_acc += est_out_dur
                continue

            clip_src = Path(clip_src_raw).resolve() if clip_src_raw else default_source_video
            if clip_src is None:
                raise ValueError("Clip missing source_video_path and no default source_video_path set")
            info = get_info(clip_src)
            src_dur = max(info["duration"], 1.0)
            is_vertical = info["height"] >= info["width"]

            start = max(0.0, min(float(clip.get("start", 0.0)), src_dur - 0.5))
            end = min(float(clip.get("end", src_dur)), src_dur)
            if end <= start + 0.3:
                end = min(src_dur, start + min(4.5, src_dur - start))
            speed = float(clip.get("speed", 1.04))
            mirror = bool(clip.get("mirror", mirror_default))

            window_len = max(0.4, end - start)
            avail_src = max(0.4, src_dur - start - 0.08)
            safe_scene_end = _get_safe_scene_end(clip_src, start, end, src_dur=src_dur)
            safe_window = min(max(window_len, safe_scene_end - start), avail_src)
            freeze_pad_sec = 0.0
            if exact_out is not None:
                desired_out = max(0.35, float(exact_out))
                if desired_out * speed <= safe_window:
                    actual_source_len = desired_out * speed
                else:
                    clamped_speed = safe_window / desired_out
                    if clamped_speed >= 0.65:
                        speed = clamped_speed
                        actual_source_len = safe_window
                    else:
                        speed = 0.65
                        max_allowed_src = min(avail_src, safe_window + 1.2)
                        actual_source_len = min(desired_out * speed, max_allowed_src)
                        out_from_src = actual_source_len / speed
                        if desired_out > out_from_src + 0.04:
                            freeze_pad_sec = round(desired_out - out_from_src, 3)
                        console.print(
                            f"[yellow]⚠ Shot #{seg_idx + 1} ({clip_src.parent.name} {start:.1f}-{end:.1f}s) "
                            f"quá ngắn cho slot {desired_out:.2f}s -> kẹp trong vùng đã kiểm chứng (speed=0.65x).[/yellow]"
                        )
            else:
                desired_out = None
                actual_source_len = min(safe_window, (needed + 0.15) * speed)

            seg_idx += 1
            seg_path = seg_dir / f"seg_{seg_idx:03d}.mp4"

            mirror_flt = ",hflip" if mirror else ""
            grade_flt = ",unsharp=5:5:0.55:3:3:0.0,eq=contrast=1.05:saturation=1.06"
            blur_flt = ",gblur=sigma=2.4,eq=brightness=-0.06:saturation=0.88" if bg_blur else ""
            pts_flt = f",setpts=PTS/{speed:.4f}" if abs(speed - 1.0) > 0.005 else ""
            custom_crop = (clip.get("crop_expr") or "").strip()
            safe_crop_zoom = clip.get("safe_crop_zoom")
            auto_reframe = bool(clip.get("auto_reframe", False)) or (framing == "smart_reframe")
            if custom_crop:
                crop_in = f"{custom_crop}," if custom_crop.startswith("crop=") else f"crop={custom_crop},"
            elif auto_reframe and (not is_long_16x9) and (not is_vertical):
                from smart_editor import compute_smart_reframe_crop

                rf_key = canonical_json_hash(
                    {
                        "src": file_stat_fingerprint(clip_src),
                        "st": round(start, 2),
                        "en": round(end, 2),
                        "aspect": "9x16",
                    }
                )
                rf_cache = cache_mgr.get("smart_reframe_cache") if use_cache and cache_mgr is not None else None
                if not isinstance(rf_cache, dict):
                    rf_cache = {}
                if rf_key in rf_cache and isinstance(rf_cache[rf_key], dict) and rf_cache[rf_key].get("crop_expr"):
                    rf_res = rf_cache[rf_key]
                else:
                    rf_res = compute_smart_reframe_crop(
                        clip_src,
                        start=start,
                        end=end,
                        target_w=1080,
                        target_h=1920,
                    )
                    if use_cache and cache_mgr is not None:
                        rf_cache[rf_key] = rf_res
                        cache_mgr.set("smart_reframe_cache", rf_cache)
                crop_in = f"{rf_res['crop_expr']},"
            elif safe_crop_zoom is not None and float(safe_crop_zoom) > 1.005:
                inv_z = 1.0 / max(1.01, min(1.30, float(safe_crop_zoom)))
                crop_in = f"crop=iw*{inv_z:.4f}:ih*{inv_z:.4f}:(iw-ow)/2:(ih-oh)/2,"
            elif is_vertical or framing in ("full_vertical", "smart_reframe", "vertical_9x16", "full_bleed") or (not is_long_16x9 and framing == "auto"):
                # Preserve 100% of vertical scanlines on full_vertical (9:16 center-crop already trims left/right 34% corners!)
                crop_in = ""
            else:
                crop_in = "crop=iw*0.92:ih*0.92," if clip.get("crop_corners", True) else ""

            trim_in = f"trim=start={min(1.5, start):.3f}:duration={actual_source_len:.3f},setpts=PTS-STARTPTS,"
            # Dynamic Camera Motion & Framing Modes (Studio Lanczos + Edge Crispness)
            if is_long_16x9:
                if not is_vertical:
                    vf = (
                        f"[0:v]{trim_in}{crop_in}scale=1920:1080:force_original_aspect_ratio=increase:{lanczos_flags},"
                        f"crop=1920:1080:'(iw-1920)/2':'(ih-1080)/2',setsar=1{mirror_flt}{grade_flt}{blur_flt}{pts_flt}[v]"
                    )
                else:
                    vf = (
                        f"[0:v]{trim_in}{crop_in}split=2[bg][fg];"
                        f"[bg]scale=1920:1080:force_original_aspect_ratio=increase:{lanczos_flags},"
                        f"crop=1920:1080,boxblur=30:6,eq=brightness=-0.20:saturation=0.75[bg2];"
                        f"[fg]scale=-2:1080:{lanczos_flags}{mirror_flt}{grade_flt}[fg2];"
                        f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2,setsar=1{blur_flt}{pts_flt}[v]"
                    )
            elif is_vertical or framing in ("auto", "full_vertical", "smart_reframe", "vertical_9x16", "full_bleed"):
                vf = (
                    f"[0:v]{trim_in}{crop_in}scale=1080:1920:force_original_aspect_ratio=increase:{lanczos_flags},"
                    f"crop=1080:1920:'(iw-1080)/2':'(ih-1920)/2',setsar=1{mirror_flt}{grade_flt}{blur_flt}{pts_flt}[v]"
                )
            elif framing == "action_fill":
                # Large 4:5.6 immersive cinema frame (1080x1460) over dark vignette backdrop
                vf = (
                    f"[0:v]{trim_in}{crop_in}split=2[bg][fg];"
                    f"[bg]scale=1080:1920:force_original_aspect_ratio=increase:{lanczos_flags},"
                    f"crop=1080:1920,boxblur=30:6,eq=brightness=-0.20:saturation=0.75[bg2];"
                    f"[fg]scale=1080:1460:force_original_aspect_ratio=increase:{lanczos_flags},"
                    f"crop=1080:1460{mirror_flt}{grade_flt}[fg2];"
                    f"[bg2][fg2]overlay=(W-w)/2:190,setsar=1{blur_flt}{pts_flt}[v]"
                )
            else:
                # Crisp editorial focus frame over deep darkened backdrop so white/gold subtitles pop 100%
                vf = (
                    f"[0:v]{trim_in}{crop_in}split=2[bg][fg];"
                    f"[bg]scale=1080:1920:force_original_aspect_ratio=increase:{lanczos_flags},"
                    f"crop=1080:1920,boxblur=28:5,eq=brightness=-0.16:saturation=0.80[bg2];"
                    f"[fg]scale=1080:1320:force_original_aspect_ratio=decrease:{lanczos_flags}{mirror_flt}{grade_flt}[fg2];"
                    f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2-40,setsar=1{blur_flt}{pts_flt}[v]"
                )

            if freeze_pad_sec > 0.04:
                vf = vf[:-3] + f",tpad=stop_mode=clone:stop_duration={freeze_pad_sec:.3f}[v]"

            est_out_dur = desired_out if desired_out is not None else max(0.5, actual_source_len / max(0.5, speed))
            if fade_in_s > 0.02:
                vf = vf[:-3] + f",fade=t=in:st=0:d={fade_in_s:.3f}[v]"
            if fade_out_s > 0.02 and est_out_dur > fade_out_s + 0.08:
                vf = vf[:-3] + f",fade=t=out:st={max(0.0, est_out_dur - fade_out_s):.3f}:d={fade_out_s:.3f}[v]"

            ovr = clip.get("field_sfx_override") if isinstance(clip.get("field_sfx_override"), dict) else None
            keep_fa = bool(clip.get("keep_field_audio", False)) or (ovr is not None)
            sfx_src = Path(ovr["source_video_path"]).resolve() if (ovr and ovr.get("source_video_path")) else clip_src
            sfx_info = get_info(sfx_src) if (enable_field_audio and keep_fa and sfx_src.exists()) else {"has_audio": False, "duration": 0.0}

            seg_jobs.append(
                {
                    "seg_idx": seg_idx,
                    "seg_path": seg_path,
                    "clip": clip,
                    "clip_mode": "video",
                    "clip_src": clip_src,
                    "start": start,
                    "speed": speed,
                    "actual_source_len": actual_source_len,
                    "desired_out": desired_out,
                    "est_out_dur": est_out_dur,
                    "vf": vf,
                    "kin_spec": kin_spec_raw,
                    "kin_canvas": (1920, 1080) if is_long_16x9 else (1080, 1920),
                    "ovr": ovr,
                    "keep_fa": keep_fa,
                    "sfx_src": sfx_src,
                    "sfx_info": sfx_info,
                    "l_tag": (clip.get("loc_tag") or "").strip(),
                }
            )
            planned_acc += est_out_dur

        if planned_acc >= target_duration or any(c.get("exact_out_dur") is not None for c in clips):
            break

    workers = get_parallel_workers()
    active_enc = encoder_cache_tag()
    console.print(
        f"   [dim]Hardware Acceleration: encoder={active_enc} | parallel_workers={workers} | shots={len(seg_jobs)} | cache={'ON' if use_cache else 'OFF'}[/dim]"
    )

    lock_guard = threading.Lock()
    hash_locks: dict[str, threading.Lock] = {}

    def _get_hash_lock(key: str) -> threading.Lock:
        with lock_guard:
            lk = hash_locks.get(key)
            if lk is None:
                lk = threading.Lock()
                hash_locks[key] = lk
            return lk

    def _render_one_job(job: dict[str, Any]) -> dict[str, Any]:
        s_idx = int(job["seg_idx"])
        clip_mode = str(job.get("clip_mode") or "video")
        c_src: Path | None = job["clip_src"]
        st = float(job["start"])
        spd = float(job["speed"])
        d_out = job["desired_out"]
        vf_str = str(job["vf"])
        k_spec = job["kin_spec"]
        k_canvas = job["kin_canvas"]

        shot_hash = compute_shot_hash(
            clip_src=c_src,
            start=st,
            vf=vf_str,
            desired_out=d_out,
            est_out_dur=float(job["est_out_dur"]),
            kin_spec=k_spec,
            kin_canvas=k_canvas,
            encoder_name=active_enc,
        )
        if use_cache:
            s_path = seg_dir / f"seg_{shot_hash[:16]}.mp4"
            meta_path = seg_dir / f"seg_{shot_hash[:16]}.json"
        else:
            s_path = job["seg_path"]
            meta_path = seg_dir / f"seg_{s_idx:03d}.json"

        shot_hit = False
        with _get_hash_lock(f"seg:{shot_hash}"):
            if use_cache and s_path.exists() and s_path.stat().st_size > 1024:
                shot_hit = True
            else:
                tmp_s_path = atomic_tmp_media_path(s_path, f"s{s_idx}")
                try:
                    if clip_mode == "hyperframes":
                        from hyperframes_renderer import HYPERFRAMES_DIR, render_hyperframes_clip

                        hf_tpl = k_spec.get("template")
                        hf_html = k_spec.get("composition_path") or k_spec.get("html")
                        if hf_html:
                            hf_html_p = Path(str(hf_html)).resolve()
                            if not str(hf_html_p).startswith(str(HYPERFRAMES_DIR.resolve())):
                                ok_iso, iso_reason = check_media_path_in_episode(hf_html_p, enforced_root, allow_shared_assets=True)
                                if not ok_iso:
                                    raise RuntimeError(f"[video_builder] BLOCKED cross-project HyperFrames HTML: {iso_reason}")
                        hf_props = k_spec.get("props") if isinstance(k_spec.get("props"), dict) else {
                            k: v for k, v in k_spec.items()
                            if k not in ("type", "engine", "template", "composition_path", "html", "target_market", "is_map", "workers", "quality")
                        }
                        hf_mkt = str(k_spec.get("target_market") or target_market or "vi").strip()
                        render_hyperframes_clip(
                            template=str(hf_tpl).strip() if hf_tpl else None,
                            composition_path=hf_html,
                            props=hf_props,
                            duration=float(d_out if d_out is not None else job["est_out_dur"]),
                            width=int(k_canvas[0]),
                            height=int(k_canvas[1]),
                            fps=30,
                            render_format="mp4",
                            target_market=hf_mkt,
                            is_map=bool(k_spec.get("is_map", False)),
                            out_path=tmp_s_path,
                            cache_dir=seg_dir / "hyperframes_cache",
                            use_cache=use_cache,
                            workers=k_spec.get("workers"),
                            quality=str(k_spec.get("quality") or "looks"),
                        )
                    elif clip_mode == "remotion":
                        from remotion_renderer import render_remotion_clip

                        comp_id = str(k_spec.get("composition") or k_spec.get("id") or "KineticHeadline").strip()
                        comp_props = k_spec.get("props") if isinstance(k_spec.get("props"), dict) else {
                            k: v for k, v in k_spec.items() if k not in ("type", "composition", "id")
                        }
                        render_remotion_clip(
                            composition=comp_id,
                            props=comp_props,
                            duration=float(d_out if d_out is not None else job["est_out_dur"]),
                            width=int(k_canvas[0]),
                            height=int(k_canvas[1]),
                            fps=30,
                            out_path=tmp_s_path,
                            cache_dir=seg_dir / "remotion_cache",
                            use_cache=use_cache,
                        )
                    elif clip_mode == "doc_layer":
                        from doc_renderer import DocGraphicsRenderer
                        from doc_schema import normalize_scene

                        norm_sc = normalize_scene(k_spec, s_idx, base_dir=enforced_root)
                        if norm_sc["type"] == "archival_clean":
                            from doc_builder import _render_archival_clean_clip

                            sp_a = norm_sc["spec"]
                            d_mp4, _ = _render_archival_clean_clip(
                                media_path=Path(sp_a["file_path"]),
                                duration=float(d_out if d_out is not None else job["est_out_dur"]),
                                start=float(sp_a.get("start", 0.0)),
                                speed=float(sp_a.get("speed", 1.0)),
                                width=int(k_canvas[0]),
                                height=int(k_canvas[1]),
                                fps=30,
                                frame_area_pct=float(sp_a.get("archival_frame_pct", 0.84)),
                                crop_margins=sp_a.get("crop_margins") or {},
                                credit=str(sp_a.get("credit") or sp_a.get("source") or ""),
                                headline=str(sp_a.get("headline") or ""),
                                out_mp4=tmp_s_path,
                                cache_dir=seg_dir / "doc_graphics",
                                use_cache=use_cache,
                            )
                        else:
                            with DocGraphicsRenderer(seg_dir / "doc_graphics", use_cache=use_cache) as d_ren:
                                d_mp4, _ = d_ren.render_scene_clip(
                                    layer_type=norm_sc["type"],
                                    spec=norm_sc["spec"],
                                    duration=float(d_out if d_out is not None else job["est_out_dur"]),
                                    width=int(k_canvas[0]),
                                    height=int(k_canvas[1]),
                                    fps=30,
                                    out_path=tmp_s_path,
                                )
                        if d_mp4 != tmp_s_path:
                            import shutil

                            shutil.copy2(d_mp4, tmp_s_path)
                    elif clip_mode == "synthetic_card":
                        from tactical_graphics import iter_kinetic_overlay_rgba

                        k_size_str = f"{k_canvas[0]}x{k_canvas[1]}"
                        err_log = seg_dir / f"seg_{s_idx:03d}_ff.log"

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
                                "30",
                                "-i",
                                "-",
                                "-vf",
                                vf_str,
                                "-an",
                                "-r",
                                "30",
                                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                "-video_track_timescale",
                                "30000",
                                *(["-t", f"{d_out:.2f}"] if d_out is not None else []),
                                str(tmp_s_path),
                            ]
                            with open(err_log, "wb") as ef:
                                proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=ef)
                                assert proc.stdin is not None
                                for raw_rgba in iter_kinetic_overlay_rgba(k_spec, float(job["est_out_dur"]), fps=30, canvas_size=k_canvas):
                                    try:
                                        proc.stdin.write(raw_rgba)
                                    except (BrokenPipeError, OSError):
                                        break
                                try:
                                    proc.stdin.close()
                                except Exception:
                                    pass
                                return proc.wait()

                        rc = _run_synth(force_cpu=not use_nvenc())
                        if rc != 0 and use_nvenc():
                            rc = _run_synth(force_cpu=True)
                        if rc != 0:
                            raise RuntimeError(
                                f"FFmpeg synthetic_card encode failed (seg {s_idx}, code {rc}): "
                                + err_log.read_text(encoding="utf-8", errors="replace")[-800:]
                            )
                        err_log.unlink(missing_ok=True)
                    elif isinstance(k_spec, dict) and k_spec:
                        from hyperframes_renderer import (
                            HYPERFRAMES_DIR,
                            is_hyperframes_overlay_spec,
                            render_hyperframes_clip,
                        )

                        if is_hyperframes_overlay_spec(k_spec):
                            hf_tpl = k_spec.get("template") or "editorial_overlay_card"
                            hf_html = k_spec.get("composition_path") or k_spec.get("html")
                            if hf_html:
                                hf_html_p = Path(str(hf_html)).resolve()
                                if not str(hf_html_p).startswith(str(HYPERFRAMES_DIR.resolve())):
                                    ok_iso, iso_reason = check_media_path_in_episode(hf_html_p, enforced_root, allow_shared_assets=True)
                                    if not ok_iso:
                                        raise RuntimeError(f"[video_builder] BLOCKED cross-project HyperFrames overlay HTML: {iso_reason}")
                            hf_props = k_spec.get("props") if isinstance(k_spec.get("props"), dict) else {
                                k: v for k, v in k_spec.items()
                                if k not in ("type", "mode", "engine", "template", "composition_path", "html", "target_market", "is_map", "workers", "quality")
                            }
                            hf_props["transparent"] = True
                            hf_mkt = str(k_spec.get("target_market") or target_market or "vi").strip()
                            ov_webm = render_hyperframes_clip(
                                template=str(hf_tpl).strip() if not hf_html else None,
                                composition_path=hf_html,
                                props=hf_props,
                                duration=float(d_out if d_out is not None else job["est_out_dur"]),
                                width=int(k_canvas[0]),
                                height=int(k_canvas[1]),
                                fps=30,
                                render_format="webm",
                                target_market=hf_mkt,
                                is_map=bool(k_spec.get("is_map", False)),
                                cache_dir=seg_dir / "hyperframes_cache",
                                use_cache=use_cache,
                                workers=k_spec.get("workers"),
                                quality=str(k_spec.get("quality") or "looks"),
                            )
                            vf_hf = vf_str[:-3] + "[vbase];[vbase][1:v]overlay=0:0:shortest=1:format=auto,setsar=1[v]"

                            def _build_hf_ov_cmd(force_cpu: bool) -> list[str]:
                                in_args = (
                                    ["-loop", "1", "-framerate", "30", "-i", str(c_src)]
                                    if clip_mode == "still_image"
                                    else ["-ss", f"{max(0.0, st - 1.5):.2f}", "-i", str(c_src)]
                                )
                                return [
                                    "ffmpeg",
                                    "-y",
                                    *in_args,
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
                                    "30",
                                    *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                    "-video_track_timescale",
                                    "30000",
                                    *(["-t", f"{d_out:.2f}"] if d_out is not None else []),
                                    str(tmp_s_path),
                                ]

                            run_ffmpeg_encoded(_build_hf_ov_cmd, check=True)
                        else:
                            from tactical_graphics import iter_kinetic_overlay_rgba

                            k_size_str = f"{k_canvas[0]}x{k_canvas[1]}"
                            vf_kin = vf_str[:-3] + "[vbase];[vbase][1:v]overlay=0:0:shortest=1:format=auto,setsar=1[v]"
                            err_log = seg_dir / f"seg_{s_idx:03d}_ff.log"

                            def _run_kinetic(force_cpu: bool) -> int:
                                in_args = (
                                    ["-loop", "1", "-framerate", "30", "-i", str(c_src)]
                                    if clip_mode == "still_image"
                                    else ["-ss", f"{max(0.0, st - 1.5):.2f}", "-i", str(c_src)]
                                )
                                cmd = [
                                    "ffmpeg",
                                    "-y",
                                    *in_args,
                                    "-f",
                                    "rawvideo",
                                    "-pix_fmt",
                                    "rgba",
                                    "-s",
                                    k_size_str,
                                    "-r",
                                    "30",
                                    "-i",
                                    "-",
                                    "-filter_complex",
                                    vf_kin,
                                    "-map",
                                    "[v]",
                                    "-an",
                                    "-r",
                                    "30",
                                    *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                    "-video_track_timescale",
                                    "30000",
                                    *(["-t", f"{d_out:.2f}"] if d_out is not None else []),
                                    str(tmp_s_path),
                                ]
                                with open(err_log, "wb") as ef:
                                    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=ef)
                                    assert proc.stdin is not None
                                    for raw_rgba in iter_kinetic_overlay_rgba(k_spec, float(job["est_out_dur"]), fps=30, canvas_size=k_canvas):
                                        try:
                                            proc.stdin.write(raw_rgba)
                                        except (BrokenPipeError, OSError):
                                            break
                                    try:
                                        proc.stdin.close()
                                    except Exception:
                                        pass
                                    return proc.wait()

                            rc = _run_kinetic(force_cpu=not use_nvenc())
                            if rc != 0 and use_nvenc():
                                rc = _run_kinetic(force_cpu=True)
                            if rc != 0:
                                raise RuntimeError(
                                    f"FFmpeg kinetic_overlay encode failed (seg {s_idx}, code {rc}): "
                                    + err_log.read_text(encoding="utf-8", errors="replace")[-800:]
                                )
                            err_log.unlink(missing_ok=True)
                    else:
                        def _build_seg_cmd(force_cpu: bool) -> list[str]:
                            in_args = (
                                ["-loop", "1", "-framerate", "30", "-i", str(c_src)]
                                if clip_mode == "still_image"
                                else ["-ss", f"{max(0.0, st - 1.5):.2f}", "-i", str(c_src)]
                            )
                            return [
                                "ffmpeg",
                                "-y",
                                *in_args,
                                "-filter_complex",
                                vf_str,
                                "-map",
                                "[v]",
                                "-an",
                                "-r",
                                "30",
                                *video_encode_args(crf=15, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                "-video_track_timescale",
                                "30000",
                                *(["-t", f"{d_out:.2f}"] if d_out is not None else []),
                                str(tmp_s_path),
                            ]

                        run_ffmpeg_encoded(_build_seg_cmd, check=True)
                    os.replace(tmp_s_path, s_path)
                finally:
                    tmp_s_path.unlink(missing_ok=True)

            s_dur = read_or_probe_duration(s_path, meta_path, probe_duration) if use_cache else probe_duration(s_path)

        sfx_wav_out: Path | None = None
        sfx_hash = ""
        sfx_hit = False
        if enable_field_audio and s_dur > 0.08:
            ovr_d = job["ovr"]
            keep_f = bool(job["keep_fa"])
            sfx_s: Path = job["sfx_src"]
            sfx_st = float(ovr_d.get("start", 0.0)) if ovr_d else st
            sfx_spd = max(0.5, min(2.0, float(ovr_d.get("speed", spd)) if ovr_d else spd))
            sfx_inf = job["sfx_info"]
            gain_db = float(job["clip"].get("field_audio_gain_db", 0.0))

            sfx_hash = compute_sfx_hash(
                keep_fa=keep_f,
                has_audio=bool(sfx_inf.get("has_audio")),
                sfx_src=sfx_s,
                sfx_start=sfx_st,
                sfx_speed=sfx_spd,
                gain_db=gain_db,
                seg_dur=s_dur,
            )
            sfx_wav_out = (seg_dir / f"sfx_{sfx_hash[:16]}.wav") if use_cache else (seg_dir / f"sfx_{s_idx:03d}.wav")

            with _get_hash_lock(f"sfx:{sfx_hash}"):
                if use_cache and sfx_wav_out.exists() and sfx_wav_out.stat().st_size > 256:
                    sfx_hit = True
                else:
                    tmp_sfx = atomic_tmp_media_path(sfx_wav_out, f"sfx{s_idx}")
                    try:
                        if keep_f and sfx_inf.get("has_audio"):
                            max_st = max(0.0, float(sfx_inf["duration"]) - s_dur * sfx_spd - 0.1)
                            safe_st = max(0.0, min(sfx_st, max_st))
                            atempo_flt = f"atempo={sfx_spd:.4f}," if abs(sfx_spd - 1.0) > 0.01 else ""
                            vol_flt = f"volume={gain_db:.1f}dB," if abs(gain_db) > 0.05 else ""
                            af_str = (
                                f"{atempo_flt}{vol_flt}highpass=f=45,lowpass=f=7200,"
                                f"acompressor=threshold=-16dB:ratio=4:attack=6:release=120:makeup=1.5,"
                                f"alimiter=limit=0.82,"
                                f"apad,afade=t=in:st=0:d=0.03,afade=t=out:st={max(0.02, s_dur - 0.04):.3f}:d=0.04"
                            )
                            subprocess.run(
                                [
                                    "ffmpeg", "-y", "-ss", f"{safe_st:.2f}", "-i", str(sfx_s),
                                    "-vn", "-af", af_str, "-ar", "48000", "-ac", "2",
                                    "-t", f"{s_dur:.3f}", "-c:a", "pcm_s16le", str(tmp_sfx),
                                ],
                                capture_output=True,
                                check=True,
                            )
                        else:
                            subprocess.run(
                                [
                                    "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                                    "-t", f"{s_dur:.3f}", "-c:a", "pcm_s16le", str(tmp_sfx),
                                ],
                                capture_output=True,
                                check=True,
                            )
                        os.replace(tmp_sfx, sfx_wav_out)
                    finally:
                        tmp_sfx.unlink(missing_ok=True)

        kin_mode = str((k_spec or {}).get("mode") or (k_spec or {}).get("type") or "").strip().lower() if isinstance(k_spec, dict) else ""
        chap_title = (
            str(k_spec.get("title") or "").strip()
            if (kin_mode == "chapter_card" and isinstance(k_spec, dict))
            else str(job["clip"].get("chapter_title") or "").strip()
        )
        return {
            "seg_idx": s_idx,
            "seg_path": s_path,
            "seg_hash": shot_hash,
            "seg_dur": s_dur,
            "shot_hit": shot_hit,
            "sfx_wav": sfx_wav_out,
            "sfx_hash": sfx_hash,
            "sfx_hit": sfx_hit,
            "l_tag": job["l_tag"],
            "audio_drop": bool(job["clip"].get("audio_drop", False)) or (kin_mode == "chapter_card"),
            "chapter_title": chap_title,
        }

    if workers > 1 and len(seg_jobs) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            rendered_results = list(pool.map(_render_one_job, seg_jobs))
    else:
        rendered_results = [_render_one_job(j) for j in seg_jobs]

    rendered_results.sort(key=lambda r: int(r["seg_idx"]))
    accumulated = 0.0
    rendered_segments_meta: list[dict[str, Any]] = []
    shot_hits = 0
    shot_misses = 0
    sfx_hits = 0
    sfx_misses = 0

    for r in rendered_results:
        seg_dur = float(r["seg_dur"])
        if r["shot_hit"]:
            shot_hits += 1
        else:
            shot_misses += 1
        if r["sfx_wav"] is not None:
            if r["sfx_hit"]:
                sfx_hits += 1
            else:
                sfx_misses += 1
        if cache_mgr is not None:
            cache_mgr.mark_active(r["seg_path"])
            if r["sfx_wav"] is not None:
                cache_mgr.mark_active(r["sfx_wav"])

        if r["l_tag"]:
            loc_spans.append(
                {
                    "start": round(accumulated, 2),
                    "end": round(min(target_duration, accumulated + seg_dur), 2),
                    "loc_tag": r["l_tag"],
                }
            )
        seg_files.append(r["seg_path"])
        if r["sfx_wav"] is not None:
            sfx_wav_files.append(r["sfx_wav"])
        rendered_segments_meta.append(
            {
                "seg_idx": int(r["seg_idx"]),
                "seg_path": r["seg_path"],
                "seg_hash": str(r["seg_hash"]),
                "seg_start_s": round(accumulated, 4),
                "seg_dur": round(seg_dur, 4),
                "l_tag": r["l_tag"],
                "audio_drop": bool(r.get("audio_drop", False)),
                "chapter_title": str(r.get("chapter_title") or ""),
            }
        )
        accumulated += seg_dur

    if cache_mgr is not None:
        cache_mgr.stats["shot_hits"] = shot_hits
        cache_mgr.stats["shot_misses"] = shot_misses
        cache_mgr.stats["sfx_hits"] = sfx_hits
        cache_mgr.stats["sfx_misses"] = sfx_misses
    if use_cache:
        pct = (100.0 * shot_hits / max(1, len(rendered_results)))
        console.print(
            f"   [dim]Visual Shot Cache: {shot_hits}/{len(rendered_results)} reused, "
            f"{shot_misses} rendered ({pct:.0f}% cached)[/dim]"
        )

    def _run_xfade_batch(
        batch_items: list[dict[str, Any]],
        dest_path: Path,
        *,
        intra_fade: float = 0.30,
        chapter_fade: float = 0.42,
        trim_duration: float | None = None,
    ) -> None:
        if len(batch_items) == 1:
            cmd_single = [
                "ffmpeg", "-y", "-i", str(batch_items[0]["path"]),
                *(["-t", f"{trim_duration:.2f}"] if trim_duration is not None else []),
                "-c:v", "copy", "-movflags", "+faststart", str(dest_path),
            ]
            subprocess.run(cmd_single, check=True, capture_output=True)
            return

        inputs: list[str] = []
        for it in batch_items:
            inputs.extend(["-i", str(it["path"])])

        f_durs: list[float] = []
        for i in range(len(batch_items) - 1):
            d_cur = max(0.25, float(batch_items[i]["dur"]))
            d_nxt = max(0.25, float(batch_items[i + 1]["dur"]))
            base_f = chapter_fade if batch_items[i + 1].get("is_chapter_break") else intra_fade
            f_durs.append(round(min(base_f, max(0.08, min(d_cur, d_nxt) * 0.32)), 3))

        flt_parts: list[str] = []
        for i in range(len(batch_items)):
            base_norm = f"[{i}:v]fps=30,format=yuv420p,settb=1/30000,setpts=PTS-STARTPTS"
            if i < len(batch_items) - 1:
                flt_parts.append(f"{base_norm},tpad=stop_mode=clone:stop_duration={f_durs[i]:.3f}[s{i}]")
            else:
                flt_parts.append(f"{base_norm}[s{i}]")

        offset = float(batch_items[0]["dur"])
        prev_lbl = "[s0]"
        for i in range(1, len(batch_items)):
            f_prev = f_durs[i - 1]
            trans = "fadeblack" if batch_items[i].get("is_chapter_break") else "fade"
            out_lbl = "[vout]" if i == len(batch_items) - 1 else f"[x{i}]"
            flt_parts.append(
                f"{prev_lbl}[s{i}]xfade=transition={trans}:duration={f_prev:.3f}:offset={offset:.4f}{out_lbl}"
            )
            offset += float(batch_items[i]["dur"])
            prev_lbl = out_lbl

        filter_complex_str = ";".join(flt_parts)
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                *inputs,
                "-filter_complex",
                filter_complex_str,
                "-map",
                "[vout]",
                *(["-t", f"{trim_duration:.2f}"] if trim_duration is not None else []),
                *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                str(dest_path),
            ],
            check=True,
        )

    effective_transition_mode = str(
        transition_mode or ("smooth_xfade" if is_long_16x9 else "hard_cut")
    ).strip().lower()
    use_smooth_xfade = effective_transition_mode == "smooth_xfade" and len(seg_files) >= 2
    use_chapter_dip_only = effective_transition_mode == "hard_cut_chapter_dip" and len(seg_files) >= 2
    intra_fade_s = max(0.08, float(xfade_duration_sec or 0.30))
    chapter_fade_s = max(0.12, float(chapter_xfade_sec or 0.42))

    visual_concat_hash = canonical_json_hash(
        {
            "segs": [m["seg_hash"] for m in rendered_segments_meta],
            "target_duration": round(float(target_duration), 2),
            "aspect_mode": aspect_mode,
            "transition_mode": (
                effective_transition_mode
                if (use_smooth_xfade or use_chapter_dip_only)
                else "hard_cut"
            ),
            "intra_fade_s": round(intra_fade_s, 3) if use_smooth_xfade else 0.0,
            "chapter_fade_s": round(chapter_fade_s, 3) if (use_smooth_xfade or use_chapter_dip_only) else 0.0,
        }
    )
    if (
        use_cache
        and cache_mgr is not None
        and out_visual.exists()
        and out_visual.stat().st_size > 1024
        and cache_mgr.get("visual_concat_hash") == visual_concat_hash
    ):
        cache_mgr.stats["visual_concat_hit"] = True
    elif use_smooth_xfade:
        console.print(
            f"   [cyan]Smooth Transitions (xfade): {len(rendered_segments_meta)} shots · "
            f"cross-dissolve={intra_fade_s:.2f}s / chapter-dip={chapter_fade_s:.2f}s (0.000s A/V sync)[/cyan]"
        )
        all_xfade_items: list[dict[str, Any]] = []
        prev_chap = ""
        for idx_m, m in enumerate(rendered_segments_meta):
            cur_chap = str(m.get("chapter_title") or "").strip()
            is_ch_brk = bool(idx_m > 0 and cur_chap and cur_chap != prev_chap)
            if cur_chap:
                prev_chap = cur_chap
            all_xfade_items.append(
                {
                    "path": Path(m["seg_path"]),
                    "dur": float(m["seg_dur"]),
                    "is_chapter_break": is_ch_brk,
                }
            )

        chunk_sz = 12
        if len(all_xfade_items) <= chunk_sz:
            _run_xfade_batch(
                all_xfade_items,
                out_visual,
                intra_fade=intra_fade_s,
                chapter_fade=chapter_fade_s,
                trim_duration=target_duration,
            )
        else:
            chunk_items: list[dict[str, Any]] = []
            for c_i in range(0, len(all_xfade_items), chunk_sz):
                sub_items = all_xfade_items[c_i : c_i + chunk_sz]
                chunk_p = seg_dir / f"xfade_chunk_{c_i // chunk_sz:03d}.mp4"
                _run_xfade_batch(
                    sub_items,
                    chunk_p,
                    intra_fade=intra_fade_s,
                    chapter_fade=chapter_fade_s,
                    trim_duration=None,
                )
                c_dur = probe_duration(chunk_p)
                chunk_items.append(
                    {
                        "path": chunk_p,
                        "dur": c_dur if c_dur > 0.2 else sum(float(x["dur"]) for x in sub_items),
                        "is_chapter_break": bool(sub_items[0].get("is_chapter_break", False)),
                    }
                )
            _run_xfade_batch(
                chunk_items,
                out_visual,
                intra_fade=intra_fade_s,
                chapter_fade=chapter_fade_s,
                trim_duration=target_duration,
            )
        if cache_mgr is not None:
            cache_mgr.set("visual_concat_hash", visual_concat_hash)
    else:
        concat_seg_files = list(seg_files)
        if use_chapter_dip_only:
            # Crisp 0.0s Hard Cut between Visual Beats + zero-drift Dip-to-Dark (`chapter_fade_s`) at Chapter/Act boundaries
            dip_fades: dict[int, dict[str, float]] = {}
            prev_chap_lbl = ""
            for idx_m, m in enumerate(rendered_segments_meta):
                cur_chap_lbl = str(m.get("chapter_title") or "").strip()
                if idx_m > 0 and cur_chap_lbl and cur_chap_lbl != prev_chap_lbl:
                    half_dip = round(chapter_fade_s / 2.0, 3)
                    d_prev = float(rendered_segments_meta[idx_m - 1].get("seg_dur") or 0.0)
                    d_curr = float(m.get("seg_dur") or 0.0)
                    if d_prev > 0.45 and d_curr > 0.45:
                        dip_fades.setdefault(idx_m - 1, {})["out"] = min(half_dip, round(d_prev * 0.35, 3))
                        dip_fades.setdefault(idx_m, {})["in"] = min(half_dip, round(d_curr * 0.35, 3))
                if cur_chap_lbl:
                    prev_chap_lbl = cur_chap_lbl
            if dip_fades:
                console.print(
                    f"   [cyan]Visual Beat Transitions: Hard Cut 0.0s between beats · "
                    f"Dip-to-Dark {chapter_fade_s:.2f}s across {len(dip_fades)//2} chapter breaks (0.000s A/V sync)[/cyan]"
                )
                for seg_i, f_spec in dip_fades.items():
                    src_seg = concat_seg_files[seg_i]
                    seg_dur_i = float(rendered_segments_meta[seg_i].get("seg_dur") or probe_duration(src_seg))
                    dip_parts: list[str] = []
                    if f_spec.get("in", 0.0) > 0.02:
                        dip_parts.append(f"fade=t=in:st=0:d={f_spec['in']:.3f}:color=0x0B0F17")
                    if f_spec.get("out", 0.0) > 0.02:
                        st_out = max(0.0, seg_dur_i - f_spec["out"])
                        dip_parts.append(f"fade=t=out:st={st_out:.3f}:d={f_spec['out']:.3f}:color=0x0B0F17")
                    if dip_parts:
                        dipped_p = seg_dir / f"chdip_{seg_i:04d}_{rendered_segments_meta[seg_i]['seg_hash'][:10]}.mp4"
                        if not (use_cache and dipped_p.exists() and dipped_p.stat().st_size > 1024):
                            run_ffmpeg_encoded(
                                lambda force_cpu, _s=src_seg, _vf=",".join(dip_parts), _d=dipped_p: [
                                    "ffmpeg",
                                    "-y",
                                    "-i",
                                    str(_s),
                                    "-vf",
                                    _vf,
                                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                                    str(_d),
                                ],
                                check=True,
                            )
                        concat_seg_files[seg_i] = dipped_p

        concat_list = seg_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in concat_seg_files),
            encoding="utf-8",
        )

        # Fast path: zero-loss stream-copy concat when segments already align within 0.35s of target_duration
        copied_ok = False
        if abs(accumulated - target_duration) <= 0.35 and seg_files:
            copy_res = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-t",
                    f"{target_duration:.2f}",
                    "-c:v",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(out_visual),
                ],
                capture_output=True,
            )
            if copy_res.returncode == 0 and out_visual.exists() and out_visual.stat().st_size > 1024:
                try:
                    copied_dur = probe_duration(out_visual)
                    if abs(copied_dur - target_duration) <= 0.45:
                        copied_ok = True
                except Exception:
                    copied_ok = False

        if not copied_ok:
            run_ffmpeg_encoded(
                lambda force_cpu: [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_list),
                    "-t",
                    f"{target_duration:.2f}",
                    *video_encode_args(crf=16, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                    str(out_visual),
                ],
                check=True,
            )
        if cache_mgr is not None:
            cache_mgr.set("visual_concat_hash", visual_concat_hash)

    field_sfx_out: Path | None = None
    if enable_field_audio and sfx_wav_files:
        field_sfx_out = work_dir / "field_sfx.mp3"
        sfx_concat_hash = canonical_json_hash(
            {
                "sfx": [r["sfx_hash"] for r in rendered_results if r["sfx_wav"] is not None],
                "target_duration": round(float(target_duration), 2),
            }
        )
        if not (
            use_cache
            and cache_mgr is not None
            and field_sfx_out.exists()
            and field_sfx_out.stat().st_size > 512
            and cache_mgr.get("sfx_concat_hash") == sfx_concat_hash
        ):
            sfx_concat_txt = seg_dir / "concat_sfx.txt"
            sfx_concat_txt.write_text(
                "\n".join(f"file '{p.resolve().as_posix()}'" for p in sfx_wav_files),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(sfx_concat_txt),
                    "-t", f"{target_duration:.2f}", "-c:a", "libmp3lame", "-b:a", "192k",
                    str(field_sfx_out),
                ],
                capture_output=True,
                check=True,
            )
            if cache_mgr is not None:
                cache_mgr.set("sfx_concat_hash", sfx_concat_hash)

    return out_visual, len(probed_cache), loc_spans, field_sfx_out, rendered_segments_meta


def render_final_mp4(
    clean_visual: Path,
    voiceover_mp3: Path,
    ass_file: Path,
    final_mp4: Path,
    run_dir: Path,
    has_ass_events: bool = True,
    rendered_segments_meta: list[dict[str, Any]] | None = None,
    cache_mgr: BuildCacheManager | None = None,
    target_duration: float | None = None,
    subscribe_badge_png: Path | None = None,
    subscribe_badge_cfg: dict[str, Any] | None = None,
    canvas_size: tuple[int, int] = (1920, 1080),
) -> Path:
    use_cache = cache_mgr is not None and cache_mgr.enabled
    audio_fp = file_stat_fingerprint(voiceover_mp3)
    has_badge = subscribe_badge_png is not None and subscribe_badge_png.exists() and isinstance(subscribe_badge_cfg, dict)
    badge_fp = ""
    if has_badge:
        from subscribe_badge import badge_cache_fingerprint, build_overlay_expr

        badge_fp = badge_cache_fingerprint(subscribe_badge_cfg, canvas_size[0], canvas_size[1])

    if not has_ass_events and not has_badge:
        # VEXR clean / softsub mode: zero ASS overlays & no badge -> stream-copy CRF 16 clean_visual with zero generation loss!
        final_hash = canonical_json_hash(
            {
                "mode": "copy_clean",
                "clean": file_stat_fingerprint(clean_visual),
                "audio": audio_fp,
            }
        )
        if (
            use_cache
            and cache_mgr is not None
            and final_mp4.exists()
            and final_mp4.stat().st_size > 1024
            and cache_mgr.get("final_mp4_hash") == final_hash
        ):
            cache_mgr.stats["final_mp4_hit"] = True
            console.print("   [dim]Final MP4 Cache: HIT (unchanged clean stream + audio)[/dim]")
            return final_mp4

        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(clean_visual.resolve()),
            "-i",
            str(voiceover_mp3.resolve()),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(final_mp4.resolve()),
        ]
        subprocess.run(cmd, cwd=str(run_dir.resolve()), capture_output=True, check=True)
        if cache_mgr is not None:
            cache_mgr.set("final_mp4_hash", final_hash)
        return final_mp4

    if not has_ass_events and has_badge and subscribe_badge_png is not None and subscribe_badge_cfg is not None:
        active_enc = encoder_cache_tag()
        final_hash = canonical_json_hash(
            {
                "mode": "clean_with_badge",
                "clean": file_stat_fingerprint(clean_visual),
                "badge": badge_fp,
                "audio": audio_fp,
                "encoder": active_enc,
            }
        )
        if (
            use_cache
            and cache_mgr is not None
            and final_mp4.exists()
            and final_mp4.stat().st_size > 1024
            and cache_mgr.get("final_mp4_hash") == final_hash
        ):
            cache_mgr.stats["final_mp4_hit"] = True
            console.print("   [dim]Final MP4 Cache: HIT (unchanged clean stream + subscribe badge + audio)[/dim]")
            return final_mp4

        ovr_expr = build_overlay_expr(
            subscribe_badge_cfg,
            canvas_w=canvas_size[0],
            canvas_h=canvas_size[1],
            duration_sec=float(target_duration or 0.0),
        )
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(clean_visual.resolve()),
                "-i",
                str(subscribe_badge_png.resolve()),
                "-i",
                str(voiceover_mp3.resolve()),
                "-filter_complex",
                f"[0:v][1:v]{ovr_expr}[v]",
                "-map",
                "[v]",
                "-map",
                "2:a:0",
                *video_encode_args(crf=17, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(final_mp4.resolve()),
            ],
            cwd=run_dir.resolve(),
            check=True,
        )
        if cache_mgr is not None:
            cache_mgr.set("final_mp4_hash", final_hash)
        return final_mp4

    active_enc = encoder_cache_tag()
    seg_total_dur =sum(float(m["seg_dur"]) for m in (rendered_segments_meta or []))
    can_smart_hardsub = (
        use_cache
        and cache_mgr is not None
        and bool(rendered_segments_meta)
        and (target_duration is None or abs(seg_total_dur - float(target_duration)) <= 0.45)
    )

    if can_smart_hardsub and cache_mgr is not None and rendered_segments_meta:
        ass_header, ass_events = parse_ass_document(ass_file)
        ass_header_hash = canonical_json_hash({"ass_header": ass_header, "badge_fp": badge_fp})
        sub_jobs: list[dict[str, Any]] = []
        for m in rendered_segments_meta:
            seg_st = float(m["seg_start_s"])
            seg_dur = float(m["seg_dur"])
            overlapping = slice_ass_signature_for_window(ass_events, seg_st, seg_st + seg_dur)
            h_hash = compute_hardsub_seg_hash(
                clean_seg_hash=str(m["seg_hash"]),
                seg_start_s=seg_st,
                seg_dur_s=seg_dur,
                ass_header_hash=ass_header_hash,
                overlapping_event_sigs=overlapping,
                encoder_name=active_enc,
                crf=17,
            )
            sub_path = cache_mgr.final_segments_dir / f"subseg_{h_hash[:16]}.mp4"
            cache_mgr.mark_active(sub_path)
            sub_jobs.append(
                {
                    "seg_idx": int(m["seg_idx"]),
                    "clean_seg_path": Path(m["seg_path"]),
                    "seg_start_s": seg_st,
                    "sub_hash": h_hash,
                    "sub_path": sub_path,
                }
            )

        final_hash = canonical_json_hash(
            {
                "mode": "smart_hardsub",
                "sub_segs": [j["sub_hash"] for j in sub_jobs],
                "badge": badge_fp,
                "audio": audio_fp,
            }
        )
        if (
            final_mp4.exists()
            and final_mp4.stat().st_size > 1024
            and cache_mgr.get("final_mp4_hash") == final_hash
        ):
            cache_mgr.stats["final_mp4_hit"] = True
            cache_mgr.stats["hardsub_hits"] = len(sub_jobs)
            cache_mgr.stats["hardsub_misses"] = 0
            console.print("   [dim]Final MP4 Cache: HIT (0 segments re-burned)[/dim]")
            return final_mp4

        lock_guard = threading.Lock()
        sub_locks: dict[str, threading.Lock] = {}

        def _get_sub_lock(key: str) -> threading.Lock:
            with lock_guard:
                lk = sub_locks.get(key)
                if lk is None:
                    lk = threading.Lock()
                    sub_locks[key] = lk
                return lk

        def _burn_one_subseg(job: dict[str, Any]) -> bool:
            sp: Path = job["sub_path"]
            h_key = str(job["sub_hash"])
            with _get_sub_lock(h_key):
                if sp.exists() and sp.stat().st_size > 1024:
                    return True
                tmp_sp = atomic_tmp_media_path(sp, f"hs{job['seg_idx']}")
                vf_sub = f"setpts=PTS+{float(job['seg_start_s']):.3f}/TB,ass={ass_file.name},setpts=PTS-STARTPTS"
                try:
                    if has_badge and subscribe_badge_png is not None and subscribe_badge_cfg is not None:
                        seg_ovr = build_overlay_expr(
                            subscribe_badge_cfg,
                            canvas_w=canvas_size[0],
                            canvas_h=canvas_size[1],
                            duration_sec=float(target_duration or 0.0),
                            seg_offset_s=float(job["seg_start_s"]),
                        )
                        run_ffmpeg_encoded(
                            lambda force_cpu: [
                                "ffmpeg",
                                "-y",
                                "-i",
                                str(job["clean_seg_path"].resolve()),
                                "-i",
                                str(subscribe_badge_png.resolve()),
                                "-filter_complex",
                                f"[0:v]{vf_sub}[vsub];[vsub][1:v]{seg_ovr}[v]",
                                "-map",
                                "[v]",
                                "-an",
                                "-r",
                                "30",
                                *video_encode_args(crf=17, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                "-video_track_timescale",
                                "30000",
                                str(tmp_sp.resolve()),
                            ],
                            cwd=run_dir.resolve(),
                            check=True,
                        )
                    else:
                        run_ffmpeg_encoded(
                            lambda force_cpu: [
                                "ffmpeg",
                                "-y",
                                "-i",
                                str(job["clean_seg_path"].resolve()),
                                "-vf",
                                vf_sub,
                                "-an",
                                "-r",
                                "30",
                                *video_encode_args(crf=17, cpu_preset="fast", force_cpu=force_cpu, gop=30),
                                "-video_track_timescale",
                                "30000",
                                str(tmp_sp.resolve()),
                            ],
                            cwd=run_dir.resolve(),
                            check=True,
                        )
                    os.replace(tmp_sp, sp)
                finally:
                    tmp_sp.unlink(missing_ok=True)
                return False

        workers = get_parallel_workers()
        if workers > 1 and len(sub_jobs) > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                hit_flags = list(pool.map(_burn_one_subseg, sub_jobs))
        else:
            hit_flags = [_burn_one_subseg(j) for j in sub_jobs]

        hs_hits = sum(1 for x in hit_flags if x)
        hs_misses = len(hit_flags) - hs_hits
        cache_mgr.stats["hardsub_hits"] = hs_hits
        cache_mgr.stats["hardsub_misses"] = hs_misses
        console.print(
            f"   [dim]Smart Hardsub Cache: {hs_hits}/{len(sub_jobs)} segments reused, "
            f"{hs_misses} burned -> stream-copy splice[/dim]"
        )

        concat_final_txt = cache_mgr.final_segments_dir / "concat_final.txt"
        concat_final_txt.write_text(
            "\n".join(f"file '{j['sub_path'].resolve().as_posix()}'" for j in sub_jobs),
            encoding="utf-8",
        )
        tmp_final = atomic_tmp_media_path(final_mp4, "splice")
        try:
            splice_res = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_final_txt.resolve()),
                    "-i",
                    str(voiceover_mp3.resolve()),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    "-shortest",
                    str(tmp_final.resolve()),
                ],
                cwd=str(run_dir.resolve()),
                capture_output=True,
            )
            if splice_res.returncode == 0 and tmp_final.exists() and tmp_final.stat().st_size > 1024:
                os.replace(tmp_final, final_mp4)
                cache_mgr.set("final_mp4_hash", final_hash)
                return final_mp4
        finally:
            tmp_final.unlink(missing_ok=True)
        console.print("   [yellow]⚠ Smart Hardsub stream-copy fallback -> single-pass ASS burn[/yellow]")

    # Fallback / `--reuse-visual` / `--no-cache`: single-pass ASS burn on `clean_visual`
    full_final_hash = canonical_json_hash(
        {
            "mode": "full_hardsub",
            "clean": file_stat_fingerprint(clean_visual),
            "ass": file_content_sha256(ass_file),
            "badge": badge_fp,
            "audio": audio_fp,
            "encoder": active_enc,
        }
    )
    if (
        use_cache
        and cache_mgr is not None
        and final_mp4.exists()
        and final_mp4.stat().st_size > 1024
        and cache_mgr.get("final_mp4_hash") == full_final_hash
    ):
        cache_mgr.stats["final_mp4_hit"] = True
        console.print("   [dim]Final MP4 Cache: HIT (unchanged visual + ASS + audio)[/dim]")
        return final_mp4

    # Run inside run_dir so relative `ass=subtitles.ass` avoids Windows drive-colon escaping issues
    if has_badge and subscribe_badge_png is not None and subscribe_badge_cfg is not None:
        ovr_expr = build_overlay_expr(
            subscribe_badge_cfg,
            canvas_w=canvas_size[0],
            canvas_h=canvas_size[1],
            duration_sec=float(target_duration or 0.0),
        )
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(clean_visual.resolve()),
                "-i",
                str(subscribe_badge_png.resolve()),
                "-i",
                str(voiceover_mp3.resolve()),
                "-filter_complex",
                f"[0:v]ass={ass_file.name}[vsub];[vsub][1:v]{ovr_expr}[v]",
                "-map",
                "[v]",
                "-map",
                "2:a:0",
                *video_encode_args(crf=17, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(final_mp4.resolve()),
            ],
            cwd=run_dir.resolve(),
            check=True,
        )
    else:
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg",
                "-y",
                "-i",
                str(clean_visual.resolve()),
                "-i",
                str(voiceover_mp3.resolve()),
                "-vf",
                f"ass={ass_file.name}",
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                *video_encode_args(crf=17, cpu_preset="fast", force_cpu=force_cpu, faststart=True),
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-shortest",
                str(final_mp4.resolve()),
            ],
            cwd=run_dir.resolve(),
            check=True,
        )
    if cache_mgr is not None:
        cache_mgr.set("final_mp4_hash", full_final_hash)
    return final_mp4


def _fmt_youtube_timestamp(seconds: float) -> str:
    total_s = max(0, int(round(seconds)))
    hrs, rem = divmod(total_s, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _truncate_at_sentence(text: str, max_chars: int = 240) -> str:
    txt = str(text or "").strip()
    if len(txt) <= max_chars:
        return txt
    window = txt[:max_chars]
    for sep in ("。", "！", "？", ". ", "! ", "? "):
        idx = window.rfind(sep)
        if idx >= max_chars // 3:
            return window[: idx + len(sep)].strip()
    return window.rstrip("、, \t\n") + "…"


def _build_youtube_chapters_block(
    plan: dict[str, Any],
    duration_s: float,
    scene_timeline: list[dict[str, Any]] | None = None,
    dna: dict[str, Any] | None = None,
    existing_description: str = "",
) -> str:
    explicit_chapters = plan.get("chapters") or []
    # Skip auto-generating duplicate chapters if video_description already embeds a 00:00 chapter list
    if re.search(r"(?m)^0?0:00\s+\S", str(existing_description or "")):
        return ""

    mkt = str(plan.get("target_market") or (dna or {}).get("target_market") or "vi").strip().lower()
    header_map = {
        "ja": "■ 目次（チャプター）",
        "pl": "📌 Rozdziały:",
        "de": "📌 Kapitel:",
        "vi": "📌 Mốc thời gian:",
    }
    chapters_hdr = header_map.get(mkt, "📌 Chapters:")

    lines: list[str] = []
    if explicit_chapters:
        from youtube_metadata import _parse_timestamp_sec

        parsed_explicit: list[tuple[int, str, str]] = []
        for ch in explicit_chapters:
            if isinstance(ch, dict):
                ts = str(ch.get("time") or _fmt_youtube_timestamp(float(ch.get("start_s", 0.0)))).strip()
                lbl = str(ch.get("title") or "").strip()
                sec = _parse_timestamp_sec(ts)
                if ts and lbl and sec is not None:
                    parsed_explicit.append((sec, ts, lbl))
            elif isinstance(ch, str) and ch.strip():
                raw_line = ch.strip()
                sec = _parse_timestamp_sec(raw_line)
                if sec is not None:
                    parts = raw_line.split(None, 1)
                    if len(parts) == 2:
                        parsed_explicit.append((sec, parts[0], parts[1].strip()))
                else:
                    lines.append(raw_line)

        if parsed_explicit:
            safe_max_sec = int(duration_s - 5.0) if duration_s and duration_s >= 30.0 else None
            last_kept_sec = -999
            for sec, ts, lbl in parsed_explicit:
                if safe_max_sec is not None and sec > safe_max_sec:
                    # Clamp last chapter only if there is >= 10s room from previous chapter; otherwise drop it
                    clamped = max(0, int(duration_s - 12.0))
                    if clamped >= last_kept_sec + 10 and clamped <= safe_max_sec:
                        sec = clamped
                        ts = _fmt_youtube_timestamp(float(sec))
                    else:
                        continue
                if last_kept_sec >= 0 and sec <= last_kept_sec:
                    continue
                lines.append(f"{ts} {lbl}")
                last_kept_sec = sec
    elif scene_timeline and duration_s >= 120.0 and len(scene_timeline) >= 3:
        scenes_by_id = {
            str(sc.get("scene_id") or ""): sc for sc in (plan.get("scenes") or []) if isinstance(sc, dict)
        }
        # Group into 5–8 clean chapters spaced >= 35s apart (YouTube requires >= 10s & first at 00:00)
        last_ts = -999.0
        for idx, item in enumerate(scene_timeline):
            st = 0.0 if idx == 0 else float(item.get("start_s", 0.0))
            if idx > 0 and (st - last_ts) < 40.0 and idx < len(scene_timeline) - 1:
                continue
            if (duration_s - st) < 12.0 and idx > 0:
                continue
            sid = str(item.get("scene_id") or f"scene_{idx + 1}")
            sc_meta = scenes_by_id.get(sid, {})
            lbl = (sc_meta.get("chapter_title") or sc_meta.get("title") or "").strip()
            if not lbl:
                narr = str(item.get("narration") or "").strip()
                first_sent = re.split(r"(?<!\d)[.!?。！？](?!\d)", narr)[0].strip()
                words = first_sent.split()
                if len(words) <= 2 and len(first_sent) > 38:
                    lbl = first_sent[:38].rstrip("、, ") + "…"
                else:
                    lbl = " ".join(words[:10]) + ("..." if len(words) > 10 else "") if words else sid.replace("_", " ").title()
            lines.append(f"{_fmt_youtube_timestamp(st)} {lbl}")
            last_ts = st
    if not lines:
        return ""
    if not lines[0].startswith(("00:00", "0:00")):
        lines[0] = re.sub(r"^\d+:\d+(?::\d+)?", "00:00", lines[0])
    return f"\n\n{chapters_hdr}\n" + "\n".join(lines)


def write_post_package(
    plan: dict[str, Any],
    final_mp4: Path,
    duration_s: float,
    out_md: Path,
    thumb_info: dict[str, Any] | None = None,
    scene_timeline: list[dict[str, Any]] | None = None,
    dna: dict[str, Any] | None = None,
) -> None:
    from youtube_metadata import (
        build_youtube_studio_elements_markdown,
        compute_youtube_tags_budget,
        extract_youtube_tags,
        format_youtube_tags_csv,
        get_localized_credits_header,
        resolve_youtube_category_spec,
        sanitize_public_source_credits,
    )

    titles = [str(t).strip() for t in (plan.get("title_options") or []) if str(t).strip()]
    if not titles:
        fallback_t = str(plan.get("title") or plan.get("hook_banner") or "Video Xu Hướng Hôm Nay").strip()
        titles = [fallback_t]

    hashtags = " ".join(
        h if h.startswith("#") else f"#{h}" for h in (plan.get("hashtags") or ["xuhuong", "viral", "kienthuc"])
    )
    youtube_tags = extract_youtube_tags(plan)
    youtube_tags_csv = format_youtube_tags_csv(youtube_tags)
    youtube_tags_budget = compute_youtube_tags_budget(youtube_tags)
    short_caption = (
        (plan.get("caption") or "").strip()
        or _truncate_at_sentence(plan.get("video_description") or "", 240)
        or _truncate_at_sentence(plan.get("narration_text") or "", 220)
    )
    video_description = (plan.get("video_description") or "").strip() or short_caption
    pinned_comment = (plan.get("pinned_comment") or "").strip()
    source_disclaimer = (plan.get("source_disclaimer") or "").strip()
    if not source_disclaimer:
        cid = (plan.get("channel_id") or (dna or {}).get("channel_id") or "").strip()
        if cid == "goc_nhin_vu":
            source_disclaimer = (
                "Lưu ý: Nội dung trong video là góc nhìn và phân tích cá nhân mang tính tham khảo "
                "dựa trên dữ liệu công khai, không đại diện cho cơ quan báo chí hay khuyến nghị đầu tư tài chính."
            )
        elif cid == "conflict_osint":
            source_disclaimer = (
                "Lưu ý: Nội dung là phân tích chuyên môn về kỹ thuật khí tài và cục diện quốc tế "
                "dựa trên nguồn mở công khai (OSINT), không đại diện cho cơ quan báo chí."
            )
    archetype = (plan.get("narrative_archetype") or "unspecified").strip()
    monetization = plan.get("monetization_note") or "Gắn link sản phẩm Affiliate liên quan ở bình luận ghim / giỏ hàng."

    # Keep hashtags strictly on the final line of YouTube description
    trailing_hashtag_line = ""
    desc_lines = video_description.splitlines()
    if desc_lines and re.match(r"^(?:#\S+\s*)+$", desc_lines[-1].strip()):
        trailing_hashtag_line = desc_lines.pop().strip()
        video_description = "\n".join(desc_lines).rstrip()

    chapters_block = _build_youtube_chapters_block(
        plan, duration_s, scene_timeline=scene_timeline, dna=dna, existing_description=video_description
    )
    raw_credits = plan.get("source_credits") or []
    mkt = str(plan.get("target_market") or (dna or {}).get("target_market") or "vi").strip().lower()
    clean_credits = sanitize_public_source_credits(raw_credits, target_market=mkt)
    credits_block = ""
    if clean_credits:
        credits_hdr = get_localized_credits_header(mkt)
        if credits_hdr not in video_description:
            credits_block = "\n\n" + credits_hdr + "\n" + "\n".join(f"- {c}" for c in clean_credits)
    disclaimer_already_present = bool(
        source_disclaimer
        and (
            source_disclaimer in video_description
            or ("独自の解説・考察コンテンツ" in source_disclaimer and "独自の解説・考察コンテンツ" in video_description)
            or ("この物語はフィクションです" in source_disclaimer and "この物語はフィクションです" in video_description)
        )
    )
    disclaimer_block = f"\n\n{source_disclaimer}" if (source_disclaimer and not disclaimer_already_present) else ""
    first_tag = hashtags.split()[0] if hashtags.split() else ""
    if trailing_hashtag_line:
        desc_hashtags_block = f"\n\n{trailing_hashtag_line}"
    elif hashtags and first_tag not in video_description:
        desc_hashtags_block = f"\n\n{hashtags}"
    else:
        desc_hashtags_block = ""

    tags_block = (
        f"\n## 2c. Thẻ YouTube (Tags — dán vào ô Thẻ trong YouTube Studio, {len(youtube_tags)} thẻ · {youtube_tags_budget}/500 ký tự)\n"
        f"```text\n{youtube_tags_csv}\n```\n"
        if youtube_tags_csv
        else ""
    )

    pinned_heading = "## 2d." if tags_block else "## 2c."
    pinned_block = (
        f"\n{pinned_heading} Bình Luận Ghim Kích Hoạt Tranh Luận (Pinned Comment)\n```text\n{pinned_comment}\n```\n"
        if pinned_comment
        else ""
    )
    editorial_md = (
        (out_md.parent / "editorial_article.md")
        if (out_md.parent / "editorial_article.md").exists()
        else (out_md.parent.parent / "editorial_article.md")
    )
    article_link_line = (
        f"\n- **Bài viết bình luận độc lập (FB/Threads/Substack):** `{editorial_md.resolve()}`"
        if editorial_md.exists()
        else ""
    )

    # Auto-generate / refresh `<episode_root>/social_posts.md` on Long builds (or whenever companion_posts is provided)
    companion_bullets = ""
    companion_extra_sec = ""
    try:
        from companion_kit import (
            build_post_package_companion_links,
            get_companion_policy,
            write_social_posts_package,
        )
        from project_isolation import resolve_episode_root as _res_ep_root

        ep_root_for_pkg = _res_ep_root(out_md)
        ck_pol = get_companion_policy(dna)
        v_fmt_cur = (plan.get("video_format") or "short_9x16").strip().lower()
        social_md_target = ep_root_for_pkg / "social_posts.md"
        if plan.get("companion_posts") or (
            v_fmt_cur == "long_16x9"
            and ck_pol.get("short_posts_policy") == "always"
            and not social_md_target.exists()
        ):
            write_social_posts_package(plan, ep_root_for_pkg, dna=dna, out_md=social_md_target)
        companion_bullets, companion_extra_sec = build_post_package_companion_links(plan, out_md, dna=dna)
    except Exception as _ck_exc:
        console.print(f"[yellow]⚠ Companion Kit link/render warning: {_ck_exc}[/yellow]")
    thumb_path_str = (thumb_info or {}).get("thumbnail_path", "")
    thumb_link_line = (
        f"\n- **Thumbnail ({thumb_info.get('width')}x{thumb_info.get('height')}, {thumb_info.get('size_kb')} KB):** `{thumb_path_str}`"
        if thumb_info and thumb_path_str
        else ""
    )
    feed_prev_path = str((thumb_info or {}).get("feed_preview_path") or "").strip()
    feed_prev_line = f"\n- **Ảnh kiểm định Mobile Feed & Squint Test:** `{feed_prev_path}`" if feed_prev_path else ""
    thumb_tmpl = str((thumb_info or {}).get("template") or "").strip()
    tmpl_line = f"\n- **Template / Engine:** `{thumb_tmpl}` (`{(thumb_info or {}).get('engine', 'pillow')}`)" if thumb_tmpl else ""
    thumb_section = (
        f"""## 3. Thumbnail (Ảnh Bìa Video)
- **File ảnh:** `{thumb_path_str}`{feed_prev_line}{tmpl_line}
- **Độ phân giải & Dung lượng:** `{thumb_info.get('width')}x{thumb_info.get('height')}` (`{thumb_info.get('size_kb')} KB`)
- **Nguồn nền:** `{thumb_info.get('bg_source', '')}`
- **Nhãn góc (Kicker):** `{thumb_info.get('kicker', '')}`
- **Con số nhấn (Highlight Metric):** `{thumb_info.get('highlight_metric', '')}`
- **Dòng chữ chính (Headline):** `{thumb_info.get('headline', '')}`
"""
        if thumb_info and thumb_path_str
        else "## 3. Thumbnail (Ảnh Bìa Video)\n- *(Chưa tạo file thumbnail — hãy chạy `src/thumbnail_builder.py --plan script_plan.json`)*\n"
    )

    v_fmt = (plan.get("video_format") or "short_9x16").strip().lower()
    fmt_label = "Chuẩn 16:9 Ngang - 1920x1080 @ 30fps (Video Dài)" if v_fmt == "long_16x9" else "Chuẩn 9:16 Dọc - 1080x1920 @ 30fps (Short Cut)"

    eff_ai_disc = resolve_effective_ai_disclosure(plan, out_md)
    has_realistic_ai = eff_ai_disc["has_realistic_synthetic_media"]
    ai_disc_reason = eff_ai_disc["reason"]
    if has_realistic_ai:
        ai_disclosure_block = (
            "- **Khuyến nghị YouTube Studio (`Altered or synthetic content`):** **`[CẦN TÍCH CHỌN — CÓ]`**\n"
            f"- **Lý do:** {ai_disc_reason or 'Video có cảnh/âm thanh AI tạo trông hoặc nghe giống thật (người thật / sự kiện ngoài đời thật).'}"
        )
    else:
        ai_disclosure_block = (
            "- **Khuyến nghị YouTube Studio (`Altered or synthetic content`):** **`[KHÔNG CẦN TÍCH — KHÔNG]`**\n"
            f"- **Lý do:** {ai_disc_reason or 'Chỉ sử dụng B-roll tư liệu, đồ họa 2D/biểu đồ minh họa và giọng TTS đọc phân tích không giả mạo người thật hay sự kiện ngoài đời thật. (Lưu ý: nếu bạn có tự chèn thêm cảnh AI photorealistic trông như quay thật, hãy chuyển sang tích CÓ).'}"
        )

    srt_cand = (
        (out_md.parent / "subtitles.srt")
        if (out_md.parent / "subtitles.srt").is_file()
        else ((final_mp4.parent / "subtitles.srt") if (final_mp4.parent / "subtitles.srt").is_file() else None)
    )
    srt_link_line = (
        f"\n- **File Phụ đề sạch (.srt — tải lên mục Phụ đề YouTube Studio):** `{srt_cand.resolve()}`"
        if srt_cand is not None
        else ""
    )
    studio_elements_section = build_youtube_studio_elements_markdown(
        plan,
        duration_s=duration_s,
        srt_path=srt_cand,
        dna=dna,
        scene_timeline=scene_timeline,
    )

    cat_spec = resolve_youtube_category_spec(plan, dna=dna)
    cat_edu_tail = f" → Loại: `{cat_spec['education_type_vi']}`" if cat_spec["education_type_vi"] else ""
    cat_header_line = (
        f"**`{cat_spec['label_vi']}`** (`{cat_spec['label_en']}` · ID `{cat_spec['category_id']}`){cat_edu_tail}"
    )

    resolved_voice = plan.get("voice") or ((dna or {}).get("voice_and_style") or {}).get("voice") or "vi-VN-HoaiMyNeural"
    md = f"""# Gói Xuất Bản Video: {plan.get("project_name", "ShortVideo")}

- **File MP4 hoàn chỉnh:** `{final_mp4.resolve()}`{srt_link_line}{thumb_link_line}{article_link_line}{companion_bullets}
- **Thời lượng:** `{duration_s:.1f}s` ({fmt_label})
- **Danh mục YouTube Studio (`Hiện thêm → Danh mục`):** {cat_header_line}
- **Giọng đọc:** `{resolved_voice}`
- **Kiểu mạch kể (Narrative Archetype):** `{archetype}`

## 1. Tiêu đề Video (A/B Testing)
{chr(10).join(f"- {t}" for t in titles)}

## 2. Mô tả Video (YouTube / Facebook — Copy dán ngay)
```text
{video_description}{chapters_block}{credits_block}{disclaimer_block}{desc_hashtags_block}
```

## 2b. Caption Ngắn (Shorts / TikTok / Reels)
```text
{short_caption}

{hashtags}
```
{tags_block}{pinned_block}
{thumb_section}
{studio_elements_section}
## 4. Gợi ý Kiếm tiền / Chuyển đổi (Monetization)
{monetization}

## 4b. Khai báo nhãn AI trong YouTube Studio (Altered or synthetic content)
{ai_disclosure_block}{companion_extra_sec}

## 5. Kịch bản Thuyết minh Gốc
> {plan.get("narration_text", "")}
"""
    out_md.write_text(md, encoding="utf-8")


def _enforce_pre_build_gates(
    *,
    plan: dict[str, Any],
    plan_path: Path,
    run_dir: Path,
    episode_root: Path,
    dna: dict[str, Any],
    skip_compliance: bool,
    skip_post_qa: bool,
    emergency_override_reason: str,
    only_metadata: bool,
) -> None:
    from project_isolation import RUNS_DIR, _is_subpath
    from youtube_metadata import audit_youtube_metadata

    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    reason_clean = (emergency_override_reason or "").strip()

    if skip_compliance and not bool(comp_policy.get("allow_skip_compliance", False)):
        if len(reason_clean) < 15:
            raise RuntimeError(
                "[video_builder] `--skip-compliance` bị CẤM theo `compliance_policy` của kênh! "
                "Nếu thật sự cần ngoại lệ khẩn cấp, phải truyền `--emergency-override-reason` >= 15 ký tự."
            )

    if skip_post_qa and len(reason_clean) < 15:
        raise RuntimeError(
            "[video_builder] `--skip-post-qa` yêu cầu `--emergency-override-reason` >= 15 ký tự."
        )

    # User approval gate (e.g. goc_nhin_vu two-stage workflow)
    dual_cfg = dna.get("dual_output_spec") if isinstance(dna.get("dual_output_spec"), dict) else {}
    require_approval = bool(
        comp_policy.get("require_user_approval_before_render", False)
        or dual_cfg.get("workflow_mode") == "two_stage_approval"
    )
    if require_approval and not only_metadata:
        brief_candidates = [
            episode_root / "vu_brief.json",
            episode_root / "episode_brief.json",
            run_dir / "vu_brief.json",
        ]
        brief_file = next((p for p in brief_candidates if p.exists()), None)
        if _is_subpath(episode_root, RUNS_DIR) or brief_file is not None:
            if brief_file is None:
                raise RuntimeError(
                    f"[video_builder] Kênh '{dna.get('channel_id') or plan.get('channel_id')}' yêu cầu quy trình duyệt 2 bước, "
                    f"nhưng không tìm thấy `vu_brief.json` tại '{episode_root}'!"
                )
            try:
                brief_d = json.loads(brief_file.read_text(encoding="utf-8"))
            except Exception as exc:
                raise RuntimeError(f"[video_builder] Không đọc được '{brief_file}': {exc}") from exc
            if brief_d.get("user_approved") is not True:
                raise RuntimeError(
                    f"[video_builder] CHƯA ĐƯỢC NGƯỜI DÙNG PHÊ DUYỆT BƯỚC 1 (`{brief_file.name}` chưa có `user_approved: true`). "
                    f"Hãy trình bản thảo cho người dùng chốt, sau đó chạy `commentary_studio.py approve-brief --run-dir \"{episode_root}\"` trước khi render MP4!"
                )

    # Verify-sheet & Blind QA Verdict gate before rendering multi-scene MP4
    scenes_cfg = plan.get("scenes") or []
    if (
        not only_metadata
        and not skip_compliance
        and bool(comp_policy.get("require_verify_sheet_before_render", False))
        and len(scenes_cfg) >= 3
    ):
        def _find_verify_sheets(pattern: str) -> list[Path]:
            hits = list((run_dir / "verify_sheets").glob(pattern))
            if not hits and episode_root != run_dir:
                hits = list((episode_root / "verify_sheets").glob(pattern))
            return hits

        blind_hits = _find_verify_sheets("blind_verify_sheet_*.jpg")
        std_hits = _find_verify_sheets("verify_sheet_*.jpg")
        if not blind_hits and not std_hits:
            raise RuntimeError(
                f"[video_builder] CHƯA XUẤT VERIFY SHEET để soi khớp Hình–Thoại! "
                f"Hãy chạy `visual_matcher.py render-verify-sheet --plan \"{plan_path}\" --out-dir \"{run_dir / 'verify_sheets'}\" --blind` "
                f"và kiểm toán trước khi dựng MP4!"
            )

        total_shots = sum(len(sc.get("shots") or []) for sc in scenes_cfg)
        if total_shots > 0:
            if not blind_hits:
                raise RuntimeError(
                    f"[video_builder] CHƯA XUẤT BLIND VERIFY SHEET (`blind_verify_sheet_*.jpg`)! "
                    f"Hãy chạy `visual_matcher.py render-verify-sheet --plan \"{plan_path}\" --out-dir \"{run_dir / 'verify_sheets'}\" --blind`."
                )
            from visual_matcher import validate_blind_qa_verdict

            bqa = validate_blind_qa_verdict(plan, plan_path, require_file=True)
            if not bqa["passed"]:
                raise RuntimeError(
                    f"[video_builder] CHƯA QUA CỔNG KIỂM TOÁN MÙ (BLIND QA): {bqa['reason']}"
                )

    # Independent Script Review Gate before rendering multi-scene MP4
    if (
        not only_metadata
        and not skip_compliance
        and bool(comp_policy.get("require_script_review_before_render", False))
        and len(scenes_cfg) >= 3
    ):
        from compliance_guard import validate_script_review_report

        sr_res = validate_script_review_report(run_dir, episode_root)
        if not sr_res["passed"]:
            raise RuntimeError(
                f"[video_builder] CHƯA QUA CỔNG REVIEW KỊCH BẢN ĐỘC LẬP (`script_review_report.md`): {sr_res['reason']}"
            )

    # Un-bypassable metadata angle-bracket & map-override checks even when --skip-compliance is passed with reason
    if skip_compliance:
        yt_res = audit_youtube_metadata(plan)
        angle_errs = [e for e in yt_res.get("hard_errors") or [] if "<" in e or ">" in e or "ngoặc nhọn" in e.lower()]
        if angle_errs:
            raise RuntimeError("[video_builder] Metadata vi phạm cấm tuyệt đối dấu '<' / '>': " + "; ".join(angle_errs))

        dna_mkt = str(dna.get("target_market") or dna.get("language") or "vi").strip().lower().split("-")[0]
        raw_mkt = str(plan.get("target_market") or plan.get("language") or "").strip().lower().split("-")[0]
        raw_map_std = str(plan.get("map_standard") or "").strip().lower()
        if dna_mkt in ("", "vi") and not bool(comp_policy.get("allow_plan_market_override", False)):
            if (raw_mkt and raw_mkt != "vi") or raw_map_std in ("international", "target_market", "global", "foreign"):
                raise RuntimeError(
                    "[video_builder] CẤM ghi đè `target_market`/`map_standard` sang thị trường ngoại trên kênh Việt Nam!"
                )


async def build_pipeline(
    plan_path: Path,
    skip_compliance: bool = False,
    reuse_voiceover: bool = False,
    reuse_visual: bool = False,
    only_metadata: bool = False,
    no_cache: bool = False,
    prune_cache: bool = False,
    burn_subs_override: bool | None = None,
    word_align: bool | None = None,
    emergency_override_reason: str = "",
    skip_post_qa: bool = False,
) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    run_dir = plan_path.parent.resolve()
    cache_mgr = BuildCacheManager(run_dir, enabled=not no_cache)

    from channel_manager import load_channel_dna

    plan_channel_id = (plan.get("channel_id") or "").strip()
    try:
        dna = load_channel_dna(plan_channel_id)
    except Exception:
        dna_path = Path(__file__).resolve().parent.parent / "config" / "channel_dna.json"
        dna = json.loads(dna_path.read_text(encoding="utf-8")) if dna_path.exists() else {}

    from project_isolation import enforce_project_source_isolation, resolve_episode_root

    # UN-BYPASSABLE Project Isolation Firewall: runs BEFORE skip_compliance so --skip-compliance
    # can NEVER splice B-roll videos belonging to another project under runs/.
    enforce_project_source_isolation(plan, plan_path, context_label="video_builder")
    episode_root = resolve_episode_root(plan_path)

    _enforce_pre_build_gates(
        plan=plan,
        plan_path=plan_path,
        run_dir=run_dir,
        episode_root=episode_root,
        dna=dna,
        skip_compliance=skip_compliance,
        skip_post_qa=skip_post_qa,
        emergency_override_reason=emergency_override_reason,
        only_metadata=only_metadata,
    )

    if not skip_compliance:
        from compliance_guard import audit_script_plan

        comp_rep = audit_script_plan(plan_path)
        if not comp_rep["passed"]:
            raise RuntimeError(
                "Compliance Guard BLOCKED render due to policy/copyright violations: "
                + "; ".join(comp_rep["hard_violations"])
            )

    top_src_raw = (plan.get("source_video_path") or "").strip()
    default_source = Path(top_src_raw).resolve() if top_src_raw else None
    if default_source is not None and not default_source.exists():
        raise FileNotFoundError(f"Source video not found: {default_source}")

    style_cfg = dna.get("voice_and_style", {})
    vis_cfg = dna.get("visual_and_editing_rules", {})
    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    _enc_archetype = str(
        comp_policy.get("production_archetype")
        or style_cfg.get("production_archetype")
        or plan.get("production_archetype")
        or ""
    )
    _enc_profile = set_encode_profile(
        encode_profile_for_archetype(_enc_archetype, plan.get("encode_profile") or dna.get("encode_profile"))
    )
    console.print(f"   [dim]Encode profile: {_enc_profile} (archetype={_enc_archetype or 'n/a'})[/dim]")
    allow_mkt_override = bool(comp_policy.get("allow_plan_market_override", False))
    dna_mkt = str(dna.get("target_market") or dna.get("language") or "").strip().lower().split("-")[0]
    dna_map_std = str(dna.get("map_standard") or "").strip().lower()
    if dna_mkt and not allow_mkt_override:
        plan_target_market = dna_mkt
        plan_map_standard = dna_map_std or str(plan.get("map_standard") or "").strip().lower()
    else:
        plan_target_market = str(
            plan.get("target_market")
            or plan.get("language")
            or dna_mkt
            or "vi"
        ).strip().lower().split("-")[0]
        plan_map_standard = str(
            plan.get("map_standard")
            or dna_map_std
            or ""
        ).strip().lower()
    plan_subtitle_font = str(
        plan.get("subtitle_font")
        or vis_cfg.get("subtitle_font")
        or style_cfg.get("subtitle_font")
        or ""
    ).strip()
    tts_engine = (plan.get("tts_engine") or style_cfg.get("tts_engine") or "vieneu").lower()
    vndub_cmd = style_cfg.get("vndub_cmd") or r"D:\vndub\vndub\vndub.cmd"
    vndub_style = plan.get("vndub_style") or style_cfg.get("vndub_style") or "podcast"
    voice = plan.get("voice") or style_cfg.get("voice") or "Thanh Bình"
    raw_spd = plan.get("speed") if plan.get("speed") is not None else style_cfg.get("speed")
    speed = float(raw_spd) if raw_spd is not None else 1.00
    raw_takes = plan.get("takes") if plan.get("takes") is not None else style_cfg.get("takes")
    takes = int(raw_takes) if raw_takes is not None else 1
    raw_lufs = plan.get("lufs") if plan.get("lufs") is not None else style_cfg.get("lufs")
    lufs = float(raw_lufs) if raw_lufs is not None else -14.0
    voice_firmness = bool(
        plan.get("voice_firmness")
        if plan.get("voice_firmness") is not None
        else style_cfg.get("voice_firmness", False)
    )
    video_format = (plan.get("video_format") or "short_9x16").strip().lower()
    is_long_16x9 = video_format == "long_16x9"
    canvas_w, canvas_h = (1920, 1080) if is_long_16x9 else (1080, 1920)
    stream_cfg = (dna.get("dual_video_streams") or {}).get(video_format) or {}
    rate = plan.get("rate") or stream_cfg.get("tts_rate") or style_cfg.get("rate") or "+12%"
    scenes_cfg = plan.get("scenes") or []
    if scenes_cfg:
        plan["narration_text"] = "\n\n".join(
            (sc.get("narration") or "").strip() for sc in scenes_cfg if (sc.get("narration") or "").strip()
        )
    narration_raw = plan["narration_text"].strip()
    clean_plain_narration, directed_narration, highlight_phrases = sanitize_narration_and_extract_highlights(
        narration_raw, explicit_highlights=plan.get("highlight_terms") or []
    )
    plan["narration_text"] = clean_plain_narration
    hook_banner = (plan.get("hook_banner") or "").strip()
    if not hook_banner and not is_long_16x9:
        thumb_cfg = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
        hm = str(thumb_cfg.get("highlight_metric") or "").strip()
        hl = str(thumb_cfg.get("headline") or "").strip()
        if hm and hl:
            hook_banner = f"{hm}｜{hl}"
        elif hl or hm:
            hook_banner = hl or hm
    brand_tag = (
        plan.get("brand_tag")
        if plan.get("brand_tag") is not None
        else (dna.get("brand_tag", "") if vis_cfg.get("show_brand_watermark", True) else "")
    )

    voice_mp3 = run_dir / "voiceover.mp3"
    srt_path = run_dir / "subtitles.srt"
    ass_path = run_dir / "subtitles.ass"
    clean_visual = run_dir / ("clean_visual_16x9.mp4" if is_long_16x9 else "clean_visual_9x16.mp4")
    final_mp4 = run_dir / ("final_long_16x9.mp4" if is_long_16x9 else "final_short.mp4")
    post_md = run_dir / "post_package.md"

    # Fast path: `--only-metadata` updates Thumbnail + post_package.md + build_result.json in <1s without touching video/audio!
    if only_metadata:
        if not final_mp4.exists():
            raise FileNotFoundError(f"--only-metadata requires existing video: {final_mp4}")
        prev_res_path = run_dir / "build_result.json"
        prev_res = json.loads(prev_res_path.read_text(encoding="utf-8")) if prev_res_path.exists() else {}
        tl_path = run_dir / "scene_sync_timeline.json"
        scene_timeline = json.loads(tl_path.read_text(encoding="utf-8")) if tl_path.exists() else []
        target_dur = float(prev_res.get("duration_sec") or probe_duration(final_mp4))
        console.print(
            f"[bold cyan]Metadata-Only Mode: Regenerating Thumbnail ({'1280x720 16:9' if is_long_16x9 else '1080x1920 9:16'}) & Publish Package...[/bold cyan]"
        )
        from thumbnail_builder import build_thumbnail_from_plan

        thumb_info = build_thumbnail_from_plan(plan=plan, run_dir=run_dir, dna=dna)
        write_post_package(
            plan,
            final_mp4,
            target_dur,
            post_md,
            thumb_info=thumb_info,
            scene_timeline=scene_timeline,
            dna=dna,
        )
        prev_res.update(
            {
                "project_name": plan.get("project_name", run_dir.name),
                "duration_sec": target_dur,
                "thumbnail_path": thumb_info["thumbnail_path"],
                "thumbnail_info": thumb_info,
                "post_package_path": str(post_md.resolve()),
                "final_mp4_path": str(final_mp4.resolve()),
            }
        )
        prev_res_path.write_text(json.dumps(prev_res, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(
            f"[bold green]Metadata update complete (0s video render) -> {post_md.resolve()} | Thumbnail -> {thumb_info['thumbnail_path']}[/bold green]"
        )
        return prev_res

    raw_vo_srt = voice_mp3.with_suffix(".srt")
    scene_audio_spans: list[dict[str, Any]] | None = None
    non_empty_scenes = [sc for sc in scenes_cfg if (sc.get("narration") or "").strip()]
    base_dict_json = Path(__file__).resolve().parent.parent / "config" / "pronunciation_vi.json"
    raw_scene_pause = (
        plan.get("inter_scene_pause_sec")
        if plan.get("inter_scene_pause_sec") is not None
        else style_cfg.get("inter_scene_pause_sec", INTER_SCENE_PAUSE_DEFAULT_SEC)
    )
    default_scene_pause = max(0.0, float(raw_scene_pause))
    raw_chapter_pause = (
        plan.get("chapter_break_pause_sec")
        if plan.get("chapter_break_pause_sec") is not None
        else style_cfg.get("chapter_break_pause_sec", 0.0)
    )
    chapter_break_pause = max(0.0, float(raw_chapter_pause or 0.0))
    if chapter_break_pause > default_scene_pause and len(scenes_cfg) >= 2:
        prev_ch_lbl = str((scenes_cfg[0] or {}).get("chapter_title") or "").strip()
        for idx_sc in range(1, len(scenes_cfg)):
            cur_sc = scenes_cfg[idx_sc]
            prev_sc = scenes_cfg[idx_sc - 1]
            if not isinstance(cur_sc, dict) or not isinstance(prev_sc, dict):
                continue
            cur_ch_lbl = str(cur_sc.get("chapter_title") or "").strip()
            if cur_ch_lbl and cur_ch_lbl != prev_ch_lbl:
                if prev_sc.get("pause_after_s") is None:
                    prev_sc["pause_after_s"] = chapter_break_pause
            if cur_ch_lbl:
                prev_ch_lbl = cur_ch_lbl

    if reuse_voiceover and voice_mp3.exists() and raw_vo_srt.exists():
        console.print(
            f"[bold cyan]1. Reusing verified Studio Voiceover ('{voice_mp3.name}' + '{raw_vo_srt.name}')...[/bold cyan]"
        )
        cache_mgr.stats["voice_mode"] = "manual_reuse"
        cache_mgr.stats["voice_hits"] = max(1, len(non_empty_scenes))
        cached_spans = cache_mgr.get("scene_audio_spans")
        if isinstance(cached_spans, list) and len(cached_spans) == len(scenes_cfg):
            scene_audio_spans = cached_spans
        if _is_cjk_language(voice=voice, text=clean_plain_narration):
            cues = parse_raw_srt_blocks(raw_vo_srt)
        else:
            cues = parse_srt_and_split_short_cues(
                raw_vo_srt,
                max_words_per_cue=6,
                aspect_mode=video_format,
                reference_plain_text=clean_plain_narration,
            )
    elif tts_engine == "vieneu" and Path(vndub_cmd).exists() and len(non_empty_scenes) >= 1 and cache_mgr.enabled:
        console.print(
            f"[bold cyan]1. Incremental Per-Scene Vietnamese Voice via VieNeu 48kHz ('{voice}', speed={speed}x, {lufs} LUFS, {len(non_empty_scenes)} scenes)...[/bold cyan]"
        )
        cues, scene_audio_spans = synthesize_vieneu_per_scene_cached(
            scenes_cfg,
            voice_mp3,
            cache_mgr,
            vndub_cmd=vndub_cmd,
            voice=voice,
            speed=speed,
            vndub_style=vndub_style,
            lufs=lufs,
            enable_qc=bool(plan.get("enable_qc", True)),
            voice_firmness=voice_firmness,
            takes=takes,
            aspect_mode=video_format,
            reference_plain_text=clean_plain_narration,
            default_inter_scene_pause_sec=default_scene_pause,
        )
    elif tts_engine == "vieneu" and Path(vndub_cmd).exists():
        full_tts_hash = compute_full_tts_hash(
            tts_engine="vieneu",
            text=expand_special_symbols_for_tts(directed_narration),
            voice=voice,
            speed=speed,
            rate=rate,
            vndub_style=vndub_style,
            lufs=lufs,
            enable_qc=bool(plan.get("enable_qc", True)),
            voice_firmness=voice_firmness,
            takes=takes,
            pron_dict_hash=file_content_sha256(base_dict_json),
        )
        if (
            cache_mgr.enabled
            and voice_mp3.exists()
            and raw_vo_srt.exists()
            and cache_mgr.get("full_tts_hash") == full_tts_hash
        ):
            cache_mgr.stats["voice_mode"] = "full_cached"
            cache_mgr.stats["voice_hits"] = 1
            console.print(
                f"[bold cyan]1. Voiceover Cache HIT ('{voice_mp3.name}' unchanged)...[/bold cyan]"
            )
            cues = parse_srt_and_split_short_cues(
                raw_vo_srt,
                max_words_per_cue=6,
                aspect_mode=video_format,
                reference_plain_text=clean_plain_narration,
            )
        else:
            cache_mgr.stats["voice_misses"] = 1
            console.print(
                f"[bold cyan]1. Generating Studio Vietnamese Voice via VieNeu 48kHz ('{voice}', speed={speed}x, {lufs} LUFS, Whisper QC=ON)...[/bold cyan]"
            )
            cues = synthesize_vieneu_and_cues(
                directed_narration,
                voice_mp3,
                vndub_cmd=vndub_cmd,
                voice=voice,
                speed=speed,
                vndub_style=vndub_style,
                lufs=lufs,
                enable_qc=bool(plan.get("enable_qc", True)),
                voice_firmness=voice_firmness,
                takes=takes,
                aspect_mode=video_format,
                reference_plain_text=clean_plain_narration,
            )
            cache_mgr.set("full_tts_hash", full_tts_hash)
    elif tts_engine == "aivis":
        from aivis_tts import AivisSpeechClient, AivisVoiceCast

        aivis_cfg = {
            **(style_cfg.get("aivis") if isinstance(style_cfg.get("aivis"), dict) else {}),
            **(plan.get("aivis") if isinstance(plan.get("aivis"), dict) else {}),
        }
        aivis_client = AivisSpeechClient.from_config(aivis_cfg)
        aivis_client.resolve_style_id()  # fail fast with a clear message if the engine/voice is missing
        aivis_cast = AivisVoiceCast.from_plan(aivis_cfg, plan, narrator_client=aivis_client)
        if aivis_cast is not None:
            aivis_cast.resolve_all()
            aivis_client = aivis_cast.narrator_client
        if not cache_mgr.enabled or not non_empty_scenes:
            raise RuntimeError("tts_engine='aivis' cần chế độ dựng giọng theo từng scene (bật cache, có narration).")
        ja_extra_readings = normalize_reading_notes(plan.get("tts_reading_notes")) or None
        ja_pause_profile = plan.get("ja_pause_profile") if isinstance(plan.get("ja_pause_profile"), dict) else None
        _, _, ja_dict_fp = load_ja_pronunciation_config(extra_entries=ja_extra_readings)
        if aivis_cfg.get("sync_user_dict", True):
            global_pairs, _, _ = load_ja_pronunciation_config()
            merged_dict = {**dict(global_pairs), **(ja_extra_readings or {})}
            dict_rep = aivis_client.sync_user_dict(merged_dict)
            if aivis_cast is not None:
                aivis_cast.propagate_user_dict()
            console.print(
                f"[dim]AivisSpeech user dict: {len(aivis_client.dict_surfaces)}/{dict_rep['eligible']} từ "
                f"(+{len(dict_rep['added'])} mới, {len(dict_rep['updated'])} cập nhật)[/dim]"
            )
            for err in dict_rep["errors"][:5]:
                console.print(f"[yellow]⚠ Không thêm được vào từ điển (dùng thay kana): {err}[/yellow]")
        voice_eq_preset = str(plan.get("voice_eq_preset") or style_cfg.get("voice_eq_preset") or "").strip()
        if aivis_cast is not None:
            cast_summary = ", ".join(f"{rk}={lbl}" for rk, lbl in aivis_cast.summary_labels().items())
            console.print(f"[bold magenta]🎭 Hybrid Role Cast ({len(aivis_cast.summary_labels())} vai):[/bold magenta] {cast_summary}")
        console.print(
            f"[bold cyan]1. Incremental Per-Scene AivisSpeech ({aivis_client._style_label}, "
            f"speed={aivis_client.speed_scale}, eq={voice_eq_preset or ('firm' if voice_firmness else 'off')}, "
            f"pause={default_scene_pause:.2f}s, {len(non_empty_scenes)} scenes)...[/bold cyan]"
        )
        cues, scene_audio_spans = await synthesize_edge_per_scene_cached(
            scenes_cfg,
            voice_mp3,
            cache_mgr,
            voice="ja-aivis",
            rate="+0%",
            engine_tag=f"ja_kana_{ja_dict_fp}",
            max_words_per_cue=6,
            voice_firmness=voice_firmness,
            aspect_mode=video_format,
            default_inter_scene_pause_sec=default_scene_pause,
            pause_profile=ja_pause_profile,
            ja_extra_readings=ja_extra_readings,
            aivis_client=aivis_client,
            aivis_cast=aivis_cast,
            voice_eq_preset=voice_eq_preset,
        )
    else:
        is_edge_bcp47 = bool(re.match(r"^[a-z]{2,3}-[A-Z]{2}-", voice or ""))
        edge_voice = voice if is_edge_bcp47 else (style_cfg.get("fallback_edge_voice") or "vi-VN-HoaiMyNeural")
        edge_engine_tag = "edge_phonetic_v2"
        ja_extra_readings = normalize_reading_notes(plan.get("tts_reading_notes")) or None
        ja_pause_profile = plan.get("ja_pause_profile") if isinstance(plan.get("ja_pause_profile"), dict) else None
        if edge_voice.lower().startswith("ja-"):
            _, _, ja_dict_fp = load_ja_pronunciation_config(extra_entries=ja_extra_readings)
            edge_engine_tag = f"edge_ja_kana_v4_{ja_dict_fp}"
        if (ja_pause_profile or ja_extra_readings) and not (len(non_empty_scenes) >= 1 and cache_mgr.enabled):
            console.print(
                "[bold yellow]⚠ `ja_pause_profile` / `tts_reading_notes` chỉ áp dụng ở chế độ Edge TTS theo từng scene "
                "(cần bật cache) — lần dựng này sẽ bỏ qua.[/bold yellow]"
            )
        if len(non_empty_scenes) >= 1 and cache_mgr.enabled:
            console.print(
                f"[bold cyan]1. Incremental Per-Scene Edge-TTS 48kHz ({edge_voice}, {rate}, "
                f"pause={default_scene_pause:.2f}s, eq={'ON' if voice_firmness else 'OFF'}, {len(non_empty_scenes)} scenes)...[/bold cyan]"
            )
            cues, scene_audio_spans = await synthesize_edge_per_scene_cached(
                scenes_cfg,
                voice_mp3,
                cache_mgr,
                voice=edge_voice,
                rate=rate,
                engine_tag=edge_engine_tag,
                max_words_per_cue=6,
                voice_firmness=voice_firmness,
                aspect_mode=video_format,
                default_inter_scene_pause_sec=default_scene_pause,
                pause_profile=ja_pause_profile,
                ja_extra_readings=ja_extra_readings,
            )
        else:
            full_tts_hash = compute_full_tts_hash(
                tts_engine=edge_engine_tag,
                text=clean_plain_narration,
                voice=edge_voice,
                speed=speed,
                rate=rate,
                vndub_style=vndub_style,
                lufs=lufs,
                enable_qc=False,
                voice_firmness=voice_firmness,
                takes=1,
            )
            cached_edge_cues = cache_mgr.get("edge_cues")
            if (
                cache_mgr.enabled
                and voice_mp3.exists()
                and isinstance(cached_edge_cues, list)
                and cached_edge_cues
                and cache_mgr.get("full_tts_hash") == full_tts_hash
            ):
                cache_mgr.stats["voice_mode"] = "edge_cached"
                cache_mgr.stats["voice_hits"] = 1
                console.print(f"[bold cyan]1. Voiceover Cache HIT ({edge_voice}, unchanged)...[/bold cyan]")
                cues = cached_edge_cues
            else:
                cache_mgr.stats["voice_misses"] = 1
                console.print(f"[bold cyan]1. Generating TTS via Edge ({edge_voice}, {rate})...[/bold cyan]")
                cues = await synthesize_voice_and_cues(
                    clean_plain_narration,
                    voice_mp3,
                    voice=edge_voice,
                    rate=rate,
                    aspect_mode=video_format,
                    voice_firmness=voice_firmness,
                )
                write_srt(cues, raw_vo_srt)
                cache_mgr.set("full_tts_hash", full_tts_hash)
                cache_mgr.set("edge_cues", cues)
    clean_kinetic = bool(plan.get("clean_kinetic_style", False))
    if clean_kinetic:
        # Subdivide any cue > 4 words into compound-safe 2-4 word micro-cues (NEVER splitting compounds or dangling words)
        micro_cues: list[dict[str, Any]] = []
        for c in cues:
            txt_c = (c.get("text") or "").strip()
            ws = txt_c.split()
            if len(ws) <= 4:
                micro_cues.append(c)
            else:
                sub_chunks = split_clause_into_balanced_chunks(txt_c, target_syllables=3, max_syllables=4, max_chars=26)
                total_sw = sum(max(1, len(sc_txt.split())) for sc_txt in sub_chunks) or 1
                c_dur = max(0.25, float(c["end"]) - float(c["start"]))
                cur_t = float(c["start"])
                for p_i, sc_txt in enumerate(sub_chunks):
                    part_dur = c_dur * (max(1, len(sc_txt.split())) / total_sw)
                    end_t = float(c["end"]) if p_i == len(sub_chunks) - 1 else (cur_t + part_dur - 0.01)
                    micro_cues.append(
                        {
                            "start": round(cur_t, 3),
                            "end": round(max(cur_t + 0.16, end_t), 3),
                            "text": sc_txt,
                        }
                    )
                    cur_t += part_dur
        cues = micro_cues

    # Build high-resolution sync cues (4-6 word granularity) for `compile_scene_locked_clips`
    # so 16:9 long-form shot cuts & kinetic overlays lock to <0.2s precision instead of coarse 11-word lines!
    if is_long_16x9 and raw_vo_srt.exists():
        sync_cues = parse_srt_and_split_short_cues(
            raw_vo_srt,
            max_words_per_cue=5,
            aspect_mode="short_9x16",
            reference_plain_text=clean_plain_narration,
        ) or cues
    else:
        sync_cues = cues

    enable_word_align = bool(word_align if word_align is not None else plan.get("word_align", False))
    word_timeline: list[dict[str, Any]] | None = None
    if enable_word_align and voice_mp3.exists():
        try:
            from word_aligner import align_audio_words, refine_cues_with_words

            wa_model = str(plan.get("word_align_model") or "small").strip()
            console.print(f"[bold cyan]1b. Acoustic Word-Level Alignment via faster-whisper ('{wa_model}')...[/bold cyan]")
            word_timeline = align_audio_words(
                voice_mp3,
                reference_text=clean_plain_narration,
                model_size=wa_model,
                cache_dir=cache_mgr.cache_dir if cache_mgr.enabled else None,
            )
            if word_timeline:
                (run_dir / "word_timestamps.json").write_text(
                    json.dumps(word_timeline, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                cues = refine_cues_with_words(cues, word_timeline)
                sync_cues = refine_cues_with_words(sync_cues, word_timeline)
                console.print(f"   [green]✔ Word-level alignment complete: {len(word_timeline)} tokens -> word_timestamps.json[/green]")
        except Exception as exc:
            console.print(f"[yellow]⚠ Word alignment skipped due to error: {exc}[/yellow]")
            word_timeline = None

    audio_dur = probe_duration(voice_mp3)
    target_dur = round(audio_dur + 0.35, 2)
    if clean_kinetic:
        show_hb = False
    elif plan.get("show_hook_banner") is not None:
        show_hb = bool(plan.get("show_hook_banner"))
    elif not is_long_16x9 and vis_cfg.get("show_top_hook_banner_short") is not None:
        show_hb = bool(vis_cfg.get("show_top_hook_banner_short"))
    else:
        show_hb = bool(vis_cfg.get("show_top_hook_banner", False))
    hb_dur_raw = (
        plan.get("hook_banner_duration_sec")
        if plan.get("hook_banner_duration_sec") is not None
        else (vis_cfg.get("short_hook_banner_duration_sec") if not is_long_16x9 else None)
    )
    hook_banner_duration_sec = float(hb_dur_raw) if hb_dur_raw is not None else None
    raw_callouts = [] if clean_kinetic else (plan.get("callouts") or [])

    if scenes_cfg:
        effective_clips, callouts, scene_timeline = compile_scene_locked_clips(
            scenes_cfg,
            sync_cues,
            target_dur,
            existing_callouts=raw_callouts,
            scene_audio_spans=scene_audio_spans,
            word_timeline=word_timeline,
        )
        if clean_kinetic:
            callouts = []
            for ec in effective_clips:
                if not ec.get("framing"):
                    ec["framing"] = "full_vertical"
                ec.pop("loc_tag", None)
        (run_dir / "scene_sync_timeline.json").write_text(
            json.dumps(scene_timeline, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if (plan.get("_adapter") or {}).get("story_pacing"):
            from fiction_guard import audit_story_pacing

            pacing = audit_story_pacing(plan, dna, scene_timeline)
            (run_dir / "story_pacing_audio.json").write_text(
                json.dumps(pacing, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            for warning in pacing["warnings"]:
                console.print(warning, markup=False)
            if pacing["errors"]:
                raise ValueError("[FICTION-PACING] " + "\n".join(pacing["errors"]))
        overrun_shots_list: list[dict[str, Any]] = []
        for sc_tl in scene_timeline:
            sc_id_tl = sc_tl.get("scene_id") or ""
            for sh_idx_tl, sh_tl in enumerate(sc_tl.get("shots") or [], 1):
                ov_s = float(sh_tl.get("window_overrun_sec") or 0.0)
                if ov_s > 1.0:
                    overrun_shots_list.append(
                        {
                            "shot_ref": f"{sc_id_tl}#shot{sh_idx_tl}",
                            "source": sh_tl.get("source") or "",
                            "overrun_sec": ov_s,
                            "src_window": sh_tl.get("src_window") or "",
                            "spoken_anchor": sh_tl.get("spoken_anchor") or "",
                        }
                    )
        console.print(f"   [green]✔ Scene-Locked Sync active: {len(scenes_cfg)} scenes -> {len(effective_clips)} frame-locked shots[/green]")
        if overrun_shots_list:
            preview_refs = ", ".join(f"{o['shot_ref']} (+{o['overrun_sec']}s)" for o in overrun_shots_list[:6])
            console.print(
                f"   [bold yellow]⚠ SHOT WINDOW OVERRUN: {len(overrun_shots_list)} shot(s) bị hụt cửa sổ hình > 1.0s "
                f"so với câu thoại ({preview_refs}). Nên chia nhỏ thêm shot hoặc dời spoken_anchor![/bold yellow]"
            )
    else:
        effective_clips = plan.get("clips") or []
        callouts = raw_callouts
        scene_timeline = []
        overrun_shots_list = []

    if plan_target_market != "vi" or plan_map_standard:
        for ec in effective_clips:
            ko = ec.get("kinetic_overlay")
            if isinstance(ko, dict):
                ko_mode = str(ko.get("mode") or ko.get("type") or "").strip().lower()
                ko.setdefault("target_market", plan_target_market)
                if ko_mode == "map_zoom" and plan_map_standard:
                    ko.setdefault("map_standard", plan_map_standard)
            vl = ec.get("visual_layer")
            if isinstance(vl, dict) and str(vl.get("type") or "").strip().lower() in ("map", "hyperframes"):
                vl.setdefault("target_market", plan_target_market)
                if str(vl.get("type") or "").strip().lower() == "map" and plan_map_standard:
                    vl.setdefault("map_standard", plan_map_standard)
            hf = ec.get("hyperframes")
            if isinstance(hf, dict):
                hf.setdefault("target_market", plan_target_market)
    else:
        # Defense-in-depth: force Vietnam sovereignty defaults on every shot for `vi` channels.
        for ec in effective_clips:
            ko = ec.get("kinetic_overlay")
            if isinstance(ko, dict):
                ko_mode = str(ko.get("mode") or ko.get("type") or "").strip().lower()
                ko["target_market"] = "vi"
                ko["map_standard"] = ""
                if ko_mode == "map_zoom":
                    ko["show_vn_islands"] = True
                    ko["lang"] = "vi"
            vl = ec.get("visual_layer")
            if isinstance(vl, dict):
                vl_type = str(vl.get("type") or "").strip().lower()
                if vl_type in ("map", "hyperframes"):
                    vl["target_market"] = "vi"
                    vl["map_standard"] = ""
                    if vl_type == "map":
                        vl["show_vn_islands"] = True
                        vl["lang"] = "vi"
            hf = ec.get("hyperframes")
            if isinstance(hf, dict):
                hf["target_market"] = "vi"
                hf["map_standard"] = ""
                hf["show_vn_islands"] = True

    enable_fa = bool(plan.get("enable_field_audio", False))
    rendered_segments_meta: list[dict[str, Any]] | None = None
    if reuse_visual and clean_visual.exists() and clean_visual.stat().st_size > 1024:
        console.print(
            f"[bold cyan]2. Reusing existing visual track ('{clean_visual.name}') via --reuse-visual...[/bold cyan]"
        )
        prev_res_path = run_dir / "build_result.json"
        prev_res = json.loads(prev_res_path.read_text(encoding="utf-8")) if prev_res_path.exists() else {}
        distinct_src_cnt = int(prev_res.get("distinct_sources_count") or len({(c.get("source_video_path") or "") for c in effective_clips if c.get("source_video_path")}) or 1)
        loc_spans = cache_mgr.get("loc_spans") or []
        cand_sfx = run_dir / "field_sfx.mp3"
        field_sfx_mp3 = cand_sfx if (enable_fa and cand_sfx.exists()) else None
        cache_mgr.stats["visual_concat_hit"] = True
    else:
        console.print(f"[bold cyan]2. Assembling multi-source transformative {'16:9 Long' if is_long_16x9 else '9:16 Short'} visual track (Dynamic Framing + Field Audio)...[/bold cyan]")
        _, distinct_src_cnt, loc_spans, field_sfx_mp3, rendered_segments_meta = render_clean_9x16_clips(
            default_source_video=default_source,
            clips=effective_clips,
            target_duration=target_dur,
            mirror_default=bool(plan.get("mirror", False)),
            out_visual=clean_visual,
            work_dir=run_dir,
            enable_field_audio=enable_fa,
            aspect_mode=video_format,
            episode_root=episode_root,
            cache_mgr=cache_mgr,
            target_market=plan_target_market,
            transition_mode=str(
                plan.get("transition_mode")
                or (dna.get("visual_and_editing_rules") or {}).get("transition_mode")
                or ("smooth_xfade" if is_long_16x9 else "hard_cut")
            ),
            xfade_duration_sec=float((dna.get("visual_and_editing_rules") or {}).get("xfade_duration_sec", 0.30)),
            chapter_xfade_sec=float((dna.get("visual_and_editing_rules") or {}).get("chapter_xfade_sec", 0.42)),
        )
        cache_mgr.set("loc_spans", loc_spans)

    # 2b. Synthesize 100% copyright-free Tactical Sound Bed + Real Field SFX + Sidechain Ducking (cached)
    from audio_mastering import build_tactical_bgm_and_master

    mood = (
        plan.get("bgm_mood")
        or style_cfg.get("bgm_mood")
        or ("tactical" if plan_channel_id == "conflict_osint" else "tech")
    )
    auto_silence_drops: list[dict[str, Any]] = []
    auto_chapters_from_cards: list[dict[str, Any]] = []
    for seg_m in rendered_segments_meta or []:
        if seg_m.get("audio_drop"):
            st_d = float(seg_m.get("seg_start_s", 0.0))
            du_d = float(seg_m.get("seg_dur", 0.0))
            if du_d >= 0.45:
                auto_silence_drops.append(
                    {
                        "start": round(st_d, 2),
                        "end": round(st_d + du_d, 2),
                        "floor": 0.0,
                        "impact": True,
                    }
                )
        ch_t = (seg_m.get("chapter_title") or "").strip()
        if ch_t:
            auto_chapters_from_cards.append(
                {
                    "start_s": round(float(seg_m.get("seg_start_s", 0.0)), 2),
                    "title": ch_t,
                }
            )
    if auto_chapters_from_cards and not plan.get("chapters"):
        # Ensure YouTube 00:00 opening chapter precedes chapter cards
        if auto_chapters_from_cards[0]["start_s"] >= 8.0:
            auto_chapters_from_cards.insert(0, {"start_s": 0.0, "title": "Mở đầu"})
        plan["chapters"] = auto_chapters_from_cards

    silence_drops: list[dict[str, Any]] = list(plan.get("silence_drops") or []) + auto_silence_drops

    # Auto-generate graphic-synced SFX events (suppressed for sleep / audio_first_ambient channels)
    auto_graphic_sfx: list[dict[str, Any]] = []
    _archetype_sfx = str(
        style_cfg.get("production_archetype") or plan.get("production_archetype") or ""
    ).strip().lower()
    _suppress_graphic_sfx = (
        plan_channel_id in ("kosmos_nauka_pl", "kosmos_wissen_de", "otonano_tomoshibi_jp")
        or _archetype_sfx == "audio_first_ambient"
        or str(plan.get("content_type") or "").strip().lower() == "original_fiction"
        or bool(plan.get("disable_graphic_sfx"))
    )
    if not _suppress_graphic_sfx:
        from hyperframes_renderer import default_sfx_events_for_hyperframes, is_hyperframes_overlay_spec

        for seg_i, seg_m in enumerate(rendered_segments_meta or []):
            st_s = float(seg_m.get("seg_start_s", 0.0))
            seg_d = float(seg_m.get("seg_dur", 0.0))
            ec_ref = effective_clips[seg_i] if seg_i < len(effective_clips) else {}
            if not isinstance(ec_ref, dict):
                continue
            vl = ec_ref.get("visual_layer") if isinstance(ec_ref.get("visual_layer"), dict) else None
            ko = ec_ref.get("kinetic_overlay") if isinstance(ec_ref.get("kinetic_overlay"), dict) else None
            hf_spec = ec_ref.get("hyperframes") if isinstance(ec_ref.get("hyperframes"), dict) else None
            if vl:
                vtype = str(vl.get("type") or "").strip().lower()
                if vtype == "dossier_card":
                    auto_graphic_sfx.append({"type": "soft_whoosh", "time": round(st_s, 3), "gain": 0.44})
                    spec_d = vl.get("spec") if isinstance(vl.get("spec"), dict) else vl
                    if str(spec_d.get("stamp_text") or "").strip():
                        auto_graphic_sfx.append({"type": "stamp_hit", "time": round(st_s + 0.66, 3), "gain": 0.62})
                elif vtype in ("chart", "flow", "map", "title_card", "vhs_archive"):
                    auto_graphic_sfx.append({"type": "soft_whoosh", "time": round(st_s, 3), "gain": 0.44})
                elif vtype == "hyperframes" and hf_spec is None:
                    hf_spec = vl
            if ko:
                if is_hyperframes_overlay_spec(ko):
                    ko_tpl = str(ko.get("template") or "editorial_overlay_card")
                    ko_props = ko.get("props") if isinstance(ko.get("props"), dict) else ko
                    for ev in default_sfx_events_for_hyperframes(ko_tpl, ko_props, seg_d):
                        auto_graphic_sfx.append(
                            {
                                "type": ev["type"],
                                "time": round(st_s + float(ev["offset_s"]), 3),
                                "gain": float(ev["gain"]),
                                "pan": float(ev.get("pan", 0.0)),
                            }
                        )
                else:
                    kmode = str(ko.get("mode") or "").strip().lower()
                    if kmode in ("spec_counter", "versus_split"):
                        auto_graphic_sfx.append({"type": "counter_tick", "time": round(st_s + 0.06, 3), "gain": 0.42})
                    elif kmode == "reticle_stat":
                        auto_graphic_sfx.append({"type": "stamp_hit", "time": round(st_s + 0.10, 3), "gain": 0.46})
            if hf_spec:
                hf_tpl = str(hf_spec.get("template") or "editorial_overlay_card")
                hf_props = hf_spec.get("props") if isinstance(hf_spec.get("props"), dict) else hf_spec
                for ev in default_sfx_events_for_hyperframes(hf_tpl, hf_props, seg_d):
                    auto_graphic_sfx.append(
                        {
                            "type": ev["type"],
                            "time": round(st_s + float(ev["offset_s"]), 3),
                            "gain": float(ev["gain"]),
                            "pan": float(ev.get("pan", 0.0)),
                        }
                    )
    sfx_events_all = list(plan.get("sfx_events") or []) + auto_graphic_sfx

    bgm_expected = run_dir / "bgm_tactical.mp3"
    master_expected = run_dir / "mastered_audio.mp3"
    audio_master_hash = canonical_json_hash(
        {
            "voice": file_stat_fingerprint(voice_mp3),
            "target_dur": round(float(target_dur), 2),
            "mood": mood,
            "callouts": callouts,
            "silence_drops": silence_drops,
            "sfx_events": sfx_events_all,
            "field_sfx": file_stat_fingerprint(field_sfx_mp3),
        }
    )
    if (
        cache_mgr.enabled
        and bgm_expected.exists()
        and bgm_expected.stat().st_size > 1024
        and master_expected.exists()
        and master_expected.stat().st_size > 1024
        and cache_mgr.get("audio_master_hash") == audio_master_hash
    ):
        cache_mgr.stats["audio_master_hit"] = True
        master_audio_mp3 = master_expected
        bgm_mp3 = bgm_expected
        console.print("   [dim]Audio Mastering Cache: HIT (reusing bgm_tactical.mp3 + mastered_audio.mp3)[/dim]")
    else:
        audio_mix = build_tactical_bgm_and_master(
            voice_mp3,
            target_dur,
            callouts=callouts,
            run_dir=run_dir,
            preset_mood=mood,
            field_sfx_mp3=field_sfx_mp3,
            silence_drops=silence_drops or None,
            sfx_events=sfx_events_all or None,
        )
        master_audio_mp3 = audio_mix["master_audio_path"]
        bgm_mp3 = audio_mix["bgm_path"]
        cache_mgr.set("audio_master_hash", audio_master_hash)

    console.print(
        f"   Voiceover: {audio_dur:.2f}s | Subtitle cues: {len(cues)} | Field SFX: {'ON' if field_sfx_mp3 else 'OFF'} | BGM Drops: {len(silence_drops)} | Sidechain: ON"
    )

    # Empirical YouTube Long-Form Standard (CD Media / BATTLECRY / Khối Cê / Duong Dia Ly):
    # 16:9 long-form defaults to CLEAN frame (no burned-in bottom subtitles; `.srt` exported for YouTube CC).
    # 9:16 Shorts/Reels/TikTok keeps burned-in subtitles ON by default.
    if burn_subs_override is not None:
        burn_subtitles = bool(burn_subs_override)
    elif plan.get("burn_subtitles") is not None:
        burn_subtitles = bool(plan.get("burn_subtitles"))
    elif is_long_16x9:
        burn_subtitles = bool(vis_cfg.get("burn_subtitles_long", False))
    else:
        burn_subtitles = bool(vis_cfg.get("burn_subtitles_short", vis_cfg.get("burn_subtitles", True)))
    pacing_cfg = (dna.get("story_production_profile") or {}).get("story_pacing") or {}
    if pacing_cfg.get("fix_ja_punctuation") and plan_target_market == "ja":
        from ja_editorial import repair_ja_cue_boundaries

        cues = repair_ja_cue_boundaries(cues)
    is_original_fiction = str(plan.get("content_type") or "").strip().lower() == "original_fiction"
    roudoku_chapter_cards: list[dict[str, Any]] = []
    if is_original_fiction and is_long_16x9:
        seen_ch_lbls: set[str] = set()
        for seg_m in rendered_segments_meta or []:
            ch_lbl = str(seg_m.get("chapter_title") or "").strip()
            st_ch = float(seg_m.get("seg_start_s", 0.0))
            if ch_lbl and ch_lbl not in seen_ch_lbls:
                seen_ch_lbls.add(ch_lbl)
                # Show chapter card from Chapter 2 onward (or after opening hook) for 3.6s
                if st_ch >= 15.0:
                    roudoku_chapter_cards.append({"start_s": round(st_ch + 0.15, 2), "duration_s": 3.6, "title": ch_lbl})

    ass_event_cnt = write_ass(
        cues,
        hook_banner,
        target_dur,
        ass_path,
        brand_tag="" if clean_kinetic else brand_tag,
        show_hook_banner=show_hb,
        callouts=[] if clean_kinetic else callouts,
        highlight_phrases=highlight_phrases,
        impact_phrases=[] if clean_kinetic else (plan.get("impact_terms") or []),
        loc_spans=[] if clean_kinetic else loc_spans,
        clean_kinetic=clean_kinetic,
        aspect_mode=video_format,
        burn_subtitles=burn_subtitles,
        target_market=plan_target_market,
        subtitle_font=plan_subtitle_font,
        hook_banner_duration_sec=hook_banner_duration_sec,
        chapter_cards=roudoku_chapter_cards,
        senior_roudoku_telop=bool(is_original_fiction or plan_channel_id == "otonano_tomoshibi_jp"),
    )
    write_srt(cues, srt_path)

    from subscribe_badge import (
        badge_cache_fingerprint,
        render_subscribe_badge_png,
        resolve_subscribe_badge_config,
    )

    badge_cfg = resolve_subscribe_badge_config(
        plan,
        dna,
        video_format=video_format,
        target_market=plan_target_market,
        channel_id=str(plan.get("channel_id") or dna.get("channel_id") or ""),
        archetype=str(comp_policy.get("production_archetype") or ""),
        duration_sec=target_dur,
    )
    badge_png: Path | None = None
    if badge_cfg.get("active"):
        bfp = badge_cache_fingerprint(badge_cfg, canvas_w, canvas_h)
        cache_mgr.cache_dir.mkdir(parents=True, exist_ok=True)
        badge_png = cache_mgr.cache_dir / f"subscribe_badge_{bfp[:12]}.png"
        if not badge_png.exists() or badge_png.stat().st_size < 128:
            render_subscribe_badge_png(badge_png, badge_cfg, canvas_w=canvas_w, canvas_h=canvas_h)
        cache_mgr.mark_active(badge_png)

    sub_label = "Burned-In Subtitles" if burn_subtitles else "Clean VEXR Frame (No Bottom Subtitles)"
    badge_label = f" + Floating Subscribe ({badge_cfg['corner']})" if badge_png else ""
    console.print(f"[bold cyan]3. Rendering ready-to-upload MP4 with Mastered Audio & {sub_label}{badge_label}...[/bold cyan]")
    render_final_mp4(
        clean_visual,
        master_audio_mp3,
        ass_path,
        final_mp4,
        run_dir,
        has_ass_events=(ass_event_cnt > 0),
        rendered_segments_meta=rendered_segments_meta,
        cache_mgr=cache_mgr,
        target_duration=target_dur,
        subscribe_badge_png=badge_png,
        subscribe_badge_cfg=badge_cfg if badge_png else None,
        canvas_size=(canvas_w, canvas_h),
    )

    console.print(f"[bold cyan]4. Generating Studio Thumbnail ({'1280x720 16:9' if is_long_16x9 else '1080x1920 9:16'}) & Publish Package...[/bold cyan]")
    from thumbnail_builder import build_thumbnail_from_plan

    thumb_info = build_thumbnail_from_plan(plan=plan, run_dir=run_dir, dna=dna)
    write_post_package(
        plan,
        final_mp4,
        target_dur,
        post_md,
        thumb_info=thumb_info,
        scene_timeline=scene_timeline,
        dna=dna,
    )

    qa_rep: dict[str, Any] = {}
    if bool(comp_policy.get("require_post_render_qa", True)) and not skip_post_qa:
        console.print("[bold cyan]5. Running Empirical Post-Render QA (blackdetect + freezedetect + A/V sync)...[/bold cyan]")
        from post_render_qa import run_post_render_qa

        qa_rep = run_post_render_qa(
            final_mp4,
            master_audio_mp3,
            run_dir,
            max_freeze_sec=float(comp_policy.get("max_freeze_sec", 6.0)),
        )
        if not qa_rep["passed"]:
            raise RuntimeError(
                "[video_builder] Post-Render QA BLOCKED delivery: "
                + "; ".join(qa_rep.get("violations") or [])
            )

    pruned_cnt = cache_mgr.prune_unused() if prune_cache else 0
    if pruned_cnt:
        console.print(f"   [dim]Pruned {pruned_cnt} stale file(s) from _cache/[/dim]")
    cache_mgr.save()

    result = {
        "project_name": plan.get("project_name", run_dir.name),
        "video_format": video_format,
        "canvas_width": canvas_w,
        "canvas_height": canvas_h,
        "brand_tag": brand_tag,
        "subscribe_corner_badge": badge_cfg,
        "burn_subtitles": burn_subtitles,
        "distinct_sources_count": distinct_src_cnt,
        "duration_sec": target_dur,
        "clean_visual_path": str(clean_visual.resolve()),
        "voiceover_path": str(voice_mp3.resolve()),
        "bgm_path": str(bgm_mp3.resolve()),
        "field_sfx_path": str(field_sfx_mp3.resolve()) if field_sfx_mp3 and field_sfx_mp3.exists() else "",
        "master_audio_path": str(master_audio_mp3.resolve()),
        "srt_path": str(srt_path.resolve()),
        "final_mp4_path": str(final_mp4.resolve()),
        "thumbnail_path": thumb_info["thumbnail_path"],
        "thumbnail_info": thumb_info,
        "post_package_path": str(post_md.resolve()),
        "callouts": callouts,
        "scene_sync_timeline_path": str((run_dir / "scene_sync_timeline.json").resolve()) if scenes_cfg else "",
        "overrun_shots": {
            "count": len(overrun_shots_list),
            "items": overrun_shots_list,
        },
        "qa_passed": qa_rep.get("passed") if qa_rep else None,
        "qa_report_path": str((run_dir / "qa_report.json").resolve()) if qa_rep else "",
        "qa_preview_sheet_path": qa_rep.get("qa_preview_sheet", "") if qa_rep else "",
        "compliance_override_reason": emergency_override_reason.strip() if (skip_compliance or skip_post_qa) else "",
        "hw_accel": describe_accel(),
        "incremental_cache": cache_mgr.stats,
    }
    (run_dir / "build_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    console.print(
        f"[bold green]Build complete ({distinct_src_cnt} source(s), encoder={result['hw_accel']['encoder']}) -> {final_mp4.resolve()} | Thumbnail -> {thumb_info['thumbnail_path']}[/bold green]"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 9:16 Short or 16:9 Long MP4 + TTS + SRT from script_plan.json (with Incremental Patch Cache)")
    parser.add_argument("--plan", required=True, help="Path to script_plan.json")
    parser.add_argument("--skip-compliance", action="store_true", help="Bypass compliance_guard check (requires --emergency-override-reason >=15 chars)")
    parser.add_argument("--emergency-override-reason", default="", help="Mandatory >=15-char reason when using --skip-compliance or --skip-post-qa")
    parser.add_argument("--skip-post-qa", action="store_true", help="Bypass post-render FFmpeg QA (requires --emergency-override-reason >=15 chars)")
    parser.add_argument("--reuse-voiceover", action="store_true", help="Force reuse existing voiceover.mp3 + voiceover.srt in run_dir")
    parser.add_argument("--reuse-visual", action="store_true", help="Reuse existing clean_visual_*.mp4 (skip shot rendering)")
    parser.add_argument("--only-metadata", action="store_true", help="Regenerate ONLY Thumbnail + post_package.md (0s video/audio render)")
    parser.add_argument("--no-cache", action="store_true", help="Disable incremental cache and force a clean full rebuild")
    parser.add_argument("--prune-cache", action="store_true", help="Remove unused stale cache files under _cache/ after build succeeds")
    parser.add_argument("--encoder", choices=["auto", "nvenc", "videotoolbox", "cpu"], default=None, help="Override video encoder (default: env SVP_ENCODER or auto)")
    parser.add_argument("--workers", type=int, default=None, help="Override parallel shot worker count (default: env SVP_WORKERS or auto)")
    parser.add_argument("--burn-subs-long", action="store_true", help="Force burn-in ASS subtitles on 16:9 long videos (default: OFF, soft SRT CC only)")
    parser.add_argument("--no-burn-subs", action="store_true", help="Force clean frame without burned-in subtitles on any format")
    parser.add_argument("--word-align", action="store_true", help="Enable faster-whisper acoustic word-level alignment for subtitles & spoken_anchor")
    args = parser.parse_args()

    if args.encoder:
        os.environ["SVP_ENCODER"] = args.encoder
    if args.workers and args.workers >= 1:
        os.environ["SVP_WORKERS"] = str(args.workers)

    burn_override: bool | None = None
    if args.no_burn_subs:
        burn_override = False
    elif args.burn_subs_long:
        burn_override = True

    asyncio.run(
        build_pipeline(
            Path(args.plan),
            skip_compliance=args.skip_compliance,
            reuse_voiceover=args.reuse_voiceover,
            reuse_visual=args.reuse_visual,
            only_metadata=args.only_metadata,
            no_cache=args.no_cache,
            prune_cache=args.prune_cache,
            burn_subs_override=burn_override,
            word_align=True if args.word_align else None,
            emergency_override_reason=args.emergency_override_reason,
            skip_post_qa=args.skip_post_qa,
        )
    )


if __name__ == "__main__":
    main()
