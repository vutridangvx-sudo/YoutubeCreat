#!/usr/bin/env python3
"""
Pipeline Dựng Video Tự Động 4 Lớp Dark-Mode — "Góc Nhìn Của Vũ"
Tập: Vinaxuki vs VinFast & Giấc Mơ Ô Tô Việt

Tái sử dụng & nâng cấp trực tiếp các module sẵn có:
  - config_loader.py (đọc config.yaml)
  - align_srt.py (Auto-Sync 17 cảnh theo input/subtitles.srt)
  - doc_renderer.py (Playwright Dark-Mode 4 lớp + SVG/GeoJSON offline + SHA-256 cache)
  - doc_builder.py (_render_photo_clip, _render_broll_clip, _make_watermark_png)
  - audio_mastering.py (-14 LUFS + sidechain ducking + editorial BGM + SFX)
  - hw_accel.py (h264_nvenc preset p5 CQ 19 trên RTX 5060 + auto fallback libx264 CRF 18)
  - thumbnail_builder.py + video_builder.write_post_package (YouTube metadata chuẩn AGENTS.md)
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import queue
import re
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from rich.console import Console

from align_srt import align_srt_to_manifest
from audio_mastering import build_documentary_master_audio
from config_loader import load_config
from doc_builder import (
    _format_srt_ts,
    _load_bvp_font,
    _make_credit_png,
    _make_watermark_png,
    _probe_duration,
    _render_broll_clip,
    _render_photo_clip,
    _synth_edge_scene_wav,
    _synth_vieneu_scene_wav,
)
from doc_renderer import DocGraphicsRenderer
from doc_schema import _normalize_chart_spec, _normalize_map_spec, normalize_scene
from hw_accel import describe_accel, get_active_encoder, run_ffmpeg_encoded, video_encode_args
from incremental_cache import atomic_tmp_media_path, canonical_json_hash, parse_raw_srt_blocks
from vinaxuki_scenes import PRONUNCIATION_NOTES, PROJECT_METADATA

console = Console()
ROOT_DIR = Path(__file__).resolve().parent.parent
VOICE_SR = 48000
VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi")
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_MEDIA_PNG_LOCK = threading.Lock()


def _extract_narration_acts_from_md(script_md_path: Path) -> list[dict[str, str]]:
    """Parses Phần 2 narration paragraphs grouped by Hồi 1..6 from script markdown."""
    txt = script_md_path.read_text(encoding="utf-8")
    m_p2 = re.search(r"^##\s+Phần\s+2.*$", txt, flags=re.MULTILINE | re.IGNORECASE)
    m_p3 = re.search(r"^##\s+Phần\s+3.*$", txt, flags=re.MULTILINE | re.IGNORECASE)
    body = txt[m_p2.end() : (m_p3.start() if m_p3 else len(txt))] if m_p2 else txt

    act_headers = list(re.finditer(r"^###\s+(Hồi\s+\d+.*)$", body, flags=re.MULTILINE))
    chunks: list[dict[str, str]] = []
    for i, hm in enumerate(act_headers):
        title = hm.group(1).strip()
        sec_body = body[hm.end() : (act_headers[i + 1].start() if i + 1 < len(act_headers) else len(body))]
        paras = [ln.strip() for ln in re.split(r"\n\s*\n", sec_body) if ln.strip() and not ln.strip().startswith("---")]
        for pi, p in enumerate(paras):
            chunks.append({"id": f"act{i + 1}_p{pi + 1:02d}", "act": title, "text": p})
    return chunks


def _build_merged_pronunciation_dict(out_path: Path) -> Path:
    base_path = ROOT_DIR / "config" / "pronunciation_vi.json"
    entries: list[dict[str, Any]] = []
    if base_path.exists():
        try:
            data = json.loads(base_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                entries.extend(data)
        except Exception:
            pass
    existing_words = {str(e.get("word", "")).strip().lower() for e in entries if isinstance(e, dict)}
    for note in PRONUNCIATION_NOTES:
        w = str(note.get("word", "")).strip().lower()
        if w and w not in existing_words:
            entries.append(note)
            existing_words.add(w)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def _run_vndub_single_pass(
    *,
    text: str,
    wav_out: Path,
    srt_out: Path,
    vndub_cmd: Path,
    voice: str,
    speed: float,
    dict_path: Path,
) -> None:
    from incremental_cache import normalize_wav_to_48k_pcm

    txt_in = wav_out.with_suffix(".txt")
    txt_in.write_text(text.strip() + "\n", encoding="utf-8")
    tmp_wav = atomic_tmp_media_path(wav_out, "vn_boot")
    tmp_srt = tmp_wav.with_suffix(".srt")
    safe_speed = max(0.94, min(1.06, float(speed)))
    try:
        cmd = [
            str(vndub_cmd),
            "speak",
            "-f", str(txt_in.resolve()),
            "-o", str(tmp_wav.resolve()),
            "--engine", "vieneu",
            "--voice", voice,
            "--style", "podcast",
            "--speed", f"{safe_speed:.2f}",
            "--takes", "1",
            "--lufs", "-16",
            "--qc", "off",
            "--cast", "off",
            "--no-gemini",
            "--dict", str(dict_path.resolve()),
        ]
        res = subprocess.run(cmd, cwd=str(vndub_cmd.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
        if res.returncode != 0 or not tmp_wav.exists():
            raise RuntimeError(f"vndub.cmd failed (rc={res.returncode}): {res.stderr or res.stdout}")
        normalize_wav_to_48k_pcm(tmp_wav, wav_out)
        if tmp_srt.exists():
            os.replace(tmp_srt, srt_out)
        else:
            dur = _probe_duration(wav_out)
            srt_out.write_text(f"1\n00:00:00,000 --> {_format_srt_ts(dur)}\n{text.strip()}\n", encoding="utf-8")
    finally:
        tmp_wav.unlink(missing_ok=True)
        tmp_srt.unlink(missing_ok=True)


async def _bootstrap_voiceover_and_srt(
    *,
    script_md_path: Path,
    voiceover_wav: Path,
    subtitles_srt: Path,
    preview_act_wav: Path | None,
    target_act: int | None,
    tts_engine: str,
    edge_voice: str,
    vieneu_voice: str,
    vieneu_speed: float,
    cache_dir: Path,
) -> Path:
    """
    Single-pass offline VieNeu-TTS (`vndub.cmd`, Thanh Bình 48kHz) bootstrap.
    - When `target_act == 1` (preview mode) and full `input/voiceover.wav` does not exist yet:
      synthesizes real Act 1 audio via 1 `vndub.cmd` call -> `preview_act_wav`, and derives
      measured speech-rate timestamps for Acts 2..6 in `subtitles_srt` so all 17 scenes align.
    - When `target_act is None` (full mode): synthesizes all 6 acts in 1 `vndub.cmd` pass -> `input/voiceover.wav` + `subtitles_srt`.
    """
    chunks = _extract_narration_acts_from_md(script_md_path)
    if not chunks:
        raise RuntimeError(f"Không trích xuất được lời đọc Phần 2 từ {script_md_path}")

    subtitles_srt.parent.mkdir(parents=True, exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    vndub_cmd = Path(r"D:\vndub\vndub\vndub.cmd")
    dict_path = _build_merged_pronunciation_dict(cache_dir / "pronunciation_vinaxuki.json")

    if tts_engine == "edge" or not vndub_cmd.exists():
        # Optional edge-tts fallback path if explicitly requested
        voiceover_wav.parent.mkdir(parents=True, exist_ok=True)
        all_cues: list[dict[str, Any]] = []
        cursor_frames = 0
        tmp_wav_out = atomic_tmp_media_path(voiceover_wav, "bootvo")
        try:
            with wave.open(str(tmp_wav_out), "wb") as w_out:
                w_out.setnchannels(1)
                w_out.setsampwidth(2)
                w_out.setframerate(VOICE_SR)
                for ci, ch in enumerate(chunks):
                    c_hash = canonical_json_hash({"v": "boot_e1", "voice": edge_voice, "text": ch["text"]}, length=16)
                    wav_c = cache_dir / f"boot_{c_hash}.wav"
                    srt_c = cache_dir / f"boot_{c_hash}.srt"
                    if not (wav_c.exists() and srt_c.exists()):
                        await _synth_edge_scene_wav(ch["text"], wav_c, srt_c, voice=edge_voice, rate="+0%")
                    with wave.open(str(wav_c), "rb") as w_in:
                        n_fr = w_in.getnframes()
                        pcm = w_in.readframes(n_fr)
                    st_s = cursor_frames / float(VOICE_SR)
                    pad_frames = int(round((0.42 if ci < len(chunks) - 1 else 0.35) * VOICE_SR))
                    w_out.writeframes(pcm)
                    w_out.writeframes(b"\x00\x00" * pad_frames)
                    cursor_frames += n_fr + pad_frames
                    for blk in parse_raw_srt_blocks(srt_c):
                        all_cues.append({"start": round(st_s + float(blk["start"]), 3), "end": round(st_s + float(blk["end"]), 3), "text": blk["text"]})
            os.replace(tmp_wav_out, voiceover_wav)
        finally:
            tmp_wav_out.unlink(missing_ok=True)
        subtitles_srt.write_text("\n".join(f"{i}\n{_format_srt_ts(c['start'])} --> {_format_srt_ts(c['end'])}\n{c['text']}\n" for i, c in enumerate(all_cues, 1)), encoding="utf-8")
        return voiceover_wav

    if target_act is not None and preview_act_wav is not None:
        act_chunks = [c for c in chunks if c["act"].lower().startswith(f"hồi {target_act}")]
        other_chunks = [c for c in chunks if not c["act"].lower().startswith(f"hồi {target_act}")]
        act_text = "\n\n".join(c["text"] for c in act_chunks)
        act_hash = canonical_json_hash({"v": "vn_act_v1", "act": target_act, "voice": vieneu_voice, "spd": vieneu_speed, "text": act_text}, 16)
        act_wav_c = cache_dir / f"act{target_act}_{act_hash}.wav"
        act_srt_c = cache_dir / f"act{target_act}_{act_hash}.srt"

        if not (act_wav_c.exists() and act_wav_c.stat().st_size > 2048 and act_srt_c.exists()):
            console.print(f"[bold cyan]Bootstrap VieNeu-TTS (1-pass Hồi {target_act}, giọng {vieneu_voice} 48kHz)...[/bold cyan]")
            _run_vndub_single_pass(
                text=act_text,
                wav_out=act_wav_c,
                srt_out=act_srt_c,
                vndub_cmd=vndub_cmd,
                voice=vieneu_voice,
                speed=vieneu_speed,
                dict_path=dict_path,
            )
        else:
            console.print(f"[green]✔ Dùng lại cache VieNeu-TTS Hồi {target_act}: {act_wav_c.name}[/green]")

        preview_act_wav.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(act_wav_c), "-c:a", "copy", str(preview_act_wav)],
            capture_output=True,
            check=True,
        )
        act_dur = _probe_duration(preview_act_wav)
        act_words = max(1, len(act_text.split()))
        wps = act_words / max(1.0, act_dur)

        cues = parse_raw_srt_blocks(act_srt_c)
        t_cur = max(act_dur, max((float(c["end"]) for c in cues), default=act_dur)) + 0.45
        for och in other_chunks:
            # Split into sentences for realistic SRT estimation on remaining acts
            sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", och["text"]) if s.strip()]
            for sent in sents:
                s_dur = max(1.2, len(sent.split()) / wps)
                cues.append({"start": round(t_cur, 3), "end": round(t_cur + s_dur, 3), "text": sent})
                t_cur += s_dur + 0.12
            t_cur += 0.35

        subtitles_srt.write_text(
            "\n".join(f"{i}\n{_format_srt_ts(float(c['start']))} --> {_format_srt_ts(float(c['end']))}\n{c['text']}\n" for i, c in enumerate(cues, 1)),
            encoding="utf-8",
        )
        console.print(f"[green]✔ Đã tạo audio Hồi {target_act} ({act_dur:.1f}s, {wps:.2f} từ/s) & {subtitles_srt} ({len(cues)} cues)[/green]")
        return preview_act_wav

    # Full 6-act per-Act cached VieNeu synthesis (reuses Act 1 preview WAV/SRT hash cleanly)
    act_nums = sorted(
        {
            int(m.group(1))
            for ch in chunks
            if (m := re.search(r"hồi\s+(\d+)", ch["act"], flags=re.IGNORECASE))
        }
    )
    if not act_nums:
        act_nums = [1]

    voiceover_wav.parent.mkdir(parents=True, exist_ok=True)
    all_cues: list[dict[str, Any]] = []
    cursor_frames = 0
    tmp_wav_out = atomic_tmp_media_path(voiceover_wav, "fullvo")
    try:
        with wave.open(str(tmp_wav_out), "wb") as w_out:
            w_out.setnchannels(1)
            w_out.setsampwidth(2)
            w_out.setframerate(VOICE_SR)
            for ai, anum in enumerate(act_nums):
                act_chunks = [c for c in chunks if c["act"].lower().startswith(f"hồi {anum}")]
                act_text = "\n\n".join(c["text"] for c in act_chunks)
                act_hash = canonical_json_hash({"v": "vn_act_v1", "act": anum, "voice": vieneu_voice, "spd": vieneu_speed, "text": act_text}, 16)
                act_wav_c = cache_dir / f"act{anum}_{act_hash}.wav"
                act_srt_c = cache_dir / f"act{anum}_{act_hash}.srt"
                if not (act_wav_c.exists() and act_wav_c.stat().st_size > 2048 and act_srt_c.exists()):
                    console.print(f"[bold cyan]Bootstrap VieNeu-TTS Hồi {anum}/{act_nums[-1]} (giọng {vieneu_voice} 48kHz)...[/bold cyan]")
                    _run_vndub_single_pass(
                        text=act_text,
                        wav_out=act_wav_c,
                        srt_out=act_srt_c,
                        vndub_cmd=vndub_cmd,
                        voice=vieneu_voice,
                        speed=vieneu_speed,
                        dict_path=dict_path,
                    )
                else:
                    console.print(f"[green]✔ Dùng lại cache VieNeu-TTS Hồi {anum}: {act_wav_c.name}[/green]")

                with wave.open(str(act_wav_c), "rb") as w_in:
                    n_fr = w_in.getnframes()
                    pcm = w_in.readframes(n_fr)
                st_s = cursor_frames / float(VOICE_SR)
                pad_frames = int(round((0.45 if ai < len(act_nums) - 1 else 0.35) * VOICE_SR))
                w_out.writeframes(pcm)
                w_out.writeframes(b"\x00\x00" * pad_frames)
                cursor_frames += n_fr + pad_frames
                for blk in parse_raw_srt_blocks(act_srt_c):
                    all_cues.append({"start": round(st_s + float(blk["start"]), 3), "end": round(st_s + float(blk["end"]), 3), "text": blk["text"]})
        os.replace(tmp_wav_out, voiceover_wav)
    finally:
        tmp_wav_out.unlink(missing_ok=True)

    subtitles_srt.write_text(
        "\n".join(f"{i}\n{_format_srt_ts(float(c['start']))} --> {_format_srt_ts(float(c['end']))}\n{c['text']}\n" for i, c in enumerate(all_cues, 1)),
        encoding="utf-8",
    )
    console.print(f"[green]✔ Đã ghép audio 6 Hồi: {voiceover_wav} ({_probe_duration(voiceover_wav):.1f}s) & {subtitles_srt} ({len(all_cues)} cues)[/green]")
    return voiceover_wav


def _resolve_broll_asset(broll_dir: Path, asset_key: str) -> Path | None:
    """Finds matching file in `assets/broll/` by exact stem or prefix `asset_key*`."""
    if not broll_dir.exists():
        return None
    for ext in VIDEO_EXTS + IMAGE_EXTS:
        cand = broll_dir / f"{asset_key}{ext}"
        if cand.exists():
            return cand
    for p in sorted(broll_dir.iterdir()):
        if p.is_file() and p.stem.lower().startswith(asset_key.lower()) and p.suffix.lower() in (VIDEO_EXTS + IMAGE_EXTS):
            return p
    return None


def _load_broll_credits(broll_dir: Path) -> dict[str, dict[str, Any]]:
    cf = broll_dir / "credits.json"
    if not cf.exists():
        return {}
    try:
        data = json.loads(cf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _short_credit_label(credits_map: dict[str, dict[str, Any]], key: str) -> str:
    entry = credits_map.get(key) or {}
    c = str(entry.get("credit") or "").strip()
    if not c:
        return ""
    if len(c) > 42:
        c = c[:40].rstrip() + "…"
    return c


def _attach_visual_assets_to_spec(spec: dict[str, Any], broll_dir: Path) -> Path | None:
    """
    Resolves `bg_asset`, `panel_asset`, `left.asset`, `right.asset`, `branches[i].asset`
    from `assets/broll/` into `file:///` URIs (for images) and/or returns a `bg_video_path`
    when `bg_asset` points to a real `.mp4`/`.mov`/`.webm` B-roll clip.
    Records file stat fingerprints into `spec["_asset_sig"]` for cache safety.
    """
    credits_map = _load_broll_credits(broll_dir)
    sigs: list[str] = []
    bg_video_path: Path | None = None
    attached_keys: list[str] = []

    def _sig_for(p: Path) -> str:
        st = p.stat()
        return f"{p.name}:{st.st_size}:{int(st.st_mtime)}"

    bg_key = str(spec.get("bg_asset") or "").strip()
    if bg_key:
        found_bg = _resolve_broll_asset(broll_dir, bg_key)
        if found_bg is not None:
            sigs.append(_sig_for(found_bg))
            attached_keys.append(bg_key)
            if found_bg.suffix.lower() in VIDEO_EXTS:
                bg_video_path = found_bg
                # Also provide a still fallback for panel_image if panel_asset wasn't explicit
                still_cand = _resolve_broll_asset(broll_dir, f"{bg_key}_still")
                if still_cand is not None and still_cand.suffix.lower() in IMAGE_EXTS:
                    sigs.append(_sig_for(still_cand))
                    if not spec.get("panel_asset") and not spec.get("panel_image"):
                        spec["panel_image"] = still_cand.resolve().as_uri()
            elif found_bg.suffix.lower() in IMAGE_EXTS:
                spec["bg_image"] = found_bg.resolve().as_uri()

    panel_key = str(spec.get("panel_asset") or "").strip()
    if panel_key:
        found_p = _resolve_broll_asset(broll_dir, panel_key)
        if found_p is not None and found_p.suffix.lower() in IMAGE_EXTS:
            sigs.append(_sig_for(found_p))
            attached_keys.append(panel_key)
            spec["panel_image"] = found_p.resolve().as_uri()

    for side_key in ("left", "right"):
        side_obj = spec.get(side_key)
        if isinstance(side_obj, dict) and side_obj.get("asset"):
            akey = str(side_obj["asset"]).strip()
            found_s = _resolve_broll_asset(broll_dir, akey)
            if found_s is not None and found_s.suffix.lower() in IMAGE_EXTS:
                sigs.append(_sig_for(found_s))
                attached_keys.append(akey)
                side_obj["image"] = found_s.resolve().as_uri()

    if isinstance(spec.get("branches"), list):
        for br in spec["branches"]:
            if isinstance(br, dict) and br.get("asset"):
                bkey = str(br["asset"]).strip()
                found_b = _resolve_broll_asset(broll_dir, bkey)
                if found_b is not None and found_b.suffix.lower() in IMAGE_EXTS:
                    sigs.append(_sig_for(found_b))
                    attached_keys.append(bkey)
                    br["image"] = found_b.resolve().as_uri()

    if sigs:
        spec["_asset_sig"] = sigs

    # Append concise verified photo/footage attribution if source badge exists
    for ak in attached_keys:
        c_lbl = _short_credit_label(credits_map, ak)
        if c_lbl:
            cur_src = str(spec.get("source") or "").strip()
            if cur_src and "Ảnh:" not in cur_src and "Credit:" not in cur_src and len(cur_src) + len(c_lbl) < 92:
                spec["source"] = f"{cur_src} • Ảnh/TL: {c_lbl}"
            elif not cur_src and spec.get("layout") != "brand_sting":
                spec["source"] = c_lbl
            break

    return bg_video_path


def _render_graphic_over_video_bg(
    *,
    renderer: DocGraphicsRenderer,
    layer_type: str,
    spec: dict[str, Any],
    bg_video_path: Path,
    duration: float,
    width: int,
    height: int,
    fps: int,
    cache_dir: Path,
    use_cache: bool,
    crf: int,
) -> Path:
    bg_clip = _render_hygiene_media_clip(
        media_path=bg_video_path,
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        safe_crop_zoom=1.08,
        ken_burns=str(spec.get("bg_ken_burns", "zoom_in")),
        credit="",
        cache_dir=cache_dir,
        use_cache=use_cache,
        crf=crf,
    )
    ov_mov, _ = renderer.render_scene_clip(
        layer_type=layer_type,
        spec=spec,
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        transparent=True,
    )
    h_key = canonical_json_hash({"gv": 1, "b": str(bg_clip), "o": str(ov_mov), "dur": round(duration, 3)}, 16)
    out_mp4 = cache_dir / f"gfx_vid_{h_key}.mp4"
    if use_cache and out_mp4.exists() and out_mp4.stat().st_size > 2048:
        return out_mp4

    tmp = atomic_tmp_media_path(out_mp4, "gv")
    try:
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(bg_clip), "-i", str(ov_mov),
                "-filter_complex", "[0:v]eq=brightness=-0.10:saturation=0.72[bg];[bg][1:v]overlay=0:0:shortest=1,format=yuv420p,setsar=1[v]",
                "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                *video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                str(tmp),
            ],
            check=True,
        )
        os.replace(tmp, out_mp4)
    finally:
        tmp.unlink(missing_ok=True)
    return out_mp4


def _write_missing_assets_checklist(manifest: dict[str, Any], broll_dir: Path, out_md: Path) -> list[dict[str, Any]]:
    lines = [
        "# Danh Sách Kiểm Tra Tư Liệu B-Roll / Ảnh (`assets/broll/`)",
        "",
        f"- **Thư mục đích:** `{broll_dir.resolve()}`",
        "- **Quy tắc Visual Hygiene tự động:** Mọi ảnh/video thả vào đây sẽ tự động được crop `108%–110%` loại logo/phụ đề gốc, Ken Burns chống đứng hình, color-grade Dark-Mode (giảm bão hòa 18% + vignette) và tự đóng dòng `Credit:` góc dưới trái.",
        "",
        "| Scene | Hồi | Tên file gợi ý | Trạng thái | Mô tả footage cần tìm | Từ khóa tìm kiếm | Credit gợi ý |",
        "|---|---|---|---|---|---|---|",
    ]
    missing: list[dict[str, Any]] = []
    for sc in manifest.get("scenes") or []:
        for asset in sc.get("expected_assets") or []:
            fname = asset["filename"]
            stem = Path(fname).stem
            found = _resolve_broll_asset(broll_dir, stem)
            if found:
                status = f"ĐÃ CÓ (`{found.name}`)"
            else:
                status = "THIẾU (đang dùng Placeholder Dark-Mode)"
                missing.append({"scene_id": sc["scene_id"], **asset})
            kw = f"VI: *{asset.get('keywords_vi', '')}*<br>EN: *{asset.get('keywords_en', '')}*"
            lines.append(
                f"| `{sc['scene_id']}` | Hồi {sc['act']} | `{fname}` | {status} | {asset['description']} | {kw} | `{asset.get('credit', '')}` |"
            )

    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return missing


def _make_split_overlay_png(out_png: Path, width: int, height: int, left_credit: str, right_credit: str) -> Path:
    """Creates bottom-left Credit badge for split-screen / B-roll (18px, #94A3B8, opacity 0.7)."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    font = _load_bvp_font("semibold", max(14, int(round(18 * (width / 1920.0)))))
    margin_x = int(round(width * 0.05))
    margin_y = int(round(height * 0.052))
    txt = f"Credit: {left_credit} | {right_credit}" if right_credit else f"Credit: {left_credit}"
    bb = draw.textbbox((0, 0), txt, font=font)
    th = bb[3] - bb[1]
    y = height - margin_y - th - bb[1]
    draw.text((margin_x - bb[0], y), txt, font=font, fill=(148, 163, 184, 185))  # #94A3B8 @ 0.72
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png, "PNG")
    return out_png


