#!/usr/bin/env python3
"""
Samwise Codebase & Video Pipeline Gardener (`codebase_gardener.py`)

Implements Lauren Tan's `pstack` / `Samwise` principles without external LLM lock-in:
  1. Code > Skill/Playbook > Thin Rule: audits Python AST slop, orphan modules, and
     duplicate helpers; enforces AGENTS.md byte budget & pointer integrity.
  2. Empirical Verification: checks video episode verification artifacts (qa_report.json,
     script_review_report.md, post_package.md, thumbnails, SQLite registry) and runs
     fast automated verification tests.
  3. Anti-Rule-Bloat 3-Strike Ledger (`data/gardener_ledger.json`): keeps <3 non-bug
     patterns in `WATCHING` and promotes >=3 occurrences (or `bug` severity) to
     `PROMOTE_TO_CODE_GUARD`.
  4. Safe Pipeline Cleanup: separates published `_cache/` (reclaimable) from active
     unpublished `_cache/` (preserved for fast incremental patch builds).
"""

from __future__ import annotations

import argparse
import ast
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
CONFIG_CHANNELS_DIR = ROOT_DIR / "config" / "channels"
RUNS_DIR = ROOT_DIR / "runs"
DATA_DIR = ROOT_DIR / "data"
DOCS_DIR = ROOT_DIR / "docs"
SKILLS_DIR = ROOT_DIR / ".agents" / "skills"

AGENTS_MD_TARGET_BYTES = 18_500
AGENTS_MD_HARD_MAX_BYTES = 20_000
SKILL_BLOAT_WARN_BYTES = 20_000
GOD_FUNCTION_LINES = 220
GOD_MODULE_LINES = 1800
MAX_SILENT_EXCEPT = 140  # AST ratchet: never let silent `except: pass` grow back above this baseline
STRIKE_THRESHOLD = 3

_NON_CHANNEL_RUNS_DIRS = frozenset({"_lab", "_verify_ai_tools", "arbitrage", "research_intel"})
_MP4_EXCLUDE_TOKENS = ("preview", "_tmp", "_test", "_silent", "_raw", "debug", "contact_sheet", "clean_visual")
_DOC_POINTER_RE = re.compile(
    r"(?:src|docs|config|tools|\.agents/skills)/[A-Za-z0-9_./\\-]+\.(?:py|md|json|yaml|html|cmd|ps1)"
)
_HARDCODED_RUN_RE = re.compile(
    r"runs[/\\]([a-z0-9_]+)[/\\]([a-z0-9_-]{4,})",
    flags=re.IGNORECASE,
)
_IGNORED_RUN_SLUGS = frozenset({"slug", "episode_slug", "test", "sample", "example", "demo", "_radar", "_cache"})
_COMMON_ENTRYPOINTS = frozenset({"main", "build_parser", "cmd_garden", "get_conn", "load_channel_dna"})

console = Console()


def _utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _venv_python(root_dir: Path) -> str:
    cand = root_dir / ".venv" / "Scripts" / "python.exe"
    return str(cand) if cand.is_file() else sys.executable


def _make_finding(
    *,
    pattern_id: str,
    category: str,
    severity: str,
    target: str,
    summary: str,
    suggested_fix: str,
    recommended_layer: str,
) -> dict[str, Any]:
    return {
        "pattern_id": pattern_id,
        "category": category,
        "severity": severity,
        "target": target,
        "summary": summary,
        "suggested_fix": suggested_fix,
        "recommended_layer": recommended_layer,
    }


def _collect_py_files(base_dir: Path) -> list[Path]:
    if not base_dir.is_dir():
        return []
    files: list[Path] = []
    for p in sorted(base_dir.rglob("*.py")):
        parts = {part.lower() for part in p.parts}
        if "__pycache__" in parts or "legacy" in parts:
            continue
        files.append(p)
    return files


def _is_silent_handler_body(body: list[ast.stmt]) -> bool:
    if len(body) != 1:
        return False
    stmt = body[0]
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) and stmt.value.value is Ellipsis:
        return True
    return False


def _iter_non_docstring_string_literals(tree: ast.AST) -> list[tuple[int, str]]:
    docstring_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstring_ids.add(id(first.value))
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstring_ids:
            out.append((getattr(node, "lineno", 0), node.value))
    return out


