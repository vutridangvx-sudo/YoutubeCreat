"""
Story Package Adapter (`story_package_adapter.py`)
==================================================

Converts the Gemini Cloud hand-off for original-fiction story channels
(`story_package.json`, see `Kenh Ke truyen.md` §2) into the repo's `script_plan.json`
so `video_builder.py` can render it, plus `image_jobs.json` for the illustration step.

What it does:
  - One plan scene per package scene; `＊　＊　＊` inside `narration_ja` splits the scene
    into parts that share the same illustration, with the scene-break pause between them.
  - `chapter_title` = `第N章　<title>` so the builder inserts the chapter pause.
  - Copies `content_type`, `originality_declaration`, `characters`, `tts_reading_notes`
    (the fiction guard and the TTS reading override read them from the plan).
  - Fills `ja_pause_profile`, inter-scene / chapter pauses, fiction disclaimer and AI disclosure
    from the channel config (`story_production_profile`).
  - Writes composed image prompts (style prefix + character visual anchors + scene prompt).
  - Runs `fiction_guard.audit_original_fiction` on the result.

Image modes (`story_production_profile.visual.image_mode`):
  - `per_scene`   : one illustration per authored action or reaction.
  - `per_chapter` : scenes starting in the first `opening_per_scene_sec` keep their own illustration
                    (hook retention); after that each chapter is split into `images_per_chapter`
                    contiguous groups sharing one illustration (~8–15 images / 60 min).
                    Prompt priority: `chapters[].image_prompts_en[j]` / `chapters[].image_prompt_en`
                    → first scene flagged `key_visual: true` in the group → first scene of the group.
                    Consecutive shots on the same illustration get `story_hold_in` / `story_hold_out`
                    so the Ken Burns zoom ping-pongs without a visible jump.

Usage:
  python src/story_package_adapter.py --package runs/<channel>/<ep>/story_package.json [--channel otonano_tomoshibi_jp]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from aivis_tts import extract_plan_voice_cast  # noqa: E402
from fiction_guard import DEFAULT_FICTION_DISCLAIMER_JA, audit_original_fiction, find_banned_image_terms  # noqa: E402
from ja_editorial import SCENE_BREAK_RE, _pause_value, parse_ja_dialogue_turns  # noqa: E402

DEFAULT_CHANNEL = "otonano_tomoshibi_jp"
_KANJI_NUM = "〇一二三四五六七八九"
_CAMERA_CYCLE = ("zoom_in_slow", "auto_drift_lr", "zoom_out_slow", "auto_drift_rl")


def kanji_number(n: int) -> str:
    """1..99 -> 一..九十九 (chapter numbers)."""
    if n <= 0 or n >= 100:
        return str(n)
    tens, ones = divmod(n, 10)
    out = ""
    if tens:
        out += ("" if tens == 1 else _KANJI_NUM[tens]) + "十"
    if ones:
        out += _KANJI_NUM[ones]
    return out


MAX_REFERENCE_IMAGES = 4
REF_INSTRUCTION = (
    "Use the attached reference images: each character must keep exactly the same face, age, hairstyle "
    "and outfit as their character sheet, and the whole picture must match the art style of the style reference."
)


def compose_image_prompt(
    scene: dict[str, Any], anchors: dict[str, str], style_prefix: str, style_suffix: str = ""
) -> str:
    parts = [style_prefix.strip()] if style_prefix.strip() else []
    for cid in scene.get("characters_present") or []:
        a = anchors.get(str(cid).strip())
        if a:
            parts.append(a)
    if scene.get("image_prompt_en"):
        parts.append(str(scene["image_prompt_en"]).strip())
    out = ", ".join(p.rstrip(", ") for p in parts if p)
    if style_suffix.strip():
        out = out.rstrip(". ") + ". " + style_suffix.strip()
    return out


def character_sheet_prompt(anchor: str, style_prefix: str, style_suffix: str) -> str:
    body = (
        "character reference sheet of ONE single character only: full-body front view and three-quarter view "
        "side by side, neutral calm expression, standing pose, plain warm beige background, no other people, "
        + anchor
    )
    return compose_image_prompt({"image_prompt_en": body}, {}, style_prefix, style_suffix)


def attach_reference_images(
    image_jobs: list[dict[str, Any]],
    characters: list[dict[str, Any]],
    *,
    refs_dir: Path,
    style_prefix: str,
    style_suffix: str,
) -> list[dict[str, Any]]:
    """Prepend one character sheet job per character and give every job its reference images.

    Generation order: character sheets (the first one, normally the protagonist, is the style anchor)
    -> scene / chapter illustrations -> thumbnail background. Each later job lists the sheets of the
    characters it shows plus the style anchor (max `MAX_REFERENCE_IMAGES`).
    """
    sheets: list[dict[str, Any]] = []
    sheet_path: dict[str, str] = {}
    for c in characters:
        cid = str(c.get("id") or "").strip()
        anchor = str(c.get("visual_anchor_en") or "").strip()
        if not cid or not anchor:
            continue
        p = str(refs_dir / f"{cid}.jpg")
        sheet_path[cid] = p
        sheets.append(
            {
                "scene_id": f"charref_{cid}",
                "out_path": p,
                "prompt": character_sheet_prompt(anchor, style_prefix, style_suffix),
                "characters_present": [cid],
                "image_role": "character_ref",
                "covers_scene_ids": [],
            }
        )
    if not sheets:
        return image_jobs
    style_anchor = sheets[0]["out_path"]
    for s in sheets[1:]:
        s["reference_images"] = [style_anchor]
        s["prompt"] += " " + REF_INSTRUCTION
    sheets[0]["reference_images"] = []
    sheets[0]["is_style_anchor"] = True

    for job in image_jobs:
        present = [str(x).strip() for x in (job.get("characters_present") or [])]
        if job.get("scene_id") == "thumbnail_bg" and not present:
            present = list(sheet_path)
        refs = [sheet_path[c] for c in present if c in sheet_path]
        if style_anchor not in refs:
            refs.append(style_anchor)
        job["reference_images"] = refs[:MAX_REFERENCE_IMAGES]
        job["prompt"] = job["prompt"] + " " + REF_INSTRUCTION
    out = sheets + image_jobs
    for i, j in enumerate(out, 1):
        j["generation_order"] = i
    return out


def write_image_brief(path: Path, image_jobs: list[dict[str, Any]], episode_dir: Path) -> None:
    """Human/agent-readable hand-off for Gemini / Antigravity image generation."""

    def rel(p: str) -> str:
        try:
            return Path(p).resolve().relative_to(episode_dir.resolve()).as_posix()
        except ValueError:
            return p

    lines = [
        "# Image brief — sinh theo đúng thứ tự, đính kèm đủ ảnh tham chiếu",
        "",
        "1. Sinh **bảng nhân vật** trước. Ảnh số 1 là **ảnh khóa phong cách**: duyệt kỹ (anime 2D, không 3D/ảnh thật) rồi mới sinh tiếp.",
        "2. Mỗi ảnh sau: đính kèm đúng các file ở dòng *Tham chiếu*, dán nguyên prompt, lưu đúng đường dẫn *Lưu vào*.",
        "3. Ảnh nào lệch mặt/tóc/trang phục hoặc lệch nét vẽ so với tham chiếu → sinh lại, không dùng.",
        "",
    ]
    for j in image_jobs:
        refs = ", ".join(f"`{rel(r)}`" for r in j.get("reference_images") or []) or "(không — đây là ảnh khóa phong cách)"
        lines += [
            f"## {j.get('generation_order', '?')}. `{j['scene_id']}` ({j.get('image_role', '')})",
            f"- Lưu vào: `{rel(j['out_path'])}`",
            f"- Tham chiếu: {refs}",
            *([f"- Lời tương ứng: {j['narration_ja']}"] if j.get("narration_ja") else []),
            "",
            "```text",
            j["prompt"],
            "```",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def _chapter_titles(pkg: dict[str, Any]) -> dict[int, str]:
    out: dict[int, str] = {}
    for ch in pkg.get("chapters") or []:
        if not isinstance(ch, dict):
            continue
        try:
            num = int(ch.get("chapter_number"))
        except (TypeError, ValueError):
            continue
        out[num] = str(ch.get("title_ja") or ch.get("title") or "").strip()
    return out


def _chapter_prompts(pkg: dict[str, Any]) -> dict[int, list[str]]:
    out: dict[int, list[str]] = {}
    for ch in pkg.get("chapters") or []:
        if not isinstance(ch, dict):
            continue
        try:
            num = int(ch.get("chapter_number"))
        except (TypeError, ValueError):
            continue
        lst = [str(x).strip() for x in (ch.get("image_prompts_en") or []) if str(x).strip()]
        if not lst and str(ch.get("image_prompt_en") or "").strip():
            lst = [str(ch["image_prompt_en"]).strip()]
        out[num] = lst
    return out


def _chapter_key(sc: dict[str, Any]) -> int | None:
    ch = sc.get("chapter_number")
    if isinstance(ch, int):
        return ch
    if isinstance(ch, str) and ch.isdigit():
        return int(ch)
    return None


def _est_scene_sec(narration: str, scene_break_pause: float) -> float:
    parts = [p.strip() for p in SCENE_BREAK_RE.split(narration) if p.strip()]
    return sum(max(8.0, len(re.sub(r"\s+", "", p)) / 4.8) for p in parts) + scene_break_pause * max(0, len(parts) - 1)


def _split_contiguous(durs: list[float], k: int) -> list[list[int]]:
    """Split indices 0..n-1 into k contiguous groups of roughly equal total duration."""
    n = len(durs)
    if n == 0:
        return []
    k = max(1, min(k, n))
    total = sum(durs) or 1.0
    groups: list[list[int]] = [[] for _ in range(k)]
    acc = 0.0
    prev = 0
    for i, d in enumerate(durs):
        g = min(k - 1, int((acc + d / 2) / total * k))
        g = 0 if i == 0 else min(max(g, prev), prev + 1)  # monotone, never skip a group
        g = max(g, k - (n - i))  # remaining items must still fill the remaining groups
        groups[g].append(i)
        prev = g
        acc += d
    return groups


def assign_illustrations(
    scenes: list[dict[str, Any]],
    pkg: dict[str, Any],
    visual: dict[str, Any],
    scene_break_pause: float,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Return `(scene_id -> image_key, image_specs)`; image_specs carry key, prompt scene and covered ids.

    `scenes` must already be validated dicts with `_sid` and `_narration`.
    """
    mode = str(visual.get("image_mode") or "per_scene").strip().lower()
    if mode != "per_chapter":
        specs = [{"key": sc["_sid"], "prompt_scene": sc, "prompt_override": "", "covers": [sc["_sid"]], "role": "scene"} for sc in scenes]
        return {sc["_sid"]: sc["_sid"] for sc in scenes}, specs

    opening_sec = float(visual.get("opening_per_scene_sec", 180) or 0)
    per_chapter = max(1, int(visual.get("images_per_chapter", 1) or 1))
    ch_prompts = _chapter_prompts(pkg)

    mapping: dict[str, str] = {}
    specs: list[dict[str, Any]] = []
    t = 0.0
    rest: list[tuple[dict[str, Any], float]] = []
    for sc in scenes:
        d = _est_scene_sec(sc["_narration"], scene_break_pause)
        if t < opening_sec:
            mapping[sc["_sid"]] = sc["_sid"]
            specs.append({"key": sc["_sid"], "prompt_scene": sc, "prompt_override": "", "covers": [sc["_sid"]], "role": "opening"})
        else:
            rest.append((sc, d))
        t += d

    # contiguous runs of the same chapter (chapter None = its own run)
    runs: list[list[tuple[dict[str, Any], float]]] = []
    for item in rest:
        ck = _chapter_key(item[0])
        if runs and ck is not None and _chapter_key(runs[-1][0][0]) == ck:
            runs[-1].append(item)
        else:
            runs.append([item])

    used_keys: set[str] = set(mapping.values())
    for run in runs:
        ck = _chapter_key(run[0][0])
        breaks = [i for i, (sc, _) in enumerate(run) if i > 0 and sc.get("image_break")]
        if breaks:
            # `image_break: true` on a scene = setting change: start a new illustration there
            bounds = [0, *breaks, len(run)]
            groups = [list(range(bounds[b], bounds[b + 1])) for b in range(len(bounds) - 1)]
        else:
            groups = _split_contiguous([d for _, d in run], per_chapter)
        prompts = ch_prompts.get(ck, []) if ck is not None else []
        for j, idxs in enumerate(groups):
            members = [run[i][0] for i in idxs]
            base = f"ch{ck:02d}_img{j + 1}" if ck is not None else f"{members[0]['_sid']}_grp"
            key = base
            n = 2
            while key in used_keys:
                key = f"{base}_{n}"
                n += 1
            used_keys.add(key)
            prompt_scene = next((m for m in members if m.get("key_visual")), members[0])
            override = "" if breaks else (prompts[j] if j < len(prompts) else "")
            for m in members:
                mapping[m["_sid"]] = key
            specs.append(
                {
                    "key": key,
                    "prompt_scene": prompt_scene,
                    "prompt_override": override,
                    "covers": [m["_sid"] for m in members],
                    "role": "chapter",
                }
            )
    return mapping, specs