def _render_hygiene_media_clip(
    *,
    media_path: Path,
    duration: float,
    width: int,
    height: int,
    fps: int,
    safe_crop_zoom: float,
    ken_burns: str,
    credit: str,
    cache_dir: Path,
    use_cache: bool,
    crf: int,
) -> Path:
    """
    Renders photo or video B-roll with strict Visual Hygiene:
      - Crop/scale >= 108%-110% to strip corner TV logos/watermarks
      - Smooth Ken Burns (108% -> 115%) even on video clips so frames never freeze > 6s
      - Desaturate 18% (`saturation=0.82`) + dark vignette
      - Bottom-left `Credit: <source>` (#94A3B8, opacity 0.7, 18px)
    """
    is_img = media_path.suffix.lower() in IMAGE_EXTS
    credit_png = cache_dir / f"cr_{canonical_json_hash({'c': credit, 'w': width, 'h': height}, 12)}.png"
    if credit.strip():
        with _MEDIA_PNG_LOCK:
            if not credit_png.exists():
                _make_split_overlay_png(credit_png, width, height, credit, "")

    if is_img:
        mp4, _ = _render_photo_clip(
            img_path=media_path,
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            safe_crop_zoom=max(1.08, safe_crop_zoom),
            crop_margins={},
            ken_burns=ken_burns or "zoom_in",
            credit="",
            out_mp4=None,  # type: ignore[arg-type]
            cache_dir=cache_dir,
            use_cache=use_cache,
        )
    else:
        mp4, _ = _render_broll_clip(
            video_path=media_path,
            start=0.0,
            duration=duration,
            speed=1.0,
            width=width,
            height=height,
            fps=fps,
            safe_crop_zoom=max(1.08, safe_crop_zoom),
            crop_margins={},
            credit="",
            out_mp4=None,  # type: ignore[arg-type]
            cache_dir=cache_dir,
            use_cache=use_cache,
        )

    # Apply Dark-Mode color grade (saturation 0.82 + vignette) and clean Credit badge
    h_key = canonical_json_hash({"src": str(mp4), "stat": mp4.stat().st_size, "credit": credit, "w": width, "h": height}, 16)
    out_mp4 = cache_dir / f"hygiene_{h_key}.mp4"
    if use_cache and out_mp4.exists() and out_mp4.stat().st_size > 2048:
        return out_mp4

    tmp = atomic_tmp_media_path(out_mp4, "hyg")
    try:
        grade = "eq=contrast=1.05:brightness=-0.04:saturation=0.82,vignette=PI/4.8"
        if credit.strip() and credit_png.exists():
            fc = f"[0:v]{grade}[v0];[v0][1:v]overlay=0:0:format=auto,setsar=1[v]"
            inp = ["-i", str(mp4), "-i", str(credit_png)]
        else:
            fc = f"[0:v]{grade},setsar=1[v]"
            inp = ["-i", str(mp4)]
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                *inp, "-filter_complex", fc, "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                *video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                str(tmp),
            ],
            check=True,
        )
        os.replace(tmp, out_mp4)
    finally:
        tmp.unlink(missing_ok=True)
    return out_mp4


