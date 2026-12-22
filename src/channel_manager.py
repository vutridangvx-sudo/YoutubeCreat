#!/usr/bin/env python3
"""
Channel Management & Editorial Registry (`channel_manager.py`)
- Maintains SQLite database (`data/channel_registry.db`) tracking:
  1. Approved Editorial Ideas (created BEFORE video hunting)
  2. Used Source Videos (prevents duplicate URL / video_id reuse across runs)
  3. Production History & Script Fingerprints (prevents Repetitious/Inauthentic Content)
  4. Content Pillar Quota Balancing (e.g. 70% viral_discovery / 30% practical_review)
- Manages active Channel DNA profile (`config/channel_dna.json` & `config/presets.json`)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

ROOT_DIR = Path(__file__).resolve().parent.parent
PRESETS_PATH = ROOT_DIR / "config" / "presets.json"
RUNS_DIR = ROOT_DIR / "runs"
DATA_DIR = ROOT_DIR / "data"
CHANNELS_DIR = ROOT_DIR / "config" / "channels"

console = Console()


def get_active_channel_Paths(channel_id: str = "") -> tuple[Path, Path]:
    cid = (channel_id or os.environ.get("SVP_CHANNEL") or "").strip()
    if cid:
        cfg_p = ROOT_DIR / "config" / "channels" / f"{cid}.json"
        db_p = ROOT_DIR / "data" / f"{cid}.db"
        return cfg_p, db_p
    return ROOT_DIR / "config" / "channel_dna.json", ROOT_DIR / "data" / "channel_registry.db"


def load_channel_dna(channel_id: str = "") -> dict[str, Any]:
    cfg_p, _ = get_active_channel_Paths(channel_id)
    if not cfg_p.exists():
        raise FileNotFoundError(f"Missing channel DNA config: {cfg_p}")
    return json.loads(cfg_p.read_text(encoding="utf-8"))


NARRATIVE_ARCHETYPES: dict[str, str] = {
    "forensic_count": "Đếm bằng chứng thực địa (chuẩn PSMH): Mở bằng chi tiết đếm/quan sát được trên tư liệu thật, quy đổi con số vĩ mô ra đơn vị đời thường ('cứ 10... thì 4...') và đối chiếu 1 mốc lịch sử trớ trêu.",
    "mundane_trojan": "Mở từ một vật thể đời thường/nhỏ bé rồi kéo rộng ra hệ thống tỷ đô, kết nối vòng lặp (Seamless Loop) không đặt câu hỏi sáo rỗng.",
    "devils_advocate": "Đặt bài toán thực địa rồi tự bắt bài câu cãi lại của người xem ngay giữa video trước khi lật ra giới hạn vật lý.",
    "false_lead": "Đưa ra cách giải thích hợp lý nhất mà số đông vẫn tin, dùng bằng chứng thực tế bác bỏ rồi mới mở nguyên nhân thật.",
    "reverse_autopsy": "Mở ngay tại khoảnh khắc sự cố/kết cục bất ngờ rồi tua ngược thời gian tìm chi tiết nhỏ đầu tiên gây ra chuỗi domino.",
    "impossible_tradeoff": "Đặt người xem vào ghế kỹ sư trưởng bị kẹt giữa hai giới hạn vật lý đối nghịch và cách lách luật đánh đổi.",
}


def extract_canonical_source_id(url_or_path: str) -> str:
    s = (url_or_path or "").strip()
    if not s:
        return ""
    if s.startswith(("tg:", "yt:", "tt:", "dvids:", "uscsb:", "nasa:", "wiki:", "local_tactical_hud:")):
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


def get_conn(channel_id: str = "") -> sqlite3.Connection:
    _, db_p = get_active_channel_Paths(channel_id)
    db_p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_p), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS ideas (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            pillar TEXT NOT NULL,
            headline TEXT NOT NULL,
            thesis TEXT NOT NULL,
            hook_angle TEXT NOT NULL,
            search_queries_json TEXT NOT NULL,
            forecast_score REAL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'approved'
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS used_sources (
            source_id TEXT PRIMARY KEY,
            original_url TEXT NOT NULL,
            title TEXT DEFAULT '',
            uploader TEXT DEFAULT '',
            used_in_run TEXT NOT NULL,
            used_at TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS productions (
            run_slug TEXT PRIMARY KEY,
            idea_id INTEGER,
            pillar TEXT NOT NULL,
            project_name TEXT NOT NULL,
            hook_banner TEXT DEFAULT '',
            opening_sentence TEXT DEFAULT '',
            narration_text TEXT DEFAULT '',
            source_count INTEGER DEFAULT 1,
            compliance_score REAL DEFAULT 0.0,
            compliance_passed INTEGER DEFAULT 1,
            duration_sec REAL DEFAULT 0.0,
            final_mp4_path TEXT DEFAULT '',
            capcut_draft_path TEXT DEFAULT '',
            publish_status TEXT DEFAULT 'draft_ready',
            narrative_archetype TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
        """
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(productions)").fetchall()}
    for col_name, col_def in (
        ("narrative_archetype", "TEXT DEFAULT ''"),
        ("title", "TEXT DEFAULT ''"),
        ("youtube_url", "TEXT DEFAULT ''"),
        ("published_at", "TEXT DEFAULT ''"),
        ("reference_source_url", "TEXT DEFAULT ''"),
    ):
        if col_name not in cols:
            conn.execute(f"ALTER TABLE productions ADD COLUMN {col_name} {col_def}")
    conn.commit()
    return conn


def extract_plan_narration(plan: dict[str, Any]) -> str:
    raw = (plan.get("narration_text") or "").strip()
    if raw:
        return raw
    scenes = plan.get("scenes") or []
    return "\n\n".join((sc.get("narration") or "").strip() for sc in scenes if (sc.get("narration") or "").strip())


def _collect_episode_manifests(run_dir: Path) -> list[dict[str, Any]]:
    from project_isolation import resolve_episode_root

    rd = run_dir.resolve()
    ep_root = resolve_episode_root(rd)
    mf_paths: dict[str, Path] = {}
    for pattern_base, pattern in (
        (rd, "source*/manifest.json"),
        (ep_root, "source*/manifest.json"),
        (ep_root, "sources/source*/manifest.json"),
        (ep_root, "sources/*/manifest.json"),
    ):
        for mf in sorted(pattern_base.glob(pattern)):
            mf_paths[str(mf.resolve())] = mf.resolve()
    manifests: list[dict[str, Any]] = []
    for mf in mf_paths.values():
        try:
            manifests.append(json.loads(mf.read_text(encoding="utf-8")))
        except Exception:
            pass
    return manifests


