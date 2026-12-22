#!/usr/bin/env python3
"""
Episode Autorun Planner (`episode_autorun.py`) — bộ máy trạng thái cho vòng sản xuất tự động.

Đọc artifact trên đĩa của từng tập (`runs/<channel_id>/<episode_slug>/[long|short]/`) để suy ra
giai đoạn hiện tại và việc kế tiếp, rồi xếp hàng việc toàn danh mục cho agent (Claude) thực thi:

    write_script -> script_review -> hunt -> compose_plan -> gate_plan -> build -> fix_qa
    -> companion -> publish_sync -> (await_upload: autopilot/youtube_publisher lo upload)

Không tự chạy render hay upload. Chỉ lập kế hoạch + ghi sổ số lần thử (`data/autorun_state.json`)
để một bước thất bại `>= MAX_ATTEMPTS` lần bị chuyển sang `needs_human` thay vì lặp vô hạn.
Tạm dừng toàn bộ: tạo file `data/AUTORUN_PAUSED`.

CLI:
    episode_autorun.py plan [--channel ID] [--limit N] [--target-runway N] [--json]
    episode_autorun.py record --key CH/SLUG/STREAM --stage STAGE --result ok|fail [--note ...]
    episode_autorun.py reset --key CH/SLUG/STREAM
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
RUNS_DIR = ROOT_DIR / "runs"
DATA_DIR = ROOT_DIR / "data"
CHANNELS_DIR = ROOT_DIR / "config" / "channels"
STATE_PATH = DATA_DIR / "autorun_state.json"
PAUSE_FLAG = DATA_DIR / "AUTORUN_PAUSED"
PRODUCTION_QUEUE_PATH = DATA_DIR / "autopilot_production_queue.json"

if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

MAX_ATTEMPTS = 2
SP = "uv run python src/studio_pipeline.py"

# Thứ tự giai đoạn: càng gần đích càng được ưu tiên hoàn tất trước (finish-before-start).
STAGE_ORDER = [
    "new_episode",
    "write_script",
    "script_review",
    "hunt",
    "compose_plan",
    "gate_plan",
    "build",
    "fix_qa",
    "companion",
    "publish_sync",
    "await_upload",
]

STAGE_SKILLS: dict[str, list[str]] = {
    "new_episode": ["youtube-channel-manager", "youtube-packaging-director", "hook-machine"],
    "write_script": ["youtube-packaging-director", "hook-machine"],
    "script_review": ["script-review-director"],
    "hunt": ["shot-visual-director"],
    "compose_plan": ["shot-visual-director", "broadcast-motion-director"],
    "gate_plan": ["shot-visual-director"],
    "build": ["broadcast-motion-director", "youtube-packaging-director"],
    "fix_qa": ["broadcast-motion-director"],
    "companion": [],
    "publish_sync": [],
}

# Bước cần người chấm độc lập (Agent ngữ cảnh mới), người viết không tự chấm.
INDEPENDENT_REVIEW_STAGES = frozenset({"script_review", "gate_plan"})

_MP4_EXCLUDE_TOKENS = ("preview", "_tmp", "_test", "_silent", "_raw", "debug", "contact_sheet", "clean_visual")


def _now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def _rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT_DIR).as_posix()
    except ValueError:
        return p.as_posix()


def load_channel_configs() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for f in sorted(CHANNELS_DIR.glob("*.json")):
        try:
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return out


def _channel_status(cfg: dict[str, Any]) -> str:
    return str((cfg.get("pipeline_profile") or {}).get("status") or "")


def _autorun_enabled(cfg: dict[str, Any]) -> bool:
    """Kênh có thể tự loại khỏi vòng tự động bằng `pipeline_profile.autorun: false`."""
    return (cfg.get("pipeline_profile") or {}).get("autorun", True) is not False


def _final_mp4s(stream_dir: Path) -> list[Path]:
    out = []
    for p in stream_dir.glob("*.mp4"):
        low = p.name.lower()
        if any(tok in low for tok in _MP4_EXCLUDE_TOKENS):
            continue
        try:
            if p.stat().st_size >= 5 * 1024 * 1024:
                out.append(p)
        except OSError:
            continue
    return out


def _load_productions(cid: str) -> dict[str, dict[str, str]]:
    db = DATA_DIR / f"{cid}.db"
    if not db.is_file():
        return {}
    conn = sqlite3.connect(str(db), timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT run_slug, publish_status, youtube_url FROM productions").fetchall()
    except sqlite3.Error:
        return {}
    finally:
        conn.close()
    return {
        str(r["run_slug"]): {"publish_status": str(r["publish_status"] or ""), "youtube_url": str(r["youtube_url"] or "")}
        for r in rows
    }


def _match_production(ep_slug: str, stream: str, prods: dict[str, dict[str, str]]) -> dict[str, str] | None:
    for cand in (f"{ep_slug}_{stream}", ep_slug):
        if cand in prods:
            return prods[cand]
    for slug, info in prods.items():
        if slug.startswith(f"{ep_slug}_"):
            return info
    return None


def _script_review_passed(stream_dir: Path, ep_root: Path) -> tuple[bool, str]:
    try:
        from compliance_guard import validate_script_review_report

        res = validate_script_review_report(stream_dir, ep_root)
        return bool(res.get("passed")), str(res.get("reason") or "")
    except Exception:  # fallback khi guard không import được
        for cand in (stream_dir / "script_review_report.md", ep_root / "script_review_report.md"):
            if cand.is_file():
                txt = cand.read_text(encoding="utf-8", errors="replace")
                if "Status: PASSED" in txt:
                    return True, ""
                return False, f"{cand.name} chưa có 'Status: PASSED'"
        return False, "Thiếu script_review_report.md"


def _blind_qa_ok(plan_path: Path) -> tuple[bool, list[str]]:
    try:
        from visual_matcher import validate_blind_qa_verdict

        plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
        res = validate_blind_qa_verdict(plan, plan_path, require_file=True)
        viol = list(res.get("violations") or [])
        return (not viol), viol[:3]
    except Exception as exc:
        return False, [f"Không kiểm tra được blind_qa_verdict.json (fail-closed): {exc}"]


def _qa_failed(stream_dir: Path) -> tuple[bool, str]:
    qa = stream_dir / "qa_report.json"
    if not qa.is_file():
        return True, "Thiếu qa_report.json"
    try:
        d = json.loads(qa.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return True, f"qa_report.json hỏng: {exc}"
    if d.get("passed") is False:
        return True, "qa_report.json passed=false"
    return False, ""


def detect_stream_stage(
    cid: str,
    ep_dir: Path,
    stream_dir: Path,
    stream: str,
    prods: dict[str, dict[str, str]],
    cfg: dict[str, Any],
) -> dict[str, Any]:
    """Suy ra giai đoạn + lệnh kế tiếp của 1 luồng (long/short) chỉ từ artifact trên đĩa."""
    draft = stream_dir / "script_draft.json"
    plan = stream_dir / "script_plan.json"
    run_dir = _rel(stream_dir)
    mp4s = _final_mp4s(stream_dir)
    prod = _match_production(ep_dir.name, stream, prods)
    require_sr = bool((cfg.get("compliance_policy") or {}).get("require_script_review_before_render", False))
    reasons: list[str] = []
    cmds: list[str] = []

    if prod and (prod.get("publish_status") == "published" or prod.get("youtube_url")):
        stage = "published"
    elif mp4s and prod is not None:
        stage = "await_upload"
    elif mp4s:
        qa_bad, qa_reason = _qa_failed(stream_dir)
        if qa_bad:
            stage, reasons = "fix_qa", [qa_reason]
            cmds = [f"{SP} plan-delta summary --plan {_rel(plan)}", f"{SP} build --channel {cid} --plan {_rel(plan)}"]
        elif stream == "long" and not (stream_dir / "social_posts.md").is_file() and not (ep_dir / "social_posts.md").is_file():
            stage = "companion"
            policy = str(((cfg.get("pipeline_profile") or {}).get("companion_kit") or {}).get("companion_short_policy") or "")
            c = f"{SP} companion --channel {cid} --run-dir {run_dir} --plan {_rel(plan)} --write-posts"
            if policy == "required" and not (ep_dir / "short").is_dir():
                c += " --scaffold-short"
            cmds = [c]
        else:
            stage = "publish_sync"
            cmds = [f"{SP} publish-sync --channel {cid} --run-dir {run_dir}"]
    elif not draft.is_file() and not plan.is_file():
        stage = "write_script"
        reasons = ["Chưa có script_draft.json"]
    elif require_sr and not _script_review_passed(stream_dir, ep_dir)[0]:
        stage = "script_review"
        reasons = [_script_review_passed(stream_dir, ep_dir)[1]]
        cmds = [f"{SP} gate-draft --channel {cid} --run-dir {run_dir} --autopilot"]
    elif not plan.is_file() and not (stream_dir / "shot_sheet.json").is_file():
        stage = "hunt"
        cmds = [
            f"{SP} gate-draft --channel {cid} --run-dir {run_dir} --autopilot",
            f"{SP} hunt --channel {cid} --plan {_rel(draft)} --out-dir {run_dir}",
        ]
    elif not plan.is_file():
        stage = "compose_plan"
        reasons = ["Đã có shot_sheet/nguồn, chưa có script_plan.json"]
    else:
        ok, viol = _blind_qa_ok(plan)
        if not ok:
            stage, reasons = "gate_plan", viol
            cmds = [
                f"{SP} gate-plan --channel {cid} --plan {_rel(plan)}",
                f"{SP} gate-plan --channel {cid} --plan {_rel(plan)} --require-blind-qa",
            ]
        else:
            stage = "build"
            cmds = [f"{SP} build --channel {cid} --plan {_rel(plan)} --ab-pack"]

    return {
        "key": f"{cid}/{ep_dir.name}/{stream}",
        "channel_id": cid,
        "episode_slug": ep_dir.name,
        "stream": stream,
        "run_dir": run_dir,
        "stage": stage,
        "reasons": [r for r in reasons if r],
        "commands": cmds,
    }


def _stream_dirs(ep_dir: Path) -> list[tuple[str, Path]]:
    subs = [(s, ep_dir / s) for s in ("long", "short") if (ep_dir / s).is_dir()]
    if (ep_dir / "long").is_dir():
        return subs
    # Bố cục cũ: luồng chính nằm ở gốc tập; nhận Short qua tên MP4/khung 9:16 ở gốc.
    root_is_short = any(ep_dir.glob("final_short*.mp4")) or (
        (ep_dir / "clean_visual_9x16.mp4").is_file() and not (ep_dir / "clean_visual_16x9.mp4").is_file()
    )
    return [("short" if root_is_short else "long", ep_dir)] + [s for s in subs if s[0] != "short" or not root_is_short]


def scan_channel(cid: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    ch_runs = RUNS_DIR / cid
    if not ch_runs.is_dir():
        return []
    prods = _load_productions(cid)
    rows = []
    for ep_dir in sorted(p for p in ch_runs.iterdir() if p.is_dir() and not p.name.startswith("_")):
        for stream, sdir in _stream_dirs(ep_dir):
            rows.append(detect_stream_stage(cid, ep_dir, sdir, stream, prods, cfg))
    return rows


def load_state() -> dict[str, Any]:
    if STATE_PATH.is_file():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_state(state: dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".autorun_state_", suffix=".tmp", dir=str(DATA_DIR))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, STATE_PATH)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def record_attempt(key: str, stage: str, result: str, note: str = "") -> dict[str, Any]:
    state = load_state()
    ent = state.get(key) or {}
    if ent.get("stage") != stage:
        ent = {"stage": stage, "attempts": 0, "failures": 0}
    ent["attempts"] = int(ent.get("attempts", 0)) + 1
    if result == "fail":
        ent["failures"] = int(ent.get("failures", 0)) + 1
    else:
        ent["failures"] = 0
    ent["last_result"] = result
    ent["last_note"] = note[:500]
    ent["updated_at"] = _now()
    ent["needs_human"] = ent["failures"] >= MAX_ATTEMPTS
    state[key] = ent
    save_state(state)
    return ent


def _queue_hints() -> dict[str, dict[str, Any]]:
    """Gợi ý trụ cột/độ khẩn từ `decide-production` (autopilot) nếu có."""
    if not PRODUCTION_QUEUE_PATH.is_file():
        return {}
    try:
        q = json.loads(PRODUCTION_QUEUE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    hints: dict[str, dict[str, Any]] = {}
    for d in q.get("decisions") or []:
        cid = str(d.get("channel_id") or "")
        if cid and cid not in hints:
            hints[cid] = d
    return hints


def build_plan(*, channel: str = "", limit: int = 3, target_runway: int = 2) -> dict[str, Any]:
    if PAUSE_FLAG.is_file():
        return {"paused": True, "reason": f"Có file {_rel(PAUSE_FLAG)} — xóa để chạy lại.", "actions": [], "blocked": []}

    cfgs = load_channel_configs()
    state = load_state()
    hints = _queue_hints()
    from growth_review import feedback
    briefs = {}
    actions: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    channels: list[dict[str, Any]] = []

    for cid, cfg in cfgs.items():
        if channel and cid != channel:
            continue
        if _channel_status(cfg) != "active" or not _autorun_enabled(cfg):
            continue
        rows = scan_channel(cid, cfg)
        briefs[cid] = feedback(cid, cfg)
        runway = sum(1 for r in rows if r["stage"] == "await_upload" and r["stream"] == "long")
        wip = [r for r in rows if r["stage"] not in ("published", "await_upload")]
        channels.append({"channel_id": cid, "runway_long": runway, "wip": len(wip)})
        skill = str((cfg.get("pipeline_profile") or {}).get("channel_skill") or "")

        for r in wip:
            ent = state.get(r["key"]) or {}
            if ent.get("stage") == r["stage"] and ent.get("needs_human"):
                blocked.append({**r, "last_note": ent.get("last_note", ""), "failures": ent.get("failures", 0)})
                continue
            r["skills"] = ([skill] if skill else []) + STAGE_SKILLS.get(r["stage"], [])
            r["independent_review"] = r["stage"] in INDEPENDENT_REVIEW_STAGES
            r["runway_long"] = runway
            actions.append(r)

        # Kênh hết việc dở dang và thiếu đường băng -> mở tập mới.
        if not wip and runway < target_runway:
            hint = hints.get(cid) or {}
            pillar = str(briefs[cid].get("pillar") or hint.get("recommended_pillar") or "")
            cmds = [
                f"{SP} inventory --channel {cid} --json",
                f"{SP} status --channel {cid} --json",
                f"{SP} discover --channel {cid}" + (f" --pillar {pillar}" if pillar else ""),
                f'{SP} check-topic --channel {cid} --topic "<chủ đề>" --strict-exit',
                f'{SP} market-intel --channel {cid} --topic "<chủ đề>"' + (f" --pillar {pillar}" if pillar else ""),
            ]
            actions.append(
                {
                    "key": f"{cid}/<new>/long",
                    "channel_id": cid,
                    "episode_slug": "",
                    "stream": "long",
                    "run_dir": f"runs/{cid}/",
                    "stage": "new_episode",
                    "reasons": [f"runway_long={runway} < {target_runway}, không có tập dở dang"]
                    + ([f"autopilot: {hint.get('decision_type')}/{hint.get('urgency')}"] if hint else []),
                    "commands": cmds,
                    "skills": ([skill] if skill else []) + STAGE_SKILLS["new_episode"],
                    "independent_review": False,
                    "runway_long": runway,
                    "pillar_hint": pillar,
                }
            )

    for action in actions:
        cid = action["channel_id"]
        if briefs.get(cid):
            action["growth_review"] = briefs[cid]
    actions.sort(key=lambda a: (
        cfgs[a["channel_id"]].get("growth_review", {}).get("priority", 99),
        a["runway_long"], -STAGE_ORDER.index(a["stage"]), a["key"]))
    return {
        "paused": False,
        "generated_at": _now(),
        "channels": channels,
        "actions": actions[: max(0, limit)] if limit else actions,
        "total_actions": len(actions),
        "blocked": blocked,
    }


def main() -> int:
    p = argparse.ArgumentParser(description="Episode Autorun Planner — state machine cho vòng sản xuất tự động")
    sub = p.add_subparsers(dest="cmd", required=True)
    pp = sub.add_parser("plan")
    pp.add_argument("--channel", default="")
    pp.add_argument("--limit", type=int, default=3, help="0 = tất cả")
    pp.add_argument("--target-runway", type=int, default=2)
    pp.add_argument("--json", action="store_true")
    pr = sub.add_parser("record")
    pr.add_argument("--key", required=True)
    pr.add_argument("--stage", required=True, choices=STAGE_ORDER)
    pr.add_argument("--result", required=True, choices=["ok", "fail"])
    pr.add_argument("--note", default="")
    prs = sub.add_parser("reset")
    prs.add_argument("--key", required=True)
    args = p.parse_args()

    if args.cmd == "plan":
        plan = build_plan(channel=args.channel, limit=args.limit, target_runway=args.target_runway)
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            if plan["paused"]:
                print(f"[PAUSED] {plan['reason']}")
                return 0
            for c in plan["channels"]:
                print(f"- {c['channel_id']}: runway_long={c['runway_long']} wip={c['wip']}")
            print(f"\nViệc kế tiếp ({len(plan['actions'])}/{plan['total_actions']}):")
            for a in plan["actions"]:
                print(f"  [{a['stage']}] {a['key']}  {'; '.join(a['reasons'])}")
                for c in a["commands"]:
                    print(f"      $ {c}")
            for b in plan["blocked"]:
                print(f"  [NEEDS_HUMAN] {b['key']} @ {b['stage']}: {b.get('last_note', '')}")
        return 0
    if args.cmd == "record":
        print(json.dumps(record_attempt(args.key, args.stage, args.result, args.note), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "reset":
        state = load_state()
        state.pop(args.key, None)
        save_state(state)
        print(f"reset {args.key}")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