def _render_media_or_placeholder(
    *,
    renderer: DocGraphicsRenderer,
    broll_dir: Path,
    asset_key: str,
    scene_id: str,
    title: str,
    desc: str,
    credit: str,
    duration: float,
    width: int,
    height: int,
    fps: int,
    safe_crop_zoom: float,
    ken_burns: str,
    cache_dir: Path,
    use_cache: bool,
    crf: int,
    align: str = "full",
    kicker: str = "",
    tags: list[str] | None = None,
    accent: str = "#38BDF8",
) -> tuple[Path, bool]:
    found = _resolve_broll_asset(broll_dir, asset_key)
    if found is not None:
        clip = _render_hygiene_media_clip(
            media_path=found,
            duration=duration,
            width=width,
            height=height,
            fps=fps,
            safe_crop_zoom=safe_crop_zoom,
            ken_burns=ken_burns,
            credit=credit,
            cache_dir=cache_dir,
            use_cache=use_cache,
            crf=crf,
        )
        return clip, False

    clip, _ = renderer.render_scene_clip(
        layer_type="placeholder",
        spec={
            "scene_id": scene_id,
            "kicker": kicker or f"HỒ SƠ TƯ LIỆU • {scene_id}",
            "title": title,
            "description": desc,
            "expected_file": f"assets/broll/{asset_key}.mp4 (hoặc .jpg)",
            "credit_hint": credit,
            "align": align,
            "tags": tags or [],
            "accent": accent,
        },
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        crf=crf,
    )
    return clip, True


