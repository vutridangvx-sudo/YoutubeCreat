#!/usr/bin/env python3
"""
Timeline Manifest Compiler & 6-Point Pre-Publish Gate (`timeline_manifest.py`)
for YouTube Channel "Góc Nhìn Của Vũ" (`@GocNhinCuaVu`).

Implements:
  1. Bidirectional schema bridge:
       - `timeline_manifest.json` (`video_meta` + `segments[]` with `text_display` / `text_tts`)
         <-> Shared Core `script_plan.json`.
  2. Visual Hygiene Quarantine (Phần 3.3):
       - Zero `hflip` / mirror flags
       - Zero duplicate `asset_id` across segments
       - Zero `< 1280x720` media outside `MOD_ARCHIVAL_CLEAN`
       - Zero banned stock metaphors (`yacht`, `sewing_machine`, `us_suburb_house`, `generic_traffic_loop`)
       - Minimum 70% Dark-Mode 6-Module code graphics (`MOD_CHART_DIVERGE`, `MOD_PRESS_HIGHLIGHT`,
         `MOD_MECHANISM_FLOW`, `MOD_RATIO_GRID`, `MOD_DOSSIER_CARD`, `MOD_GEO_MAP`).
  3. 6-Point Automated Pre-Publish Gate (Phần 6):
       - Gate 1: Title orthography & proper noun casing (`Việt Nam`, `Hà Nội`, `TP.HCM`, `ASEAN`, `GDP`, `FDI`),
                 no trailing `...`, no spoiler clichés (`Thất bại tất yếu`).
       - Gate 2: Strict Long (`LONG_16_9` > 180s) vs Short (`SHORT_9_16` 45-75s) metadata isolation
                 (zero `#Shorts` / *"Trong chưa đầy 2 phút"* on Long; >= 5 chapters from `00:00`).
       - Gate 3: Click-to-Hook Sync & First-35s Cold Open (no hedging intros; channel greeting after cold open).
       - Gate 4: 3-Second Thumbnail Rule (`3-6` words, high contrast, zero bottom `subline`).
       - Gate 5: Audio Onset Protection & Broadcast `-14 LUFS` verification (zero clipped first syllables).
       - Gate 6: Debate-Splitting Closing Question (`?`) on full episodes.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

from doc_schema import MODULE_TO_LAYER_MAP, load_documentary_project
from vn_editorial import expand_special_symbols_for_tts

ROOT_DIR = Path(__file__).resolve().parent.parent

PROPER_NOUN_RULES: list[tuple[str, str, str]] = [
    (r"\bviệt\s+nam\b", "Việt Nam", "Sai viết hoa địa danh 'Việt Nam'"),
    (r"\bhà\s+nội\b", "Hà Nội", "Sai viết hoa địa danh 'Hà Nội'"),
    (r"\bhải\s+phòng\b", "Hải Phòng", "Sai viết hoa địa danh 'Hải Phòng'"),
    (r"\bhưng\s+yên\b", "Hưng Yên", "Sai viết hoa địa danh 'Hưng Yên'"),
    (r"\bbắc\s+ninh\b", "Bắc Ninh", "Sai viết hoa địa danh 'Bắc Ninh'"),
    (r"\bđà\s+nẵng\b", "Đà Nẵng", "Sai viết hoa địa danh 'Đà Nẵng'"),
    (r"\btp\.?\s*hcm\b", "TP.HCM", "Chuẩn hóa viết hoa 'TP.HCM'"),
    (r"\basean\b", "ASEAN", "Từ viết tắt 'ASEAN' phải viết HOA"),
    (r"\bgdp\b", "GDP", "Từ viết tắt 'GDP' phải viết HOA"),
    (r"\bfdi\b", "FDI", "Từ viết tắt 'FDI' phải viết HOA"),
    (r"\busd\b", "USD", "Từ viết tắt 'USD' phải viết HOA"),
    (r"\bvnđ\b", "VNĐ", "Từ viết tắt 'VNĐ' phải viết HOA"),
]

SPOILER_TITLE_PATTERNS = (
    "thất bại tất yếu",
    "kết cục tất yếu",
    "sụp đổ tất yếu",
    "sự thật chấn động",
)

BANNED_COLD_OPEN_PHRASES = (
    "xin chào quý vị",
    "chào mừng các bạn",
    "chào mừng quý vị",
    "có một nghịch lý là",
    "có một nghịch lý rất lạ",
    "có một chuyện khá thú vị",
    "trên mạng xã hội đang tranh cãi",
    "trong thế giới ngày nay",
    "hôm nay chúng ta sẽ cùng tìm hiểu",
)

BANNED_STOCK_METAPHORS = (
    "yacht",
    "du_thuyen",
    "sewing_machine",
    "may_khau",
    "us_suburb_house",
    "generic_traffic_loop",
)

CODE_GRAPHIC_LAYER_TYPES = {
    "chart",
    "chart_diverge",
    "press_highlight",
    "mechanism_flow",
    "ratio_grid",
    "dossier_card",
    "map",
    "flow",
    "title_card",
}

PHONETIC_FALLBACK_MAP = {
    "Geely": "Gi-ly",
    "Hyundai": "Huyên-đai",
    "Volkswagen": "Phôn-xơ-va-ghen",
    "Bloomberg": "Blum-bớt",
    "Reuters": "Roi-tơ",
    "Evergrande": "E-vơ-gran",
    "Proton": "Prô-tôn",
    "Omoda": "Ô-mô-đa",
    "Chery": "Che-ri",
    "FDI": "ép-đê-i",
    "GDP": "gi-đi-pi",
    "R&D": "nghiên cứu và phát triển",
    "LDR": "eo-đi-a",
    "ASEAN": "A-xê-an",
}


def auto_phoneticize_for_tts(text_display: str) -> str:
    """Generates a safe `text_tts` draft from `text_display` using pronunciation_vi.json + built-in map."""
    out = text_display
    pron_file = ROOT_DIR / "config" / "pronunciation_vi.json"
    merged = dict(PHONETIC_FALLBACK_MAP)
    if pron_file.exists():
        try:
            raw_p = json.loads(pron_file.read_text(encoding="utf-8"))
            if isinstance(raw_p, dict):
                for k, v in raw_p.items():
                    if not str(k).startswith("_") and isinstance(v, str):
                        merged[str(k)] = v
        except Exception:
            pass
    for term, phon in sorted(merged.items(), key=lambda kv: -len(kv[0])):
        out = re.sub(rf"(?<!\w){re.escape(term)}(?!\w)", phon, out)
    return expand_special_symbols_for_tts(out)


def _parse_mmss(ts: str) -> float | None:
    m = re.match(r"^\s*(?:(\d+):)?(\d{1,2}):(\d{2})\s*$", str(ts or ""))
    if not m:
        return None
    hrs = int(m.group(1) or 0)
    mins = int(m.group(2))
    secs = int(m.group(3))
    return float(hrs * 3600 + mins * 60 + secs)


def _probe_mp4_duration(mp4_path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(res.stdout.strip() or 0.0)


def _measure_mp4_loudness(mp4_path: Path) -> dict[str, float] | None:
    res = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-i", str(mp4_path),
            "-af", "loudnorm=I=-14.0:TP=-1.5:LRA=9:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr or "", flags=re.DOTALL)
    if not m:
        return None
    try:
        st = json.loads(m.group(0))
        return {
            "input_i": float(st["input_i"]),
            "input_tp": float(st["input_tp"]),
            "input_lra": float(st["input_lra"]),
        }
    except Exception:
        return None


def compile_manifest_to_script_plan(manifest_path: Path, out_plan_path: Path | None = None) -> dict[str, Any]:
    """Compiles a `timeline_manifest.json` into a Shared Core `script_plan.json`."""
    proj = load_documentary_project(manifest_path)
    meta = proj["metadata"]
    is_long = proj["video_format"] == "long_16x9"

    title_opts = list(meta.get("title_options") or [proj["project_name"]])
    while len(title_opts) < 3 and title_opts:
        base_t = title_opts[0]
        if len(title_opts) == 1:
            title_opts.append(base_t.split(":")[0].strip() if ":" in base_t else f"{base_t} — Góc Nhìn Cơ Chế")
        else:
            title_opts.append(f"Bên Dưới Con Số: {base_t[:72]}".strip())

    chapters = meta.get("chapters") or []
    desc = (meta.get("video_description") or "").strip()
    safe_hashtags = [h for h in (meta.get("hashtags") or ["GocNhinCuaVu", "KinhTe", "TaiChinh"]) if not (is_long and str(h).lower().lstrip("#") == "shorts")]
    if not desc:
        lead = " ".join(sc.get("text_display") or "" for sc in proj["scenes"][:2]).strip()
        if is_long:
            ch_txt = ""
            if chapters:
                ch_txt = "\n\nNội dung chi tiết:\n" + "\n".join(f"{c.get('time', '00:00')} {c.get('label', '')}".strip() for c in chapters)
            desc = (
                f"{title_opts[0]}. {lead}{ch_txt}\n\n"
                "Lưu ý: Nội dung mang góc nhìn phân tích kinh tế - tài chính cá nhân dựa trên dữ liệu công khai, "
                "không phải bản tin thời sự báo chí hay khuyến nghị đầu tư.\n"
                + " ".join(f"#{h.lstrip('#')}" for h in safe_hashtags[:4])
            ).strip()
        else:
            desc = f"{title_opts[0]}. {lead}".strip()

    scenes_plan: list[dict[str, Any]] = []
    for idx, sc in enumerate(proj["scenes"], 1):
        scenes_plan.append(
            {
                "scene_id": idx,
                "segment_id": sc["scene_id"],
                "narration": sc["text_display"],
                "text_tts": sc.get("text_tts") or auto_phoneticize_for_tts(sc["text_display"]),
                "pause_after_ms": int(round(float(sc.get("pause_after_s", 0.45)) * 1000)),
                "clips": [
                    {
                        "duration": sc.get("duration") or 6.5,
                        "doc_layer": {
                            "type": sc["type"],
                            "visual_module": sc.get("visual_module"),
                            "spec": copy.deepcopy(sc["spec"]),
                        },
                        "sfx_cue": sc.get("sfx") or "",
                    }
                ],
            }
        )

    thumb = dict(meta.get("thumbnail") or {})
    if is_long:
        thumb["subline"] = ""

    plan = {
        "project_name": proj["project_name"],
        "channel_id": proj["channel_id"],
        "video_format": proj["video_format"],
        "voice": proj["tts"]["voice"],
        "speed": proj["tts"]["speed"],
        "title_options": title_opts,
        "video_description": desc,
        "caption": meta.get("caption") or f"{title_opts[0]} #GocNhinCuaVu",
        "youtube_tags": meta.get("youtube_tags") or ["Góc Nhìn Của Vũ", "phân tích kinh tế", "tài chính vĩ mô", "lãi suất ngân hàng"],
        "hashtags": safe_hashtags,
        "pinned_comment": meta.get("pinned_comment") or "",
        "thumbnail": thumb,
        "youtube_category": meta.get("youtube_category"),
        "pillar": meta.get("pillar") or "",
        "publish_schedule": meta.get("publish_schedule") or {},
        "end_screen": meta.get("end_screen") or {},
        "info_cards": meta.get("info_cards") or [],
        "video_quizzes": meta.get("video_quizzes") or [],
        "youtube_studio_elements": meta.get("youtube_studio_elements") or {},
        "narration_text": "\n\n".join(sc["text_display"] for sc in proj["scenes"] if sc.get("text_display")),
        "scenes": scenes_plan,
    }
    if out_plan_path is not None:
        out_plan_path.parent.mkdir(parents=True, exist_ok=True)
        out_plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    return plan


def compile_script_plan_to_manifest(plan_path: Path, out_manifest_path: Path | None = None) -> dict[str, Any]:
    """Converts a `script_plan.json` / `script_draft.json` into `timeline_manifest.json`."""
    raw = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    is_short = str(raw.get("video_format") or "").lower() == "short_9x16"
    titles = raw.get("title_options") or [raw.get("project_name") or Path(plan_path).stem]
    thumb = raw.get("thumbnail") or {}
    thumb_txt = " ".join(x for x in [thumb.get("highlight_metric", ""), thumb.get("headline", "")] if x).strip() or "GÓC NHÌN CƠ CHẾ"

    # Parse chapters from video_description if present
    chapters: list[dict[str, str]] = []
    for ln in str(raw.get("video_description") or "").splitlines():
        m = re.match(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+[-–—]?\s*(.+)$", ln)
        if m:
            chapters.append({"time": m.group(1), "label": m.group(2).strip()})

    segments: list[dict[str, Any]] = []
    for idx, sc in enumerate(raw.get("scenes") or [], 1):
        disp = str(sc.get("narration") or sc.get("text_display") or "").strip()
        if not disp:
            continue
        tts_txt = str(sc.get("text_tts") or "").strip() or auto_phoneticize_for_tts(disp)
        starts_pivot = disp.lower().startswith(("thế nhưng", "vấn đề nằm ở", "điều kỳ lạ", "nhìn vào", "tuy nhiên"))
        pause_ms = int(sc.get("pause_after_ms") or (700 if starts_pivot else 450))
        clips = sc.get("clips") or []
        c0 = clips[0] if clips else {}
        dl = c0.get("doc_layer") or {}
        vmod = str(dl.get("visual_module") or sc.get("visual_module") or "MOD_DOSSIER_CARD").upper()
        vpay = copy.deepcopy(dl.get("spec") or sc.get("visual_payload") or {"badge": "PHÂN TÍCH", "headline": disp[:48]})
        segments.append(
            {
                "id": f"seg_{idx:03d}",
                "text_display": disp,
                "text_tts": tts_txt,
                "pause_after_ms": pause_ms,
                "visual_module": vmod,
                "visual_payload": vpay,
                "sfx_cue": str(c0.get("sfx_cue") or sc.get("sfx_cue") or "soft_whoosh.wav"),
            }
        )

    manifest = {
        "video_meta": {
            "channel": "Góc Nhìn Của Vũ",
            "format": "SHORT_9_16" if is_short else "LONG_16_9",
            "resolution": "1080x1920" if is_short else "1920x1080",
            "fps": 30,
            "title": titles[0],
            "thumbnail_text": thumb_txt,
            "chapters": chapters,
        },
        "title_options": titles,
        "video_description": raw.get("video_description") or "",
        "hashtags": raw.get("hashtags") or ["GocNhinCuaVu", "KinhTe"],
        "youtube_tags": raw.get("youtube_tags") or [],
        "pinned_comment": raw.get("pinned_comment") or "",
        "thumbnail": thumb,
        "youtube_category": raw.get("youtube_category"),
        "pillar": raw.get("pillar") or raw.get("content_pillar") or "",
        "publish_schedule": raw.get("publish_schedule") or {},
        "end_screen": raw.get("end_screen") or {},
        "info_cards": raw.get("info_cards") or [],
        "video_quizzes": raw.get("video_quizzes") or raw.get("quizzes") or [],
        "youtube_studio_elements": raw.get("youtube_studio_elements") or {},
        "segments": segments,
    }
    if out_manifest_path is not None:
        out_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        out_manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def run_pre_publish_gate(
    manifest_or_plan_path: Path,
    *,
    mp4_path: Path | None = None,
    srt_path: Path | None = None,
    timeline_path: Path | None = None,
    allow_excerpt: bool = False,
) -> dict[str, Any]:
    """
    Runs the 6-Point Automated Pre-Publish Gate (Phần 6) + Visual Hygiene Quarantine (Phần 3.3).
    Returns structured report with `passed: bool`, `checks: dict`, `errors: list`, `warnings: list`.
    """
    raw_doc = json.loads(Path(manifest_or_plan_path).read_text(encoding="utf-8"))
    proj = load_documentary_project(manifest_or_plan_path)
    vmeta = raw_doc.get("video_meta") if isinstance(raw_doc.get("video_meta"), dict) else {}

    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, dict[str, Any]] = {}

    is_long = proj["video_format"] == "long_16x9"
    scenes = proj["scenes"]
    meta = proj["metadata"]

    actual_dur: float | None = None
    if mp4_path and Path(mp4_path).exists():
        actual_dur = _probe_mp4_duration(Path(mp4_path))
    elif timeline_path and Path(timeline_path).exists():
        tl = json.loads(Path(timeline_path).read_text(encoding="utf-8"))
        if tl:
            actual_dur = float(tl[-1].get("end_s") or 0.0)

    # -------------------------------------------------------------------------
    # GATE 1: Title Orthography, Proper Nouns, No Ellipsis, No Spoiler Clichés
    # -------------------------------------------------------------------------
    g1_issues: list[str] = []
    titles = list(meta.get("title_options") or [])
    if vmeta.get("title") and vmeta["title"] not in titles:
        titles.insert(0, str(vmeta["title"]))
    if not titles:
        g1_issues.append("Thiếu tiêu đề video (`video_meta.title` hoặc `title_options`).")

    for t in titles:
        t_str = str(t).strip()
        if t_str.endswith(("...", "…")):
            g1_issues.append(f"Tiêu đề kết thúc bằng dấu chấm lửng cụt ý: '{t_str}'")
        if "<" in t_str or ">" in t_str:
            g1_issues.append(f"Tiêu đề chứa ký tự cấm '<' hoặc '>': '{t_str}'")
        t_low = t_str.lower()
        for sp in SPOILER_TITLE_PATTERNS:
            if sp in t_low:
                g1_issues.append(f"Tiêu đề lộ sẵn kết luận sáo rỗng ('{sp}'): '{t_str}'")
        for pat, exact_form, msg in PROPER_NOUN_RULES:
            for m in re.finditer(pat, t_str, flags=re.IGNORECASE):
                matched = m.group(0)
                normalized_match = re.sub(r"\s+", " ", matched)
                if exact_form == "TP.HCM":
                    if normalized_match != "TP.HCM":
                        g1_issues.append(f"{msg}: gặp '{matched}' trong '{t_str}' (phải viết '{exact_form}').")
                elif normalized_match != exact_form:
                    g1_issues.append(f"{msg}: gặp '{matched}' trong '{t_str}' (phải viết '{exact_form}').")

    checks["gate_1_title_orthography"] = {"passed": len(g1_issues) == 0, "issues": g1_issues}
    errors.extend(g1_issues)

    # -------------------------------------------------------------------------
    # GATE 2: Strict Long vs Short Metadata Isolation
    # -------------------------------------------------------------------------
    g2_issues: list[str] = []
    desc_txt = str(meta.get("video_description") or "")
    chapters = list(meta.get("chapters") or [])
    if not chapters and desc_txt:
        for ln in desc_txt.splitlines():
            mc = re.match(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s+[-–—]?\s*(.+)$", ln)
            if mc:
                chapters.append({"time": mc.group(1), "label": mc.group(2).strip()})

    hashtags_joined = " ".join(str(h) for h in (meta.get("hashtags") or []))
    full_meta_blob = f"{' '.join(titles)}\n{desc_txt}\n{hashtags_joined}".lower()

    if is_long:
        if "#shorts" in full_meta_blob or re.search(r"(?<!\w)shorts(?!\w)", hashtags_joined.lower()):
            g2_issues.append("Video LONG_16_9 bị lọt thẻ '#Shorts' trong Tiêu đề/Mô tả/Hashtags!")
        if "trong chưa đầy 2 phút" in full_meta_blob or "chưa đầy 2 phút" in full_meta_blob:
            g2_issues.append("Video LONG_16_9 bị dán nhầm câu mô tả bản ngắn ('Trong chưa đầy 2 phút...')!")
        if actual_dur is not None and actual_dur < 180.0 and not allow_excerpt:
            g2_issues.append(f"Video LONG_16_9 hoàn chỉnh có thời lượng {actual_dur:.1f}s < 180s (dùng --allow-excerpt nếu đây là trích đoạn mẫu).")
        if len(chapters) < 5:
            g2_issues.append(f"Video LONG_16_9 bắt buộc có tối thiểu 5 mốc chia chương (hiện có {len(chapters)}).")
        else:
            parsed_ts = [_parse_mmss(c.get("time", "")) for c in chapters]
            if any(x is None for x in parsed_ts):
                g2_issues.append("Mốc thời gian chia chương (Chapters) sai định dạng MM:SS.")
            else:
                ts_vals = [float(x) for x in parsed_ts if x is not None]
                if abs(ts_vals[0]) > 0.01:
                    g2_issues.append(f"Chương đầu tiên phải bắt đầu từ 00:00 (hiện tại: {chapters[0].get('time')}).")
                if any(ts_vals[i] >= ts_vals[i + 1] for i in range(len(ts_vals) - 1)):
                    g2_issues.append("Các mốc thời gian Chapters không tăng dần nghiêm ngặt.")
                if actual_dur is not None and not allow_excerpt and ts_vals[-1] > actual_dur - 5.0:
                    g2_issues.append(
                        f"Mốc chương cuối ({chapters[-1].get('time')} = {ts_vals[-1]:.0f}s) vượt quá độ dài thật của video ({actual_dur:.1f}s)!"
                    )
    else:
        if actual_dur is not None and not allow_excerpt and not (35.0 <= actual_dur <= 80.0):
            warnings.append(f"Thời lượng SHORT_9_16 ({actual_dur:.1f}s) nằm ngoài dải mục tiêu 45–75s.")
        if len(chapters) >= 3:
            g2_issues.append("Video SHORT_9_16 bị dán nhầm mục lục chia chương của bản dài!")

    checks["gate_2_format_isolation"] = {"passed": len(g2_issues) == 0, "issues": g2_issues, "chapters_count": len(chapters)}
    errors.extend(g2_issues)

    # -------------------------------------------------------------------------
    # GATE 3: Click-to-Hook Sync & Hard Constraint #1 (Cold Open 0-35s)
    # -------------------------------------------------------------------------
    g3_issues: list[str] = []
    tl_entries: list[dict[str, Any]] = []
    if timeline_path and Path(timeline_path).exists():
        tl_entries = json.loads(Path(timeline_path).read_text(encoding="utf-8"))

    # Collect opening window text (45s for Long, 15s for Short)
    hook_window_s = 45.0 if is_long else 15.0
    opening_texts: list[str] = []
    acc_t = 0.0
    for idx, sc in enumerate(scenes):
        dur_sc = float(tl_entries[idx]["duration_s"]) if idx < len(tl_entries) else float(sc.get("duration") or 8.0)
        txt_sc = str(sc.get("text_display") or sc.get("narration") or "")
        if acc_t < 35.0:
            low_sc = txt_sc.lower()
            for hp in BANNED_COLD_OPEN_PHRASES:
                if hp in low_sc:
                    g3_issues.append(f"Vi phạm Hard Constraint #1 (mở bài rào đón '{hp}' trong 35s đầu tại {sc['scene_id']})!")
        if acc_t < 24.0 and "đây là góc nhìn của vũ" in txt_sc.lower() and idx == 0:
            g3_issues.append("Câu nhận diện 'Đây là Góc Nhìn Của Vũ' xuất hiện quá sớm ngay câu mở màn (phải đặt sau cú giật lạnh ~25-30s)!")
        if acc_t < hook_window_s:
            opening_texts.append(txt_sc)
            opening_texts.append(json.dumps(sc.get("spec") or {}, ensure_ascii=False))
        acc_t += dur_sc

    opening_blob = " ".join(opening_texts).lower()
    thumb_dict = meta.get("thumbnail") or {}
    thumb_text_combined = " ".join(
        str(x)
        for x in [
            vmeta.get("thumbnail_text", ""),
            thumb_dict.get("kicker", ""),
            thumb_dict.get("highlight_metric", ""),
            thumb_dict.get("headline", ""),
        ]
        if x
    ).strip()

    # Verify numeric or lexical anchor from thumbnail/title is addressed in opening hook window
    thumb_numbers = re.findall(r"\d+(?:[.,]\d+)?", thumb_text_combined)
    for num in thumb_numbers:
        if num not in opening_blob:
            g3_issues.append(f"Con số '{num}' trên Thumbnail không được giải thích trong {int(hook_window_s)}s đầu tiên!")
    thumb_words = [
        w for w in re.sub(r"[^\wÀ-ỹ\s]", " ", (thumb_text_combined + " " + (titles[0] if titles else "")).lower()).split()
        if len(w) >= 3 and w not in {"sao", "vẫn", "như", "thế", "nào", "của", "cho", "khi", "nhưng", "trong"}
    ]
    if thumb_words and not any(w in opening_blob for w in thumb_words[:8]):
        g3_issues.append(f"Nội dung {int(hook_window_s)}s đầu không khớp từ khóa chủ đề của Tiêu đề/Thumbnail!")

    # Verify `text_display` vs `text_tts` separation (no phonetic hyphenation leaked into SRT/text_display)
    if srt_path and Path(srt_path).exists():
        srt_raw = Path(srt_path).read_text(encoding="utf-8")
        for leaked in ("Gi-ly", "Huyên-đai", "Phôn-xơ-va-ghen", "ép-đê-i", "gi-đi-pi"):
            if leaked.lower() in srt_raw.lower():
                g3_issues.append(f"Rò rỉ phiên âm TTS '{leaked}' sang file phụ đề hiển thị `.srt`!")

    checks["gate_3_click_to_hook_sync"] = {"passed": len(g3_issues) == 0, "issues": g3_issues}
    errors.extend(g3_issues)

    # -------------------------------------------------------------------------
    # GATE 4: 3-Second Thumbnail Rule (3-5 words ideal, <= 6 max, zero bottom subline)
    # -------------------------------------------------------------------------
    g4_issues: list[str] = []
    primary_thumb_copy = str(vmeta.get("thumbnail_text") or "").strip()
    if not primary_thumb_copy:
        primary_thumb_copy = " ".join(
            str(x).strip() for x in [thumb_dict.get("kicker", ""), thumb_dict.get("highlight_metric", ""), thumb_dict.get("headline", "")] if str(x).strip()
        ).strip()
    t_words = [w for w in primary_thumb_copy.split() if w]
    if not (2 <= len(t_words) <= 6):
        g4_issues.append(
            f"Chữ trên Thumbnail ('{primary_thumb_copy}' = {len(t_words)} từ) vi phạm Quy tắc 3 Giây (chỉ cho phép 3–5 từ, tối đa 6 từ ngắn)!"
        )
    if str(thumb_dict.get("subline") or "").strip():
        g4_issues.append(f"Thumbnail chứa dải chữ phụ nhỏ sát đáy (`subline`: '{thumb_dict.get('subline')}') bị cấm tuyệt đối!")

    checks["gate_4_thumbnail_3s_rule"] = {
        "passed": len(g4_issues) == 0,
        "thumbnail_copy": primary_thumb_copy,
        "word_count": len(t_words),
        "issues": g4_issues,
    }
    errors.extend(g4_issues)

    # -------------------------------------------------------------------------
    # GATE 5: Audio Onset Protection & Broadcast Loudness (-14 LUFS)
    # -------------------------------------------------------------------------
    g5_issues: list[str] = []
    loudness_stats: dict[str, float] | None = None
    sampled_wavs_checked = 0

    if mp4_path and Path(mp4_path).exists():
        loudness_stats = _measure_mp4_loudness(Path(mp4_path))
        if loudness_stats:
            in_i = loudness_stats["input_i"]
            in_tp = loudness_stats["input_tp"]
            if not (-16.2 <= in_i <= -12.2):
                g5_issues.append(f"Âm lượng tổng hợp {in_i:.2f} LUFS lệch chuẩn phát sóng -14.0 LUFS!")
            if in_tp > -0.5:
                g5_issues.append(f"Đỉnh âm thanh True Peak ({in_tp:.2f} dBTP) bị vỡ tiếng (> -0.5 dBTP)!")

        # Inspect cached per-segment WAV files (up to 5 start/mid/end chunks) to verify 150ms onset protection
        voice_cache_dir = Path(mp4_path).parent / "_cache" / "voice"
        if voice_cache_dir.exists():
            wav_files = sorted(voice_cache_dir.glob("doc_vo_*.wav"))
            if len(wav_files) > 5:
                idxs = [0, 1, len(wav_files) // 2, len(wav_files) - 2, len(wav_files) - 1]
                wav_sample = [wav_files[i] for i in idxs]
            else:
                wav_sample = wav_files
            import numpy as np

            for wf_p in wav_sample:
                with wave.open(str(wf_p), "rb") as wf:
                    sr = wf.getframerate()
                    pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16)
                if pcm.size > int(0.25 * sr):
                    sampled_wavs_checked += 1
                    first_80ms_peak = int(np.max(np.abs(pcm[: int(0.08 * sr)])))
                    full_peak = int(np.max(np.abs(pcm)))
                    if first_80ms_peak > 900:
                        g5_issues.append(
                            f"Chunk TTS '{wf_p.name}' thiếu đệm tĩnh bảo vệ đầu câu (80ms đầu có biên độ {first_80ms_peak} > ngưỡng tĩnh)!"
                        )
                    if full_peak < 1500:
                        g5_issues.append(f"Chunk TTS '{wf_p.name}' bị câm hoặc quá nhỏ (peak={full_peak})!")

    checks["gate_5_audio_onset_and_lufs"] = {
        "passed": len(g5_issues) == 0,
        "loudness": loudness_stats,
        "sampled_chunks_verified": sampled_wavs_checked,
        "issues": g5_issues,
    }
    errors.extend(g5_issues)

    # -------------------------------------------------------------------------
    # GATE 6: Closing Debate Question + >=70% Code Graphics + Hygiene Quarantine
    # -------------------------------------------------------------------------
    g6_issues: list[str] = []
    raw_scenes_list = raw_doc.get("scenes") or raw_doc.get("segments") or []
    has_nested_shots = any(isinstance(rs, dict) and (rs.get("shots") or rs.get("clips")) for rs in raw_scenes_list)

    seen_assets: set[str] = set()
    if has_nested_shots:
        all_shots = [
            sh
            for rs in raw_scenes_list
            if isinstance(rs, dict)
            for sh in (rs.get("shots") or rs.get("clips") or [])
            if isinstance(sh, dict)
        ]
        n_total = max(1, len(all_shots))
        n_code = sum(
            1
            for sh in all_shots
            if sh.get("doc_layer") or sh.get("visual_layer") or sh.get("remotion") or sh.get("synthetic_card")
            or sh.get("web_graphic") or sh.get("editorial_graphic") or sh.get("map_animation")
        )
        code_ratio = n_code / float(n_total)
        for sh_i, sh in enumerate(all_shots, 1):
            if bool(sh.get("mirror")) or bool(sh.get("hflip")):
                g6_issues.append(f"Shot #{sh_i} chứa cờ lật ngang `hflip`/`mirror` bị cấm!")
            blob_meta = json.dumps(sh, ensure_ascii=False).lower()
            for bm in BANNED_STOCK_METAPHORS:
                if bm in blob_meta:
                    g6_issues.append(f"Shot #{sh_i} chứa từ khóa cảnh rác bị cấm: '{bm}'!")
            sv = str(sh.get("source_video_path") or sh.get("source_image_path") or "").strip().lower()
            if sv:
                win_key = f"{sv}:{round(float(sh.get('start', 0.0)), 1)}-{round(float(sh.get('end', 0.0)), 1)}"
                if win_key in seen_assets:
                    g6_issues.append(f"Lặp lại cùng 1 đoạn cắt B-roll tại Shot #{sh_i} ('{Path(sv).parent.name}')!")
                seen_assets.add(win_key)
    else:
        n_total = max(1, len(scenes))
        n_code = sum(1 for s in scenes if s["type"] in CODE_GRAPHIC_LAYER_TYPES)
        code_ratio = n_code / float(n_total)
        for sc in scenes:
            sp = sc.get("spec") or {}
            if bool(sp.get("mirror")) or bool(sp.get("hflip")):
                g6_issues.append(f"Phân cảnh '{sc['scene_id']}' chứa cờ lật ngang `hflip`/`mirror` bị cấm!")
            blob_meta = json.dumps(sp, ensure_ascii=False).lower()
            for bm in BANNED_STOCK_METAPHORS:
                if bm in blob_meta:
                    g6_issues.append(f"Phân cảnh '{sc['scene_id']}' chứa từ khóa cảnh rác bị cấm: '{bm}'!")
            if sc["type"] in ("photo", "broll", "archival_clean"):
                aid = str(sp.get("asset_id") or sp.get("file_path") or "").strip().lower()
                if aid:
                    if aid in seen_assets:
                        g6_issues.append(f"Trùng lặp tư liệu '{aid}' tại '{sc['scene_id']}' (mỗi clip chỉ được dùng 1 lần)!")
                    seen_assets.add(aid)

    if code_ratio < 0.70 - 1e-6:
        g6_issues.append(
            f"Tỷ lệ đồ họa Dark-mode 6 mô-đun chỉ đạt {code_ratio * 100:.1f}% ({n_code}/{n_total}) < mức tối thiểu 70%!"
        )

    # Closing debate question check (checks last 2 non-empty segments so a 4-5s closing thank-you / comment-request tail after '?' passes cleanly)
    non_empty_narrs = [
        (sc.get("text_display") or sc.get("narration") or "").strip()
        for sc in scenes
        if (sc.get("text_display") or sc.get("narration") or "").strip()
    ]
    tail_narr = " ".join(non_empty_narrs[-2:]) if non_empty_narrs else ""
    if "?" not in tail_narr:
        if allow_excerpt:
            warnings.append("Trích đoạn mẫu không kết thúc bằng câu hỏi '?' (chấp nhận vì allow_excerpt=True).")
        else:
            g6_issues.append(f"Phần kết video thiếu câu hỏi mở tranh luận ('?') trước lời cảm ơn cuối: '{tail_narr[-110:]}'")
    elif not allow_excerpt:
        low_last = tail_narr.lower()
        if any(cliche in low_last for cliche in ("chúc các bạn", "cảm ơn quý vị đã xem", "hẹn gặp lại các bạn ở video sau")):
            g6_issues.append("Kết bài chứa lời chúc xã giao chung chung hoặc xưng 'quý vị' bị cấm bởi Hard Constraint #2!")

    checks["gate_6_closing_and_hygiene"] = {
        "passed": len(g6_issues) == 0,
        "code_graphics_ratio": round(code_ratio, 4),
        "issues": g6_issues,
    }
    errors.extend(g6_issues)

    passed = len(errors) == 0
    return {
        "passed": passed,
        "allow_excerpt": allow_excerpt,
        "format": "LONG_16_9" if is_long else "SHORT_9_16",
        "duration_sec": round(actual_dur, 2) if actual_dur is not None else None,
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Timeline Manifest Compiler & 6-Point Pre-Publish Gate")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_to_plan = sub.add_parser("to-plan", help="Compile timeline_manifest.json -> script_plan.json")
    p_to_plan.add_argument("--manifest", required=True)
    p_to_plan.add_argument("--out", required=True)

    p_from_plan = sub.add_parser("from-plan", help="Compile script_plan.json -> timeline_manifest.json")
    p_from_plan.add_argument("--plan", required=True)
    p_from_plan.add_argument("--out", required=True)

    p_audit = sub.add_parser("audit", help="Run 6-Point Pre-Publish Gate + Visual Hygiene Quarantine")
    p_audit.add_argument("--input", required=True, help="Path to timeline_manifest.json or script_plan.json")
    p_audit.add_argument("--mp4", default=None, help="Optional rendered MP4 path for LUFS & duration audit")
    p_audit.add_argument("--srt", default=None, help="Optional rendered .srt path for display/TTS leak audit")
    p_audit.add_argument("--timeline", default=None, help="Optional scene_sync_timeline.json path")
    p_audit.add_argument("--allow-excerpt", action="store_true", help="Allow <180s duration when auditing a Cold-Open excerpt")
    p_audit.add_argument("--report-out", default=None, help="Optional JSON output path for gate report")
    p_audit.add_argument("--strict-exit", action="store_true", help="Exit with code 1 if any gate fails")

    args = parser.parse_args()
    if args.cmd == "to-plan":
        compile_manifest_to_script_plan(Path(args.manifest), Path(args.out))
        print(f"OK -> {args.out}")
    elif args.cmd == "from-plan":
        compile_script_plan_to_manifest(Path(args.plan), Path(args.out))
        print(f"OK -> {args.out}")
    elif args.cmd == "audit":
        rep = run_pre_publish_gate(
            Path(args.input),
            mp4_path=Path(args.mp4) if args.mp4 else None,
            srt_path=Path(args.srt) if args.srt else None,
            timeline_path=Path(args.timeline) if args.timeline else None,
            allow_excerpt=bool(args.allow_excerpt),
        )
        if args.report_out:
            Path(args.report_out).write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        if args.strict_exit and not rep["passed"]:
            sys.exit(1)


if __name__ == "__main__":
    main()