def scan_codebase(root_dir: Path = ROOT_DIR) -> dict[str, Any]:
    """Scan Python source & test files for AST anti-patterns, duplicates, and orphan modules."""
    src_dir = root_dir / "src"
    tests_dir = root_dir / "tests"
    src_files = _collect_py_files(src_dir)
    test_files = _collect_py_files(tests_dir)
    all_py = src_files + test_files

    findings: list[dict[str, Any]] = []
    helper_defs: dict[str, list[str]] = defaultdict(list)
    imported_names: set[str] = set()
    god_modules: list[dict[str, Any]] = []
    god_functions: list[dict[str, Any]] = []

    for py_file in all_py:
        rel_path = py_file.relative_to(root_dir).as_posix()
        is_src = py_file.parent == src_dir
        try:
            text = py_file.read_text(encoding="utf-8")
        except OSError as exc:
            findings.append(
                _make_finding(
                    pattern_id="code.read_error",
                    category="code",
                    severity="bug",
                    target=rel_path,
                    summary=f"Không đọc được file Python {rel_path}: {exc}",
                    suggested_fix="Kiểm tra encoding UTF-8 hoặc quyền truy cập file.",
                    recommended_layer="1_python_guard_or_test",
                )
            )
            continue

        line_count = len(text.splitlines())
        if is_src and line_count > GOD_MODULE_LINES:
            god_modules.append({"file": rel_path, "lines": line_count})
            findings.append(
                _make_finding(
                    pattern_id="code.god_module",
                    category="code",
                    severity="hygiene",
                    target=rel_path,
                    summary=f"Module lớn ({line_count} dòng > {GOD_MODULE_LINES}): {rel_path}",
                    suggested_fix="Tách helper theo miền trách nhiệm (rendering/guard/IO) khi chỉnh sửa kế tiếp.",
                    recommended_layer="2_skill_or_playbook",
                )
            )

        try:
            tree = ast.parse(text, filename=str(py_file))
        except SyntaxError as exc:
            findings.append(
                _make_finding(
                    pattern_id="code.syntax_error",
                    category="code",
                    severity="bug",
                    target=rel_path,
                    summary=f"Lỗi cú pháp tại {rel_path}:{exc.lineno}: {exc.msg}",
                    suggested_fix="Sửa lỗi cú pháp và chạy unittest ngay.",
                    recommended_layer="1_python_guard_or_test",
                )
            )
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imported_names.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported_names.add(node.module.split(".")[0])
            elif isinstance(node, ast.ExceptHandler) and _is_silent_handler_body(node.body):
                target_id = f"{rel_path}:{node.lineno}"
                findings.append(
                    _make_finding(
                        pattern_id="code.silent_except_handler",
                        category="code",
                        severity="warning",
                        target=target_id,
                        summary=f"Khối except nuốt lỗi im lặng (`pass`/`...`) tại {target_id}",
                        suggested_fix="Ghi log cảnh báo hoặc trả trạng thái lỗi tường minh thay vì nuốt exception.",
                        recommended_layer="1_python_guard_or_test",
                    )
                )
            elif is_src and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_ln = getattr(node, "end_lineno", node.lineno) or node.lineno
                fn_lines = end_ln - node.lineno + 1
                if fn_lines > GOD_FUNCTION_LINES:
                    god_functions.append({"file": rel_path, "function": node.name, "lines": fn_lines})
                    findings.append(
                        _make_finding(
                            pattern_id="code.god_function",
                            category="code",
                            severity="hygiene",
                            target=f"{rel_path}::{node.name}",
                            summary=f"Hàm quá dài ({fn_lines} dòng > {GOD_FUNCTION_LINES}) tại {rel_path}::{node.name}",
                            suggested_fix="Chia nhỏ thành các helper đơn nhiệm khi đụng tới hàm này.",
                            recommended_layer="2_skill_or_playbook",
                        )
                    )

        if is_src:
            for top_node in tree.body:
                if isinstance(top_node, ast.FunctionDef):
                    name = top_node.name
                    if not name.startswith("_") and not name.startswith("cmd_") and name not in _COMMON_ENTRYPOINTS:
                        helper_defs[name].append(rel_path)

            for lineno, literal in _iter_non_docstring_string_literals(tree):
                if "<" in literal or ">" in literal or "{" in literal:
                    continue
                for m in _HARDCODED_RUN_RE.finditer(literal):
                    slug = m.group(2).lower()
                    if slug in _IGNORED_RUN_SLUGS:
                        continue
                    findings.append(
                        _make_finding(
                            pattern_id="code.hardcoded_episode_path",
                            category="code",
                            severity="bug",
                            target=f"{rel_path}:{lineno}",
                            summary=f"Nghi hardcode đường dẫn tập cụ thể '{m.group(0)}' trong {rel_path}:{lineno}",
                            suggested_fix="Truyền đường dẫn động qua CLI/config và tôn trọng project_isolation.py.",
                            recommended_layer="1_python_guard_or_test",
                        )
                    )

    # Check duplicate top-level helpers defined across >= 3 src modules
    duplicate_helpers: list[dict[str, Any]] = []
    for fn_name, defs in sorted(helper_defs.items()):
        uniq_files = sorted(set(defs))
        if len(uniq_files) >= STRIKE_THRESHOLD:
            duplicate_helpers.append({"function": fn_name, "files": uniq_files})
            findings.append(
                _make_finding(
                    pattern_id=f"code.duplicate_helper.{fn_name}",
                    category="code",
                    severity="warning",
                    target=",".join(uniq_files),
                    summary=f"Hàm `{fn_name}` bị định nghĩa lặp lại ở {len(uniq_files)} module: {', '.join(uniq_files)}",
                    suggested_fix=f"Gom `{fn_name}` về một helper dùng chung để tránh lệch hành vi.",
                    recommended_layer="1_python_guard_or_test",
                )
            )

    # Check orphan src/*.py modules (not imported anywhere and not referenced in docs/skills/workflow)
    ref_corpus_parts: list[str] = []
    for extra_doc in [root_dir / "workflow.py", root_dir / "AGENTS.md"]:
        if extra_doc.is_file():
            ref_corpus_parts.append(extra_doc.read_text(encoding="utf-8", errors="ignore"))
    for folder in (root_dir / "docs", root_dir / ".agents" / "skills", root_dir / "tools"):
        if folder.is_dir():
            for doc_f in folder.rglob("*"):
                if doc_f.is_file() and doc_f.suffix.lower() in {".md", ".py", ".cmd", ".ps1"}:
                    ref_corpus_parts.append(doc_f.read_text(encoding="utf-8", errors="ignore"))
    for py_f in all_py:
        ref_corpus_parts.append(py_f.read_text(encoding="utf-8", errors="ignore"))
    ref_corpus = "\n".join(ref_corpus_parts)

    orphan_modules: list[str] = []
    for src_f in src_files:
        if src_f.parent != src_dir:
            continue
        mod = src_f.stem
        if mod == "__init__":
            continue
        if mod in imported_names:
            continue
        # Check whether filename appears in other files besides itself
        self_txt = src_f.read_text(encoding="utf-8", errors="ignore")
        other_corpus = ref_corpus.replace(self_txt, "", 1)
        if f"{mod}.py" not in other_corpus and mod not in other_corpus:
            rel_p = src_f.relative_to(root_dir).as_posix()
            orphan_modules.append(rel_p)
            findings.append(
                _make_finding(
                    pattern_id="code.orphan_module",
                    category="code",
                    severity="hygiene",
                    target=rel_p,
                    summary=f"Module mồ côi chưa thấy import hoặc tham chiếu từ pipeline/tests/docs: {rel_p}",
                    suggested_fix="Kiểm tra xem có phải script thử nghiệm cũ cần đưa vào src/legacy/ hay bổ sung test.",
                    recommended_layer="2_skill_or_playbook",
                )
            )

    silent_except_count = sum(1 for f in findings if f["pattern_id"] == "code.silent_except_handler")
    if silent_except_count > MAX_SILENT_EXCEPT:
        findings.append(
            _make_finding(
                pattern_id="code.silent_except_ratchet_exceeded",
                category="code",
                severity="bug",
                target="src/",
                summary=f"AST Ratchet bị phá vỡ: silent_except={silent_except_count} > trần {MAX_SILENT_EXCEPT}",
                suggested_fix="Ghi log cảnh báo hoặc fail-closed ở khối except mới thêm để giữ trần AST Ratchet.",
                recommended_layer="1_python_guard_or_test",
            )
        )

    return {
        "src_files_count": len(src_files),
        "test_files_count": len(test_files),
        "god_modules": god_modules,
        "god_functions": god_functions,
        "duplicate_helpers": duplicate_helpers,
        "orphan_modules": orphan_modules,
        "silent_except_count": silent_except_count,
        "max_silent_except": MAX_SILENT_EXCEPT,
        "findings": findings,
    }


