#!/usr/bin/env python3
"""
Channel Deliverables Hub & Cache Lifecycle Manager (`channel_hub.py`)

Separates clean, publish-ready channel folders (`channels/<channel_id>/<episode_slug>/`)
from heavy working sandboxes (`runs/<channel_id>/<episode_slug>/`) while keeping
100% compatibility with `project_isolation.py` and per-channel SQLite registries.

Key guarantees:
  - Uses NTFS hardlinks (`os.link`) by default on the same drive -> 0 MB extra disk usage.
  - Never modifies or deletes source footage (`sources/`), `script_plan.json`, or SQLite DBs.
  - Only cleans `_cache/` directories whose parent stream already contains a rendered `.mp4` (> 5 MB).
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_CHANNELS_DIR = ROOT_DIR / "config" / "channels"
RUNS_DIR = ROOT_DIR / "runs"
CHANNELS_HUB_DIR = ROOT_DIR / "channels"

_DELIVERABLE_EXACT_NAMES = frozenset(
    {
        "post_package.md",
        "social_posts.md",
        "editorial_article.md",
        "bilingual_review.md",
        "subtitles.srt",
    }
)
_MP4_EXCLUDE_TOKENS = ("preview", "_tmp", "_test", "_silent", "_raw", "debug", "contact_sheet", "clean_visual")
_THUMB_PREFIXES = ("thumbnail_", "thumb_ab")
_THUMB_EXCLUDE_TOKENS = ("thumb_bg", "feed_preview", "squint", "contact_sheet")
_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_STREAM_DIRS = ("long", "short")


def _link_or_copy(src: Path, dst: Path, *, force_copy: bool = False) -> str:
    """Create a hardlink (default, 0 extra bytes) or copy `src` -> `dst`."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        try:
            if not force_copy and os.path.samefile(src, dst):
                return "unchanged"
        except OSError:
            pass
        dst.unlink()
    if not force_copy:
        try:
            os.link(src, dst)
            return "hardlinked"
        except OSError:
            pass
    shutil.copy2(src, dst)
    return "copied"


def _is_final_mp4(path: Path) -> bool:
    if path.suffix.lower() != ".mp4":
        return False
    low = path.name.lower()
    if any(tok in low for tok in _MP4_EXCLUDE_TOKENS):
        return False
    try:
        return path.stat().st_size >= 1_000_000  # >= 1 MB
    except OSError:
        return False


def _is_deliverable_file(path: Path) -> bool:
    if not path.is_file():
        return False
    low = path.name.lower()
    if low in _DELIVERABLE_EXACT_NAMES:
        return True
    if path.suffix.lower() == ".srt":
        return low != "voiceover.srt"
    if path.suffix.lower() in _IMAGE_EXTS and low.startswith(_THUMB_PREFIXES):
        if any(tok in low for tok in _THUMB_EXCLUDE_TOKENS):
            return False
        return True
    if _is_final_mp4(path):
        return True
    return False


def _collect_stream_deliverables(stream_dir: Path) -> list[Path]:
    if not stream_dir.is_dir():
        return []
    files = [p for p in sorted(stream_dir.iterdir()) if _is_deliverable_file(p)]
    return files


