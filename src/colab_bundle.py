#!/usr/bin/env python3
"""
Portable Episode Bundle Packer & Path Rewriter for Google Colab Cloud Acceleration.

Respects `project_isolation.py`: packs ONLY assets belonging to the target episode root
plus pipeline code/config/fonts so the episode can render cleanly on Linux Google Colab.

Usage:
  # 1. Pack an episode locally into a Colab-ready zip (upload to Google Drive / Colab):
  python src/colab_bundle.py pack --plan runs/goc_nhin_vu/<slug>/long/script_plan.json

  # 2. Inside Colab (called automatically by colab_video_accelerator.ipynb):
  python src/colab_bundle.py rewrite-plan --plan /content/work/episode/long/script_plan.json --episode-root /content/work/episode
"""
from __future__ import annotations

import argparse
import json
import os
import zipfile
from pathlib import Path
from typing import Any

from project_isolation import (
    check_media_path_in_episode,
    collect_plan_media_refs,
    resolve_episode_root,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _to_rel_posix(raw_path: str, episode_root: Path) -> str | None:
    if not raw_path or not isinstance(raw_path, str):
        return None
    p = Path(raw_path)
    try:
        rel = p.resolve().relative_to(episode_root.resolve())
        return rel.as_posix()
    except Exception:
        return None


def _rewrite_value(val: Any, episode_root: Path, mode: str) -> Any:
    """
    mode='pack'    : rewrite absolute local paths inside episode_root -> '__EPISODE__/<rel_posix>'
    mode='unpack'  : rewrite '__EPISODE__/<rel_posix>' -> '<episode_root>/<rel_posix>'
    """
    if isinstance(val, dict):
        return {k: _rewrite_value(v, episode_root, mode) for k, v in val.items()}
    if isinstance(val, list):
        return [_rewrite_value(v, episode_root, mode) for v in val]
    if isinstance(val, str):
        if mode == "pack":
            rel = _to_rel_posix(val, episode_root)
            if rel is not None:
                return f"__EPISODE__/{rel}"
        elif mode == "unpack":
            if val.startswith("__EPISODE__/"):
                rel = val[len("__EPISODE__/"):]
                return str((episode_root / rel).resolve())
    return val


def pack_episode(plan_path: Path, out_zip: Path | None = None, include_code: bool = True) -> Path:
    plan_path = plan_path.resolve()
    if not plan_path.exists():
        raise FileNotFoundError(f"Plan not found: {plan_path}")

    run_dir = plan_path.parent
    episode_root = resolve_episode_root(run_dir).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    # Enforce Zero Cross-Project B-Roll Leakage before packing
    media_refs = collect_plan_media_refs(plan, run_dir)
    media_files: set[Path] = set()
    for ref in media_refs:
        p = Path(ref["path"]).resolve()
        ok, reason = check_media_path_in_episode(
            p, episode_root, allow_shared_assets=bool(ref.get("allow_assets", False))
        )
        if not ok:
            raise RuntimeError(f"[colab_bundle] BLOCKED cross-project source ({ref['label']}): {reason}")
        if p.exists():
            media_files.add(p)

    # Include voiceover + srt + editorial if already generated locally (so Colab can --reuse-voiceover!)
    extra_run_files = [
        run_dir / "voiceover.mp3",
        run_dir / "voiceover.srt",
        run_dir / "narration_directed.txt",
        episode_root / "editorial_article.md",
    ]
    for ef in extra_run_files:
        if ef.exists() and ef.is_file():
            media_files.add(ef.resolve())

    # Include custom thumbnail bg image if inside episode_root
    thumb_cfg = plan.get("thumbnail") or {}
    if isinstance(thumb_cfg, dict):
        for tk in ("bg_image_path", "bg_video_path"):
            tv = (thumb_cfg.get(tk) or "").strip()
            if tv:
                tp = Path(tv).resolve()
                ok, _ = check_media_path_in_episode(tp, episode_root, allow_shared_assets=True)
                if ok and tp.exists():
                    media_files.add(tp)

    portable_plan = _rewrite_value(plan, episode_root, mode="pack")
    plan_rel = plan_path.relative_to(episode_root).as_posix()

    if out_zip is None:
        out_zip = episode_root / f"colab_bundle_{episode_root.name}_{run_dir.name}.zip"
    out_zip = out_zip.resolve()
    out_zip.parent.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_STORED) as zf:
        # 1. Portable manifest & rewritten script_plan.json
        manifest = {
            "episode_name": episode_root.name,
            "plan_rel_path": plan_rel,
            "file_count": len(media_files),
            "include_code": include_code,
        }
        zf.writestr("bundle_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        zf.writestr(
            f"episode/{plan_rel}",
            json.dumps(portable_plan, ensure_ascii=False, indent=2),
        )

        # 2. Episode media & voiceover files
        for mf in sorted(media_files):
            try:
                rel = mf.relative_to(episode_root).as_posix()
                zf.write(mf, arcname=f"episode/{rel}")
            except ValueError:
                pass

        # 3. Pipeline code, channel configs, and fonts
        if include_code:
            for py_f in sorted((REPO_ROOT / "src").glob("*.py")):
                zf.write(py_f, arcname=f"pipeline/src/{py_f.name}")
            cfg_dir = REPO_ROOT / "config" / "channels"
            if cfg_dir.exists():
                for cfg_f in sorted(cfg_dir.glob("*.json")):
                    zf.write(cfg_f, arcname=f"pipeline/config/channels/{cfg_f.name}")
            assets_dir = REPO_ROOT / "assets"
            if assets_dir.exists():
                for af in sorted(assets_dir.rglob("*")):
                    if af.is_file() and af.suffix.lower() in {".ttf", ".otf", ".png", ".jpg", ".json"}:
                        rel_a = af.relative_to(REPO_ROOT).as_posix()
                        zf.write(af, arcname=f"pipeline/{rel_a}")

    size_mb = out_zip.stat().st_size / (1024 * 1024)
    print(f"Packed Colab bundle -> {out_zip} ({size_mb:.1f} MB, {len(media_files)} episode files)")
    return out_zip


def rewrite_plan_for_root(plan_path: Path, episode_root: Path) -> Path:
    plan_path = plan_path.resolve()
    episode_root = episode_root.resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    rewritten = _rewrite_value(plan, episode_root, mode="unpack")
    plan_path.write_text(json.dumps(rewritten, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Rewrote plan paths for root {episode_root} -> {plan_path}")
    return plan_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Pack/unpack episode bundles for Google Colab")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_pack = sub.add_parser("pack", help="Pack an episode into a Colab-ready zip")
    p_pack.add_argument("--plan", required=True, help="Path to script_plan.json")
    p_pack.add_argument("--out", default=None, help="Output zip path")
    p_pack.add_argument("--no-code", action="store_true", help="Exclude pipeline src/config/assets")

    p_rw = sub.add_parser("rewrite-plan", help="Rewrite __EPISODE__/ paths inside Colab")
    p_rw.add_argument("--plan", required=True, help="Path to unpacked script_plan.json")
    p_rw.add_argument("--episode-root", required=True, help="Unpacked episode root directory")

    args = parser.parse_args()
    if args.cmd == "pack":
        pack_episode(
            Path(args.plan),
            out_zip=Path(args.out) if args.out else None,
            include_code=not args.no_code,
        )
    elif args.cmd == "rewrite-plan":
        rewrite_plan_for_root(Path(args.plan), Path(args.episode_root))


if __name__ == "__main__":
    main()
