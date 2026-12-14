#!/usr/bin/env python3
"""
Personal Commentary Editorial Studio (`commentary_studio.py`)
Dedicated 2-Stage, Dual-Stream Engine for "Góc Nhìn Của Vũ" (`--channel goc_nhin_vu`):

  Episode Folder Layout (`runs/goc_nhin_vu/<YYYYMMDD_slug>/`):
    - `vu_brief.json`         : Verbatim raw opinion / thesis from Vũ
    - `editorial_article.md`  : Standalone social commentary post (FB / Threads / Substack, 650–1250w)
    - `sources/`              : Shared >=1080p multi-source B-roll pool (used by both Long & Short!)
    - `long/`                 : Long-Form 16:9 YouTube stream (`1920x1080`, 3–8 min, 550–1600w)
        ├── `script_draft.json` / `script_plan.json`
        ├── `final_long_16x9.mp4` + `post_package.md` + `capcut_result.json`
    - `short/`                : Short Cut 9:16 stream (`1080x1920`, 65–100s, 195–320w)
        ├── `script_draft.json` / `script_plan.json`
        ├── `final_short.mp4` + `post_package.md` + `capcut_result.json`
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from channel_manager import (
    NARRATIVE_ARCHETYPES,
    RUNS_DIR,
    backfill_existing_runs,
    get_conn,
    get_status_payload,
    load_channel_dna,
)
from compliance_guard import POLICY_BANNED_PHRASES, probe_duration_safe, word_trigrams
from vn_editorial import (
    audit_vietnamese_editorial_quality,
    compute_forensic_grounding,
    compute_script_burstiness,
    sanitize_narration_and_extract_highlights,
)

console = Console()

PRESS_IMPERSONATION_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\bbản tin(?:\s+thời sự|\s+hôm nay|\s+nóng)?\b", "cụm từ mạo danh báo chí 'Bản tin...' (Nghị định 147/2024)"),
    (r"\bphóng viên(?:\s+chúng tôi|\s+ghi nhận)?\b", "cụm từ mạo danh báo chí 'Phóng viên...' (Nghị định 147/2024)"),
    (r"\bthông tấn xã\b|\bcơ quan báo chí chúng tôi\b|\btòa soạn chúng tôi\b", "mạo danh cơ quan báo chí/tòa soạn (Nghị định 147/2024)"),
]

SCREENWRITING_BLUEPRINT_PSMH: dict[str, Any] = {
    "playbook_doc": "D:\\social-video-pipeline\\docs\\quy_chuan_viet_kich_ban_psmh.md",
    "pre_writing_4_ingredients": [
        "1. Cold-Open đếm được ngay giây 0: Thời điểm/địa điểm thật + hành động/con số nhìn thấy bằng mắt trong 2 câu đầu (cấm mở bài trừu tượng)",
        "2. Quy đổi đơn vị đời sống (Tangible Ratio): Dịch số triệu/tỷ/% bằng 'tức là cứ 10... thì 4...', 'tính ra', 'đơn giản là vì', 'đủ tiền mua...'",
        "3. Mỏ neo lịch sử / ký ức trớ trêu: Ít nhất 1 cột mốc có năm + địa danh/nhân vật + chi tiết đời thực đối chiếu với hiện tại",
        "4. Bắt bài phản biện trước: Nêu thẳng lý lẽ cãi lại hợp lý nhất của người xem rồi bóc tách bằng chi phí ngầm / giới hạn thực tế",
    ],
    "editorial_article_structure": [
        "Tổng dung lượng 650–1250w (>=5 đoạn thoáng mắt), không ép kết vội khi vừa qua thân bài",
        "Mở bài thực địa (~90–140w): Mở bằng chi tiết nhìn/đếm được và đặt thẳng góc nhìn 'tôi'",
        "Thân bài 2–3 tầng lập luận (~350–750w): Dẫn số liệu thực chứng quy đổi đời thường & phản biện trước",
        "Kết bài 2 nhịp (~210–320w): Nhịp 1 Tháo nút/Đòn bẩy cốt lõi (~120–180w, chọn sâu 1–2 ý); Nhịp 2 Lắng nhịp & Khép vòng về hình ảnh mở bài (~90–140w, cấm nhồi giải pháp hoặc chốt khẩu hiệu 'Cho nên...')",
    ],
    "long_16x9_5_acts": [
        "Hồi 1 (Cảnh 1–3, ~300–450w): Mở màn thực địa & nghịch lý đếm được + chốt góc nhìn 'tôi' (cấm đọc mục lục)",
        "Hồi 2 (Cảnh 4–7, ~550–750w): Giải phẫu bề nổi & phép tính lầm tưởng của số đông trước khi chỉ ra vết nứt đầu tiên",
        "Hồi 3 (Cảnh 8–12, ~700–950w): Lật hồ sơ lịch sử / ca đối chứng quốc tế có năm tháng, tên hãng, con số đối xứng",
        "Hồi 4 (Cảnh 13–16, ~650–950w): Bóc tách cơ chế lõi, định phí ngầm & giới hạn thực tế sát sườn",
        "Hồi 5 (Cảnh 17–18+, ~250–450w): Chốt sắc lạnh nối vòng về Cảnh 1 + câu hỏi hai chiều, khép 4–5s cuối bằng lời mời bình luận/yêu cầu chủ đề & cảm ơn gọn (đồng bộ 'pinned_comment')",
    ],
    "short_9x16_5_beats": [
        "Nhịp 1 (0–5s): Cú đấm con số/cảnh thật ngay câu đầu (<=25 chữ)",
        "Nhịp 2 (5–20s): Quy đổi tỷ lệ sát sườn ('tức là cứ...')",
        "Nhịp 3 (20–48s): Cú lật cơ chế ngầm ('đơn giản là vì...', 'cho nên...')",
        "Nhịp 4 (48–72s): Đối chứng lịch sử hoặc chi phí đánh đổi ('vậy mà...')",
        "Nhịp 5 (72–90s): Chốt vòng lặp về Nhịp 1 + câu hỏi tranh luận ở 'pinned_comment'",
    ],
}


def _slugify_vi(text: str) -> str:
    import unicodedata

    s = (text or "").strip().lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s[:42] or "vu_commentary"


def _strip_markdown_for_audit(md_text: str) -> str:
    lines: list[str] = []
    for raw_ln in (md_text or "").splitlines():
        ln = raw_ln.strip()
        if not ln:
            lines.append("")
            continue
        is_heading = bool(re.match(r"^#{1,6}\s+", ln))
        ln = re.sub(r"^#{1,6}\s+", "", ln).strip()
        ln = re.sub(r"^>\s*", "", ln)
        ln = re.sub(r"^[-*•]\s+", "", ln)
        ln = re.sub(r"\*\*([^*]+)\*\*", r"\1", ln)
        ln = re.sub(r"\*([^*]+)\*", r"\1", ln)
        ln = re.sub(r"`([^`]+)`", r"\1", ln)
        if is_heading and ln and not ln.endswith((".", "!", "?")):
            ln += "."
        lines.append(ln)
    return "\n".join(lines).strip()


def cmd_init_brief(
    channel_id: str,
    topic: str,
    vu_thesis: str,
    pillar: str = "",
    hook_angle: str = "",
    queries: list[str] | None = None,
    slug: str = "",
) -> dict[str, Any]:
    os.environ["SVP_CHANNEL"] = channel_id
    dna = load_channel_dna(channel_id)
    conn = get_conn(channel_id)
    status = get_status_payload(conn, channel_id)

    valid_pillars = list((dna.get("content_pillars") or {}).keys())
    chosen_pillar = (pillar or status["quota_plan"]["recommended_next_pillar"]).strip()
    if valid_pillars and chosen_pillar not in valid_pillars:
        raise ValueError(f"Invalid pillar '{chosen_pillar}'. Valid pillars for '{channel_id}': {valid_pillars}")

    stamp = dt.datetime.now().strftime("%Y%m%d")
    final_slug = slug.strip() or f"{stamp}_{_slugify_vi(topic)}"
    run_dir = (RUNS_DIR / channel_id / final_slug).resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    # Create dual-stream subdirectories + shared B-roll pool
    (run_dir / "long").mkdir(parents=True, exist_ok=True)
    (run_dir / "short").mkdir(parents=True, exist_ok=True)
    (run_dir / "sources").mkdir(parents=True, exist_ok=True)

    seed_queries = [q.strip() for q in (queries or []) if q.strip()] or [topic.strip()]
    resolved_hook = (hook_angle or f"Góc nhìn của Vũ: {topic.strip()}").strip()

    idea_id: int | None = None
    brief_path = run_dir / "vu_brief.json"
    if brief_path.exists():
        old_brief = json.loads(brief_path.read_text(encoding="utf-8"))
        idea_id = old_brief.get("idea_id")

    if idea_id is None:
        cur = conn.execute(
            """
            INSERT INTO ideas (created_at, pillar, headline, thesis, hook_angle, search_queries_json, forecast_score, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'approved')
            """,
            (
                dt.datetime.now().isoformat(),
                chosen_pillar,
                topic.strip(),
                vu_thesis.strip(),
                resolved_hook,
                json.dumps(seed_queries, ensure_ascii=False),
                100.0,
            ),
        )
        conn.commit()
        idea_id = cur.lastrowid

    rec_arch = status["narrative_rotation"]["recommended_next_archetype"]
    brief_payload = {
        "channel_id": channel_id,
        "channel_name": dna.get("channel_name", "Góc Nhìn Của Vũ"),
        "brand_tag": dna.get("brand_tag", "@GocNhinCuaVu"),
        "run_slug": final_slug,
        "run_dir": str(run_dir),
        "long_dir": str((run_dir / "long").resolve()),
        "short_dir": str((run_dir / "short").resolve()),
        "sources_dir": str((run_dir / "sources").resolve()),
        "idea_id": idea_id,
        "pillar": chosen_pillar,
        "topic": topic.strip(),
        "vu_raw_thesis": vu_thesis.strip(),
        "hook_angle": resolved_hook,
        "search_queries": seed_queries,
        "recommended_narrative_archetype": rec_arch,
        "recommended_archetype_guide": NARRATIVE_ARCHETYPES.get(rec_arch, ""),
        "screenwriting_blueprint": SCREENWRITING_BLUEPRINT_PSMH,
        "author_persona": dna.get("positioning", {}).get("author_persona", {}),
        "voice": dna.get("voice_and_style", {}).get("voice", "Thanh Bình"),
        "workflow_stage": "stage_1_drafting",
        "dual_streams": ["long_16x9", "short_9x16"],
        "created_at": dt.datetime.now().isoformat(),
    }
    brief_path.write_text(json.dumps(brief_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    console.print(
        Panel(
            f"[bold cyan]{brief_payload['channel_name']}[/bold cyan] ({brief_payload['brand_tag']}) — Idea #{idea_id}\n"
            f"• Thư mục tập: [yellow]{run_dir}[/yellow]\n"
            f"• 2 luồng video: [green]long/ (16:9 Video Dài)[/green] + [green]short/ (9:16 Short Cut)[/green] | Kho hình chung: [dim]sources/[/dim]\n"
            f"• Tuyến nội dung (Pillar): [magenta]{chosen_pillar}[/magenta]\n"
            f"• Chủ đề: [bold]{topic.strip()}[/bold]\n"
            f"• Mạch kể gợi ý tiếp theo: [green]{rec_arch}[/green] — {brief_payload['recommended_archetype_guide']}",
            title="Stage 1 Initialized: Vu Dual-Stream Commentary Brief",
        )
    )
    return brief_payload


def _audit_single_script_draft(
    draft_path: Path,
    expected_format: str,
    channel_id: str,
    dna: dict[str, Any],
    status: dict[str, Any],
    art_plain: str,
    run_slug: str,
    warnings_out: list[str] | None = None,
) -> tuple[list[str], dict[str, Any], int]:
    style_cfg = dna.get("voice_and_style") or {}
    persona_cfg = dna.get("positioning", {}).get("author_persona") or {}
    fp_pronoun = (persona_cfg.get("first_person_pronoun") or "tôi").strip().lower()
    stream_cfg = (dna.get("dual_video_streams") or {}).get(expected_format) or {}

    label = f"{draft_path.parent.name}/{draft_path.name}" if draft_path.parent.name in ("long", "short") else draft_path.name
    plan = json.loads(draft_path.read_text(encoding="utf-8"))
    scenes = plan.get("scenes") or []
    narration_raw = (plan.get("narration_text") or "").strip()
    if scenes and not narration_raw:
        narration_raw = "\n\n".join((sc.get("narration") or "").strip() for sc in scenes if sc.get("narration"))

    narration_clean, _, _ = sanitize_narration_and_extract_highlights(narration_raw)
    script_words = len(narration_clean.split())
    low_narr = narration_clean.casefold()
    sc_issues: list[str] = []

    if (plan.get("channel_id") or "").strip() != channel_id:
        sc_issues.append(f"[{label}] Trường 'channel_id' phải đặt là '{channel_id}'.")

    actual_fmt = (plan.get("video_format") or expected_format).strip().lower()
    if actual_fmt != expected_format:
        sc_issues.append(f"[{label}] Trường 'video_format' phải đặt là '{expected_format}' (hiện tại: '{actual_fmt}').")

    expected_voice = style_cfg.get("voice", "Thanh Bình")
    actual_voice = (plan.get("voice") or expected_voice).strip()
    if actual_voice != expected_voice:
        sc_issues.append(f"[{label}] Giọng đọc ('{actual_voice}') lệch khỏi giọng định danh ('{expected_voice}').")

    default_min, default_max = (550, 1600) if expected_format == "long_16x9" else (195, 320)
    wc_cfg = stream_cfg.get("target_word_count") or {}
    wc_min = int(wc_cfg.get("min", default_min))
    wc_max = int(wc_cfg.get("max", default_max))
    if script_words < 40:
        sc_issues.append(
            f"[{label}] Lời bình quá ngắn hoặc rỗng ({script_words} từ < 40 từ tối thiểu chống lỗi file)."
        )
    elif script_words < wc_min or script_words > wc_max:
        if warnings_out is not None:
            warnings_out.append(
                f"[{label}] Độ dài lời bình ({script_words} từ) nằm ngoài mốc tham khảo {expected_format} ({wc_min}–{wc_max} từ) — bỏ qua chặn cứng theo quy tắc Content-First Duration."
            )

    if persona_cfg.get("require_first_person_stance"):
        if not re.search(rf"(?<!\w){re.escape(fp_pronoun)}(?!\w)", low_narr, flags=re.UNICODE):
            sc_issues.append(f"[{label}] Thiếu đại từ nhân xưng '{fp_pronoun}' thể hiện góc nhìn của Vũ.")

    titles = [str(t).strip() for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else [])) if str(t).strip()]
    if len(titles) < 2:
        sc_issues.append(f"[{label}] Cần tối thiểu 2–3 phương án tiêu đề (`title_options`).")

    video_desc = (plan.get("video_description") or "").strip()
    caption_txt = (plan.get("caption") or "").strip()
    effective_desc = video_desc or caption_txt
    if len(effective_desc) < 60:
        sc_issues.append(
            f"[{label}] Thiếu mô tả video (`video_description` hoặc `caption` phải >= 60 ký tự để sẵn sàng xuất bản)."
        )

    from youtube_metadata import audit_youtube_metadata

    yt_meta = audit_youtube_metadata(plan, label_prefix=label)
    sc_issues.extend(yt_meta["hard_errors"])
    if warnings_out is not None:
        warnings_out.extend(yt_meta["warnings"])

    thumb_cfg = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    thumb_hl = str(thumb_cfg.get("headline") or "").strip()
    if not thumb_hl:
        sc_issues.append(
            f"[{label}] Thiếu thiết kế chữ Thumbnail (`thumbnail.headline`, gợi ý kèm `highlight_metric` & `kicker`)."
        )
    elif len(thumb_hl.split()) > 9:
        sc_issues.append(
            f"[{label}] Chữ trên Thumbnail (`thumbnail.headline`) quá dài ({len(thumb_hl.split())} từ > 9 từ). Hãy cô đọng còn 3–6 từ sắc gọn."
        )

    thumb_blob = " ".join(
        str(thumb_cfg.get(k) or "") for k in ("kicker", "highlight_metric", "headline", "subline")
    ).lower()
    for pat, msg in PRESS_IMPERSONATION_PATTERNS_VI:
        if re.search(pat, f"{low_narr} {' '.join(titles).lower()} {effective_desc.lower()} {thumb_blob}", flags=re.IGNORECASE | re.UNICODE):
            sc_issues.append(f"[{label}] Vi phạm quy tắc chống mạo danh báo chí ({msg}).")

    sc_cliches = [c for c in style_cfg.get("forbidden_ai_cliches", []) if c.lower() in low_narr]
    if sc_cliches:
        sc_issues.append(f"[{label}] Dính cụm văn mẫu AI bị cấm: {sc_cliches}.")

    ed_sc_issues = audit_vietnamese_editorial_quality(narration_raw, titles, plan.get("callouts") or [])
    for iss in ed_sc_issues:
        sc_issues.append(f"[{label}] {iss}")

    plan_arch = (plan.get("narrative_archetype") or "").strip()
    last_arch = status.get("narrative_rotation", {}).get("last_used_archetype", "")
    if not plan_arch or plan_arch not in NARRATIVE_ARCHETYPES:
        sc_issues.append(f"[{label}] Thiếu hoặc sai `narrative_archetype`.")
    elif last_arch and plan_arch == last_arch:
        sc_issues.append(
            f"[{label}] Lặp kiểu mạch kể '{plan_arch}' của tập liền trước; đổi sang '{status['narrative_rotation']['recommended_next_archetype']}'."
        )

    from project_isolation import is_same_episode_slug

    curr_tri = word_trigrams(narration_clean)
    for prev in status["recent_productions"]:
        if is_same_episode_slug(str(prev.get("run_slug") or ""), run_slug):
            continue
        prev_tri = word_trigrams(prev.get("narration_text") or "")
        if curr_tri and prev_tri:
            sim = len(curr_tri & prev_tri) / max(1, len(curr_tri | prev_tri))
            if sim > 0.32:
                sc_issues.append(f"[{label}] Trùng cấu trúc cao ({sim*100:.1f}% > 32%) với tập cũ '{prev['run_slug']}'.")

    min_scenes = int(stream_cfg.get("min_scenes", 9 if expected_format == "long_16x9" else 5))
    if len(scenes) < 1:
        sc_issues.append(f"[{label}] Thiếu danh sách phân cảnh `scenes[]` cho định dạng {expected_format}.")
    else:
        if len(scenes) < min_scenes and warnings_out is not None:
            warnings_out.append(
                f"[{label}] Số phân cảnh `scenes[]` ({len(scenes)}) ít hơn mốc tham khảo {expected_format} ({min_scenes}) — chấp nhận theo quy tắc Content-First Duration."
            )
        for idx, sc in enumerate(scenes, 1):
            has_vis_plan = bool(
                (sc.get("visual_intent") or "").strip()
                or any((sh.get("visual_verified") or sh.get("visual_query") or "").strip() for sh in (sc.get("shots") or []))
            )
            if not has_vis_plan:
                sc_issues.append(f"[{label}] Scene #{idx} chưa ghi `visual_intent`.")

    if not (plan.get("pinned_comment") or "").strip():
        sc_issues.append(f"[{label}] Thiếu `pinned_comment` kích hoạt bình luận hai chiều.")

    # Independence check vs editorial_article.md
    indep_note = ""
    if art_plain and narration_clean:
        art_tri = word_trigrams(art_plain)
        containment = len(art_tri & curr_tri) / max(1, len(curr_tri))
        max_cont = 0.55 if expected_format == "long_16x9" else 0.58
        indep_note = f" | overlap_vs_article={containment*100:.1f}%"
        if containment > max_cont:
            sc_issues.append(
                f"[{label}] Chép lặp quá nhiều từ bài viết ({containment*100:.0f}% > {max_cont*100:.0f}%). "
                f"Hãy viết bằng văn nói dẫn chuyện độc lập!"
            )

    burst = compute_script_burstiness(narration_clean)
    forensic = compute_forensic_grounding(narration_clean)
    check_row = {
        "target": f"{label} ({expected_format})",
        "passed": len(sc_issues) == 0,
        "detail": (
            f"{script_words}w | {len(scenes)} scenes | CV={burst['burstiness_cv']:.2f} | "
            f"units={forensic['countable_unit_count']} | bridges={forensic['spoken_bridge_count']}{indep_note}"
        ),
    }
    return sc_issues, check_row, script_words


def audit_stage1_draft(run_dir: Path, channel_id: str = "goc_nhin_vu") -> dict[str, Any]:
    os.environ["SVP_CHANNEL"] = channel_id
    dna = load_channel_dna(channel_id)
    conn = get_conn(channel_id)
    backfill_existing_runs(conn, channel_id)
    status = get_status_payload(conn, channel_id)

    dual_cfg = dna.get("dual_output_spec") or {}
    style_cfg = dna.get("voice_and_style") or {}
    persona_cfg = dna.get("positioning", {}).get("author_persona") or {}
    fp_pronoun = (persona_cfg.get("first_person_pronoun") or "tôi").strip().lower()

    article_name = dual_cfg.get("article_filename") or "editorial_article.md"
    article_path = run_dir / article_name
    brief_path = run_dir / "vu_brief.json"

    violations: list[str] = []
    warnings: list[str] = []
    checks: list[dict[str, Any]] = []

    if not brief_path.exists():
        warnings.append("Chưa có file 'vu_brief.json' lưu nguyên văn ý gốc của Vũ.")
    elif persona_cfg.get("preserve_user_seed_thesis"):
        try:
            brief_d = json.loads(brief_path.read_text(encoding="utf-8"))
            seed_thesis = str(brief_d.get("vu_raw_thesis") or "").strip()
            if seed_thesis and article_path.exists():
                art_tmp = _strip_markdown_for_audit(article_path.read_text(encoding="utf-8")).casefold()
                _vi_sw = {"của", "và", "các", "những", "trong", "cho", "với", "này", "khi", "một", "là", "có", "không", "được", "tôi", "bạn", "nhưng", "vì", "nên", "thì", "mà", "để", "từ", "đến", "trên", "dưới", "về", "ra", "vào"}
                toks = list(dict.fromkeys(t for t in re.findall(r"[0-9a-zA-ZÀ-ỹ]{3,}", seed_thesis.lower()) if t not in _vi_sw))
                if len(toks) >= 5:
                    cov = sum(1 for t in toks if t in art_tmp) / len(toks)
                    if cov < 0.15:
                        violations.append(
                            f"Bài viết lệch khỏi luận điểm gốc của Vũ (`vu_raw_thesis`, độ phủ từ khóa {cov*100:.0f}% < 15%)."
                        )
        except Exception:
            pass

    # Part A: Standalone Commentary Article
    art_plain = ""
    art_words = 0
    if not article_path.exists():
        violations.append(f"Thiếu bài viết bình luận độc lập '{article_name}' trong `{run_dir}`.")
        checks.append({"target": article_name, "passed": False, "detail": "Missing file"})
    else:
        raw_md = article_path.read_text(encoding="utf-8")
        art_plain = _strip_markdown_for_audit(raw_md)
        art_words = len(re.findall(r"\w+", art_plain))
        art_min = int((dual_cfg.get("article_word_count") or {}).get("min", 650))
        art_max = int((dual_cfg.get("article_word_count") or {}).get("max", 1250))
        art_issues: list[str] = []

        if art_words < 150:
            art_issues.append(f"Bài viết '{article_name}' quá ngắn hoặc rỗng ({art_words} từ < 150 từ tối thiểu chống lỗi file).")
        elif art_words < art_min or art_words > art_max:
            warnings.append(
                f"Bài viết '{article_name}' dài {art_words} từ (mốc tham khảo: {art_min}–{art_max} từ) — bỏ qua chặn cứng theo quy tắc Content-First Duration."
            )

        low_art = art_plain.casefold()
        if persona_cfg.get("require_first_person_stance"):
            if not re.search(rf"(?<!\w){re.escape(fp_pronoun)}(?!\w)", low_art, flags=re.UNICODE):
                art_issues.append(f"Bài viết '{article_name}' thiếu ngôi xưng cá nhân '{fp_pronoun}'.")

        art_cliches = [c for c in style_cfg.get("forbidden_ai_cliches", []) if c.lower() in low_art]
        if art_cliches:
            art_issues.append(f"Bài viết '{article_name}' dính cụm sáo rỗng AI bị cấm: {art_cliches}.")
        for pat, msg in PRESS_IMPERSONATION_PATTERNS_VI:
            if re.search(pat, low_art, flags=re.IGNORECASE | re.UNICODE):
                art_issues.append(f"Bài viết '{article_name}' vi phạm chống mạo danh báo chí ({msg}).")
        art_banned = [p for p in POLICY_BANNED_PHRASES if p in low_art]
        if art_banned:
            art_issues.append(f"Bài viết '{article_name}' chứa từ khóa nhạy cảm bị chặn: {art_banned}.")

        ed_art_issues = audit_vietnamese_editorial_quality(art_plain, [], [])
        for iss in ed_art_issues:
            if any(skip_kw in iss for skip_kw in ("ký tự đánh dấu lạ", "không có dấu phẩy nghỉ hơi", "quá dài (")):
                continue
            art_issues.append(f"[{article_name}] {iss}")

        paras = [p.strip() for p in re.split(r"\n\s*\n", art_plain) if p.strip()]
        if len(paras) < 4:
            art_issues.append(f"Bài viết '{article_name}' chia đoạn quá đặc ({len(paras)} đoạn < 4 đoạn tối thiểu).")

        violations.extend(art_issues)
        checks.append(
            {
                "target": article_name,
                "passed": len(art_issues) == 0,
                "detail": f"{art_words} words | {len(paras)} paragraphs",
            }
        )

    # Part B: Dual Video Streams (`long/` 16:9 + `short/` 9:16) or single legacy root `script_draft.json`
    long_draft = (
        (run_dir / "long" / "script_draft.json")
        if (run_dir / "long" / "script_draft.json").exists()
        else (run_dir / "long" / "script_plan.json")
    )
    short_draft = (
        (run_dir / "short" / "script_draft.json")
        if (run_dir / "short" / "script_draft.json").exists()
        else (run_dir / "short" / "script_plan.json")
    )
    root_draft = (
        (run_dir / "script_draft.json")
        if (run_dir / "script_draft.json").exists()
        else (run_dir / "script_plan.json")
    )

    dual_enabled = bool(dual_cfg.get("dual_video_streams_enabled", False))
    long_words = 0
    short_words = 0

    if long_draft.exists() or short_draft.exists() or (dual_enabled and not root_draft.exists()):
        if long_draft.exists():
            l_iss, l_chk, long_words = _audit_single_script_draft(
                long_draft, "long_16x9", channel_id, dna, status, art_plain, run_dir.name, warnings_out=warnings
            )
            violations.extend(l_iss)
            checks.append(l_chk)
        else:
            violations.append(f"Thiếu kịch bản luồng Video Dài 16:9 (`long/script_draft.json`) trong `{run_dir}`.")
            checks.append({"target": "long/script_draft.json (long_16x9)", "passed": False, "detail": "Missing file"})

        if short_draft.exists():
            s_iss, s_chk, short_words = _audit_single_script_draft(
                short_draft, "short_9x16", channel_id, dna, status, art_plain, run_dir.name, warnings_out=warnings
            )
            violations.extend(s_iss)
            checks.append(s_chk)
        else:
            violations.append(f"Thiếu kịch bản luồng Short Cut 9:16 (`short/script_draft.json`) trong `{run_dir}`.")
            checks.append({"target": "short/script_draft.json (short_9x16)", "passed": False, "detail": "Missing file"})
    elif root_draft.exists():
        s_iss, s_chk, short_words = _audit_single_script_draft(
            root_draft, "short_9x16", channel_id, dna, status, art_plain, run_dir.name, warnings_out=warnings
        )
        violations.extend(s_iss)
        checks.append(s_chk)
    else:
        violations.append(f"Thiếu bản thảo kịch bản video trong `{run_dir}`.")
        checks.append({"target": "script_draft", "passed": False, "detail": "Missing file"})

    comp_policy = dna.get("compliance_policy") if isinstance(dna.get("compliance_policy"), dict) else {}
    if bool(comp_policy.get("require_script_review_before_render", False)):
        from compliance_guard import validate_script_review_report

        sr_res = validate_script_review_report(run_dir, run_dir)
        if not sr_res["passed"]:
            violations.append(f"[Independent Script Review Gate] {sr_res['reason']}")
            checks.append({"target": "script_review_report.md", "passed": False, "detail": sr_res["reason"]})
        else:
            checks.append(
                {
                    "target": "script_review_report.md",
                    "passed": True,
                    "detail": f"PASSED ({Path(sr_res['path']).name})",
                }
            )

    passed = len(violations) == 0
    report = {
        "stage": "stage_1_pre_approval_audit",
        "channel_id": channel_id,
        "run_dir": str(run_dir.resolve()),
        "passed": passed,
        "article_words": art_words,
        "long_script_words": long_words,
        "short_script_words": short_words,
        "violations": violations,
        "warnings": warnings,
        "checks": checks,
    }
    (run_dir / "draft_audit_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    color = "green" if passed else "red"
    console.print(
        Panel(
            f"Trạng thái Bước 1: [bold {color}]{'PASSED — SẴN SÀNG TRÌNH VŨ DUYỆT (BÀI VIẾT + VIDEO DÀI + SHORT CUT)' if passed else 'BLOCKED — CẦN CHỈNH LẠI BẢN THẢO'}[/bold {color}]\n"
            + "\n".join(
                f"{'[green]✔[/green]' if c['passed'] else '[red]✖[/red]'} [bold]{c['target']}[/bold]: {c['detail']}"
                for c in checks
            )
            + ("\n\n" + "\n".join(f"[red]• {v}[/red]" for v in violations) if violations else "")
            + ("\n" + "\n".join(f"[yellow]⚠ {w}[/yellow]" for w in warnings) if warnings else ""),
            title=f"Góc Nhìn Của Vũ — Stage 1 Dual-Stream Draft Gate ({run_dir.name})",
        )
    )
    return report


def verify_stage2_package(run_dir: Path) -> dict[str, Any]:
    is_dual = (run_dir / "long").exists() or (run_dir / "short").exists()
    if is_dual:
        required_files = [
            ("vu_brief.json", "Hồ sơ ý gốc của Vũ"),
            ("editorial_article.md", "Bài viết bình luận độc lập (FB/Threads/Substack)"),
            ("long/script_plan.json", "[Video Dài 16:9] Kịch bản khóa Hình-Tiếng"),
            ("long/compliance_report.json", "[Video Dài 16:9] Biên bản pháp lý YPP"),
            ("long/final_long_16x9.mp4", "[Video Dài 16:9] MP4 ngang 1920x1080"),
            ("long/thumbnail_16x9.jpg", "[Video Dài 16:9] Thumbnail 1280x720 (<2MB)"),
            ("long/post_package.md", "[Video Dài 16:9] Tiêu đề, mô tả & ghim"),
            ("long/capcut_result.json", "[Video Dài 16:9] Dự án CapCut 16:9"),
            ("short/script_plan.json", "[Short Cut 9:16] Kịch bản khóa Hình-Tiếng"),
            ("short/compliance_report.json", "[Short Cut 9:16] Biên bản pháp lý YPP"),
            ("short/final_short.mp4", "[Short Cut 9:16] MP4 dọc 1080x1920"),
            ("short/thumbnail_9x16.jpg", "[Short Cut 9:16] Thumbnail 1080x1920"),
            ("short/post_package.md", "[Short Cut 9:16] Tiêu đề, mô tả & ghim"),
            ("short/capcut_result.json", "[Short Cut 9:16] Dự án CapCut 9:16"),
        ]
    else:
        required_files = [
            ("vu_brief.json", "Hồ sơ ý gốc của Vũ"),
            ("editorial_article.md", "Bài viết bình luận độc lập (FB/Threads/Substack)"),
            ("script_plan.json", "Kịch bản phân cảnh khóa Hình-Tiếng"),
            ("compliance_report.json", "Biên bản kiểm duyệt pháp lý YPP & NĐ 147"),
            ("voiceover.mp3", "Giọng đọc VieNeu 48kHz"),
            ("final_short.mp4", "Video dọc 9:16 hoàn chỉnh"),
            ("thumbnail_9x16.jpg", "Thumbnail 1080x1920"),
            ("post_package.md", "Gói tiêu đề, mô tả, hashtags & bình luận ghim"),
            ("capcut_result.json", "Kết quả triển khai dự án CapCut Desktop"),
        ]

    rows: list[dict[str, Any]] = []
    missing: list[str] = []

    tbl = Table(title=f"Nghiệm Thu Gói Xuất Bản Đa Luồng — Góc Nhìn Của Vũ ({run_dir.name})")
    tbl.add_column("Hạng mục", style="cyan")
    tbl.add_column("File", style="yellow")
    tbl.add_column("Trạng thái", style="bold")
    tbl.add_column("Thông số", justify="right")

    for fname, desc in required_files:
        fpath = run_dir / fname
        exists = fpath.exists() and fpath.stat().st_size > 0
        detail = "-"
        if not exists:
            missing.append(fname)
        else:
            if fname.endswith((".mp4", ".mp3")):
                dur = probe_duration_safe(fpath)
                size_mb = fpath.stat().st_size / (1024 * 1024)
                detail = f"{dur:.1f}s ({size_mb:.2f} MB)"
            elif fname.endswith((".jpg", ".jpeg", ".png")):
                from PIL import Image

                size_kb = fpath.stat().st_size / 1024.0
                with Image.open(fpath) as im:
                    iw, ih = im.size
                detail = f"{iw}x{ih} ({size_kb:.0f} KB)"
                if fname.endswith("thumbnail_16x9.jpg") and fpath.stat().st_size > 2_000_000:
                    missing.append(f"{fname} (>2MB YouTube limit)")
                    exists = False
            elif fname.endswith(".md"):
                wc = len(re.findall(r"\w+", fpath.read_text(encoding="utf-8")))
                detail = f"{wc} từ"
            elif fname.endswith("compliance_report.json"):
                rep = json.loads(fpath.read_text(encoding="utf-8"))
                detail = f"Safety {rep.get('safety_score')}/100 ({'PASSED' if rep.get('passed') else 'BLOCKED'})"
            elif fname.endswith("capcut_result.json"):
                cc = json.loads(fpath.read_text(encoding="utf-8"))
                detail = "Deployed" if cc.get("success") else "Failed"
            else:
                detail = f"{fpath.stat().st_size} B"
        tbl.add_row(desc, fname, "[green]OK[/green]" if exists else "[red]MISSING[/red]", detail)
        rows.append({"file": fname, "description": desc, "exists": exists, "detail": detail})

    from project_isolation import audit_project_source_isolation

    plan_files = [
        run_dir / p
        for p in (("long/script_plan.json", "short/script_plan.json") if is_dual else ("script_plan.json",))
        if (run_dir / p).exists()
    ]
    for pf in plan_files:
        try:
            iso = audit_project_source_isolation(json.loads(pf.read_text(encoding="utf-8")), pf)
            rel_pf = str(pf.relative_to(run_dir))
            if not iso["passed"]:
                missing.append(f"{rel_pf} (vi phạm cách ly dự án: {iso['foreign_sources_count']} nguồn ngoại lai, {iso['reused_sources_count']} nguồn trùng)")
            tbl.add_row(
                "Cách ly nguồn B-roll (Zero Cross-Project)",
                rel_pf,
                "[green]OK[/green]" if iso["passed"] else "[red]VIOLATION[/red]",
                f"foreign={iso['foreign_sources_count']}, reused={iso['reused_sources_count']}",
            )
            rows.append({"file": rel_pf, "description": "Project Source Isolation", "exists": iso["passed"], "detail": f"foreign={iso['foreign_sources_count']}"})
        except Exception as exc:
            missing.append(f"{pf.name} (lỗi kiểm tra cách ly: {exc})")

    console.print(tbl)
    return {"passed": len(missing) == 0, "missing": missing, "items": rows}


def cmd_approve_brief(
    run_dir: Path,
    note: str = "",
    *,
    autopilot: bool = False,
    channel_id: str = "goc_nhin_vu",
) -> dict[str, Any]:
    brief_path = run_dir / "vu_brief.json"
    if not brief_path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy '{brief_path}'. Phải chạy `init-brief` và hoàn thành Bước 1 trước khi phê duyệt."
        )
    data = json.loads(brief_path.read_text(encoding="utf-8"))
    if autopilot:
        draft_rep = audit_stage1_draft(run_dir, channel_id=channel_id)
        if not draft_rep.get("passed"):
            raise RuntimeError(
                f"[autopilot approve-brief] BỊ CHẶN: audit-draft chưa đạt ({draft_rep.get('issues') or 'xem báo cáo audit-draft'})."
            )
        from compliance_guard import validate_script_review_report

        sr_res = validate_script_review_report(run_dir, run_dir)
        if not sr_res.get("passed"):
            raise RuntimeError(
                f"[autopilot approve-brief] BỊ CHẶN: script_review_report.md chưa PASSED ({sr_res.get('reason')})."
            )
        data["approved_by"] = "autopilot_ai_gate"
        effective_note = note.strip() or (
            f"Autonomous AI Gate PASSED (audit-draft + script_review_report: {Path(sr_res['path']).name})"
        )
    else:
        data["approved_by"] = "user"
        effective_note = note.strip()

    data["user_approved"] = True
    data["approved_at"] = dt.datetime.now().isoformat()
    if effective_note:
        data["approval_note"] = effective_note
    data["workflow_stage"] = "stage_2_approved"
    brief_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    gate_lbl = "AUTOPILOT AI GATE" if autopilot else "NGƯỜI DÙNG"
    console.print(
        Panel(
            f"[bold green]ĐÃ XÁC NHẬN PHÊ DUYỆT BƯỚC 1 ({gate_lbl}) → MỞ KHÓA BƯỚC 2[/bold green]\n"
            f"• Tập: [yellow]{run_dir.name}[/yellow]\n"
            f"• Người/Cổng duyệt: [cyan]{data['approved_by']}[/cyan]\n"
            f"• Thời điểm: {data['approved_at']}\n"
            + (f"• Ghi chú: {data['approval_note']}" if data.get("approval_note") else ""),
            title="Stage 2 Approved (vu_brief.json)",
        )
    )
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Góc Nhìn Của Vũ — 2-Stage Dual-Stream Commentary Studio")
    parser.add_argument("--channel", default="goc_nhin_vu", help="Channel ID (default: goc_nhin_vu)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-brief", help="Stage 1a: Capture Vu's raw opinion & initialize dual-stream episode folder")
    p_init.add_argument("--topic", required=True, help="Short topic title")
    p_init.add_argument("--vu-thesis", default="", help="Vu's verbatim raw opinion / angle / bullet points")
    p_init.add_argument("--thesis-file", default="", help="Optional text file containing Vu's raw notes")
    p_init.add_argument("--pillar", default="", help="Optional pillar override")
    p_init.add_argument("--hook-angle", default="", help="Optional opening paradox hook")
    p_init.add_argument("--queries", nargs="*", default=[], help="Optional initial English B-roll search queries")
    p_init.add_argument("--slug", default="", help="Optional custom run folder slug")

    p_aud = sub.add_parser("audit-draft", help="Stage 1b: Audit editorial_article.md + long/ + short/ drafts BEFORE Vu's approval")
    p_aud.add_argument("--run-dir", required=True, help="Episode directory path")
    p_aud.add_argument("--strict-exit", action="store_true", help="Exit code 2 if draft audit fails")

    p_ver = sub.add_parser("verify-package", help="Stage 2: Verify complete article + Long 16:9 + Short 9:16 + CapCut package")
    p_ver.add_argument("--run-dir", required=True, help="Episode directory path")
    p_ver.add_argument("--strict-exit", action="store_true", help="Exit code 2 if any deliverable is missing")

    p_app = sub.add_parser("approve-brief", help="Mark vu_brief.json as user-approved to unlock Stage 2 MP4 rendering")
    p_app.add_argument("--run-dir", required=True, help="Episode directory path")
    p_app.add_argument("--note", default="", help="Optional approval note from user")
    p_app.add_argument(
        "--autopilot",
        action="store_true",
        help="Autonomous AI Gate sign-off (only unlocks if audit-draft + script_review_report.md PASSED)",
    )

    args = parser.parse_args()
    if args.cmd == "init-brief":
        thesis_txt = args.vu_thesis.strip()
        if args.thesis_file:
            thesis_txt = Path(args.thesis_file).read_text(encoding="utf-8").strip()
        if not thesis_txt:
            raise ValueError("Must provide --vu-thesis or --thesis-file with Vu's raw opinion.")
        cmd_init_brief(
            channel_id=args.channel.strip(),
            topic=args.topic,
            vu_thesis=thesis_txt,
            pillar=args.pillar,
            hook_angle=args.hook_angle,
            queries=args.queries,
            slug=args.slug,
        )
    elif args.cmd == "audit-draft":
        rep = audit_stage1_draft(Path(args.run_dir).resolve(), channel_id=args.channel.strip())
        if args.strict_exit and not rep["passed"]:
            sys.exit(2)
    elif args.cmd == "verify-package":
        res = verify_stage2_package(Path(args.run_dir).resolve())
        if args.strict_exit and not res["passed"]:
            sys.exit(2)
    elif args.cmd == "approve-brief":
        cmd_approve_brief(
            Path(args.run_dir).resolve(),
            note=args.note,
            autopilot=bool(args.autopilot),
            channel_id=args.channel.strip(),
        )


if __name__ == "__main__":
    main()