def _render_split_screen_s03(
    *,
    renderer: DocGraphicsRenderer,
    broll_dir: Path,
    beat: dict[str, Any],
    duration: float,
    width: int,
    height: int,
    fps: int,
    cache_dir: Path,
    use_cache: bool,
    crf: int,
) -> Path:
    left_clip, left_ph = _render_media_or_placeholder(
        renderer=renderer,
        broll_dir=broll_dir,
        asset_key=beat["left_asset"],
        scene_id="S03 (Nửa Trái — Vinaxuki)",
        title="Nhà xưởng Vinaxuki đóng cửa phủ bụi",
        desc="Tông lạnh, crop 108% sạch logo, nhãn vàng: VINAXUKI — Tiếc nuối / Bênh vực",
        credit="",
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        safe_crop_zoom=1.08,
        ken_burns="zoom_in",
        cache_dir=cache_dir,
        use_cache=use_cache,
        crf=crf,
        align="left",
    )
    right_clip, right_ph = _render_media_or_placeholder(
        renderer=renderer,
        broll_dir=broll_dir,
        asset_key=beat["right_asset"],
        scene_id="S03 (Nửa Phải — VinFast)",
        title="Xe điện VinFast lăn bánh ngoài phố",
        desc="Tông tương phản, crop 108% sạch logo, nhãn đỏ: VINFAST — Tranh cãi / Soi xét",
        credit="",
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        safe_crop_zoom=1.08,
        ken_burns="pan_right",
        cache_dir=cache_dir,
        use_cache=use_cache,
        crf=crf,
        align="right",
    )
    hud_mov, _ = renderer.render_scene_clip(
        layer_type="overlay_card",
        spec=beat["overlay_spec"],
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        transparent=True,
    )

    h_key = canonical_json_hash(
        {"s03": True, "l": str(left_clip), "r": str(right_clip), "h": str(hud_mov), "dur": round(duration, 3), "w": width, "ht": height},
        16,
    )
    out_mp4 = cache_dir / f"s03_split_{h_key}.mp4"
    if use_cache and out_mp4.exists() and out_mp4.stat().st_size > 2048:
        return out_mp4

    # Fast diagonal split mask PNG (avoids slow per-pixel CPU geq filter)
    mask_png = cache_dir / f"diag_mask_{width}x{height}.png"
    if not mask_png.exists():
        m_img = Image.new("L", (width, height), 0)
        m_draw = ImageDraw.Draw(m_img)
        m_draw.polygon(
            [(0, 0), (int(round(width * 0.536)), 0), (int(round(width * 0.463)), height), (0, height)],
            fill=255,
        )
        m_img.save(mask_png, "PNG")

    credit_txt = f"{beat.get('left_credit', '')} / {beat.get('right_credit', '')}"
    credit_png = cache_dir / f"s03_cr_{canonical_json_hash({'c': credit_txt, 'w': width, 'h': height}, 10)}.png"
    _make_split_overlay_png(credit_png, width, height, credit_txt, "")

    fc = (
        f"[0:v]scale={width}:{height},eq=saturation=0.72:brightness=-0.05,format=rgba[left_rgb];"
        f"[4:v]scale={width}:{height},format=gray[diag_alpha];"
        f"[left_rgb][diag_alpha]alphamerge[left_diag];"
        f"[1:v]scale={width}:{height},eq=contrast=1.08:saturation=0.92,format=yuv420p[right_bg];"
        f"[right_bg][left_diag]overlay=0:0:shortest=1[split_base];"
        f"[split_base][2:v]overlay=0:0:shortest=1[with_hud];"
        f"[with_hud][3:v]overlay=0:0:format=auto,format=yuv420p,setsar=1[v]"
    )
    tmp = atomic_tmp_media_path(out_mp4, "s03")
    try:
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(left_clip), "-i", str(right_clip), "-i", str(hud_mov),
                "-i", str(credit_png), "-loop", "1", "-framerate", str(fps), "-i", str(mask_png),
                "-filter_complex", fc, "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                *video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                str(tmp),
            ],
            check=True,
        )
        os.replace(tmp, out_mp4)
    finally:
        tmp.unlink(missing_ok=True)
    return out_mp4