SHOT_MAX_CHARS = 200  # ≈ 40s at the audit's ~5.3 chars/s; audit-scenes blocks single cuts > ~65s
_SENTENCE_RE = re.compile(r"[^。！？!?」』]*(?:[。！？!?]+[」』]?|[」』])|[^。！？!?」』]+$")


def split_shot_segments(text: str, max_chars: int = SHOT_MAX_CHARS) -> list[str]:
    """Split one scene part into contiguous shot segments on sentence ends (text unchanged,
    concatenation == input). A single sentence longer than `max_chars` stays whole."""
    pieces = [m.group(0) for m in _SENTENCE_RE.finditer(text) if m.group(0)]
    if "".join(pieces) != text:  # safety: never alter narration
        return [text]
    size = lambda s: len(re.sub(r"\s+", "", s))  # noqa: E731
    total = size(text)
    if total <= max_chars:
        return [text]
    n = -(-total // max_chars)
    target = total / n
    segs: list[str] = []
    cur = ""
    for p in pieces:
        if cur and size(cur) + size(p) > max_chars and size(cur) >= target * 0.5:
            segs.append(cur)
            cur = ""
        cur += p
    if cur:
        segs.append(cur)
    return segs


def assign_camera_motion(plan_scenes: list[dict[str, Any]], kb_zoom_to: float = 1.06) -> None:
    """Shots alone on their illustration cycle the classic moves; runs of shots sharing one
    illustration ping-pong `story_hold_in` / `story_hold_out` so frames stay continuous."""
    shots = [sh for sc in plan_scenes for sh in (sc.get("shots") or [])]
    cyc = 0
    i = 0
    while i < len(shots):
        j = i
        while j + 1 < len(shots) and shots[j + 1]["source_image_path"] == shots[i]["source_image_path"]:
            j += 1
        if j == i:
            shots[i]["camera_motion"] = _CAMERA_CYCLE[cyc % len(_CAMERA_CYCLE)]
            cyc += 1
        else:
            for n, k in enumerate(range(i, j + 1)):
                shots[k]["camera_motion"] = "story_hold_in" if n % 2 == 0 else "story_hold_out"
                shots[k]["kb_zoom_to"] = kb_zoom_to
        i = j + 1


def _extract_scene_parts_and_turns(
    sc: dict[str, Any],
) -> tuple[str, list[tuple[str, list[dict[str, Any]] | None]], list[str]]:
    """
    Normalize a package scene into `(full_narration_ja, [(part_text, part_dialogue_turns), ...], errors)`.
    Supports:
      1) `turns` / `dialogue_turns`: `[{speaker, text, style?}, ...]` (splits into parts on `＊　＊　＊`).
      2) `narration_ja` + optional `dialogue_speakers: ["char_a", ...]` (assigns outer `「...」` quotes).
      3) Plain `narration_ja` (single-voice narrator; `part_dialogue_turns` is `None`).
    """
    errs: list[str] = []
    sid = str(sc.get("scene_id") or "").strip() or "scene"
    raw_turns = sc.get("turns") if isinstance(sc.get("turns"), list) else sc.get("dialogue_turns")
    if isinstance(raw_turns, list) and raw_turns:
        part_groups: list[list[dict[str, Any]]] = [[]]
        for t_idx, raw_t in enumerate(raw_turns):
            if not isinstance(raw_t, dict):
                errs.append(f"`{sid}.turns[{t_idx}]` không phải object.")
                continue
            spk = str(raw_t.get("speaker") or "narrator").strip() or "narrator"
            style = str(raw_t.get("style") or "").strip()
            txt = str(raw_t.get("text") or "").strip()
            if not txt:
                continue
            if SCENE_BREAK_RE.fullmatch(txt):
                if part_groups[-1]:
                    part_groups.append([])
                continue
            pieces = [p.strip() for p in SCENE_BREAK_RE.split(txt)]
            for p_i, piece in enumerate(pieces):
                if p_i > 0 and part_groups[-1]:
                    part_groups.append([])
                if piece:
                    entry: dict[str, Any] = {"speaker": spk, "text": piece}
                    if style:
                        entry["style"] = style
                    part_groups[-1].append(entry)
        part_groups = [g for g in part_groups if g]
        parts_out: list[tuple[str, list[dict[str, Any]] | None]] = []
        for g in part_groups:
            p_text = "\n".join(t["text"] for t in g)
            parts_out.append((p_text, g))
        full_narr = str(sc.get("narration_ja") or sc.get("narration") or "").strip()
        composed_full = "\n＊　＊　＊\n".join(p for p, _ in parts_out)
        if not full_narr:
            full_narr = composed_full
        return full_narr, parts_out, errs

    full_narr = str(sc.get("narration_ja") or sc.get("narration") or "").strip()
    if not full_narr:
        return "", [], errs
    parts = [p.strip() for p in SCENE_BREAK_RE.split(full_narr) if p.strip()]
    dlg_speakers = sc.get("dialogue_speakers")
    if isinstance(dlg_speakers, list) and dlg_speakers:
        spk_list = [str(x or "").strip() for x in dlg_speakers]
        cursor = 0
        parts_out = []
        for part in parts:
            probe = parse_ja_dialogue_turns(part)
            n_quotes = sum(1 for t in probe if t["text"].startswith("「"))
            sub_spks = spk_list[cursor : cursor + n_quotes]
            cursor += n_quotes
            parts_out.append((part, parse_ja_dialogue_turns(part, sub_spks)))
        if cursor != len(spk_list):
            errs.append(
                f"`{sid}.dialogue_speakers` khai báo {len(spk_list)} lượt thoại nhưng văn bản có {cursor} cặp `「...」`."
            )
        return full_narr, parts_out, errs

    return full_narr, [(part, None) for part in parts], errs


def build_script_plan(
    pkg: dict[str, Any],
    dna: dict[str, Any],
    *,
    episode_dir: Path,
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """Return `(script_plan, image_jobs, structural_errors)`."""
    errors: list[str] = []
    prof = dna.get("story_production_profile") if isinstance(dna.get("story_production_profile"), dict) else {}
    pauses = prof.get("pause_architecture_sec") if isinstance(prof.get("pause_architecture_sec"), dict) else {}
    visual = prof.get("visual") if isinstance(prof.get("visual"), dict) else {}
    ypp = prof.get("ypp_guard") if isinstance(prof.get("ypp_guard"), dict) else {}
    style_cfg = dna.get("voice_and_style") if isinstance(dna.get("voice_and_style"), dict) else {}

    scene_break_pause = _pause_value(pauses.get("scene_or_chapter_break"), 2.2)
    style_prefix = str(visual.get("style_prefix_en") or "")
    style_suffix = str(visual.get("style_suffix_en") or "")
    kb =visual.get("ken_burns") if isinstance(visual.get("ken_burns"), dict) else {}
    kb_zoom_to = float(kb.get("zoom_to") or 1.06)
    disclaimer = str(ypp.get("fiction_disclaimer_ja") or DEFAULT_FICTION_DISCLAIMER_JA)

    characters = [c for c in (pkg.get("characters") or []) if isinstance(c, dict)]
    anchors = {str(c.get("id") or "").strip(): str(c.get("visual_anchor_en") or "").strip() for c in characters}
    ch_titles = _chapter_titles(pkg)
    illus_dir = episode_dir / "sources" / "illustrations"

    plan_scenes: list[dict[str, Any]] = []
    image_jobs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    valid: list[dict[str, Any]] = []
    for idx, sc in enumerate(pkg.get("scenes") or []):
        if not isinstance(sc, dict):
            errors.append(f"scenes[{idx}] không phải object.")
            continue
        sid = str(sc.get("scene_id") or "").strip() or f"sc{idx + 1:03d}"
        if sid in seen_ids:
            errors.append(f"scene_id trùng lặp: `{sid}`.")
        seen_ids.add(sid)
        narration, parts_and_turns, turn_errs = _extract_scene_parts_and_turns({**sc, "scene_id": sid})
        errors.extend(turn_errs)
        if not narration:
            errors.append(f"`{sid}` thiếu `narration_ja` (hoặc `turns`).")
            continue
        valid.append({**sc, "_sid": sid, "_narration": narration, "_parts_and_turns": parts_and_turns})

    image_of, image_specs = assign_illustrations(valid, pkg, visual, scene_break_pause)
    spec_by_key = {s["key"]: s for s in image_specs}
    for spec in image_specs:
        ps = spec["prompt_scene"]
        prompt_src = {**ps, "image_prompt_en": spec["prompt_override"]} if spec["prompt_override"] else ps
        image_jobs.append(
            {
                "scene_id": spec["key"],
                "out_path": str(illus_dir / f"{spec['key']}.jpg"),
                "prompt": compose_image_prompt(prompt_src, anchors, style_prefix, style_suffix),
                "characters_present": list(ps.get("characters_present") or []),
                "image_role": spec["role"],
                "covers_scene_ids": spec["covers"],
                **({"narration_ja": ps["_narration"]} if prof.get("story_pacing") else {}),
            }
        )

    for sc in valid:
        sid = sc["_sid"]
        narration = sc["_narration"]
        ch_num = sc.get("chapter_number")
        chapter_title = ""
        if isinstance(ch_num, int) or (isinstance(ch_num, str) and ch_num.isdigit()):
            n = int(ch_num)
            t = ch_titles.get(n, "")
            chapter_title = f"第{kanji_number(n)}章" + (f"　{t}" if t else "")

        img_key = image_of[sid]
        img_path = illus_dir / f"{img_key}.jpg"
        spec = spec_by_key[img_key]
        img_desc = spec["prompt_override"] or str(spec["prompt_scene"].get("image_prompt_en") or "")

        parts_and_turns = sc.get("_parts_and_turns") or [(p.strip(), None) for p in SCENE_BREAK_RE.split(narration) if p.strip()]
        for p_idx, (part, part_turns) in enumerate(parts_and_turns):
            part_id = sid if len(parts_and_turns) == 1 else f"{sid}_p{p_idx + 1}"
            shots_out = [
                {
                    "source_id": img_key,
                    "source_image_path": str(img_path),
                    "duration_sec": round(max(8.0, len(re.sub(r"\s+", "", seg)) / 4.8), 1),
                    "camera_motion": "",
                    "spoken_anchor": seg.strip()[:12],
                    "visual_verified": img_desc[:160],
                }
                for seg in split_shot_segments(part)
            ]
            scene_out: dict[str, Any] = {
                "scene_id": part_id,
                "source_scene_id": sid,
                "chapter_number": ch_num,
                "chapter_title": chapter_title,
                "narration": part,
                "characters_present": list(sc.get("characters_present") or []),
                "image_prompt_en": str(sc.get("image_prompt_en") or ""),
                "shots": shots_out,
            }
            if sc.get("beat_type"):
                scene_out["beat_type"] = sc["beat_type"]
            if p_idx == 0 and sc.get("story_event"):
                scene_out["story_event"] = sc["story_event"]
            if part_turns:
                scene_out["dialogue_turns"] = part_turns
            if p_idx < len(parts_and_turns) - 1:
                scene_out["pause_after_s"] = scene_break_pause
            elif sc.get("pause_after_s") is not None:
                scene_out["pause_after_s"] = float(sc["pause_after_s"])
            plan_scenes.append(scene_out)

    assign_camera_motion(plan_scenes, kb_zoom_to)

    thumb_in = pkg.get("thumbnail") if isinstance(pkg.get("thumbnail"), dict) else {}
    overlay = [str(x).strip() for x in (thumb_in.get("overlay_text_lines") or []) if str(x).strip()]
    thumb_bg = str(thumb_in.get("background_prompt_en") or "")
    if thumb_bg:
        image_jobs.append(
            {
                "scene_id": "thumbnail_bg",
                "out_path": str(episode_dir / "sources" / "thumbnail_bg.jpg"),
                "prompt": compose_image_prompt({"image_prompt_en": thumb_bg}, {}, style_prefix, style_suffix),
                "characters_present": list(thumb_in.get("characters_present") or []),
                "image_role": "thumbnail_bg",
                "covers_scene_ids": [],
            }
        )

    if visual.get("character_reference_sheets"):
        image_jobs = attach_reference_images(
            image_jobs,
            characters,
            refs_dir=episode_dir / "sources" / "character_refs",
            style_prefix=style_prefix,
            style_suffix=style_suffix,
        )

    # Gemini-written prompts must not pull the locked art style elsewhere (photo / 3D / watercolor...)
    banned_style = tuple(visual.get("banned_style_terms") or ())
    if banned_style:
        for num, plist in _chapter_prompts(pkg).items():
            for k, pr in enumerate(plist):
                hits = find_banned_image_terms(pr, banned_style)
                if hits:
                    errors.append(f"[FICTION-IMAGE-STYLE] `chapters[{num}].image_prompt_en[{k}]` chứa từ khóa lệch phong cách {hits}.")

    titles = [str(t).strip() for t in (pkg.get("title_options") or []) if str(t).strip()]
    if pkg.get("title_ja") and str(pkg["title_ja"]).strip() not in titles:
        titles.insert(0, str(pkg["title_ja"]).strip())

    voice_cast = extract_plan_voice_cast(pkg)
    plan: dict[str, Any] = {
        "channel_id": dna.get("channel_id") or DEFAULT_CHANNEL,
        "episode_id": pkg.get("story_id") or episode_dir.name,
        "language": "ja",
        "target_market": "ja",
        "video_format": "long_16x9",
        "youtube_category": (dna.get("pipeline_profile") or {}).get("youtube_category", "entertainment"),
        "content_type": pkg.get("content_type") or "",
        "structure_mode": pkg.get("structure_mode") or "single_arc",
        "originality_declaration": pkg.get("originality_declaration"),
        "characters": characters,
        **({"voice_cast": voice_cast} if voice_cast else {}),
        "tts_reading_notes": pkg.get("tts_reading_notes") or [],
        "ja_pause_profile": pauses,
        "inter_scene_pause_sec": _pause_value(pauses.get("after_period"), 0.95),
        "chapter_break_pause_sec": scene_break_pause,
        "title_options": titles,
        "video_description": str(pkg.get("video_description") or pkg.get("description_ja") or ""),
        "source_disclaimer": disclaimer,
        "ai_disclosure": {
            "has_realistic_synthetic_media": True,
            "reason": "AI 合成音声によるナレーションと AI 生成イラストを使用",
        },
        "youtube_tags": list(pkg.get("youtube_tags") or []),
        "hashtags": list(pkg.get("hashtags") or (dna.get("channel_seo") or {}).get("default_hashtags") or []),
        "pinned_comment": str(pkg.get("pinned_comment") or ""),
        "video_quizzes": [],
        "thumbnail": {
            "template": str(
                ((dna.get("visual_and_editing_rules") or {}).get("thumbnail_style") or {}).get("default_template")
                or "ja_roudoku_senior"
            ),
            "background_prompt_en": thumb_bg,
            "overlay_text_lines": overlay,
            "highlight_metric": overlay[0] if len(overlay) >= 2 else "",
            "headline": overlay[-1] if len(overlay) >= 2 else (overlay[0] if overlay else ""),
            "subline": "",
            "bg_image_path": str(episode_dir / "sources" / "thumbnail_bg.jpg") if thumb_bg else "",
        },
        "scenes": plan_scenes,
        "_adapter": {"source": "story_package.json", "voice_rate": style_cfg.get("rate")},
    }
    if prof.get("story_pacing") and plan["structure_mode"] == "single_arc":
        plan["_adapter"]["story_pacing"] = True
    if not titles:
        errors.append("Gói thiếu `title_ja` / `title_options`.")
    return plan, image_jobs, errors


_PARA_SPLIT = re.compile(r"\n\s*\n")


def _split_blocks(narration: str, n: int) -> list[str]:
    """Split `narration` into `n` contiguous blocks on paragraph boundaries (text unchanged)."""
    paras = [p.strip() for p in _PARA_SPLIT.split(narration.strip()) if p.strip()]
    if n <= 1 or len(paras) <= 1:
        return ["\n\n".join(paras)] + [""] * max(n - 1, 0)
    total = sum(len(p) for p in paras)
    blocks: list[list[str]] = [[] for _ in range(n)]
    acc = 0
    for p in paras:
        idx = min(n - 1, int(acc * n / total))
        blocks[idx].append(p)
        acc += len(p)
    return ["\n\n".join(b) for b in blocks]


def convert_package(pkg: dict[str, Any], *, attest_fictional: bool = False) -> tuple[dict[str, Any], list[str]]:
    """Convert a chapter-based fiction package (`chapters[]`) into scene-based `story_package.json`."""
    warnings: list[str] = []
    meta = pkg.get("youtube_metadata") if isinstance(pkg.get("youtube_metadata"), dict) else {}

    titles: list[str] = []
    for t in meta.get("title_options") or pkg.get("title_options") or []:
        text = t.get("title_ja") if isinstance(t, dict) else t
        if text and str(text).strip():
            titles.append(str(text).strip())

    chapters_out: list[dict[str, Any]] = []
    scenes: list[dict[str, Any]] = []
    for ch in pkg.get("chapters") or []:
        if not isinstance(ch, dict):
            continue
        num = ch.get("chapter_number")
        chapters_out.append({"chapter_number": num, "title_ja": str(ch.get("chapter_title_ja") or ch.get("title_ja") or "")})
        prompts = [p for p in (ch.get("illustration_prompts") or []) if isinstance(p, dict)]
        narration = str(ch.get("narration_ja") or "")
        if not prompts:
            warnings.append(f"Chương {num} không có illustration_prompts — không thể tạo scene.")
            continue
        blocks = _split_blocks(narration, len(prompts))
        for p, block in zip(prompts, blocks):
            if not block.strip():
                warnings.append(f"`{p.get('scene_id')}` không nhận được đoạn lời đọc nào (chương quá ít đoạn).")
                continue
            scenes.append(
                {
                    "scene_id": str(p.get("scene_id") or f"ch{num}_sc{len(scenes) + 1}"),
                    "chapter_number": num,
                    **{k: p[k] for k in ("beat_type", "story_event") if k in p},
                    "characters_present": list(p.get("characters_present") or []),
                    "image_prompt_en": str(p.get("prompt_en") or p.get("image_prompt_en") or ""),
                    "narration_ja": block,
                }
            )

    out_chars = sum(len(re.sub(r"\s", "", s["narration_ja"])) for s in scenes)
    in_chars = sum(len(re.sub(r"\s", "", str(c.get("narration_ja") or ""))) for c in pkg.get("chapters") or [])
    if out_chars != in_chars:
        warnings.append(f"Lệch số ký tự lời đọc: vào {in_chars}, ra {out_chars}.")

    decl = dict(pkg.get("originality_declaration") or {})
    converter_meta: dict[str, Any] = {"source_format": "chapters", "attest_fictional": bool(attest_fictional)}
    if attest_fictional:
        decl["real_entity_check"] = "verified_fictional"

    thumb = pkg.get("thumbnail_concept") or pkg.get("thumbnail") or {}
    out: dict[str, Any] = {
        "story_id": pkg.get("story_id"),
        "content_type": pkg.get("content_type"),
        "structure_mode": pkg.get("structure_mode") or "single_arc",
        "originality_declaration": decl,
        "characters": pkg.get("characters") or [],
        "tts_reading_notes": pkg.get("tts_reading_notes") or [],
        "chapters": chapters_out,
        "scenes": scenes,
        "title_options": titles,
        "description_ja": str(meta.get("description_ja") or pkg.get("description_ja") or ""),
        "youtube_tags": list(meta.get("youtube_tags") or pkg.get("youtube_tags") or []),
        "hashtags": list(meta.get("hashtags") or pkg.get("hashtags") or []),
        "pinned_comment": str(meta.get("pinned_comment") or pkg.get("pinned_comment") or ""),
        "thumbnail": {
            "background_prompt_en": str(thumb.get("background_prompt_en") or ""),
            "overlay_text_lines": list(thumb.get("overlay_text_lines") or []),
        },
        "_converter": converter_meta,
    }
    return out, warnings


def run_adapter(
    package_path: Path,
    channel_id: str = DEFAULT_CHANNEL,
    out_dir: Path | None = None,
    *,
    attest_fictional: bool = False,
) -> dict[str, Any]:
    from channel_manager import load_channel_dna

    pkg = json.loads(package_path.read_text(encoding="utf-8"))
    conv_warnings: list[str] = []
    if isinstance(pkg.get("chapters"), list) and not pkg.get("scenes"):
        pkg, conv_warnings = convert_package(pkg, attest_fictional=attest_fictional)
    dna = load_channel_dna(channel_id)
    episode_dir = (out_dir or package_path.parent).resolve()
    plan, image_jobs, struct_errors = build_script_plan(pkg, dna, episode_dir=episode_dir)
    guard = audit_original_fiction(plan, dna)

    episode_dir.mkdir(parents=True, exist_ok=True)
    plan_path = episode_dir / "script_plan.json"
    jobs_path = episode_dir / "image_jobs.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    jobs_path.write_text(json.dumps(image_jobs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    brief_path = episode_dir / "image_brief.md"
    write_image_brief(brief_path, image_jobs, episode_dir)
    if plan["_adapter"].get("story_pacing"):
        (episode_dir / "story_pacing_draft.json").write_text(
            json.dumps(guard, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    missing_images = [j["out_path"] for j in image_jobs if not Path(j["out_path"]).exists()]
    roles = [j.get("image_role", "scene") for j in image_jobs]
    return {
        "plan_path": str(plan_path),
        "image_jobs_path": str(jobs_path),
        "image_brief_path": str(brief_path),
        "scenes": len(plan["scenes"]),
        "image_jobs": len(image_jobs),
        "image_mode": str(((dna.get("story_production_profile") or {}).get("visual") or {}).get("image_mode") or "per_scene"),
        "character_refs": roles.count("character_ref"),
        "illustrations": sum(1 for r in roles if r not in ("thumbnail_bg", "character_ref")),
        "missing_images": len(missing_images),
        "structural_errors": struct_errors,
        "guard_errors": guard["errors"],
        "guard_warnings": [*conv_warnings, *guard["warnings"]],
        "guard_stats": guard["stats"],
        "passed": not struct_errors and not guard["errors"],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="story_package.json -> script_plan.json + image_jobs.json")
    ap.add_argument("--package", required=True)
    ap.add_argument("--channel", default=DEFAULT_CHANNEL)
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--attest-fictional", action="store_true", help="Khi nạp gói chapters[], ghi real_entity_check=verified_fictional")
    ap.add_argument("--strict-exit", action="store_true")
    args = ap.parse_args()
    res = run_adapter(
        Path(args.package),
        args.channel,
        Path(args.out_dir) if args.out_dir else None,
        attest_fictional=bool(args.attest_fictional),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 1 if (args.strict_exit and not res["passed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
