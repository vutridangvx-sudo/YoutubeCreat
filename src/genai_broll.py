#!/usr/bin/env python3
"""
Generative AI B-Roll Bridge (`genai_broll.py`) — ComfyUI + Wan2.1-VACE Client

Connects `social-video-pipeline` to a local or remote/Colab ComfyUI server running
`ali-vilab/VACE` (`WanVaceToVideo`) for:
  - `generate`: Text-to-Video synthetic B-roll (`vace_t2v_1.3b.json`)
  - `edit-video`: Video-to-Video AI editing (`vace_v2v_edit.json`)

Non-bypassable safeguards:
  1. Vietnam Map Sovereignty Gate (`AGENTS.md` / Nghị định 14/2022/NĐ-CP):
     HARD BLOCKS any prompt asking AI to draw Vietnam, East Sea, Southeast Asia,
     Asia, or World maps, or nine-dash / illegal geographic terms.
  2. Project Source Isolation (`project_isolation.py`):
     Writes output strictly under `<episode_root>/sources/genai_<slot>/raw_video.mp4`
     with a complete `manifest.json` (`source_type: "genai_vace"`, `ai_generated: true`).
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import re
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
WORKFLOWS_DIR = ROOT_DIR / "assets" / "workflows"
DEFAULT_SERVER_URL = "http://127.0.0.1:8188"
DEFAULT_NEGATIVE_PROMPT = (
    "blurry, watermark, text overlay, subtitles, logo, distorted anatomy, low quality, artifacts"
)

_MAP_KEYWORD_RE = re.compile(
    r"(?:\bbản đồ\b|\blược đồ\b|\bmap\b|\batlas\b|\bcartograph|\bgeopolit[^\n]{0,20}map|\bglobe\b)",
    flags=re.IGNORECASE | re.UNICODE,
)
_REGION_KEYWORD_RE = re.compile(
    r"(?:\bviệt nam\b|\bvietnam\b|\bvnm\b|\bbiển đông\b|\bsouth china sea\b|\beast sea\b|"
    r"\bđông nam á\b|\bsoutheast asia\b|\basean\b|\bchâu á\b|\basia\b|\bđông dương\b|"
    r"\bindochina\b|\bthế giới\b|\bworld\b|\bhoàng sa\b|\btrường sa\b|\bparacel\b|\bspratly\b)",
    flags=re.IGNORECASE | re.UNICODE,
)
_BANNED_SOVEREIGNTY_RE = re.compile(
    r"(?:\bđường lưỡi bò\b|\bđường chín đoạn\b|\bđường chữ u\b|\bnine[\s-]?dash\b|"
    r"\bu[\s-]?shaped line\b|\bxisha\b|\bnansha\b|\btam sa\b|\btây sa\b|\bnam sa\b)",
    flags=re.IGNORECASE | re.UNICODE,
)


def validate_genai_prompt_safety(prompt: str, target_market: str = "vi") -> None:
    """
    HARD BLOCKS Generative AI prompts that violate Vietnam map sovereignty rules
    in AGENTS.md / NĐ 14/2022/NĐ-CP for Vietnam-market channels (`target_market == "vi"`).
    Waives the VN sovereignty prompt block for foreign target markets.
    Raises `ValueError` on violation.
    """
    text = (prompt or "").strip()
    if not text:
        raise ValueError("Prompt không được để trống.")

    mkt = (target_market or "vi").strip().lower().split("-")[0]
    if mkt != "vi":
        return

    if _BANNED_SOVEREIGNTY_RE.search(text):
        raise ValueError(
            "BLOCKED [Map Sovereignty]: Prompt chứa từ khóa vi phạm chủ quyền lãnh thổ Việt Nam "
            "(đường lưỡi bò / chín đoạn / Tam Sa / Xisha / Nansha). Bị cấm tuyệt đối!"
        )

    if _MAP_KEYWORD_RE.search(text) and _REGION_KEYWORD_RE.search(text):
        raise ValueError(
            "BLOCKED [Map Sovereignty]: Cấm tuyệt đối dùng AI tạo sinh (VACE/ComfyUI) để tự vẽ bản đồ "
            "Việt Nam / Biển Đông / Đông Nam Á / Châu Á / Thế giới! "
            "Hãy dùng engine bản đồ vector nội bộ (`src/map_animator.py` hoặc `src/doc_renderer.py`) "
            "để đảm bảo đầy đủ Quần đảo Hoàng Sa & Trường Sa."
        )

    if _MAP_KEYWORD_RE.search(text):
        raise ValueError(
            "BLOCKED [Map Sovereignty]: Không dùng AI video generation để vẽ bản đồ; "
            "hãy dùng `src/map_animator.py` hoặc `src/doc_renderer.py` cho mọi cảnh bản đồ."
        )


def _get_server_url(server_url: str | None = None) -> str:
    url = (server_url or os.environ.get("COMFYUI_SERVER_URL") or DEFAULT_SERVER_URL).strip()
    return url.rstrip("/")


def check_server_health(
    server_url: str | None = None,
    model_variant: str = "1.3b",
    timeout: float = 5.0,
) -> dict[str, Any]:
    """
    Probes ComfyUI `/system_stats` and `/object_info` without crashing when offline.
    Reports VRAM and warns if local VRAM < 10GB when selecting a 14B workflow.
    """
    base = _get_server_url(server_url)
    report: dict[str, Any] = {
        "server_url": base,
        "reachable": False,
        "vram_total_mib": 0,
        "vram_free_mib": 0,
        "gpu_name": "",
        "vace_node_ready": False,
        "vhs_combine_ready": False,
        "warnings": [],
        "error": "",
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            r_stats = client.get(f"{base}/system_stats")
            r_stats.raise_for_status()
            stats = r_stats.json()
            report["reachable"] = True
            devices = stats.get("devices") or []
            if devices:
                dev0 = devices[0]
                report["gpu_name"] = str(dev0.get("name") or "")
                vram_tot_bytes = int(dev0.get("vram_total") or 0)
                vram_free_bytes = int(dev0.get("vram_free") or 0)
                report["vram_total_mib"] = round(vram_tot_bytes / (1024 * 1024), 1)
                report["vram_free_mib"] = round(vram_free_bytes / (1024 * 1024), 1)
                if report["vram_total_mib"] > 0 and report["vram_total_mib"] < 10240 and "14b" in model_variant.lower():
                    report["warnings"].append(
                        f"VRAM GPU chỉ có {report['vram_total_mib']} MiB (<10GB) — không đủ chạy Wan-VACE-14B; "
                        f"hãy dùng `vace_t2v_1.3b.json` (fp8) hoặc trỏ `--server` sang Colab/GPU >= 24GB."
                    )

            r_obj = client.get(f"{base}/object_info/WanVaceToVideo")
            if r_obj.status_code == 200 and "WanVaceToVideo" in (r_obj.text or ""):
                report["vace_node_ready"] = True
            else:
                report["warnings"].append("Thiếu node `WanVaceToVideo` trên ComfyUI server.")

            r_vhs = client.get(f"{base}/object_info/VHS_VideoCombine")
            if r_vhs.status_code == 200 and "VHS_VideoCombine" in (r_vhs.text or ""):
                report["vhs_combine_ready"] = True
            else:
                report["warnings"].append("Thiếu node `VHS_VideoCombine` (ComfyUI-VideoHelperSuite).")
    except Exception as exc:
        report["error"] = str(exc)
    return report


def _probe_video(video_path: Path) -> dict[str, Any]:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        return {"duration_sec": 0.0, "width": 0, "height": 0, "has_audio": False, "aspect": "landscape"}
    data = json.loads(res.stdout)
    streams = data.get("streams", [])
    vs = next((s for s in streams if s.get("codec_type") == "video"), {})
    as_ = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float(data.get("format", {}).get("duration") or vs.get("duration") or 0.0)
    w = int(vs.get("width") or 0)
    h = int(vs.get("height") or 0)
    return {
        "duration_sec": round(dur, 2),
        "width": w,
        "height": h,
        "has_audio": as_ is not None,
        "aspect": "vertical" if h >= w else "landscape",
    }


def _inject_workflow_params(
    template: dict[str, Any],
    *,
    prompt: str,
    negative_prompt: str,
    width: int,
    height: int,
    length_frames: int,
    seed: int,
    uploaded_video_name: str | None = None,
) -> dict[str, Any]:
    wf = copy.deepcopy(template)
    for node in wf.values():
        if not isinstance(node, dict):
            continue
        cls_name = str(node.get("class_type") or "")
        inputs = node.get("inputs") or {}
        title = str((node.get("_meta") or {}).get("title") or "").lower()

        if cls_name == "CLIPTextEncode":
            txt_val = str(inputs.get("text") or "")
            if "__POSITIVE_PROMPT__" in txt_val or "positive" in title:
                inputs["text"] = prompt
            elif "__NEGATIVE_PROMPT__" in txt_val or "negative" in title:
                inputs["text"] = negative_prompt
        elif cls_name == "WanVaceToVideo":
            inputs["width"] = int(width)
            inputs["height"] = int(height)
            inputs["length"] = int(length_frames)
        elif cls_name == "KSampler":
            inputs["seed"] = int(seed)
        elif cls_name == "VHS_LoadVideo" and uploaded_video_name:
            inputs["video"] = uploaded_video_name
            inputs["custom_width"] = int(width)
            inputs["custom_height"] = int(height)
            inputs["frame_load_cap"] = int(length_frames)
    return wf


def _extract_output_video_info(history_entry: dict[str, Any]) -> dict[str, str] | None:
    outputs = history_entry.get("outputs") or {}
    for node_out in outputs.values():
        if not isinstance(node_out, dict):
            continue
        for key in ("gifs", "videos", "images"):
            items = node_out.get(key)
            if isinstance(items, list):
                for it in items:
                    fn = str(it.get("filename") or "")
                    if fn.lower().endswith((".mp4", ".mov", ".webm")):
                        return {
                            "filename": fn,
                            "subfolder": str(it.get("subfolder") or ""),
                            "type": str(it.get("type") or "output"),
                        }
    return None


def submit_vace_job(
    *,
    prompt: str,
    run_dir: Path,
    slot: str = "broll",
    workflow_path: Path | None = None,
    input_video: Path | None = None,
    negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
    width: int = 832,
    height: int = 480,
    duration_sec: float = 5.0,
    fps: int = 16,
    seed: int | None = None,
    server_url: str | None = None,
    poll_interval_sec: float = 2.0,
    max_wait_sec: float = 900.0,
) -> dict[str, Any]:
    """
    Submits a VACE T2V or V2V job to ComfyUI, downloads the resulting MP4 into
    `<episode_root>/sources/genai_<slot>/raw_video.mp4`, extracts scene keyframes,
    and writes an isolation-compliant `manifest.json`.
    """
    from project_isolation import check_media_path_in_episode, resolve_episode_root

    validate_genai_prompt_safety(prompt)

    rd = Path(run_dir).resolve()
    episode_root = resolve_episode_root(rd)
    episode_slug = episode_root.name

    clean_slot = re.sub(r"[^a-zA-Z0-9_-]", "_", (slot or "broll").strip()) or "broll"
    if not clean_slot.startswith("genai_"):
        clean_slot = f"genai_{clean_slot}"

    out_dir = episode_root / "sources" / clean_slot
    out_dir.mkdir(parents=True, exist_ok=True)
    target_video = out_dir / "raw_video.mp4"

    if input_video is not None:
        in_p = Path(input_video).resolve()
        if not in_p.exists():
            raise FileNotFoundError(f"Input video not found: {in_p}")
        ok_iso, iso_reason = check_media_path_in_episode(in_p, episode_root, allow_shared_assets=False)
        if not ok_iso:
            raise RuntimeError(f"[genai_broll] BLOCKED cross-project input video: {iso_reason}")
        default_wf = WORKFLOWS_DIR / "vace_v2v_edit.json"
    else:
        default_wf = WORKFLOWS_DIR / "vace_t2v_1.3b.json"

    wf_file = Path(workflow_path).resolve() if workflow_path else default_wf
    if not wf_file.exists():
        raise FileNotFoundError(f"Workflow template not found: {wf_file}")

    template = json.loads(wf_file.read_text(encoding="utf-8"))
    base_url = _get_server_url(server_url)
    health = check_server_health(base_url)
    if not health["reachable"]:
        raise RuntimeError(
            f"[genai_broll] ComfyUI server unreachable at {base_url}: {health['error']}. "
            f"Hãy khởi động ComfyUI hoặc truyền `--server <url>` / biến `COMFYUI_SERVER_URL`."
        )

    length_frames = max(17, int(round(max(1.0, float(duration_sec)) * max(8, int(fps)))) + 1)
    used_seed = int(seed) if seed is not None else random.randint(1, 2_147_483_647)

    with httpx.Client(timeout=60.0) as client:
        uploaded_name: str | None = None
        if input_video is not None:
            in_p = Path(input_video).resolve()
            with open(in_p, "rb") as fh:
                up_res = client.post(
                    f"{base_url}/upload/image",
                    files={"image": (in_p.name, fh, "video/mp4")},
                    data={"overwrite": "true"},
                )
            up_res.raise_for_status()
            up_data = up_res.json()
            uploaded_name = str(up_data.get("name") or in_p.name)

        wf_payload = _inject_workflow_params(
            template,
            prompt=prompt.strip(),
            negative_prompt=negative_prompt.strip(),
            width=int(width),
            height=int(height),
            length_frames=length_frames,
            seed=used_seed,
            uploaded_video_name=uploaded_name,
        )
        post_res = client.post(f"{base_url}/prompt", json={"prompt": wf_payload})
        post_res.raise_for_status()
        prompt_id = str((post_res.json() or {}).get("prompt_id") or "")
        if not prompt_id:
            raise RuntimeError(f"[genai_broll] ComfyUI did not return prompt_id: {post_res.text}")

        deadline = time.monotonic() + float(max_wait_sec)
        vid_info: dict[str, str] | None = None
        while time.monotonic() < deadline:
            hist_res = client.get(f"{base_url}/history/{prompt_id}")
            if hist_res.status_code == 200:
                hist_json = hist_res.json() or {}
                entry = hist_json.get(prompt_id)
                if isinstance(entry, dict):
                    status_obj = entry.get("status") or {}
                    if status_obj.get("status_str") == "error":
                        raise RuntimeError(f"[genai_broll] ComfyUI execution error: {json.dumps(status_obj)}")
                    vid_info = _extract_output_video_info(entry)
                    if vid_info:
                        break
            time.sleep(float(poll_interval_sec))

        if not vid_info:
            raise TimeoutError(f"[genai_broll] Timed out waiting for prompt_id={prompt_id} after {max_wait_sec}s")

        dl_res = client.get(
            f"{base_url}/view",
            params={
                "filename": vid_info["filename"],
                "subfolder": vid_info["subfolder"],
                "type": vid_info["type"],
            },
            timeout=120.0,
        )
        dl_res.raise_for_status()
        tmp_vid = target_video.with_name(f".{target_video.name}.tmp.{os.getpid()}")
        tmp_vid.write_bytes(dl_res.content)
        os.replace(tmp_vid, target_video)

    media_props = _probe_video(target_video)
    scene_frames: list[dict[str, Any]] = []
    detected_scenes: list[dict[str, Any]] = []
    try:
        from smart_editor import extract_scene_aware_keyframes

        scene_frames, detected_scenes = extract_scene_aware_keyframes(
            target_video,
            float(media_props["duration_sec"]),
            out_dir / "frames",
            max_frames=6,
        )
    except Exception:
        pass

    canonical_id = f"genai:{episode_slug}/{clean_slot}"
    manifest = {
        "source_type": "genai_vace",
        "canonical_source_id": canonical_id,
        "original_url": canonical_id,
        "ai_generated": True,
        "title": f"GenAI VACE ({clean_slot}): {prompt.strip()[:80]}",
        "description": prompt.strip(),
        "prompt": prompt.strip(),
        "negative_prompt": negative_prompt.strip(),
        "workflow": wf_file.name,
        "server_url": base_url,
        "width": int(media_props["width"] or width),
        "height": int(media_props["height"] or height),
        "duration_sec": float(media_props["duration_sec"]),
        "seed": used_seed,
        "video_path": str(target_video.resolve()),
        "media": media_props,
        "keyframes": scene_frames,
        "scenes": detected_scenes,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="ComfyUI Wan-VACE Generative AI B-Roll Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_health = sub.add_parser("health", help="Check ComfyUI server reachability, VRAM, and VACE nodes")
    p_health.add_argument("--server", default="", help="ComfyUI server URL (default: COMFYUI_SERVER_URL or http://127.0.0.1:8188)")
    p_health.add_argument("--model-variant", default="1.3b", choices=["1.3b", "14b"])

    p_val = sub.add_parser("validate-prompt", help="Validate prompt against Vietnam map sovereignty rules")
    p_val.add_argument("--prompt", required=True)

    p_gen = sub.add_parser("generate", help="Generate synthetic T2V B-roll via Wan-VACE into episode sources/")
    p_gen.add_argument("--prompt", required=True)
    p_gen.add_argument("--run-dir", required=True)
    p_gen.add_argument("--slot", default="broll")
    p_gen.add_argument("--negative-prompt", default=DEFAULT_NEGATIVE_PROMPT)
    p_gen.add_argument("--width", type=int, default=832)
    p_gen.add_argument("--height", type=int, default=480)
    p_gen.add_argument("--duration", type=float, default=5.0)
    p_gen.add_argument("--seed", type=int, default=None)
    p_gen.add_argument("--workflow", default="")
    p_gen.add_argument("--server", default="")

    p_edit = sub.add_parser("edit-video", help="Edit existing episode clip via Wan-VACE V2V")
    p_edit.add_argument("--prompt", required=True)
    p_edit.add_argument("--input-video", required=True)
    p_edit.add_argument("--run-dir", required=True)
    p_edit.add_argument("--slot", default="v2v_edit")
    p_edit.add_argument("--negative-prompt", default=DEFAULT_NEGATIVE_PROMPT)
    p_edit.add_argument("--width", type=int, default=832)
    p_edit.add_argument("--height", type=int, default=480)
    p_edit.add_argument("--duration", type=float, default=5.0)
    p_edit.add_argument("--seed", type=int, default=None)
    p_edit.add_argument("--workflow", default="")
    p_edit.add_argument("--server", default="")

    args = parser.parse_args()
    if args.cmd == "health":
        rep = check_server_health(args.server or None, model_variant=args.model_variant)
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "validate-prompt":
        try:
            validate_genai_prompt_safety(args.prompt)
            print(json.dumps({"safe": True, "prompt": args.prompt}, ensure_ascii=False, indent=2))
        except ValueError as exc:
            print(json.dumps({"safe": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            raise SystemExit(2)
    elif args.cmd == "generate":
        res = submit_vace_job(
            prompt=args.prompt,
            run_dir=Path(args.run_dir),
            slot=args.slot,
            workflow_path=Path(args.workflow) if args.workflow else None,
            negative_prompt=args.negative_prompt,
            width=args.width,
            height=args.height,
            duration_sec=args.duration,
            seed=args.seed,
            server_url=args.server or None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "edit-video":
        res = submit_vace_job(
            prompt=args.prompt,
            run_dir=Path(args.run_dir),
            slot=args.slot,
            workflow_path=Path(args.workflow) if args.workflow else None,
            input_video=Path(args.input_video),
            negative_prompt=args.negative_prompt,
            width=args.width,
            height=args.height,
            duration_sec=args.duration,
            seed=args.seed,
            server_url=args.server or None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
