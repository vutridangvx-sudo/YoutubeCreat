#!/usr/bin/env python3
"""
100% Copyright-Free Investigative & Tactical Soundscape Engine (`audio_mastering.py`)

Synthesizes multi-layer procedural documentary underscores & narrative beat SFX in pure
48kHz stereo NumPy + FFmpeg DSP (ZERO third-party samples = ZERO Content ID risk forever):
  1. 4-Bar Minor Tension Progression (`i -> VI -> iv -> V` in D minor / C minor):
     - Warm analog-saturated pulsing eighth-note bassline (`73Hz–220Hz` harmonics audible on phones)
     - Stereo muted-pizzicato / marimba sixteenth-note investigative pulse (`112–116 BPM`)
     - Dark breathing tension pad (`Dm9 -> Bbmaj7 -> Gm7 -> A7sus4`) swelling into the final act
     - Subtle stopwatch/telemetry quarter-beat micro-tick
  2. Narrative Beat Punctuation SFX (auto-synced to callouts or major dramatic pauses):
     - `0.02s` Opening Hook Sub-Impact Boom (`90Hz -> 36Hz` pitch drop + warm chest thump)
     - Pre-beat Band-Limited Riser Whoosh (`0.38s`) landing into a muted cinematic impact + dossier tick
  3. Studio Sidechain Auto-Ducking (`mastered_audio.mp3`):
     - Keeps voiceover upfront and intelligible while maintaining an active `-28..-33 dBFS`
       investigative atmosphere floor (matching CD Media / Fern / Not What You Think).
"""

from __future__ import annotations

import subprocess
import wave
from pathlib import Path
from typing import Any

import numpy as np

SR = 48000


def _one_pole_lp(x: np.ndarray, cutoff_hz: float, sr: int = SR) -> np.ndarray:
    """Fast vectorized-chunk or lightweight recursive 1-pole lowpass filter?
    Wait: in pure NumPy without scipy, FFT brickwall/smooth lowpass on full buffer is 50x faster and zero-phase!"""
    n = len(x)
    if n == 0:
        return x
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    # Smooth 2nd-order Butterworth-like magnitude rolloff: 1 / sqrt(1 + (f / fc)^4)
    h = 1.0 / np.sqrt(1.0 + (freqs / max(20.0, cutoff_hz)) ** 4)
    spec = np.fft.rfft(x) * h
    return np.fft.irfft(spec, n=n).astype(np.float32)


def _fft_bandpass(x: np.ndarray, low_hz: float, high_hz: float, sr: int = SR) -> np.ndarray:
    n = len(x)
    if n == 0:
        return x
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    hp = 1.0 / np.sqrt(1.0 + (max(10.0, low_hz) / np.maximum(freqs, 1e-3)) ** 4)
    lp = 1.0 / np.sqrt(1.0 + (freqs / max(low_hz + 20.0, high_hz)) ** 4)
    spec = np.fft.rfft(x) * (hp * lp)
    return np.fft.irfft(spec, n=n).astype(np.float32)


def _detect_dramatic_beats_from_voice(voiceover_mp3: Path, max_beats: int = 4) -> list[float]:
    """Finds major narrative pause transitions (>= 0.24s quiet gap, spaced >= 11s apart) directly from voiceover."""
    try:
        cmd = [
            "ffmpeg", "-hide_banner", "-nostats", "-i", str(voiceover_mp3),
            "-f", "f32le", "-ac", "1", "-ar", "16000", "pipe:1",
        ]
        res = subprocess.run(cmd, capture_output=True, check=True)
        y = np.frombuffer(res.stdout, dtype=np.float32)
        sr_p = 16000
        dur = len(y) / sr_p
        hop = 400  # 25ms
        n_frames = len(y) // hop
        if n_frames < 40:
            return []
        rms = np.sqrt(np.mean(y[: n_frames * hop].reshape(n_frames, hop) ** 2, axis=1) + 1e-12)
        db = 20.0 * np.log10(rms)
        thresh = float(np.percentile(db, 90)) - 22.0
        quiet = db < thresh

        candidates: list[tuple[float, float]] = []
        start_f = None
        for i, q in enumerate(quiet):
            if q and start_f is None:
                start_f = i
            elif not q and start_f is not None:
                gap_s = (i - start_f) * 0.025
                end_t = i * 0.025
                if gap_s >= 0.23 and 5.0 <= end_t <= dur - 4.0:
                    candidates.append((gap_s, end_t))
                start_f = None

        # Pick strongest pauses spaced >= 11.5s apart
        chosen: list[float] = []
        for gap_s, end_t in sorted(candidates, key=lambda x: -x[0]):
            if all(abs(end_t - c) >= 11.5 for c in chosen):
                chosen.append(round(end_t, 3))
                if len(chosen) >= max_beats:
                    break
        return sorted(chosen)
    except Exception:
        return []


