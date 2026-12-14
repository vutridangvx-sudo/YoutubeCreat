#!/usr/bin/env python3
"""
Prepares reusable procedural 48kHz WAV SFX, fast-seeking B-roll proxies,
clean archival photos, mastered audio, and TypeScript subtitle cues for
the `DocumentaryShort` Remotion composition (`cu_dam_thep`).
"""

from __future__ import annotations

import json
import math
import random
import re
import shutil
import struct
import subprocess
import wave
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
EPISODE_DIR = ROOT_DIR / "runs" / "goc_nhin_vu" / "20261201_giai_ma_cu_dam_thep_2006_2016_tu_u_noi_83m"
SOURCES_DIR = EPISODE_DIR / "sources"
SHORT_DIR = EPISODE_DIR / "short"
CINEMA_DIR = EPISODE_DIR / "short_cinema"

REMOTION_PUBLIC = ROOT_DIR / "remotion" / "public"
SFX_DIR = REMOTION_PUBLIC / "sfx"
STAGING_DIR = REMOTION_PUBLIC / "_staging" / "cu_dam_thep"
BROLL_DIR = STAGING_DIR / "broll"
ARCH_DIR = STAGING_DIR / "arch"
AUDIO_DIR = STAGING_DIR / "audio"
SUB_TS_PATH = ROOT_DIR / "remotion" / "src" / "cinema" / "cuDamThepSubtitles.ts"

SAMPLE_RATE = 48000


def _write_wav_mono(path: Path, samples: list[float]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        frames = bytearray()
        for s in samples:
            clamped = max(-0.98, min(0.98, float(s)))
            frames += struct.pack("<h", int(clamped * 32767.0))
        wf.writeframes(bytes(frames))


def generate_sfx() -> None:
    rng = random.Random(20261203)

    # 1. whoosh.wav (0.32s): smoothed swept noise burst with Hanning envelope
    n_whoosh = int(0.32 * SAMPLE_RATE)
    whoosh_raw: list[float] = []
    lp_state = 0.0
    hp_prev_in = 0.0
    hp_prev_out = 0.0
    for i in range(n_whoosh):
        t = i / n_whoosh
        env = math.sin(math.pi * t) ** 1.6
        freq_factor = 0.04 + 0.30 * math.sin(math.pi * t)
        noise = rng.uniform(-1.0, 1.0)
        lp_state = lp_state + freq_factor * (noise - lp_state)
        hp_out = 0.94 * (hp_prev_out + lp_state - hp_prev_in)
        hp_prev_in = lp_state
        hp_prev_out = hp_out
        whoosh_raw.append(hp_out * env * 0.85)
    _write_wav_mono(SFX_DIR / "whoosh.wav", whoosh_raw)

    # 2. thump.wav (0.38s): deep sub-impact pitch-drop sine (135Hz -> 38Hz) + punch attack
    n_thump = int(0.38 * SAMPLE_RATE)
    thump_raw: list[float] = []
    phase = 0.0
    for i in range(n_thump):
        sec = i / SAMPLE_RATE
        t = i / n_thump
        freq = 38.0 + 97.0 * math.exp(-sec * 18.0)
        phase += 2.0 * math.pi * freq / SAMPLE_RATE
        attack = min(1.0, sec / 0.004)
        decay = math.exp(-sec * 9.5) * (1.0 - t * 0.25)
        click = (rng.uniform(-0.35, 0.35) * math.exp(-sec * 90.0))
        val = (math.sin(phase) * 0.88 + click) * attack * decay
        thump_raw.append(val)
    _write_wav_mono(SFX_DIR / "thump.wav", thump_raw)

    # 3. paper.wav (0.26s): crisp tactile paper slide / marker wipe rustle
    n_paper = int(0.26 * SAMPLE_RATE)
    paper_raw: list[float] = []
    prev_n = 0.0
    for i in range(n_paper):
        t = i / n_paper
        env = math.sin(math.pi * t) ** 1.15 * math.exp(-t * 1.4)
        w = rng.uniform(-1.0, 1.0)
        hp = w - 0.72 * prev_n
        prev_n = w
        paper_raw.append(hp * env * 0.55)
    _write_wav_mono(SFX_DIR / "paper.wav", paper_raw)

    # 4. tick.wav (0.09s): tight mechanical snap
    n_tick = int(0.09 * SAMPLE_RATE)
    tick_raw: list[float] = []
    for i in range(n_tick):
        sec = i / SAMPLE_RATE
        env = math.exp(-sec * 65.0) * min(1.0, sec / 0.001)
        tone = 0.65 * math.sin(2.0 * math.pi * 1180.0 * sec) + 0.35 * math.sin(2.0 * math.pi * 2420.0 * sec)
        tick_raw.append(tone * env * 0.75)
    _write_wav_mono(SFX_DIR / "tick.wav", tick_raw)


def stage_broll() -> None:
    BROLL_DIR.mkdir(parents=True, exist_ok=True)
    specs = [
        ("broll_rusty_ships.mp4", "source_01_rusty_ships", 15.0, 10.0, ""),
        ("broll_drydock_1.mp4", "source_02_drydock_repair", 40.0, 10.0, ""),
        ("broll_drydock_2.mp4", "source_02_drydock_repair", 120.0, 10.0, ""),
        ("broll_shipyard.mp4", "source_03_shipyard_build", 20.0, 16.0, ""),
        ("broll_lach_huyen_1.mp4", "source_04_lach_huyen_port", 50.0, 10.0, ""),
        ("broll_lach_huyen_sunset.mp4", "source_04_lach_huyen_port", 38.0, 10.0, ""),
        ("broll_korea_hyundai.mp4", "source_08_hyundai_korea", 16.0, 10.0, "crop=iw*0.72:ih*0.66:iw*0.14:ih*0.02,"),
        ("broll_korea_samsung.mp4", "source_09_samsung_korea", 35.0, 12.0, "crop=iw*0.72:ih*0.66:iw*0.14:ih*0.02,"),
        ("broll_city_finance.mp4", "source_13_kl_malaysia_4k", 90.0, 18.0, ""),
        ("broll_cmsc_office.mp4", "source_v_cmsc_office", 10.0, 16.0, ""),
        ("broll_modern_factory.mp4", "source_14_modern_factory", 8.0, 8.0, ""),
    ]
    for out_name, src_folder, ss, dur, crop_prefix in specs:
        src_mp4 = SOURCES_DIR / src_folder / "raw_video.mp4"
        if not src_mp4.exists():
            raise FileNotFoundError(f"Missing B-roll source: {src_mp4}")
        dst_mp4 = BROLL_DIR / out_name
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{ss:.2f}",
            "-i",
            str(src_mp4),
            "-t",
            f"{dur:.2f}",
            "-vf",
            f"{crop_prefix}scale='min(1280,iw)':-2,setsar=1",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "20",
            "-g",
            "15",
            "-an",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dst_mp4),
        ]
        subprocess.run(cmd, check=True)