def _render_media_with_overlay_s15(
    *,
    renderer: DocGraphicsRenderer,
    broll_dir: Path,
    beat: dict[str, Any],
    duration: float,
    width: int,
    height: int,
    fps: int,
    cache_dir: Path,
    use_cache: bool,
    crf: int,
) -> Path:
    base_clip, _ = _render_media_or_placeholder(
        renderer=renderer,
        broll_dir=broll_dir,
        asset_key=beat["asset_key"],
        scene_id="S15",
        title=beat["placeholder_title"],
        desc=beat["placeholder_desc"],
        credit=beat["credit"],
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        safe_crop_zoom=1.10,
        ken_burns=beat.get("ken_burns", "pan_right"),
        cache_dir=cache_dir,
        use_cache=use_cache,
        crf=crf,
    )
    ov_mov, _ = renderer.render_scene_clip(
        layer_type="overlay_card",
        spec=beat["overlay_spec"],
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        transparent=True,
    )
    h_key = canonical_json_hash({"s15": True, "b": str(base_clip), "o": str(ov_mov), "dur": round(duration, 3)}, 16)
    out_mp4 = cache_dir / f"s15_ov_{h_key}.mp4"
    if use_cache and out_mp4.exists() and out_mp4.stat().st_size > 2048:
        return out_mp4

    tmp = atomic_tmp_media_path(out_mp4, "s15")
    try:
        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(base_clip), "-i", str(ov_mov),
                "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p,setsar=1[v]",
                "-map", "[v]", "-an", "-r", str(fps), "-t", f"{duration:.3f}",
                *video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                str(tmp),
            ],
            check=True,
        )
        os.replace(tmp, out_mp4)
    finally:
        tmp.unlink(missing_ok=True)
    return out_mp4


def _splice_xfade_batch(
    segments: list[dict[str, Any]],
    out_visual: Path,
    *,
    fps: int,
    xfade_sec: float,
    crf: int,
    watermark_png: Path | None = None,
) -> Path:
    if not segments:
        raise ValueError("No segments to splice")

    tmp_out = atomic_tmp_media_path(out_visual, "xfade")
    try:
        inputs: list[str] = []
        for seg in segments:
            inputs.extend(["-i", str(Path(seg["path"]).resolve())])
        wm_idx = len(segments)
        if watermark_png is not None:
            inputs.extend(["-i", str(watermark_png.resolve())])

        filters: list[str] = []
        tb_expr = f"1/{fps * 1000}"
        for i in range(len(segments)):
            filters.append(f"[{i}:v]fps={fps},settb={tb_expr},setpts=PTS-STARTPTS,format=yuv420p,setsar=1[v{i}]")

        cur_lbl = "[v0]"
        acc_dur = float(segments[0]["actual_dur"])
        for i in range(1, len(segments)):
            seg = segments[i]
            next_lbl = f"[v{i}]"
            out_lbl = f"[vx{i}]"
            xf_d = min(xfade_sec, max(0.0, acc_dur - 0.15), max(0.0, float(seg["actual_dur"]) - 0.15))
            if xf_d >= 0.08:
                offset = max(0.0, acc_dur - xf_d)
                filters.append(
                    f"{cur_lbl}{next_lbl}xfade=transition=fade:duration={xf_d:.3f}:offset={offset:.3f},"
                    f"settb={tb_expr},format=yuv420p{out_lbl}"
                )
                acc_dur = offset + float(seg["actual_dur"])
            else:
                filters.append(f"{cur_lbl}{next_lbl}concat=n=2:v=1:a=0,settb={tb_expr},format=yuv420p{out_lbl}")
                acc_dur += float(seg["actual_dur"])
            cur_lbl = out_lbl

        if watermark_png is not None:
            filters.append(f"{cur_lbl}[{wm_idx}:v]overlay=0:0:format=auto,setsar=1[vout]")
            map_lbl = "[vout]"
        else:
            map_lbl = cur_lbl
        fc_str = ";".join(filters)

        run_ffmpeg_encoded(
            lambda force_cpu: [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                *inputs,
                "-filter_complex", fc_str,
                "-map", map_lbl, "-an", "-r", str(fps),
                *video_encode_args(crf=crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps, faststart=True),
                str(tmp_out),
            ],
            check=True,
        )
        os.replace(tmp_out, out_visual)
    finally:
        tmp_out.unlink(missing_ok=True)
    return out_visual


def _splice_with_xfade_and_watermark(
    segments: list[dict[str, Any]],
    out_visual: Path,
    watermark_png: Path,
    *,
    fps: int,
    xfade_sec: float,
    crf: int,
    chunk_cache_dir: Path | None = None,
    use_cache: bool = True,
) -> Path:
    if not segments:
        raise ValueError("No segments to splice")

    if len(segments) <= 12:
        return _splice_xfade_batch(
            segments,
            out_visual,
            fps=fps,
            xfade_sec=xfade_sec,
            crf=crf,
            watermark_png=watermark_png,
        )

    batch_size = 10
    work_dir = chunk_cache_dir if chunk_cache_dir is not None else out_visual.parent
    work_dir.mkdir(parents=True, exist_ok=True)
    chunk_segments: list[dict[str, Any]] = []
    batches = [segments[i : i + batch_size] for i in range(0, len(segments), batch_size)]
    for bi, batch in enumerate(batches):
        c_hash = canonical_json_hash(
            {"v": "chunk_v1", "xf": round(xfade_sec, 3), "fps": fps, "segs": [(str(s["path"]), round(float(s["actual_dur"]), 3)) for s in batch]},
            16,
        )
        c_mp4 = work_dir / f"xfchunk_{bi:02d}_{c_hash}.mp4"
        if not (use_cache and c_mp4.exists() and c_mp4.stat().st_size > 2048):
            console.print(f"[cyan]Ghép chunk {bi + 1}/{len(batches)} ({len(batch)} shot, xfade {xfade_sec}s)...[/cyan]")
            _splice_xfade_batch(batch, c_mp4, fps=fps, xfade_sec=xfade_sec, crf=crf, watermark_png=None)
        chunk_segments.append({"id": f"chunk_{bi:02d}", "path": c_mp4, "actual_dur": _probe_duration(c_mp4)})

    console.print(f"[cyan]Ghép tổng hợp {len(chunk_segments)} chunks + Watermark kênh...[/cyan]")
    return _splice_xfade_batch(
        chunk_segments,
        out_visual,
        fps=fps,
        xfade_sec=xfade_sec,
        crf=crf,
        watermark_png=watermark_png,
    )