def backfill_existing_runs(conn: sqlite3.Connection, channel_id: str = "") -> int:
    if not RUNS_DIR.exists():
        return 0
    from project_isolation import STREAM_DIR_RE, resolve_canonical_run_slug

    active_cid = (channel_id or os.environ.get("SVP_CHANNEL") or "").strip()
    added = 0
    sources_added = 0
    candidate_dirs: list[Path] = []
    for sub in sorted(RUNS_DIR.iterdir()):
        if not sub.is_dir():
            continue
        if (sub / "script_plan.json").exists() and (sub / "build_result.json").exists():
            candidate_dirs.append(sub)
        else:
            # Support 2-level (`runs/<channel>/<slug>`) and 3-level dual-stream (`runs/<channel>/<slug>/long|short`)
            for nested in sorted(sub.iterdir()):
                # `_test_*`, `_incoming_*`, `_cache` are scratch dirs, not productions
                if not nested.is_dir() or nested.name.startswith("_"):
                    continue
                if (nested / "script_plan.json").exists() and (nested / "build_result.json").exists():
                    candidate_dirs.append(nested)
                for stream_dir in sorted(nested.iterdir()):
                    if (
                        stream_dir.is_dir()
                        and STREAM_DIR_RE.fullmatch(stream_dir.name)
                        and (stream_dir / "script_plan.json").exists()
                        and (stream_dir / "build_result.json").exists()
                    ):
                        candidate_dirs.append(stream_dir)

    for sub in candidate_dirs:
        plan_file = sub / "script_plan.json"
        build_file = sub / "build_result.json"
        try:
            plan = json.loads(plan_file.read_text(encoding="utf-8"))
        except Exception:
            continue
        plan_cid = (plan.get("channel_id") or "").strip()
        if active_cid and plan_cid != active_cid:
            continue
        if not active_cid and plan_cid and plan_cid != "tech_decode":
            continue

        canonical_slug, episode_slug = resolve_canonical_run_slug(sub)
        now_iso = dt.datetime.fromtimestamp(plan_file.stat().st_mtime).isoformat()

        # Always lock this episode's OWN local manifests in `used_sources` (never foreign projects)
        manifests = _collect_episode_manifests(sub)
        for m in manifests:
            orig_url = m.get("original_url") or ""
            sid = extract_canonical_source_id(orig_url)
            if sid:
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO used_sources
                    (source_id, original_url, title, uploader, used_in_run, used_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        sid,
                        orig_url,
                        m.get("title", ""),
                        m.get("uploader", ""),
                        episode_slug,
                        now_iso,
                    ),
                )
                if cur.rowcount:
                    sources_added += 1

        title_str = str(plan.get("title") or (plan.get("title_options") or [""])[0] or "").strip()
        ref_url = str(plan.get("reference_source_url") or "").strip()

        existing = conn.execute(
            "SELECT title, reference_source_url FROM productions WHERE run_slug = ?",
            (canonical_slug,),
        ).fetchone()
        if existing:
            need_update = (not (existing["title"] or "").strip() and title_str) or (
                not (existing["reference_source_url"] or "").strip() and ref_url
            )
            if need_update:
                conn.execute(
                    """
                    UPDATE productions
                    SET title = CASE WHEN COALESCE(title, '') = '' THEN ? ELSE title END,
                        reference_source_url = CASE WHEN COALESCE(reference_source_url, '') = '' THEN ? ELSE reference_source_url END
                    WHERE run_slug = ?
                    """,
                    (title_str, ref_url, canonical_slug),
                )
                sources_added += 1
            continue

        build = json.loads(build_file.read_text(encoding="utf-8"))
        capcut_file = sub / "capcut_result.json"
        capcut = (
            json.loads(capcut_file.read_text(encoding="utf-8"))
            if capcut_file.exists()
            else {}
        )
        comp_file = sub / "compliance_report.json"
        comp = (
            json.loads(comp_file.read_text(encoding="utf-8"))
            if comp_file.exists()
            else {"safety_score": 85.0, "passed": True}
        )

        narration = extract_plan_narration(plan)
        clean_first = re.sub(r"\[[^\]]*\]", "", narration).strip()
        first_sent = re.split(r"[.!?]+", clean_first)[0].strip() if clean_first else ""
        conn.execute(
            """
            INSERT OR REPLACE INTO productions
            (run_slug, idea_id, pillar, project_name, hook_banner, opening_sentence,
             narration_text, source_count, compliance_score, compliance_passed,
             duration_sec, final_mp4_path, capcut_draft_path, publish_status,
             narrative_archetype, title, youtube_url, published_at, reference_source_url, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?)
            """,
            (
                canonical_slug,
                plan.get("idea_id"),
                plan.get("pillar") or "viral_discovery",
                plan.get("project_name") or canonical_slug,
                plan.get("hook_banner") or "",
                first_sent,
                narration,
                max(1, int(build.get("distinct_sources_count") or len(manifests) or 1)),
                float(comp.get("safety_score") or 85.0),
                1 if comp.get("passed", True) else 0,
                float(build.get("duration_sec") or 0.0),
                build.get("final_mp4_path") or "",
                capcut.get("capcut_draft_path") or "",
                "draft_ready",
                plan.get("narrative_archetype") or "",
                title_str,
                ref_url,
                now_iso,
            ),
        )
        added += 1
    if added or sources_added:
        conn.commit()
    return added


def compute_recommended_pillar(conn: sqlite3.Connection, dna: dict[str, Any]) -> dict[str, Any]:
    pillars_cfg = dna.get("content_pillars") or {
        "viral_discovery": {"target_ratio": 0.7},
        "practical_review": {"target_ratio": 0.3},
    }
    rows = conn.execute(
        """
        SELECT pillar,
               COUNT(*) AS cnt,
               SUM(CASE WHEN COALESCE(publish_status, 'draft_ready') = 'published' THEN 1 ELSE 0 END) AS pub_cnt
        FROM productions
        GROUP BY pillar
        """
    ).fetchall()
    counts = {r["pillar"]: int(r["cnt"]) for r in rows}
    pub_counts = {r["pillar"]: int(r["pub_cnt"] or 0) for r in rows}

    idea_rows = conn.execute(
        "SELECT pillar, COUNT(*) AS cnt FROM ideas WHERE status = 'approved' GROUP BY pillar"
    ).fetchall()
    idea_counts = {r["pillar"]: int(r["cnt"]) for r in idea_rows}

    total = sum(counts.values())
    total_published = sum(pub_counts.values())
    total_pending = max(0, total - total_published)
    total_open_ideas = sum(idea_counts.values())

    deficits: list[tuple[float, str]] = []
    breakdown: dict[str, Any] = {}
    for pname, pmeta in pillars_cfg.items():
        target = float(pmeta.get("target_ratio", 0.5))
        actual_cnt = counts.get(pname, 0)
        pub_cnt = pub_counts.get(pname, 0)
        pend_cnt = max(0, actual_cnt - pub_cnt)
        open_ideas = idea_counts.get(pname, 0)
        actual_ratio = (actual_cnt / total) if total > 0 else 0.0
        deficit = target - actual_ratio
        over_quota = bool(total >= 4 and actual_ratio > target + 0.20)
        deficits.append((deficit, pname))
        breakdown[pname] = {
            "count": actual_cnt,
            "published_count": pub_cnt,
            "rendered_pending_count": pend_cnt,
            "ideas_count": open_ideas,
            "actual_ratio": round(actual_ratio, 3),
            "target_ratio": target,
            "over_quota": over_quota,
            "description": pmeta.get("description", ""),
        }
    deficits.sort(reverse=True)
    recommended = deficits[0][1] if deficits else "viral_discovery"
    from growth_review import feedback
    brief = feedback(dna.get("channel_id", ""), dna)
    if brief.get("pillar") in pillars_cfg:
        recommended = brief["pillar"]
    return {
        **({"growth_review": brief} if brief else {}),
        "total_productions": total,
        "total_published": total_published,
        "total_rendered_pending": total_pending,
        "total_open_ideas": total_open_ideas,
        "recommended_next_pillar": recommended,
        "pillars": breakdown,
    }


def get_status_payload(conn: sqlite3.Connection, channel_id: str = "") -> dict[str, Any]:
    backfill_existing_runs(conn, channel_id)
    dna = load_channel_dna(channel_id)
    pillar_info = compute_recommended_pillar(conn, dna)
    recent_runs = [
        dict(r)
        for r in conn.execute(
            """
            SELECT run_slug, pillar, project_name, hook_banner, opening_sentence, narration_text,
                   source_count, compliance_score, duration_sec, publish_status, narrative_archetype, created_at
            FROM productions
            ORDER BY created_at DESC LIMIT 10
            """
        ).fetchall()
    ]
    last_arch = next((r.get("narrative_archetype") for r in recent_runs if r.get("narrative_archetype")), "")
    arch_keys = list(NARRATIVE_ARCHETYPES.keys())
    if last_arch in arch_keys:
        next_arch = arch_keys[(arch_keys.index(last_arch) + 1) % len(arch_keys)]
    else:
        next_arch = arch_keys[len(recent_runs) % len(arch_keys)]
    used_sources = [
        dict(r)
        for r in conn.execute(
            "SELECT source_id, original_url, title, used_in_run FROM used_sources ORDER BY used_at DESC"
        ).fetchall()
    ]
    open_ideas = [
        dict(r)
        for r in conn.execute(
            "SELECT id, pillar, headline, thesis, hook_angle, forecast_score, status FROM ideas WHERE status = 'approved' ORDER BY id DESC LIMIT 10"
        ).fetchall()
    ]
    return {
        "channel_dna": {
            "channel_name": dna.get("channel_name"),
            "brand_tag": dna.get("brand_tag"),
            "tagline": dna.get("tagline"),
            "active_preset": dna.get("active_preset"),
            "core_theme": dna.get("positioning", {}).get("core_theme"),
            "editorial_role": dna.get("positioning", {}).get("editorial_role"),
            "voice": dna.get("voice_and_style", {}).get("voice"),
            "rate": dna.get("voice_and_style", {}).get("rate"),
        },
        "quota_plan": pillar_info,
        "narrative_rotation": {
            "last_used_archetype": last_arch,
            "recommended_next_archetype": next_arch,
            "recommended_guide": NARRATIVE_ARCHETYPES[next_arch],
            "available_archetypes": NARRATIVE_ARCHETYPES,
        },
        "used_sources_count": len(used_sources),
        "used_source_ids": [u["source_id"] for u in used_sources],
        "recent_opening_hooks": [r["opening_sentence"] for r in recent_runs if r.get("opening_sentence")],
        "recent_productions": recent_runs,
        "pending_approved_ideas": open_ideas,
    }