def export_channel_deliverables(
    channel_id: str,
    *,
    force_copy: bool = False,
) -> dict[str, Any]:
    """Export all publish-ready deliverables for one channel into `channels/<channel_id>/`."""
    cfg_path = CONFIG_CHANNELS_DIR / f"{channel_id}.json"
    cfg: dict[str, Any] = {}
    if cfg_path.is_file():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))

    hub_dir = CHANNELS_HUB_DIR / channel_id
    hub_dir.mkdir(parents=True, exist_ok=True)

    run_ch_dir = RUNS_DIR / channel_id
    episodes_summary: list[dict[str, Any]] = []
    exported_files_count = 0

    if run_ch_dir.is_dir():
        for ep_dir in sorted(p for p in run_ch_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
            ep_slug = ep_dir.name
            ep_hub_dir = hub_dir / ep_slug

            root_files = _collect_stream_deliverables(ep_dir)
            long_dir = ep_dir / "long"
            short_dir = ep_dir / "short"
            long_files = _collect_stream_deliverables(long_dir)
            short_files = _collect_stream_deliverables(short_dir)
            named_substreams = [
                (sub_d.name, _collect_stream_deliverables(sub_d))
                for sub_d in sorted(ep_dir.iterdir())
                if sub_d.is_dir() and sub_d.name.lower().startswith(("short_", "long_"))
            ]
            named_substreams = [(sname, sfiles) for sname, sfiles in named_substreams if sfiles]

            if not (root_files or long_files or short_files or named_substreams):
                continue

            ep_hub_dir.mkdir(parents=True, exist_ok=True)
            linked_names: list[str] = []
            expected_rel: set[str] = set()

            for f in root_files:
                _link_or_copy(f, ep_hub_dir / f.name, force_copy=force_copy)
                linked_names.append(f.name)
                expected_rel.add(f.name)
                exported_files_count += 1

            for f in long_files:
                _link_or_copy(f, ep_hub_dir / f.name, force_copy=force_copy)
                linked_names.append(f.name)
                expected_rel.add(f.name)
                exported_files_count += 1

            for f in short_files:
                _link_or_copy(f, ep_hub_dir / "short" / f.name, force_copy=force_copy)
                rel_name = f"short/{f.name}"
                linked_names.append(rel_name)
                expected_rel.add(rel_name)
                exported_files_count += 1

            for sname, sfiles in named_substreams:
                for f in sfiles:
                    _link_or_copy(f, ep_hub_dir / sname / f.name, force_copy=force_copy)
                    rel_name = f"{sname}/{f.name}"
                    linked_names.append(rel_name)
                    expected_rel.add(rel_name)
                    exported_files_count += 1

            # Prune stale hardlinks/files in ep_hub_dir that are no longer deliverables
            for existing in list(ep_hub_dir.rglob("*")):
                if existing.is_file():
                    rel_posix = existing.relative_to(ep_hub_dir).as_posix()
                    if rel_posix not in expected_rel:
                        existing.unlink(missing_ok=True)

            long_mp4s = [n for n in linked_names if n.lower().endswith(".mp4") and not n.startswith("short/")]
            short_mp4s = [n for n in linked_names if n.lower().endswith(".mp4") and n.startswith("short/")]
            thumbs = [n for n in linked_names if Path(n).suffix.lower() in _IMAGE_EXTS]
            has_post = any(n.endswith("post_package.md") for n in linked_names)
            has_social = any(n.endswith("social_posts.md") for n in linked_names)
            has_srt = any(n.lower().endswith(".srt") for n in linked_names)

            episodes_summary.append(
                {
                    "slug": ep_slug,
                    "hub_dir": str(ep_hub_dir),
                    "run_dir": str(ep_dir),
                    "files_count": len(linked_names),
                    "long_mp4": long_mp4s[0] if long_mp4s else "",
                    "short_mp4": short_mp4s[0] if short_mp4s else "",
                    "thumbnail": thumbs[0] if thumbs else "",
                    "has_post_package": has_post,
                    "has_social_posts": has_social,
                    "has_srt": has_srt,
                }
            )

    _write_channel_overview(channel_id, cfg, hub_dir, episodes_summary)
    profile = cfg.get("pipeline_profile") or {}
    return {
        "channel_id": channel_id,
        "status": str(profile.get("status") or cfg.get("status") or "unknown"),
        "display_name": str(cfg.get("channel_name") or cfg.get("display_name") or channel_id),
        "market": str(profile.get("market") or cfg.get("language") or ""),
        "episodes_count": len(episodes_summary),
        "exported_files": exported_files_count,
        "hub_dir": str(hub_dir),
        "episodes": episodes_summary,
    }


def _write_channel_overview(
    channel_id: str,
    cfg: dict[str, Any],
    hub_dir: Path,
    episodes: list[dict[str, Any]],
) -> Path:
    display_name = str(cfg.get("channel_name") or cfg.get("display_name") or channel_id)
    handle = str(cfg.get("channel_handle") or cfg.get("handle") or "")
    profile = cfg.get("pipeline_profile") or {}
    status = str(profile.get("status") or cfg.get("status") or "unknown")
    market = str(profile.get("market") or cfg.get("language") or "")
    archetype = str((cfg.get("compliance_policy") or {}).get("production_archetype") or "")
    skill_name = str(profile.get("channel_skill") or "")
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")

    lines = [
        f"# {display_name} (`{channel_id}`)",
        "",
        f"- **Trạng thái:** `{status}` | **Thị trường:** `{market}` | **Archetype:** `{archetype}`"
        + (f" | **Handle:** `{handle}`" if handle else ""),
        f"- **Cấu hình kênh:** `config/channels/{channel_id}.json`",
        f"- **SQLite Registry:** `data/{channel_id}.db`",
        f"- **Xưởng dựng (Working Runs):** `runs/{channel_id}/`",
    ]
    if skill_name:
        lines.append(f"- **Skill DNA kênh:** `.agents/skills/{skill_name}/SKILL.md`")
    lines.extend(
        [
            f"- **Cập nhật lần cuối:** {now_str} *(Hardlink 0 MB dung lượng tăng thêm)*",
            "",
            f"## Danh Sách Tập Đã Xuất Thành Phẩm ({len(episodes)} tập)",
            "",
        ]
    )

    if not episodes:
        lines.append("_Chưa có tập nào xuất thành phẩm vào tủ kênh này._")
    else:
        lines.extend(
            [
                "| Tập (`episode_slug`) | Video Dài | Short 9:16 | Thumbnail | Metadata (`post_package` / `social` / `SRT`) |",
                "| :--- | :---: | :---: | :---: | :---: |",
            ]
        )
        for ep in episodes:
            l_cell = f"`{ep['long_mp4']}`" if ep["long_mp4"] else "—"
            s_cell = f"`{ep['short_mp4']}`" if ep["short_mp4"] else "—"
            t_cell = f"`{ep['thumbnail']}`" if ep["thumbnail"] else "—"
            meta_flags = [
                "post" if ep["has_post_package"] else "",
                "social" if ep["has_social_posts"] else "",
                "srt" if ep["has_srt"] else "",
            ]
            m_cell = ", ".join(x for x in meta_flags if x) or "—"
            lines.append(f"| `{ep['slug']}` | {l_cell} | {s_cell} | {t_cell} | {m_cell} |")

    overview_path = hub_dir / "CHANNEL_OVERVIEW.md"
    overview_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return overview_path


def export_all_channels(*, force_copy: bool = False) -> dict[str, Any]:
    """Export deliverables for all configured channels and write `channels/INDEX.md`."""
    channel_ids = sorted(p.stem for p in CONFIG_CHANNELS_DIR.glob("*.json")) if CONFIG_CHANNELS_DIR.is_dir() else []
    results = [export_channel_deliverables(cid, force_copy=force_copy) for cid in channel_ids]

    CHANNELS_HUB_DIR.mkdir(parents=True, exist_ok=True)
    now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "# Tủ Quản Lý Thành Phẩm Theo Kênh (`channels/`)",
        "",
        f"> Tự động tổng hợp bởi `studio_pipeline.py export-deliverables` lúc {now_str}.",
        "> Mỗi file trong `channels/<channel_id>/` được tạo bằng **NTFS Hardlink** tới thành phẩm gốc trong `runs/` (tốn **0 MB** dung lượng bổ sung).",
        "",
        "| Channel ID | Tên Kênh | Trạng Thái | Thị Trường | Số Tập Sẵn Sàng | File Thành Phẩm |",
        "| :--- | :--- | :---: | :---: | :---: | :---: |",
    ]
    total_eps = 0
    total_files = 0
    for r in results:
        total_eps += r["episodes_count"]
        total_files += r["exported_files"]
        lines.append(
            f"| [`{r['channel_id']}`]({r['channel_id']}/CHANNEL_OVERVIEW.md) | {r['display_name']} | `{r['status']}` | `{r['market']}` | {r['episodes_count']} | {r['exported_files']} |"
        )
    lines.extend(
        [
            "",
            f"**Tổng cộng:** {len(results)} kênh — {total_eps} tập sẵn sàng — {total_files} file thành phẩm.",
            "",
            "## Lệnh Bảo Trì Nhanh",
            "",
            "```powershell",
            '# Cập nhật lại tủ thành phẩm toàn bộ kênh:',
            '& "D:\\social-video-pipeline\\.venv\\Scripts\\python.exe" "D:\\social-video-pipeline\\src\\studio_pipeline.py" export-deliverables --all',
            "",
            '# Dọn _cache trung gian của các tập đã render xong MP4:',
            '& "D:\\social-video-pipeline\\.venv\\Scripts\\python.exe" "D:\\social-video-pipeline\\src\\studio_pipeline.py" clean-cache --all',
            "```",
        ]
    )
    index_path = CHANNELS_HUB_DIR / "INDEX.md"
    index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {
        "index_path": str(index_path),
        "channels_count": len(results),
        "total_episodes": total_eps,
        "total_files": total_files,
        "channels": results,
    }