def _slice_audio_segment(src_audio: Path, dst_wav: Path, start_s: float, end_s: float) -> Path:
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{start_s:.3f}", "-to", f"{end_s:.3f}",
            "-i", str(src_audio.resolve()),
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dst_wav.resolve()),
        ],
        capture_output=True,
        check=True,
    )
    return dst_wav


def _generate_publish_package(
    *,
    manifest: dict[str, Any],
    final_mp4: Path,
    final_dur: float,
    out_dir: Path,
    bg_video_for_thumb: Path,
    bg_image_for_thumb: Path | None = None,
) -> dict[str, Any]:
    from thumbnail_builder import build_thumbnail_from_plan
    from video_builder import write_post_package

    plan_compat = copy.deepcopy(PROJECT_METADATA)
    plan_compat["thumbnail"] = dict(PROJECT_METADATA["thumbnail"])
    if bg_image_for_thumb is not None and bg_image_for_thumb.exists():
        plan_compat["thumbnail"]["bg_image_path"] = str(bg_image_for_thumb.resolve())
    else:
        plan_compat["thumbnail"]["bg_video_path"] = str(bg_video_for_thumb.resolve())

    # Convert manifest scenes to scene_timeline format expected by write_post_package
    scene_timeline = [
        {
            "scene_id": sc["scene_id"],
            "act": f"Hồi {sc['act']}",
            "start_s": sc["start_sec"],
            "end_s": sc["end_sec"],
            "narration": sc["start_anchor"],
        }
        for sc in manifest.get("scenes") or []
    ]

    thumb_info = build_thumbnail_from_plan(plan=plan_compat, run_dir=out_dir)
    post_md = out_dir / "post_package.md"
    write_post_package(
        plan_compat,
        final_mp4,
        final_dur,
        post_md,
        thumb_info=thumb_info,
        scene_timeline=scene_timeline,
    )
    return {"thumbnail": thumb_info, "post_package_path": str(post_md.resolve())}