def scan_agent_docs(root_dir: Path = ROOT_DIR) -> dict[str, Any]:
    """Audit AGENTS.md byte budget, context pointers, skill bloat, and blueprint parity."""
    findings: list[dict[str, Any]] = []
    agents_md = root_dir / "AGENTS.md"
    agents_bytes = len(agents_md.read_bytes()) if agents_md.is_file() else 0

    if not agents_md.is_file():
        findings.append(
            _make_finding(
                pattern_id="docs.missing_agents_md",
                category="docs",
                severity="bug",
                target="AGENTS.md",
                summary="Thiếu file AGENTS.md tại thư mục gốc.",
                suggested_fix="Khôi phục AGENTS.md mỏng (<= 18.5 KB) trỏ tới blueprint và playbooks.",
                recommended_layer="1_python_guard_or_test",
            )
        )
    elif agents_bytes > AGENTS_MD_HARD_MAX_BYTES:
        findings.append(
            _make_finding(
                pattern_id="docs.agents_md_bloat",
                category="docs",
                severity="bug",
                target="AGENTS.md",
                summary=f"AGENTS.md vượt trần cứng ({agents_bytes} B > {AGENTS_MD_HARD_MAX_BYTES} B), nguy cơ bị cắt cụt context.",
                suggested_fix="Đẩy hướng dẫn chi tiết sang docs/agent_playbooks/ và giữ AGENTS.md <= 18.5 KB.",
                recommended_layer="1_python_guard_or_test",
            )
        )
    elif agents_bytes > AGENTS_MD_TARGET_BYTES:
        findings.append(
            _make_finding(
                pattern_id="docs.agents_md_near_cap",
                category="docs",
                severity="warning",
                target="AGENTS.md",
                summary=f"AGENTS.md chạm ngưỡng cảnh báo ({agents_bytes} B > {AGENTS_MD_TARGET_BYTES} B).",
                suggested_fix="Tỉa bỏ câu lặp hoặc chuyển chi tiết sang docs/agent_playbooks/.",
                recommended_layer="2_skill_or_playbook",
            )
        )

    # Check relative file pointers across AGENTS.md, blueprint, agent_playbooks/, and active skills
    docs_to_scan: list[Path] = []
    if agents_md.is_file():
        docs_to_scan.append(agents_md)
    docs_dir = root_dir / "docs"
    if (docs_dir / "studio_pipeline_blueprint.md").is_file():
        docs_to_scan.append(docs_dir / "studio_pipeline_blueprint.md")
    playbooks_dir = docs_dir / "agent_playbooks"
    if playbooks_dir.is_dir():
        docs_to_scan.extend(sorted(playbooks_dir.rglob("*.md")))
    skills_dir = root_dir / ".agents" / "skills"
    bloated_skills: list[dict[str, Any]] = []
    if skills_dir.is_dir():
        for sk in sorted(skills_dir.glob("*/SKILL.md")):
            if sk.parent.name.startswith("_"):
                continue
            docs_to_scan.append(sk)
            sk_bytes = len(sk.read_bytes())
            has_refs = (sk.parent / "references").is_dir()
            if sk_bytes > SKILL_BLOAT_WARN_BYTES and not has_refs:
                rel_sk = sk.relative_to(root_dir).as_posix()
                bloated_skills.append({"skill": sk.parent.name, "bytes": sk_bytes})
                findings.append(
                    _make_finding(
                        pattern_id="docs.skill_bloat",
                        category="docs",
                        severity="hygiene",
                        target=rel_sk,
                        summary=f"Skill `{sk.parent.name}` nặng {sk_bytes} B (> {SKILL_BLOAT_WARN_BYTES} B) và chưa tách thư mục `references/`.",
                        suggested_fix="Áp dụng Progressive Disclosure tách bảng tham chiếu sang `references/`.",
                        recommended_layer="2_skill_or_playbook",
                    )
                )

    broken_pointers: list[dict[str, str]] = []
    for doc_f in docs_to_scan:
        txt = doc_f.read_text(encoding="utf-8", errors="ignore")
        rel_doc = doc_f.relative_to(root_dir).as_posix()
        for m in _DOC_POINTER_RE.finditer(txt):
            raw_ptr = m.group(0).replace("\\", "/")
            if any(ch in raw_ptr for ch in ("*", "<", ">", "{", "}")):
                continue
            if not (root_dir / raw_ptr).exists():
                broken_pointers.append({"doc": rel_doc, "pointer": raw_ptr})
                findings.append(
                    _make_finding(
                        pattern_id="docs.broken_pointer",
                        category="docs",
                        severity="bug",
                        target=f"{rel_doc}->{raw_ptr}",
                        summary=f"Con trỏ tài liệu bị gãy trong {rel_doc}: '{raw_ptr}' không tồn tại.",
                        suggested_fix="Cập nhật đúng đường dẫn file hoặc xóa tham chiếu cũ đã di dời.",
                        recommended_layer="1_python_guard_or_test",
                    )
                )

    # Blueprint channel parity check
    channels_dir = root_dir / "config" / "channels"
    blueprint_md = docs_dir / "studio_pipeline_blueprint.md"
    missing_blueprint_channels: list[str] = []
    if blueprint_md.is_file() and channels_dir.is_dir():
        bp_txt = blueprint_md.read_text(encoding="utf-8")
        for cfg_f in sorted(channels_dir.glob("*.json")):
            cid = cfg_f.stem
            if cid not in bp_txt:
                missing_blueprint_channels.append(cid)
                findings.append(
                    _make_finding(
                        pattern_id="docs.blueprint_channel_drift",
                        category="docs",
                        severity="bug",
                        target=cid,
                        summary=f"docs/studio_pipeline_blueprint.md thiếu kênh '{cid}' đang có trong config/channels/.",
                        suggested_fix="Cập nhật bảng kênh trong docs/studio_pipeline_blueprint.md.",
                        recommended_layer="1_python_guard_or_test",
                    )
                )

    return {
        "agents_md_bytes": agents_bytes,
        "agents_md_target_bytes": AGENTS_MD_TARGET_BYTES,
        "agents_md_hard_max_bytes": AGENTS_MD_HARD_MAX_BYTES,
        "broken_pointers": broken_pointers,
        "bloated_skills": bloated_skills,
        "missing_blueprint_channels": missing_blueprint_channels,
        "findings": findings,
    }