def stage_archival_photos() -> None:
    ARCH_DIR.mkdir(parents=True, exist_ok=True)
    arch_specs = [
        ("u_noi_83m.jpg", "source_arch_01_u_noi_83m", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("tau_hoa_sen.jpg", "source_arch_02_tau_hoa_sen", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("vinashin_yard.jpg", "source_arch_05_vinashin_yard", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("daewoo_korea.jpg", "source_arch_12_daewoo_korea", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("vn_stock_2007.jpg", "source_arch_13_vn_stock_2007", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("mua_vang_2011.jpg", "source_arch_06_mua_vang_2011", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
        ("ngan_hang_0dong.jpg", "source_arch_14_ngan_hang_0dong", "crop=iw*0.60:ih*0.58:iw*0.20:ih*0.15"),
        ("cmsc_2025.jpg", "source_arch_16_cmsc_2025", "crop=iw*0.92:ih*0.80:iw*0.04:ih*0.14"),
    ]
    for out_name, src_folder, crop_vf in arch_specs:
        src_mp4 = SOURCES_DIR / src_folder / "raw_video.mp4"
        if not src_mp4.exists():
            raise FileNotFoundError(f"Missing archival source: {src_mp4}")
        dst_jpg = ARCH_DIR / out_name
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            "2.0",
            "-i",
            str(src_mp4),
            "-vf",
            crop_vf,
            "-frames:v",
            "1",
            "-q:v",
            "2",
            str(dst_jpg),
        ]
        subprocess.run(cmd, check=True)


def stage_audio_and_subtitles() -> None:
    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    wav_mix = CINEMA_DIR / "mastered_audio_48k.wav"
    if wav_mix.exists():
        shutil.copy2(wav_mix, AUDIO_DIR / "mastered_audio.wav")
    else:
        src_audio = (CINEMA_DIR / "mastered_audio.mp3") if (CINEMA_DIR / "mastered_audio.mp3").exists() else (SHORT_DIR / "mastered_audio.mp3")
        if not src_audio.exists():
            raise FileNotFoundError(f"Missing mastered audio: {src_audio}")
        shutil.copy2(src_audio, AUDIO_DIR / "mastered_audio.mp3")

    srt_path = (CINEMA_DIR / "subtitles.srt") if (CINEMA_DIR / "subtitles.srt").exists() else (SHORT_DIR / "subtitles.srt")
    raw_srt = srt_path.read_text(encoding="utf-8")
    blocks = re.split(r"\r?\n\r?\n+", raw_srt.strip())
    ts_re = re.compile(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})")

    def _to_sec(h: str, m: str, s: str, ms: str) -> float:
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    cues: list[dict[str, object]] = []
    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        m = ts_re.search(lines[1])
        if not m:
            continue
        st = _to_sec(m.group(1), m.group(2), m.group(3), m.group(4))
        en = _to_sec(m.group(5), m.group(6), m.group(7), m.group(8))
        txt = " ".join(lines[2:])
        cues.append({"startSec": round(st, 3), "endSec": round(en, 3), "text": txt})

    SUB_TS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ts_content = (
        "export type SubtitleCue = {\n"
        "  startSec: number;\n"
        "  endSec: number;\n"
        "  text: string;\n"
        "};\n\n"
        f"export const CU_DAM_THEP_SUBTITLES: SubtitleCue[] = {json.dumps(cues, ensure_ascii=False, indent=2)};\n"
    )
    SUB_TS_PATH.write_text(ts_content, encoding="utf-8")


def main() -> None:
    generate_sfx()
    stage_broll()
    stage_archival_photos()
    stage_audio_and_subtitles()

    summary = {
        "sfx_files": sorted(p.name for p in SFX_DIR.glob("*.wav") if p.stat().st_size > 1000),
        "broll_files": sorted(p.name for p in BROLL_DIR.glob("*.mp4") if p.stat().st_size > 5000),
        "arch_files": sorted(p.name for p in ARCH_DIR.glob("*.jpg") if p.stat().st_size > 5000),
        "audio_exists": any((AUDIO_DIR / n).exists() for n in ("mastered_audio.wav", "mastered_audio.mp3")),
        "subtitles_ts": str(SUB_TS_PATH),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