async def run_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    t0 = time.perf_counter()
    cfg = load_config(ROOT_DIR / args.config)

    vid_cfg = cfg.get("video", {})
    aud_cfg = cfg.get("audio", {})
    tts_cfg = cfg.get("tts", {})
    in_cfg = cfg.get("input", {})
    ast_cfg = cfg.get("assets", {})
    out_cfg = cfg.get("output", {})

    # Hardware optimization: NVENC p5 CQ 19 (fallback libx264 CRF 18)
    os.environ["SVP_ENCODER"] = str(vid_cfg.get("encoder", "auto"))
    os.environ["SVP_NVENC_PRESET"] = str(vid_cfg.get("nvenc_preset", "p5"))
    os.environ["SVP_NVENC_CQ"] = str(vid_cfg.get("nvenc_cq", 19))
    cpu_crf = int(vid_cfg.get("cpu_crf", 18))

    is_preview = args.mode == "preview"
    width = int(vid_cfg.get("preview_width", 1280) if is_preview else vid_cfg.get("width", 1920))
    height = int(vid_cfg.get("preview_height", 720) if is_preview else vid_cfg.get("height", 1080))
    fps = int(vid_cfg.get("fps", 30))
    xfade_sec = float(vid_cfg.get("xfade_sec", 0.35))

    out_dir = ROOT_DIR / str(out_cfg.get("dir", "output"))
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = out_dir / "_cache"
    doc_cache_dir = cache_dir / "doc_graphics"
    media_cache_dir = cache_dir / "media_clips"
    vo_cache_dir = cache_dir / "voice_bootstrap"
    for d in (cache_dir, doc_cache_dir, media_cache_dir, vo_cache_dir):
        d.mkdir(parents=True, exist_ok=True)

    voiceover_path = ROOT_DIR / str(in_cfg.get("voiceover", "input/voiceover.wav"))
    if not voiceover_path.exists():
        mp3_alt = voiceover_path.with_suffix(".mp3")
        if mp3_alt.exists():
            voiceover_path = mp3_alt
    srt_path = ROOT_DIR / str(in_cfg.get("subtitles", "input/subtitles.srt"))
    script_md = ROOT_DIR / str(in_cfg.get("script_md", "input/script_vinaxuki_vinfast.md"))
    broll_dir = ROOT_DIR / str(ast_cfg.get("broll_dir", "assets/broll"))
    broll_dir.mkdir(parents=True, exist_ok=True)

    # Step 1: Ensure audio + subtitles.srt exist
    need_audio = args.rebuild_audio or (not voiceover_path.exists()) or (not srt_path.exists())
    preview_act_wav = (out_dir / f"preview_act{args.act}_voice.wav") if (is_preview and args.act is not None) else None
    active_audio_source = voiceover_path
    if need_audio:
        eng = args.tts if args.tts != "auto" else str(tts_cfg.get("bootstrap_engine", "vieneu"))
        active_audio_source = await _bootstrap_voiceover_and_srt(
            script_md_path=script_md,
            voiceover_wav=ROOT_DIR / "input" / "voiceover.wav",
            subtitles_srt=srt_path,
            preview_act_wav=preview_act_wav,
            target_act=args.act if is_preview else None,
            tts_engine=eng,
            edge_voice=str(tts_cfg.get("edge_voice", "vi-VN-NamMinhNeural")),
            vieneu_voice=str(tts_cfg.get("vieneu_voice", "Thanh Bình")),
            vieneu_speed=float(tts_cfg.get("vieneu_speed", 0.98)),
            cache_dir=vo_cache_dir,
        )

    # Step 2: Align 17 scenes to subtitles.srt (SRT from VieNeu-TTS already has exact clause timings)
    manifest_path = ROOT_DIR / str(out_cfg.get("manifest", "storyboard_manifest.json"))
    manifest = align_srt_to_manifest(
        srt_path=srt_path,
        audio_path=active_audio_source if active_audio_source == (ROOT_DIR / "input" / "voiceover.wav") else None,
        out_manifest_path=manifest_path,
        print_table=True,
        use_word_align=False,
    )

    # Step 3: Scan assets/broll/ and write missing_assets_checklist.md
    checklist_path = ROOT_DIR / str(out_cfg.get("missing_checklist", "output/missing_assets_checklist.md"))
    missing_assets = _write_missing_assets_checklist(manifest, broll_dir, checklist_path)
    console.print(
        f"[cyan]Assets checklist:[/cyan] {checklist_path} "
        f"({len(missing_assets)} tư liệu cần bổ sung, Anti-Crash Placeholder sẵn sàng)."
    )

    # Step 4: Filter scenes by --act (or all 17 in full mode)
    target_scenes = list(manifest["scenes"])
    if args.act is not None:
        target_scenes = [sc for sc in target_scenes if int(sc["act"]) == int(args.act)]
        if not target_scenes:
            raise ValueError(f"Không có cảnh nào thuộc Hồi {args.act}")

    seg_start_s = float(target_scenes[0]["start_sec"])
    seg_end_s = float(target_scenes[-1]["end_sec"])
    target_audio_dur = round(seg_end_s - seg_start_s, 3)

    console.print(
        f"\n[bold cyan]Render Mode:[/bold cyan] {args.mode.upper()} | "
        f"Canvas: {width}x{height} @ {fps}fps | Encoder: {get_active_encoder()} | "
        f"Scenes: {[s['scene_id'] for s in target_scenes]} ({target_audio_dur:.2f}s)"
    )

    # Flatten sub_beats into renderable clips and compensate xfade overlap durations
    flat_beats: list[dict[str, Any]] = []
    for sc in target_scenes:
        for sb in sc["sub_beats"]:
            sb_item = copy.deepcopy(sb)
            sb_item["parent_scene_id"] = sc["scene_id"]
            sb_item["act"] = sc["act"]
            flat_beats.append(sb_item)

    for i in range(len(flat_beats)):
        d = float(flat_beats[i]["duration_sec"])
        flat_beats[i]["render_duration"] = round(d + xfade_sec, 3) if i < len(flat_beats) - 1 else d

    rendered_segments_slots: list[dict[str, Any] | None] = [None] * len(flat_beats)
    use_cache = not args.no_cache
    workers = max(1, int(args.workers)) if args.workers is not None else (3 if not is_preview else 1)
    workers = min(workers, max(1, len(flat_beats)))
    credits_map = _load_broll_credits(broll_dir)
    print_lock = threading.Lock()

    def _render_single_beat(idx: int, bt: dict[str, Any], renderer: DocGraphicsRenderer) -> dict[str, Any]:
        bt_t0 = time.perf_counter()
        kind = bt["kind"]
        r_dur = float(bt["render_duration"])
        if kind in ("map", "chart", "flow"):
            spec = copy.deepcopy(bt["spec"])
            if kind == "map":
                spec = _normalize_map_spec(spec)
            elif kind == "chart":
                spec = _normalize_chart_spec(spec)
            if isinstance(spec.get("counter_beats"), dict):
                sr = float(spec["counter_beats"].get("split_ratio", 0.42))
                spec["counter_beats"]["split_at"] = round(r_dur * sr, 3)
            if "split_ratio" in spec:
                spec["split_at"] = round(r_dur * float(spec["split_ratio"]), 3)
            if "beat2_ratio" in spec:
                spec["beat2_at"] = round(r_dur * float(spec["beat2_ratio"]), 3)
            if isinstance(spec.get("cards"), list):
                for cd in spec["cards"]:
                    if "ratio" in cd and "appear_at" not in cd:
                        cd["appear_at"] = round(r_dur * float(cd["ratio"]), 3)

            bg_video_path = _attach_visual_assets_to_spec(spec, broll_dir)
            if bg_video_path is not None and kind in ("chart", "flow"):
                clip_path = _render_graphic_over_video_bg(
                    renderer=renderer,
                    layer_type=kind,
                    spec=spec,
                    bg_video_path=bg_video_path,
                    duration=r_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    cache_dir=media_cache_dir,
                    use_cache=use_cache,
                    crf=cpu_crf,
                )
                hit = False
            else:
                clip_path, hit = renderer.render_scene_clip(
                    layer_type=kind,
                    spec=spec,
                    duration=r_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    crf=cpu_crf,
                )
        elif kind == "split_screen":
            bt_sc = copy.deepcopy(bt)
            lc = _short_credit_label(credits_map, str(bt_sc.get("left_asset", "")))
            rc = _short_credit_label(credits_map, str(bt_sc.get("right_asset", "")))
            if lc:
                bt_sc["left_credit"] = lc
            if rc:
                bt_sc["right_credit"] = rc
            clip_path = _render_split_screen_s03(
                renderer=renderer,
                broll_dir=broll_dir,
                beat=bt_sc,
                duration=r_dur,
                width=width,
                height=height,
                fps=fps,
                cache_dir=media_cache_dir,
                use_cache=use_cache,
                crf=cpu_crf,
            )
            hit = False
        elif kind == "media_with_overlay":
            bt_ov = copy.deepcopy(bt)
            real_c = _short_credit_label(credits_map, str(bt_ov.get("asset_key", "")))
            if real_c:
                bt_ov["credit"] = real_c
            clip_path = _render_media_with_overlay_s15(
                renderer=renderer,
                broll_dir=broll_dir,
                beat=bt_ov,
                duration=r_dur,
                width=width,
                height=height,
                fps=fps,
                cache_dir=media_cache_dir,
                use_cache=use_cache,
                crf=cpu_crf,
            )
            hit = False
        elif kind == "media":
            real_credit = _short_credit_label(credits_map, str(bt["asset_key"])) or bt["credit"]
            clip_path, is_ph = _render_media_or_placeholder(
                renderer=renderer,
                broll_dir=broll_dir,
                asset_key=bt["asset_key"],
                scene_id=bt["parent_scene_id"],
                title=bt["placeholder_title"],
                desc=bt["placeholder_desc"],
                credit=real_credit,
                duration=r_dur,
                width=width,
                height=height,
                fps=fps,
                safe_crop_zoom=float(bt.get("safe_crop_zoom", 1.08)),
                ken_burns=str(bt.get("ken_burns", "zoom_in")),
                cache_dir=media_cache_dir,
                use_cache=use_cache,
                crf=cpu_crf,
                kicker=str(bt.get("placeholder_kicker", "")),
                tags=list(bt.get("placeholder_tags") or []),
                accent=str(bt.get("placeholder_accent", "#38BDF8")),
            )
            if (not is_ph) and isinstance(bt.get("media_overlay"), dict):
                ov_mov, _ = renderer.render_scene_clip(
                    layer_type="overlay_card",
                    spec=bt["media_overlay"],
                    duration=r_dur,
                    width=width,
                    height=height,
                    fps=fps,
                    transparent=True,
                )
                h_ov = canonical_json_hash({"mo": 1, "b": str(clip_path), "o": str(ov_mov), "dur": round(r_dur, 3)}, 16)
                comp_mp4 = media_cache_dir / f"med_ov_{h_ov}.mp4"
                if not (use_cache and comp_mp4.exists() and comp_mp4.stat().st_size > 2048):
                    tmp_mo = atomic_tmp_media_path(comp_mp4, "mo")
                    try:
                        run_ffmpeg_encoded(
                            lambda force_cpu: [
                                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                                "-i", str(clip_path), "-i", str(ov_mov),
                                "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1,format=yuv420p,setsar=1[v]",
                                "-map", "[v]", "-an", "-r", str(fps), "-t", f"{r_dur:.3f}",
                                *video_encode_args(crf=cpu_crf, cpu_preset="fast", force_cpu=force_cpu, gop=fps),
                                str(tmp_mo),
                            ],
                            check=True,
                        )
                        os.replace(tmp_mo, comp_mp4)
                    finally:
                        tmp_mo.unlink(missing_ok=True)
                clip_path = comp_mp4
            hit = False
        else:
            raise ValueError(f"Unsupported beat kind: {kind}")

        actual_dur = _probe_duration(clip_path)
        dt = time.perf_counter() - bt_t0
        with print_lock:
            console.print(
                f"  [{idx + 1:02d}/{len(flat_beats):02d}] {bt['id']} ({kind}, {actual_dur:.2f}s) "
                f"[{'green' if hit else 'cyan'}]{'CACHE' if hit else f'RENDER {dt:.1f}s'}[/]"
            )
        return {"id": bt["id"], "path": clip_path, "actual_dur": actual_dur}

    if workers <= 1:
        with DocGraphicsRenderer(doc_cache_dir, use_cache=use_cache) as renderer:
            for idx, bt in enumerate(flat_beats):
                rendered_segments_slots[idx] = _render_single_beat(idx, bt, renderer)
    else:
        console.print(f"[bold cyan]Render song song với {workers} luồng Playwright/NVENC...[/bold cyan]")
        job_q: queue.Queue[tuple[int, dict[str, Any]]] = queue.Queue()
        for idx, bt in enumerate(flat_beats):
            job_q.put((idx, bt))
        worker_errs: list[BaseException] = []

        def _worker_loop() -> None:
            try:
                with DocGraphicsRenderer(doc_cache_dir, use_cache=use_cache) as w_renderer:
                    while True:
                        try:
                            j_idx, j_bt = job_q.get_nowait()
                        except queue.Empty:
                            break
                        try:
                            rendered_segments_slots[j_idx] = _render_single_beat(j_idx, j_bt, w_renderer)
                        finally:
                            job_q.task_done()
            except BaseException as exc:
                worker_errs.append(exc)

        threads = [threading.Thread(target=_worker_loop, name=f"svp_render_{wi}", daemon=True) for wi in range(workers)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        if worker_errs:
            raise RuntimeError(f"Render worker thất bại: {worker_errs[0]}") from worker_errs[0]

    rendered_segments = [seg for seg in rendered_segments_slots if seg is not None]

    # Step 5: Splice with smooth 0.35s xfade (chunked when >12 beats) + subtle channel watermark
    wm_png = doc_cache_dir / f"watermark_{width}x{height}.png"
    _make_watermark_png(wm_png, width, height, channel_name=str(cfg.get("project", {}).get("channel_name", "Góc Nhìn Của Vũ")))
    clean_visual = out_dir / (f"clean_preview_act{args.act}.mp4" if is_preview and args.act else "clean_full_1080p.mp4")
    _splice_with_xfade_and_watermark(
        rendered_segments,
        clean_visual,
        wm_png,
        fps=fps,
        xfade_sec=xfade_sec,
        crf=cpu_crf,
        chunk_cache_dir=cache_dir / "xfade_chunks",
        use_cache=use_cache,
    )
    visual_dur = _probe_duration(clean_visual)

    # Step 6: Audio mastering (-14 LUFS + -26 LUFS BGM ducking)
    if preview_act_wav is not None and preview_act_wav.exists() and not voiceover_path.exists():
        # Preview synthesized only target Act 1 audio directly -> trim/pad cleanly to visual_dur
        vo_slice = preview_act_wav
        if abs(_probe_duration(vo_slice) - visual_dur) > 0.08:
            trimmed = out_dir / f"preview_act{args.act}_voice_sync.wav"
            _slice_audio_segment(vo_slice, trimmed, 0.0, min(_probe_duration(vo_slice), visual_dur))
            os.replace(trimmed, vo_slice)
    elif args.act is not None or seg_start_s > 0.05:
        vo_slice = out_dir / (f"preview_act{args.act}_voice.wav" if is_preview and args.act else "voice_slice.wav")
        _slice_audio_segment(active_audio_source, vo_slice, seg_start_s, seg_end_s)
    else:
        vo_slice = active_audio_source

    bgm_file = ROOT_DIR / str(ast_cfg.get("bgm", "assets/bgm.mp3"))
    sfx_dir = ROOT_DIR / str(ast_cfg.get("sfx_dir", "assets/sfx"))
    audio_work_dir = out_dir / ("_audio_preview" if is_preview else "_audio_full")
    audio_work_dir.mkdir(parents=True, exist_ok=True)
    audio_res = build_documentary_master_audio(
        voiceover_audio=vo_slice,
        duration_sec=visual_dur,
        run_dir=audio_work_dir,
        sfx_events=None,
        sfx_dir=sfx_dir,
        bgm_path=bgm_file if bgm_file.exists() else None,
        bgm_mood=str(aud_cfg.get("bgm_mood", "editorial")),
        target_lufs=float(aud_cfg.get("target_lufs", -14.0)),
        ducking_db=float(aud_cfg.get("ducking_db", -25.0)),
    )

    out_mp4 = ROOT_DIR / (str(out_cfg.get("preview_mp4", "output/vinaxuki_vinfast_preview_act1_720p.mp4")) if is_preview else str(out_cfg.get("final_mp4", "output/vinaxuki_vinfast_final.mp4")))
    tmp_final = atomic_tmp_media_path(out_mp4, "finalmux")
    try:
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(clean_visual.resolve()),
                "-i", str(Path(audio_res["master_audio_path"]).resolve()),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-movflags", "+faststart", "-shortest",
                str(tmp_final.resolve()),
            ],
            capture_output=True,
            check=True,
        )
        os.replace(tmp_final, out_mp4)
    finally:
        tmp_final.unlink(missing_ok=True)

    final_dur = _probe_duration(out_mp4)
    # Render a clean text-free dark world map background (with Vietnam Hoàng Sa & Trường Sa) for thumbnail_16x9.jpg
    thumb_bg_png = out_dir / "_cache" / "thumb_bg_map.png"
    with DocGraphicsRenderer(doc_cache_dir, use_cache=True) as thumb_renderer:
        s01_map_spec = _normalize_map_spec(
            {
                "kicker": "",
                "title": "",
                "subtitle": "",
                "source": "",
                "dim_fill": "#1E293B",
                "camera_start": {"lon": 70.0, "lat": 20.0, "zoom": 1.35},
                "camera_end": {"lon": 70.0, "lat": 20.0, "zoom": 1.35},
                "highlight_regions": [
                    {"id": "USA", "label": "Mỹ", "color": "#38BDF8"},
                    {"id": "DEU", "label": "Đức", "color": "#38BDF8"},
                    {"id": "JPN", "label": "Nhật Bản", "color": "#38BDF8"},
                    {"id": "KOR", "label": "Hàn Quốc", "color": "#38BDF8"},
                    {"id": "FRA", "label": "Pháp", "color": "#38BDF8"},
                    {"id": "ITA", "label": "Ý", "color": "#38BDF8"},
                    {"id": "CHN", "label": "Trung Quốc", "color": "#38BDF8"},
                    {"id": "GBR", "label": "Anh", "color": "#38BDF8"},
                    {"id": "SWE", "label": "Thụy Điển", "color": "#38BDF8"},
                    {"id": "CZE", "label": "Séc", "color": "#38BDF8"},
                    {"id": "VNM", "label": "Việt Nam", "color": "#F59E0B"},
                ],
            }
        )
        thumb_renderer.render_preview_png(
            layer_type="map",
            spec=s01_map_spec,
            t_sec=2.5,
            duration=4.0,
            out_png=thumb_bg_png,
            width=1280,
            height=720,
        )

    pkg_info = _generate_publish_package(
        manifest=manifest,
        final_mp4=out_mp4,
        final_dur=final_dur,
        out_dir=out_dir,
        bg_video_for_thumb=Path(rendered_segments[0]["path"]),
        bg_image_for_thumb=thumb_bg_png,
    )

    elapsed = time.perf_counter() - t0
    summary = {
        "mode": args.mode,
        "act": args.act,
        "resolution": f"{width}x{height}",
        "fps": fps,
        "encoder": describe_accel(),
        "output_mp4": str(out_mp4.resolve()),
        "video_duration_sec": round(final_dur, 3),
        "audio_duration_sec": round(_probe_audio_duration_safe(vo_slice), 3),
        "render_elapsed_sec": round(elapsed, 2),
        "manifest_path": str(manifest_path.resolve()),
        "missing_assets_checklist": str(checklist_path.resolve()),
        "missing_assets_count": len(missing_assets),
        "thumbnail_path": pkg_info["thumbnail"]["thumbnail_path"],
        "post_package_path": pkg_info["post_package_path"],
    }
    (out_dir / f"build_summary_{args.mode}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(
        f"\n[bold green]✔ HOÀN TẤT {args.mode.upper()} ({elapsed:.1f}s)[/bold green] -> {out_mp4}\n"
        f"  Thời lượng Video: {final_dur:.2f}s | Thumbnail: {summary['thumbnail_path']}\n"
        f"  Metadata: {summary['post_package_path']}"
    )
    return summary


def _probe_audio_duration_safe(path: Path) -> float:
    try:
        return _probe_duration(path)
    except Exception:
        return 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description="Vinaxuki vs VinFast 4-Layer Dark-Mode Video Pipeline")
    parser.add_argument("--mode", choices=["preview", "full"], default="preview", help="preview (720p) or full (1080p)")
    parser.add_argument("--act", type=int, default=None, help="Optional act number filter (e.g. --act 1)")
    parser.add_argument("--config", default="config.yaml", help="Path to YAML config")
    parser.add_argument("--tts", choices=["auto", "edge", "vieneu"], default="auto", help="Bootstrap TTS engine if input audio missing")
    parser.add_argument("--rebuild-audio", action="store_true", help="Force re-synthesize bootstrap voiceover & SRT")
    parser.add_argument("--no-cache", action="store_true", help="Disable segment cache")
    parser.add_argument("--workers", type=int, default=None, help="Parallel Playwright render workers (default: 3 full, 1 preview)")
    args = parser.parse_args()

    asyncio.run(run_pipeline(args))


if __name__ == "__main__":
    main()