def _synthesize_investigative_score(
    dur: float,
    preset_mood: str,
    beat_times: list[float],
    silence_drops: list[dict[str, float]] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Returns `(bgm_stereo, sfx_events_stereo)` at 48kHz float32."""
    n = int(round(dur * SR))
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(20261130)

    if preset_mood in ("warm_piano", "roudoku_piano"):
        # Senior Roudoku / Evening Radio Soothing Felt-Piano & Warm Strings Bed (60 BPM, ZERO ticks/booms/whooshes)
        bpm = 60.0
        spb = 60.0 / bpm            # 1.0s quarter
        spbar = 4.0 * spb           # 4.0s bar -> 8-bar 32s gentle cycle
        bar8_idx = np.floor(t / spbar).astype(np.int64) % 8
        pos_bar = np.mod(t, spbar)

        # Warm F-major / D-minor lyrical nostalgic progression (NHK radio drama / evening piano)
        chords8 = np.asarray(
            [
                (174.61, 220.00, 261.63, 329.63),  # Fmaj7
                (146.83, 220.00, 261.63, 329.63),  # Dm9
                (116.54, 174.61, 220.00, 293.66),  # Bbmaj7
                (130.81, 196.00, 246.94, 293.66),  # C6/9
                (174.61, 220.00, 293.66, 349.23),  # F6
                (164.81, 220.00, 261.63, 329.63),  # Am7
                (146.83, 196.00, 233.08, 293.66),  # Gm7
                (130.81, 174.61, 220.00, 261.63),  # C7sus4
            ],
            dtype=np.float64,
        )
        melody8_a = np.asarray([523.25, 440.00, 392.00, 349.23, 587.33, 523.25, 440.00, 392.00], dtype=np.float64)
        melody8_b = np.asarray([440.00, 392.00, 349.23, 329.63, 523.25, 440.00, 392.00, 349.23], dtype=np.float64)
        bass8 = np.asarray([87.31, 73.42, 58.27, 65.41, 87.31, 82.41, 73.42, 65.41], dtype=np.float64)

        prog = t / max(1.0, dur)
        act_env = (0.84 + 0.10 * np.sin(2.0 * np.pi * prog * 3.0)).astype(np.float32)

        pad_l = np.zeros(n, dtype=np.float32)
        pad_r = np.zeros(n, dtype=np.float32)
        glide_k = np.ones(max(1, int(0.08 * SR))) / max(1, int(0.08 * SR))
        for v_i in range(4):
            fv = np.convolve(chords8[bar8_idx, v_i], glide_k, mode="same")
            ph_l = 2.0 * np.pi * np.cumsum(fv * 0.999) / SR
            ph_r = 2.0 * np.pi * np.cumsum(fv * 1.001) / SR
            roll_pos = np.mod(t - v_i * 0.09, spbar)
            env_chord = (1.0 - np.exp(-roll_pos / 0.018)) * np.exp(-roll_pos / 2.35)
            tone_l = (0.76 * np.sin(ph_l) + 0.19 * np.sin(2.0 * ph_l) * np.exp(-roll_pos / 0.55)) * env_chord
            tone_r = (0.76 * np.sin(ph_r) + 0.19 * np.sin(2.0 * ph_r) * np.exp(-roll_pos / 0.55)) * env_chord
            w_l = 0.058 if v_i % 2 == 0 else 0.042
            w_r = 0.042 if v_i % 2 == 0 else 0.058
            pad_l += tone_l.astype(np.float32) * w_l * act_env
            pad_r += tone_r.astype(np.float32) * w_r * act_env

        pos_half = np.mod(t, spbar * 0.5)
        is_second_half = pos_bar >= (spbar * 0.5)
        f_mel_raw = np.where(is_second_half, np.choose(bar8_idx, melody8_b), np.choose(bar8_idx, melody8_a))
        f_mel = np.convolve(f_mel_raw, np.ones(max(1, int(0.015 * SR))) / max(1, int(0.015 * SR)), mode="same")
        ph_mel = 2.0 * np.pi * np.cumsum(f_mel) / SR
        env_mel = (1.0 - np.exp(-pos_half / 0.014)) * np.exp(-pos_half / 1.15)
        mel_sig = _one_pole_lp(
            ((0.80 * np.sin(ph_mel) + 0.16 * np.sin(2.0 * ph_mel) * np.exp(-pos_half / 0.25)) * env_mel).astype(np.float32),
            1250.0,
        ) * 0.075 * act_env

        f_bs = np.convolve(np.choose(bar8_idx, bass8), glide_k, mode="same")
        ph_bs = 2.0 * np.pi * np.cumsum(f_bs) / SR
        env_bs = (1.0 - np.exp(-pos_bar / 0.22)) * (0.65 + 0.35 * np.sin(np.pi * np.minimum(1.0, pos_bar / spbar)))
        bass_warm = _one_pole_lp(
            ((0.68 * np.sin(ph_bs) + 0.24 * np.sin(2.0 * ph_bs)) * env_bs).astype(np.float32),
            240.0,
        ) * 0.14 * act_env

        bgm_l = _one_pole_lp(pad_l + mel_sig * 0.86 + bass_warm, 1350.0)
        bgm_r = _one_pole_lp(pad_r + mel_sig * 1.10 + bass_warm, 1350.0)

        fade_in = np.clip((t - 1.6) / 2.6, 0.0, 1.0).astype(np.float32)
        fade_out = np.minimum(1.0, np.maximum(0.0, (dur - t) / 2.4)).astype(np.float32)
        master_env = fade_in * fade_out
        if silence_drops:
            drop_env = np.ones(n, dtype=np.float32)
            for dr in silence_drops:
                try:
                    ds = max(0.0, float(dr.get("start", 0.0)))
                    de = min(dur, float(dr.get("end", ds + 0.8)))
                    fl = max(0.0, min(0.5, float(dr.get("floor", 0.0))))
                    if de > ds + 0.08:
                        i_s, i_e = max(0, int(round(ds * SR))), min(n, int(round(de * SR)))
                        if i_e > i_s:
                            drop_env[i_s:i_e] = np.minimum(drop_env[i_s:i_e], fl)
                except Exception:
                    continue
            master_env = master_env * drop_env

        bgm_stereo = np.clip(np.stack([bgm_l * master_env, bgm_r * master_env], axis=1), -0.92, 0.92)
        sfx_stereo = np.zeros((n, 2), dtype=np.float32)
        return bgm_stereo, sfx_stereo

    if preset_mood == "documentary_cello":
        # NHK Special / TV Tokyo Minimal Cello & Ambient Documentary Score (8-bar non-fatiguing cycle)
        bpm = 76.0
        spb = 60.0 / bpm            # ~0.789s quarter
        spbar = 4.0 * spb           # ~3.158s per bar -> 8 bars = ~25.3s evolving phrase
        bar8_idx = np.floor(t / spbar).astype(np.int64) % 8

        # 8-bar evolving minor progression: Cm9 -> Abmaj7 -> Fm9 -> G7b9 -> Cm/Eb -> Dbmaj7#11 -> Bbm7 -> G7sus4
        cello_melody_roots = [130.81, 155.56, 174.61, 146.83, 196.00, 164.81, 138.59, 146.83]
        sub_roots = [65.41, 51.91, 43.65, 49.00, 77.78, 69.30, 58.27, 49.00]
        chords8 = np.asarray(
            [
                (130.81, 155.56, 196.00, 293.66),  # Cm9
                (103.83, 155.56, 207.65, 261.63),  # Abmaj7
                (130.81, 174.61, 207.65, 261.63),  # Fm9
                (123.47, 146.83, 196.00, 233.08),  # G7#5/b9 tension
                (155.56, 196.00, 261.63, 311.13),  # Cm/Eb
                (138.59, 174.61, 207.65, 277.18),  # Dbmaj7
                (116.54, 138.59, 207.65, 261.63),  # Bbm7
                (130.81, 146.83, 196.00, 246.94),  # G7sus4 -> G
            ],
            dtype=np.float64,
        )
        glass_notes = np.asarray([392.00, 311.13, 349.23, 293.66, 466.16, 415.30, 349.23, 392.00], dtype=np.float64)

        prog = t / max(1.0, dur)
        # 4-act documentary tension envelope: Hook intrigue -> Deep inquiry -> Structural climax -> Reflective resolution
        act_env = np.where(
            prog < 0.15,
            0.94,
            np.where(
                prog < 0.55,
                0.82 + 0.08 * np.sin(2.0 * np.pi * prog * 4.0),
                np.where(prog < 0.86, 0.90 + 0.24 * ((prog - 0.55) / 0.31), 0.88 - 0.14 * ((prog - 0.86) / 0.14)),
            ),
        ).astype(np.float32)

        # Layer 1: Bowed Minimal Cello Legato Line (expressive delayed vibrato + warm wood body harmonics)
        f_cello_raw = np.choose(bar8_idx, cello_melody_roots)
        cello_glide = max(1, int(0.11 * SR))
        f_cello = np.convolve(f_cello_raw, np.ones(cello_glide) / cello_glide, mode="same")
        pos_bar = np.mod(t, spbar)
        vib_depth = 0.0042 * np.clip((pos_bar - 0.35) / 0.9, 0.0, 1.0)
        f_cello_vib = f_cello * (1.0 + vib_depth * np.sin(2.0 * np.pi * 5.1 * t))
        ph_cello = 2.0 * np.pi * np.cumsum(f_cello_vib) / SR

        bow_swell = (1.0 - np.exp(-pos_bar / 0.22)) * (0.68 + 0.32 * np.sin(np.pi * np.minimum(1.0, pos_bar / spbar)))
        cello_raw = (
            0.58 * np.sin(ph_cello)
            + 0.36 * np.sin(2.0 * ph_cello + 0.3)
            + 0.21 * np.sin(3.0 * ph_cello + 0.7)
            + 0.11 * np.sin(4.0 * ph_cello)
            + 0.06 * np.sin(5.0 * ph_cello)
        ) * bow_swell
        cello_warm = _one_pole_lp(np.tanh(1.35 * cello_raw).astype(np.float32), 920.0) * 0.26 * act_env

        # Layer 2: Deep Sustained Contrabass Pedal (half-bar breathing, zero repetitive 8th-note thumping)
        f_sub_raw = np.choose(bar8_idx, sub_roots)
        f_sub = np.convolve(f_sub_raw, np.ones(max(1, int(0.06 * SR))) / max(1, int(0.06 * SR)), mode="same")
        ph_sub = 2.0 * np.pi * np.cumsum(f_sub) / SR
        pos_half = np.mod(t, spbar * 0.5)
        sub_env = (1.0 - np.exp(-pos_half / 0.08)) * np.exp(-pos_half / (spbar * 0.55))
        sub_mono = _one_pole_lp(
            ((0.62 * np.sin(ph_sub) + 0.38 * np.sin(2.0 * ph_sub)) * sub_env).astype(np.float32),
            260.0,
        ) * 0.30 * act_env

        # Layer 3: Wide Stereo Ambient Documentary Strings Pad
        pad_l = np.zeros(n, dtype=np.float32)
        pad_r = np.zeros(n, dtype=np.float32)
        pad_kernel = np.ones(max(1, int(0.14 * SR))) / max(1, int(0.14 * SR))
        pad_breath = 0.62 + 0.38 * np.sin(2.0 * np.pi * t / (spbar * 2.0) - np.pi / 3.0)
        for v_i in range(4):
            fv = np.convolve(chords8[bar8_idx, v_i], pad_kernel, mode="same")
            ph_l = 2.0 * np.pi * np.cumsum(fv * 0.9982) / SR
            ph_r = 2.0 * np.pi * np.cumsum(fv * 1.0018) / SR
            amp_v = 0.052 if v_i < 3 else 0.035
            pad_l += (amp_v * np.sin(ph_l) * pad_breath).astype(np.float32) * act_env
            pad_r += (amp_v * np.sin(ph_r) * pad_breath).astype(np.float32) * act_env
        pad_l = _one_pole_lp(pad_l, 860.0)
        pad_r = _one_pole_lp(pad_r, 860.0)

        # Layer 4: Sparse Felt-Piano Harmonic Droplet on Beat 1 & Beat 3.5 of each bar
        pos_half_bar = np.mod(t, spbar * 0.5)
        f_glass = glass_notes[bar8_idx] * np.where(pos_bar >= spbar * 0.5, 1.25, 1.0)
        ph_glass = 2.0 * np.pi * np.cumsum(f_glass) / SR
        env_glass = (1.0 - np.exp(-pos_half_bar / 0.006)) * np.exp(-pos_half_bar / 0.42)
        glass_sig = _one_pole_lp(
            ((0.78 * np.sin(ph_glass) + 0.22 * np.sin(2.0 * ph_glass) * np.exp(-pos_half_bar / 0.09)) * env_glass).astype(np.float32),
            1350.0,
        ) * 0.095 * act_env

        # Subtle stereo image for cello + piano
        d_cello = min(n - 1, int(0.014 * SR))
        cello_r = np.zeros_like(cello_warm)
        if d_cello > 0:
            cello_r[d_cello:] = cello_warm[:-d_cello] * 0.92
        bgm_l = sub_mono + cello_warm * 1.04 + pad_l + glass_sig * 0.85
        bgm_r = sub_mono + cello_r + pad_r + glass_sig * 1.12

        fade_in = np.minimum(1.0, t / 0.45).astype(np.float32)
        fade_out = np.minimum(1.0, np.maximum(0.0, (dur - t) / 1.4)).astype(np.float32)
        master_env = fade_in * fade_out
        if silence_drops:
            drop_env = np.ones(n, dtype=np.float32)
            for dr in silence_drops:
                try:
                    ds = max(0.0, float(dr.get("start", 0.0)))
                    de = min(dur, float(dr.get("end", ds + 0.8)))
                    fl = max(0.0, min(0.5, float(dr.get("floor", 0.0))))
                    if de <= ds + 0.08:
                        continue
                    i_s = max(0, int(round(ds * SR)))
                    i_e = min(n, int(round(de * SR)))
                    if i_e > i_s:
                        drop_env[i_s:i_e] = np.minimum(drop_env[i_s:i_e], fl)
                except Exception:
                    continue
            master_env = master_env * drop_env

        bgm_stereo = np.clip(np.stack([bgm_l * master_env, bgm_r * master_env], axis=1), -0.95, 0.95)
        sfx_stereo = np.zeros((n, 2), dtype=np.float32)
        return bgm_stereo, sfx_stereo

    if preset_mood == "editorial":
        bpm = 96.0
        # Warm C-minor / Eb thoughtful progression
        bass_roots = [65.41, 51.91, 58.27, 49.00]  # C2, Ab1, Bb1, G1
        chords = [
            (130.81, 155.56, 196.00, 293.66),  # Cm9
            (123.47, 155.56, 207.65, 261.63),  # Abmaj7
            (116.54, 174.61, 233.08, 293.66),  # Bb6
            (130.81, 146.83, 196.00, 246.94),  # G7sus4->G
        ]
        arp_notes = [
            [261.63, 196.00, 311.13, 196.00, 293.66, 196.00, 311.13, 196.00],
            [261.63, 207.65, 311.13, 207.65, 293.66, 207.65, 261.63, 207.65],
            [233.08, 174.61, 293.66, 174.61, 261.63, 174.61, 293.66, 174.61],
            [246.94, 196.00, 293.66, 196.00, 261.63, 196.00, 246.94, 196.00],
        ]
        tick_gain = 0.045
        pluck_gain = 0.11
        bass_lp = 340.0
    elif preset_mood == "tech":
        bpm = 116.0
        # Crisp modern D-minor / F-major cyber-engineering progression
        bass_roots = [73.42, 58.27, 65.41, 55.00]  # D2, Bb1, C2, A1
        chords = [
            (146.83, 174.61, 220.00, 329.63),  # Dm9
            (146.83, 174.61, 233.08, 261.63),  # Bbadd9
            (130.81, 196.00, 261.63, 329.63),  # C5/E
            (164.81, 220.00, 277.18, 329.63),  # A
        ]
        arp_notes = [
            [293.66, 220.00, 349.23, 220.00, 329.63, 220.00, 349.23, 220.00],
            [293.66, 233.08, 349.23, 233.08, 329.63, 233.08, 293.66, 233.08],
            [329.63, 261.63, 392.00, 261.63, 349.23, 261.63, 329.63, 261.63],
            [293.66, 220.00, 329.63, 220.00, 277.18, 220.00, 329.63, 220.00],
        ]
        tick_gain = 0.085
        pluck_gain = 0.16
        bass_lp = 460.0
    else:
        # "investigative" / "tactical" / "aviation_incident":
        # Classic Air-Crash / CD Media / Fern D-minor tension (`Dm9 -> Bbmaj7 -> Gm7 -> A7sus4`)
        bpm = 106.0
        bass_roots = [73.42, 58.27, 49.00, 55.00]  # D2, Bb1, G1, A1
        chords = [
            (146.83, 174.61, 220.00, 329.63),  # Dm9
            (146.83, 174.61, 220.00, 261.63),  # Bbmaj7#11
            (146.83, 196.00, 233.08, 293.66),  # Gm7
            (164.81, 220.00, 293.66, 277.18),  # A7sus4 / A tension
        ]
        arp_notes = [
            [293.66, 220.00, 349.23, 220.00, 329.63, 220.00, 349.23, 220.00],
            [293.66, 233.08, 349.23, 233.08, 329.63, 233.08, 261.63, 220.00],
            [293.66, 196.00, 349.23, 196.00, 392.00, 233.08, 349.23, 196.00],
            [293.66, 220.00, 329.63, 220.00, 277.18, 220.00, 329.63, 220.00],
        ]
        tick_gain = 0.095
        pluck_gain = 0.17
        bass_lp = 440.0

    spb = 60.0 / bpm            # quarter note
    spbar = 4.0 * spb           # 1 bar = 4 beats
    sp8 = spb / 2.0             # eighth note
    sp16 = spb / 4.0            # sixteenth note

    bar_idx = np.floor(t / spbar).astype(np.int64) % 4

    # Dynamic multi-act intensity envelope across the narrative arc:
    # Strong hook (0..20%), steady forensic drive (20..68%), rising climax into final twist (68..100%)
    prog = t / max(1.0, dur)
    act_env = np.where(
        prog < 0.22,
        0.92,
        np.where(prog < 0.68, 0.78 + 0.06 * np.sin(2 * np.pi * prog * 3.0), 0.82 + 0.22 * ((prog - 0.68) / 0.32)),
    )

    # --- Layer 1: Warm Analog-Saturated Eighth-Note Bass Ostinato (Audible on phone speakers!) ---
    f_bass = np.choose(bar_idx, bass_roots)
    # Smooth 25ms frequency glide across bar lines so phase is 100% click-free
    glide_win = max(1, int(0.025 * SR))
    f_bass_smooth = np.convolve(f_bass, np.ones(glide_win) / glide_win, mode="same")
    phase_bass = 2.0 * np.pi * np.cumsum(f_bass_smooth) / SR

    idx_8 = np.floor(t / sp8).astype(np.int64) % 8
    pos_8 = np.mod(t, sp8)
    acc_8 = np.choose(idx_8, [1.0, 0.52, 0.78, 0.48, 0.92, 0.52, 0.74, 0.58])
    env_8 = acc_8 * (1.0 - np.exp(-pos_8 / 0.007)) * np.exp(-pos_8 / (sp8 * 0.62))

    # Fundamental + strong 2nd & 3rd harmonics + soft tanh saturation so 145-330Hz cuts through small speakers
    raw_bass = (
        0.55 * np.sin(phase_bass)
        + 0.60 * np.sin(2.0 * phase_bass)
        + 0.28 * np.sin(3.0 * phase_bass)
        + 0.12 * np.sin(4.0 * phase_bass)
    )
    bass_mono = _one_pole_lp(np.tanh(1.75 * raw_bass * env_8).astype(np.float32), bass_lp) * 0.34 * act_env.astype(np.float32)

    # --- Layer 2: Stereo Investigative Muted-Pizzicato / Marimba Pulse (8th/16th groove) ---
    arp_table = np.asarray(arp_notes, dtype=np.float64)  # shape (4, 8)
    f_arp = arp_table[bar_idx, idx_8]
    phase_arp = 2.0 * np.pi * np.cumsum(f_arp) / SR

    # Crisp damped wooden/synth pluck (fast 4ms attack, 55ms decay)
    env_pluck = acc_8 * (1.0 - np.exp(-pos_8 / 0.0035)) * np.exp(-pos_8 / 0.055)
    pluck_sig = (
        0.72 * np.sin(phase_arp)
        + 0.28 * np.sin(2.0 * phase_arp) * np.exp(-pos_8 / 0.025)
    ) * env_pluck
    pluck_clean = _one_pole_lp(pluck_sig.astype(np.float32), 1200.0) * float(pluck_gain) * act_env.astype(np.float32)

    # Subtle stereo ping-pong delay (eighth-note echo at 22% on opposite channel)
    delay_samples = int(round(sp16 * SR))
    pluck_l = pluck_clean.copy()
    pluck_r = pluck_clean * 0.82
    if delay_samples < n:
        pluck_r[delay_samples:] += 0.26 * pluck_clean[:-delay_samples]
        pluck_l[delay_samples:] += 0.16 * pluck_clean[:-delay_samples]

    # --- Layer 3: Dark Cinematic Minor Pad (Breathing Stereo Detune) ---
    pad_l = np.zeros(n, dtype=np.float32)
    pad_r = np.zeros(n, dtype=np.float32)
    chord_arr = np.asarray(chords, dtype=np.float64)  # (4, 4)
    pad_glide = max(1, int(0.080 * SR))
    pad_kernel = np.ones(pad_glide) / pad_glide
    pad_swell = (0.55 + 0.45 * np.sin(2.0 * np.pi * t / spbar - np.pi / 2.0)) * np.where(prog > 0.55, 1.18, 0.85)
    for voice_i in range(4):
        fv = np.convolve(chord_arr[bar_idx, voice_i], pad_kernel, mode="same")
        ph_l = 2.0 * np.pi * np.cumsum(fv * 0.9985) / SR
        ph_r = 2.0 * np.pi * np.cumsum(fv * 1.0015) / SR
        amp_v = 0.042 if voice_i < 3 else 0.028
        pad_l += (amp_v * np.sin(ph_l) * pad_swell).astype(np.float32)
        pad_r += (amp_v * np.sin(ph_r) * pad_swell).astype(np.float32)
    pad_l = _one_pole_lp(pad_l, 780.0)
    pad_r = _one_pole_lp(pad_r, 780.0)

    # --- Layer 4: Warm Felt/Wood Investigative Pulse Micro-Tick (Zero 2-4kHz ear glare) ---
    pos_16 = np.mod(t, sp16)
    idx_16 = np.floor(t / sp16).astype(np.int64) % 4
    tick_acc = np.choose(idx_16, [1.0, 0.22, 0.48, 0.20])
    noise_tick = rng.standard_normal(n).astype(np.float32)
    tick_filtered = _fft_bandpass(noise_tick, 520.0, 1350.0)
    tick_env = (tick_acc * np.exp(-pos_16 / 0.0065)).astype(np.float32)
    ticks = tick_filtered * tick_env * float(tick_gain * 0.68) * act_env.astype(np.float32)

    # Combine BGM stereo with smooth fade-in / fade-out
    bgm_l = bass_mono + pluck_l + pad_l + ticks * 0.9
    bgm_r = bass_mono + pluck_r + pad_r + ticks * 1.1

    fade_in = np.minimum(1.0, t / 0.35).astype(np.float32)
    fade_out = np.minimum(1.0, np.maximum(0.0, (dur - t) / 1.1)).astype(np.float32)
    master_env = fade_in * fade_out

    # CD Media / Khối Cê dynamic silence drops at chapter cards & dramatic punchlines
    if silence_drops:
        drop_env = np.ones(n, dtype=np.float32)
        for dr in silence_drops:
            try:
                ds = max(0.0, float(dr.get("start", 0.0)))
                de = min(dur, float(dr.get("end", ds + 0.8)))
                fl = max(0.0, min(0.5, float(dr.get("floor", 0.0))))
                if de <= ds + 0.08:
                    continue
                ramp_dn = 0.18
                ramp_up = 0.30
                i_dn0 = max(0, int(round((ds - ramp_dn) * SR)))
                i_s = max(0, int(round(ds * SR)))
                i_e = min(n, int(round(de * SR)))
                i_up1 = min(n, int(round((de + ramp_up) * SR)))
                if i_s > i_dn0:
                    u = np.linspace(0.0, 1.0, i_s - i_dn0, dtype=np.float32)
                    c = 0.5 * (1.0 + np.cos(np.pi * u))
                    drop_env[i_dn0:i_s] = np.minimum(drop_env[i_dn0:i_s], fl + (1.0 - fl) * c)
                if i_e > i_s:
                    drop_env[i_s:i_e] = np.minimum(drop_env[i_s:i_e], fl)
                if i_up1 > i_e:
                    u = np.linspace(0.0, 1.0, i_up1 - i_e, dtype=np.float32)
                    c = 0.5 * (1.0 - np.cos(np.pi * u))
                    drop_env[i_e:i_up1] = np.minimum(drop_env[i_e:i_up1], fl + (1.0 - fl) * c)
            except Exception:
                continue
        master_env = master_env * drop_env

    bgm_stereo = np.stack([bgm_l * master_env, bgm_r * master_env], axis=1)
    bgm_stereo = np.clip(bgm_stereo, -0.95, 0.95)

    # --- Layer 5: Narrative Beat Punctuation SFX (`sfx_stereo`) ---
    sfx_l = np.zeros(n, dtype=np.float32)
    sfx_r = np.zeros(n, dtype=np.float32)

    def _add_cinematic_boom(at_sec: float, strength: float = 0.52, length_s: float = 0.68) -> None:
        i0 = max(0, int(round(at_sec * SR)))
        ln = min(int(round(length_s * SR)), n - i0)
        if ln <= 100:
            return
        lt = np.arange(ln, dtype=np.float64) / SR
        # Exponential pitch drop 96Hz -> 36Hz + octave harmonic for small speakers
        f_inst = 36.0 + 62.0 * np.exp(-lt / 0.085)
        ph = 2.0 * np.pi * np.cumsum(f_inst) / SR
        env = (1.0 - np.exp(-lt / 0.004)) * np.exp(-lt / 0.24)
        thump = np.tanh(1.9 * (0.75 * np.sin(ph) + 0.45 * np.sin(2.0 * ph)) * env).astype(np.float32)
        # Subtle warm transient thock at onset (zero high-frequency click glare)
        click_n = rng.standard_normal(ln).astype(np.float32)
        click = _fft_bandpass(click_n, 420.0, 1250.0) * np.exp(-lt / 0.014).astype(np.float32) * 0.18
        hit = (thump + click) * float(strength)
        sfx_l[i0 : i0 + ln] += hit
        sfx_r[i0 : i0 + ln] += hit * 0.96

    def _add_whoosh_into_beat(beat_sec: float, strength: float = 0.30) -> None:
        rise_s = 0.36
        i_end = min(n, int(round(beat_sec * SR)))
        ln = min(int(round(rise_s * SR)), i_end)
        if ln <= 200:
            return
        i0 = i_end - ln
        lt = np.linspace(0.0, 1.0, ln, dtype=np.float32)
        wn = rng.standard_normal(ln).astype(np.float32)
        whoosh = _fft_bandpass(wn, 260.0, 1700.0) * (lt ** 2.3) * np.hanning(ln * 2)[:ln].astype(np.float32)
        # Pan sweep slightly left -> right
        sfx_l[i0:i_end] += whoosh * float(strength) * (1.1 - 0.4 * lt)
        sfx_r[i0:i_end] += whoosh * float(strength) * (0.7 + 0.5 * lt)
        _add_cinematic_boom(beat_sec, strength=strength * 1.15, length_s=0.52)

    # Opening hook impact at t = 0.02s (signature CD Media / documentary cold-open hit)
    if preset_mood != "editorial":
        _add_cinematic_boom(0.02, strength=0.46, length_s=0.65)
    else:
        _add_cinematic_boom(0.02, strength=0.24, length_s=0.50)

    # Narrative act transitions
    hit_strength = 0.26 if preset_mood != "editorial" else 0.14
    for bt in beat_times:
        if 3.5 <= bt <= dur - 2.5:
            _add_whoosh_into_beat(bt, strength=hit_strength)

    # Subtle sub-impact landing on chapter silence drops (CD Media chapter punctuation)
    if silence_drops:
        for dr in silence_drops:
            try:
                ds = float(dr.get("start", 0.0))
                if dr.get("impact", True) and 2.5 <= ds <= dur - 1.5:
                    _add_cinematic_boom(ds + 0.03, strength=0.22 if preset_mood == "editorial" else 0.34, length_s=0.55)
            except Exception:
                continue

    sfx_stereo = np.clip(np.stack([sfx_l, sfx_r], axis=1), -0.92, 0.92)
    return bgm_stereo, sfx_stereo


def _write_wav_stereo(path: Path, stereo: np.ndarray, sr: int = SR) -> Path:
    clean = np.nan_to_num(stereo, nan=0.0, posinf=0.95, neginf=-0.95)
    pcm = np.clip(clean * 32767.0, -32768, 32767).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def build_tactical_bgm_and_master(
    voiceover_mp3: Path,
    duration_sec: float,
    callouts: list[dict[str, Any]] | None,
    run_dir: Path,
    preset_mood: str = "tactical",
    field_sfx_mp3: Path | None = None,
    beat_timestamps: list[float] | None = None,
    silence_drops: list[dict[str, float]] | None = None,
    sfx_events: list[dict[str, Any]] | None = None,
) -> dict[str, Path]:
    run_dir.mkdir(parents=True, exist_ok=True)
    bgm_out = run_dir / "bgm_tactical.mp3"
    master_out = run_dir / "mastered_audio.mp3"
    dur = max(2.0, float(duration_sec))

    # Determine narrative beat timestamps: explicit -> callouts -> auto-detected dramatic pauses
    if beat_timestamps is not None:
        beats = [float(x) for x in beat_timestamps if x is not None]
    elif callouts:
        beats = []
        for c in callouts:
            st = float(c.get("start", -1.0))
            if st >= 3.5 and all(abs(st - b) >= 8.0 for b in beats):
                beats.append(st)
        if not beats:
            beats = _detect_dramatic_beats_from_voice(voiceover_mp3, max_beats=4)
    else:
        beats = _detect_dramatic_beats_from_voice(voiceover_mp3, max_beats=4)

    bgm_stereo, punct_sfx_stereo = _synthesize_investigative_score(
        dur, preset_mood, beats, silence_drops=silence_drops
    )

    # Layer explicit graphic-synced SFX events (`counter_tick`, `stamp_hit`, `pencil_ring`, etc.)
    if sfx_events:
        sfx_dir = Path(__file__).resolve().parent.parent / "assets" / "sfx"
        sfx_cache: dict[str, np.ndarray] = {}
        n_total = len(punct_sfx_stereo)
        for ev in sfx_events:
            kind = str(ev.get("type") or "soft_whoosh").strip().lower()
            at_s = float(ev.get("time", 0.0))
            gain = float(ev.get("gain", 0.48))
            pan = float(ev.get("pan", 0.0))
            if at_s < 0.0 or at_s >= dur - 0.05:
                continue
            if kind not in sfx_cache:
                cand = sfx_dir / f"{kind}.wav"
                if cand.exists():
                    try:
                        sfx_cache[kind] = _decode_audio_stereo_48k(cand)
                    except Exception:
                        sfx_cache[kind] = _synth_sfx_by_kind(kind, SR)
                else:
                    sfx_cache[kind] = _synth_sfx_by_kind(kind, SR)
            clip = _apply_stereo_pan(sfx_cache[kind], pan)
            i0 = max(0, int(round(at_s * SR)))
            ln = min(len(clip), n_total - i0)
            if ln > 0:
                punct_sfx_stereo[i0 : i0 + ln] += clip[:ln] * gain
        punct_sfx_stereo = np.clip(punct_sfx_stereo, -0.92, 0.92)

    bgm_wav = run_dir / "_bgm_score_tmp.wav"
    punct_wav = run_dir / "_punct_sfx_tmp.wav"
    _write_wav_stereo(bgm_wav, bgm_stereo, SR)
    _write_wav_stereo(punct_wav, punct_sfx_stereo, SR)

    try:
        # Export clean standalone bgm_tactical.mp3 (for CapCut 5-track deployment!)
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(bgm_wav), "-i", str(punct_wav),
                "-filter_complex", "[0:a][1:a]amix=inputs=2:normalize=0,alimiter=limit=0.891:attack=5:release=50[b]",
                "-map", "[b]", "-c:a", "libmp3lame", "-b:a", "192k", str(bgm_out.resolve()),
            ],
            capture_output=True,
            check=True,
        )

        # Master voiceover + ducked investigative score + punctuation SFX (+ optional real field B-roll audio)
        # Voice stays crisp & upfront (~-14.0 LUFS, True Peak <= -1.0 dBTP); editorial dark ambient bed
        # sits cleanly at ~-26..-28 dB under speech (never dry silence) and blooms naturally in pauses.
        if preset_mood in ("warm_piano", "roudoku_piano"):
            bgm_vol = "0.24"
            punct_vol = "0.00"
        elif preset_mood == "documentary_cello":
            bgm_vol = "0.40"
            punct_vol = "0.42"
        elif preset_mood == "editorial":
            bgm_vol = "0.34"
            punct_vol = "0.48"
        else:
            bgm_vol = "0.42"
            punct_vol = "0.68"

        has_field = field_sfx_mp3 is not None and field_sfx_mp3.exists()
        if has_field and field_sfx_mp3 is not None:
            fc_master = (
                "[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asplit=3[v_main][v_sc1][v_sc2];"
                f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={bgm_vol}[bgm_pre];"
                "[bgm_pre][v_sc1]sidechaincompress=threshold=0.018:ratio=4.5:attack=15:release=260[bgm_ducked];"
                f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={punct_vol}[punct];"
                "[3:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume=0.36[sfx_pre];"
                "[sfx_pre][v_sc2]sidechaincompress=threshold=0.025:ratio=3.6:attack=12:release=220[sfx_ducked];"
                "[v_main][bgm_ducked][punct][sfx_ducked]amix=inputs=4:duration=first:dropout_transition=0:normalize=0,"
                "alimiter=limit=0.891:attack=5:release=50[aout]"
            )
            cmd_master = [
                "ffmpeg", "-y",
                "-i", str(voiceover_mp3.resolve()),
                "-i", str(bgm_wav.resolve()),
                "-i", str(punct_wav.resolve()),
                "-i", str(field_sfx_mp3.resolve()),
                "-filter_complex", fc_master,
                "-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "256k",
                str(master_out.resolve()),
            ]
        else:
            fc_master = (
                "[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asplit=2[v_main][v_sc];"
                f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={bgm_vol}[bgm_pre];"
                "[bgm_pre][v_sc]sidechaincompress=threshold=0.018:ratio=4.5:attack=15:release=260[bgm_ducked];"
                f"[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume={punct_vol}[punct];"
                "[v_main][bgm_ducked][punct]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
                "alimiter=limit=0.891:attack=5:release=50[aout]"
            )
            cmd_master = [
                "ffmpeg", "-y",
                "-i", str(voiceover_mp3.resolve()),
                "-i", str(bgm_wav.resolve()),
                "-i", str(punct_wav.resolve()),
                "-filter_complex", fc_master,
                "-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "256k",
                str(master_out.resolve()),
            ]
        subprocess.run(cmd_master, capture_output=True, check=True)
    finally:
        bgm_wav.unlink(missing_ok=True)
        punct_wav.unlink(missing_ok=True)

    out_dict: dict[str, Path] = {"bgm_path": bgm_out, "master_audio_path": master_out}
    if has_field and field_sfx_mp3 is not None:
        out_dict["field_sfx_path"] = field_sfx_mp3
    return out_dict


def _find_sfx_file(sfx_dir: Path | None, kind: str) -> Path | None:
    if sfx_dir is None or not sfx_dir.exists():
        return None
    for ext in (".wav", ".mp3", ".flac", ".m4a", ".ogg"):
        cand = sfx_dir / f"{kind}{ext}"
        if cand.exists() and cand.stat().st_size > 256:
            return cand
    return None


def _decode_audio_stereo_48k(path: Path) -> np.ndarray:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-loglevel", "error",
        "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True, check=True)
    arr = np.frombuffer(res.stdout, dtype=np.float32)
    n_fr = len(arr) // 2
    return arr[: n_fr * 2].reshape(n_fr, 2).copy()


def _normalize_sfx_peak(stereo: np.ndarray, peak: float = 0.84) -> np.ndarray:
    m = float(np.max(np.abs(stereo))) if stereo.size else 0.0
    if m > 1e-6:
        stereo = stereo * (peak / m)
    return np.clip(stereo.astype(np.float32), -0.95, 0.95)


def _apply_stereo_pan(clip: np.ndarray, pan: float = 0.0) -> np.ndarray:
    """Applies subtle constant-power stereo balance (`pan` in [-1.0, 1.0]) to an Nx2 clip."""
    p = float(np.clip(pan, -1.0, 1.0))
    if abs(p) < 1e-4:
        return clip
    theta = (p + 1.0) * (np.pi / 4.0)
    l_gain = float(np.cos(theta) * np.sqrt(2.0))
    r_gain = float(np.sin(theta) * np.sqrt(2.0))
    out = clip.copy()
    out[:, 0] *= l_gain
    out[:, 1] *= r_gain
    return out


def _synth_soft_pop(sr: int = SR) -> np.ndarray:
    """Clean wooden/glass documentary metric-reveal pop (`pop_metric.wav`, copyright-free)."""
    ln = int(0.16 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    f = 390.0 + 480.0 * np.exp(-t / 0.020)
    ph = 2.0 * np.pi * np.cumsum(f) / sr
    env = (1.0 - np.exp(-t / 0.0022)) * np.exp(-t / 0.036)
    sig = (0.68 * np.sin(ph) + 0.24 * np.sin(2.0 * ph) + 0.08 * np.sin(3.0 * ph)) * env
    s = sig.astype(np.float32)
    return _normalize_sfx_peak(np.stack([s, s * 0.96], axis=1), 0.82)


def _synth_soft_whoosh(sr: int = SR) -> np.ndarray:
    """Smooth band-limited documentary node/act transition whoosh (`soft_whoosh.wav`)."""
    ln = int(0.42 * sr)
    t = np.linspace(0.0, 1.0, ln, dtype=np.float32)
    rng = np.random.default_rng(20261201)
    wn = rng.standard_normal(ln).astype(np.float32)
    band = _fft_bandpass(wn, 220.0, 1450.0, sr=sr)
    env = np.maximum(0.0, np.sin(np.pi * t)) ** 1.9
    w_l = band * env * (1.06 - 0.34 * t)
    w_r = band * env * (0.72 + 0.34 * t)
    return _normalize_sfx_peak(np.stack([w_l, w_r], axis=1), 0.78)


def _synth_stamp_subtle(sr: int = SR) -> np.ndarray:
    """Deep, understated dossier card thock (`stamp_subtle.wav`, ~0.28s)."""
    ln = int(0.28 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    rng = np.random.default_rng(20261202)
    f_body = 52.0 + 95.0 * np.exp(-t / 0.032)
    ph = 2.0 * np.pi * np.cumsum(f_body) / sr
    body_env = (1.0 - np.exp(-t / 0.0025)) * np.exp(-t / 0.075)
    body = np.tanh(1.55 * (0.76 * np.sin(ph) + 0.34 * np.sin(2.0 * ph)) * body_env).astype(np.float32)
    paper = _fft_bandpass(rng.standard_normal(ln).astype(np.float32), 480.0, 1650.0, sr=sr) * np.exp(-t / 0.018).astype(np.float32) * 0.28
    sig = body + paper
    return _normalize_sfx_peak(np.stack([sig, sig * 0.95], axis=1), 0.84)


def _synth_line_draw(sr: int = SR) -> np.ndarray:
    """Smooth vector chart trace glide (`line_draw.wav`, ~0.52s)."""
    ln = int(0.52 * sr)
    t = np.linspace(0.0, 1.0, ln, dtype=np.float64)
    rng = np.random.default_rng(20261203)
    wn = rng.standard_normal(ln).astype(np.float32)
    brush = _fft_bandpass(wn, 650.0, 2400.0, sr=sr)
    f_glide = 260.0 + 220.0 * (t ** 0.85)
    ph = 2.0 * np.pi * np.cumsum(f_glide) / sr
    tone = (0.16 * np.sin(ph)).astype(np.float32)
    env = (np.maximum(0.0, np.sin(np.pi * np.minimum(1.0, t))) ** 1.35).astype(np.float32)
    l_ch = (brush * 0.55 + tone) * env * (1.05 - 0.25 * t).astype(np.float32)
    r_ch = (brush * 0.55 + tone) * env * (0.80 + 0.25 * t).astype(np.float32)
    return _normalize_sfx_peak(np.stack([l_ch, r_ch], axis=1), 0.68)


def _synth_paper_slide(sr: int = SR) -> np.ndarray:
    """Tactile archival press sheet slide (`paper_slide.wav`, ~0.30s)."""
    ln = int(0.30 * sr)
    t = np.linspace(0.0, 1.0, ln, dtype=np.float32)
    rng = np.random.default_rng(20261204)
    wn = rng.standard_normal(ln).astype(np.float32)
    tex = _fft_bandpass(wn, 520.0, 2900.0, sr=sr)
    env = (1.0 - np.exp(-t / 0.04)) * np.exp(-t / 0.34) * np.hanning(ln * 2)[:ln].astype(np.float32)
    l_ch = tex * env * 1.02
    r_ch = tex * env * 0.94
    return _normalize_sfx_peak(np.stack([l_ch, r_ch], axis=1), 0.72)


def _synth_marker_swipe(sr: int = SR) -> np.ndarray:
    """Felt-tip highlighter swipe across newsprint (`marker_swipe.wav`, ~0.36s)."""
    ln = int(0.36 * sr)
    t = np.linspace(0.0, 1.0, ln, dtype=np.float32)
    rng = np.random.default_rng(20261205)
    wn = rng.standard_normal(ln).astype(np.float32)
    felt = _fft_bandpass(wn, 780.0, 3200.0, sr=sr)
    env = np.maximum(0.0, np.sin(np.pi * t)) ** 1.25
    # Slight warm low-mid body at onset so swipe feels grounded
    f0 = 240.0 + 90.0 * t
    ph = 2.0 * np.pi * np.cumsum(f0) / sr
    warm = (0.14 * np.sin(ph) * np.exp(-t / 0.18)).astype(np.float32)
    l_ch = (felt * 0.72 + warm) * env * (1.08 - 0.30 * t)
    r_ch = (felt * 0.72 + warm) * env * (0.76 + 0.32 * t)
    return _normalize_sfx_peak(np.stack([l_ch, r_ch], axis=1), 0.76)


def _synth_counter_tick(sr: int = SR) -> np.ndarray:
    """Crisp 0.80s 10x10 ratio-grid sequential tick cascade (`counter_tick.wav`)."""
    dur_s = 0.80
    ln = int(dur_s * sr)
    buf_l = np.zeros(ln, dtype=np.float32)
    buf_r = np.zeros(ln, dtype=np.float32)
    # 12 crisp micro-ticks easing out across 0.76s
    n_ticks = 12
    for k in range(n_ticks):
        u = k / max(1, n_ticks - 1)
        at_s = 0.02 + 0.70 * (u ** 1.12)
        i0 = int(round(at_s * sr))
        tlen = min(int(0.042 * sr), ln - i0)
        if tlen <= 32:
            continue
        tt = np.arange(tlen, dtype=np.float64) / sr
        f_tick = 680.0 + 240.0 * u + 320.0 * np.exp(-tt / 0.005)
        ph = 2.0 * np.pi * np.cumsum(f_tick) / sr
        env = (1.0 - np.exp(-tt / 0.0012)) * np.exp(-tt / 0.011)
        gain_k = 0.65 + 0.35 * u
        tk = (0.75 * np.sin(ph) + 0.25 * np.sin(2.0 * ph)) * env * gain_k
        pan = 0.35 + 0.30 * u
        buf_l[i0 : i0 + tlen] += tk.astype(np.float32) * (1.0 - 0.3 * pan)
        buf_r[i0 : i0 + tlen] += tk.astype(np.float32) * (0.7 + 0.3 * pan)
    return _normalize_sfx_peak(np.stack([buf_l, buf_r], axis=1), 0.78)


def _synth_map_ping(sr: int = SR) -> np.ndarray:
    """Clean geographic coordinate sonar ping (`map_ping.wav`, ~0.50s)."""
    ln = int(0.50 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    f_ping = 784.0  # G5 warm documentary sonar tone
    ph = 2.0 * np.pi * f_ping * t
    env = (1.0 - np.exp(-t / 0.004)) * np.exp(-t / 0.13)
    echo_env = np.where(t > 0.14, (1.0 - np.exp(-np.maximum(0.0, t - 0.14) / 0.006)) * np.exp(-np.maximum(0.0, t - 0.14) / 0.16), 0.0)
    sig_l = (0.72 * np.sin(ph) + 0.18 * np.sin(2.0 * ph)) * env + 0.24 * np.sin(ph) * echo_env
    sig_r = (0.68 * np.sin(ph) + 0.18 * np.sin(2.0 * ph)) * env + 0.30 * np.sin(ph) * echo_env
    return _normalize_sfx_peak(np.stack([sig_l.astype(np.float32), sig_r.astype(np.float32)], axis=1), 0.76)


def _synth_pencil_ring(sr: int = SR) -> np.ndarray:
    """Archival graphite circle-draw sound (`pencil_ring.wav`, ~0.44s)."""
    ln = int(0.44 * sr)
    t = np.linspace(0.0, 1.0, ln, dtype=np.float32)
    rng = np.random.default_rng(20261206)
    wn = rng.standard_normal(ln).astype(np.float32)
    graphite = _fft_bandpass(wn, 950.0, 3600.0, sr=sr)
    # Subtle circular sweep amplitude modulation
    sweep = 0.72 + 0.28 * np.sin(2.0 * np.pi * 1.6 * t)
    env = (np.maximum(0.0, np.sin(np.pi * t)) ** 1.15) * sweep
    # Subtle paper resonance underneath
    paper_body = _fft_bandpass(wn, 320.0, 820.0, sr=sr) * 0.25
    sig = (graphite * 0.85 + paper_body) * env
    l_ch = sig * (1.06 - 0.24 * t)
    r_ch = sig * (0.82 + 0.24 * t)
    return _normalize_sfx_peak(np.stack([l_ch, r_ch], axis=1), 0.74)


def _synth_loupe_glass(sr: int = SR) -> np.ndarray:
    """Optical glass loupe settle + crisp anodized rim click (`loupe_glass.wav`, ~0.22s)."""
    ln = int(0.22 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    rng = np.random.default_rng(20261207)
    # Soft glass ring resonance + damped desk settle thud
    glass = (0.55 * np.sin(2.0 * np.pi * 1980.0 * t) + 0.30 * np.sin(2.0 * np.pi * 3140.0 * t)) * np.exp(-t / 0.032)
    settle = np.sin(2.0 * np.pi * 145.0 * t * (1.0 - 0.3 * t)) * (1.0 - np.exp(-t / 0.002)) * np.exp(-t / 0.045) * 0.65
    air = _fft_bandpass(rng.standard_normal(ln).astype(np.float32), 600.0, 2400.0, sr=sr) * np.exp(-t / 0.020).astype(np.float32) * 0.24
    sig = glass.astype(np.float32) + settle.astype(np.float32) + air
    return _normalize_sfx_peak(np.stack([sig, sig * 0.96], axis=1), 0.78)


def _synth_playhead_tick(sr: int = SR) -> np.ndarray:
    """Single precision horological playhead micro-tick (`playhead_tick.wav`, ~0.055s)."""
    ln = int(0.055 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    rng = np.random.default_rng(20261208)
    f_tick = 1120.0 + 420.0 * np.exp(-t / 0.004)
    ph = 2.0 * np.pi * np.cumsum(f_tick) / sr
    tone = (0.72 * np.sin(ph) + 0.28 * np.sin(2.0 * ph)) * (1.0 - np.exp(-t / 0.001)) * np.exp(-t / 0.011)
    click = _fft_bandpass(rng.standard_normal(ln).astype(np.float32), 1800.0, 5200.0, sr=sr) * np.exp(-t / 0.003).astype(np.float32) * 0.32
    sig = tone.astype(np.float32) + click
    return _normalize_sfx_peak(np.stack([sig, sig * 0.97], axis=1), 0.74)


def _synth_ruler_snap(sr: int = SR) -> np.ndarray:
    """Dual caliper measurement end-tick lock (`ruler_snap.wav`, ~0.11s)."""
    ln = int(0.11 * sr)
    t = np.arange(ln, dtype=np.float64) / sr
    p1 = (0.68 * np.sin(2.0 * np.pi * 880.0 * t) + 0.25 * np.sin(2.0 * np.pi * 1760.0 * t)) * np.exp(-t / 0.014)
    t2 = np.maximum(0.0, t - 0.042)
    m2 = (t >= 0.042).astype(np.float64)
    p2 = m2 * (0.75 * np.sin(2.0 * np.pi * 1175.0 * t2) + 0.25 * np.sin(2.0 * np.pi * 2350.0 * t2)) * np.exp(-t2 / 0.015)
    sig_l = (p1 * 0.95 + p2 * 0.75).astype(np.float32)
    sig_r = (p1 * 0.75 + p2 * 0.95).astype(np.float32)
    return _normalize_sfx_peak(np.stack([sig_l, sig_r], axis=1), 0.76)


def _synth_sfx_by_kind(kind: str, sr: int = SR) -> np.ndarray:
    k = kind.strip().lower()
    if k in ("stamp_subtle", "stamp_hit", "stamp"):
        return _synth_stamp_subtle(sr)
    if k in ("line_draw", "draw"):
        return _synth_line_draw(sr)
    if k in ("paper_slide", "paper"):
        return _synth_paper_slide(sr)
    if k in ("marker_swipe", "highlight", "swipe"):
        return _synth_marker_swipe(sr)
    if k in ("counter_tick", "tick"):
        return _synth_counter_tick(sr)
    if k in ("map_ping", "ping"):
        return _synth_map_ping(sr)
    if k in ("pencil_ring", "circle_draw", "ring_draw"):
        return _synth_pencil_ring(sr)
    if k in ("loupe_glass", "loupe"):
        return _synth_loupe_glass(sr)
    if k in ("playhead_tick", "clock_tick"):
        return _synth_playhead_tick(sr)
    if k in ("ruler_snap", "caliper_snap"):
        return _synth_ruler_snap(sr)
    if "whoosh" in k:
        return _synth_soft_whoosh(sr)
    return _synth_soft_pop(sr)


def ensure_module_sfx_library(sfx_dir: Path | None = None) -> dict[str, Path]:
    """Ensures all 12 Dark-Mode & Broadcast Documentary SFX `.wav` files exist in `assets/sfx/`."""
    target_dir = sfx_dir or (Path(__file__).resolve().parent.parent / "assets" / "sfx")
    target_dir.mkdir(parents=True, exist_ok=True)
    catalog = (
        "line_draw",
        "pop_metric",
        "paper_slide",
        "marker_swipe",
        "soft_whoosh",
        "counter_tick",
        "stamp_subtle",
        "map_ping",
        "pencil_ring",
        "loupe_glass",
        "playhead_tick",
        "ruler_snap",
    )
    written: dict[str, Path] = {}
    for name in catalog:
        fp = target_dir / f"{name}.wav"
        if not fp.exists() or fp.stat().st_size < 512:
            _write_wav_stereo(fp, _synth_sfx_by_kind(name, SR), SR)
        written[name] = fp
    return written


def _measure_ebur128_loudnorm(audio_path: Path, target_lufs: float = -14.0) -> dict[str, Any] | None:
    import json as _json
    import re as _re

    res = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(audio_path),
            "-af", f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=9:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    m = _re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr or "", flags=_re.DOTALL)
    if not m:
        return None
    try:
        return _json.loads(m.group(0))
    except Exception:
        return None


def build_documentary_master_audio(
    voiceover_audio: Path | None,
    duration_sec: float,
    run_dir: Path,
    *,
    sfx_events: list[dict[str, Any]] | None = None,
    sfx_dir: Path | None = None,
    bgm_path: Path | None = None,
    bgm_mood: str = "editorial",
    target_lufs: float = -14.0,
    ducking_db: float = -27.0,
    warm_broadcast_eq: bool = True,
    silence_drops: list[dict[str, float]] | None = None,
) -> dict[str, Any]:
    """
    Documentary Audio Mastering Engine for "Góc Nhìn Của Vũ":
      1. Warm Broadcast EQ (`highpass=75Hz`, `+2.5dB @ 155Hz`, `-2.0dB @ 4.1kHz`, gentle 2.5:1 compressor)
         + 2-pass linear `loudnorm` to `-14.0 LUFS` (`TP <= -1.5 dBTP`, `LRA=9`).
      2. Dark Ambient Pulse BGM (`lowpass=2800Hz`) ducked cleanly at `-27dB` under speech.
      3. Synced 6-Module SFX (`stamp_subtle`, `pop_metric`, `line_draw`, `paper_slide`,
         `marker_swipe`, `soft_whoosh`, `counter_tick`, `map_ping`) mixed at `-16dB`.
      4. Final master verification & linear calibration so integrated loudness lands at `-14.0 LUFS`.
    """
    run_dir.mkdir(parents=True, exist_ok=True)
    dur = max(2.0, float(duration_sec))
    bgm_out = run_dir / "bgm_documentary.mp3"
    master_out = run_dir / "mastered_audio.mp3"

    # Support Dark Ambient -27dB floor as well as -22..-25dB presets
    duck_db = max(-32.0, min(-20.0, float(ducking_db)))
    # Pre-duck gain (~6.5dB above speech-ducked target so pauses breathe gently without jumping)
    bgm_base_db = round(duck_db + 6.5, 1)

    resolved_sfx_dir = sfx_dir or (Path(__file__).resolve().parent.parent / "assets" / "sfx")
    ensure_module_sfx_library(resolved_sfx_dir)

    # 1. Resolve BGM source (external loop file -> assets/sfx/bgm_loop.* -> procedural dark score)
    ext_bgm: Path | None = None
    if bgm_path and Path(bgm_path).exists():
        ext_bgm = Path(bgm_path).resolve()
    else:
        ext_bgm = _find_sfx_file(resolved_sfx_dir, "bgm_loop")

    bgm_wav = run_dir / "_doc_bgm_tmp.wav"
    sfx_wav = run_dir / "_doc_sfx_tmp.wav"
    vo_norm_wav = run_dir / "_doc_vo_norm_tmp.wav"
    premix_wav = run_dir / "_doc_premix_tmp.wav"

    measured_master_lufs: float | None = None
    measured_master_tp: float | None = None

    try:
        if ext_bgm is not None:
            fade_out_st = max(0.5, dur - 1.2)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-stream_loop", "-1", "-i", str(ext_bgm),
                    "-t", f"{dur:.3f}",
                    "-af", (
                        f"aresample={SR},aformat=channel_layouts=stereo,lowpass=f=2800,"
                        f"afade=t=in:st=0:d=0.4,afade=t=out:st={fade_out_st:.3f}:d=1.2"
                    ),
                    "-c:a", "pcm_s16le", str(bgm_wav),
                ],
                capture_output=True,
                check=True,
            )
            bgm_source_label = str(ext_bgm)
        else:
            bgm_stereo, _ = _synthesize_investigative_score(
                dur, bgm_mood, beat_times=[], silence_drops=silence_drops
            )
            _write_wav_stereo(bgm_wav, bgm_stereo, SR)
            bgm_source_label = f"procedural:{bgm_mood}"

        # 2. Build 6-Module SFX track (`assets/sfx/*.wav` with procedural fallback)
        n_samples = int(round(dur * SR))
        sfx_buf = np.zeros((n_samples, 2), dtype=np.float32)
        sfx_loaded: dict[str, np.ndarray] = {}
        used_sfx_sources: list[str] = []

        alias_map = {
            "pop": "pop_metric",
            "whoosh": "soft_whoosh",
            "stamp": "stamp_subtle",
            "stamp_hit": "stamp_subtle",
        }

        for ev in sfx_events or []:
            raw_kind = str(ev.get("type") or "pop_metric").strip().lower()
            if raw_kind.endswith((".wav", ".mp3")):
                raw_kind = Path(raw_kind).stem
            kind = alias_map.get(raw_kind, raw_kind)
            at_s = float(ev.get("time", 0.0))
            gain = float(ev.get("gain", 1.0))
            pan = float(ev.get("pan", 0.0))
            if at_s < 0.0 or at_s >= dur - 0.05:
                continue
            if kind not in sfx_loaded:
                fp = _find_sfx_file(resolved_sfx_dir, kind)
                if fp is not None:
                    try:
                        sfx_loaded[kind] = _decode_audio_stereo_48k(fp)
                        used_sfx_sources.append(f"{kind}:{fp.name}")
                    except Exception:
                        sfx_loaded[kind] = _synth_sfx_by_kind(kind, SR)
                        used_sfx_sources.append(f"{kind}:procedural_fallback")
                else:
                    sfx_loaded[kind] = _synth_sfx_by_kind(kind, SR)
                    used_sfx_sources.append(f"{kind}:procedural")

            clip = _apply_stereo_pan(sfx_loaded[kind], pan)
            i0 = max(0, int(round(at_s * SR)))
            ln = min(len(clip), n_samples - i0)
            if ln > 0:
                sfx_buf[i0 : i0 + ln] += clip[:ln] * gain

        sfx_buf = np.clip(sfx_buf, -0.95, 0.95)
        _write_wav_stereo(sfx_wav, sfx_buf, SR)

        # Save standalone BGM+SFX bed for reference / CapCut editing
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(bgm_wav), "-i", str(sfx_wav),
                "-filter_complex", (
                    "[0:a]lowpass=f=2800,volume=-12dB[b];"
                    "[1:a]volume=-16dB[s];"
                    "[b][s]amix=inputs=2:normalize=0,alimiter=limit=0.794:level=false:attack=5:release=50[out]"
                ),
                "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(bgm_out),
            ],
            capture_output=True,
            check=True,
        )

        # 3. Warm Broadcast EQ + Voiceover Normalization + 3-Layer Mix (-14 LUFS, -27dB BGM, -16dB SFX)
        has_vo = voiceover_audio is not None and Path(voiceover_audio).exists() and Path(voiceover_audio).stat().st_size > 256
        if has_vo and voiceover_audio is not None:
            vo_src = str(Path(voiceover_audio).resolve())
            if warm_broadcast_eq:
                # Exact Phần 5 Bước 2 Warm Broadcast EQ:
                # Boost 155Hz chest resonance (+2.5dB), tame 4.1kHz TTS digital glare (-2.0dB), smooth 2.5:1 broadcast compression
                eq_chain = (
                    f"aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo,"
                    "highpass=f=75,"
                    "equalizer=f=155:t=q:w=1.2:g=2.5,"
                    "equalizer=f=4100:t=q:w=2.0:g=-2.0,"
                    "acompressor=threshold=-18dB:ratio=2.5:attack=15:release=120"
                )
            else:
                eq_chain = (
                    f"aformat=sample_fmts=fltp:sample_rates={SR}:channel_layouts=stereo,"
                    "highpass=f=75,"
                    "equalizer=f=320:t=q:w=1.4:g=-1.5,"
                    "equalizer=f=2800:t=q:w=1.2:g=0.8,"
                    "treble=f=9500:t=s:w=0.7:g=0.6"
                )

            vo_target_lufs = float(target_lufs) - 0.15
            ln_filter = f"loudnorm=I={vo_target_lufs:.2f}:TP=-1.5:LRA=9"
            try:
                import json as _json
                import re as _re

                m_res = subprocess.run(
                    [
                        "ffmpeg", "-hide_banner", "-i", vo_src,
                        "-af", f"{eq_chain},loudnorm=I={vo_target_lufs:.2f}:TP=-1.5:LRA=9:print_format=json",
                        "-f", "null", "-",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                j_m = _re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", m_res.stderr, flags=_re.DOTALL)
                if j_m:
                    st = _json.loads(j_m.group(0))
                    ln_filter = (
                        f"loudnorm=I={vo_target_lufs:.2f}:TP=-1.5:LRA=9:linear=true:"
                        f"measured_I={st['input_i']}:measured_LRA={st['input_lra']}:"
                        f"measured_TP={st['input_tp']}:measured_thresh={st['input_thresh']}:"
                        f"offset={st['target_offset']}"
                    )
            except Exception:
                pass

            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", vo_src,
                    "-af", f"{eq_chain},{ln_filter},apad=whole_dur={dur:.3f}",
                    "-t", f"{dur:.3f}",
                    "-c:a", "pcm_s16le", str(vo_norm_wav),
                ],
                capture_output=True,
                check=True,
            )
            fc = (
                "[0:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,asplit=2[v_main][v_sc];"
                f"[1:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,lowpass=f=2800,volume={bgm_base_db:.1f}dB[bgm_pre];"
                "[bgm_pre][v_sc]sidechaincompress=threshold=0.020:ratio=3.5:attack=18:release=320:makeup=1[bgm_ducked];"
                "[2:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,volume=-16dB[sfx_in];"
                "[v_main][bgm_ducked][sfx_in]amix=inputs=3:duration=first:dropout_transition=0:normalize=0,"
                "alimiter=limit=0.794:level=false:attack=5:release=50[aout]"
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(vo_norm_wav),
                    "-i", str(bgm_wav),
                    "-i", str(sfx_wav),
                    "-filter_complex", fc,
                    "-map", "[aout]", "-c:a", "pcm_s16le", str(premix_wav),
                ],
                capture_output=True,
                check=True,
            )

            # Precision post-mix calibration (level=false prevents alimiter auto-makeup gain!)
            st_mix = _measure_ebur128_loudnorm(premix_wav, target_lufs=float(target_lufs))
            post_af = "alimiter=limit=0.794:level=false:attack=5:release=50"
            if st_mix and st_mix.get("input_i") not in (None, "-inf", "inf"):
                try:
                    in_i = float(st_mix["input_i"])
                    delta_db = float(target_lufs) - in_i
                    if abs(delta_db) > 0.08 and abs(delta_db) <= 8.0:
                        post_af = f"volume={delta_db:+.2f}dB,alimiter=limit=0.794:level=false:attack=5:release=50"
                except Exception:
                    pass

            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(premix_wav),
                    "-af", post_af,
                    "-c:a", "libmp3lame", "-b:a", "256k", str(master_out),
                ],
                capture_output=True,
                check=True,
            )
            st_final = _measure_ebur128_loudnorm(master_out, target_lufs=float(target_lufs))
            if st_final:
                try:
                    measured_master_lufs = round(float(st_final["input_i"]), 2)
                    measured_master_tp = round(float(st_final["input_tp"]), 2)
                except Exception:
                    pass
        else:
            # Instrumental-only fallback (when TTS is disabled)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(bgm_wav), "-i", str(sfx_wav),
                    "-filter_complex", (
                        "[0:a]lowpass=f=2800,volume=-14dB[b];[1:a]volume=-16dB[s];"
                        "[b][s]amix=inputs=2:duration=first:normalize=0,"
                        f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=9[aout]"
                    ),
                    "-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "256k", str(master_out),
                ],
                capture_output=True,
                check=True,
            )
    finally:
        bgm_wav.unlink(missing_ok=True)
        sfx_wav.unlink(missing_ok=True)
        vo_norm_wav.unlink(missing_ok=True)
        premix_wav.unlink(missing_ok=True)

    return {
        "bgm_path": bgm_out,
        "master_audio_path": master_out,
        "bgm_source": bgm_source_label,
        "sfx_sources": sorted(set(used_sfx_sources)),
        "target_lufs": target_lufs,
        "ducking_db": duck_db,
        "warm_broadcast_eq": warm_broadcast_eq,
        "measured_lufs": measured_master_lufs,
        "measured_tp": measured_master_tp,
    }