def clean_completed_caches(
    channel_id: str = "",
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Remove `_cache` directories whose parent stream already contains a rendered MP4 (> 5 MB)."""
    base_dir = (RUNS_DIR / channel_id) if channel_id else RUNS_DIR
    cleaned: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    reclaimed_bytes = 0

    if base_dir.is_dir():
        for root, dirs, _ in os.walk(base_dir):
            if "_cache" in dirs:
                cache_path = Path(root) / "_cache"
                dirs.remove("_cache")
                parent = cache_path.parent
                mp4s = [
                    p
                    for p in parent.iterdir()
                    if p.is_file() and p.suffix.lower() == ".mp4" and p.stat().st_size > 5 * 1024 * 1024
                ]
                size_bytes = sum(f.stat().st_size for f in cache_path.rglob("*") if f.is_file())
                rel = str(cache_path.relative_to(ROOT_DIR))
                if mp4s:
                    if not dry_run:
                        shutil.rmtree(cache_path, ignore_errors=True)
                    reclaimed_bytes += size_bytes
                    cleaned.append({"path": rel, "size_mb": round(size_bytes / (1024 * 1024), 2)})
                else:
                    skipped.append({"path": rel, "size_mb": round(size_bytes / (1024 * 1024), 2)})

    return {
        "channel_id": channel_id or "ALL",
        "dry_run": dry_run,
        "cleaned_count": len(cleaned),
        "skipped_count": len(skipped),
        "reclaimed_mb": round(reclaimed_bytes / (1024 * 1024), 2),
        "reclaimed_gb": round(reclaimed_bytes / (1024 * 1024 * 1024), 2),
        "cleaned": cleaned,
        "skipped": skipped,
    }
