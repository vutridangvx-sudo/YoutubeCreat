#!/usr/bin/env python3
"""
Stage 4: Multi-Track CapCut Desktop Draft Deployer
Uses VectCutAPI's Python environment (`C:/Users/admin/tools/VectCutAPI/.venv/Scripts/python.exe`)
to assemble a real editable CapCut Desktop draft with separate tracks:
  - Main Video Track (`clean_visual_9x16.mp4`)
  - Vietnamese Voiceover Track (`voiceover.mp3`)
  - Top Hook Banner Text Track (`hook_banner`)
  - Editable Horizontal Vietnamese Subtitles (`subtitles.srt`, vertical=False, alpha=1.0)
And registers the draft in CapCut's `root_meta_info.json` so it appears #1 on CapCut Home!
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

VECTCUT_DIR = os.environ.get(
    "VECTCUT_DIR",
    r"C:\Users\admin\tools\VectCutAPI" if os.name == "nt" else str(Path.home() / "tools" / "VectCutAPI"),
)
if VECTCUT_DIR not in sys.path:
    sys.path.insert(0, VECTCUT_DIR)

import re
from add_audio_track import add_audio_track  # type: ignore
from add_text_impl import add_text_impl  # type: ignore
from add_video_keyframe_impl import add_video_keyframe_impl  # type: ignore
from add_video_track import add_video_track  # type: ignore
from cli import register_draft  # type: ignore
from create_draft import create_draft  # type: ignore
from save_draft_impl import save_draft_impl  # type: ignore


def parse_srt_cues(srt_path: str) -> list[dict]:
    raw = Path(srt_path).read_text(encoding="utf-8-sig")
    blocks = re.split(r"\n\s*\n", raw.strip())
    cues: list[dict] = []
    ts_re = re.compile(
        r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)"
    )
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = ts_re.search(lines[0])
        text_start_idx = 1
        if not m and len(lines) >= 3:
            m = ts_re.search(lines[1])
            text_start_idx = 2
        if not m:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        txt = " ".join(lines[text_start_idx:]).strip()
        if txt and end > start:
            cues.append({"start": start, "end": end, "text": txt})
    return cues


def check_capcut_running() -> bool:
    try:
        import psutil  # type: ignore

        for proc in psutil.process_iter(["name"]):
            name = (proc.info.get("name") or "").lower()
            if "capcut" in name:
                return True
    except Exception:
        pass
    return False


def deploy_to_capcut(run_dir: Path) -> dict:
    plan_path = run_dir / "script_plan.json"
    build_path = run_dir / "build_result.json"
    if not plan_path.exists() or not build_path.exists():
        raise FileNotFoundError("Missing script_plan.json or build_result.json in run_dir")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    build = json.loads(build_path.read_text(encoding="utf-8"))

    # Project Isolation Firewall before deploying CapCut Desktop draft
    src_dir_self = str(Path(__file__).resolve().parent)
    if src_dir_self not in sys.path:
        sys.path.insert(0, src_dir_self)
    from project_isolation import (
        check_media_path_in_episode,
        enforce_project_source_isolation,
        resolve_episode_root,
    )

    enforce_project_source_isolation(plan, plan_path, context_label="capcut_deployer")
    ep_root = resolve_episode_root(run_dir)
    for key in ("clean_visual_path", "voiceover_path", "bgm_path", "field_sfx_path", "srt_path"):
        val = (build.get(key) or "").strip()
        if val:
            ok_b, reason_b = check_media_path_in_episode(Path(val), ep_root, allow_shared_assets=False)
            if not ok_b:
                raise RuntimeError(f"[capcut_deployer] BLOCKED cross-project build asset '{key}': {reason_b}")

    project_name = plan.get("project_name") or run_dir.name
    duration = float(build["duration_sec"])
    hook_banner = (plan.get("hook_banner") or "").strip()
    brand_tag = (build.get("brand_tag") or plan.get("brand_tag") or "").strip()
    canvas_w = int(build.get("canvas_width") or (1920 if (plan.get("video_format") == "long_16x9") else 1080))
    canvas_h = int(build.get("canvas_height") or (1080 if (plan.get("video_format") == "long_16x9") else 1920))
    is_long_16x9 = canvas_w > canvas_h

    if check_capcut_running():
        print(
            "WARNING: CapCut Desktop is currently open. Close CapCut before saving if auto-save overwrites root_meta_info.json."
        )

    # 1. Create 1080x1920 (Short) or 1920x1080 (Long) draft
    script, draft_id = create_draft(width=canvas_w, height=canvas_h)

    # 2. Add visual track + dynamic breathing keyframe zoom (capcut-director / vectcut-api)
    add_video_track(
        video_url=build["clean_visual_path"],
        draft_id=draft_id,
        start=0,
        end=duration,
        target_start=0,
        width=canvas_w,
        height=canvas_h,
        track_name="main_video",
        volume=0.0,
    )
    kf_times: list[float] = []
    kf_vals: list[str] = []
    kf_props: list[str] = []
    t_cursor = 0.0
    step_idx = 0
    while t_cursor < max(1.0, duration - 0.5):
        kf_times.append(round(t_cursor, 2))
        kf_vals.append("1.0" if step_idx % 2 == 0 else "1.06")
        kf_props.append("uniform_scale")
        t_cursor += 5.5
        step_idx += 1
    if len(kf_times) >= 2:
        try:
            add_video_keyframe_impl(
                draft_id=draft_id,
                track_name="main_video",
                property_types=kf_props,
                times=kf_times,
                values=kf_vals,
            )
        except Exception as exc:
            print(f"Note: Keyframe zoom skipped: {exc}")

    # 3. Add Vietnamese voiceover track + separate Copyright-Free Ambience BGM track
    add_audio_track(
        audio_url=build["voiceover_path"],
        draft_id=draft_id,
        start=0,
        end=duration,
        target_start=0,
        volume=1.0,
        track_name="voiceover_vi",
        width=canvas_w,
        height=canvas_h,
    )
    bgm_path = (build.get("bgm_path") or "").strip()
    if bgm_path and Path(bgm_path).exists():
        add_audio_track(
            audio_url=bgm_path,
            draft_id=draft_id,
            start=0,
            end=duration,
            target_start=0,
            volume=0.18,
            track_name="bgm_ambience",
            width=canvas_w,
            height=canvas_h,
        )
    field_sfx_path = (build.get("field_sfx_path") or "").strip()
    if field_sfx_path and Path(field_sfx_path).exists():
        add_audio_track(
            audio_url=field_sfx_path,
            draft_id=draft_id,
            start=0,
            end=duration,
            target_start=0,
            volume=0.38,
            track_name="field_sfx_real",
            width=canvas_w,
            height=canvas_h,
        )

    # 4. Add Channel Brand Watermark Track (full duration) + Top Hook Banner text (first 4.5s)
    clean_kinetic = bool(plan.get("clean_kinetic_style", False))
    if brand_tag and not clean_kinetic:
        add_text_impl(
            text=brand_tag,
            start=0.0,
            end=duration,
            draft_id=draft_id,
            font_size=4.8 if is_long_16x9 else 5.8,
            bold=True,
            font_color="#FFFFFF",
            border_color="#000000",
            border_width=6.0,
            font_alpha=0.78,
            shadow_enabled=True,
            transform_x=0.76 if is_long_16x9 else 0.58,
            transform_y=0.88 if is_long_16x9 else 0.86,
            track_name="brand_tag",
            width=canvas_w,
            height=canvas_h,
        )

    if hook_banner and bool(plan.get("show_hook_banner", False)):
        add_text_impl(
            text=hook_banner.upper(),
            start=0.0,
            end=min(duration, 4.0),
            draft_id=draft_id,
            font_size=9.5,
            bold=True,
            font_color="#FFFFFF",
            background_color="#D61818",
            background_alpha=0.9,
            background_round_radius=0.35,
            shadow_enabled=True,
            transform_y=0.72,
            track_name="hook_banner",
            width=canvas_w,
            height=canvas_h,
        )

    for co in ([] if clean_kinetic else (build.get("callouts") or plan.get("callouts") or [])):
        c_txt = (co.get("text") or "").strip()
        c_st = float(co.get("start", 0.0))
        c_en = min(duration, float(co.get("end", c_st + 3.5)))
        if c_txt and c_en > c_st:
            add_text_impl(
                text=c_txt.upper(),
                start=c_st,
                end=c_en,
                draft_id=draft_id,
                font_size=7.4 if is_long_16x9 else 8.8,
                bold=True,
                font_color="#AAFF38",
                background_color="#101812",
                background_alpha=0.78,
                background_round_radius=0.28,
                shadow_enabled=True,
                transform_y=0.78 if is_long_16x9 else 0.58,
                track_name="callouts_vi",
                width=canvas_w,
                height=canvas_h,
            )

    # 5. Add Clean White Editable Subtitles (skipped in VEXR clean / no-bottom-subtitle mode)
    burn_subtitles = bool(build.get("burn_subtitles", plan.get("burn_subtitles", True)))
    if burn_subtitles:
        cues = parse_srt_cues(build["srt_path"])
        for cue in cues:
            has_num = bool(re.search(r"\d", cue["text"]))
            add_text_impl(
                text=cue["text"],
                start=cue["start"],
                end=cue["end"],
                draft_id=draft_id,
                font_size=7.0 if is_long_16x9 else 8.8,
                bold=True,
                font_color="#FFEA00" if has_num else "#FFFFFF",
                border_color="#000000",
                border_width=10.0 if is_long_16x9 else 13.0,
                border_alpha=1.0,
                vertical=False,
                font_alpha=1.0,
                shadow_enabled=True,
                transform_y=-0.78 if is_long_16x9 else (-0.42 if clean_kinetic else -0.54),
                track_name="subtitles_vi",
                width=canvas_w,
                height=canvas_h,
            )

    # 6. Save and deploy into CapCut Drafts directory + register in root_meta_info.json
    staging_dir = str((run_dir / "_capcut_staging").resolve())
    os.makedirs(staging_dir, exist_ok=True)
    save_res = save_draft_impl(
        draft_id=draft_id,
        draft_folder=staging_dir,
        project_name=project_name,
        auto_deploy=True,
    )

    register_draft(project_name, draft_id.upper(), int(duration * 1_000_000))

    if sys.platform == "darwin":
        capcut_base = str(Path.home() / "Movies" / "CapCut" / "User Data" / "Projects" / "com.lveditor.draft")
    else:
        capcut_base = os.path.expandvars(r"%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft")
    capcut_draft_dir = os.path.join(capcut_base, project_name)
    out = {
        "success": bool(save_res.get("success")),
        "draft_id": draft_id,
        "project_name": project_name,
        "capcut_draft_path": capcut_draft_dir,
    }
    (run_dir / "capcut_result.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[SUCCESS] Deployed multi-track CapCut draft '{project_name}' -> {capcut_draft_dir}")
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="Deploy run outputs to CapCut Desktop Drafts")
    parser.add_argument("--run-dir", required=True, help="Run directory containing script_plan.json & build_result.json")
    args = parser.parse_args()

    deploy_to_capcut(Path(args.run_dir).resolve())


if __name__ == "__main__":
    main()
