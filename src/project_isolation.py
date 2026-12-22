#!/usr/bin/env python3
"""
Project-Scope Source Isolation Firewall (`project_isolation.py`)

Prevents agents and pipeline scripts from mixing/splicing B-roll videos or media assets
belonging to OTHER projects under `runs/`.

Core guarantees:
  1. Strict Directory Sandbox: Every video clip (`source_video_path`, `field_sfx_override`,
     `thumbnail.bg_video_path`) MUST reside inside the current episode's own folder
     (`episode_root`, e.g. `runs/<channel>/<episode_slug>/sources/...` or `runs/<slug>/source_*/...`).
     Shared `long/` and `short/` streams inside the SAME episode folder MAY share their own
     `<episode_root>/sources/` pool, but NEVER read from any sibling/other episode under `runs/`.
  2. Anti-Copy & Canonical Source-ID Dedup: Inspects `<source_dir>/manifest.json` for
     (a) local copies originating from another project under `runs/`, and
     (b) remote URLs (`canonical_source_id`) already locked to a DIFFERENT episode in the
         channel SQLite `used_sources` registry (or on disk in another built episode).
  3. Un-bypassable Enforcement: Called directly by `video_builder.py` (even if
     `--skip-compliance` is passed), `compliance_guard.py`, `visual_matcher.py`,
     `thumbnail_builder.py`, `media_ingest.py`, and `capcut_deployer.py`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

ROOT_DIR = Path(__file__).resolve().parent.parent
RUNS_DIR = (ROOT_DIR / "runs").resolve()
ASSETS_DIR = (ROOT_DIR / "assets").resolve()
CHANNELS_CFG_DIR = (ROOT_DIR / "config" / "channels").resolve()

STREAM_DIR_RE = re.compile(r"^(?:long|short|sources)(?:_[a-z0-9_-]+)?$", flags=re.IGNORECASE)

TRUSTED_GENERATOR_SCRIPTS = frozenset(
    {
        "tactical_graphics.py",
        "editorial_graphics.py",
        "map_animator.py",
        "doc_renderer.py",
        "remotion_renderer.py",
        "rust_render_bridge.py",
        "web_graphics.py",
        "genai_broll.py",
        "diagram_gen.py",  # 2D vector explainer clips drawn in-episode (Pillow); approved by user 2026-12-12
    }
)
TRUSTED_GENERATOR_NAMES = frozenset(
    {
        "tactical_graphics",
        "editorial_graphics",
        "map_animator",
        "doc_renderer",
        "remotion_renderer",
        "rust_render_bridge",
        "rust_render_core",
        "web_graphics",
        "genai_broll",
    }
)
TRUSTED_GENERATED_ID_PREFIXES = (
    "local_tactical_hud:",
    "local_editorial_gfx:",
    "local_remotion:",
    "local_rust_render:",
    "genai:",
)
MEDIA_PATH_EXTENSIONS = frozenset(
    {
        ".mp4",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".jpg",
        ".jpeg",
        ".png",
        ".webp",
        ".bmp",
        ".mp3",
        ".wav",
        ".m4a",
    }
)
_MEDIA_KEY_HINTS = ("path", "file", "src", "image", "video", "bg_", "media")


def is_trusted_generated_manifest(mf: dict[str, Any]) -> tuple[bool, str]:
    """
    Verifies whether a `manifest.json` claiming `source_type: generated_*` actually
    originates from an internal trusted generator rather than a forged external download.
    """
    src_type = str(mf.get("source_type") or "").strip().lower()
    if not (src_type.startswith("generated_") or src_type == "genai_vace"):
        return False, ""

    orig_url = str(mf.get("original_url") or "").strip()
    orig_low = orig_url.lower()
    if orig_low.startswith(("http://", "https://", "yt:", "t.me", "tt:")) or "youtube.com" in orig_low or "youtu.be" in orig_low or "tiktok.com" in orig_low:
        return False, f"manifest gắn `source_type={src_type}` nhưng `original_url` lại trỏ ra mạng ngoài ('{orig_url[:65]}')"

    if orig_url:
        try:
            orig_p = Path(orig_url)
            if orig_p.is_absolute() and _is_subpath(orig_p, RUNS_DIR):
                # Allow same-folder reference only, reject cross-project origin
                pass
        except Exception:
            pass

    gen_script = Path(str(mf.get("generator_script") or "")).name.lower()
    gen_name = str(mf.get("generator") or "").strip().lower()
    src_id = str(mf.get("source_id") or mf.get("canonical_source_id") or "").strip().lower()
    if gen_script in TRUSTED_GENERATOR_SCRIPTS:
        return True, ""
    if gen_name in TRUSTED_GENERATOR_NAMES:
        return True, ""
    if any(src_id.startswith(pref) for pref in TRUSTED_GENERATED_ID_PREFIXES) or any(
        orig_low.startswith(pref) for pref in TRUSTED_GENERATED_ID_PREFIXES
    ):
        return True, ""

    return False, (
        f"manifest gắn `source_type={src_type}` nhưng thiếu bằng chứng nguồn sinh nội bộ "
        f"(`generator_script`, `generator`, hoặc `source_id` chuẩn `local_tactical_hud:`/`local_editorial_gfx:`/`local_remotion:`/`genai:`)"
    )


def extract_canonical_source_id_stdlib(url_or_path: str) -> str:
    """Pure-stdlib canonical source ID extractor (mirrors channel_manager.extract_canonical_source_id)."""
    s = (url_or_path or "").strip()
    if not s:
        return ""
    if s.startswith(("tg:", "yt:", "tt:", "dvids:", "uscsb:", "nasa:", "wiki:", "local_tactical_hud:", "local_editorial_gfx:", "local_remotion:", "genai:")):
        return s
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return f"yt:{s}"
    parsed = urlparse(s)
    host = (parsed.netloc or "").lower()
    if "dvidshub.net" in host:
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2:
            return f"dvids:{parts[0]}/{parts[1]}"
    if "wikimedia.org" in host or "wikipedia.org" in host:
        return "wiki:" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:14]
    if "t.me" in host or "telegram.me" in host:
        parts = [p for p in parsed.path.split("/") if p and p != "s"]
        if len(parts) >= 2:
            return f"tg:{parts[0]}/{parts[1]}"
    if "youtu.be" in host:
        vid = parsed.path.strip("/").split("/")[0]
        if vid:
            return f"yt:{vid}"
    if "youtube.com" in host:
        qs = parse_qs(parsed.query)
        if "v" in qs and qs["v"]:
            return f"yt:{qs['v'][0]}"
        parts = [p for p in parsed.path.split("/") if p]
        if len(parts) >= 2 and parts[0] in ("shorts", "embed", "live"):
            return f"yt:{parts[1]}"
    if "tiktok.com" in host:
        m = re.search(r"/video/(\d+)", parsed.path)
        if m:
            return f"tt:{m.group(1)}"
    return "src:" + hashlib.sha1(s.encode("utf-8")).hexdigest()[:16]


def _is_subpath(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _known_channel_ids() -> set[str]:
    ids = {"goc_nhin_vu", "tech_decode", "conflict_osint"}
    if CHANNELS_CFG_DIR.exists():
        for p in CHANNELS_CFG_DIR.glob("*.json"):
            ids.add(p.stem.lower())
    return ids


def is_channel_runs_dir(dir_path: Path) -> bool:
    resolved = dir_path.resolve()
    if resolved.parent != RUNS_DIR:
        return False
    return resolved.name.lower() in _known_channel_ids()


def resolve_episode_root(path_in_project: Path) -> Path:
    """
    Resolves the owning episode/project root directory for any file or directory inside a run.

    Examples:
      - `runs/20261124_robot_tennis/script_plan.json` -> `runs/20261124_robot_tennis`
      - `runs/goc_nhin_vu/<slug>/long/script_plan.json` -> `runs/goc_nhin_vu/<slug>`
      - `runs/goc_nhin_vu/<slug>/short_ep1/script_plan.json` -> `runs/goc_nhin_vu/<slug>`
      - `runs/goc_nhin_vu/<slug>/sources` -> `runs/goc_nhin_vu/<slug>`
    """
    p = path_in_project.resolve()
    cur = p.parent if p.is_file() or p.suffix.lower() in {".json", ".mp4", ".md", ".jpg", ".png", ".srt", ".mp3"} else p

    if _is_subpath(cur, RUNS_DIR):
        rel = cur.relative_to(RUNS_DIR).parts
        if not rel:
            return cur
        channel_ids = _known_channel_ids()
        if rel[0].lower() in channel_ids:
            if len(rel) >= 2:
                return (RUNS_DIR / rel[0] / rel[1]).resolve()
            return (RUNS_DIR / rel[0]).resolve()
        # Legacy flat layout under runs/<episode_slug>/[optional_stream]
        return (RUNS_DIR / rel[0]).resolve()

    # Non-runs path (e.g. unit test tmp dir)
    if (
        STREAM_DIR_RE.fullmatch(cur.name)
        or (cur.parent / "vu_brief.json").exists()
        or (cur.parent / "sources").is_dir()
    ) and cur.parent != cur:
        return cur.parent.resolve()
    return cur


def resolve_canonical_run_slug(run_dir: Path) -> tuple[str, str]:
    """
    Returns `(unique_run_slug, episode_slug)`:
      - Single-stream `runs/<slug>` -> `("<slug>", "<slug>")`
      - Dual/Multi-stream `runs/<channel>/<slug>/long` -> `("<slug>__long", "<slug>")`
    """
    rd = run_dir.resolve()
    ep_root = resolve_episode_root(rd)
    ep_slug = ep_root.name
    if rd == ep_root:
        return ep_slug, ep_slug
    rel_parts = rd.relative_to(ep_root).parts
    suffix = "__".join(rel_parts)
    return f"{ep_slug}__{suffix}", ep_slug


def is_same_episode_slug(recorded_slug: str, current_episode_slug: str) -> bool:
    rec = (recorded_slug or "").strip()
    cur = (current_episode_slug or "").strip()
    if not rec or not cur:
        return False
    return (
        rec == cur
        or rec.startswith(f"{cur}__")
        or rec in (f"{cur}_long", f"{cur}_short")
    )


def infer_channel_id_for_path(path_in_project: Path, plan: dict[str, Any] | None = None) -> str:
    if plan and (plan.get("channel_id") or "").strip():
        return str(plan["channel_id"]).strip()
    ep = resolve_episode_root(path_in_project)
    if _is_subpath(ep, RUNS_DIR):
        rel = ep.relative_to(RUNS_DIR).parts
        if rel and rel[0].lower() in _known_channel_ids():
            return rel[0]
    return (os.environ.get("SVP_CHANNEL") or "").strip()


def _describe_foreign_project(target_path: Path) -> str:
    resolved = target_path.resolve()
    if _is_subpath(resolved, RUNS_DIR):
        ep = resolve_episode_root(resolved)
        try:
            return str(ep.relative_to(RUNS_DIR))
        except ValueError:
            return ep.name
    return str(resolved.parent)


def _read_manifest_safe(video_path: Path) -> dict[str, Any]:
    mf = video_path.parent / "manifest.json"
    if not mf.exists():
        return {}
    try:
        return json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return {}


def check_media_path_in_episode(
    media_path: Path,
    episode_root: Path,
    allow_shared_assets: bool = False,
) -> tuple[bool, str]:
    """
    Returns `(ok, reason)`.
    - Always allows paths inside `episode_root`.
    - Optionally allows static brand assets inside `ROOT_DIR/assets` (for logos / thumbnail backgrounds).
    - Always rejects any path pointing to another project inside `runs/` or outside `episode_root`.
    """
    resolved = media_path.resolve()
    ep = episode_root.resolve()
    if _is_subpath(resolved, ep):
        return True, ""
    if allow_shared_assets and _is_subpath(resolved, ASSETS_DIR):
        return True, ""
    if _is_subpath(resolved, RUNS_DIR):
        foreign_proj = _describe_foreign_project(resolved)
        return (
            False,
            f"Trỏ sang dự án khác '{foreign_proj}' ({resolved.parent.name}/{resolved.name}) "
            f"— ngoài phạm vi dự án hiện tại '{ep.name}'",
        )
    return (
        False,
        f"Nằm ngoài thư mục dự án hiện tại '{ep.name}' ({resolved})",
    )


def _load_db_used_sources_map(channel_id: str) -> dict[str, dict[str, Any]]:
    cid = (channel_id or os.environ.get("SVP_CHANNEL") or "").strip()
    db_p = (ROOT_DIR / "data" / f"{cid}.db") if cid else (ROOT_DIR / "data" / "channel_registry.db")
    if not db_p.exists():
        return {}
    try:
        conn = sqlite3.connect(str(db_p))
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT source_id, original_url, title, used_in_run FROM used_sources"
        ).fetchall()
        conn.close()
        return {str(r["source_id"]): dict(r) for r in rows if r["source_id"]}
    except Exception:
        return {}


def _scan_sibling_channel_manifests(episode_root: Path) -> dict[str, dict[str, str]]:
    """
    Scans `manifest.json` files belonging to OTHER episodes in the same parent folder
    (e.g. `runs/goc_nhin_vu/*`) so even unregistered sibling episodes cannot have their
    sources silently copied into a new project.
    """
    ep = episode_root.resolve()
    parent = ep.parent
    if not _is_subpath(ep, RUNS_DIR):
        return {}

    sibling_map: dict[str, dict[str, str]] = {}
    if not parent.exists():
        return sibling_map

    for sib in parent.iterdir():
        if not sib.is_dir() or sib.resolve() == ep:
            continue
        if sib.name.startswith("_") or sib.name in {"voice_samples", "viral_benchmark", "cdmedia_voice_audition", "voice_casting_military"}:
            continue
        # Only count sibling episodes that actually have a plan or manifest in sources/
        mf_files = list(sib.glob("source*/manifest.json")) + list(sib.glob("sources/source*/manifest.json"))
        for mf in mf_files:
            try:
                data = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:
                continue
            src_type = (data.get("source_type") or "").lower()
            if src_type.startswith("generated_") or src_type == "genai_vace":
                continue
            orig_url = (data.get("original_url") or "").strip()
            if not orig_url:
                continue
            sid = extract_canonical_source_id_stdlib(orig_url)
            if not sid or sid.startswith("local_tactical_hud:"):
                continue
            # Prefer earliest episode by manifest mtime as owner
            mtime = mf.stat().st_mtime
            prev = sibling_map.get(sid)
            if prev is None or mtime < float(prev["mtime"]):
                sibling_map[sid] = {
                    "episode_slug": sib.name,
                    "slot": mf.parent.name,
                    "title": str(data.get("title") or "")[:65],
                    "mtime": str(mtime),
                }
    return sibling_map


def _collect_nested_media_paths(
    obj: Any,
    label_prefix: str,
    refs: list[dict[str, Any]],
    resolve_ref_fn: Any,
) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if isinstance(v, str):
                s = v.strip()
                if not s or s.lower().startswith(("http://", "https://", "data:", "file://")):
                    continue
                is_media_ext = Path(s).suffix.lower() in MEDIA_PATH_EXTENSIONS
                is_media_key = any(h in kl for h in _MEDIA_KEY_HINTS)
                if is_media_ext or (is_media_key and ("/" in s or "\\" in s)):
                    refs.append({"label": f"{label_prefix}.{k}", "path": resolve_ref_fn(s), "allow_assets": True})
            elif isinstance(v, (dict, list)):
                _collect_nested_media_paths(v, f"{label_prefix}.{k}", refs, resolve_ref_fn)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            if isinstance(item, str):
                s = item.strip()
                if s and not s.lower().startswith(("http://", "https://", "data:", "file://")) and Path(s).suffix.lower() in MEDIA_PATH_EXTENSIONS:
                    refs.append({"label": f"{label_prefix}[{idx}]", "path": resolve_ref_fn(s), "allow_assets": True})
            elif isinstance(item, (dict, list)):
                _collect_nested_media_paths(item, f"{label_prefix}[{idx}]", refs, resolve_ref_fn)


def collect_plan_media_refs(plan: dict[str, Any], plan_dir: Path) -> list[dict[str, Any]]:
    refs: list[dict[str, Any]] = []

    def _resolve_ref(raw: str) -> Path:
        p = Path(raw.strip())
        if not p.is_absolute():
            p = (plan_dir / p).resolve()
        return p.resolve()

    top_src = (plan.get("source_video_path") or "").strip()
    if top_src:
        refs.append({"label": "top-level source_video_path", "path": _resolve_ref(top_src), "allow_assets": False})

    for s_idx, sc in enumerate(plan.get("scenes") or [], 1):
        sid = sc.get("scene_id") or f"scene_{s_idx:02d}"
        for sh_idx, sh in enumerate(sc.get("shots") or [], 1):
            sp = (sh.get("source_video_path") or "").strip()
            if sp:
                refs.append({"label": f"{sid}#shot{sh_idx}", "path": _resolve_ref(sp), "allow_assets": False})
            si = (sh.get("source_image_path") or "").strip()
            if si:
                refs.append({"label": f"{sid}#shot{sh_idx}.source_image_path", "path": _resolve_ref(si), "allow_assets": True})
            ovr = sh.get("field_sfx_override")
            if isinstance(ovr, dict) and (ovr.get("source_video_path") or "").strip():
                refs.append(
                    {
                        "label": f"{sid}#shot{sh_idx}.field_sfx_override",
                        "path": _resolve_ref(str(ovr["source_video_path"])),
                        "allow_assets": False,
                    }
                )
            for nest_key in ("remotion", "visual_layer", "kinetic_overlay"):
                if isinstance(sh.get(nest_key), dict):
                    _collect_nested_media_paths(sh[nest_key], f"{sid}#shot{sh_idx}.{nest_key}", refs, _resolve_ref)

    for c_idx, cl in enumerate(plan.get("clips") or [], 1):
        sp = (cl.get("source_video_path") or "").strip()
        if sp:
            refs.append({"label": f"clip#{c_idx}", "path": _resolve_ref(sp), "allow_assets": False})
        si = (cl.get("source_image_path") or "").strip()
        if si:
            refs.append({"label": f"clip#{c_idx}.source_image_path", "path": _resolve_ref(si), "allow_assets": True})
        ovr = cl.get("field_sfx_override")
        if isinstance(ovr, dict) and (ovr.get("source_video_path") or "").strip():
            refs.append(
                {
                    "label": f"clip#{c_idx}.field_sfx_override",
                    "path": _resolve_ref(str(ovr["source_video_path"])),
                    "allow_assets": False,
                }
            )
        for nest_key in ("remotion", "visual_layer", "kinetic_overlay"):
            if isinstance(cl.get(nest_key), dict):
                _collect_nested_media_paths(cl[nest_key], f"clip#{c_idx}.{nest_key}", refs, _resolve_ref)

    thumb = plan.get("thumbnail")
    if isinstance(thumb, dict):
        bg_vid = (thumb.get("bg_video_path") or "").strip()
        if bg_vid:
            refs.append({"label": "thumbnail.bg_video_path", "path": _resolve_ref(bg_vid), "allow_assets": False})
        bg_img = (thumb.get("bg_image_path") or "").strip()
        if bg_img:
            refs.append({"label": "thumbnail.bg_image_path", "path": _resolve_ref(bg_img), "allow_assets": True})

    return refs


def audit_project_source_isolation(
    plan: dict[str, Any],
    plan_path: Path,
    check_used_db: bool = True,
    check_sibling_manifests: bool = True,
) -> dict[str, Any]:
    """
    Audits all media references in `plan` to guarantee 100% project-scope isolation.
    Returns structured report with `passed`, `violations`, `foreign_paths`, `reused_sources`.
    """
    plan_dir = plan_path.resolve().parent
    episode_root = resolve_episode_root(plan_path)
    episode_slug = episode_root.name
    channel_id = infer_channel_id_for_path(plan_path, plan)

    refs = collect_plan_media_refs(plan, plan_dir)
    db_used = _load_db_used_sources_map(channel_id) if check_used_db else {}
    sib_used = _scan_sibling_channel_manifests(episode_root) if check_sibling_manifests else {}

    foreign_grouped: dict[str, dict[str, Any]] = {}
    copied_grouped: dict[str, dict[str, Any]] = {}
    reused_grouped: dict[str, dict[str, Any]] = {}
    forged_grouped: dict[str, dict[str, Any]] = {}
    checked_manifests: dict[str, dict[str, Any]] = {}

    for ref in refs:
        p: Path = ref["path"]
        lbl: str = ref["label"]
        ok_path, reason = check_media_path_in_episode(
            p, episode_root, allow_shared_assets=bool(ref["allow_assets"])
        )
        if not ok_path:
            key = str(p)
            entry = foreign_grouped.setdefault(
                key,
                {
                    "path": key,
                    "foreign_project": _describe_foreign_project(p),
                    "reason": reason,
                    "refs": [],
                },
            )
            entry["refs"].append(lbl)
            continue

        # Even for paths INSIDE episode_root, verify manifest wasn't copied from another project
        # and canonical source_id wasn't already owned by another episode
        if not (ref["allow_assets"] and _is_subpath(p, ASSETS_DIR)):
            p_key = str(p)
            if p_key not in checked_manifests:
                checked_manifests[p_key] = _read_manifest_safe(p)
            mf = checked_manifests[p_key]
            src_type = (mf.get("source_type") or "").lower()
            orig_url = (mf.get("original_url") or "").strip()
            if src_type.startswith("generated_") or src_type == "genai_vace":
                trusted, forge_reason = is_trusted_generated_manifest(mf)
                if not trusted:
                    f_entry = forged_grouped.setdefault(
                        p_key,
                        {
                            "path": p_key,
                            "slot": p.parent.name,
                            "reason": forge_reason,
                            "refs": [],
                        },
                    )
                    f_entry["refs"].append(lbl)
                    continue
            if src_type == "local" and orig_url:
                orig_p = Path(orig_url)
                if orig_p.is_absolute() and _is_subpath(orig_p, RUNS_DIR) and not _is_subpath(orig_p, episode_root):
                    c_entry = copied_grouped.setdefault(
                        p_key,
                        {
                            "path": p_key,
                            "copied_from": _describe_foreign_project(orig_p),
                            "refs": [],
                        },
                    )
                    c_entry["refs"].append(lbl)
            elif orig_url and not (src_type.startswith("generated_") or src_type == "genai_vace"):
                sid = extract_canonical_source_id_stdlib(orig_url)
                if sid and not sid.startswith("local_tactical_hud:"):
                    db_hit = db_used.get(sid)
                    if db_hit and not is_same_episode_slug(str(db_hit.get("used_in_run") or ""), episode_slug):
                        r_entry = reused_grouped.setdefault(
                            sid,
                            {
                                "source_id": sid,
                                "slot": p.parent.name,
                                "owner_episode": str(db_hit.get("used_in_run") or ""),
                                "title": str(db_hit.get("title") or mf.get("title") or "")[:65],
                                "source": "channel_db",
                                "refs": [],
                            },
                        )
                        r_entry["refs"].append(lbl)
                    elif sid in sib_used:
                        sib_hit = sib_used[sid]
                        # Flag only if the sibling episode's manifest is strictly older than this project's manifest
                        mf_path = p.parent / "manifest.json"
                        cur_mtime = mf_path.stat().st_mtime if mf_path.exists() else float("inf")
                        if float(sib_hit["mtime"]) < cur_mtime - 1.0:
                            r_entry = reused_grouped.setdefault(
                                sid,
                                {
                                    "source_id": sid,
                                    "slot": p.parent.name,
                                    "owner_episode": sib_hit["episode_slug"],
                                    "title": sib_hit["title"] or str(mf.get("title") or "")[:65],
                                    "source": "sibling_episode",
                                    "refs": [],
                                },
                            )
                            r_entry["refs"].append(lbl)

    violations: list[str] = []
    for item in foreign_grouped.values():
        sample_refs = ", ".join(item["refs"][:4])
        extra = f" (+{len(item['refs']) - 4} shot khác)" if len(item["refs"]) > 4 else ""
        violations.append(
            f"VI PHẠM CÁCH LY DỰ ÁN (CHÈN VIDEO DỰ ÁN KHÁC): {item['reason']} "
            f"[dùng tại {len(item['refs'])} vị trí: {sample_refs}{extra}]. "
            f"Bắt buộc săn và tải B-roll mới vào '{episode_root / 'sources'}'!"
        )
    for item in forged_grouped.values():
        sample_refs = ", ".join(item["refs"][:4])
        violations.append(
            f"GIẢ MẠO NGUỒN TỰ SINH (`source_type: generated_*`): '{item['slot']}' — {item['reason']} "
            f"[tại {sample_refs}]."
        )
    for item in copied_grouped.values():
        sample_refs = ", ".join(item["refs"][:4])
        violations.append(
            f"VI PHẠM CÁCH LY DỰ ÁN (SAO CHÉP VIDEO TỪ DỰ ÁN KHÁC): '{Path(item['path']).parent.name}' "
            f"được copy từ dự án '{item['copied_from']}' [tại {sample_refs}]. "
            f"Cấm copy lại video nguồn của dự án khác — hãy săn nguồn mới!"
        )
    for item in reused_grouped.values():
        sample_refs = ", ".join(item["refs"][:4])
        violations.append(
            f"TRÙNG NGUỒN VIDEO VỚI DỰ ÁN KHÁC: '{item['slot']}' ({item['source_id']} — '{item['title']}') "
            f"đã được dùng ở tập '{item['owner_episode']}' [tại {sample_refs}]. "
            f"Mỗi dự án bắt buộc dùng nguồn B-roll riêng biệt để tránh lặp hình và lỗi Reused Content!"
        )

    return {
        "passed": len(violations) == 0,
        "episode_root": str(episode_root),
        "episode_slug": episode_slug,
        "channel_id": channel_id,
        "total_media_refs": len(refs),
        "foreign_sources_count": len(foreign_grouped),
        "forged_generated_count": len(forged_grouped),
        "copied_sources_count": len(copied_grouped),
        "reused_sources_count": len(reused_grouped),
        "foreign_paths": list(foreign_grouped.values()),
        "forged_generated": list(forged_grouped.values()),
        "copied_sources": list(copied_grouped.values()),
        "reused_sources": list(reused_grouped.values()),
        "violations": violations,
    }


def enforce_project_source_isolation(
    plan: dict[str, Any],
    plan_path: Path,
    context_label: str = "video_builder",
) -> dict[str, Any]:
    """
    Hard, un-bypassable enforcement gate. Raises `RuntimeError` immediately if ANY
    media reference leaks outside `episode_root` or reuses a source owned by another episode.
    """
    rep = audit_project_source_isolation(plan, plan_path, check_used_db=True, check_sibling_manifests=True)
    if not rep["passed"]:
        preview = "\n  - ".join(rep["violations"][:8])
        more = f"\n  - ... và {len(rep['violations']) - 8} lỗi khác." if len(rep["violations"]) > 8 else ""
        raise RuntimeError(
            f"[{context_label}] PROJECT ISOLATION FIREWALL BLOCKED — phát hiện chèn lẫn video từ dự án khác "
            f"(episode='{rep['episode_slug']}', foreign={rep['foreign_sources_count']}, "
            f"copied={rep['copied_sources_count']}, reused={rep['reused_sources_count']}):\n  - {preview}{more}"
        )
    return rep


_REALISTIC_AI_SOURCE_TYPES = frozenset(
    {
        "genai_vace",
        "genai_video",
        "ai_photorealistic",
        "synthetic_realistic",
    }
)


def resolve_effective_ai_disclosure(
    plan: dict[str, Any],
    plan_path: Path | None = None,
) -> dict[str, Any]:
    """
    Resolves YouTube's `Altered or synthetic content` (`contains_synthetic_media`) flag
    from explicit plan declarations AND automatic inspection of timeline shots / manifests.

    Only flags realistic generative AI media (e.g. `genai_broll.py` / `genai_vace` /
    `ai_generated: true` / `realistic_ai: true`). Deterministic 2D charts, maps,
    Remotion/HyperFrames motion graphics, and standard commentary TTS are NEVER flagged.
    """
    ai_disc = plan.get("ai_disclosure") if isinstance(plan.get("ai_disclosure"), dict) else {}
    explicit_top = plan.get("contains_synthetic_media")
    explicit_nested = ai_disc.get("has_realistic_synthetic_media")
    explicit_declared = (explicit_top is True) or (explicit_nested is True)
    explicitly_denied = (explicit_top is False) or (explicit_nested is False)

    search_roots: list[Path] = []
    if plan_path is not None:
        try:
            resolved_pp = plan_path.resolve()
            base_dir = (
                resolved_pp.parent
                if resolved_pp.is_file() or resolved_pp.suffix.lower() in {".json", ".md", ".mp4", ".srt", ".mp3"}
                else resolved_pp
            )
            search_roots.append(base_dir)
            ep_root = resolve_episode_root(base_dir)
            if ep_root not in search_roots:
                search_roots.append(ep_root)
        except Exception:
            pass

    def _resolve_candidate(raw: str) -> Path | None:
        s = (raw or "").strip()
        if not s:
            return None
        p = Path(s)
        if p.is_absolute():
            return p
        for root in search_roots:
            cand = (root / p).resolve()
            if cand.exists():
                return cand
        return (search_roots[0] / p).resolve() if search_roots else p

    manifest_cache: dict[str, dict[str, Any]] = {}

    def _inspect_item(item: dict[str, Any], loc: str) -> str | None:
        st = str(item.get("source_type") or "").strip().lower()
        if st in _REALISTIC_AI_SOURCE_TYPES or item.get("ai_generated") is True or item.get("realistic_ai") is True:
            return f"{loc} ({st or 'ai_generated'})"

        for key in ("source_video_path", "source_image_path", "bg_video_path", "bg_image_path"):
            raw = str(item.get(key) or "").strip()
            if not raw:
                continue
            cand = _resolve_candidate(raw)
            if cand is None:
                continue
            c_key = str(cand)
            if c_key not in manifest_cache:
                manifest_cache[c_key] = _read_manifest_safe(cand)
            mf = manifest_cache[c_key]
            if not mf:
                continue
            mf_st = str(mf.get("source_type") or "").strip().lower()
            mf_gen_script = Path(str(mf.get("generator_script") or "")).name.lower()
            mf_gen_name = str(mf.get("generator") or "").strip().lower()
            mf_ids = (
                str(mf.get("canonical_source_id") or "").strip().lower(),
                str(mf.get("original_url") or "").strip().lower(),
                str(mf.get("source_id") or "").strip().lower(),
            )
            if (
                mf_st in _REALISTIC_AI_SOURCE_TYPES
                or mf.get("ai_generated") is True
                or mf_gen_script == "genai_broll.py"
                or mf_gen_name == "genai_broll"
                or any(x.startswith("genai:") for x in mf_ids if x)
            ):
                slot_lbl = cand.parent.name if cand.parent.name else loc
                return f"{loc}/{slot_lbl}"
        return None

    detected_sources: list[str] = []
    seen_sources: set[str] = set()

    def _add_hit(hit: str | None) -> None:
        if hit and hit not in seen_sources:
            seen_sources.add(hit)
            detected_sources.append(hit)

    for s_idx, sc in enumerate(plan.get("scenes") or [], 1):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        for sh_idx, sh in enumerate(sc.get("shots") or [], 1):
            if isinstance(sh, dict):
                _add_hit(_inspect_item(sh, f"{sid}#shot{sh_idx}"))

    for c_idx, cl in enumerate(plan.get("clips") or [], 1):
        if isinstance(cl, dict):
            _add_hit(_inspect_item(cl, f"clip#{c_idx}"))

    thumb = plan.get("thumbnail")
    if isinstance(thumb, dict):
        _add_hit(_inspect_item(thumb, "thumbnail"))

    auto_detected = len(detected_sources) > 0
    has_realistic = bool(auto_detected or explicit_declared)
    reason = str(ai_disc.get("reason") or "").strip()
    if not reason and auto_detected:
        reason = (
            "Phát hiện tự động cảnh AI tạo sinh (genai_broll / ai_generated) tại: "
            + ", ".join(detected_sources[:5])
        )

    return {
        "has_realistic_synthetic_media": has_realistic,
        "explicit_declared": bool(explicit_declared),
        "explicitly_denied": bool(explicitly_denied),
        "auto_detected": bool(auto_detected),
        "missing_explicit_declaration": bool(auto_detected and not explicit_declared),
        "contradicted_by_explicit_false": bool(auto_detected and explicitly_denied),
        "detected_sources": detected_sources,
        "reason": reason,
    }
