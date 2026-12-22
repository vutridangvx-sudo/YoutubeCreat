"""
Story Package Converter (`story_package_converter.py`)
=====================================================

Gemini Cloud hands over fiction as a *chapter-based* package (`chapters[]`, each with
`narration_ja` + `illustration_prompts[]`, metadata under `youtube_metadata`,
`thumbnail_concept`). `story_package_adapter.py` reads a *scene-based* package
(`scenes[]`, `title_options`, `thumbnail`). This module only reshapes the container;
it never edits narration or any other literary content.

Mapping:
  chapters[i]                      -> scenes[] (one scene per illustration prompt)
  chapters[i].narration_ja         -> split into one block per illustration prompt, on blank-line
                                      paragraph boundaries only, in order, text unchanged
  illustration_prompts[j].prompt_en-> scenes[].image_prompt_en
  chapter_title_ja                 -> chapters[].title_ja
  youtube_metadata.title_options   -> title_options (strings, `title_ja`)
  youtube_metadata.description_ja  -> description_ja
  thumbnail_concept                -> thumbnail {background_prompt_en, overlay_text_lines}

`originality_declaration.real_entity_check` is never rewritten unless the caller passes
`--attest-fictional` (an explicit human attestation, recorded in `_converter`).

Usage:
  python src/story_package_converter.py --in <package.json> --out <ep>/story_package.json [--attest-fictional]
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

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
    """Return `(scene_based_package, warnings)`."""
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


def main() -> int:
    ap = argparse.ArgumentParser(description="chapter-based story package -> scene-based story_package.json")
    ap.add_argument("--in", dest="src", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--attest-fictional", action="store_true", help="ghi real_entity_check=verified_fictional (xác nhận của con người)")
    args = ap.parse_args()
    pkg = json.loads(Path(args.src).read_text(encoding="utf-8"))
    out, warnings = convert_package(pkg, attest_fictional=args.attest_fictional)
    dst = Path(args.out)
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"out": str(dst), "scenes": len(out["scenes"]), "warnings": warnings}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
