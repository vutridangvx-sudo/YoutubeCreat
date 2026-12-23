#!/usr/bin/env python3
"""
Unified Multi-Channel Studio Orchestrator (`studio_pipeline.py`)

Single entrypoint separating:
  - SHARED CORE (7-stage workflow, guards, visual matcher, renderer, QA, Notion sync)
  - CHANNEL-SPECIFIC CONFIG (`config/channels/<channel_id>.json` + thin channel skill)

Stages:
  0. status         -> Check channel DNA, pillar quota, narrative rotation
  1. discover       -> Route to vu_thesis | corridor_arbitrage | telegram_osint | trend_forecast
  2. gate-draft     -> Packaging CTR check + two-stage draft audit (if configured)
  3. hunt           -> Decompose beats -> hunt-shots -> hunt-scenes -> audit-sources
  4. gate-plan      -> audit-scenes --strict-cuts -> audit-plan -> packaging_guard -> render-verify-sheet --blind
  5. build          -> video_builder.py (+ optional --ab-pack + CapCut deploy) + read QA summary
  6. publish-sync   -> register-run -> verify-package (if two_stage) -> sync_studio_status.py + Notion checklist
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
CONFIG_DIR = ROOT_DIR / "config"
CHANNELS_DIR = CONFIG_DIR / "channels"
SKILLS_DIR = ROOT_DIR / ".agents" / "skills"
GLOBAL_ROUTER_SKILL = Path.home() / ".gemini" / "config" / "skills" / "social-video-pipeline" / "SKILL.md"
SYNC_STUDIO_SCRIPT = Path(r"D:\IAgent\ai-brain\scripts\sync_studio_status.py")
VECTCUT_PYTHON = Path(r"C:\Users\admin\tools\VectCutAPI\.venv\Scripts\python.exe")

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_hub import (  # noqa: E402
    clean_completed_caches,
    export_all_channels,
    export_channel_deliverables,
)
from channel_manager import load_channel_dna  # noqa: E402
from companion_kit import (  # noqa: E402
    VALID_COMPANION_SHORT_POLICIES,
    VALID_SHORT_PLATFORMS,
    VALID_SHORT_POSTS_POLICIES,
    audit_episode_companion_kit,
)
from graphics_guard import PRODUCTION_ARCHETYPE_DEFAULTS  # noqa: E402

console = Console()

VALID_DISCOVERY_MODES = frozenset({"vu_thesis", "corridor_arbitrage", "telegram_osint", "trend_forecast"})
VALID_APPROVAL_GATES = frozenset({"two_stage_human", "bilingual_review", "auto"})
VALID_VIDEO_FORMATS = frozenset({"long_16x9", "short_9x16"})
VALID_STATUSES = frozenset({"active", "standby"})


def _venv_python() -> str:
    cand = ROOT_DIR / ".venv" / "Scripts" / "python.exe"
    return str(cand) if cand.is_file() else sys.executable


def _run_cmd(cmd: list[str], *, check: bool = True) -> int:
    console.print(f"[dim]$ {' '.join(cmd)}[/dim]")
    res = subprocess.run(cmd, cwd=str(ROOT_DIR))
    if check and res.returncode != 0:
        raise RuntimeError(f"Command failed (exit={res.returncode}): {' '.join(cmd)}")
    return res.returncode


def list_channel_ids() -> list[str]:
    if not CHANNELS_DIR.is_dir():
        return []
    return sorted(p.stem for p in CHANNELS_DIR.glob("*.json"))


def _audit_skill_text_consistency(skill_name: str, text: str, lang: str = "") -> list[str]:
    """Detect stale or contradictory instructions inside active skills."""
    issues: list[str] = []
    # 1. unit_grid was banned by broadcast-motion-director Strict Chart Grammar
    for line in text.splitlines():
        low = line.lower()
        if "unit_grid" in low and not any(neg in low for neg in ("cấm", "ban", "không dùng", "loại bỏ", "bỏ `unit_grid`", "không được")):
            issues.append(f"{skill_name}: vẫn khuyến nghị 'unit_grid' đã bị cấm ở dòng: {line.strip()[:90]}")
            break

    # 2. subline on 16:9 must NOT be instructed as required field
    for line in text.splitlines():
        low = line.lower()
        if "`subline`" in low or '"subline"' in low:
            allowed_neg = (
                "bỏ",
                "trống",
                '""',
                "allow_subline_16x9",
                "cấm",
                "không dùng",
                "xóa",
                "tránh",
            )
            if not any(tok in low for tok in allowed_neg):
                issues.append(f"{skill_name}: vẫn yêu cầu 'subline' trên thumbnail: {line.strip()[:90]}")
                break

    # 3. Non-VI channels should not instruct VieNeu-TTS
    if lang and lang != "vi" and "vieneu" in text.lower():
        for line in text.splitlines():
            low = line.lower()
            if "vieneu" in low and not any(neg in low for neg in ("không dùng", "chỉ kênh vi", "thay cho vieneu")):
                issues.append(f"{skill_name} (lang={lang}): nhắc VieNeu-TTS trong kênh không phải tiếng Việt: {line.strip()[:90]}")
                break
    return issues


def validate_all_configs(check_skills: bool = True) -> dict[str, Any]:
    """Validate all channel JSONs, channel_dna.json parity, and active skills consistency."""
    errors: list[str] = []
    warnings: list[str] = []
    channels_summary: list[dict[str, Any]] = []

    valid_archetypes = set(PRODUCTION_ARCHETYPE_DEFAULTS.keys())
    channel_ids = list_channel_ids()
    if not channel_ids:
        errors.append("Không tìm thấy file cấu hình kênh nào trong config/channels/*.json")

    for cid in channel_ids:
        cfg_path = CHANNELS_DIR / f"{cid}.json"
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{cid}: Lỗi đọc JSON ({exc})")
            continue

        ch_errors: list[str] = []
        if data.get("channel_id") != cid:
            ch_errors.append(f"channel_id='{data.get('channel_id')}' không khớp tên file '{cid}'")

        market = str(data.get("target_market") or "").strip().lower()
        lang = str(data.get("language") or "").strip().lower()
        if not market or not lang:
            ch_errors.append("Thiếu target_market hoặc language")

        vo = data.get("voice_and_style") or {}
        for k in ("tts_engine", "voice", "speed"):
            if k not in vo:
                ch_errors.append(f"voice_and_style thiếu '{k}'")

        cp = data.get("compliance_policy") or {}
        arch = cp.get("production_archetype")
        if arch not in valid_archetypes:
            ch_errors.append(f"compliance_policy.production_archetype='{arch}' không hợp lệ ({sorted(valid_archetypes)})")

        vs = data.get("visual_and_editing_rules") or {}
        fmt = vs.get("default_video_format")
        if fmt not in VALID_VIDEO_FORMATS:
            ch_errors.append(f"visual_and_editing_rules.default_video_format='{fmt}' không hợp lệ")

        burn_long = vs.get("burn_subtitles_long")
        burn_short = vs.get("burn_subtitles_short")
        if not isinstance(burn_long, bool) or not isinstance(burn_short, bool):
            ch_errors.append("burn_subtitles_long và burn_subtitles_short bắt buộc phải là boolean")
        elif market == "ja":
            if not (burn_long and burn_short):
                ch_errors.append("Kênh thị trường JA bắt buộc bật burn_subtitles_long=true và burn_subtitles_short=true (telop Nhật)")
        else:
            if burn_long:
                ch_errors.append(f"Kênh thị trường {market.upper()} phải giữ Clean Frame cho bản Long (burn_subtitles_long=false)")

        pp = data.get("pipeline_profile") or {}
        if not isinstance(pp, dict) or not pp:
            ch_errors.append("Thiếu khối pipeline_profile")
        else:
            if pp.get("status") not in VALID_STATUSES:
                ch_errors.append(f"pipeline_profile.status='{pp.get('status')}' không hợp lệ")
            if pp.get("discovery_mode") not in VALID_DISCOVERY_MODES:
                ch_errors.append(f"pipeline_profile.discovery_mode='{pp.get('discovery_mode')}' không hợp lệ")
            if pp.get("approval_gate") not in VALID_APPROVAL_GATES:
                ch_errors.append(f"pipeline_profile.approval_gate='{pp.get('approval_gate')}' không hợp lệ")
            if not isinstance(pp.get("deploy_capcut"), bool):
                ch_errors.append("pipeline_profile.deploy_capcut phải là boolean")
            pkg = pp.get("packaging") or {}
            if pkg.get("allow_subline_16x9") is not False:
                ch_errors.append("pipeline_profile.packaging.allow_subline_16x9 phải là false")
            from youtube_metadata import YOUTUBE_EDUCATION_SUBTYPES, normalize_youtube_category_key

            yt_cat_raw = pp.get("youtube_category")
            if not yt_cat_raw or normalize_youtube_category_key(yt_cat_raw) is None:
                ch_errors.append(f"pipeline_profile.youtube_category='{yt_cat_raw}' thiếu hoặc không thuộc 15 danh mục YouTube chuẩn")
            yt_edu_t = str(pp.get("youtube_education_type") or "").strip().lower()
            if yt_edu_t and yt_edu_t not in YOUTUBE_EDUCATION_SUBTYPES:
                ch_errors.append(f"pipeline_profile.youtube_education_type='{yt_edu_t}' không hợp lệ")
            ck = pp.get("companion_kit") or {}
            if not isinstance(ck, dict) or not ck:
                ch_errors.append("Thiếu pipeline_profile.companion_kit")
            else:
                if ck.get("short_posts_policy") not in VALID_SHORT_POSTS_POLICIES:
                    ch_errors.append(f"companion_kit.short_posts_policy='{ck.get('short_posts_policy')}' không hợp lệ")
                if ck.get("companion_short_policy") not in VALID_COMPANION_SHORT_POLICIES:
                    ch_errors.append(f"companion_kit.companion_short_policy='{ck.get('companion_short_policy')}' không hợp lệ")
                sp_list = ck.get("short_platforms")
                if not isinstance(sp_list, list) or not sp_list or any(x not in VALID_SHORT_PLATFORMS for x in sp_list):
                    ch_errors.append(f"companion_kit.short_platforms không hợp lệ ({sp_list})")
                if not isinstance(ck.get("related_video_funnel"), bool):
                    ch_errors.append("companion_kit.related_video_funnel phải là boolean")
                tt_cfg = ck.get("tiktok_funnel")
                if tt_cfg is not None:
                    if not isinstance(tt_cfg, dict):
                        ch_errors.append("companion_kit.tiktok_funnel phải là object")
                    else:
                        if not isinstance(tt_cfg.get("enabled"), bool):
                            ch_errors.append("companion_kit.tiktok_funnel.enabled phải là boolean")
                        if tt_cfg.get("enabled") and not str(tt_cfg.get("youtube_channel_search_name") or "").strip():
                            ch_errors.append("companion_kit.tiktok_funnel.youtube_channel_search_name không được trống khi enabled=true")
                        dh = tt_cfg.get("delay_hours_after_long")
                        if dh is not None and (not isinstance(dh, list) or len(dh) != 2 or any(not isinstance(v, (int, float)) or v < 0 for v in dh)):
                            ch_errors.append("companion_kit.tiktok_funnel.delay_hours_after_long phải là mảng 2 số >= 0")
                        pct = tt_cfg.get("audience_region_check_pct")
                        if pct is not None and (not isinstance(pct, (int, float)) or not (0 < pct <= 100)):
                            ch_errors.append("companion_kit.tiktok_funnel.audience_region_check_pct phải trong khoảng (0, 100]")
                        cue_s = tt_cfg.get("cue_duration_sec")
                        if cue_s is not None and (not isinstance(cue_s, (int, float)) or not (1.0 <= cue_s <= 10.0)):
                            ch_errors.append("companion_kit.tiktok_funnel.cue_duration_sec phải trong khoảng [1.0, 10.0]")
            skill_slug = str(pp.get("channel_skill") or "").strip()
            if pp.get("status") == "active" and not skill_slug:
                ch_errors.append("Kênh active bắt buộc khai báo pipeline_profile.channel_skill")
            if skill_slug:
                sk_file = SKILLS_DIR / skill_slug / "SKILL.md"
                if not sk_file.is_file():
                    ch_errors.append(f"Thiếu channel skill: {sk_file}")
                elif check_skills:
                    sk_issues = _audit_skill_text_consistency(skill_slug, sk_file.read_text(encoding="utf-8"), lang=lang)
                    ch_errors.extend(sk_issues)

        errors.extend(f"[{cid}] {e}" for e in ch_errors)
        channels_summary.append(
            {
                "channel_id": cid,
                "status": pp.get("status"),
                "market": market,
                "archetype": arch,
                "discovery_mode": pp.get("discovery_mode"),
                "approval_gate": pp.get("approval_gate"),
                "format": fmt,
                "burn_subs": f"{burn_long}/{burn_short}",
                "skill": pp.get("channel_skill") or "-",
                "ok": len(ch_errors) == 0,
            }
        )

    # Check config/channel_dna.json parity with tech_decode.json
    default_dna_p = CONFIG_DIR / "channel_dna.json"
    tech_p = CHANNELS_DIR / "tech_decode.json"
    if not default_dna_p.is_file():
        errors.append("Thiếu config/channel_dna.json")
    elif tech_p.is_file():
        if json.loads(default_dna_p.read_text(encoding="utf-8")) != json.loads(tech_p.read_text(encoding="utf-8")):
            errors.append("config/channel_dna.json bị lệch với config/channels/tech_decode.json")

    # Validate unified publish schedule schema (`publish_policy.schedule` with `growth_review.weekly` fallback)
    try:
        from publish_review_queue import get_stream_schedule

        for cid in channel_ids:
            cfg_p = CHANNELS_DIR / f"{cid}.json"
            if not cfg_p.is_file():
                continue
            c_data = json.loads(cfg_p.read_text(encoding="utf-8-sig"))
            for st_k in ("long", "short"):
                try:
                    sc = get_stream_schedule(c_data, st_k)
                    if sc and sc.get("source") == "growth_review.weekly":
                        warnings.append(
                            f"{cid}: đang dùng lịch legacy `growth_review.weekly.{st_k}` (nên chuyển dần sang `publish_policy.schedule`)."
                        )
                except ValueError as s_exc:
                    errors.append(f"{cid}: lỗi lịch đăng `{st_k}` -> {s_exc}")
    except Exception as sch_exc:
        errors.append(f"Không kiểm tra được schema lịch đăng kênh: {sch_exc}")

    # Check active workspace skills & global router skill
    if check_skills and SKILLS_DIR.is_dir():
        for sk_md in sorted(SKILLS_DIR.glob("*/SKILL.md")):
            s_name = sk_md.parent.name
            if s_name.startswith("_"):
                continue
            txt = sk_md.read_text(encoding="utf-8")
            lang_hint = "ja" if s_name.endswith("-jp") else ("pl" if s_name.endswith("-pl") else ("de" if s_name.endswith("-de") else ""))
            for issue in _audit_skill_text_consistency(s_name, txt, lang=lang_hint):
                if issue not in errors:
                    errors.append(issue)

        if GLOBAL_ROUTER_SKILL.is_file():
            g_issues = _audit_skill_text_consistency(
                "global:social-video-pipeline",
                GLOBAL_ROUTER_SKILL.read_text(encoding="utf-8"),
            )
            errors.extend(g_issues)
        else:
            warnings.append(f"Không tìm thấy global router skill tại {GLOBAL_ROUTER_SKILL}")

    # Agent docs byte-budget, pointer integrity, and blueprint channel parity checks
    agents_md = ROOT_DIR / "AGENTS.md"
    if not agents_md.is_file():
        errors.append("Thiếu AGENTS.md ở thư mục gốc")
    else:
        agents_bytes = len(agents_md.read_bytes())
        if agents_bytes > 20_000:
            errors.append(
                f"AGENTS.md vượt trần cứng 20,000 bytes ({agents_bytes} bytes) — nguy cơ bị hệ thống cắt cụt context tự động! Hãy tách phần chi tiết sang docs/agent_playbooks/."
            )
        elif agents_bytes > 18_500:
            warnings.append(
                f"AGENTS.md gần chạm trần ({agents_bytes}/18,500 bytes) — nên tỉa bớt hoặc chuyển chi tiết sang docs/agent_playbooks/."
            )

    blueprint_md = ROOT_DIR / "docs" / "studio_pipeline_blueprint.md"
    if not blueprint_md.is_file():
        errors.append("Thiếu docs/studio_pipeline_blueprint.md")
    else:
        bp_text = blueprint_md.read_text(encoding="utf-8")
        for cid in channel_ids:
            if cid not in bp_text:
                errors.append(f"docs/studio_pipeline_blueprint.md thiếu kênh '{cid}' đang có trong config/channels/*.json")

    ptr_re = re.compile(
        r"(?:src|docs|config|tools|\.agents/skills)/[A-Za-z0-9_./\\-]+\.(?:py|md|json|yaml|html|cmd|ps1)"
    )
    for doc_p in (agents_md, blueprint_md):
        if not doc_p.is_file():
            continue
        doc_txt = doc_p.read_text(encoding="utf-8")
        rel_doc = str(doc_p.relative_to(ROOT_DIR))
        for m in ptr_re.finditer(doc_txt):
            raw_ptr = m.group(0).replace("\\", "/")
            if any(ch in raw_ptr for ch in ("*", "<", ">", "{", "}")):
                continue
            target_p = ROOT_DIR / raw_ptr
            if not target_p.exists():
                errors.append(f"{rel_doc}: con trỏ file bị gãy -> '{raw_ptr}'")

    return {
        "passed": len(errors) == 0,
        "channels_count": len(channels_summary),
        "channels": channels_summary,
        "errors": errors,
        "warnings": warnings,
    }


def describe_channel(channel_id: str) -> dict[str, Any]:
    """Return structured Shared vs Channel-Specific breakdown and 7-stage CLI commands."""
    dna = load_channel_dna(channel_id)
    pp = dna.get("pipeline_profile") or {}
    cp = dna.get("compliance_policy") or {}
    vs = dna.get("visual_and_editing_rules") or {}
    vo = dna.get("voice_and_style") or {}
    py = _venv_python()
    sp = str(SRC_DIR / "studio_pipeline.py")

    return {
        "channel_id": channel_id,
        "channel_name": dna.get("channel_name", ""),
        "brand_tag": dna.get("brand_tag", ""),
        "shared_core": {
            "orchestrator": "src/studio_pipeline.py",
            "rules_ssot": ["AGENTS.md", "docs/studio_pipeline_blueprint.md"],
            "specialist_skills": [
                "youtube-packaging-director",
                "script-review-director",
                "shot-visual-director",
                "broadcast-motion-director",
            ],
            "guards": [
                "project_isolation.py",
                "packaging_guard.py",
                "graphics_guard.py",
                "compliance_guard.py",
                "visual_matcher.py",
                "post_render_qa.py",
                "codebase_gardener.py",
            ],
            "engines": [
                "video_builder.py + incremental_cache.py",
                "playwright_thumbnail.py / thumbnail_builder.py",
                "youtube_seo_intel.py / youtube_trends_intel.py",
                "map_animator.py / doc_renderer.py / web_graphics.py / remotion_renderer.py",
            ],
        },
        "channel_specific": {
            "config_file": f"config/channels/{channel_id}.json",
            "database": f"data/{channel_id}.db",
            "runs_dir": f"runs/{channel_id}/<episode_slug>/",
            "channel_skill": pp.get("channel_skill") or "(dùng router chung)",
            "status": pp.get("status", "unknown"),
            "target_market": dna.get("target_market", "vi"),
            "language": dna.get("language", "vi"),
            "map_standard": dna.get("map_standard", "vn_sovereignty" if dna.get("target_market") == "vi" else "international"),
            "production_archetype": cp.get("production_archetype"),
            "discovery_mode": pp.get("discovery_mode"),
            "corridors": pp.get("corridors", []),
            "approval_gate": pp.get("approval_gate"),
            "default_video_format": vs.get("default_video_format"),
            "burn_subtitles_long": vs.get("burn_subtitles_long"),
            "burn_subtitles_short": vs.get("burn_subtitles_short"),
            "tts": f"{vo.get('tts_engine')} / {vo.get('voice')} (speed={vo.get('speed')})",
            "deploy_capcut": pp.get("deploy_capcut", False),
            "youtube_category": pp.get("youtube_category", "education"),
            "youtube_education_type": pp.get("youtube_education_type", ""),
            "companion_kit": pp.get("companion_kit", {}),
        },
        "stage_commands": {
            "0_status": f'& "{py}" "{sp}" status --channel {channel_id} --json',
            "1_discover": f'& "{py}" "{sp}" discover --channel {channel_id}',
            "2_gate_draft": f'& "{py}" "{sp}" gate-draft --channel {channel_id} --run-dir "runs\\{channel_id}\\<slug>" --plan "runs\\{channel_id}\\<slug>\\script_draft.json"',
            "3_hunt": f'& "{py}" "{sp}" hunt --channel {channel_id} --plan "runs\\{channel_id}\\<slug>\\script_draft.json" --out-dir "runs\\{channel_id}\\<slug>"',
            "4_gate_plan": f'& "{py}" "{sp}" gate-plan --channel {channel_id} --plan "runs\\{channel_id}\\<slug>\\script_plan.json"',
            "5_build": f'& "{py}" "{sp}" build --channel {channel_id} --plan "runs\\{channel_id}\\<slug>\\script_plan.json"',
            "6_publish_sync": f'& "{py}" "{sp}" publish-sync --channel {channel_id} --run-dir "runs\\{channel_id}\\<slug>"',
        },
        "topic_audit_command": f'& "{py}" "{sp}" topic-audit --channel {channel_id} --topic "<tu_khoa_chu_de>"',
        "seo_research_command": f'& "{py}" "{sp}" seo-research --channel {channel_id} --topic "<tu_khoa_chu_de>"',
        "seo_trends_command": f'& "{py}" "{sp}" seo-trends --channel {channel_id} --seed "<tu_khoa_goc>" --time-period 12m --property youtube',
    }


def cmd_validate_configs(args: argparse.Namespace) -> int:
    rep = validate_all_configs(check_skills=True)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        tbl = Table(title="Studio Channels & Config Sync Audit")
        for col in ("Channel", "Status", "Market", "Archetype", "Discovery", "Gate", "Fmt", "BurnSub(L/S)", "Skill", "OK"):
            tbl.add_column(col)
        for row in rep["channels"]:
            tbl.add_row(
                row["channel_id"],
                str(row["status"]),
                str(row["market"]),
                str(row["archetype"]),
                str(row["discovery_mode"]),
                str(row["approval_gate"]),
                str(row["format"]),
                str(row["burn_subs"]),
                str(row["skill"]),
                "[green]PASS[/green]" if row["ok"] else "[red]FAIL[/red]",
            )
        console.print(tbl)
        for w in rep["warnings"]:
            console.print(f"[yellow]⚠ {w}[/yellow]")
        for e in rep["errors"]:
            console.print(f"[red]✖ {e}[/red]")
        status_str = "[bold green]ALL SYNCED[/bold green]" if rep["passed"] else f"[bold red]FAILED ({len(rep['errors'])} errors)[/bold red]"
        console.print(f"Summary: {status_str}")
    if args.strict_exit and not rep["passed"]:
        return 1
    return 0


def cmd_describe(args: argparse.Namespace) -> int:
    info = describe_channel(args.channel)
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    cs = info["channel_specific"]
    console.print(
        Panel.fit(
            f"[bold cyan]{info['channel_id']}[/bold cyan] — {info['channel_name']} ({info['brand_tag']})\n"
            f"Status: [bold]{cs['status']}[/bold] | Market: {cs['target_market']} | Archetype: [yellow]{cs['production_archetype']}[/yellow]\n"
            f"Discovery: {cs['discovery_mode']} {cs['corridors'] or ''} | Approval: {cs['approval_gate']}\n"
            f"Format: {cs['default_video_format']} | BurnSub(L/S): {cs['burn_subtitles_long']}/{cs['burn_subtitles_short']} | CapCut: {cs['deploy_capcut']}\n"
            f"TTS: {cs['tts']} | Skill: {cs['channel_skill']}\n"
            f"Config: {cs['config_file']} | DB: {cs['database']}",
            title="Channel-Specific Profile",
        )
    )
    tbl = Table(title="7-Stage Unified Flow Commands")
    tbl.add_column("Stage")
    tbl.add_column("Command")
    for st, cmd in info["stage_commands"].items():
        tbl.add_row(st, cmd)
    console.print(tbl)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "channel_manager.py"), "--channel", args.channel, "status"]
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd, check=False)


def cmd_inventory(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "channel_manager.py")]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    cmd.append("inventory")
    if not args.channel or args.all_channels:
        cmd.append("--all-channels")
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd, check=False)


def cmd_check_topic(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "channel_manager.py"),
        "--channel",
        args.channel,
        "check-topic",
        "--topic",
        args.topic,
    ]
    if args.pillar:
        cmd.extend(["--pillar", args.pillar])
    if args.thesis:
        cmd.extend(["--thesis", args.thesis])
    if args.ref_url:
        cmd.extend(["--ref-url", args.ref_url])
    if args.strict_exit:
        cmd.append("--strict-exit")
    return _run_cmd(cmd, check=False)


def cmd_mark_published(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "channel_manager.py"),
        "--channel",
        args.channel,
        "mark-published",
        "--run-slug",
        args.run_slug,
        "--url",
        args.url,
    ]
    if args.published_at:
        cmd.extend(["--published-at", args.published_at])
    return _run_cmd(cmd, check=False)


def cmd_discover(args: argparse.Namespace) -> int:
    dna = load_channel_dna(args.channel)
    pp = dna.get("pipeline_profile") or {}
    mode = pp.get("discovery_mode")
    py = _venv_python()
    runs_ch = ROOT_DIR / "runs" / args.channel

    if mode == "corridor_arbitrage":
        corridors = args.corridors or pp.get("corridors") or []
        out_p = args.out or str(runs_ch / "_radar" / "matchmake_latest.json")
        Path(out_p).parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            py,
            str(SRC_DIR / "niche_arbitrage_scanner.py"),
            "matchmake",
            "--target-market",
            str(dna.get("target_market") or "en"),
            "--window",
            args.window,
            "--per-query-limit",
            str(args.per_query_limit),
            "--max-channel-probes",
            str(args.max_channel_probes),
            "--out",
            out_p,
        ]
        if corridors:
            cmd.extend(["--corridors", *corridors])
        return _run_cmd(cmd)

    if mode == "vu_thesis":
        if not args.topic or not args.vu_thesis or not args.pillar:
            raise ValueError("Kênh vu_thesis yêu cầu --topic, --vu-thesis và --pillar khi chạy discover")
        cmd = [
            py,
            str(SRC_DIR / "commentary_studio.py"),
            "--channel",
            args.channel,
            "init-brief",
            "--topic",
            args.topic,
            "--vu-thesis",
            args.vu_thesis,
            "--pillar",
            args.pillar,
        ]
        if args.queries:
            cmd.extend(["--queries", *args.queries])
        return _run_cmd(cmd)

    if mode == "telegram_osint":
        out_p = args.out or str(runs_ch / "_radar" / "latest_telegram_osint.json")
        Path(out_p).parent.mkdir(parents=True, exist_ok=True)
        return _run_cmd([py, str(SRC_DIR / "telegram_ingestor.py"), "scan", "--out", out_p])

    if mode == "trend_forecast":
        out_p = args.out or str(runs_ch / "_radar" / "latest_forecast.json")
        Path(out_p).parent.mkdir(parents=True, exist_ok=True)
        cmd = [py, str(SRC_DIR / "trend_forecaster.py"), "--channel", args.channel, "forecast", "--out", out_p]
        if args.topic:
            cmd.extend(["--topic", args.topic])
        return _run_cmd(cmd)

    raise ValueError(f"Unsupported discovery_mode: {mode}")


def cmd_gate_draft(args: argparse.Namespace) -> int:
    dna = load_channel_dna(args.channel)
    pp = dna.get("pipeline_profile") or {}
    cp = dna.get("compliance_policy") or {}
    gate = pp.get("approval_gate", "auto")
    py = _venv_python()

    if cp.get("require_script_review_before_render"):
        from compliance_guard import validate_script_review_report

        run_p = Path(args.run_dir)
        ep_root = run_p.parent if run_p.name in ("long", "short") else run_p
        sr_res = validate_script_review_report(run_p, ep_root)
        if not sr_res["passed"]:
            raise RuntimeError(
                f"[studio_pipeline gate-draft] CHƯA QUA CỔNG REVIEW KỊCH BẢN ĐỘC LẬP: {sr_res['reason']}"
            )
        console.print(f"[green]✔ Independent Script Review Gate PASSED ({sr_res['path']})[/green]")

    if args.plan and Path(args.plan).is_file():
        _run_cmd([py, str(SRC_DIR / "packaging_guard.py"), "--plan", args.plan])

    from fiction_guard import is_original_fiction

    autopilot = bool(getattr(args, "autopilot", False))
    if is_original_fiction(None, dna):
        run_p = Path(args.run_dir).resolve()
        pkg_p = run_p / "story_package.json"
        if not pkg_p.is_file():
            raise RuntimeError(f"[studio_pipeline gate-draft] Thiếu story_package.json trong {run_p}")
        _run_cmd(
            [
                py,
                str(SRC_DIR / "story_package_adapter.py"),
                "--package",
                str(pkg_p),
                "--channel",
                args.channel,
                "--strict-exit",
            ]
        )
        plan_cand = Path(args.plan) if (args.plan and Path(args.plan).is_file()) else (run_p / "script_plan.json")
        if plan_cand.is_file() and not args.plan:
            _run_cmd([py, str(SRC_DIR / "packaging_guard.py"), "--plan", str(plan_cand)])
        if autopilot:
            console.print(
                "[bold green]✓ Autopilot AI Gate PASSED (original_fiction story-adapt + packaging + script_review PASSED)![/bold green]"
            )
        else:
            console.print(
                "[yellow]⏸ Bản thảo original_fiction đã qua story-adapt + script_review — sẵn sàng sinh ảnh theo image_brief.md![/yellow]"
            )
    elif gate == "two_stage_human":
        _run_cmd(
            [
                py,
                str(SRC_DIR / "commentary_studio.py"),
                "--channel",
                args.channel,
                "audit-draft",
                "--run-dir",
                args.run_dir,
                "--strict-exit",
            ]
        )
        if autopilot:
            run_p = Path(args.run_dir).resolve()
            ep_root = run_p.parent if run_p.name in ("long", "short") else run_p
            _run_cmd(
                [
                    py,
                    str(SRC_DIR / "commentary_studio.py"),
                    "--channel",
                    args.channel,
                    "approve-brief",
                    "--run-dir",
                    str(ep_root),
                    "--autopilot",
                ]
            )
            console.print("[bold green]✓ Autopilot AI Gate PASSED — đã tự mở khóa Stage 2 (không cần duyệt tay)![/bold green]")
        else:
            console.print("[yellow]⏸ Chờ người dùng duyệt bản thảo, sau đó chạy commentary_studio.py approve-brief![/yellow]")
    elif gate == "bilingual_review":
        review_p = Path(args.run_dir) / "bilingual_review.md"
        if not review_p.is_file():
            console.print(f"[yellow]⚠ Chưa thấy {review_p} — cần xuất bản đối chiếu song ngữ trước khi dựng.[/yellow]")
        elif autopilot:
            console.print("[bold green]✓ Autopilot AI Gate PASSED (bilingual_review.md đã sẵn sàng — tiếp tục Stage 3)![/bold green]")
    console.print("[cyan]📌 Notion Sync: Cập nhật Video Queue -> Trạng thái = 'Đang làm', MP4 sẵn sàng = '__NO__'[/cyan]")
    return 0


def cmd_hunt(args: argparse.Namespace) -> int:
    py = _venv_python()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    shot_sheet = out_dir / "shot_sheet.json"
    shot_cands = out_dir / "shot_candidates.json"
    scene_broll = out_dir / "scene_broll_candidates.json"
    approved = out_dir / "approved_sources.json"

    # Auto-run Smart Visual Treatment Filter before hunting shots so every scene uses the clearest visual type
    try:
        from visual_style_router import route_plan_visuals

        dna_h = load_channel_dna(args.channel)
        arch_h = str((dna_h.get("compliance_policy") or {}).get("production_archetype") or "")
        plan_obj_h = json.loads(Path(args.plan).read_text(encoding="utf-8-sig"))
        vr_rep = route_plan_visuals(plan_obj_h, archetype=arch_h)
        vr_out = out_dir / "visual_routing_plan.json"
        vr_out.write_text(json.dumps(vr_rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        mx = vr_rep["visual_mix_pct"]
        console.print(
            f"[cyan]✓ Auto Visual Style Filter ({vr_rep['style_profile']['palette']}):[/cyan] "
            f"B-roll={mx['real_broll']}% | B-roll+Stat={mx['real_broll_with_overlay']}% | Full-Graphic={mx['full_graphic']}% -> {vr_out.name}"
        )
    except Exception as exc:
        console.print(f"[yellow]⚠ Bỏ qua auto visual filter: {exc}[/yellow]")

    _run_cmd(
        [
            py,
            str(SRC_DIR / "shot_asset_hunter.py"),
            "--channel",
            args.channel,
            "decompose",
            "--plan",
            args.plan,
            "--max-beat-sec",
            str(args.max_beat_sec),
            "--out",
            str(shot_sheet),
        ]
    )
    hunt_cmd = [
        py,
        str(SRC_DIR / "shot_asset_hunter.py"),
        "--channel",
        args.channel,
        "hunt-shots",
        "--shot-sheet",
        str(shot_sheet),
        "--per-shot",
        str(args.per_shot),
        "--orientation",
        str(getattr(args, "orientation", "auto")),
        "--out",
        str(shot_cands),
    ]
    if args.cc_only:
        hunt_cmd.append("--cc-only")
    no_yt = bool(getattr(args, "no_youtube", False))
    if no_yt:
        hunt_cmd.append("--no-youtube")
    _run_cmd(hunt_cmd)

    shot_rep = json.loads(shot_cands.read_text(encoding="utf-8")) if shot_cands.is_file() else {}
    yt_still_active = bool((shot_rep.get("providers_active") or {}).get("youtube_ytdlp", True)) and not no_yt

    existing_scene_broll: dict[str, Any] | None = None
    if yt_still_active:
        _run_cmd(
            [
                py,
                str(SRC_DIR / "trend_forecaster.py"),
                "--channel",
                args.channel,
                "hunt-scenes",
                "--plan",
                args.plan,
                "--per-scene",
                str(args.per_shot),
                "--out",
                str(scene_broll),
            ]
        )
        if scene_broll.is_file():
            existing_scene_broll = json.loads(scene_broll.read_text(encoding="utf-8"))
    else:
        console.print("[cyan]⚡ Bỏ qua trend_forecaster.py hunt-scenes (chế độ Direct-HTTP / YouTube Circuit-Breaker) — tổng hợp ứng viên trực tiếp từ shot_candidates.json.[/cyan]")

    from shot_asset_hunter import build_scene_candidates_from_shot_report

    build_scene_candidates_from_shot_report(
        shot_rep,
        Path(args.plan),
        existing_scene_broll=existing_scene_broll,
        out_path=scene_broll,
    )

    audit_cmd = [
        py,
        str(SRC_DIR / "compliance_guard.py"),
        "--channel",
        args.channel,
        "audit-sources",
        "--candidates",
        str(scene_broll),
        "--out",
        str(approved),
    ]
    if args.strict_license:
        audit_cmd.append("--strict-license")
    _run_cmd(audit_cmd)
    if getattr(args, "collect_open_video", False):
        return subprocess.run([py, str(SRC_DIR / "open_video_fallback.py"),
                               "--episode", str(out_dir), "--download"], cwd=str(ROOT_DIR)).returncode
    console.print(f"[green]✓ Săn nguồn xong. Bước tiếp: media_ingest.py vào <episode_root>\\sources\\ rồi soi 100% contact_sheet*.jpg bằng read_file.[/green]")
    return 0


def cmd_gate_plan(args: argparse.Namespace) -> int:
    py = _venv_python()
    plan_p = Path(args.plan)
    verify_dir = Path(args.out_verify_dir) if args.out_verify_dir else plan_p.parent / "verify_sheets"
    verify_dir.mkdir(parents=True, exist_ok=True)

    audit_cmd = [py, str(SRC_DIR / "visual_matcher.py"), "audit-scenes", "--plan", str(plan_p), "--strict-cuts", "--strict-exit"]
    if getattr(args, "require_blind_qa", False):
        audit_cmd.append("--require-blind-qa")
    _run_cmd(audit_cmd)
    _run_cmd([py, str(SRC_DIR / "compliance_guard.py"), "--channel", args.channel, "audit-plan", "--plan", str(plan_p), "--strict-exit"])
    _run_cmd([py, str(SRC_DIR / "packaging_guard.py"), "--plan", str(plan_p), "--strict-exit", "--min-score", "80"])
    dna_gp = load_channel_dna(args.channel)
    if str(dna_gp.get("target_market") or "").strip().lower() == "ja":
        _run_cmd([py, str(SRC_DIR / "ja_reading_audit.py"), "--plan", str(plan_p), "--channel", args.channel, "--strict-exit"])

    # Auto-run localized anti-overflow & shared catalog sovereignty validator + visual mix audit
    try:
        from payload_validator import validate_payload
        from visual_style_router import route_plan_visuals

        dna_gp = load_channel_dna(args.channel)
        arch_gp = str((dna_gp.get("compliance_policy") or {}).get("production_archetype") or "")
        plan_obj_gp = json.loads(plan_p.read_text(encoding="utf-8-sig"))
        pv_rep = validate_payload(plan_obj_gp)
        if not pv_rep["passed"]:
            console.print(f"[yellow]⚠ Payload Validator cảnh báo ({pv_rep['lang']}): {pv_rep['errors'][:3]}[/yellow]")
        else:
            console.print(f"[dim]✓ Payload Validator PASS ({pv_rep['lang']}, {pv_rep['scene_count']} scenes)[/dim]")
        vr_rep_gp = route_plan_visuals(plan_obj_gp, archetype=arch_gp)
        (verify_dir / "visual_routing_plan.json").write_text(
            json.dumps(vr_rep_gp, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    except Exception as exc:
        console.print(f"[yellow]⚠ Bỏ qua auto payload/visual check: {exc}[/yellow]")

    verify_cmd = [py, str(SRC_DIR / "visual_matcher.py"), "render-verify-sheet", "--plan", str(plan_p), "--out-dir", str(verify_dir), "--blind"]
    has_qa_cache = (verify_dir / "blind_qa_cache.json").is_file() or (verify_dir / "blind_qa_verdict.json").is_file()
    use_incremental = (getattr(args, "incremental", False) or has_qa_cache) and not getattr(args, "full_qa", False)
    if use_incremental:
        verify_cmd.append("--incremental")
    _run_cmd(verify_cmd)
    console.print(
        f"[green]✓ Pre-render gates PASSED. Giao Subagent 'research' độc lập đọc 100% {verify_dir}\\blind_verify_sheet_*.jpg "
        f"và xuất {verify_dir}\\blind_qa_verdict.json (kèm `plan_shots_hash` từ blind_verify_manifest.json) trước khi build.[/green]"
    )
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    dna = load_channel_dna(args.channel)
    pp = dna.get("pipeline_profile") or {}
    py = _venv_python()
    plan_p = Path(args.plan)
    run_dir = plan_p.parent

    vb_cmd = [py, str(SRC_DIR / "video_builder.py"), "--plan", str(plan_p)]
    if args.only_metadata:
        vb_cmd.append("--only-metadata")
    _run_cmd(vb_cmd)

    if args.ab_pack:
        _run_cmd([py, str(SRC_DIR / "playwright_thumbnail.py"), "--plan", str(plan_p), "--ab-pack"])

    if not args.only_metadata and pp.get("deploy_capcut") and not args.skip_capcut:
        if VECTCUT_PYTHON.is_file():
            _run_cmd([str(VECTCUT_PYTHON), str(SRC_DIR / "capcut_deployer.py"), "--run-dir", str(run_dir)])
        else:
            console.print(f"[yellow]⚠ Không thấy VectCut Python tại {VECTCUT_PYTHON}, bỏ qua CapCut deploy.[/yellow]")

    if not args.only_metadata:
        try:
            from timeline_ir import export_otio

            plan_obj = json.loads(plan_p.read_text(encoding="utf-8-sig"))
            otio_rep = export_otio(plan_obj, run_dir / "timeline.otio", fps=30, write_payloads_json=True)
            console.print(
                f"[dim]OTIO Auto-Export: {otio_rep['otio_path']} "
                f"({otio_rep['video_clips_count']} clips, {otio_rep['template_payloads_count']} props)[/dim]"
            )
        except Exception as exc:
            console.print(f"[yellow]⚠ Bỏ qua auto-export OTIO: {exc}[/yellow]")

        # Auto-compact subtitles.srt -> Zero-Gap segments_compact.txt for zero-token follow-up edits
        srt_p = run_dir / "subtitles.srt"
        if srt_p.is_file():
            try:
                from compact_transcript import compact_transcript_to_file

                aud_cand = next(
                    (p for p in (run_dir / "mastered_audio.mp3", run_dir / "voiceover.mp3", run_dir / "voiceover.wav") if p.is_file()),
                    None,
                )
                c_rep = compact_transcript_to_file(srt_p, run_dir / "segments_compact.txt", audio_path=aud_cand)
                console.print(
                    f"[dim]Auto Compact Transcript: segments_compact.txt ({c_rep['segments_count']} segs, -{c_rep['reduction_pct']}% bytes)[/dim]"
                )
            except Exception as exc:
                console.print(f"[yellow]⚠ Bỏ qua auto-compact transcript: {exc}[/yellow]")

    qa_path = run_dir / "qa_report.json"
    if qa_path.is_file():
        qa = json.loads(qa_path.read_text(encoding="utf-8"))
        console.print(
            f"[cyan]QA Summary:[/cyan] passed={qa.get('passed')} | black={qa.get('black_frames_count')} | "
            f"freeze={qa.get('freeze_gt_limit_count')} | preview={qa.get('qa_preview_sheet')}"
        )
    console.print("[green]✓ Nhớ dùng read_file kiểm tra trực quan thumbnail_*.jpg và qa_preview_sheet.jpg trước khi bàn giao![/green]")
    return 0


def cmd_publish_sync(args: argparse.Namespace) -> int:
    dna = load_channel_dna(args.channel)
    pp = dna.get("pipeline_profile") or {}
    py = _venv_python()
    run_dir = Path(args.run_dir)

    # Hard Pre-Publish Gate lock for `goc_nhin_vu` (blocks publish-sync if any of the 6 post-mortem gates fail)
    if args.channel == "goc_nhin_vu":
        ep_root_chk = run_dir.parent if run_dir.name in ("long", "short") else run_dir
        manifest_cand = ep_root_chk / "timeline_manifest.json"
        plan_cand = run_dir / "script_plan.json"
        in_doc = manifest_cand if (manifest_cand.is_file() and run_dir.name != "short") else plan_cand
        mp4_cand = next(
            (p for p in (run_dir / "final_doc_16x9.mp4", run_dir / "final_long_16x9.mp4", run_dir / "final_doc_9x16.mp4", run_dir / "final_short.mp4") if p.is_file()),
            None,
        )
        srt_cand = run_dir / "subtitles.srt"
        tl_cand = run_dir / "scene_sync_timeline.json"
        if in_doc.is_file():
            gate_cmd = [
                py, str(SRC_DIR / "timeline_manifest.py"), "audit",
                "--input", str(in_doc),
                "--report-out", str(run_dir / "pre_publish_gate_report.json"),
                "--strict-exit",
            ]
            if mp4_cand:
                gate_cmd.extend(["--mp4", str(mp4_cand)])
            if srt_cand.is_file():
                gate_cmd.extend(["--srt", str(srt_cand)])
            if tl_cand.is_file():
                gate_cmd.extend(["--timeline", str(tl_cand)])
            _run_cmd(gate_cmd)

    reg_cmd = [py, str(SRC_DIR / "channel_manager.py"), "--channel", args.channel, "register-run", "--run-dir", str(run_dir)]
    if args.idea_id:
        reg_cmd.extend(["--idea-id", str(args.idea_id)])
    if args.pillar:
        reg_cmd.extend(["--pillar", args.pillar])
    _run_cmd(reg_cmd)

    if pp.get("approval_gate") == "two_stage_human":
        ep_root = run_dir.parent if run_dir.name in ("long", "short") else run_dir
        _run_cmd([py, str(SRC_DIR / "commentary_studio.py"), "--channel", args.channel, "verify-package", "--run-dir", str(ep_root), "--strict-exit"])

    if SYNC_STUDIO_SCRIPT.is_file():
        _run_cmd([py, str(SYNC_STUDIO_SCRIPT)], check=False)

    hub_res = export_channel_deliverables(args.channel)
    console.print(
        f"[green]✓ Channel Hub Synced:[/green] channels/{args.channel}/ "
        f"({hub_res['episodes_count']} tập, {hub_res['exported_files']} file thành phẩm)"
    )

    ck_audit = audit_episode_companion_kit(run_dir, channel_id=args.channel)
    if ck_audit["passed"]:
        console.print(
            f"[green]✓ Companion Kit OK:[/green] social_posts.md={ck_audit['has_social_posts_md']} | "
            f"short_mp4={ck_audit['has_short_mp4']} (policy={ck_audit['policy']['companion_short_policy']})"
        )
    else:
        for msg in ck_audit["missing_required"]:
            console.print(f"[yellow]⚠ Companion Kit cần bổ sung: {msg}[/yellow]")

    console.print("[cyan]📌 Notion Sync: Cập nhật Video Queue -> 'Đã render - Chờ đăng', DB Kênh Video & bắn comment mention user![/cyan]")
    return 0


def cmd_auto_publish(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "youtube_publisher.py"),
        "auto-publish",
        "--plan",
        args.plan,
        "--privacy",
        args.privacy,
        "--min-buffer-hours",
        str(args.min_buffer_hours),
        "--min-gap-hours",
        str(args.min_gap_hours),
    ]
    if getattr(args, "fallback_cdp", False):
        cmd.append("--fallback-cdp")
    if getattr(args, "cdp_url", ""):
        cmd.extend(["--cdp-url", args.cdp_url])
    if args.dry_run:
        cmd.append("--dry-run")
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_autopilot(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "engagement_copilot.py"),
        "full-cycle",
        "--target-runway",
        str(args.target_runway),
        "--max-uploads-per-day",
        str(args.max_uploads_per_day),
        "--min-long-runway",
        str(args.min_long_runway),
        "--max-replies",
        str(args.max_replies),
    ]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.no_auto_reply:
        cmd.append("--no-auto-reply")
    if args.no_cdp_fallback:
        cmd.append("--no-cdp-fallback")
    if args.cdp_url:
        cmd.extend(["--cdp-url", args.cdp_url])
    if args.skip_reconcile:
        cmd.append("--skip-reconcile")
    if getattr(args, "skip_ctr_refresh", False):
        cmd.append("--skip-ctr-refresh")
    if args.dry_run:
        cmd.append("--dry-run")
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_ctr_refresh(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "ctr_title_refresher.py"),
        "--min-age-hours",
        str(args.min_age_hours),
        "--max-age-hours",
        str(args.max_age_hours),
        "--cooldown-hours",
        str(args.cooldown_hours),
        "--min-impressions",
        str(args.min_impressions),
        "--target-ctr",
        str(args.target_ctr),
        "--min-avg-view-pct",
        str(args.min_avg_view_pct),
        "--max-rotations",
        str(args.max_rotations),
        "--max-updates",
        str(args.max_updates),
    ]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.no_velocity_fallback:
        cmd.append("--no-velocity-fallback")
    if args.no_auto_revert:
        cmd.append("--no-auto-revert")
    if args.no_cdp_fallback:
        cmd.append("--no-cdp-fallback")
    if args.probe_studio_cdp:
        cmd.append("--probe-studio-cdp")
    if args.cdp_url:
        cmd.extend(["--cdp-url", args.cdp_url])
    if args.dry_run:
        cmd.append("--dry-run")
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_export_deliverables(args: argparse.Namespace) -> int:
    if args.all or not args.channel:
        res = export_all_channels(force_copy=args.copy)
        if args.json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        table = Table(title="Channel Deliverables Hub (`channels/`)")
        table.add_column("Channel ID", style="cyan")
        table.add_column("Status")
        table.add_column("Market")
        table.add_column("Episodes", justify="right")
        table.add_column("Files", justify="right")
        for ch in res["channels"]:
            table.add_row(
                ch["channel_id"],
                ch["status"],
                ch["market"],
                str(ch["episodes_count"]),
                str(ch["exported_files"]),
            )
        console.print(table)
        console.print(
            f"[green]✓ Đã đồng bộ tủ thành phẩm:[/green] {res['channels_count']} kênh, "
            f"{res['total_episodes']} tập, {res['total_files']} file -> {res['index_path']}"
        )
        return 0

    res = export_channel_deliverables(args.channel, force_copy=args.copy)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    console.print(
        f"[green]✓ Đã đồng bộ kênh `{args.channel}`:[/green] {res['episodes_count']} tập, "
        f"{res['exported_files']} file -> {res['hub_dir']}"
    )
    return 0


def cmd_clean_cache(args: argparse.Namespace) -> int:
    cid = "" if args.all else (args.channel or "")
    res = clean_completed_caches(cid, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    mode_lbl = "[DRY-RUN] " if args.dry_run else ""
    console.print(
        f"[green]✓ {mode_lbl}Clean Cache ({res['channel_id']}):[/green] "
        f"cleaned={res['cleaned_count']}, skipped={res['skipped_count']}, "
        f"reclaimed={res['reclaimed_mb']} MB ({res['reclaimed_gb']} GB)"
    )
    return 0


def cmd_companion(args: argparse.Namespace) -> int:
    py = _venv_python()
    run_dir = Path(args.run_dir).resolve()
    plan_p = Path(args.plan).resolve() if args.plan else (run_dir / "script_plan.json")

    if args.write_posts:
        if not plan_p.is_file():
            raise FileNotFoundError(f"Không tìm thấy plan để xuất bài đăng ngắn: {plan_p}")
        _run_cmd([py, str(SRC_DIR / "companion_kit.py"), "write-posts", "--plan", str(plan_p)])

    if args.scaffold_short:
        if not plan_p.is_file():
            raise FileNotFoundError(f"Không tìm thấy plan tập dài để khởi tạo Short: {plan_p}")
        sc_cmd = [py, str(SRC_DIR / "companion_kit.py"), "scaffold-short", "--plan", str(plan_p)]
        if args.force:
            sc_cmd.append("--force")
        _run_cmd(sc_cmd)

    if args.build_tiktok_funnel:
        tt_cmd = [
            py,
            str(SRC_DIR / "companion_kit.py"),
            "build-tiktok-funnel",
            "--channel",
            args.channel,
            "--episode-dir",
            str(run_dir),
        ]
        if plan_p.is_file():
            tt_cmd.extend(["--plan", str(plan_p)])
        if args.tiktok_keyword:
            tt_cmd.extend(["--keyword", args.tiktok_keyword])
        if args.tiktok_cue_sec is not None:
            tt_cmd.extend(["--cue-sec", str(args.tiktok_cue_sec)])
        _run_cmd(tt_cmd)

    aud_cmd = [py, str(SRC_DIR / "companion_kit.py"), "audit", "--channel", args.channel, "--episode-dir", str(run_dir)]
    if args.strict_exit:
        aud_cmd.append("--strict-exit")
    return _run_cmd(aud_cmd, check=args.strict_exit)


def cmd_index_shots(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "shot_indexer.py"),
        "index-sources",
        "--sources-dir",
        args.sources_dir,
        "--quant",
        args.quant,
    ]
    if args.force:
        cmd.append("--force")
    if args.slots:
        cmd.extend(["--slots", *args.slots])
    return _run_cmd(cmd)


def cmd_match_shots(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "shot_indexer.py"),
        "match-plan",
        "--plan",
        args.plan,
        "--sources-dir",
        args.sources_dir,
        "--out",
        args.out,
        "--top-k",
        str(args.top_k),
        "--quant",
        args.quant,
    ]
    if args.max_beats and args.max_beats > 0:
        cmd.extend(["--max-beats", str(args.max_beats)])
    if args.slots:
        cmd.extend(["--slots", *args.slots])
    if args.render_sheets:
        cmd.append("--render-sheets")
    return _run_cmd(cmd)


def cmd_topic_audit(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "youtube_seo_intel.py"), "topic-audit", "--topic", args.topic]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.pillar:
        cmd.extend(["--pillar", args.pillar])
    if args.ref_url:
        cmd.extend(["--ref-url", args.ref_url])
    if args.competitor_channels:
        cmd.extend(["--competitor-channels", *args.competitor_channels])
    cmd.extend(["--top", str(args.top), "--top-channels", str(args.top_channels), "--deep-winners", str(args.deep_winners)])
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.geo:
        cmd.extend(["--geo", args.geo])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.apply_plan:
        cmd.extend(["--apply-plan", args.apply_plan])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_seo_research(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "youtube_seo_intel.py"), "research"]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.topic:
        cmd.extend(["--topic", args.topic])
    if args.competitor_channels:
        cmd.extend(["--competitor-channels", *args.competitor_channels])
    if args.competitor_videos:
        cmd.extend(["--competitor-videos", *args.competitor_videos])
    cmd.extend(["--top", str(args.top), "--deep-winners", str(args.deep_winners)])
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.geo:
        cmd.extend(["--geo", args.geo])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.apply_plan:
        cmd.extend(["--apply-plan", args.apply_plan])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_seo_trends(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "youtube_trends_intel.py")]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.keywords:
        cmd.extend(["--keywords", *args.keywords])
    if args.keywords_file:
        cmd.extend(["--keywords-file", args.keywords_file])
    if args.seed:
        cmd.extend(["--seed", args.seed])
    if args.expand_az:
        cmd.append("--expand-az")
    if args.expand_digits:
        cmd.append("--expand-digits")
    cmd.extend(["--max-keywords", str(args.max_keywords)])
    if args.country:
        cmd.extend(["--country", args.country])
    cmd.extend(["--time-period", args.time_period, "--category", str(args.category), "--property", args.prop])
    if args.anchor:
        cmd.extend(["--anchor", args.anchor])
    if args.with_related:
        cmd.append("--with-related")
    if args.with_volume:
        cmd.append("--with-volume")
    if args.with_hashtags:
        cmd.append("--with-hashtags")
    cmd.extend(["--enrich-top", str(args.enrich_top), "--min-avg", str(args.min_avg), "--sort-by", args.sort_by, "--delay", str(args.delay)])
    if args.direction:
        cmd.extend(["--direction", args.direction])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_breakout(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "research_intel.py"),
        "breakout",
        args.target_channel,
        "--max-videos",
        str(args.max_videos),
        "--window",
        str(args.window),
        "--min-ratio",
        str(args.min_ratio),
        "--format",
        args.fmt,
    ]
    if args.no_enrich:
        cmd.append("--no-enrich")
    if args.extract_hooks:
        cmd.append("--extract-hooks")
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_hooks(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "research_intel.py"),
        "hooks",
        *args.targets,
        "--max-videos",
        str(args.max_videos),
        "--top",
        str(args.top),
        "--min-outlier",
        str(args.min_outlier),
        "--hook-sec",
        str(args.hook_sec),
    ]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.frames:
        cmd.append("--frames")
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_thumbs(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "research_intel.py"), "thumbs", *args.links, "--max", str(args.max_items)]
    if args.no_grid:
        cmd.append("--no-grid")
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_reels(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "research_intel.py"), "reels", *args.links, "--fps", str(args.fps)]
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_comments(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "research_intel.py"),
        "comments",
        *args.targets,
        "--top-videos",
        str(args.top_videos),
        "--min-views",
        str(args.min_views),
        "--min-duration",
        str(args.min_duration),
        "--max-comments",
        str(args.max_comments),
        "--hook-sec",
        str(args.hook_sec),
    ]
    if args.topic:
        cmd.extend(["--topic", args.topic])
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.no_hooks:
        cmd.append("--no-hooks")
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.geo:
        cmd.extend(["--geo", args.geo])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_research_web(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "research_intel.py"),
        "web-read",
        *args.urls,
        "--max-chars",
        str(args.max_chars),
        "--timeout",
        str(args.timeout),
    ]
    if args.raw:
        cmd.append("--raw")
    if args.wait_for:
        cmd.extend(["--wait-for", args.wait_for])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_market_intel(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [
        py,
        str(SRC_DIR / "market_intel_dossier.py"),
        "--top-videos",
        str(args.top_videos),
        "--max-comments",
        str(args.max_comments),
        "--hook-sec",
        str(args.hook_sec),
        "--max-breakout-channels",
        str(args.max_breakout_channels),
    ]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.topic:
        cmd.extend(["--topic", args.topic])
    if args.pillar:
        cmd.extend(["--pillar", args.pillar])
    if args.competitors:
        cmd.append("--competitors")
        cmd.extend(args.competitors)
    if args.with_breakout:
        cmd.append("--with-breakout")
    if args.with_trends:
        cmd.append("--with-trends")
    if args.lang:
        cmd.extend(["--lang", args.lang])
    if args.geo:
        cmd.extend(["--geo", args.geo])
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.json:
        cmd.append("--json")
    return _run_cmd(cmd)


def cmd_growth_review(args: argparse.Namespace) -> int:
    import growth_review

    res = growth_review.run(channel=args.channel)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def cmd_autorun(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "episode_autorun.py"), args.autorun_action]
    if args.autorun_action == "plan":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        cmd.extend(["--limit", str(args.limit), "--target-runway", str(args.target_runway)])
        if args.json:
            cmd.append("--json")
    elif args.autorun_action == "record":
        cmd.extend(["--key", args.key, "--stage", args.stage, "--result", args.result])
        if args.note:
            cmd.extend(["--note", args.note])
    elif args.autorun_action == "reset":
        cmd.extend(["--key", args.key])
    return _run_cmd(cmd)


def cmd_story_adapt(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "story_package_adapter.py"), "--package", args.package, "--channel", args.channel]
    if args.out_dir:
        cmd.extend(["--out-dir", args.out_dir])
    if args.strict_exit:
        cmd.append("--strict-exit")
    return _run_cmd(cmd)


def cmd_tts_reading_audit(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "ja_reading_audit.py"), "--plan", args.plan]
    if args.channel:
        cmd.extend(["--channel", args.channel])
    if args.speaker:
        cmd.extend(["--speaker", args.speaker])
    if args.strict_exit:
        cmd.append("--strict-exit")
    return _run_cmd(cmd)


def cmd_publish_hub(args: argparse.Namespace) -> int:
    py = _venv_python()
    action = args.hub_action
    cmd = [py, str(SRC_DIR / "youtube_publisher.py"), action]
    if action == "serve":
        cmd.extend(["--host", args.host, "--port", str(args.port)])
        if args.open_browser:
            cmd.append("--open-browser")
    elif action == "channels":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        if args.json:
            cmd.append("--json")
    elif action == "bind-channel":
        if not args.channel:
            raise ValueError("Lệnh 'publish-hub bind-channel' yêu cầu truyền --channel <channel_id>")
        cmd.extend(["--channel", args.channel])
        if args.yt_channel_id is not None:
            cmd.extend(["--yt-channel-id", args.yt_channel_id])
        if args.handle is not None:
            cmd.extend(["--handle", args.handle])
        if args.yt_title is not None:
            cmd.extend(["--yt-title", args.yt_title])
        if args.chrome_profile is not None:
            cmd.extend(["--chrome-profile", args.chrome_profile])
        if args.operational_status:
            cmd.extend(["--operational-status", args.operational_status])
        if args.notes is not None:
            cmd.extend(["--notes", args.notes])
        if args.json:
            cmd.append("--json")
    elif action == "audit":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        if args.json:
            cmd.append("--json")
    elif action == "list":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        if args.only_mp4:
            cmd.append("--only-mp4")
        if args.json:
            cmd.append("--json")
    elif action == "oauth-status":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        if args.json:
            cmd.append("--json")
    elif action == "oauth-login":
        if not args.channel:
            raise ValueError("Lệnh 'publish-hub oauth-login' yêu cầu truyền --channel <channel_id>")
        cmd.extend(["--channel", args.channel, "--port", str(args.port)])
        if args.client_secrets:
            cmd.extend(["--client-secrets", args.client_secrets])
    elif action == "export-bundle":
        if not args.plan:
            raise ValueError("Lệnh 'publish-hub export-bundle' yêu cầu truyền --plan <script_plan.json>")
        cmd.extend(["--plan", args.plan])
        if args.out:
            cmd.extend(["--out", args.out])
        if args.json:
            cmd.append("--json")
    elif action == "upload":
        if not args.plan:
            raise ValueError("Lệnh 'publish-hub upload' yêu cầu truyền --plan <script_plan.json>")
        cmd.extend([
            "--plan",
            args.plan,
            "--privacy",
            args.privacy,
            "--title-index",
            str(args.title_index),
        ])
        if args.publish_at:
            cmd.extend(["--publish-at", args.publish_at])
        if args.thumb_name:
            cmd.extend(["--thumb-name", args.thumb_name])
        if args.category_id:
            cmd.extend(["--category-id", args.category_id])
        if args.synthetic_media:
            cmd.append("--synthetic-media")
        if args.no_thumbnail:
            cmd.append("--no-thumbnail")
        if args.no_captions:
            cmd.append("--no-captions")
        if args.force:
            cmd.append("--force")
        if args.allow_reupload:
            cmd.append("--allow-reupload")
        if args.json:
            cmd.append("--json")
    elif action == "batch-upload":
        if not args.channel:
            raise ValueError("`publish-hub batch-upload` requires `--channel <channel_id>`.")
        cmd.extend(["--channel", args.channel, "--max-videos", str(args.max_videos)])
        if args.json:
            cmd.append("--json")
    elif action == "comments":
        if args.channel:
            cmd.extend(["--channel", args.channel])
        if args.video_url:
            cmd.extend(["--video-url", args.video_url])
        if args.sync:
            cmd.append("--sync")
        cmd.extend(["--max-comments", str(args.max_comments)])
        if args.json:
            cmd.append("--json")
    elif action == "retry-thumbnails":
        if not args.channel:
            raise ValueError("`publish-hub retry-thumbnails` requires `--channel <channel_id>`.")
        cmd.extend(["--channel", args.channel])
        if args.json:
            cmd.append("--json")
    return _run_cmd(cmd)


def cmd_plan_delta(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "plan_delta.py"), args.delta_action, "--plan", str(args.plan)]
    if args.delta_action == "apply":
        cmd.extend(["--patch", str(args.patch)])
        if args.out:
            cmd.extend(["--out", str(args.out)])
        if args.dry_run:
            cmd.append("--dry-run")
    return _run_cmd(cmd)


def cmd_export_otio(args: argparse.Namespace) -> int:
    py = _venv_python()
    cmd = [py, str(SRC_DIR / "timeline_ir.py"), "export-otio", "--plan", str(args.plan), "--fps", str(args.fps)]
    if args.out:
        cmd.extend(["--out", str(args.out)])
    return _run_cmd(cmd)


def cmd_garden(args: argparse.Namespace) -> int:
    from codebase_gardener import render_console_report, run_gardener, write_gardener_reports

    report = run_gardener(
        root_dir=ROOT_DIR,
        channel_id=args.channel,
        run_tests=bool(args.run_tests),
        apply_safe=bool(args.apply_safe),
        include_unpublished_cache=bool(args.include_unpublished_cache),
        update_ledger=not bool(args.no_ledger),
    )
    md_out = Path(args.out) if args.out else (ROOT_DIR / "data" / "gardener_report_latest.md")
    json_out = md_out.with_suffix(".json")
    write_gardener_reports(report, md_out, json_out)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        render_console_report(report, md_path=md_out)
    if args.strict_exit and not report["passed"]:
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Unified Multi-Channel Studio Orchestrator (Shared Core + Per-Channel Config)")
    sub = p.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate-configs", help="Audit all 8 channel JSONs, channel_dna parity, and active skills")
    p_val.add_argument("--strict-exit", action="store_true")
    p_val.add_argument("--json", action="store_true")

    p_desc = sub.add_parser("describe", help="Show Shared Core vs Channel-Specific config & 7-stage commands")
    p_desc.add_argument("--channel", required=True)
    p_desc.add_argument("--json", action="store_true")

    p_stat = sub.add_parser("status", help="Stage 0: Channel DNA, pillar quota, narrative rotation")
    p_stat.add_argument("--channel", required=True)
    p_stat.add_argument("--json", action="store_true")

    p_inv = sub.add_parser("inventory", help="Show channel video inventory (published/pending/ideas) & pillar balance")
    p_inv.add_argument("--channel", default="")
    p_inv.add_argument("--all-channels", action="store_true")
    p_inv.add_argument("--json", action="store_true")

    p_ct = sub.add_parser("check-topic", help="Check topic/ref-url against existing channel topics, duplicates, and DNA")
    p_ct.add_argument("--channel", required=True)
    p_ct.add_argument("--topic", required=True)
    p_ct.add_argument("--pillar", default="")
    p_ct.add_argument("--thesis", default="")
    p_ct.add_argument("--ref-url", default="")
    p_ct.add_argument("--strict-exit", action="store_true")

    p_mp = sub.add_parser("mark-published", help="Mark a rendered run as published in channel DB")
    p_mp.add_argument("--channel", required=True)
    p_mp.add_argument("--run-slug", required=True)
    p_mp.add_argument("--url", required=True)
    p_mp.add_argument("--published-at", default="")

    p_disc = sub.add_parser("discover", help="Stage 1: Route to channel discovery mode")
    p_disc.add_argument("--channel", required=True)
    p_disc.add_argument("--topic", default="")
    p_disc.add_argument("--vu-thesis", default="")
    p_disc.add_argument("--pillar", default="")
    p_disc.add_argument("--queries", nargs="*", default=[])
    p_disc.add_argument("--corridors", nargs="*", default=[])
    p_disc.add_argument("--window", default="month", choices=["week", "month"])
    p_disc.add_argument("--per-query-limit", type=int, default=8)
    p_disc.add_argument("--max-channel-probes", type=int, default=4)
    p_disc.add_argument("--out", default="")

    p_gd = sub.add_parser("gate-draft", help="Stage 2: Packaging & draft gate before hunting")
    p_gd.add_argument("--channel", required=True)
    p_gd.add_argument("--run-dir", required=True)
    p_gd.add_argument("--plan", default="")
    p_gd.add_argument(
        "--autopilot",
        action="store_true",
        help="Auto-unlock Stage 2 via AI Gate (requires script_review_report PASSED + audit-draft PASSED)",
    )

    p_hunt = sub.add_parser("hunt", help="Stage 3: Decompose -> hunt-shots -> hunt-scenes -> audit-sources")
    p_hunt.add_argument("--channel", required=True)
    p_hunt.add_argument("--plan", required=True)
    p_hunt.add_argument("--out-dir", required=True)
    p_hunt.add_argument("--max-beat-sec", type=float, default=5.5)
    p_hunt.add_argument("--per-shot", type=int, default=3)
    p_hunt.add_argument("--orientation", choices=["auto", "portrait", "landscape"], default="auto")
    p_hunt.add_argument("--cc-only", action="store_true")
    p_hunt.add_argument("--strict-license", action="store_true")
    p_hunt.add_argument("--collect-open-video", action="store_true",
                        help="Download approved direct videos for review. Exit 2 for missing shots.")
    p_hunt.add_argument(
        "--no-youtube",
        action="store_true",
        help="Skip yt-dlp YouTube scraping and hunt exclusively via Direct-HTTP open/stock video APIs",
    )

    p_gp = sub.add_parser("gate-plan", help="Stage 4: Pre-render 4-gate check + blind verify sheet")
    p_gp.add_argument("--channel", required=True)
    p_gp.add_argument("--plan", required=True)
    p_gp.add_argument("--out-verify-dir", default="")
    p_gp.add_argument("--require-blind-qa", action="store_true", help="Require verify_sheets/blind_qa_verdict.json covering 100%% of shots")
    p_gp.add_argument("--incremental", action="store_true", help="Skip already-passed shots cached in blind_qa_cache.json (auto-enabled when cache exists)")
    p_gp.add_argument("--full-qa", action="store_true", help="Force full re-render of all shots even when blind_qa_cache.json exists")

    p_bld = sub.add_parser("build", help="Stage 5: Render MP4 + Thumbnail (+ optional AB pack & CapCut) + QA")
    p_bld.add_argument("--channel", required=True)
    p_bld.add_argument("--plan", required=True)
    p_bld.add_argument("--ab-pack", action="store_true")
    p_bld.add_argument("--skip-capcut", action="store_true")
    p_bld.add_argument("--only-metadata", action="store_true")

    p_pub = sub.add_parser("publish-sync", help="Stage 6: register-run + verify-package + sync_studio_status")
    p_pub.add_argument("--channel", required=True)
    p_pub.add_argument("--run-dir", required=True)
    p_pub.add_argument("--idea-id", type=int, default=0)
    p_pub.add_argument("--pillar", default="")

    p_apub = sub.add_parser(
        "auto-publish",
        help="Stage 7 (Autopilot): Upload MP4+Thumb+SRT via YouTube API or Playwright CDP fallback",
    )
    p_apub.add_argument("--channel", default="", help="Optional channel_id (read from plan if omitted)")
    p_apub.add_argument("--plan", required=True, help="Path to script_plan.json")
    p_apub.add_argument("--privacy", choices=["private", "scheduled", "unlisted"], default="private")
    p_apub.add_argument("--min-buffer-hours", type=int, default=36)
    p_apub.add_argument("--min-gap-hours", type=int, default=24)
    p_apub.add_argument("--fallback-cdp", action="store_true")
    p_apub.add_argument("--cdp-url", default="")
    p_apub.add_argument("--dry-run", action="store_true")
    p_apub.add_argument("--json", action="store_true")

    p_auto = sub.add_parser(
        "autopilot",
        help="End-to-End Closed-Loop 2-Tier Autopilot (reconcile-live -> API/CDP upload + comment sync/reply -> 48-72h CTR title refresh -> decide-production)",
    )
    p_auto.add_argument("--channel", default="")
    p_auto.add_argument("--target-runway", type=int, default=3)
    p_auto.add_argument("--max-uploads-per-day", type=int, default=3)
    p_auto.add_argument("--min-long-runway", type=int, default=1)
    p_auto.add_argument("--no-auto-reply", action="store_true")
    p_auto.add_argument("--max-replies", type=int, default=8)
    p_auto.add_argument("--no-cdp-fallback", action="store_true")
    p_auto.add_argument("--cdp-url", default="")
    p_auto.add_argument("--skip-reconcile", action="store_true")
    p_auto.add_argument("--skip-ctr-refresh", action="store_true")
    p_auto.add_argument("--dry-run", action="store_true")
    p_auto.add_argument("--json", action="store_true")

    p_ctr = sub.add_parser(
        "ctr-refresh",
        help="Post-Publish 48-72h CTR & Packaging A/B Title Refresher (YouTube Data API + Playwright CDP)",
    )
    p_ctr.add_argument("--channel", default="", help="Optional channel_id filter")
    p_ctr.add_argument("--min-age-hours", type=float, default=48.0)
    p_ctr.add_argument("--max-age-hours", type=float, default=336.0)
    p_ctr.add_argument("--cooldown-hours", type=float, default=72.0)
    p_ctr.add_argument("--min-impressions", type=int, default=250)
    p_ctr.add_argument("--target-ctr", type=float, default=3.8)
    p_ctr.add_argument("--min-avg-view-pct", type=float, default=28.0)
    p_ctr.add_argument("--max-rotations", type=int, default=2)
    p_ctr.add_argument("--max-updates", type=int, default=4)
    p_ctr.add_argument("--no-velocity-fallback", action="store_true")
    p_ctr.add_argument("--no-auto-revert", action="store_true")
    p_ctr.add_argument("--no-cdp-fallback", action="store_true")
    p_ctr.add_argument("--probe-studio-cdp", action="store_true")
    p_ctr.add_argument("--cdp-url", default="")
    p_ctr.add_argument("--dry-run", action="store_true")
    p_ctr.add_argument("--json", action="store_true")

    p_cmp = sub.add_parser("companion", help="Audit, write social_posts.md, or scaffold Companion Short 9:16 for an episode")
    p_cmp.add_argument("--channel", required=True)
    p_cmp.add_argument("--run-dir", required=True)
    p_cmp.add_argument("--plan", default="")
    p_cmp.add_argument("--write-posts", action="store_true")
    p_cmp.add_argument("--scaffold-short", action="store_true")
    p_cmp.add_argument("--build-tiktok-funnel", action="store_true")
    p_cmp.add_argument("--tiktok-keyword", default="")
    p_cmp.add_argument("--tiktok-cue-sec", type=float, default=None)
    p_cmp.add_argument("--force", action="store_true")
    p_cmp.add_argument("--strict-exit", action="store_true")

    p_idx = sub.add_parser("index-shots", help="Index episode source videos into atomic shots with SigLIP 2 ONNX")
    p_idx.add_argument("--sources-dir", required=True)
    p_idx.add_argument("--slots", nargs="*", default=None)
    p_idx.add_argument("--force", action="store_true")
    p_idx.add_argument("--quant", default="int8", choices=["int8", "fp32"])

    p_mat = sub.add_parser("match-shots", help="Match script beats against indexed episode sources using SigLIP 2 ONNX")
    p_mat.add_argument("--plan", required=True)
    p_mat.add_argument("--sources-dir", required=True)
    p_mat.add_argument("--out", required=True)
    p_mat.add_argument("--top-k", type=int, default=5)
    p_mat.add_argument("--max-beats", type=int, default=0)
    p_mat.add_argument("--slots", nargs="*", default=None)
    p_mat.add_argument("--quant", default="int8", choices=["int8", "fp32"])
    p_mat.add_argument("--render-sheets", action="store_true")

    p_ta = sub.add_parser("topic-audit", help="Topic-First market taste check, Channel Gate & competitor channel SEO audit")
    p_ta.add_argument("--topic", required=True, help="Target topic/keyword to audit BEFORE drafting content")
    p_ta.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
    p_ta.add_argument("--pillar", default="", help="Optional pillar inside channel config")
    p_ta.add_argument("--ref-url", default="", help="Optional reference source video URL for dedup check")
    p_ta.add_argument("--competitor-channels", nargs="*", default=[], help="Optional extra competitor channel URL(s)")
    p_ta.add_argument("--top", type=int, default=8)
    p_ta.add_argument("--top-channels", type=int, default=4)
    p_ta.add_argument("--deep-winners", type=int, default=3)
    p_ta.add_argument("--lang", default="")
    p_ta.add_argument("--geo", default="")
    p_ta.add_argument("--out-dir", default="")
    p_ta.add_argument("--apply-plan", default="")
    p_ta.add_argument("--json", action="store_true")

    p_seo = sub.add_parser("seo-research", help="YouTube SEO keyword discovery, competitor title teardown & safe tag extraction")
    p_seo.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
    p_seo.add_argument("--topic", default="", help="Target topic/keyword")
    p_seo.add_argument("--competitor-channels", nargs="*", default=[], help="Competitor channel URL(s)")
    p_seo.add_argument("--competitor-videos", nargs="*", default=[], help="Competitor video URL(s)/ID(s)")
    p_seo.add_argument("--top", type=int, default=8)
    p_seo.add_argument("--deep-winners", type=int, default=5)
    p_seo.add_argument("--lang", default="")
    p_seo.add_argument("--geo", default="")
    p_seo.add_argument("--out-dir", default="")
    p_seo.add_argument("--apply-plan", default="")
    p_seo.add_argument("--json", action="store_true")

    p_tr = sub.add_parser("seo-trends", help="Bulk YouTube/Google Trends scanner (country, time period, category, volume & hashtags)")
    p_tr.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
    p_tr.add_argument("--keywords", nargs="*", default=[], help="List of keywords to scan")
    p_tr.add_argument("--keywords-file", default="", help="Path to .txt or .csv keyword list")
    p_tr.add_argument("--seed", default="", help="Seed keyword to auto-expand via YouTube Autocomplete")
    p_tr.add_argument("--expand-az", action="store_true")
    p_tr.add_argument("--expand-digits", action="store_true")
    p_tr.add_argument("--max-keywords", type=int, default=40)
    p_tr.add_argument("--country", "--geo", dest="country", default="")
    p_tr.add_argument("--time-period", default="12m")
    p_tr.add_argument("--category", default="0")
    p_tr.add_argument("--property", dest="prop", default="youtube")
    p_tr.add_argument("--anchor", default="")
    p_tr.add_argument("--with-related", action="store_true")
    p_tr.add_argument("--with-volume", action="store_true")
    p_tr.add_argument("--with-hashtags", action="store_true")
    p_tr.add_argument("--enrich-top", type=int, default=5)
    p_tr.add_argument("--min-avg", type=float, default=0.0)
    p_tr.add_argument("--direction", default="")
    p_tr.add_argument("--sort-by", default="trend_score", choices=["trend_score", "momentum", "avg", "latest", "relative_volume"])
    p_tr.add_argument("--delay", type=float, default=1.2)
    p_tr.add_argument("--out-dir", default="")
    p_tr.add_argument("--json", action="store_true")

    p_rb = sub.add_parser("research-breakout", help="Zero-API-key channel breakout detector (rolling median >=3x + trajectory chart)")
    p_rb.add_argument("target_channel", help="Competitor YouTube @handle, channel URL, or UC... ID")
    p_rb.add_argument("--max-videos", type=int, default=80)
    p_rb.add_argument("--window", type=int, default=7)
    p_rb.add_argument("--min-ratio", type=float, default=3.0)
    p_rb.add_argument("--format", dest="fmt", choices=["all", "long", "shorts"], default="all")
    p_rb.add_argument("--no-enrich", action="store_true")
    p_rb.add_argument("--extract-hooks", action="store_true")
    p_rb.add_argument("--lang", default="")
    p_rb.add_argument("--out-dir", default="")
    p_rb.add_argument("--json", action="store_true")

    p_rh = sub.add_parser("research-hooks", help="Zero-API-key opening hook corpus harvester (first 20s + optional 0-4s frames)")
    p_rh.add_argument("targets", nargs="+", help="Channel handle/URL and/or specific video URLs")
    p_rh.add_argument("--channel", default="", help="Optional studio channel_id for target language & rubric")
    p_rh.add_argument("--max-videos", type=int, default=40)
    p_rh.add_argument("--top", type=int, default=10)
    p_rh.add_argument("--min-outlier", type=float, default=2.0)
    p_rh.add_argument("--hook-sec", type=float, default=20.0)
    p_rh.add_argument("--frames", action="store_true")
    p_rh.add_argument("--lang", default="")
    p_rh.add_argument("--out-dir", default="")
    p_rh.add_argument("--json", action="store_true")

    p_rt = sub.add_parser("research-thumbs", help="Zero-API-key batch thumbnail harvester + packaging comparison grid")
    p_rt.add_argument("links", nargs="+", help="Video URLs/IDs, playlist URL, or channel URL/@handle")
    p_rt.add_argument("--max", dest="max_items", type=int, default=30)
    p_rt.add_argument("--no-grid", action="store_true")
    p_rt.add_argument("--out-dir", default="")
    p_rt.add_argument("--json", action="store_true")

    p_rr = sub.add_parser("research-reels", help="Batch-harvest Instagram Reels / TikTok / YouTube Shorts for study")
    p_rr.add_argument("links", nargs="+", help="One or more Reel / TikTok / Shorts URLs")
    p_rr.add_argument("--fps", type=float, default=1.0)
    p_rr.add_argument("--out-dir", default="")
    p_rr.add_argument("--json", action="store_true")

    p_rc = sub.add_parser("research-comments", help="Zero-API-key Audience Psychology & Comment Pulse (Autocomplete + 20s Hooks + Top Comments)")
    p_rc.add_argument("targets", nargs="*", default=[], help="Search keywords and/or YouTube video URLs/IDs")
    p_rc.add_argument("--topic", default="", help="Topic keyword to search on YouTube & Autocomplete")
    p_rc.add_argument("--channel", default="", help="Optional studio channel_id for target market language/geo")
    p_rc.add_argument("--top-videos", type=int, default=4)
    p_rc.add_argument("--min-views", type=int, default=5000)
    p_rc.add_argument("--min-duration", type=int, default=120)
    p_rc.add_argument("--max-comments", type=int, default=12)
    p_rc.add_argument("--no-hooks", action="store_true")
    p_rc.add_argument("--hook-sec", type=float, default=20.0)
    p_rc.add_argument("--lang", default="")
    p_rc.add_argument("--geo", default="")
    p_rc.add_argument("--out-dir", default="")
    p_rc.add_argument("--json", action="store_true")

    p_rw = sub.add_parser(
        "research-web",
        help="Read primary-source web articles/reports via local Crawl4AI -> clean Markdown & JSON",
    )
    p_rw.add_argument("urls", nargs="+", help="One or more http(s):// URLs to read")
    p_rw.add_argument("--raw", action="store_true", help="Keep raw Markdown instead of pruned fit_markdown")
    p_rw.add_argument("--max-chars", type=int, default=25000)
    p_rw.add_argument("--timeout", type=int, default=35)
    p_rw.add_argument("--wait-for", default="")
    p_rw.add_argument("--out-dir", default="")
    p_rw.add_argument("--json", action="store_true")

    p_mi = sub.add_parser(
        "market-intel",
        help="Unified Market, Competitor & Audience Comment Intelligence Dossier (0 API key)",
    )
    p_mi.add_argument("--channel", default="", help="Channel ID in config/channels/<id>.json")
    p_mi.add_argument("--topic", default="", help="Topic/keyword to research (auto-picks from channel scan_seeds if omitted)")
    p_mi.add_argument("--pillar", default="", help="Optional content pillar hint")
    p_mi.add_argument("--competitors", nargs="*", default=[], help="Optional competitor @handles or channel URLs")
    p_mi.add_argument("--top-videos", type=int, default=5)
    p_mi.add_argument("--max-comments", type=int, default=12)
    p_mi.add_argument("--hook-sec", type=float, default=20.0)
    p_mi.add_argument("--with-breakout", action="store_true", help="Also run rolling-median breakout detector on top competitor(s)")
    p_mi.add_argument("--max-breakout-channels", type=int, default=1)
    p_mi.add_argument("--with-trends", action="store_true", help="Also run Google/YouTube Trends scan")
    p_mi.add_argument("--lang", default="")
    p_mi.add_argument("--geo", default="")
    p_mi.add_argument("--out-dir", default="")
    p_mi.add_argument("--json", action="store_true")

    p_gr = sub.add_parser("growth-review", help="Read public releases, record 48h/7d metrics and refresh briefs")
    p_gr.add_argument("--channel", default="")

    p_ar = sub.add_parser("autorun", help="Production autorun planner: next actions across active channels (src/episode_autorun.py)")
    p_ar.add_argument("autorun_action", choices=["plan", "record", "reset"])
    p_ar.add_argument("--channel", default="")
    p_ar.add_argument("--limit", type=int, default=3)
    p_ar.add_argument("--target-runway", type=int, default=2)
    p_ar.add_argument("--key", default="")
    p_ar.add_argument("--stage", default="")
    p_ar.add_argument("--result", default="")
    p_ar.add_argument("--note", default="")
    p_ar.add_argument("--json", action="store_true")

    p_sa = sub.add_parser("story-adapt", help="Fiction channels: story_package.json (Gemini) -> script_plan.json + image_jobs.json")
    p_sa.add_argument("--package", required=True)
    p_sa.add_argument("--channel", default="otonano_tomoshibi_jp")
    p_sa.add_argument("--out-dir", default="")
    p_sa.add_argument("--strict-exit", action="store_true")

    p_tra = sub.add_parser("tts-reading-audit", help="AivisSpeech: sync user dict + report Kanji readings (reading_report.md)")
    p_tra.add_argument("--plan", required=True)
    p_tra.add_argument("--channel", default="")
    p_tra.add_argument("--speaker", default="")
    p_tra.add_argument("--strict-exit", action="store_true")

    p_exp = sub.add_parser("export-deliverables", help="Export publish-ready channel folders into channels/<channel_id>/ (0 MB NTFS hardlinks)")
    p_exp.add_argument("--channel", default="", help="Single channel ID to export (omit or use --all for all channels)")
    p_exp.add_argument("--all", action="store_true", help="Export all configured channels and write channels/INDEX.md")
    p_exp.add_argument("--copy", action="store_true", help="Copy files instead of NTFS hardlinks")
    p_exp.add_argument("--json", action="store_true")

    p_cc = sub.add_parser("clean-cache", help="Safely remove _cache directories of completed episodes with final MP4s")
    p_cc.add_argument("--channel", default="", help="Single channel ID to clean")
    p_cc.add_argument("--all", action="store_true", help="Clean completed caches across all channels")
    p_cc.add_argument("--dry-run", action="store_true", help="Preview reclaimable space without deleting")
    p_cc.add_argument("--json", action="store_true")

    p_ph = sub.add_parser(
        "publish-hub",
        help="YouTube Official API Publisher, Channel/Video Safety Registry & Studio Chrome Extension Bridge",
    )
    p_ph.add_argument(
        "hub_action",
        choices=["serve", "channels", "bind-channel", "audit", "list", "comments", "oauth-status", "oauth-login", "export-bundle", "upload", "batch-upload", "retry-thumbnails"],
        help="Action to execute",
    )
    p_ph.add_argument("--channel", default="", help="Channel ID filter or target")
    p_ph.add_argument("--video-url", default="", help="YouTube video URL/ID for comments sync")
    p_ph.add_argument("--sync", action="store_true", help="Sync comments across all published episodes")
    p_ph.add_argument("--max-comments", type=int, default=40)
    p_ph.add_argument("--max-videos", type=int, default=5)
    p_ph.add_argument("--yt-channel-id", default=None, help="Real YouTube UC... Channel ID (for bind-channel)")
    p_ph.add_argument("--handle", default=None, help="YouTube @handle (for bind-channel)")
    p_ph.add_argument("--yt-title", default=None, help="YouTube channel display title (for bind-channel)")
    p_ph.add_argument("--chrome-profile", default=None, help="Browser/Chrome Profile label (for bind-channel)")
    p_ph.add_argument("--operational-status", choices=["active", "warming_up", "paused", "standby"], default="")
    p_ph.add_argument("--notes", default=None)
    p_ph.add_argument("--plan", default="", help="Path to script_plan.json (for upload / export-bundle)")
    p_ph.add_argument("--out", default="", help="Optional output path for publish_bundle.json")
    p_ph.add_argument("--privacy", choices=["private", "unlisted", "public", "scheduled"], default="private")
    p_ph.add_argument("--publish-at", default="", help="Schedule time (VN time 'YYYY-MM-DDTHH:MM' or RFC3339)")
    p_ph.add_argument("--title-index", type=int, default=0)
    p_ph.add_argument("--thumb-name", default="")
    p_ph.add_argument("--category-id", default="")
    p_ph.add_argument("--synthetic-media", action="store_true")
    p_ph.add_argument("--no-thumbnail", action="store_true")
    p_ph.add_argument("--no-captions", action="store_true")
    p_ph.add_argument("--only-mp4", action="store_true")
    p_ph.add_argument("--force", action="store_true")
    p_ph.add_argument("--allow-reupload", action="store_true")
    p_ph.add_argument("--host", default="127.0.0.1")
    p_ph.add_argument("--port", type=int, default=8787)
    p_ph.add_argument("--open-browser", action="store_true")
    p_ph.add_argument("--client-secrets", default="")
    p_ph.add_argument("--json", action="store_true")

    p_pd = sub.add_parser("plan-delta", help="Token-efficient compact plan summary or surgical scene/shot JSON delta patch")
    p_pd.add_argument("delta_action", choices=["summary", "apply"])
    p_pd.add_argument("--plan", required=True)
    p_pd.add_argument("--patch", default="")
    p_pd.add_argument("--out", default="")
    p_pd.add_argument("--dry-run", action="store_true")

    p_otio = sub.add_parser("export-otio", help="Export script_plan.json to engine-agnostic OpenTimelineIO (.otio) + props JSON")
    p_otio.add_argument("--plan", required=True)
    p_otio.add_argument("--out", default="")
    p_otio.add_argument("--fps", type=int, default=30)

    p_gar = sub.add_parser("garden", help="Samwise Gardener: audit AI slop, Rule Bloat, 3-strike ledger, and safe pipeline cleanup")
    p_gar.add_argument("--channel", default="", help="Optional single channel_id filter for pipeline audit")
    p_gar.add_argument("--run-tests", action="store_true", help="Run fast unittest verification suite as empirical proof")
    p_gar.add_argument("--apply-safe", action="store_true", help="Refresh channels/ hardlinks and remove _cache ONLY for published episodes")
    p_gar.add_argument("--include-unpublished-cache", action="store_true", help="With --apply-safe, also prune completed _cache of unpublished episodes")
    p_gar.add_argument("--no-ledger", action="store_true", help="Skip updating data/gardener_ledger.json")
    p_gar.add_argument("--out", default="", help="Output Markdown report path (default: data/gardener_report_latest.md)")
    p_gar.add_argument("--strict-exit", action="store_true")
    p_gar.add_argument("--json", action="store_true")

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    dispatch = {
        "validate-configs": cmd_validate_configs,
        "describe": cmd_describe,
        "status": cmd_status,
        "inventory": cmd_inventory,
        "check-topic": cmd_check_topic,
        "mark-published": cmd_mark_published,
        "discover": cmd_discover,
        "gate-draft": cmd_gate_draft,
        "hunt": cmd_hunt,
        "gate-plan": cmd_gate_plan,
        "build": cmd_build,
        "publish-sync": cmd_publish_sync,
        "auto-publish": cmd_auto_publish,
        "autopilot": cmd_autopilot,
        "ctr-refresh": cmd_ctr_refresh,
        "export-deliverables": cmd_export_deliverables,
        "clean-cache": cmd_clean_cache,
        "companion": cmd_companion,
        "index-shots": cmd_index_shots,
        "match-shots": cmd_match_shots,
        "topic-audit": cmd_topic_audit,
        "seo-research": cmd_seo_research,
        "seo-trends": cmd_seo_trends,
        "research-breakout": cmd_research_breakout,
        "research-hooks": cmd_research_hooks,
        "research-thumbs": cmd_research_thumbs,
        "research-reels": cmd_research_reels,
        "research-comments": cmd_research_comments,
        "research-web": cmd_research_web,
        "market-intel": cmd_market_intel,
        "growth-review": cmd_growth_review,
        "autorun": cmd_autorun,
        "story-adapt": cmd_story_adapt,
        "tts-reading-audit": cmd_tts_reading_audit,
        "publish-hub": cmd_publish_hub,
        "plan-delta": cmd_plan_delta,
        "export-otio": cmd_export_otio,
        "garden": cmd_garden,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