def cmd_status(as_json: bool = False) -> None:
    conn = get_conn()
    payload = get_status_payload(conn)
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    c = payload["channel_dna"]
    q = payload["quota_plan"]
    console.print(
        Panel(
            f"[bold cyan]{c['channel_name']}[/bold cyan] ({c['brand_tag']})\n"
            f"[italic]{c['tagline']}[/italic]\n"
            f"• Chủ đề cốt lõi: {c['core_theme']}\n"
            f"• Vai trò biên tập: {c['editorial_role']}\n"
            f"• Giọng chuẩn: [yellow]{c['voice']}[/yellow] ({c['rate']}) | "
            f"Tổng video đã dựng: [bold green]{q['total_productions']}[/bold green] | "
            f"Tuyến ưu tiên tiếp theo: [bold magenta]{q['recommended_next_pillar']}[/bold magenta]",
            title="Channel DNA & Studio Status",
        )
    )

    p_table = Table(title="Cân Bằng Tuyến Nội Dung (Pillar Quota)")
    p_table.add_column("Pillar", style="bold")
    p_table.add_column("Đã dựng", justify="right")
    p_table.add_column("Tỷ lệ hiện tại", justify="right")
    p_table.add_column("Tỷ lệ mục tiêu", justify="right", style="cyan")
    for pname, pinfo in q["pillars"].items():
        p_table.add_row(
            pname,
            str(pinfo["count"]),
            f"{pinfo['actual_ratio']*100:.0f}%",
            f"{pinfo['target_ratio']*100:.0f}%",
        )
    console.print(p_table)

    if payload["recent_productions"]:
        r_table = Table(title="Lịch Sử Sản Xuất Gần Nhất")
        r_table.add_column("Run Slug", style="yellow")
        r_table.add_column("Pillar")
        r_table.add_column("Hook Banner", max_width=32)
        r_table.add_column("Sources", justify="right")
        r_table.add_column("Safety", justify="right", style="green")
        r_table.add_column("Status")
        for r in payload["recent_productions"]:
            r_table.add_row(
                r["run_slug"],
                r["pillar"],
                r["hook_banner"],
                str(r["source_count"]),
                f"{r['compliance_score']:.0f}/100",
                r["publish_status"],
            )
        console.print(r_table)


