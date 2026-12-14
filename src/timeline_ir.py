#!/usr/bin/env python3
"""
Engine-Agnostic Declarative Timeline IR & OpenTimelineIO (`.otio`) Exporter (`timeline_ir.py`)

Decouples editorial intent from any single rendering engine (FFmpeg, Remotion,
HyperFrames, WebCodecs, DaVinci Resolve, Premiere Pro, CapCut):
  1. `plan_to_timeline_ir(plan)` — Compiles `script_plan.json` into a clean,
     metadata-first Intermediate Representation with separated `template_payloads`
     (`props.json` pattern: fixed templates + compact JSON data payloads).
  2. `export_otio(plan, out_path, fps=30)` — Emits a schema-compliant
     OpenTimelineIO (`Timeline.1` / `Stack.1` / `Track.1` / `Clip.1`) JSON file
     with zero C++ binary dependencies, ready for DaVinci Resolve, Premiere Pro,
     Remotion OTIO, or custom FFmpeg/WebCodecs workers.
  3. `parse_otio(otio_path)` — Validates and reads back tracks, clips, markers,
     and duration statistics for round-trip verification.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _rational_time(seconds: float, rate: float = 30.0) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "RationalTime.1",
        "rate": float(rate),
        "value": round(float(seconds) * float(rate), 3),
    }


def _time_range(start_sec: float, duration_sec: float, rate: float = 30.0) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "start_time": _rational_time(start_sec, rate),
        "duration": _rational_time(max(0.033, duration_sec), rate),
    }


def _to_file_url(path_str: str) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    try:
        return p.resolve().as_uri()
    except Exception:
        return "file:///" + path_str.replace("\\", "/").lstrip("/")


def _detect_shot_engine_and_props(sh: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    """Classify a shot into (engine, template_name, compact_props_payload)."""
    if isinstance(sh.get("remotion"), dict) and sh["remotion"]:
        cfg = sh["remotion"]
        return "remotion", str(cfg.get("composition") or "KineticHeadline"), dict(cfg.get("props") or cfg)
    if isinstance(sh.get("hyperframes"), dict) and sh["hyperframes"]:
        cfg = sh["hyperframes"]
        return "hyperframes", str(cfg.get("template") or "editorial_overlay_card"), dict(cfg.get("props") or cfg)
    if isinstance(sh.get("kinetic_overlay"), dict) and sh["kinetic_overlay"]:
        ko = sh["kinetic_overlay"]
        mode = str(ko.get("mode") or ko.get("type") or "overlay")
        engine = "web_graphics" if mode in ("bar_chart", "line_chart", "sankey_flow", "donut_breakdown") else "overlay_engine"
        return engine, mode, dict(ko)
    if isinstance(sh.get("depth_parallax"), dict) and sh["depth_parallax"]:
        return "depth_parallax", str(sh["depth_parallax"].get("camera_move") or "push_in"), dict(sh["depth_parallax"])
    if isinstance(sh.get("local_i2v"), dict) and sh["local_i2v"]:
        return "local_i2v", str(sh["local_i2v"].get("model") or "wan2.2_q4_gguf"), dict(sh["local_i2v"])
    if sh.get("source_video_path"):
        return "ffmpeg_broll", "video_clip", {
            "source": str(sh["source_video_path"]),
            "in": float(sh.get("start") or 0.0),
            "out": float(sh["end"]) if sh.get("end") is not None else None,
            "crop_expr": str(sh.get("crop_expr") or ""),
        }
    if sh.get("source_image_path"):
        return "image_still", "archival_still", {
            "source": str(sh["source_image_path"]),
            "framing": str(sh.get("framing") or "ken_burns"),
        }
    return "graphic_card", "fallback_card", {"visual_verified": str(sh.get("visual_verified") or "")}


def plan_to_timeline_ir(plan: dict[str, Any], *, fps: int = 30) -> dict[str, Any]:
    """Compile `script_plan.json` into a clean, engine-agnostic Declarative Timeline IR."""
    v_fmt = str(plan.get("video_format") or "long_16x9").strip().lower()
    width, height = (1080, 1920) if "short" in v_fmt or "9x16" in v_fmt else (1920, 1080)
    scenes = plan.get("scenes") or []

    video_clips: list[dict[str, Any]] = []
    overlay_clips: list[dict[str, Any]] = []
    template_payloads: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []

    cursor_sec = 0.0
    for s_idx, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        narr = " ".join(str(sc.get("narration") or "").split())
        shots = [sh for sh in (sc.get("shots") or []) if isinstance(sh, dict)]
        scene_start = cursor_sec

        for sh_idx, sh in enumerate(shots, 1):
            st = float(sh.get("start") or 0.0)
            if sh.get("end") is not None:
                dur = max(0.5, float(sh["end"]) - st)
            else:
                dur = max(0.5, float(sh.get("duration_sec") or 3.0))

            engine, template, props = _detect_shot_engine_and_props(sh)
            clip_name = f"{sid}_shot_{sh_idx:02d}"

            video_clips.append(
                {
                    "id": clip_name,
                    "scene_id": sid,
                    "shot_index": sh_idx,
                    "engine": engine,
                    "template": template,
                    "timeline_start_sec": round(cursor_sec, 3),
                    "duration_sec": round(dur, 3),
                    "source_in_sec": round(st, 3),
                    "source_path": str(sh.get("source_video_path") or sh.get("source_image_path") or ""),
                    "spoken_anchor": str(sh.get("spoken_anchor") or ""),
                }
            )

            if engine not in ("ffmpeg_broll", "image_still"):
                template_payloads.append(
                    {
                        "id": clip_name,
                        "scene_id": sid,
                        "shot_index": sh_idx,
                        "engine": engine,
                        "template": template,
                        "timeline_start_sec": round(cursor_sec, 3),
                        "duration_sec": round(dur, 3),
                        "props": props,
                    }
                )

            if isinstance(sh.get("kinetic_overlay"), dict) and sh["kinetic_overlay"] and sh.get("source_video_path"):
                overlay_clips.append(
                    {
                        "id": f"{clip_name}_overlay",
                        "scene_id": sid,
                        "template": str(sh["kinetic_overlay"].get("mode") or "overlay"),
                        "timeline_start_sec": round(cursor_sec, 3),
                        "duration_sec": round(dur, 3),
                        "props": dict(sh["kinetic_overlay"]),
                    }
                )

            cursor_sec += dur

        markers.append(
            {
                "name": sid,
                "start_sec": round(scene_start, 3),
                "duration_sec": round(max(0.1, cursor_sec - scene_start), 3),
                "comment": narr[:140],
            }
        )

    return {
        "ir_version": "2026.1",
        "channel_id": str(plan.get("channel_id") or ""),
        "video_format": v_fmt,
        "resolution": {"width": width, "height": height},
        "fps": int(fps),
        "total_duration_sec": round(cursor_sec, 3),
        "tracks": {
            "video": video_clips,
            "overlays": overlay_clips,
        },
        "template_payloads": template_payloads,
        "scene_markers": markers,
    }


def ir_to_otio_dict(ir: dict[str, Any], *, timeline_name: str = "StudioTimeline") -> dict[str, Any]:
    """Convert canonical Timeline IR into official OpenTimelineIO JSON schema (`Timeline.1`)."""
    fps = float(ir.get("fps") or 30.0)
    video_children: list[dict[str, Any]] = []
    overlay_children: list[dict[str, Any]] = []

    for clip in ir.get("tracks", {}).get("video", []):
        src = str(clip.get("source_path") or "")
        if src:
            media_ref: dict[str, Any] = {
                "OTIO_SCHEMA": "ExternalReference.1",
                "metadata": {"engine": clip["engine"], "template": clip["template"]},
                "name": Path(src).name,
                "target_url": _to_file_url(src),
            }
        else:
            media_ref = {
                "OTIO_SCHEMA": "GeneratorReference.1",
                "generator_kind": f"{clip['engine']}:{clip['template']}",
                "metadata": {"engine": clip["engine"], "template": clip["template"]},
                "name": clip["id"],
                "parameters": {"scene_id": clip["scene_id"], "shot_index": clip["shot_index"]},
            }

        video_children.append(
            {
                "OTIO_SCHEMA": "Clip.1",
                "name": clip["id"],
                "source_range": _time_range(clip.get("source_in_sec", 0.0), clip["duration_sec"], fps),
                "media_reference": media_ref,
                "metadata": {
                    "studio_ir": {
                        "scene_id": clip["scene_id"],
                        "shot_index": clip["shot_index"],
                        "engine": clip["engine"],
                        "template": clip["template"],
                        "spoken_anchor": clip.get("spoken_anchor", ""),
                    }
                },
                "effects": [],
                "markers": [],
            }
        )

    for ov in ir.get("tracks", {}).get("overlays", []):
        overlay_children.append(
            {
                "OTIO_SCHEMA": "Clip.1",
                "name": ov["id"],
                "source_range": _time_range(0.0, ov["duration_sec"], fps),
                "media_reference": {
                    "OTIO_SCHEMA": "GeneratorReference.1",
                    "generator_kind": f"overlay:{ov['template']}",
                    "name": ov["id"],
                    "parameters": ov.get("props") or {},
                    "metadata": {},
                },
                "metadata": {"timeline_start_sec": ov["timeline_start_sec"]},
                "effects": [],
                "markers": [],
            }
        )

    otio_markers = [
        {
            "OTIO_SCHEMA": "Marker.1",
            "name": m["name"],
            "color": "CYAN",
            "marked_range": _time_range(m["start_sec"], m["duration_sec"], fps),
            "metadata": {"comment": m.get("comment", "")},
        }
        for m in ir.get("scene_markers", [])
    ]

    tracks: list[dict[str, Any]] = [
        {
            "OTIO_SCHEMA": "Track.1",
            "name": "V1_Primary",
            "kind": "Video",
            "children": video_children,
            "markers": otio_markers,
            "effects": [],
            "metadata": {},
        }
    ]
    if overlay_children:
        tracks.append(
            {
                "OTIO_SCHEMA": "Track.1",
                "name": "V2_Overlays",
                "kind": "Video",
                "children": overlay_children,
                "markers": [],
                "effects": [],
                "metadata": {},
            }
        )

    return {
        "OTIO_SCHEMA": "Timeline.1",
        "name": timeline_name,
        "global_start_time": _rational_time(0.0, fps),
        "metadata": {
            "studio_ir_version": ir.get("ir_version", "2026.1"),
            "channel_id": ir.get("channel_id", ""),
            "video_format": ir.get("video_format", "long_16x9"),
            "resolution": ir.get("resolution", {"width": 1920, "height": 1080}),
            "fps": fps,
        },
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "children": tracks,
            "markers": [],
            "effects": [],
            "metadata": {},
        },
    }


def export_otio(
    plan: dict[str, Any],
    out_otio: Path,
    *,
    fps: int = 30,
    write_payloads_json: bool = True,
) -> dict[str, Any]:
    """Export both `.otio` timeline and optional compact `template_payloads.json`."""
    ir = plan_to_timeline_ir(plan, fps=fps)
    t_name = str(plan.get("channel_id") or "studio") + "_" + str(plan.get("video_format") or "long_16x9")
    otio_obj = ir_to_otio_dict(ir, timeline_name=t_name)

    out_otio.parent.mkdir(parents=True, exist_ok=True)
    out_otio.write_text(json.dumps(otio_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    payloads_path: Path | None = None
    if write_payloads_json:
        payloads_path = out_otio.with_name(out_otio.stem + "_props.json")
        payloads_path.write_text(
            json.dumps(
                {
                    "ir_version": ir["ir_version"],
                    "channel_id": ir["channel_id"],
                    "resolution": ir["resolution"],
                    "fps": ir["fps"],
                    "template_payloads": ir["template_payloads"],
                },
                ensure_ascii=False,
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    return {
        "otio_path": str(out_otio.resolve()),
        "payloads_path": str(payloads_path.resolve()) if payloads_path else "",
        "tracks_count": len(otio_obj["tracks"]["children"]),
        "video_clips_count": len(ir["tracks"]["video"]),
        "overlay_clips_count": len(ir["tracks"]["overlays"]),
        "template_payloads_count": len(ir["template_payloads"]),
        "total_duration_sec": ir["total_duration_sec"],
    }


def parse_otio(otio_path: Path) -> dict[str, Any]:
    """Validate and summarize an OpenTimelineIO `.otio` JSON file."""
    data = json.loads(otio_path.read_text(encoding="utf-8-sig"))
    if data.get("OTIO_SCHEMA") != "Timeline.1":
        raise ValueError(f"Invalid OTIO root schema: {data.get('OTIO_SCHEMA')}")
    stack = data.get("tracks") or {}
    if stack.get("OTIO_SCHEMA") != "Stack.1":
        raise ValueError(f"Invalid OTIO stack schema: {stack.get('OTIO_SCHEMA')}")

    tracks_summary: list[dict[str, Any]] = []
    total_video_sec = 0.0
    for tr in stack.get("children") or []:
        if tr.get("OTIO_SCHEMA") != "Track.1":
            raise ValueError(f"Invalid OTIO track schema: {tr.get('OTIO_SCHEMA')}")
        clips = tr.get("children") or []
        tr_sec = 0.0
        for cl in clips:
            sr = cl.get("source_range") or {}
            dur_rt = sr.get("duration") or {}
            rate = float(dur_rt.get("rate") or 30.0)
            tr_sec += float(dur_rt.get("value") or 0.0) / max(1.0, rate)
        if tr.get("name") == "V1_Primary":
            total_video_sec = tr_sec
        tracks_summary.append(
            {
                "name": tr.get("name", ""),
                "kind": tr.get("kind", ""),
                "clips": len(clips),
                "markers": len(tr.get("markers") or []),
                "duration_sec": round(tr_sec, 3),
            }
        )
    return {
        "valid": True,
        "name": data.get("name", ""),
        "tracks": tracks_summary,
        "total_duration_sec": round(total_video_sec, 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Engine-Agnostic Timeline IR & OpenTimelineIO (.otio) Exporter")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export-otio", help="Export script_plan.json to OpenTimelineIO (.otio) + compact props JSON")
    p_exp.add_argument("--plan", required=True, help="Path to script_plan.json")
    p_exp.add_argument("--out", default="", help="Output .otio path (default: <plan_dir>/timeline.otio)")
    p_exp.add_argument("--fps", type=int, default=30)

    p_val = sub.add_parser("validate-otio", help="Validate and inspect an .otio file")
    p_val.add_argument("--otio", required=True, help="Path to .otio file")

    args = parser.parse_args()
    if args.cmd == "export-otio":
        plan_path = Path(args.plan).resolve()
        plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
        out_p = Path(args.out).resolve() if args.out else (plan_path.parent / "timeline.otio")
        res = export_otio(plan, out_p, fps=args.fps)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0

    res = parse_otio(Path(args.otio).resolve())
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
