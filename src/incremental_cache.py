#!/usr/bin/env python3
"""
Universal Incremental Build & Smart Patch Cache Engine (`incremental_cache.py`)

Applies automatically to ALL channels (`goc_nhin_vu`, `tech_decode`, `conflict_osint`,
and any future channel) inside each episode's own `run_dir/_cache/` directory
(strictly isolated per project; zero cross-project sharing).

Accelerates partial edits across all 4 production layers:
  1. Per-Scene Voiceover Cache (`_cache/voice/`):
     - Hashes each scene's narration + voice settings + scene-local pronunciation dict.
     - Editing 1 sentence re-synthesizes ONLY that scene via VieNeu TTS and stitches
       lossless 48kHz WAVs + shifted SRTs with exact sample-level scene boundaries.
  2. Visual Shot & Field-SFX Cache (`_cache/segments/`):
     - Hashes every shot's source stat, trim/crop/framing/speed/mirror, kinetic_overlay,
       and encoder profile.
     - Editing 1 shot or 1 overlay re-renders ONLY that shot and stream-copies (`-c:v copy`)
       the rest into `clean_visual_*.mp4`.
  3. Audio Mastering & BGM Cache (`_cache/build_state.json`):
     - Reuses `bgm_tactical.mp3` + `mastered_audio.mp3` when voiceover, mood, callouts,
       and field SFX are unchanged.
  4. Smart Per-Segment Hardsub ASS Cache (`_cache/final_segments/`):
     - Uses FFmpeg `setpts=PTS+<offset>/TB,ass=<file>,setpts=PTS-STARTPTS` per segment
       so cross-boundary subtitle animations/fades match global ASS burn while caching
       every burned segment individually.
     - Editing 1 subtitle cue or 1 shot re-burns ONLY the 1-2 affected segments and
       stream-copies (`-c:v copy`) the entire final MP4 in ~1 second!
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import wave
from pathlib import Path
from typing import Any, Callable

CACHE_SCHEMA_VERSION = 2
INTER_SCENE_PAUSE_DEFAULT_SEC = 0.38
VOICE_SR = 48000

_SRT_TS_RE = re.compile(
    r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
)
_ASS_TIME_RE = re.compile(r"^(\d+):(\d{2}):(\d{2})\.(\d{2})$")
_ASS_TIME_SENSITIVE_TAG_RE = re.compile(r"\\(?:t|fad|fade|move|k|kf|ko)\(", re.IGNORECASE)


def canonical_json_hash(payload: Any, length: int = 24) -> str:
    """Deterministic SHA-256 hex digest of any JSON-serializable structure."""
    blob = json.dumps(
        payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:length]


def file_stat_fingerprint(path: Path | None) -> dict[str, Any] | None:
    """Lightweight fingerprint (resolved path + size + mtime_ns) for cache invalidation."""
    if path is None:
        return None
    try:
        resolved = path.resolve()
        st = resolved.stat()
        return {
            "path": str(resolved),
            "size": int(st.st_size),
            "mtime_ns": int(st.st_mtime_ns),
        }
    except OSError:
        return None


def file_content_sha256(path: Path | None, length: int = 24) -> str:
    if path is None or not path.exists():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()[:length]


def atomic_write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(text, encoding=encoding)
    os.replace(tmp, path)


def atomic_write_json(path: Path, data: Any) -> None:
    atomic_write_text(
        path,
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def atomic_tmp_media_path(target: Path, tag: str = "") -> Path:
    suffix = target.suffix or ".tmp"
    stem = target.stem
    extra = f"_{tag}" if tag else ""
    return target.with_name(f".{stem}{extra}_{os.getpid()}_{threading.get_ident()}.tmp{suffix}")


class BuildCacheManager:
    """Manages per-run `_cache/` directories, state persistence, and hit/miss telemetry."""

    def __init__(self, run_dir: Path, enabled: bool = True) -> None:
        self.run_dir = run_dir.resolve()
        self.enabled = bool(enabled)
        self.cache_dir = self.run_dir / "_cache"
        self.voice_dir = self.cache_dir / "voice"
        self.segments_dir = self.cache_dir / "segments"
        self.final_segments_dir = self.cache_dir / "final_segments"
        self.state_path = self.cache_dir / "build_state.json"

        self.active_files: set[Path] = set()
        self.stats: dict[str, Any] = {
            "enabled": self.enabled,
            "voice_mode": "full",
            "voice_hits": 0,
            "voice_misses": 0,
            "shot_hits": 0,
            "shot_misses": 0,
            "sfx_hits": 0,
            "sfx_misses": 0,
            "visual_concat_hit": False,
            "audio_master_hit": False,
            "hardsub_hits": 0,
            "hardsub_misses": 0,
            "final_mp4_hit": False,
        }

        if self.enabled:
            self.voice_dir.mkdir(parents=True, exist_ok=True)
            self.segments_dir.mkdir(parents=True, exist_ok=True)
            self.final_segments_dir.mkdir(parents=True, exist_ok=True)
            self.state: dict[str, Any] = self._load_state()
        else:
            self.state = {}

    def _load_state(self) -> dict[str, Any]:
        if not self.state_path.exists():
            return {}
        try:
            data = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("schema_version") == CACHE_SCHEMA_VERSION:
                return data
        except Exception:
            pass
        return {}

    def get(self, key: str, default: Any = None) -> Any:
        return self.state.get(key, default) if self.enabled else default

    def set(self, key: str, value: Any) -> None:
        if not self.enabled:
            return
        self.state["schema_version"] = CACHE_SCHEMA_VERSION
        self.state[key] = value

    def mark_active(self, path: Path | None) -> None:
        if path is not None:
            self.active_files.add(path.resolve())

    def save(self) -> None:
        if not self.enabled:
            return
        self.state["schema_version"] = CACHE_SCHEMA_VERSION
        self.state["last_stats"] = dict(self.stats)
        atomic_write_json(self.state_path, self.state)

    def prune_unused(self) -> int:
        """Delete orphaned cached artifacts in `_cache/` not referenced by the latest build."""
        if not self.enabled or not self.cache_dir.exists():
            return 0
        removed = 0
        for sub in (self.voice_dir, self.segments_dir, self.final_segments_dir):
            if not sub.exists():
                continue
            for p in sub.iterdir():
                if not p.is_file():
                    continue
                rp = p.resolve()
                # Keep sidecar .json/.srt/.txt matching an active stem
                if rp in self.active_files:
                    continue
                if any(rp.stem == a.stem and rp.parent == a.parent for a in self.active_files):
                    continue
                try:
                    p.unlink()
                    removed += 1
                except OSError:
                    pass
        return removed


# ---------------------------------------------------------------------------
# 1. Per-Scene Voiceover Cache Helpers
# ---------------------------------------------------------------------------


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(ms_total, 3_600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1_000)
    return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"


def parse_raw_srt_blocks(srt_path: Path) -> list[dict[str, Any]]:
    if not srt_path.exists():
        return []
    raw = srt_path.read_text(encoding="utf-8-sig", errors="ignore")
    blocks = re.split(r"\n\s*\n", raw.strip())
    out: list[dict[str, Any]] = []
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = _SRT_TS_RE.search(lines[0])
        txt_idx = 1
        if not m and len(lines) >= 3:
            m = _SRT_TS_RE.search(lines[1])
            txt_idx = 2
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        st = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        en = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        txt = " ".join(lines[txt_idx:]).strip()
        if txt and en > st:
            out.append({"start": st, "end": en, "text": txt})
    return out


def compute_scene_tts_hash(
    *,
    tts_ready_text: str,
    voice: str,
    speed: float,
    vndub_style: str,
    lufs: float,
    enable_qc: bool,
    takes: int,
    pron_dict_hash: str,
) -> str:
    return canonical_json_hash(
        {
            "v": CACHE_SCHEMA_VERSION,
            "engine": "vieneu",
            "voice": voice,
            "speed": round(float(speed), 3),
            "style": vndub_style,
            "lufs": round(min(-15.5, float(lufs)), 2),
            "qc": bool(enable_qc),
            "takes": max(1, int(takes)),
            "tts_text": tts_ready_text,
            "pron_dict": pron_dict_hash,
        }
    )


def compute_edge_scene_tts_hash(
    *,
    text: str,
    voice: str,
    rate: str,
    aspect_mode: str,
    engine_tag: str,
) -> str:
    return canonical_json_hash(
        {
            "v": CACHE_SCHEMA_VERSION,
            "engine": engine_tag,
            "voice": voice,
            "rate": rate,
            "aspect_mode": aspect_mode,
            "text": text,
        }
    )


def compute_full_tts_hash(
    *,
    tts_engine: str,
    text: str,
    voice: str,
    speed: float,
    rate: str,
    vndub_style: str,
    lufs: float,
    enable_qc: bool,
    voice_firmness: bool,
    takes: int,
    pron_dict_hash: str = "",
) -> str:
    return canonical_json_hash(
        {
            "v": CACHE_SCHEMA_VERSION,
            "engine": tts_engine,
            "voice": voice,
            "speed": round(float(speed), 3),
            "rate": rate,
            "style": vndub_style,
            "lufs": round(float(lufs), 2),
            "qc": bool(enable_qc),
            "voice_firmness": bool(voice_firmness),
            "takes": max(1, int(takes)),
            "text": text,
            "pron_dict": pron_dict_hash,
        }
    )


def normalize_wav_to_48k_pcm(src_wav: Path, dst_wav: Path) -> float:
    """
    Ensure cached scene WAV is exact 48kHz mono 16-bit PCM so lossless binary
    stitching has exact sample-accurate duration and zero format mismatches.
    Returns exact duration in seconds.
    """
    tmp = atomic_tmp_media_path(dst_wav, "norm")
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(src_wav.resolve()),
                "-ar",
                str(VOICE_SR),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(tmp.resolve()),
            ],
            capture_output=True,
            check=True,
        )
        with wave.open(str(tmp), "rb") as wf:
            dur = wf.getnframes() / float(wf.getframerate() or VOICE_SR)
        os.replace(tmp, dst_wav)
        return dur
    finally:
        tmp.unlink(missing_ok=True)


def read_wav_duration(wav_path: Path) -> float:
    with wave.open(str(wav_path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate() or VOICE_SR)


def stitch_scene_wavs_and_srts(
    scene_items: list[dict[str, Any]],
    out_wav: Path,
    out_srt: Path,
    lead_pad_sec: float = 0.14,
    tail_pad_sec: float = 0.15,
) -> list[dict[str, Any]]:
    """
    Losslessly stitches per-scene 48kHz mono 16-bit PCM WAVs with configurable
    inter-scene pauses plus safe 130ms leading / 150ms trailing audio padding
    (preventing MP3 encoder / muxer clipping of the first or last syllable) and
    writes shifted combined SRT.
    Returns exact `scene_audio_spans`:
      [{"scene_idx", "scene_id", "audio_start", "audio_end", "pause_after"}, ...]
    """
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_wav = atomic_tmp_media_path(out_wav, "stitch")
    spans: list[dict[str, Any]] = []
    combined_blocks: list[dict[str, Any]] = []
    cursor_frames = 0
    lead_pad_frames = max(0, int(round(max(0.0, float(lead_pad_sec)) * VOICE_SR)))
    tail_pad_frames = max(0, int(round(max(0.0, float(tail_pad_sec)) * VOICE_SR)))

    try:
        with wave.open(str(tmp_wav), "wb") as w_out:
            w_out.setnchannels(1)
            w_out.setsampwidth(2)
            w_out.setframerate(VOICE_SR)

            if lead_pad_frames > 0:
                w_out.writeframes(b"\x00\x00" * lead_pad_frames)
                cursor_frames += lead_pad_frames

            for idx, item in enumerate(scene_items):
                wav_p = Path(item["wav_path"])
                srt_p = Path(item["srt_path"])
                pause_after = float(item.get("pause_after", 0.0))
                if idx == len(scene_items) - 1:
                    pause_after = 0.0
                elif pause_after > 0.0:
                    # Minimum 140ms cushion between scenes so sentence onsets never get swallowed
                    pause_after = max(0.14, pause_after)

                with wave.open(str(wav_p), "rb") as w_in:
                    if (
                        w_in.getnchannels() != 1
                        or w_in.getsampwidth() != 2
                        or w_in.getframerate() != VOICE_SR
                    ):
                        # Re-normalize on the fly if legacy file had different format
                        w_in.close()
                        normalize_wav_to_48k_pcm(wav_p, wav_p)
                        w_in = wave.open(str(wav_p), "rb")
                    n_frames = w_in.getnframes()
                    pcm_bytes = w_in.readframes(n_frames)
                    w_in.close()

                start_s = cursor_frames / float(VOICE_SR)
                dur_s = n_frames / float(VOICE_SR)
                end_s = start_s + dur_s
                w_out.writeframes(pcm_bytes)
                cursor_frames += n_frames

                blocks = parse_raw_srt_blocks(srt_p)
                if blocks:
                    for b in blocks:
                        b_st = start_s + float(b["start"])
                        b_en = min(end_s + 0.05, start_s + float(b["end"]))
                        if b_en > b_st + 0.02:
                            combined_blocks.append(
                                {"start": b_st, "end": b_en, "text": b["text"]}
                            )
                else:
                    fallback_txt = (item.get("clean_text") or "").strip()
                    if fallback_txt and dur_s > 0.05:
                        combined_blocks.append(
                            {"start": start_s, "end": end_s, "text": fallback_txt}
                        )

                pause_frames = max(0, int(round(pause_after * VOICE_SR)))
                if pause_frames > 0:
                    w_out.writeframes(b"\x00\x00" * pause_frames)
                    cursor_frames += pause_frames

                spans.append(
                    {
                        "scene_idx": int(item["scene_idx"]),
                        "scene_id": str(item.get("scene_id") or ""),
                        "audio_start": round(start_s, 4),
                        "audio_end": round(end_s, 4),
                        "pause_after": round(pause_frames / float(VOICE_SR), 4),
                    }
                )

            if tail_pad_frames > 0:
                w_out.writeframes(b"\x00\x00" * tail_pad_frames)
                cursor_frames += tail_pad_frames

        os.replace(tmp_wav, out_wav)
    finally:
        tmp_wav.unlink(missing_ok=True)

    # Write combined shifted SRT
    srt_lines: list[str] = []
    for i, blk in enumerate(combined_blocks, 1):
        srt_lines.append(
            f"{i}\n{_format_srt_time(blk['start'])} --> {_format_srt_time(blk['end'])}\n{blk['text']}\n"
        )
    atomic_write_text(out_srt, "\n".join(srt_lines), encoding="utf-8")
    return spans


# ---------------------------------------------------------------------------
# 2. Visual Shot & Field-SFX Cache Helpers
# ---------------------------------------------------------------------------


_PROJECT_SRC_DIR = Path(__file__).resolve().parent


def compute_shot_hash(
    *,
    clip_src: Path,
    start: float,
    vf: str,
    desired_out: float | None,
    est_out_dur: float,
    kin_spec: Any,
    kin_canvas: tuple[int, int],
    encoder_name: str,
) -> str:
    kin_mode = str(kin_spec.get("mode") or "").strip().lower() if isinstance(kin_spec, dict) else ""
    payload: dict[str, Any] = {
        "v": CACHE_SCHEMA_VERSION,
        "src": file_stat_fingerprint(clip_src),
        "start": round(float(start), 4),
        "vf": vf,
        "desired_out": round(float(desired_out), 4) if desired_out is not None else None,
        "est_out_dur": round(float(est_out_dur), 3) if kin_spec else None,
        "kin_spec": kin_spec if isinstance(kin_spec, dict) and kin_spec else None,
        "kin_canvas": list(kin_canvas) if kin_spec else None,
        "encoder": encoder_name,
    }
    if kin_spec:
        tg_py = _PROJECT_SRC_DIR / "tactical_graphics.py"
        if tg_py.exists():
            payload["kin_renderer"] = file_stat_fingerprint(tg_py)
        bo_py = _PROJECT_SRC_DIR / "broadcast_overlays.py"
        if bo_py.exists():
            payload["broadcast_overlay_renderer"] = file_stat_fingerprint(bo_py)
        if kin_mode in ("bar_chart", "line_chart", "donut_breakdown"):
            wg_py = _PROJECT_SRC_DIR / "web_graphics.py"
            if wg_py.exists():
                payload["web_renderer"] = file_stat_fingerprint(wg_py)
    return canonical_json_hash(payload)


def compute_sfx_hash(
    *,
    keep_fa: bool,
    has_audio: bool,
    sfx_src: Path,
    sfx_start: float,
    sfx_speed: float,
    gain_db: float,
    seg_dur: float,
) -> str:
    if not (keep_fa and has_audio):
        return canonical_json_hash(
            {
                "v": CACHE_SCHEMA_VERSION,
                "mode": "silence",
                "dur": round(float(seg_dur), 3),
            }
        )
    return canonical_json_hash(
        {
            "v": CACHE_SCHEMA_VERSION,
            "mode": "field_sfx",
            "src": file_stat_fingerprint(sfx_src),
            "start": round(float(sfx_start), 3),
            "speed": round(float(sfx_speed), 4),
            "gain_db": round(float(gain_db), 2),
            "dur": round(float(seg_dur), 3),
        }
    )


def read_or_probe_duration(
    media_path: Path,
    meta_path: Path,
    probe_fn: Callable[[Path], float],
) -> float:
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            dur = float(meta.get("duration", 0.0))
            if dur > 0.05 and int(meta.get("size", -1)) == media_path.stat().st_size:
                return dur
        except Exception:
            pass
    dur = float(probe_fn(media_path))
    try:
        atomic_write_json(
            meta_path,
            {"duration": round(dur, 6), "size": int(media_path.stat().st_size)},
        )
    except Exception:
        pass
    return dur


# ---------------------------------------------------------------------------
# 3. Smart Per-Segment Hardsub ASS Cache Helpers
# ---------------------------------------------------------------------------


def _parse_ass_timestamp(ts: str) -> float | None:
    m = _ASS_TIME_RE.match(ts.strip())
    if not m:
        return None
    h, mn, s, cs = (int(x) for x in m.groups())
    return h * 3600.0 + mn * 60.0 + s + cs / 100.0


def parse_ass_document(ass_path: Path) -> tuple[str, list[dict[str, Any]]]:
    """
    Splits an ASS subtitle file into:
      - `header_text` (everything up to and including `Format:` under `[Events]`)
      - `events`: list of `{"start": float, "end": float, "raw": str, "style": str, "tail": str, "time_sensitive": bool}`
    """
    raw = ass_path.read_text(encoding="utf-8-sig", errors="ignore")
    header_lines: list[str] = []
    events: list[dict[str, Any]] = []
    in_events = False

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.lower() == "[events]":
            in_events = True
            header_lines.append(line)
            continue
        if in_events and stripped.startswith("Dialogue:"):
            # Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
            body = stripped[len("Dialogue:") :].strip()
            parts = body.split(",", 9)
            if len(parts) >= 10:
                st = _parse_ass_timestamp(parts[1])
                en = _parse_ass_timestamp(parts[2])
                if st is not None and en is not None:
                    text_part = parts[9]
                    events.append(
                        {
                            "start": st,
                            "end": en,
                            "layer": parts[0].strip(),
                            "style": parts[3].strip(),
                            "tail": ",".join(parts[3:]),
                            "raw": stripped,
                            "time_sensitive": bool(_ASS_TIME_SENSITIVE_TAG_RE.search(text_part)),
                        }
                    )
                    continue
        header_lines.append(line)

    return "\n".join(header_lines), events


def slice_ass_signature_for_window(
    events: list[dict[str, Any]],
    win_start_s: float,
    win_end_s: float,
    eps: float = 0.015,
) -> list[str]:
    """
    Returns canonical event signatures overlapping `[win_start_s, win_end_s)` using
    half-frame boundary tolerance (`eps=15ms` at 30fps) so adjacent-shot events like
    `LocBadge` ending right at a cut do not spill into the next shot.

    Static full-span overlays (e.g. BrandTag spanning 0.0 -> total_dur without `\\t`/`\\fad`)
    are normalized to `COVER_SPAN` when they completely enclose the segment window, so
    changing `total_dur` at the end of a video NEVER invalidates unchanged earlier segments!
    """
    lo = win_start_s + eps
    hi = win_end_s - eps
    sigs: list[str] = []
    for ev in events:
        if ev["end"] <= lo or ev["start"] >= hi:
            continue
        if (
            not ev["time_sensitive"]
            and ev["start"] <= win_start_s - eps
            and ev["end"] >= win_end_s + eps
        ):
            sigs.append(f"COVER:{ev['layer']}:{ev['tail']}")
        else:
            sigs.append(ev["raw"])
    return sigs


def compute_hardsub_seg_hash(
    *,
    clean_seg_hash: str,
    seg_start_s: float,
    seg_dur_s: float,
    ass_header_hash: str,
    overlapping_event_sigs: list[str],
    encoder_name: str,
    crf: int = 17,
) -> str:
    has_only_static_covers = all(s.startswith("COVER:") for s in overlapping_event_sigs)
    return canonical_json_hash(
        {
            "v": CACHE_SCHEMA_VERSION,
            "clean_seg_hash": clean_seg_hash,
            # If only static full-span events (or zero events) overlap, start offset doesn't affect pixels!
            "seg_start_s": None if has_only_static_covers else round(float(seg_start_s), 3),
            "seg_dur_s": round(float(seg_dur_s), 3),
            "ass_header": ass_header_hash,
            "events": overlapping_event_sigs,
            "encoder": encoder_name,
            "crf": int(crf),
        }
    )
