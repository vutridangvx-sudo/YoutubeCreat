#!/usr/bin/env python3
"""
YouTube Packaging & CTR Auditor (`packaging_guard.py`)
Audits Title + Thumbnail synergy, 0.5-second glance readability, anti-duplication,
curiosity gap signals, and A/B diversity across all channels (`vi`, `ja`, `pl`, `en`, `id`).

Does NOT modify or render thumbnails — purely evaluates `script_draft.json` / `script_plan.json`
and integrates into `compliance_guard.py` as an actionable CTR quality gate.
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

# Stopwords excluded when measuring Title <-> Thumbnail content overlap
STOPWORDS: set[str] = {
    # Vietnamese
    "va", "cua", "la", "cac", "nhung", "trong", "voi", "cho", "ve", "khi",
    "tai", "tu", "sau", "truoc", "vi", "sao", "tai sao", "vi sao", "nhu",
    "mot", "hai", "ba", "nguoi", "duoc", "bi", "se", "da", "dang", "lai",
    "cung", "nhieu", "hon", "nhat", "nay", "do", "kia", "de", "den", "ra",
    "vao", "len", "xuong", "khong", "chua", "chi", "ma", "hay", "hoac",
    "theo", "giua", "bang", "qua", "nhung", "thi", "roi", "van", "nen",
    # English
    "the", "and", "of", "to", "in", "is", "are", "was", "were", "a", "an",
    "for", "on", "with", "at", "by", "from", "why", "how", "what", "when",
    "this", "that", "it", "its", "as", "be", "or", "but", "not", "into",
    # Polish
    "i", "w", "z", "na", "do", "sie", "nie", "to", "ze", "od", "po", "za",
    "o", "jak", "dlaczego", "co", "czy", "jest", "sa", "przez", "dla", "nad",
    # German
    "der", "die", "das", "den", "dem", "des", "ein", "eine", "einen", "einem",
    "einer", "und", "oder", "aber", "nicht", "kein", "keine", "mit", "ohne",
    "auf", "aus", "bei", "nach", "von", "vor", "zu", "zum", "zur", "im", "am",
    "um", "fuer", "fur", "ueber", "uber", "warum", "wie", "was", "wenn", "als",
    "ist", "sind", "war", "wird", "werden", "hat", "haben", "sich", "es",
    # Indonesian
    "dan", "yang", "di", "ke", "dari", "ini", "itu", "untuk", "dengan",
    "pada", "adalah", "tidak", "kenapa", "mengapa", "bagaimana", "apa",
}

CURIOSITY_SIGNALS_RE = re.compile(
    r"(?:\?|？|"
    r"\bvì sao\b|\btại sao\b|\bnghịch lý\b|\bcái bẫy\b|\bbẫy\b|\blời nguyền\b|"
    r"\bsự thật\b|\bbí mật\b|\bmặt trái\b|\btrả giá\b|\bsụp đổ\b|\bthất bại\b|"
    r"\bngược đời\b|\bkhông ai\b|\bẩn sau\b|\bcú sốc\b|\bchết yểu\b|\bmất trắng\b|"
    r"\bđánh đổi\b|\bảo giác\b|\bnguy cơ\b|\bđảo chiều\b|\bthâu tóm\b|"
    r"\bwhy\b|\btrap\b|\bparadox\b|\bcurse\b|\bsecret\b|\bcollapse\b|\bhidden\b|\btruth\b|"
    r"\bdlaczego\b|\bpułapk\w*\b|\bparadoks\w*\b|\bupad\w*\b|\bsekret\w*\b|\bprawd\w*\b|\bklątw\w*\b|\bciemna strona\b|"
    r"\bkenapa\b|\bmengapa\b|\bjebakan\b|\brahasia\b|\bruntuh\b|\bfakta\b|"
    r"なぜ|理由|罠|呪い|崩壊|真実|逆転|裏側|秘密|大赤字|破綻|消えた|誤算|"
    r"왜|이유|함정|역설|반전|비밀|진실|착각|법칙|심리)",
    flags=re.IGNORECASE | re.UNICODE,
)

BORING_OPENER_RE = re.compile(
    r"^\s*(?:phân tích về|tìm hiểu về|tổng quan về|giới thiệu về|video này|"
    r"cùng tìm hiểu|hãy cùng xem|bài phân tích|review về|"
    r"thất bại tất yếu của|sự sụp đổ tất yếu của|"
    r"analysis of|overview of|introduction to|in this video|"
    r"analiza\s+dotycząca|wprowadzenie do|przegląd)",
    flags=re.IGNORECASE | re.UNICODE,
)

SPOILER_OR_ACADEMIC_TITLE_RE = re.compile(
    r"(?:\bthất bại tất yếu\b|\bsụp đổ tất yếu\b|\bkết cục tất yếu\b|"
    r"\bcanh bạc hệ sinh thái\b|\bmô hình hệ sinh thái\b|\bbức tranh toàn cảnh\b)",
    flags=re.IGNORECASE | re.UNICODE,
)

FOLDER_LABEL_TITLE_RE = re.compile(
    r"^\s*[^?:!—\-0-9]{2,28}\s+và\s+[^?:!—\-0-9]{2,32}\s*$",
    flags=re.IGNORECASE | re.UNICODE,
)

GENERIC_KICKER_RE = re.compile(
    r"^(?:góc nhìn kinh doanh|góc nhìn của vũ|giải phẫu kinh tế|phân tích kinh tế|"
    r"phân tích|bình luận|chuyện kinh doanh|kinh tế học|kiến thức|"
    r"地図でわかる|経済解説|分析|geopolityka|ekonomia)$",
    flags=re.IGNORECASE | re.UNICODE,
)

CJK_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]")


def _has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def _strip_accents(text: str) -> str:
    s = unicodedata.normalize("NFD", text or "")
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    return s.replace("đ", "d").replace("Đ", "D")


def _extract_content_tokens(text: str) -> set[str]:
    """Extract normalized meaningful tokens for Latin (VI/PL/EN/ID) and CJK (JA)."""
    raw = (text or "").strip()
    if not raw:
        return set()

    tokens: set[str] = set()
    # Numbers with optional units (40%, 175倍, 500, 38, $5.259, 1.8億)
    for num in re.findall(r"[$€£¥₫]?\d+(?:[.,]\d+)?%?", raw):
        tokens.add(num.lower())

    if _has_cjk(raw):
        # Extract Kanji runs (2+ chars) and Katakana runs (2+ chars)
        for chunk in re.findall(r"[\u4e00-\u9fff]{2,}|[\u30a0-\u30ff]{2,}", raw):
            tokens.add(chunk)
        # Also keep bigrams for longer kanji compounds to catch partial reuse
        for chunk in re.findall(r"[\u4e00-\u9fff]{3,}", raw):
            for i in range(len(chunk) - 1):
                tokens.add(chunk[i : i + 2])
    else:
        norm = _strip_accents(raw.lower())
        for w in re.findall(r"[a-z0-9]+", norm):
            if len(w) >= 2 and w not in STOPWORDS:
                tokens.add(w)
    return tokens


def _extract_numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+(?:[.,]\d+)?%?", text or ""))


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _count_text_load(text: str) -> tuple[int, str]:
    """Return (count, unit_label): chars for CJK, words for Latin."""
    clean = (text or "").strip()
    if not clean:
        return 0, "từ"
    if _has_cjk(clean):
        no_space = re.sub(r"\s+", "", clean)
        return len(no_space), "ký tự"
    return len(clean.split()), "từ"


def audit_packaging(
    plan: dict[str, Any],
    *,
    label_prefix: str = "",
    plan_path: Path | None = None,
) -> dict[str, Any]:
    """
    Audit Title + Thumbnail packaging quality (CTR heuristics, anti-duplication,
    0.5-second glance budget, front-loading, curiosity gap, and A/B diversity).

    Returns:
      {
        "score": int (0..100),
        "grade": "A" | "B" | "C" | "D",
        "warnings": list[str],
        "suggestions": list[str],
        "stats": dict[str, Any],
      }
    """
    prefix = f"[{label_prefix}] " if label_prefix else ""
    warnings: list[str] = []
    suggestions: list[str] = []
    score = 100

    video_format = str(plan.get("video_format") or "long_16x9").strip().lower()
    is_long = video_format == "long_16x9"

    titles = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    thumb_cfg = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    kicker = str(thumb_cfg.get("kicker") or thumb_cfg.get("sub_badge") or "").strip()
    metric = str(thumb_cfg.get("highlight_metric") or "").strip()
    headline = str(thumb_cfg.get("headline") or "").strip()
    subline = str(thumb_cfg.get("subline") or "").strip()

    # Core thumbnail copy (what actually fights for attention with the Title)
    thumb_core_text = " ".join(x for x in (metric, headline) if x).strip()
    thumb_all_text = " ".join(x for x in (kicker, metric, headline, subline) if x).strip()
    thumb_core_tokens = _extract_content_tokens(thumb_core_text)
    thumb_numbers = _extract_numbers(thumb_core_text)

    active_slots = sum(1 for x in (kicker, metric, headline, subline) if x)
    total_load, load_unit = _count_text_load(thumb_all_text)
    core_load, _ = _count_text_load(thumb_core_text)
    is_cjk_thumb = _has_cjk(thumb_all_text)

    # 1. Thumbnail 0.5-Second Glance & Clutter Budget
    if not thumb_core_text:
        warnings.append(
            f"{prefix}Thumbnail chưa khai báo chữ cốt lõi (`highlight_metric` / `headline`) — không thể đo độ bổ trợ với Tiêu đề."
        )
        score -= 15
    else:
        if subline:
            if is_long:
                warnings.append(
                    f"{prefix}Thumbnail 16:9 đang gắn `subline` ('{subline[:42]}') — ở cỡ mobile feed (~160px) dòng phụ này mờ khó đọc và tạo cảm giác slide PowerPoint."
                )
                suggestions.append("Bỏ hẳn `thumbnail.subline` trên ảnh bìa 16:9; dồn sức nặng vào ảnh nền + tối đa 2–3 tầng chữ lớn.")
            else:
                warnings.append(
                    f"{prefix}Thumbnail 9:16 (Shorts) đang gắn `subline` ('{subline[:42]}') — dễ bị xén 2 mép trên thẻ kênh và bị UI tên kênh/tiêu đề đè kín trên điện thoại."
                )
                suggestions.append("Bỏ hẳn `thumbnail.subline` trên ảnh bìa 9:16; giữ tối đa 3–4 từ tương phản gắt nằm gọn trong vùng 1/3 giữa khung hình.")
            score -= 10

        if active_slots >= 4:
            warnings.append(
                f"{prefix}Thumbnail đang có {active_slots} tầng chữ cùng lúc (kicker + metric + headline + subline) — dễ gây rối mắt trong 0,5 giây đầu."
            )
            suggestions.append("Giữ tối đa 2–3 cụm chữ trên ảnh bìa (ví dụ: Nhãn chủ đề ngắn + Con số vàng + Chữ chốt kết cục sốc).")
            score -= 8

        if kicker and GENERIC_KICKER_RE.match(kicker):
            warnings.append(
                f"{prefix}`thumbnail.kicker` ('{kicker}') là nhãn chuyên mục chung chung, không tạo thêm tò mò — tốn diện tích thị giác."
            )
            suggestions.append("Đổi `kicker` thành tên chủ thể cụ thể (VD: 'SAO MICHELIN', 'VINFAST') hoặc để trống để khung hình thoáng hơn.")
            score -= 4

        max_total_budget = 22 if is_cjk_thumb else 9
        if total_load > max_total_budget:
            warnings.append(
                f"{prefix}Tổng lượng chữ toàn ảnh bìa quá dày ({total_load} {load_unit} > {max_total_budget} {load_unit}) — vi phạm nguyên tắc đọc trong 0,5 giây trên di động."
            )
            suggestions.append(
                f"Cắt gọn tổng chữ ảnh bìa xuống mức vàng ({'8–16 ký tự' if is_cjk_thumb else '3–6 từ'}) để tăng cỡ chữ và giữ khoảng thở cho hình nền."
            )
            score -= 12

    # 1b. Forbidden Angle Brackets `<` `>` in Thumbnail Copy + Anti-Red-Overload Brief Check + Aspect Ratio Audit
    if re.search(r"[<>]", thumb_all_text):
        warnings.append(
            f"{prefix}Thumbnail chứa dấu ngoặc nhọn `<` hoặc `>` ('{thumb_all_text[:40]}') — nên thay bằng `≥`, `≤`, `+` hoặc chữ để đồng bộ quy chuẩn YouTube."
        )
        score -= 8

    bg_brief_low = str(thumb_cfg.get("bg_image_brief") or "").strip().lower()
    if bg_brief_low and re.search(
        r"(?:glowing\s+red|neon\s+red|red\s+ring|crimson\s+glow|red\s+laser|red\s+warning\s+light|vòng\s+tròn\s+đỏ|đèn\s+đỏ\s+rực|tia\s+đỏ)",
        bg_brief_low,
    ):
        warnings.append(
            f"{prefix}`thumbnail.bg_image_brief` đang yêu cầu hiệu ứng phát sáng/vòng tròn đỏ AI ('{bg_brief_low[:58]}...') — vi phạm quy tắc tiết chế màu đỏ 75/20/5 (dùng ánh sáng tự nhiên + tông Xanh Navy/Vàng Đồng điềm tĩnh)."
        )
        score -= 8

    sec_hex_low = str(thumb_cfg.get("secondary_color") or "").strip().lower()
    if sec_hex_low in ("#ff0000", "#e60012", "#ff1111"):
        warnings.append(
            f"{prefix}`thumbnail.secondary_color` đang dùng đỏ tươi chói `{sec_hex_low}` — hãy chuyển sang Xanh Steel/Navy (`#38BDF8`/`#1D4E89`) hoặc Vàng Đồng (`#F0BD4F`) theo quy tắc 75/20/5."
        )
        score -= 8

    right_ov = thumb_cfg.get("right_overlay") if isinstance(thumb_cfg.get("right_overlay"), dict) else {}
    ro_mode = str(right_ov.get("mode") or "").strip().lower()
    if ro_mode in ("crash_arrow", "vertical_banner_crash") or re.search(
        r"(?:stock\s+crash\s+arrow|zigzag\s+red\s+arrow|downward\s+red\s+arrow\s+on\s+glass)",
        bg_brief_low,
    ):
        warnings.append(
            f"{prefix}Thumbnail dùng mũi tên chứng khoán đỏ gấp khúc (`right_overlay.mode='{ro_mode or 'crash_arrow'}'`) — mô-típ stock tài chính đại trà làm chai lì thị giác (CTR thực tế chỉ ~1,0% trên ep01 Credit Suisse)."
        )
        suggestions.append(
            "Bỏ `crash_arrow`; thay bằng ảnh chụp bối cảnh đời thực tràn khung (tiền mặt/hóa đơn/cửa hàng thật như ep08 đạt 4,1% CTR) hoặc con dấu biên tập cụ thể."
        )
        score -= 12

    bg_aspect_issue = ""
    raw_bg_path = str(thumb_cfg.get("bg_image_path") or "").strip()
    if raw_bg_path:
        cand_bg = Path(raw_bg_path)
        if not cand_bg.is_absolute() and plan_path is not None:
            cand_bg = (plan_path.parent / cand_bg).resolve()
        if cand_bg.exists() and cand_bg.is_file():
            try:
                from PIL import Image

                with Image.open(cand_bg) as _bim:
                    bw, bh = _bim.size
                if not is_long and bw > bh * 0.80:
                    bg_aspect_issue = f"landscape_on_short:{bw}x{bh}"
                    warnings.append(
                        f"{prefix}Thumbnail 9:16 đang dùng ảnh nền ngang (`{cand_bg.name}` {bw}x{bh}) — sẽ làm cắt cụt chủ thể 2 bên và phóng đại mờ vỡ. Hãy dùng ảnh nền dọc nguyên bản `9:16` (`width < height`, chuẩn `1080x1920`)."
                    )
                    suggestions.append(
                        "Tạo ảnh nền dọc `9:16` (`1080x1920`) riêng cho Short thay vì cắt dọc từ ảnh ngang `16:9`."
                    )
                    score -= 18
                elif not is_long and bh < 1000:
                    bg_aspect_issue = f"low_res_short:{bw}x{bh}"
                    warnings.append(
                        f"{prefix}Ảnh nền Thumbnail 9:16 (`{cand_bg.name}` {bw}x{bh}) có chiều cao thấp (< 1000px) — dễ bị mềm/vỡ nét trên màn hình điện thoại Full HD."
                    )
                    score -= 10
                elif is_long and bh > bw * 1.05:
                    bg_aspect_issue = f"portrait_on_long:{bw}x{bh}"
                    warnings.append(
                        f"{prefix}Thumbnail 16:9 đang trỏ vào ảnh dọc (`{cand_bg.name}` {bw}x{bh}) — dễ cắt mất đầu/chân chủ thể."
                    )
                    score -= 14
                elif is_long and str(plan.get("channel_id") or "").strip().lower() not in (
                    "kosmos_nauka_pl",
                    "kosmos_wissen_de",
                ):
                    import numpy as np

                    with Image.open(cand_bg) as _bim_rgb:
                        _small = _bim_rgb.convert("RGB").resize((160, 90))
                        _arr = np.asarray(_small, dtype=np.float32)
                        _left_luma = float(_arr[:, :64, :].mean())
                        _left_std = float(_arr[:, :64, :].std())
                    if _left_luma < 13.5 and _left_std < 16.0:
                        bg_aspect_issue = f"pitch_black_left_void:{_left_luma:.1f}"
                        warnings.append(
                            f"{prefix}Ảnh nền Thumbnail 16:9 (`{cand_bg.name}`) bị đen đặc 40% nửa trái (luma={_left_luma:.1f}) — chìm nghỉm trên giao diện YouTube Dark Mode."
                        )
                        suggestions.append(
                            "Dùng ảnh bối cảnh đời thực sáng rõ tràn toàn khung (full-bleed candid scene như ep08) và để lớp scrim tự nhiên của `thumbnail_builder.py` đỡ chữ."
                        )
                        score -= 8
            except Exception:
                pass

    # 2. Title <-> Thumbnail Complementarity (Anti-Duplication / Anti-Spoiler)
    max_overlap = 0.0
    overlapping_titles: list[dict[str, Any]] = []
    title_reports: list[dict[str, Any]] = []

    for idx, t in enumerate(titles, 1):
        t_tokens = _extract_content_tokens(t)
        t_is_cjk = _has_cjk(t)
        overlap_ratio = 0.0
        shared_toks: list[str] = []
        if thumb_core_tokens:
            shared = thumb_core_tokens & t_tokens
            shared_toks = sorted(shared)
            overlap_ratio = len(shared) / max(1, len(thumb_core_tokens))

        # Substring check (e.g. exact headline pasted inside title)
        hl_norm = _strip_accents(headline.lower())
        t_norm = _strip_accents(t.lower())
        exact_hl_in_title = bool(hl_norm and len(hl_norm) >= 8 and hl_norm in t_norm)

        # Shared shock number check
        shared_nums = sorted(thumb_numbers & _extract_numbers(t))

        max_overlap = max(max_overlap, overlap_ratio)

        # Title craft checks
        front_window = t[:22] if t_is_cjk else t[:42]
        has_curiosity = bool(CURIOSITY_SIGNALS_RE.search(t))
        has_boring_opener = bool(BORING_OPENER_RE.search(t))
        front_has_hook = bool(
            CURIOSITY_SIGNALS_RE.search(front_window)
            or re.search(r"\d", front_window)
            or ":" in front_window
            or "—" in front_window
        )
        ideal_len_max = 46 if t_is_cjk else 68
        ideal_len_min = 16 if t_is_cjk else 32
        len_ok = ideal_len_min <= len(t) <= ideal_len_max

        title_reports.append(
            {
                "index": idx,
                "title": t,
                "length": len(t),
                "overlap_with_thumb": round(overlap_ratio, 3),
                "shared_tokens": shared_toks,
                "shared_numbers": shared_nums,
                "exact_headline_repeat": exact_hl_in_title,
                "has_curiosity_signal": has_curiosity,
                "front_loaded": front_has_hook,
                "boring_opener": has_boring_opener,
                "ideal_mobile_length": len_ok,
            }
        )

        if exact_hl_in_title or overlap_ratio >= 0.55:
            overlapping_titles.append({"index": idx, "ratio": overlap_ratio, "shared": shared_toks})
        elif overlap_ratio >= 0.40 and shared_nums:
            overlapping_titles.append({"index": idx, "ratio": overlap_ratio, "shared": shared_toks})

        if has_boring_opener:
            warnings.append(
                f"{prefix}Tiêu đề #{idx} mở đầu kiểu thuyết trình thụ động hoặc lộ sạch kết quả ('{t[:38]}...') — triệt tiêu sự tò mò ngay ngoài rạp."
            )
            score -= 12

        if SPOILER_OR_ACADEMIC_TITLE_RE.search(t):
            warnings.append(
                f"{prefix}Tiêu đề #{idx} mắc lỗi 'khai hết kết quả ngoài rạp' hoặc từ ngữ sách vở ('{t[:48]}') — giảm mạnh CTR trên kênh mới."
            )
            suggestions.append("Đổi 'Thất bại tất yếu / Canh bạc hệ sinh thái' sang câu hỏi nghịch lý hoặc con số sát sườn chưa lộ đáp án.")
            score -= 18

        if FOLDER_LABEL_TITLE_RE.match(t) and not has_curiosity:
            warnings.append(
                f"{prefix}Tiêu đề #{idx} đặt tên như nhãn thư mục lưu file ('{t}') — không có con số, không nghịch lý, không đánh vào túi tiền người xem."
            )
            score -= 25

    if overlapping_titles:
        idxs = ", ".join(f"#{x['index']} ({int(x['ratio']*100)}%)" for x in overlapping_titles)
        warnings.append(
            f"{prefix}Tiêu đề lặp lại nội dung trên Thumbnail ({idxs}) — lãng phí 50% diện tích kích thích tò mò và dễ làm lộ kết cục."
        )
        suggestions.append(
            "Tách rõ 2 vai: Thumbnail giữ Con số/Kết cục gây sốc (VD: '40% ĐÓNG CỬA'), còn Tiêu đề đặt câu hỏi 'Vì sao?' / gọi tên cơ chế ẩn (VD: 'Lời nguyền danh tiếng khiến nhiều bếp trưởng xin trả sao')."
        )
        score -= min(20, 8 * len(overlapping_titles))

    if titles:
        curiosity_count = sum(1 for r in title_reports if r["has_curiosity_signal"])
        if curiosity_count == 0:
            warnings.append(
                f"{prefix}Chưa có tiêu đề nào trong `title_options` chứa móc tò mò / nghịch lý / câu hỏi mở — nguy cơ CTR thấp trên tệp khán giả lạnh (Browse/Home)."
            )
            suggestions.append("Ít nhất 2/3 tiêu đề A/B nên tạo khoảng trống tò mò (Curiosity Gap) thay vì chỉ mô tả lại chủ đề.")
            score -= 12

    # 3. A/B Diversity Check across `title_options`
    max_ab_sim = 0.0
    clone_pairs: list[tuple[int, int, float]] = []
    if len(titles) >= 2:
        t_tok_list = [_extract_content_tokens(t) for t in titles]
        for i in range(len(t_tok_list)):
            for j in range(i + 1, len(t_tok_list)):
                sim = _jaccard(t_tok_list[i], t_tok_list[j])
                max_ab_sim = max(max_ab_sim, sim)
                if sim >= 0.62:
                    clone_pairs.append((i + 1, j + 1, sim))
        if clone_pairs:
            pairs_str = ", ".join(f"#{a}-#{b} ({int(s*100)}%)" for a, b, s in clone_pairs)
            warnings.append(
                f"{prefix}Các phương án tiêu đề A/B quá giống nhau ({pairs_str}) — chưa khai thác đủ góc tâm lý khác nhau để test CTR."
            )
            suggestions.append(
                "Tách 3 phương án tiêu đề theo 3 góc riêng biệt: (1) Nghịch lý/Câu hỏi tò mò, (2) Cơ chế ẩn/Con số thực chứng, (3) Trực diện/Phản biện định kiến."
            )
            score -= 8

    # 4. Market-Native Template Fit & A/B/C Visual Diversity Check
    channel_id = str(plan.get("channel_id") or "").strip().lower()
    explicit_tmpl = str(thumb_cfg.get("template") or "").strip().lower()
    market_recommended: dict[str, str] = {
        "goc_nhin_vu": "vi_vivid_impact",
        "hokai_keizai_jp": "ja_jouhou_bold",
        "map_keizai_jp": "ja_jouhou_bold",
        "otonano_tomoshibi_jp": "ja_roudoku_senior",
        "mapa_ekonomii_pl": "pl_sticky_map",
        "rozsadny_portfel_pl": "pl_yellow_bar",
        "kosmos_nauka_pl": "cosmic_awe_top",
        "kosmos_wissen_de": "cosmic_awe_top",
    }
    rec_tmpl = market_recommended.get(channel_id, "")
    if is_long and explicit_tmpl == "cinematic_drama" and rec_tmpl:
        suggestions.append(
            f"Kênh `{channel_id}` có template bản địa hóa CTR cao `{rec_tmpl}` — nên bỏ gán cứng `cinematic_drama` để tránh trùng khuôn scrim đen + hộp đỏ."
        )

    t_variants = plan.get("thumbnail_variants")
    if isinstance(t_variants, list) and len(t_variants) >= 2:
        v_tmpls = [str((v or {}).get("template") or "").strip().lower() for v in t_variants if isinstance(v, dict)]
        non_empty = [vt for vt in v_tmpls if vt]
        if len(non_empty) >= 2 and len(set(non_empty)) < len(non_empty):
            warnings.append(
                f"{prefix}`thumbnail_variants` có các biến thể trùng cùng một `template` ({', '.join(non_empty)}) — làm giảm hiệu quả YouTube Test & Compare."
            )
            suggestions.append("Mỗi biến thể A/B/C phải dùng một archetype thị giác khác hẳn nhau (VD: mẫu bản địa hóa kênh + `black_strip_callout` + `editorial_dossier` / `split_versus`).")
            score -= 6

    # 5. Click-to-Hook Grounding (Thumbnail numbers/claims MUST exist in narration) & Short Description Sync
    scenes = plan.get("scenes") if isinstance(plan.get("scenes"), list) else []
    full_narration = " ".join(
        str(sc.get("narration") or "").strip()
        for sc in scenes
        if isinstance(sc, dict)
    ).strip()
    ungrounded_thumb_nums: list[str] = []
    if full_narration and thumb_all_text:
        narr_nums = _extract_numbers(full_narration)
        narr_norm = _strip_accents(full_narration.lower())
        all_thumb_nums = _extract_numbers(thumb_all_text)
        for num in sorted(all_thumb_nums):
            # Normalize decimal separators (0.43 vs 0,43) and strip trailing %
            num_base = num.rstrip("%")
            variants = {
                num,
                num_base,
                num_base.replace(".", ","),
                num_base.replace(",", "."),
                num_base.replace(".", ""),
                num_base.replace(",", ""),
            }
            if not any(v and (v in narr_nums or v in narr_norm) for v in variants):
                ungrounded_thumb_nums.append(num)
        if ungrounded_thumb_nums:
            warnings.append(
                f"{prefix}Click-to-Hook Mismatch: Con số trên Thumbnail ({', '.join(ungrounded_thumb_nums)}) KHÔNG xuất hiện trong lời đọc `narration` — gây gãy kỳ vọng người xem và tụt giữ chân ngay đầu video."
            )
            suggestions.append(
                "Đảm bảo 100% con số/tuyên bố giật gân trên Thumbnail phải được đọc rõ trong kịch bản (ưu tiên trong 15 giây đầu)."
            )
            score -= min(18, 10 * len(ungrounded_thumb_nums))

    short_desc_mismatch = False
    long_desc_mismatch = False
    title_typo_issues: list[str] = []

    # Check common Vietnamese proper-noun capitalization mistakes in titles (e.g. "Việt nam")
    PROPER_NOUN_TYPO_RE = re.compile(
        r"\b(?:Việt nam|việt nam|việt Nam|Hà nội|hà nội|Sài gòn|sài gòn|Đông á|Đông nam á)\b"
    )
    for idx, t in enumerate(titles, 1):
        m_typo = PROPER_NOUN_TYPO_RE.search(t)
        if m_typo:
            title_typo_issues.append(f"#{idx}: '{m_typo.group(0)}'")
    if title_typo_issues:
        warnings.append(
            f"{prefix}Lỗi viết hoa tên riêng trong Tiêu đề ({', '.join(title_typo_issues)}) — gây ấn tượng cẩu thả ngay ngoài trang chủ."
        )
        suggestions.append("Viết hoa chuẩn 100% tên riêng (VD: 'Việt Nam', 'Hà Nội', 'Sài Gòn', 'Đông Á').")
        score -= 8

    vdesc = str(plan.get("video_description") or "")
    hashtags_joined = " ".join(str(h) for h in (plan.get("hashtags") or []))
    if not is_long:
        # Catch long-form chapter timestamps (>= 03:00) accidentally pasted into a Short
        ts_matches = re.findall(r"(?m)^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\b", vdesc)
        for h_s, m_s, s_s in ts_matches:
            total_sec = (int(h_s) * 3600 if h_s else 0) + int(m_s) * 60 + int(s_s)
            if total_sec >= 180:
                short_desc_mismatch = True
                break
        if short_desc_mismatch:
            warnings.append(
                f"{prefix}Lỗi lệch pha Siêu dữ liệu Short: `video_description` chứa mốc chapter >= 03:00 (có thể dán nhầm mục lục của bản Video Dài sang bản Short)."
            )
            suggestions.append(
                "Đồng bộ 100% `video_description` của Short theo đúng nội dung thực có trong clip (bỏ mục lục bản dài)."
            )
            score -= 15
    else:
        # Reverse check: catch Short description / #Shorts accidentally pasted into a Long 16:9 video
        if re.search(r"(?i)#shorts?\b|chưa đầy\s+[12]\s+phút|trong\s+(?:60|90)\s+giây", vdesc + " " + hashtags_joined):
            long_desc_mismatch = True
            warnings.append(
                f"{prefix}Lỗi lệch pha Siêu dữ liệu Video Dài 16:9: Mô tả hoặc hashtag đang dính '#Shorts' / câu dẫn của bản ngắn ('chưa đầy 2 phút') — làm loạn thuật toán phân phối."
            )
            suggestions.append("Xóa sạch '#Shorts' và văn bản của bản ngắn khỏi `video_description` của Video Dài 16:9.")
            score -= 15
        if vdesc and not re.search(r"(?m)^\s*0?0:00\b", vdesc):
            warnings.append(
                f"{prefix}Video Dài 16:9 thiếu mục lục chia chương (Chapters bắt đầu từ `00:00`) trong `video_description`."
            )
            suggestions.append("Bổ sung tối thiểu 5 mốc thời gian Chapters thực tế bắt đầu từ `00:00` vào phần Mô tả.")
            score -= 8

    score = max(0, min(100, score))
    grade = "A" if score >= 85 else ("B" if score >= 70 else ("C" if score >= 55 else "D"))

    return {
        "score": score,
        "grade": grade,
        "warnings": warnings,
        "suggestions": suggestions,
        "stats": {
            "video_format": video_format,
            "thumb_active_slots": active_slots,
            "thumb_total_load": total_load,
            "thumb_core_load": core_load,
            "thumb_load_unit": load_unit,
            "thumb_has_subline": bool(subline),
            "max_title_thumb_overlap": round(max_overlap, 3),
            "overlapping_title_count": len(overlapping_titles),
            "max_ab_title_similarity": round(max_ab_sim, 3),
            "ungrounded_thumb_numbers": ungrounded_thumb_nums,
            "short_desc_chapter_mismatch": short_desc_mismatch,
            "long_desc_short_leak": long_desc_mismatch,
            "title_typo_issues": title_typo_issues,
            "bg_aspect_issue": bg_aspect_issue,
            "titles_audited": title_reports,
        },
    }


def _print_human_report(plan_path: Path, res: dict[str, Any]) -> None:
    st = res["stats"]
    print(f"=== PACKAGING CTR AUDIT: {plan_path.name} ===")
    print(
        f"Score: {res['score']}/100 (Grade {res['grade']}) | "
        f"Thumb load: {st['thumb_total_load']} {st['thumb_load_unit']} ({st['thumb_active_slots']} slots) | "
        f"Max Title<->Thumb overlap: {int(st['max_title_thumb_overlap'] * 100)}% | "
        f"Max A/B sim: {int(st['max_ab_title_similarity'] * 100)}%"
    )
    print("\n--- Title Breakdown ---")
    for r in st["titles_audited"]:
        flags = []
        if r["exact_headline_repeat"] or r["overlap_with_thumb"] >= 0.55:
            flags.append(f"OVERLAP={int(r['overlap_with_thumb']*100)}%")
        elif r["overlap_with_thumb"] > 0:
            flags.append(f"overlap={int(r['overlap_with_thumb']*100)}%")
        if r["has_curiosity_signal"]:
            flags.append("curiosity:OK")
        else:
            flags.append("curiosity:LOW")
        if r["front_loaded"]:
            flags.append("front:OK")
        if r["boring_opener"]:
            flags.append("BORING_OPENER")
        print(f"  #{r['index']} ({r['length']}ch) [{', '.join(flags)}]: {r['title']}")

    if res["warnings"]:
        print("\n--- Warnings ---")
        for w in res["warnings"]:
            print(f"  [!] {w}")
    if res["suggestions"]:
        print("\n--- Actionable Fixes ---")
        for s in res["suggestions"]:
            print(f"  -> {s}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit YouTube Title + Thumbnail Packaging CTR Quality")
    parser.add_argument("--plan", required=True, help="Path to script_draft.json or script_plan.json")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--strict-exit", action="store_true", help="Exit non-zero if packaging score < --min-score or passed is False")
    parser.add_argument("--min-score", type=float, default=80.0, help="Minimum CTR packaging score when --strict-exit is enabled")
    args = parser.parse_args()

    plan_path = Path(args.plan).resolve()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    res = audit_packaging(plan, plan_path=plan_path)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        _print_human_report(plan_path, res)
    if args.strict_exit and (not res.get("passed", True) or float(res.get("score") or 0.0) < float(args.min_score)):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