def cmd_set_preset(preset_name: str, custom_name: str = "", custom_tag: str = "", custom_voice: str = "") -> None:
    presets = json.loads(PRESETS_PATH.read_text(encoding="utf-8"))
    if preset_name not in presets:
        raise ValueError(f"Unknown preset '{preset_name}'. Available: {list(presets.keys())}")
    p = presets[preset_name]
    dna = load_channel_dna()
    cfg_p, _ = get_active_channel_Paths()
    dna["active_preset"] = preset_name
    dna["channel_name"] = custom_name or p["channel_name"]
    dna["brand_tag"] = custom_tag or p["brand_tag"]
    dna["tagline"] = p["tagline"]
    dna["positioning"]["core_theme"] = p["core_theme"]
    dna["positioning"]["editorial_role"] = p["editorial_role"]
    dna["voice_and_style"]["voice"] = custom_voice or p["voice"]
    dna["voice_and_style"]["speed"] = p.get("speed", 1.1)
    if "trend_seed_queries" in dna and "global_en" in p:
        dna["trend_seed_queries"]["global_en"] = p["global_en"]
    cfg_p.write_text(json.dumps(dna, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(
        f"[bold green]Switched Channel DNA to preset '{preset_name}' -> "
        f"{dna['channel_name']} ({dna['brand_tag']})[/bold green]"
    )


_TOPIC_STOPWORDS = frozenset(
    {
        # EN
        "the", "why", "how", "what", "and", "for", "with", "from", "that", "this",
        "into", "are", "was", "were", "who", "will", "can", "not", "but", "you",
        "your", "about", "real", "truth", "behind", "secret", "actually", "explained",
        # VI
        "tại", "sao", "của", "vì", "những", "các", "một", "trong", "với", "cho",
        "này", "khi", "là", "về", "từ", "đến", "trên", "như", "thế", "nào",
        "đã", "đang", "sẽ", "bị", "được", "chỉ", "hơn", "còn", "nhưng", "cách",
        "bí", "mật", "sự", "thật", "điều", "gì", "phía", "sau", "người", "bạn",
        "và", "cũng", "đều", "rồi", "không", "toàn", "bộ", "vẫn", "nhiều",
        # DE
        "warum", "wie", "was", "wer", "und", "oder", "aber", "für", "mit", "von",
        "aus", "bei", "nach", "über", "unter", "durch", "gegen", "ohne", "der", "die",
        "das", "den", "dem", "des", "ein", "eine", "einen", "einem", "einer", "ist",
        "sind", "war", "wird", "werden", "hat", "haben", "kann", "nicht", "mehr", "noch",
        "nur", "zum", "zur", "als", "auf", "sich", "wir", "ihr", "sie", "dein", "deine",
        "wirklich", "wahrheit", "hinter", "geheimnis",
        # PL
        "dlaczego", "jak", "kto", "czy", "oraz", "ale", "lub", "dla", "bez", "pod",
        "nad", "przed", "przez", "przy", "jest", "był", "była", "było", "będzie",
        "nie", "tak", "już", "tylko", "więcej", "bardzo", "ten", "tego", "tej", "tym",
        "się", "prawda", "naprawdę", "sekret",
    }
)
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")
_JA_PARTICLES = frozenset("のはがをにでともやかへてだですます")
_GENERIC_TOPIC_BIGRAMS_JA = frozenset(
    {
        "なぜ", "理由", "末路", "構造", "真実", "秘密", "解説", "完全", "徹底",
        "実は", "衝撃", "本当", "地図", "世界", "経済", "日本", "米国", "中国",
        "企業", "組織", "崩壊", "仕組", "挑戦", "記録", "歴史", "現代", "わか",
        "かる", "まで", "から", "こと", "もの", "ため", "どう", "して",
    }
)
_BROAD_MACRO_TOKENS = frozenset(
    {
        "vietnam", "việt", "nam", "japan", "nhật", "bản", "america", "usa", "china",
        "trung", "quốc", "germany", "deutschland", "poland", "polska", "europe",
        "europa", "châu", "world", "global", "economy", "kinh", "market", "thị",
        "trường", "money", "tiền", "bank", "ngân", "hàng", "tech", "công", "nghệ",
        "space", "kosmos", "wszechświat", "universum", "geld", "euro", "zloty",
        "strom", "prąd", "energy", "năng", "lượng", "company", "doanh", "nghiệp",
        "tập", "đoàn", "collapse", "sụp", "phá", "sản", "crisis", "khủng", "hoảng",
        "bubble", "bong", "bóng", "strategy", "chiến", "lược", "history", "lịch",
        "million", "billion", "triệu", "milliard", "miliard", "procent", "prozent",
    }
)
_SLUG_NOISE_TOKENS = frozenset(
    {
        "long", "short", "jp", "ja", "pl", "de", "vi", "en", "ko",
        "houkai", "hokai", "map", "keizai", "mapa", "ekonomii", "kosmos",
        "nauka", "wissen", "doboku", "shikumi", "klartext", "kasse",
        "rozsadny", "portfel", "goc", "nhin", "vu", "otonano", "tomoshibi",
        "video", "draft", "final", "test", "v1", "v2", "v3",
    }
)
_SPECIFIC_CJK_RUN_RE = re.compile(r"[\u30a0-\u30ff\u4e00-\u9fff]{3,}")
_EP_PREFIX_RE = re.compile(r"^(?:ep\d+|e\d+|\d{2,4})$", re.IGNORECASE)

TOPIC_DUPLICATE_BLOCK_THRESHOLD = 0.45
TOPIC_DUPLICATE_WARN_THRESHOLD = 0.30
TOPIC_SIBLING_BLOCK_THRESHOLD = 0.55
TOPIC_SLUG_BLOCK_THRESHOLD = 0.60
TOPIC_ENTITY_COLLISION_MIN_SIM = 0.22
MIN_DISTINCT_ANGLE_JUSTIFICATION_CHARS = 30

_FOREIGN_LOCAL_DOMESTIC_MARKERS = (
    "hòa lạc",
    "đất nền",
    "sổ đỏ",
    "chung cư hà nội",
    "bđs việt nam",
    "novaland",
    "phân lô",
    "quy hoạch quận",
    "đất vùng ven",
    "tp.hcm",
    "bình dương",
    "đồng nai",
    "bán đất",
)
_MILITARY_WEAPON_MARKERS = (
    "tên lửa",
    "vũ khí",
    "chiến đấu cơ",
    "f-35",
    "radar",
    "missile",
    "weapon",
    "osint",
    "tàu sân bay",
    "hypersonic",
    "tiêm kích",
)
_MAP_GEO_TOPIC_MARKERS = (
    "map",
    "地図",
    "지리",
    "지도",
    "bản đồ",
    "địa chính trị",
    "địa kinh tế",
    "eo biển",
    "chokepoint",
    "canal",
    "strait",
    "quốc gia giàu",
    "quốc gia nghèo",
    "gdp",
    "giàu lên",
    "chuỗi cung ứng",
)
_CORP_COLLAPSE_TOPIC_MARKERS = (
    "崩壊",
    "組織",
    "企業",
    "破綻",
    "倒産",
    "망했",
    "파산",
    "붕괴",
    "sụp đổ",
    "phá sản",
    "tập đoàn",
    "ngân hàng",
    "doanh nghiệp",
    "bong bóng",
    "bankrupt",
    "collapse",
    "credit suisse",
    "lehman",
    "nokia",
    "toshiba",
    "evergrande",
    "bubble",
)


def _normalize_slug_key(slug: str) -> str:
    s = (slug or "").strip().lower().replace("\\", "/")
    s = re.sub(r"(?:__|/)(?:long|short)(?:_[a-z0-9_-]+)?$", "", s)
    for suffix in ("_long", "_short"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
            break
    return s.strip("/")


def _is_same_or_excluded_slug(slug: str, exclude_slug: str) -> bool:
    if not slug or not exclude_slug:
        return False
    a = _normalize_slug_key(slug)
    b = _normalize_slug_key(exclude_slug)
    if not a or not b:
        return False
    if a == b:
        return True
    return a.split("/")[-1] == b.split("/")[-1]


def _extract_topic_tokens(text: str) -> set[str]:
    low = (text or "").lower()
    tokens: set[str] = set()
    for w in re.findall(r"[0-9a-zA-ZÀ-ỹĄąĆćĘęŁłŃńÓóŚśŹźŻżÄäÖöÜüß]+", low):
        if len(w) >= 2 and w not in _TOPIC_STOPWORDS and not _EP_PREFIX_RE.match(w):
            tokens.add(w)
    cjk_stream = "".join(ch for ch in _CJK_CHAR_RE.findall(text or "") if ch not in _JA_PARTICLES)
    if len(cjk_stream) >= 2:
        for i in range(len(cjk_stream) - 1):
            bg = cjk_stream[i : i + 2]
            if bg not in _GENERIC_TOPIC_BIGRAMS_JA:
                tokens.add(bg)
    return tokens


def _extract_slug_tokens(slug: str) -> set[str]:
    norm = _normalize_slug_key(slug).split("/")[-1]
    tokens: set[str] = set()
    for w in re.findall(r"[0-9a-zA-Z]+", norm):
        if len(w) >= 3 and w not in _SLUG_NOISE_TOKENS and w not in _TOPIC_STOPWORDS and not _EP_PREFIX_RE.match(w):
            tokens.add(w)
    return tokens


def _compute_slug_similarity(slug_a: str, slug_b: str) -> float:
    ta = _extract_slug_tokens(slug_a)
    tb = _extract_slug_tokens(slug_b)
    if len(ta) < 2 or len(tb) < 2:
        return 0.0
    common = ta & tb
    if len(common) < 2:
        return 0.0
    return len(common) / max(1, min(len(ta), len(tb)))


def _extract_specific_entities(text: str) -> set[str]:
    """Extract specific subject entities (brands, companies, narrow places/events), excluding broad macro terms."""
    entities: set[str] = set()
    raw = text or ""
    # 1. Latin proper-like or specific long tokens (capitalized mid-text or distinctive >=5-char non-broad words)
    words = re.findall(r"[0-9a-zA-ZÀ-ỹĄąĆćĘęŁłŃńÓóŚśŹźŻżÄäÖöÜüß]+", raw)
    for idx, w in enumerate(words):
        lw = w.lower()
        if len(lw) < 4 or lw in _TOPIC_STOPWORDS or lw in _BROAD_MACRO_TOKENS or lw in _SLUG_NOISE_TOKENS:
            continue
        if _EP_PREFIX_RE.match(lw) or lw.isdigit():
            continue
        # Capitalized token (proper noun / brand / acronym) anywhere, or ALL-CAPS >=3 chars
        if (w[0].isupper() and (idx > 0 or w.isupper() or len(w) >= 5)) or (w.isupper() and len(w) >= 3):
            entities.add(lw)
    # 2. Specific Katakana/Kanji compound terms >= 3 chars
    for run in _SPECIFIC_CJK_RUN_RE.findall(raw):
        if run in _GENERIC_TOPIC_BIGRAMS_JA:
            continue
        if len(run) >= 3 and not all(run[i : i + 2] in _GENERIC_TOPIC_BIGRAMS_JA for i in range(len(run) - 1)):
            entities.add(run)
    return entities


def _compute_topic_similarity(a: str, b: str) -> float:
    ta = _extract_topic_tokens(a)
    tb = _extract_topic_tokens(b)
    if len(ta) < 2 or len(tb) < 2:
        return 0.0
    common = ta & tb
    if len(common) < 2:
        return 0.0
    return len(common) / max(1, min(len(ta), len(tb)))


def extract_plan_topic_bundle(plan: dict[str, Any], fallback_slug: str = "") -> dict[str, Any]:
    """Extract normalized topic metadata from a script_draft.json or script_plan.json."""
    title = str(plan.get("title") or plan.get("project_name") or "").strip()
    title_opts = [str(t).strip() for t in (plan.get("title_options") or []) if str(t).strip()]
    if not title and title_opts:
        title = title_opts[0]
    tags = [str(t).strip().lstrip("#") for t in (plan.get("youtube_tags") or []) if str(t).strip()]
    hashtags = [str(t).strip().lstrip("#") for t in (plan.get("hashtags") or []) if str(t).strip()]
    thesis_parts = [
        str(plan.get("topic_thesis") or "").strip(),
        str(plan.get("hook_banner") or "").strip(),
        " ".join(title_opts[:3]),
        " ".join(tags[:8]),
        " ".join(hashtags[:5]),
    ]
    thesis = " ".join(p for p in thesis_parts if p).strip()
    return {
        "topic": title or fallback_slug,
        "thesis": thesis,
        "pillar": str(plan.get("pillar") or "").strip(),
        "reference_url": str(plan.get("reference_source_url") or "").strip(),
        "episode_slug": str(plan.get("episode_slug") or fallback_slug or "").strip(),
        "distinct_angle_justification": str(
            plan.get("distinct_angle_justification") or plan.get("series_followup_reason") or ""
        ).strip(),
    }


def _scan_uncommitted_run_plans(channel_id: str, exclude_run_slug: str = "") -> list[dict[str, Any]]:
    """Collect uncommitted script_draft.json / script_plan.json under runs/<channel_id>/."""
    ch_runs_dir = RUNS_DIR / channel_id
    if not ch_runs_dir.is_dir():
        return []
    items: list[dict[str, Any]] = []
    seen_slugs: set[str] = set()
    patterns = (
        "*/script_plan.json",
        "*/long/script_plan.json",
        "*/script_draft.json",
        "*/long/script_draft.json",
    )
    for pat in patterns:
        for p in sorted(ch_runs_dir.glob(pat)):
            ep_slug = p.parent.parent.name if p.parent.name in ("long", "short") else p.parent.name
            if ep_slug.startswith("_") or _is_same_or_excluded_slug(ep_slug, exclude_run_slug):
                continue
            if ep_slug in seen_slugs:
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8-sig"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            seen_slugs.add(ep_slug)
            bundle = extract_plan_topic_bundle(data, fallback_slug=ep_slug)
            items.append(
                {
                    "run_slug": ep_slug,
                    "title": bundle["topic"],
                    "thesis": bundle["thesis"],
                    "reference_url": bundle["reference_url"],
                    "source_file": p.name,
                }
            )
    return items


def _check_sibling_channel_duplicates(
    channel_id: str,
    mkt: str,
    topic: str,
    cand_text: str,
    ref_sid: str,
    ref_clean: str,
    check_topic_sim: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Check active sibling channels in the same target market for duplicate ref URLs or heavy topic overlap."""
    reasons: list[str] = []
    matches: list[dict[str, Any]] = []
    if not DATA_DIR.is_dir():
        return reasons, matches
    for cfg_p in sorted(CHANNELS_DIR.glob("*.json")):
        try:
            sib_cfg = json.loads(cfg_p.read_text(encoding="utf-8"))
        except Exception:
            continue
        sib_id = str(sib_cfg.get("channel_id") or cfg_p.stem).strip()
        if sib_id == channel_id or str(sib_cfg.get("target_market") or "").strip().lower().split("-")[0] != mkt:
            continue
        if (sib_cfg.get("pipeline_profile") or {}).get("status") != "active":
            continue
        sib_db = DATA_DIR / f"{sib_id}.db"
        if not sib_db.exists():
            continue
        s_conn: sqlite3.Connection | None = None
        try:
            s_conn = sqlite3.connect(sib_db)
            s_conn.row_factory = sqlite3.Row
            s_cols = {r[1] for r in s_conn.execute("PRAGMA table_info(productions)").fetchall()}
            sel_cols = [c for c in ("run_slug", "title", "project_name", "reference_source_url", "hook_banner") if c in s_cols]
            if not sel_cols:
                continue
            for s_row in s_conn.execute(f"SELECT {', '.join(sel_cols)} FROM productions").fetchall():
                s_slug = str(s_row["run_slug"] or "")
                if s_slug.startswith("_"):
                    continue
                s_title = str(s_row["title"] or s_row["project_name"] or "")
                if (ref_sid or ref_clean) and "reference_source_url" in s_cols:
                    ex_ref = str(s_row["reference_source_url"] or "").strip()
                    ex_sid = extract_canonical_source_id(ex_ref) if ex_ref else ""
                    if (ref_sid and ex_sid and ref_sid == ex_sid) or (ref_clean and ex_ref and ref_clean == ex_ref):
                        reasons.append(
                            f"Trùng `reference_source_url` (`{ref_sid or ref_clean}`) với kênh anh em `{sib_id}` (tập `{s_slug}`)."
                        )
                        matches.append({"kind": "sibling_reference_url", "channel": sib_id, "run_slug": s_slug, "title": s_title})
                        break
                if check_topic_sim:
                    ex_blob = " ".join(
                        str(s_row[k] or "") for k in ("title", "project_name", "hook_banner") if k in s_cols
                    ).strip()
                    sim_s = max(
                        _compute_topic_similarity(topic, s_title),
                        _compute_topic_similarity(cand_text, ex_blob),
                    )
                    if sim_s >= TOPIC_SIBLING_BLOCK_THRESHOLD:
                        reasons.append(
                            f"Trùng chủ đề nặng ({sim_s*100:.0f}%) với kênh anh em cùng thị trường `{sib_id}` (tập `{s_slug}`: '{s_title}')."
                        )
                        matches.append({"kind": "sibling_topic_similarity", "channel": sib_id, "run_slug": s_slug, "overlap": round(sim_s, 3), "title": s_title})
        except Exception:
            pass
        finally:
            if s_conn is not None:
                s_conn.close()
    return reasons, matches


def _infer_default_pillar(dna: dict[str, Any], text: str) -> str:
    pillars = dna.get("content_pillars") or {}
    if not pillars:
        return "viral_discovery"
    low = (text or "").lower()
    if any(t in low for t in ("eo biển", "strait", "canal", "chuỗi cung ứng", "supply chain")) and "chokepoints_supply_chain" in pillars:
        return "chokepoints_supply_chain"
    if any(t in low for t in ("bong bóng", "bubble", "khủng hoảng")) and "macro_system_failure" in pillars:
        return "macro_system_failure"
    if any(t in low for t in ("sụp đổ", "phá sản", "tập đoàn", "ngân hàng", "崩壊", "組織")) and "org_collapse_mechanics" in pillars:
        return "org_collapse_mechanics"
    return next(iter(pillars.keys()))


def _evaluate_topic_collision(
    cand_topic: str,
    cand_text: str,
    cand_slug: str,
    cand_entities: set[str],
    existing_slug: str,
    existing_title: str,
    existing_blob: str,
    label: str,
    has_distinct_angle: bool,
) -> tuple[str | None, str | None, dict[str, Any] | None]:
    """Evaluate topic, slug, and specific-entity collision against one existing episode/draft."""
    sim_title = _compute_topic_similarity(cand_topic, existing_title)
    sim_full = _compute_topic_similarity(cand_text, existing_blob)
    sim = max(sim_title, sim_full)
    slug_sim = _compute_slug_similarity(cand_slug, existing_slug) if cand_slug and existing_slug else 0.0
    shared_entities = sorted(cand_entities & _extract_specific_entities(f"{existing_title} {existing_blob}"))

    if sim >= TOPIC_DUPLICATE_BLOCK_THRESHOLD:
        return (
            "block",
            f"Trùng lặp chủ đề ({sim*100:.0f}% >= {TOPIC_DUPLICATE_BLOCK_THRESHOLD*100:.0f}%) với {label} `{existing_slug}`: '{existing_title}'.",
            {"kind": f"{label}_similarity", "run_slug": existing_slug, "overlap": round(sim, 3), "title": existing_title},
        )
    if slug_sim >= TOPIC_SLUG_BLOCK_THRESHOLD:
        return (
            "block",
            f"Trùng tên/chủ đề slug ({slug_sim*100:.0f}% >= {TOPIC_SLUG_BLOCK_THRESHOLD*100:.0f}%) với {label} `{existing_slug}`: '{existing_title}'.",
            {"kind": f"{label}_slug_similarity", "run_slug": existing_slug, "overlap": round(slug_sim, 3), "title": existing_title},
        )
    entity_hit = (len(shared_entities) >= 2) or (len(shared_entities) >= 1 and sim >= TOPIC_ENTITY_COLLISION_MIN_SIM)
    if entity_hit:
        ent_txt = ", ".join(shared_entities[:3])
        if has_distinct_angle and sim < TOPIC_DUPLICATE_BLOCK_THRESHOLD:
            return (
                "warn",
                f"Trùng chủ thể cụ thể [{ent_txt}] ({sim*100:.0f}%) với {label} `{existing_slug}` nhưng đã khai báo `distinct_angle_justification` — giữ góc phân tích hoàn toàn mới.",
                {"kind": f"{label}_entity_followup", "run_slug": existing_slug, "overlap": round(sim, 3), "entities": shared_entities[:3], "title": existing_title},
            )
        return (
            "block",
            f"Trùng chủ thể cụ thể [{ent_txt}] + góc chủ đề ({sim*100:.0f}%) với {label} `{existing_slug}`: '{existing_title}'. "
            f"Đổi chủ đề khác hoặc khai báo `distinct_angle_justification` (>= {MIN_DISTINCT_ANGLE_JUSTIFICATION_CHARS} ký tự) nếu là góc tiếp cận hoàn toàn mới.",
            {"kind": f"{label}_entity_collision", "run_slug": existing_slug, "overlap": round(sim, 3), "entities": shared_entities[:3], "title": existing_title},
        )
    if sim >= TOPIC_DUPLICATE_WARN_THRESHOLD:
        return (
            "warn",
            f"Chủ đề khá gần ({sim*100:.0f}%) với {label} `{existing_slug}`: '{existing_title}' — cần góc tiếp cận & dữ kiện mới rõ rệt.",
            None,
        )
    return None, None, None


def audit_topic_for_channel(
    channel_id: str,
    topic: str,
    pillar: str = "",
    thesis: str = "",
    reference_url: str = "",
    db_conn: sqlite3.Connection | None = None,
    exclude_run_slug: str = "",
    candidate_slug: str = "",
    distinct_angle_justification: str = "",
) -> dict[str, Any]:
    dna = load_channel_dna(channel_id)
    mkt = str(dna.get("target_market") or "").strip().lower().split("-")[0]
    pillars_cfg = dna.get("content_pillars") or {}

    owns_conn = db_conn is None
    conn = db_conn or get_conn(channel_id)
    try:
        if owns_conn:
            backfill_existing_runs(conn, channel_id)

        reasons: list[str] = []
        warnings: list[str] = []
        duplicate_matches: list[dict[str, Any]] = []
        status = "OK"
        suggested_channel = channel_id
        has_distinct_angle = len((distinct_angle_justification or "").strip()) >= MIN_DISTINCT_ANGLE_JUSTIFICATION_CHARS

        chosen_pillar = (pillar or "").strip() or _infer_default_pillar(dna, f"{topic} {thesis}")
        if pillars_cfg and chosen_pillar not in pillars_cfg:
            status = "BLOCKED_INVALID_PILLAR"
            reasons.append(
                f"Trụ cột `{chosen_pillar}` không tồn tại trong `{channel_id}`. "
                f"Chỉ được chọn trong: {', '.join(pillars_cfg.keys())}."
            )

        # 2. Check reference URL / source video ID deduplication
        ref_clean = (reference_url or "").strip()
        ref_sid = extract_canonical_source_id(ref_clean) if ref_clean else ""
        if ref_sid or ref_clean:
            for row in conn.execute(
                "SELECT run_slug, title, project_name, reference_source_url FROM productions"
            ).fetchall():
                r_slug = str(row["run_slug"] or "")
                if r_slug.startswith("_") or _is_same_or_excluded_slug(r_slug, exclude_run_slug):
                    continue
                ex_ref = str(row["reference_source_url"] or "").strip()
                ex_sid = extract_canonical_source_id(ex_ref) if ex_ref else ""
                if (ref_sid and ex_sid and ref_sid == ex_sid) or (ref_clean and ex_ref and ref_clean == ex_ref):
                    status = "BLOCKED_DUPLICATE"
                    reasons.append(
                        f"Trùng `reference_source_url` (`{ref_sid or ref_clean}`) với tập `{r_slug}` trên kênh `{channel_id}`."
                    )
                    duplicate_matches.append({"kind": "reference_url", "channel": channel_id, "run_slug": r_slug, "title": row["title"] or row["project_name"]})
                    break

            for row in conn.execute("SELECT source_id, used_in_run, title FROM used_sources").fetchall():
                u_slug = str(row["used_in_run"] or "")
                if u_slug.startswith("_") or _is_same_or_excluded_slug(u_slug, exclude_run_slug):
                    continue
                if ref_sid and row["source_id"] == ref_sid:
                    status = "BLOCKED_DUPLICATE"
                    reasons.append(f"Nguồn `{ref_sid}` đã nằm trong `used_sources` của `{u_slug}` ({channel_id}).")
                    duplicate_matches.append({"kind": "used_source", "channel": channel_id, "run_slug": u_slug, "title": row["title"]})
                    break

            if owns_conn:
                sib_reasons, sib_matches = _check_sibling_channel_duplicates(
                    channel_id, mkt, topic, f"{topic} {thesis}".strip(), ref_sid, ref_clean, check_topic_sim=False
                )
                if sib_reasons:
                    status = "BLOCKED_DUPLICATE"
                    reasons.extend(sib_reasons)
                    duplicate_matches.extend(sib_matches)

        # 3. Cross-production, draft/plan, slug, entity, and idea similarity check
        cand_text = f"{topic} {thesis}".strip()
        cand_entities = _extract_specific_entities(f"{topic} {thesis}")
        seen_prod_slugs: set[str] = set()
        for row in conn.execute(
            "SELECT run_slug, project_name, title, hook_banner, opening_sentence, publish_status FROM productions"
        ).fetchall():
            r_slug = str(row["run_slug"] or "")
            if r_slug.startswith("_") or _is_same_or_excluded_slug(r_slug, exclude_run_slug):
                continue
            seen_prod_slugs.add(_normalize_slug_key(r_slug).split("/")[-1])
            ex_title = str(row["title"] or row["project_name"] or "")
            existing_text = " ".join(
                str(row[k] or "") for k in ("title", "project_name", "hook_banner", "opening_sentence")
            ).strip()
            sev, msg, match = _evaluate_topic_collision(
                topic, cand_text, candidate_slug, cand_entities, r_slug, ex_title, existing_text,
                label=f"tập [{row['publish_status']}]", has_distinct_angle=has_distinct_angle,
            )
            if sev == "block" and msg:
                status = "BLOCKED_DUPLICATE"
                reasons.append(msg)
                if match:
                    match["channel"] = channel_id
                    duplicate_matches.append(match)
            elif sev == "warn" and msg:
                warnings.append(msg)

        if owns_conn:
            for item in _scan_uncommitted_run_plans(channel_id, exclude_run_slug=exclude_run_slug):
                u_slug = item["run_slug"]
                if _normalize_slug_key(u_slug).split("/")[-1] in seen_prod_slugs:
                    continue
                dr_sid = extract_canonical_source_id(item["reference_url"]) if item["reference_url"] else ""
                if ref_sid and dr_sid and ref_sid == dr_sid:
                    status = "BLOCKED_DUPLICATE"
                    reasons.append(f"Trùng `reference_source_url` với bản thảo/plan chưa render `{u_slug}`.")
                    duplicate_matches.append({"kind": "draft_ref", "channel": channel_id, "run_slug": u_slug, "title": item["title"]})
                sev, msg, match = _evaluate_topic_collision(
                    topic, cand_text, candidate_slug, cand_entities, u_slug, item["title"],
                    f"{item['title']} {item['thesis']}".strip(), label="bản thảo/plan",
                    has_distinct_angle=has_distinct_angle,
                )
                if sev == "block" and msg:
                    status = "BLOCKED_DUPLICATE"
                    reasons.append(msg)
                    if match:
                        match["channel"] = channel_id
                        duplicate_matches.append(match)
                elif sev == "warn" and msg:
                    warnings.append(msg)

        if not exclude_run_slug:
            for row in conn.execute("SELECT id, headline, thesis, status FROM ideas WHERE status != 'rejected'").fetchall():
                sim_i = max(
                    _compute_topic_similarity(topic, str(row["headline"] or "")),
                    _compute_topic_similarity(cand_text, f"{row['headline']} {row['thesis']}"),
                )
                if sim_i >= TOPIC_DUPLICATE_BLOCK_THRESHOLD:
                    status = "BLOCKED_DUPLICATE"
                    reasons.append(f"Trùng chủ đề ({sim_i*100:.0f}%) với ý tưởng #{row['id']}: '{row['headline']}'.")
                    duplicate_matches.append({"kind": "idea_similarity", "channel": channel_id, "idea_id": row["id"], "title": row["headline"]})

        # 4. Market fit & Wrong-Channel Check (chống sai chủ đề kênh / nội địa lạc thị trường)
        low_blob = cand_text.lower()
        if status == "OK":
            if mkt != "vi" and any(m in low_blob for m in _FOREIGN_LOCAL_DOMESTIC_MARKERS):
                status = "BLOCKED_LOCAL_OR_POLICY"
                suggested_channel = "NEW_CHANNEL_OR_SKIP"
                reasons.append(
                    f"Chủ đề mang tính nội địa Việt Nam / doanh nghiệp nội địa đang hoạt động không phù hợp thị trường `{mkt.upper()}` "
                    f"(hoặc rủi ro luật phỉ báng 名誉毀損 tại Nhật) — loại để giữ chất lượng kênh `{channel_id}`."
                )
            elif channel_id in ("map_keizai_jp", "hokai_keizai_jp"):
                if any(m in low_blob for m in _MILITARY_WEAPON_MARKERS):
                    status = "BLOCKED_WRONG_CHANNEL"
                    suggested_channel = "conflict_osint_jp"
                    reasons.append(
                        f"Chủ đề thiên về quân sự/khí tài — sai chủ đề kênh kinh tế `{channel_id}`; phù hợp hơn với `conflict_osint_jp`."
                    )
                else:
                    map_hits = sum(1 for m in _MAP_GEO_TOPIC_MARKERS if m in low_blob)
                    col_hits = sum(1 for m in _CORP_COLLAPSE_TOPIC_MARKERS if m in low_blob)
                    if channel_id == "map_keizai_jp" and col_hits >= 2 and map_hits == 0:
                        status = "BLOCKED_WRONG_CHANNEL"
                        suggested_channel = "hokai_keizai_jp"
                        reasons.append(
                            f"Chủ đề giải phẫu sụp đổ doanh nghiệp/tổ chức/bong bóng tài chính (`collapse={col_hits}, map=0`) "
                            f"— sai DNA bản đồ địa kinh tế của `map_keizai_jp`; phải chuyển sang `hokai_keizai_jp`."
                        )
                    elif channel_id == "hokai_keizai_jp" and map_hits >= 2 and col_hits == 0:
                        status = "BLOCKED_WRONG_CHANNEL"
                        suggested_channel = "map_keizai_jp"
                        reasons.append(
                            f"Chủ đề thiên về bản đồ địa kinh tế/eo biển/so sánh giàu-nghèo (`map={map_hits}, collapse=0`) "
                            f"— sai DNA sụp đổ tổ chức của `hokai_keizai_jp`; phải chuyển sang `map_keizai_jp`."
                        )

        # 4b. Heavy duplicate check across sibling channels of same target market (only if channel-fit passed)
        if status == "OK" and owns_conn:
            sib_t_reasons, sib_t_matches = _check_sibling_channel_duplicates(
                channel_id, mkt, topic, cand_text, "", "", check_topic_sim=True
            )
            if sib_t_reasons:
                status = "BLOCKED_DUPLICATE"
                reasons.extend(sib_t_reasons)
                duplicate_matches.extend(sib_t_matches)

        # 5. Pillar quota check
        quota = compute_recommended_pillar(conn, dna)
        p_info = (quota.get("pillars") or {}).get(chosen_pillar) or {}
        if p_info.get("over_quota"):
            warnings.append(
                f"Trụ cột `{chosen_pillar}` đang vượt tỷ trọng ({p_info['count']}/{quota['total_productions']} = "
                f"{p_info['actual_ratio']*100:.0f}% vs mục tiêu {p_info['target_ratio']*100:.0f}%). "
                f"Nên ưu tiên trụ cột `{quota['recommended_next_pillar']}` cho tập kế tiếp."
            )

        accepted = status == "OK" and len(reasons) == 0
        return {
            "accepted": accepted,
            "status": status,
            "channel_id": channel_id,
            "pillar": chosen_pillar,
            "suggested_channel": suggested_channel,
            "reasons": reasons,
            "warnings": warnings,
            "duplicate_matches": duplicate_matches,
            "pillar_quota": quota,
        }
    finally:
        if owns_conn:
            conn.close()


def audit_plan_topic_duplication(
    channel_id: str,
    plan: dict[str, Any],
    run_slug: str = "",
    db_conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Hard-gate helper for script_draft.json / script_plan.json to block duplicate topics before hunting/rendering."""
    bundle = extract_plan_topic_bundle(plan, fallback_slug=run_slug)
    eff_slug = run_slug or bundle["episode_slug"]
    return audit_topic_for_channel(
        channel_id=channel_id,
        topic=bundle["topic"],
        pillar=bundle["pillar"],
        thesis=bundle["thesis"],
        reference_url=bundle["reference_url"],
        db_conn=db_conn,
        exclude_run_slug=eff_slug,
        candidate_slug=eff_slug,
        distinct_angle_justification=bundle["distinct_angle_justification"],
    )


def cmd_add_idea(
    pillar: str,
    headline: str,
    thesis: str,
    hook_angle: str,
    queries: list[str],
    forecast_score: float = 0.0,
    reference_url: str = "",
    distinct_angle_justification: str = "",
) -> None:
    conn = get_conn()
    backfill_existing_runs(conn)
    cid = (os.environ.get("SVP_CHANNEL") or "tech_decode").strip()
    audit = audit_topic_for_channel(
        channel_id=cid,
        topic=headline,
        pillar=pillar,
        thesis=f"{thesis} {hook_angle}",
        reference_url=reference_url,
        db_conn=conn,
        distinct_angle_justification=distinct_angle_justification,
    )
    if not audit["accepted"]:
        print(
            json.dumps(
                {
                    "accepted": False,
                    "status": audit["status"],
                    "suggested_channel": audit["suggested_channel"],
                    "reason": " | ".join(audit["reasons"]),
                    "reasons": audit["reasons"],
                    "duplicate_matches": audit["duplicate_matches"],
                },
                ensure_ascii=False,
            )
        )
        return

    cur = conn.execute(
        """
        INSERT INTO ideas (created_at, pillar, headline, thesis, hook_angle, search_queries_json, forecast_score, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'approved')
        """,
        (
            dt.datetime.now().isoformat(),
            audit["pillar"],
            headline.strip(),
            thesis.strip(),
            hook_angle.strip(),
            json.dumps(queries, ensure_ascii=False),
            forecast_score,
        ),
    )
    conn.commit()
    print(
        json.dumps(
            {
                "accepted": True,
                "idea_id": cur.lastrowid,
                "channel_id": cid,
                "pillar": audit["pillar"],
                "headline": headline.strip(),
                "warnings": audit["warnings"],
            },
            ensure_ascii=False,
        )
    )


def cmd_check_source(url_or_id: str) -> None:
    conn = get_conn()
    backfill_existing_runs(conn)
    sid = extract_canonical_source_id(url_or_id)
    row = conn.execute(
        "SELECT source_id, used_in_run, used_at, title FROM used_sources WHERE source_id = ?",
        (sid,),
    ).fetchone()
    print(
        json.dumps(
            {
                "source_id": sid,
                "already_used": row is not None,
                "details": dict(row) if row else None,
            },
            ensure_ascii=False,
        )
    )


def cmd_register_run(run_dir: Path, idea_id: int | None = None, pillar: str = "") -> None:
    from project_isolation import STREAM_DIR_RE, resolve_canonical_run_slug

    plan = json.loads((run_dir / "script_plan.json").read_text(encoding="utf-8"))
    plan_cid = (plan.get("channel_id") or os.environ.get("SVP_CHANNEL") or "").strip()
    conn = get_conn(plan_cid)
    try:
        return _register_run_with_conn(conn, run_dir, plan, plan_cid, idea_id=idea_id, pillar=pillar)
    finally:
        conn.close()


def _register_run_with_conn(
    conn: sqlite3.Connection,
    run_dir: Path,
    plan: dict[str, Any],
    plan_cid: str,
    *,
    idea_id: int | None = None,
    pillar: str = "",
) -> None:
    from project_isolation import STREAM_DIR_RE, resolve_canonical_run_slug

    backfill_existing_runs(conn, plan_cid)
    build = json.loads((run_dir / "build_result.json").read_text(encoding="utf-8"))
    capcut_path = run_dir / "capcut_result.json"
    capcut = json.loads(capcut_path.read_text(encoding="utf-8")) if capcut_path.exists() else {}
    comp_path = run_dir / "compliance_report.json"
    comp = json.loads(comp_path.read_text(encoding="utf-8")) if comp_path.exists() else {}

    canonical_slug, episode_slug = resolve_canonical_run_slug(run_dir)
    manifests = _collect_episode_manifests(run_dir)

    now_iso = dt.datetime.now().isoformat()
    for m in manifests:
        orig_url = m.get("original_url") or ""
        sid = extract_canonical_source_id(orig_url)
        if sid:
            conn.execute(
                """
                INSERT OR IGNORE INTO used_sources
                (source_id, original_url, title, uploader, used_in_run, used_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sid, orig_url, m.get("title", ""), m.get("uploader", ""), episode_slug, now_iso),
            )

    resolved_idea_id = idea_id if idea_id is not None else plan.get("idea_id")
    resolved_pillar = pillar or plan.get("pillar") or "viral_discovery"
    narration = extract_plan_narration(plan)
    clean_first = re.sub(r"\[[^\]]*\]", "", narration).strip()
    first_sent = re.split(r"[.!?]+", clean_first)[0].strip() if clean_first else ""
    title_str = str(plan.get("title") or (plan.get("title_options") or [""])[0] or "").strip()
    ref_url = str(plan.get("reference_source_url") or "").strip()

    prev = conn.execute(
        "SELECT publish_status, youtube_url, published_at FROM productions WHERE run_slug = ?",
        (canonical_slug,),
    ).fetchone()
    keep_pub_status = (prev["publish_status"] if prev and prev["publish_status"] == "published" else "draft_ready")
    keep_yt_url = (prev["youtube_url"] if prev else "") or ""
    keep_pub_at = (prev["published_at"] if prev else "") or ""

    conn.execute(
        """
        INSERT OR REPLACE INTO productions
        (run_slug, idea_id, pillar, project_name, hook_banner, opening_sentence,
         narration_text, source_count, compliance_score, compliance_passed,
         duration_sec, final_mp4_path, capcut_draft_path, publish_status,
         narrative_archetype, title, youtube_url, published_at, reference_source_url, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            canonical_slug,
            resolved_idea_id,
            resolved_pillar,
            plan.get("project_name") or canonical_slug,
            plan.get("hook_banner") or "",
            first_sent,
            narration,
            max(1, int(build.get("distinct_sources_count") or len(manifests) or 1)),
            float(comp.get("safety_score") or 90.0),
            1 if comp.get("passed", True) else 0,
            float(build.get("duration_sec") or 0.0),
            build.get("final_mp4_path") or "",
            capcut.get("capcut_draft_path") or "",
            keep_pub_status,
            plan.get("narrative_archetype") or "",
            title_str,
            keep_yt_url,
            keep_pub_at,
            ref_url,
            now_iso,
        ),
    )
    if resolved_idea_id:
        conn.execute("UPDATE ideas SET status = 'produced' WHERE id = ?", (resolved_idea_id,))
    conn.commit()
    print(
        json.dumps(
            {
                "registered": True,
                "run_slug": canonical_slug,
                "episode_slug": episode_slug,
                "pillar": resolved_pillar,
                "sources_locked": len(manifests),
            },
            ensure_ascii=False,
        )
    )


def mark_run_published(
    channel_id: str,
    run_slug: str,
    youtube_url: str,
    published_at: str = "",
    db_conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    owns_conn = db_conn is None
    conn = db_conn or get_conn(channel_id)
    try:
        if owns_conn:
            backfill_existing_runs(conn, channel_id)
        row = conn.execute(
            "SELECT run_slug, pillar, project_name, title FROM productions WHERE run_slug = ?",
            (run_slug,),
        ).fetchone()
        if not row:
            return {
                "updated": False,
                "error": f"Không tìm thấy run `{run_slug}` trong DB kênh `{channel_id}`.",
            }
        ts = (published_at or "").strip() or dt.datetime.now().isoformat()
        conn.execute(
            """
            UPDATE productions
            SET publish_status = 'published',
                youtube_url = ?,
                published_at = ?
            WHERE run_slug = ?
            """,
            (youtube_url.strip(), ts, run_slug),
        )
        conn.commit()
        dna = load_channel_dna(channel_id)
        quota = compute_recommended_pillar(conn, dna)
        return {
            "updated": True,
            "channel_id": channel_id,
            "run_slug": run_slug,
            "publish_status": "published",
            "youtube_url": youtube_url.strip(),
            "published_at": ts,
            "quota_plan": quota,
        }
    finally:
        if owns_conn:
            conn.close()


def collect_channel_inventory(channel_ids: list[str] | None = None) -> list[dict[str, Any]]:
    ids: list[str] = []
    if channel_ids:
        ids = [c.strip() for c in channel_ids if c.strip()]
    elif CHANNELS_DIR.is_dir():
        for p in sorted(CHANNELS_DIR.glob("*.json")):
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if (cfg.get("pipeline_profile") or {}).get("status") == "active":
                ids.append(str(cfg.get("channel_id") or p.stem).strip())
    if not ids:
        ids = [(os.environ.get("SVP_CHANNEL") or "tech_decode").strip()]

    items: list[dict[str, Any]] = []
    for cid in ids:
        dna = load_channel_dna(cid)
        conn = get_conn(cid)
        try:
            backfill_existing_runs(conn, cid)
            quota = compute_recommended_pillar(conn, dna)
            prods = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT run_slug, pillar, project_name, title, publish_status, youtube_url, duration_sec, created_at
                    FROM productions
                    ORDER BY created_at DESC
                    """
                ).fetchall()
            ]
            ideas = [
                dict(r)
                for r in conn.execute(
                    "SELECT id, pillar, headline, status, forecast_score FROM ideas WHERE status = 'approved' ORDER BY id DESC"
                ).fetchall()
            ]
            items.append(
                {
                    "channel_id": cid,
                    "channel_name": dna.get("channel_name", cid),
                    "target_market": dna.get("target_market", "vi"),
                    "total_productions": quota["total_productions"],
                    "total_published": quota["total_published"],
                    "total_rendered_pending": quota["total_rendered_pending"],
                    "total_open_ideas": quota["total_open_ideas"],
                    "recommended_next_pillar": quota["recommended_next_pillar"],
                    "pillars": quota["pillars"],
                    "productions": prods,
                    "open_ideas": ideas,
                }
            )
        finally:
            conn.close()
    return items


def cmd_inventory(all_channels: bool = False, as_json: bool = False) -> None:
    target_ids = None if all_channels else [(os.environ.get("SVP_CHANNEL") or "tech_decode").strip()]
    inv = collect_channel_inventory(target_ids)
    if as_json:
        print(json.dumps(inv, ensure_ascii=False, indent=2))
        return

    tbl = Table(title="Channel Inventory & Pillar Quota Balance")
    tbl.add_column("Channel", style="bold cyan")
    tbl.add_column("Mkt", justify="center")
    tbl.add_column("Published", justify="right", style="bold green")
    tbl.add_column("Pending MP4", justify="right", style="bold yellow")
    tbl.add_column("Ideas", justify="right")
    tbl.add_column("Next Pillar", style="magenta")
    tbl.add_column("Pillar Breakdown (pub/tot vs target)")
    for row in inv:
        p_parts = []
        for pname, pinfo in (row.get("pillars") or {}).items():
            mark = "!" if pinfo.get("over_quota") else ""
            p_parts.append(
                f"{pname}:{pinfo.get('published_count',0)}/{pinfo['count']}(t={int(pinfo['target_ratio']*100)}%){mark}"
            )
        tbl.add_row(
            row["channel_id"],
            str(row["target_market"]).upper(),
            str(row["total_published"]),
            str(row["total_rendered_pending"]),
            str(row["total_open_ideas"]),
            str(row["recommended_next_pillar"]),
            " | ".join(p_parts),
        )
    console.print(tbl)
    for row in inv:
        topics = [
            f"[{p.get('publish_status','draft_ready')}|{p.get('pillar','')}] {p.get('run_slug')}: {p.get('title') or p.get('project_name')}"
            for p in (row.get("productions") or [])[:8]
        ]
        if topics:
            console.print(f"\n[bold]{row['channel_id']}[/bold] recent topics ({len(row['productions'])} total):")
            for t in topics:
                console.print(f"  - {t}", markup=False)


def main() -> None:
    parser = argparse.ArgumentParser(description="Channel DNA & Production Registry Manager")
    parser.add_argument("--channel", default="", help="Optional channel_id (e.g. tech_decode, conflict_osint)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="Show channel DNA, pillar quota, and production history")
    p_status.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    p_preset = sub.add_parser("set-preset", help="Switch active Channel DNA positioning preset")
    p_preset.add_argument("--preset", required=True, help="Preset key in config/presets.json")
    p_preset.add_argument("--channel-name", default="", help="Optional custom channel name")
    p_preset.add_argument("--brand-tag", default="", help="Optional custom @handle watermark")
    p_preset.add_argument("--voice", default="", help="Optional voice override")

    p_idea = sub.add_parser("add-idea", help="Register an editorial idea BEFORE hunting videos")
    p_idea.add_argument("--pillar", default="viral_discovery")
    p_idea.add_argument("--headline", required=True)
    p_idea.add_argument("--thesis", required=True)
    p_idea.add_argument("--hook-angle", required=True)
    p_idea.add_argument("--queries", nargs="+", required=True)
    p_idea.add_argument("--forecast-score", type=float, default=0.0)
    p_idea.add_argument("--ref-url", default="")
    p_idea.add_argument("--distinct-angle", default="")

    p_chk = sub.add_parser("check-source", help="Check if a video URL/ID was already used")
    p_chk.add_argument("--url", required=True)

    p_ctop = sub.add_parser("check-topic", help="Audit topic/ref-url against channel inventory, duplicates, and channel-fit")
    p_ctop.add_argument("--topic", required=True)
    p_ctop.add_argument("--pillar", default="")
    p_ctop.add_argument("--thesis", default="")
    p_ctop.add_argument("--ref-url", default="")
    p_ctop.add_argument("--exclude-slug", default="")
    p_ctop.add_argument("--candidate-slug", default="")
    p_ctop.add_argument("--distinct-angle", default="")
    p_ctop.add_argument("--strict-exit", action="store_true")

    p_mpub = sub.add_parser("mark-published", help="Mark a rendered episode as published on YouTube")
    p_mpub.add_argument("--run-slug", required=True)
    p_mpub.add_argument("--url", required=True)
    p_mpub.add_argument("--published-at", default="")

    p_inv = sub.add_parser("inventory", help="Show video inventory (published/pending/ideas) and pillar quota balance")
    p_inv.add_argument("--all-channels", action="store_true")
    p_inv.add_argument("--json", action="store_true")

    p_reg = sub.add_parser("register-run", help="Commit a finished run into channel registry")
    p_reg.add_argument("--run-dir", required=True)
    p_reg.add_argument("--idea-id", type=int, default=None)
    p_reg.add_argument("--pillar", default="")

    args = parser.parse_args()
    if args.channel:
        os.environ["SVP_CHANNEL"] = args.channel.strip()
    cid = (args.channel or os.environ.get("SVP_CHANNEL") or "tech_decode").strip()
    if args.cmd == "status":
        cmd_status(as_json=args.json)
    elif args.cmd == "set-preset":
        cmd_set_preset(args.preset, args.channel_name, args.brand_tag, args.voice)
    elif args.cmd == "add-idea":
        cmd_add_idea(
            args.pillar,
            args.headline,
            args.thesis,
            args.hook_angle,
            args.queries,
            args.forecast_score,
            args.ref_url,
            args.distinct_angle,
        )
    elif args.cmd == "check-source":
        cmd_check_source(args.url)
    elif args.cmd == "check-topic":
        res = audit_topic_for_channel(
            cid,
            args.topic,
            pillar=args.pillar,
            thesis=args.thesis,
            reference_url=args.ref_url,
            exclude_run_slug=args.exclude_slug,
            candidate_slug=args.candidate_slug,
            distinct_angle_justification=args.distinct_angle,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if args.strict_exit and not res["accepted"]:
            raise SystemExit(2)
    elif args.cmd == "mark-published":
        res = mark_run_published(cid, args.run_slug, args.url, args.published_at)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if not res.get("updated"):
            raise SystemExit(1)
    elif args.cmd == "inventory":
        cmd_inventory(all_channels=args.all_channels, as_json=args.json)
    elif args.cmd == "register-run":
        cmd_register_run(Path(args.run_dir).resolve(), args.idea_id, args.pillar)


if __name__ == "__main__":
    main()