def _load_channel_productions(db_path: Path) -> dict[str, dict[str, Any]]:
    if not db_path.is_file():
        return {}
    conn = sqlite3.connect(str(db_path), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT run_slug, publish_status, youtube_url FROM productions"
        ).fetchall()
        return {
            str(r["run_slug"]): {
                "publish_status": str(r["publish_status"] or ""),
                "youtube_url": str(r["youtube_url"] or ""),
            }
            for r in rows
        }
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def _is_final_render_mp4(path: Path) -> bool:
    if not path.is_file() or path.suffix.lower() != ".mp4":
        return False
    low = path.name.lower()
    if any(tok in low for tok in _MP4_EXCLUDE_TOKENS):
        return False
    try:
        return path.stat().st_size >= 5 * 1024 * 1024
    except OSError:
        return False


def _dir_size_bytes(path: Path) -> int:
    total = 0
    for f in path.rglob("*"):
        if f.is_file():
            try:
                total += f.stat().st_size
            except OSError:
                pass
    return total


def _match_episode_production(ep_slug: str, prods: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    for cand in (ep_slug, f"{ep_slug}_long", f"{ep_slug}_short"):
        if cand in prods:
            return prods[cand]
    for slug, info in prods.items():
        if slug.startswith(f"{ep_slug}_"):
            return info
    return None


def scan_video_pipeline(root_dir: Path = ROOT_DIR, channel_id: str = "") -> dict[str, Any]:
    """Audit runs/ verification artifacts, DB registration, and safe vs active _cache footprint."""
    channels_dir = root_dir / "config" / "channels"
    runs_dir = root_dir / "runs"
    data_dir = root_dir / "data"

    findings: list[dict[str, Any]] = []
    safe_published_caches: list[dict[str, Any]] = []
    active_unpublished_caches: list[dict[str, Any]] = []
    incomplete_caches: list[dict[str, Any]] = []
    stale_temp_files: list[str] = []
    recurring_qa_tags: dict[str, int] = defaultdict(int)
    unconfigured_run_dirs: list[str] = []

    cfg_files = sorted(channels_dir.glob("*.json")) if channels_dir.is_dir() else []
    configured_ids = {p.stem for p in cfg_files}

    if not channel_id and runs_dir.is_dir():
        for d in sorted(runs_dir.iterdir()):
            if d.is_dir() and d.name not in configured_ids and d.name not in _NON_CHANNEL_RUNS_DIRS:
                unconfigured_run_dirs.append(d.name)
                findings.append(
                    _make_finding(
                        pattern_id="pipeline.orphan_run_channel",
                        category="pipeline",
                        severity="hygiene",
                        target=f"runs/{d.name}",
                        summary=f"Thư mục runs/{d.name} không thuộc kênh nào trong config/channels/.",
                        suggested_fix="Di chuyển vào _archive_legacy hoặc tạo config kênh chuẩn nếu còn sử dụng.",
                        recommended_layer="2_skill_or_playbook",
                    )
                )

    total_episodes = 0
    completed_episodes = 0
    for cfg_f in cfg_files:
        cid = cfg_f.stem
        if channel_id and cid != channel_id:
            continue
        try:
            cfg = json.loads(cfg_f.read_text(encoding="utf-8"))
        except Exception:
            continue
        require_sr = bool((cfg.get("compliance_policy") or {}).get("require_script_review_before_render", False))
        prods = _load_channel_productions(data_dir / f"{cid}.db")
        ch_runs = runs_dir / cid
        if not ch_runs.is_dir():
            continue

        for ep_dir in sorted(p for p in ch_runs.iterdir() if p.is_dir() and not p.name.startswith("_")):
            total_episodes += 1
            ep_slug = ep_dir.name
            prod_info = _match_episode_production(ep_slug, prods)
            is_published = bool(
                prod_info and (prod_info.get("publish_status") == "published" or prod_info.get("youtube_url"))
            )

            # Inspect streams (root, long, short)
            stream_dirs = [ep_dir] + [ep_dir / sub for sub in ("long", "short") if (ep_dir / sub).is_dir()]
            ep_final_mp4s: list[Path] = []
            for st_dir in stream_dirs:
                st_mp4s = [p for p in st_dir.iterdir() if _is_final_render_mp4(p)]
                ep_final_mp4s.extend(st_mp4s)

                cache_dir = st_dir / "_cache"
                if cache_dir.is_dir():
                    sz_mb = round(_dir_size_bytes(cache_dir) / (1024 * 1024), 2)
                    rel_cache = cache_dir.relative_to(root_dir).as_posix()
                    entry = {
                        "channel_id": cid,
                        "episode_slug": ep_slug,
                        "path": rel_cache,
                        "size_mb": sz_mb,
                        "published": is_published,
                    }
                    if st_mp4s and is_published:
                        safe_published_caches.append(entry)
                    elif st_mp4s:
                        active_unpublished_caches.append(entry)
                    else:
                        incomplete_caches.append(entry)

                for tmp_f in st_dir.glob("*_tmp*.mp4"):
                    if tmp_f.is_file():
                        rel_tmp = tmp_f.relative_to(root_dir).as_posix()
                        stale_temp_files.append(rel_tmp)
                        if is_published:
                            findings.append(
                                _make_finding(
                                    pattern_id="pipeline.stale_temp_mp4",
                                    category="pipeline",
                                    severity="hygiene",
                                    target=rel_tmp,
                                    summary=f"File tạm chưa xóa sau khi đã xuất bản: {rel_tmp}",
                                    suggested_fix="Chạy studio_pipeline.py garden --apply-safe để dọn sạch file tạm của tập đã đăng.",
                                    recommended_layer="1_python_guard_or_test",
                                )
                            )

                # Aggregate QA / Gate failures
                qa_p = st_dir / "qa_report.json"
                if qa_p.is_file():
                    try:
                        qa_d = json.loads(qa_p.read_text(encoding="utf-8"))
                        if qa_d.get("passed") is False:
                            recurring_qa_tags["qa_failed"] += 1
                        if int(qa_d.get("black_frames_count") or 0) > 0:
                            recurring_qa_tags["black_frames"] += 1
                        if int(qa_d.get("freeze_gt_limit_count") or 0) > 0:
                            recurring_qa_tags["freeze_gt_limit"] += 1
                    except Exception:
                        pass

            if not ep_final_mp4s:
                continue
            completed_episodes += 1

            # Check verification proof on completed episodes
            has_qa = any((sd / "qa_report.json").is_file() for sd in stream_dirs)
            has_post = any((sd / "post_package.md").is_file() for sd in stream_dirs)
            has_thumb = any(list(sd.glob("thumbnail_*.jpg")) for sd in stream_dirs)
            if not has_qa:
                findings.append(
                    _make_finding(
                        pattern_id="pipeline.missing_qa_report",
                        category="pipeline",
                        severity="warning",
                        target=f"{cid}/{ep_slug}",
                        summary=f"Tập đã render MP4 nhưng thiếu qa_report.json: {cid}/{ep_slug}",
                        suggested_fix="Chạy lại post_render_qa.py hoặc studio_pipeline.py build (không dùng --skip-post-qa).",
                        recommended_layer="1_python_guard_or_test",
                    )
                )
            if not has_post or not has_thumb:
                findings.append(
                    _make_finding(
                        pattern_id="pipeline.incomplete_publish_bundle",
                        category="pipeline",
                        severity="warning",
                        target=f"{cid}/{ep_slug}",
                        summary=f"Tập {cid}/{ep_slug} thiếu post_package.md hoặc thumbnail_*.jpg.",
                        suggested_fix="Chạy studio_pipeline.py build --only-metadata để bổ sung metadata & thumbnail.",
                        recommended_layer="1_python_guard_or_test",
                    )
                )
            if prod_info is None:
                findings.append(
                    _make_finding(
                        pattern_id="pipeline.unregistered_completed_run",
                        category="pipeline",
                        severity="warning",
                        target=f"{cid}/{ep_slug}",
                        summary=f"Tập {cid}/{ep_slug} đã có MP4 nhưng chưa khóa sổ vào data/{cid}.db.",
                        suggested_fix=f"Chạy studio_pipeline.py publish-sync --channel {cid} --run-dir runs/{cid}/{ep_slug}.",
                        recommended_layer="1_python_guard_or_test",
                    )
                )
            if require_sr:
                sr_paths = [sd / "script_review_report.md" for sd in stream_dirs if (sd / "script_review_report.md").is_file()]
                if not sr_paths:
                    findings.append(
                        _make_finding(
                            pattern_id="pipeline.missing_script_review",
                            category="pipeline",
                            severity="warning",
                            target=f"{cid}/{ep_slug}",
                            summary=f"Tập {cid}/{ep_slug} thiếu script_review_report.md theo cổng review độc lập.",
                            suggested_fix="Chạy script-review-director qua Subagent research trước khi phát hành.",
                            recommended_layer="1_python_guard_or_test",
                        )
                    )

    reclaimable_published_mb = round(sum(c["size_mb"] for c in safe_published_caches), 2)
    preserved_unpublished_mb = round(sum(c["size_mb"] for c in active_unpublished_caches), 2)

    return {
        "total_episodes": total_episodes,
        "completed_episodes": completed_episodes,
        "safe_published_caches": safe_published_caches,
        "active_unpublished_caches": active_unpublished_caches,
        "incomplete_caches": incomplete_caches,
        "reclaimable_published_mb": reclaimable_published_mb,
        "preserved_unpublished_mb": preserved_unpublished_mb,
        "stale_temp_files": stale_temp_files,
        "recurring_qa_tags": dict(sorted(recurring_qa_tags.items())),
        "unconfigured_run_dirs": unconfigured_run_dirs,
        "findings": findings,
    }


def update_three_strike_ledger(
    findings: list[dict[str, Any]],
    ledger_path: Path,
    *,
    full_scan: bool = True,
) -> dict[str, Any]:
    """Persist findings in a 3-Strike Ledger to prevent Rule Bloat (<3 non-bug stays WATCHING)."""
    existing: dict[str, Any] = {"updated_at": "", "patterns": {}}
    if ledger_path.is_file():
        try:
            loaded = json.loads(ledger_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and isinstance(loaded.get("patterns"), dict):
                existing = loaded
        except Exception:
            pass

    now_iso = _utc_now_iso()
    patterns: dict[str, dict[str, Any]] = dict(existing.get("patterns") or {})
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in findings:
        grouped[str(item["pattern_id"])].append(item)

    for pid, items in grouped.items():
        prev = patterns.get(pid) or {}
        prev_targets = set(prev.get("targets") or []) if not full_scan else set()
        curr_targets = {str(it["target"]) for it in items}
        merged_targets = sorted(prev_targets | curr_targets)
        rep = items[0]
        sev = str(rep.get("severity") or "warning")
        if any(str(it.get("severity")) == "bug" for it in items):
            sev = "bug"
        occ_count = len(merged_targets)
        status = "PROMOTE_TO_CODE_GUARD" if (sev == "bug" or occ_count >= STRIKE_THRESHOLD) else "WATCHING"
        patterns[pid] = {
            "pattern_id": pid,
            "category": rep.get("category", "code"),
            "severity": sev,
            "status": status,
            "occurrence_count": occ_count,
            "targets": merged_targets[:50],
            "summary": rep.get("summary", ""),
            "suggested_fix": rep.get("suggested_fix", ""),
            "recommended_layer": rep.get("recommended_layer", "1_python_guard_or_test"),
            "first_seen": prev.get("first_seen") or now_iso,
            "last_seen": now_iso,
        }

    if full_scan:
        for pid, entry in list(patterns.items()):
            if pid not in grouped:
                entry["occurrence_count"] = 0
                entry["targets"] = []
                entry["status"] = "RESOLVED"
                entry["last_seen"] = now_iso

    ledger = {
        "updated_at": now_iso,
        "strike_threshold": STRIKE_THRESHOLD,
        "patterns": dict(sorted(patterns.items())),
    }
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    promoted = [p for p in ledger["patterns"].values() if p["status"] == "PROMOTE_TO_CODE_GUARD"]
    watching = [p for p in ledger["patterns"].values() if p["status"] == "WATCHING"]
    resolved = [p for p in ledger["patterns"].values() if p["status"] == "RESOLVED"]
    return {
        "ledger_path": str(ledger_path),
        "promoted_count": len(promoted),
        "watching_count": len(watching),
        "resolved_count": len(resolved),
        "promoted": promoted,
        "watching": watching,
    }


def run_fast_verification_suite(root_dir: Path = ROOT_DIR) -> dict[str, Any]:
    """Run fast deterministic unittest verification suite and capture empirical output."""
    py = _venv_python(root_dir)
    test_modules = [
        "tests.test_studio_pipeline_sync",
        "tests.test_codebase_gardener",
        "tests.test_channel_hub",
        "tests.test_companion_kit",
        "tests.test_episode_autorun",
    ]
    existing_modules = [
        m for m in test_modules if (root_dir / (m.replace(".", "/") + ".py")).is_file()
    ]
    if not existing_modules:
        return {"ran": False, "passed": False, "exit_code": 1, "duration_sec": 0.0, "summary": "No test modules found"}

    t0 = time.monotonic()
    res = subprocess.run(
        [py, "-m", "unittest", *existing_modules],
        cwd=str(root_dir),
        capture_output=True,
        text=True,
        timeout=120,
    )
    dt_sec = round(time.monotonic() - t0, 2)
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    tail_lines = combined.splitlines()[-6:] if combined else []
    return {
        "ran": True,
        "passed": res.returncode == 0,
        "exit_code": res.returncode,
        "duration_sec": dt_sec,
        "modules": existing_modules,
        "summary": " | ".join(tail_lines),
    }


def apply_safe_gardening(
    root_dir: Path = ROOT_DIR,
    channel_id: str = "",
    *,
    include_unpublished_cache: bool = False,
) -> dict[str, Any]:
    """Refresh channels/ hardlinks and safely remove published _cache/ + stale temp MP4s."""
    from channel_hub import export_all_channels, export_channel_deliverables

    hub_res = (
        export_channel_deliverables(channel_id)
        if channel_id
        else export_all_channels()
    )

    pipe_scan = scan_video_pipeline(root_dir=root_dir, channel_id=channel_id)
    targets = list(pipe_scan["safe_published_caches"])
    if include_unpublished_cache:
        targets.extend(pipe_scan["active_unpublished_caches"])

    removed_caches: list[dict[str, Any]] = []
    reclaimed_mb = 0.0
    for item in targets:
        c_path = root_dir / item["path"]
        if c_path.is_dir():
            shutil.rmtree(c_path, ignore_errors=True)
            removed_caches.append(item)
            reclaimed_mb += float(item["size_mb"])

    removed_tmps: list[str] = []
    for rel_tmp in pipe_scan["stale_temp_files"]:
        tmp_p = root_dir / rel_tmp
        if tmp_p.is_file():
            try:
                tmp_p.unlink()
                removed_tmps.append(rel_tmp)
            except OSError:
                pass

    return {
        "hub_refreshed": True,
        "hub_channels": hub_res.get("channels_count", 1) if isinstance(hub_res, dict) else 1,
        "removed_caches_count": len(removed_caches),
        "reclaimed_mb": round(reclaimed_mb, 2),
        "removed_temps_count": len(removed_tmps),
        "preserved_unpublished_caches_count": 0 if include_unpublished_cache else len(pipe_scan["active_unpublished_caches"]),
    }


def run_gardener(
    *,
    root_dir: Path = ROOT_DIR,
    channel_id: str = "",
    run_tests: bool = False,
    apply_safe: bool = False,
    include_unpublished_cache: bool = False,
    update_ledger: bool = True,
) -> dict[str, Any]:
    """Run all 4 Samwise Gardener axes and return a structured verification report."""
    code_rep = scan_codebase(root_dir=root_dir)
    docs_rep = scan_agent_docs(root_dir=root_dir)
    pipe_rep = scan_video_pipeline(root_dir=root_dir, channel_id=channel_id)

    all_findings = list(code_rep["findings"]) + list(docs_rep["findings"]) + list(pipe_rep["findings"])
    bug_findings = [f for f in all_findings if f["severity"] == "bug"]

    ledger_rep: dict[str, Any] = {}
    if update_ledger:
        ledger_path = root_dir / "data" / "gardener_ledger.json"
        ledger_rep = update_three_strike_ledger(all_findings, ledger_path, full_scan=(not channel_id))

    cleanup_rep: dict[str, Any] = {}
    if apply_safe:
        cleanup_rep = apply_safe_gardening(
            root_dir=root_dir,
            channel_id=channel_id,
            include_unpublished_cache=include_unpublished_cache,
        )

    test_rep: dict[str, Any] = {"ran": False, "passed": True}
    if run_tests:
        test_rep = run_fast_verification_suite(root_dir=root_dir)

    passed = (len(bug_findings) == 0) and (not run_tests or bool(test_rep.get("passed")))

    return {
        "generated_at": _utc_now_iso(),
        "root_dir": str(root_dir),
        "channel_filter": channel_id or "ALL",
        "passed": passed,
        "summary": {
            "total_findings": len(all_findings),
            "bugs_count": len(bug_findings),
            "agents_md_bytes": docs_rep["agents_md_bytes"],
            "reclaimable_published_cache_mb": pipe_rep["reclaimable_published_mb"],
            "preserved_unpublished_cache_mb": pipe_rep["preserved_unpublished_mb"],
            "promoted_patterns": ledger_rep.get("promoted_count", 0),
            "watching_patterns": ledger_rep.get("watching_count", 0),
        },
        "codebase": code_rep,
        "agent_docs": docs_rep,
        "video_pipeline": pipe_rep,
        "ledger": ledger_rep,
        "cleanup": cleanup_rep,
        "tests": test_rep,
    }


def write_gardener_reports(report: dict[str, Any], md_path: Path, json_path: Path) -> None:
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    s = report["summary"]
    docs = report["agent_docs"]
    code = report["codebase"]
    pipe = report["video_pipeline"]
    ledger = report.get("ledger") or {}
    tests = report.get("tests") or {}

    lines = [
        "# Samwise Gardener Audit Report",
        "",
        f"- **Generated:** `{report['generated_at']}` | **Scope:** `{report['channel_filter']}` | **Status:** `{'PASSED' if report['passed'] else 'ACTION_REQUIRED'}`",
        f"- **AGENTS.md Budget:** `{docs['agents_md_bytes']} / {docs['agents_md_target_bytes']} B` (hard max `{docs['agents_md_hard_max_bytes']} B`) | Broken pointers: `{len(docs['broken_pointers'])}` | Blueprint drift: `{len(docs['missing_blueprint_channels'])}`",
        f"- **Codebase AST:** `{code['src_files_count']}` src files, `{code['test_files_count']}` test files | Duplicate helpers (>=3): `{len(code['duplicate_helpers'])}` | God functions: `{len(code['god_functions'])}` | Orphan modules: `{len(code['orphan_modules'])}`",
        f"- **Video Pipeline (`runs/`):** `{pipe['completed_episodes']}/{pipe['total_episodes']}` completed episodes | Safe published `_cache`: `{s['reclaimable_published_cache_mb']} MB` (`{len(pipe['safe_published_caches'])}` dirs) | Active unpublished `_cache` (preserved): `{s['preserved_unpublished_cache_mb']} MB` (`{len(pipe['active_unpublished_caches'])}` dirs)",
        "",
    ]

    if tests.get("ran"):
        lines.append(
            f"- **Empirical Verification Suite:** `{'PASSED' if tests.get('passed') else 'FAILED'}` (exit={tests.get('exit_code')}, {tests.get('duration_sec')}s) — `{tests.get('summary')}`"
        )
        lines.append("")

    if ledger:
        lines.extend(
            [
                "## 3-Strike Anti-Rule-Bloat Ledger",
                "",
                f"- **PROMOTE_TO_CODE_GUARD (`>=3` strikes or `bug`):** `{ledger.get('promoted_count', 0)}`",
                f"- **WATCHING (`1–2` strikes, suppressed from AGENTS.md):** `{ledger.get('watching_count', 0)}`",
                f"- **RESOLVED:** `{ledger.get('resolved_count', 0)}`",
                "",
            ]
        )
        if ledger.get("promoted"):
            lines.append("| Pattern | Count | Severity | Layer | Summary |")
            lines.append("| :--- | :---: | :---: | :--- | :--- |")
            for p in ledger["promoted"]:
                lines.append(
                    f"| `{p['pattern_id']}` | {p['occurrence_count']} | `{p['severity']}` | `{p['recommended_layer']}` | {p['summary']} |"
                )
            lines.append("")

        if ledger.get("watching"):
            lines.append("### Watching (No Rule Added Yet)")
            lines.append("")
            for p in ledger["watching"]:
                lines.append(f"- `{p['pattern_id']}` ({p['occurrence_count']}/3): {p['summary']}")
            lines.append("")

    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def render_console_report(report: dict[str, Any], *, md_path: Path | None = None) -> None:
    s = report["summary"]
    docs = report["agent_docs"]
    code = report["codebase"]
    pipe = report["video_pipeline"]
    tests = report.get("tests") or {}

    status_badge = "[bold green]PASSED[/bold green]" if report["passed"] else "[bold red]ACTION REQUIRED[/bold red]"
    console.print(
        Panel.fit(
            f"Status: {status_badge} | Scope: {report['channel_filter']}\n"
            f"AGENTS.md: {docs['agents_md_bytes']} / {docs['agents_md_target_bytes']} B | "
            f"Broken pointers: {len(docs['broken_pointers'])} | Bugs: {s['bugs_count']}\n"
            f"Codebase: {code['src_files_count']} src / {code['test_files_count']} tests | "
            f"Dup helpers: {len(code['duplicate_helpers'])} | Orphans: {len(code['orphan_modules'])}\n"
            f"Pipeline: {pipe['completed_episodes']}/{pipe['total_episodes']} completed | "
            f"Published _cache reclaimable: {s['reclaimable_published_cache_mb']} MB | "
            f"Unpublished _cache kept: {s['preserved_unpublished_cache_mb']} MB\n"
            f"3-Strike Ledger: promoted={s['promoted_patterns']} | watching={s['watching_patterns']}"
            + (f"\nTests: {'PASS' if tests.get('passed') else 'FAIL'} ({tests.get('duration_sec')}s)" if tests.get("ran") else ""),
            title="Samwise Gardener Audit",
        )
    )

    promoted = (report.get("ledger") or {}).get("promoted") or []
    if promoted:
        tbl = Table(title="Promoted Patterns (>=3 Strikes or Bug)")
        tbl.add_column("Pattern")
        tbl.add_column("Count")
        tbl.add_column("Severity")
        tbl.add_column("Layer")
        tbl.add_column("Summary")
        for p in promoted[:15]:
            tbl.add_row(p["pattern_id"], str(p["occurrence_count"]), p["severity"], p["recommended_layer"], p["summary"][:80])
        console.print(tbl)

    if md_path:
        console.print(f"[dim]Report written: {md_path}[/dim]")


def main() -> int:
    parser = argparse.ArgumentParser(description="Samwise Codebase & Video Pipeline Gardener")
    parser.add_argument("--channel", default="", help="Optional channel_id filter")
    parser.add_argument("--run-tests", action="store_true", help="Run fast verification unittest suite")
    parser.add_argument("--apply-safe", action="store_true", help="Refresh channels/ hardlinks and prune published _cache/")
    parser.add_argument("--include-unpublished-cache", action="store_true", help="With --apply-safe, also prune completed unpublished _cache/")
    parser.add_argument("--no-ledger", action="store_true", help="Skip updating data/gardener_ledger.json")
    parser.add_argument("--out", default="", help="Markdown report path")
    parser.add_argument("--strict-exit", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    rep = run_gardener(
        root_dir=ROOT_DIR,
        channel_id=args.channel,
        run_tests=bool(args.run_tests),
        apply_safe=bool(args.apply_safe),
        include_unpublished_cache=bool(args.include_unpublished_cache),
        update_ledger=not bool(args.no_ledger),
    )
    md_out = Path(args.out) if args.out else (DATA_DIR / "gardener_report_latest.md")
    json_out = md_out.with_suffix(".json")
    write_gardener_reports(rep, md_out, json_out)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        render_console_report(rep, md_path=md_out)
    if args.strict_exit and not rep["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
