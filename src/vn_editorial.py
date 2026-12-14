#!/usr/bin/env python3
"""
Vietnamese Editorial, Prosody & Compound-Aware Subtitle Engine (`vn_editorial.py`)
Fixes 5 critical short-video quality issues:
  1. Strips ALL markdown/stray symbols (*, _, #, ~, `, |, bullets) BEFORE TTS so `sea_g2p`
     never reads '*' aloud as "sao" and subtitles never display raw '*54%*'.
  2. Normalizes Vietnamese Unicode NFC, punctuation spacing, and sentence length checks.
  3. Injects subtle, natural `vndub` reading-director tags ([trầm ngâm nhẹ], [ngạc nhiên nhẹ],
     paragraph breaks) when raw text lacks prosody cues so narration never sounds robotic.
  4. Splits subtitles strictly at clause punctuation (.,?!:;,) FIRST and protects Vietnamese
     2-3 syllable compound words & proper nouns ("Ba Lan", "gánh nặng", "tái vũ trang", "châu Âu")
     so subtitles NEVER break mid-compound or leave 1-word orphan flashes.
  5. Highlights full multi-word phrases + numbers cleanly in ASS without false single-syllable hits.
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any

# Protected multi-syllable Vietnamese compounds & proper names that must NEVER be split across 2 subtitle cues
PROTECTED_PHRASES_VI: set[str] = {
    # Địa danh & tổ chức
    "việt nam", "ba lan", "châu âu", "đông âu", "tây âu", "bắc âu", "trung đông",
    "biển đỏ", "biển đen", "bắc cực", "hoa kỳ", "liên xô", "anh quốc", "hàn quốc",
    "triều tiên", "nhật bản", "đài loan", "ấn độ", "quốc hội", "không quân", "hải quân",
    "lục quân", "hoàng gia", "liên minh", "bộ trưởng", "ngoại trưởng", "thủ tướng", "tổng thống",
    # Quân sự - Địa chính trị - Hậu cần
    "thỏa thuận", "sản xuất", "hàng nghìn", "hàng trăm", "thiết bị", "trinh sát",
    "không người lái", "hợp tác", "kỹ thuật", "thông thường", "thực tế", "bàn cờ",
    "hậu cần", "quân sự", "bước ngoặt", "thay đổi", "cục diện", "công nghiệp",
    "quốc phòng", "tại sao", "vì sao", "tổng số", "liên doanh", "vũ khí", "trọng điểm",
    "dây chuyền", "lắp ráp", "lãnh thổ", "câu trả lời", "bài toán", "sinh tồn",
    "tầm bắn", "tên lửa", "hành trình", "đạn đạo", "tập kích", "tầm xa", "tầm thấp",
    "nhà xưởng", "nhà máy", "nội địa", "liên tục", "đánh phá", "đứt gãy", "linh kiện",
    "chuỗi cung ứng", "duy nhất", "mật độ", "tiền tuyến", "phân tán", "biên giới",
    "tiêm kích", "chiến đấu", "ban đêm", "kiên cố", "căng lưới", "chống drone",
    "thiết giáp", "nhiệm vụ", "đánh chặn", "mục tiêu", "bay thấp", "quang điện",
    "điện tử", "quang điện tử", "tuy nhiên", "thổi bùng", "tranh cãi", "gay gắt",
    "sản lượng", "sụt giảm", "tăng trưởng", "gánh nặng", "chi phí", "vũ trang",
    "tái vũ trang", "trọng tâm", "chính trị", "địa chính trị", "dịch chuyển",
    "phía đông", "phía tây", "đối thoại", "ngoại giao", "đóng băng", "theo bạn",
    "lá chắn", "chiến thuật", "chiến lược", "tối ưu", "cuộc đua", "tiêu hao",
    "phản pháo", "trận địa", "khẩu đội", "nạp đạn", "tự hành", "liều phóng",
    "cảm tử", "tọa độ", "chống đạn", "thụy điển", "cầu vồng", "pháo kéo",
    "vị trí", "cầm chắc", "cái chết", "đứng yên", "lần ngược", "đường đạn",
    "khóa chặt", "nặng nề", "kỹ sư", "đại bác", "xe tải", "chở gỗ", "đạp phanh",
    "chân chống", "nhả đạn", "chiếc xe", "ngồi kín", "hỏa lực", "kế tiếp",
    "loạt đạn", "dội trúng", "lơ lửng", "thu gọn", "khói trắng", "truy vết",
    "bánh lốp", "bùn lầy", "bánh xích", "truyền thống", "hết thời", "biến mất",
    # Công nghệ - Đời sống
    "nhỏ gọn", "bàn tay", "thổi bay", "nước đọng", "ô tô", "phản lực", "cầm tay",
    "quảng cáo", "tốc độ", "thương mại", "điện tử", "sức gió", "bí mật", "đầu tiên",
    "động cơ", "chổi than", "không chổi than", "ba pha", "siêu tốc", "thay vì",
    "cánh quạt", "thiết kế", "thu nhỏ", "đường kính", "chính vì vậy", "luồng khí",
    "nén chặt", "áp suất", "tập trung", "bụi mịn", "hong khô", "xước sơn",
    "giới hạn", "vật lý", "người bán", "chốt đơn", "thứ nhất", "thứ hai", "tối đa",
    "công suất", "tần số", "đáng tiền", "vệ sinh", "máy tính", "hào nhoáng",
    # Bình luận Kinh tế - Kinh doanh - AI - Đời sống (Góc Nhìn Của Vũ)
    "góc nhìn", "cá nhân", "kinh doanh", "kinh tế", "dòng tiền", "thị trường",
    "doanh nghiệp", "người tiêu dùng", "bất động sản", "thu nhập", "chi tiêu",
    "lạm phát", "lãi suất", "nhân sự", "mặt bằng", "lợi nhuận", "doanh thu",
    "chi phí vốn", "biên lợi nhuận", "mô hình", "thói quen", "mạng xã hội",
    "trí tuệ", "nhân tạo", "trí tuệ nhân tạo", "tự động hóa", "lao động",
    "giáo dục", "ngược đời", "sự thật", "đằng sau", "nguyên nhân", "hệ quả",
    "tài sản", "đảm bảo", "tài sản đảm bảo", "thế chấp", "ngân hàng", "ngân sách",
    "học thuật", "thống kê", "cực kỳ", "rõ nét", "đầu cơ", "kiểm soát",
    "đất đai", "luật đất đai", "bàn giao", "giá nhà", "chịu lãi", "nợ vay",
    "thuế đất", "lũy tiến", "bỏ hoang", "hiệu ứng", "neo giá", "nhà ở xã hội",
    "hạ tầng", "đầu tư công", "trái phiếu", "cổ phiếu", "phân hóa", "tỷ suất sinh",
    "già hóa", "dân số", "khuôn dập", "văn hóa", "giải thưởng", "khoa học",
    "sức mạnh mềm", "giãn dân", "hòa vốn", "thị phần", "lợi thế", "hệ sinh thái",
    "nội lực", "thương trường", "chất lượng", "quy hoạch", "vùng ven", "nhà nước",
    "chính sách", "người mua", "chủ đầu tư", "đại đô thị", "phân lô", "bán nền",
    "cơ sở hạ tầng", "vốn hóa", "thanh khoản", "biến động", "dài hạn", "ngắn hạn",
    "đồng đều", "rốt cuộc", "đột ngột",
}

# Function words / prepositions / conjunctions / adverbs that MUST NEVER sit stranded at the end of a subtitle line
DANGLING_END_WORDS_VI: set[str] = {
    "ở", "là", "và", "của", "cho", "với", "về", "từ", "tại", "trong", "trên", "dưới",
    "cũng", "đang", "sẽ", "đã", "vẫn", "rất", "quá", "hơn", "như", "khi", "nếu", "vì",
    "do", "bởi", "theo", "bằng", "bị", "được", "không", "chẳng", "chưa", "chỉ", "còn",
    "nhưng", "mà", "hay", "hoặc", "nên", "thì", "để", "những", "các", "một", "mọi",
    "từng", "mỗi", "rằng", "tới", "đến", "vào", "ra", "qua", "giữa", "sau", "trước",
    "ngay", "chính", "đều", "lại", "càng", "cùng", "tuy", "dù", "vừa", "phải", "có",
    "cần", "muốn", "nói", "làm", "đi", "ra", "sang", "lên", "xuống", "rồi", "vậy",
    "đây", "kia", "này", "nhiều", "ít", "hàng", "gần", "khoảng", "hơn", "trên", "dưới",
}

CLAUSE_SPLIT_RE = re.compile(r"(?<=[.!?;:,—])\s+")
STRAY_SYMBOLS_RE = re.compile(r"[*_#~`|<>{}\\]+")
VALID_VNDUB_TAG_RE = re.compile(
    r"\[\s*(?:nghỉ|nghi|pause|vui|hào hứng|buồn|trầm ngâm|sợ|hồi hộp|giận|gấp gáp|thì thầm|ngạc nhiên|dịu dàng|cười|thở dài|hắng giọng|giọng [^\]]+)[^\]]*\]",
    re.IGNORECASE,
)


def sanitize_narration_and_extract_highlights(
    raw_text: str, explicit_highlights: list[str] | None = None
) -> tuple[str, str, list[str]]:
    """
    Returns:
      - clean_plain_text: 100% clean Vietnamese prose (zero '*', zero director tags, normalized spacing)
      - directed_tts_text: Clean Vietnamese prose WITH natural vndub prosody/pause tags (zero '*')
      - highlight_phrases: Deduplicated list of multi-word/key terms to highlight in gold on ASS subtitles
    """
    text = unicodedata.normalize("NFC", raw_text or "").strip()

    # 1. Harvest any *starred* phrases before removing asterisks forever
    extracted: list[str] = [h.strip() for h in (explicit_highlights or []) if h and h.strip()]
    for m in re.finditer(r"\*+([^*]+?)\*+", text):
        cand = m.group(1).strip(" ,.;:!?\"'()[]")
        if cand:
            extracted.append(cand)

    # 2. Protect valid vndub reading tags, strip invalid brackets & all markdown symbols (*, _, #, etc.)
    saved_tags: list[str] = []

    def _save_tag(match: re.Match) -> str:
        idx = len(saved_tags)
        saved_tags.append(match.group(0))
        return f" \x01VTAG{idx}\x02 "

    tagged = VALID_VNDUB_TAG_RE.sub(_save_tag, text)
    # Remove any leftover unknown [tags] and all stray symbols (*, #, _, ~, `, etc.)
    tagged = re.sub(r"\[[^\]]*\]", " ", tagged)
    tagged = STRAY_SYMBOLS_RE.sub("", tagged)
    tagged = tagged.replace("•", " ")

    # Normalize Vietnamese punctuation spacing (preserve paragraph breaks \n\n)
    paragraphs: list[str] = []
    for raw_para in re.split(r"\n\s*\n", tagged):
        p = re.sub(r"[ \t\r\n]+", " ", raw_para).strip()
        if not p:
            continue
        p = re.sub(r"\s+([,.;:?!%])", r"\1", p)
        p = re.sub(r"([,;:?!])(?=[^\s\d\"'”’)])", r"\1 ", p)
        p = re.sub(r"\.(?=[^\s\d.,\"'”’)])", ". ", p)
        def _heal_compound_comma(m: re.Match) -> str:
            w1, w2 = m.group(1), m.group(2)
            if f"{w1.lower()} {w2.lower()}" in PROTECTED_PHRASES_VI:
                return f"{w1} {w2}"
            return m.group(0)
        p = re.sub(r"\b([^\W\d_]+),\s+([^\W\d_]+)\b", _heal_compound_comma, p, flags=re.UNICODE)
        p = re.sub(r"\s{2,}", " ", p).strip()
        paragraphs.append(p)

    restored_paras: list[str] = []
    plain_paras: list[str] = []
    for p in paragraphs:
        plain_p = re.sub(r"\s*\x01VTAG\d+\x02\s*", " ", p)
        plain_p = re.sub(r"\s+([,.;:?!%])", r"\1", plain_p)
        plain_p = re.sub(r"\s{2,}", " ", plain_p).strip()
        if plain_p:
            plain_paras.append(plain_p)

        dir_p = p
        for idx, orig_tag in enumerate(saved_tags):
            dir_p = dir_p.replace(f"\x01VTAG{idx}\x02", orig_tag)
        dir_p = re.sub(r"\s+([,.;:?!%])", r"\1", dir_p)
        dir_p = re.sub(r"\s{2,}", " ", dir_p).strip()
        if dir_p:
            restored_paras.append(dir_p)

    clean_plain = "\n\n".join(plain_paras)
    directed_text = "\n\n".join(restored_paras)

    # 3. If author did not add explicit prosody tags, auto-direct natural storytelling pacing across all paragraphs
    if not saved_tags:
        directed_text = auto_direct_broadcast_prosody(clean_plain)

    # Deduplicate highlight phrases (longest first, ignore 1-char noise)
    seen: set[str] = set()
    final_highlights: list[str] = []
    for h in sorted(extracted, key=lambda x: len(x), reverse=True):
        clean_h = STRAY_SYMBOLS_RE.sub("", h).strip(" ,.;:!?")
        key = clean_h.casefold()
        if len(clean_h) >= 2 and key not in seen:
            seen.add(key)
            final_highlights.append(clean_h)

    return clean_plain, directed_text, final_highlights


_URGENT_ESCALATION_RE = re.compile(
    r"\b(?:bất ngờ|ngóc ngược|lao thẳng|bốc cháy|nổ tung|đứt gãy|sụp đổ|kéo mạnh|mất lực nâng|"
    r"rơi ngay|phóng thoát|cháy rụi|mất lái|vỡ vụn|đâm thẳng|tăng vọt|tăng chóng mặt|kịp bấm)\b",
    re.IGNORECASE,
)
_REVEAL_PIVOT_RE = re.compile(
    r"\b(?:mở hộp đen|nguyên nhân vụ|lại chỉ là|hóa ra|phát hiện ra|sự thật nằm ở|chỉ vì đúng|"
    r"bất ngờ hơn là|nhưng thực tế)\b",
    re.IGNORECASE,
)
_IRONIC_TWIST_RE = re.compile(
    r"^(?:Nhưng điều trớ trêu|Trớ trêu thay|Còn chiếc\b)",
    re.IGNORECASE,
)


def auto_direct_broadcast_prosody(clean_text: str) -> str:
    """
    Directs multi-gear investigative pacing across sentences WITHOUT triggering WSOLA time-stretching
    (`abs(tot_rate - 1.0) < 0.075` at `speed=1.00`, preserving 100% untouched 48kHz neural waveforms):
      - Urgent incident/crash sentences use `[gấp gáp nhẹ]` (`rate=1.04 < 1.075` -> 0% WSOLA,
        `+0.4 dB` presence, `0.825x` tighter inter-sentence cut).
      - Counter-intuitive black-box / forensic reveals get `[ngạc nhiên nhẹ]` (`rate=1.01`, `+0.5 dB`) + `260ms` beat.
      - Twist openers (`Nhưng điều trớ trêu...`) & final punchline use `[trầm ngâm]` (`rate=0.93` -> `abs=0.070 < 0.075`
        -> 0% WSOLA, `-1.0 dB` gravitas, `1.30x` deliberate pause).
      - Flattens `\n\n` paragraph breaks into single-space sentence transitions (`~0.08s` net breath in vndub
        instead of sleepy `0.60s` radio paragraph gaps), so pacing stays brisk naturally without stretching vowels.
    """
    raw_paras = [p.strip() for p in re.split(r"\n\s*\n", clean_text) if p.strip()]
    if not raw_paras:
        return clean_text

    flat_sents: list[tuple[int, str]] = []
    for p_idx, p in enumerate(raw_paras):
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", p) if s.strip()]
        for s in sents:
            flat_sents.append((p_idx, s))

    total_sents = len(flat_sents)
    if total_sents <= 1:
        return clean_text

    # Keep natural paragraph breaks (\n\n) intact so vndub gives clear scene-to-scene breaths,
    # and DO NOT prepend `[hào hứng nhẹ]` (which rushes Thanh Bình & can cause VieNeu to swallow opening words).
    # Short passages / per-scene calls (< 5 sentences) stay 100% pure neural (no `[trầm ngâm]` WORLD dip or WSOLA risk).
    allow_tram_ngam = total_sents >= 5
    para_blocks: list[list[str]] = []
    cur_p = -1
    for idx, (p_idx, sent) in enumerate(flat_sents):
        next_sent = flat_sents[idx + 1][1] if idx + 1 < total_sents else ""
        is_last = idx == total_sents - 1

        tag = ""
        if _REVEAL_PIVOT_RE.search(sent):
            tag = "[ngạc nhiên nhẹ]"

        piece = f"{tag} {sent}".strip() if tag else sent

        if not is_last:
            if _IRONIC_TWIST_RE.search(next_sent):
                piece = f"{piece} [nghỉ 300ms]"
            elif _REVEAL_PIVOT_RE.search(sent):
                piece = f"{piece} [nghỉ 260ms]"
            elif not allow_tram_ngam and "[nghỉ" not in piece.lower():
                piece = f"{piece} [nghỉ 220ms]"

        if p_idx != cur_p:
            para_blocks.append([])
            cur_p = p_idx
        para_blocks[-1].append(piece)

    return "\n\n".join(" ".join(blk) for blk in para_blocks)


_STAT_EMPHASIS_RE = re.compile(
    r"(?:\d+(?:[.,]\d+)?\s*(?:%|phần trăm|tỷ|triệu|nghìn|lần|năm|USD|\$|€)|"
    r"\b(?:tức là|tính ra|đơn giản là vì|sự thật là|con số|nghịch lý|chốt lại)\b)",
    re.IGNORECASE,
)


def inject_documentary_pauses(
    clean_text: str,
    *,
    pause_paragraph_sec: float = 0.45,
    pause_emphasis_sec: float = 0.38,
) -> str:
    """
    Breaks robotic TTS monotony for documentary voiceovers by inserting natural
    breaths (`0.35s - 0.55s`) at paragraph boundaries and right before key metrics
    or punchline sentences (`[nghỉ XXXms]` tags understood by vndub/VieNeu-TTS).
    """
    p_para_ms = int(round(max(0.35, min(0.55, float(pause_paragraph_sec))) * 1000))
    p_emph_ms = int(round(max(0.35, min(0.55, float(pause_emphasis_sec))) * 1000))

    raw_paras = [p.strip() for p in re.split(r"\n\s*\n", clean_text or "") if p.strip()]
    if not raw_paras:
        return clean_text or ""

    out_paras: list[str] = []
    for p_idx, para in enumerate(raw_paras):
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", para) if s.strip()]
        if not sents:
            continue
        rebuilt: list[str] = []
        for s_idx, sent in enumerate(sents):
            next_sent = sents[s_idx + 1] if s_idx + 1 < len(sents) else ""
            piece = sent
            # Insert deliberate breath BEFORE a metric/punchline sentence or closing sentence.
            # IMPORTANT: Never inject `[trầm ngâm]` (rate=0.93) here because combined with speed<1.0
            # it crosses vndub's >=7.5% WSOLA time-stretch threshold and distorts 48kHz neural vocals!
            if next_sent and (
                _STAT_EMPHASIS_RE.search(next_sent)
                or (p_idx == len(raw_paras) - 1 and s_idx + 1 == len(sents) - 1)
            ):
                if "[nghỉ" not in piece.lower():
                    piece = f"{piece} [nghỉ {p_emph_ms}ms]"
            rebuilt.append(piece)

        para_str = " ".join(rebuilt)
        if p_idx < len(raw_paras) - 1 and "[nghỉ" not in para_str[-24:].lower():
            para_str = f"{para_str} [nghỉ {p_para_ms}ms]"
        out_paras.append(para_str)

    return "\n\n".join(out_paras)


def _norm_tok(tok: str) -> str:
    return re.sub(r"[^\wÀ-ỹ]", "", tok, flags=re.UNICODE).casefold()


def _is_capitalized_word(tok: str) -> bool:
    clean = re.sub(r"^[^\wÀ-ỹ]+|[^\wÀ-ỹ]+$", "", tok, flags=re.UNICODE)
    return bool(clean) and clean[0].isupper() and not clean.isdigit()


def group_atomic_vietnamese_tokens(tokens: list[str]) -> list[str]:
    """
    Merges tokens that must NEVER be separated across two subtitle screens:
      - 3-syllable & 2-syllable Vietnamese compounds in PROTECTED_PHRASES_VI
      - Consecutive capitalized proper nouns (e.g. 'Ba Lan', 'Đông Âu', 'Không quân', 'Lynx KF41')
      - Numbers + unit words ('139,6 tỷ Euro', '10,8%', 'năm 2027')
    Unless the previous token already ends with strong punctuation (.,?!:;).
    """
    n = len(tokens)
    atoms: list[str] = []
    i = 0
    punct_end = (",", ".", "?", "!", ":", ";", "—")

    while i < n:
        t0 = tokens[i]
        if t0.endswith(punct_end):
            atoms.append(t0)
            i += 1
            continue

        # Check 3-token compound or 'number + tỷ/triệu/nghìn + unit'
        if i + 2 < n and not tokens[i + 1].endswith(punct_end):
            tri_norm = f"{_norm_tok(t0)} {_norm_tok(tokens[i+1])} {_norm_tok(tokens[i+2])}"
            if tri_norm in PROTECTED_PHRASES_VI:
                atoms.append(f"{t0} {tokens[i+1]} {tokens[i+2]}")
                i += 3
                continue
            if re.search(r"\d", t0) and _norm_tok(tokens[i + 1]) in {"tỷ", "triệu", "nghìn", "ngàn"}:
                atoms.append(f"{t0} {tokens[i+1]} {tokens[i+2]}")
                i += 3
                continue

        # Check 2-token compound, proper noun pair, or 'number + unit'
        if i + 1 < n:
            t1 = tokens[i + 1]
            bi_norm = f"{_norm_tok(t0)} {_norm_tok(t1)}"
            if bi_norm in PROTECTED_PHRASES_VI:
                atoms.append(f"{t0} {t1}")
                i += 2
                continue
            if _is_capitalized_word(t0) and (_is_capitalized_word(t1) or re.search(r"\d", t1)):
                atoms.append(f"{t0} {t1}")
                i += 2
                continue
            if re.search(r"\d", t0) and _norm_tok(t1) in {
                "tỷ", "triệu", "nghìn", "giây", "phút", "giờ", "ngày", "năm",
                "km", "mét", "oát", "euro", "usd", "đồng", "chiếc", "quả", "lần",
            }:
                atoms.append(f"{t0} {t1}")
                i += 2
                continue
            if _norm_tok(t0) in {"năm", "tháng", "ngày", "số", "gấp", "hơn", "trên", "dưới", "tới"} and re.search(r"\d", t1):
                atoms.append(f"{t0} {t1}")
                i += 2
                continue

        atoms.append(t0)
        i += 1

    return atoms


def _syllable_count(text: str) -> int:
    return max(1, len(text.split()))


def _ends_with_dangling_word(atoms: list[str]) -> bool:
    if not atoms:
        return False
    last_tok = atoms[-1].split()[-1]
    if last_tok.endswith((",", ".", "?", "!", ":", ";", "—")):
        return False
    # Never strand a standalone dangling function word (or multi-word atom ending in one)
    return _norm_tok(last_tok) in DANGLING_END_WORDS_VI


def split_clause_into_balanced_chunks(
    clause: str,
    target_syllables: int = 5,
    max_syllables: int = 6,
    max_chars: int = 38,
) -> list[str]:
    """
    Splits a single punctuation-bounded clause into balanced chunks respecting:
      1. Atomic Vietnamese compound words & number+unit pairs
      2. Zero dangling prepositions/conjunctions/adverbs at the end of a cue
      3. Zero 1-2 syllable orphan flashes
      4. Visual line-width cap (`max_chars`)
    """
    raw_tokens = clause.strip().split()
    if not raw_tokens:
        return []
    joined_all = " ".join(raw_tokens)
    if len(raw_tokens) <= max_syllables and len(joined_all) <= max_chars:
        return [joined_all]

    atoms = group_atomic_vietnamese_tokens(raw_tokens)
    total_syl = sum(_syllable_count(a) for a in atoms)
    num_chunks = max(1, round(total_syl / max(3, target_syllables)))
    while math.ceil(total_syl / num_chunks) > max_syllables:
        num_chunks += 1
    while math.ceil(len(joined_all) / num_chunks) > max_chars:
        num_chunks += 1
    ideal_syl = total_syl / num_chunks

    chunks_atoms: list[list[str]] = []
    cur_atoms: list[str] = []
    cur_syl = 0

    for idx, atom in enumerate(atoms):
        a_syl = _syllable_count(atom)
        rem_atoms = atoms[idx + 1 :]
        rem_syl = sum(_syllable_count(x) for x in rem_atoms)
        trial_str = " ".join(cur_atoms + [atom])

        should_break = bool(cur_atoms) and (
            cur_syl + a_syl > max_syllables
            or len(trial_str) > max_chars
            or (cur_syl >= max(3, target_syllables - 2) and cur_syl + a_syl > ideal_syl + 1.2)
        )
        if should_break and (rem_syl + a_syl >= 3):
            # Anti-dangling pullback: if current cue ends with a dangling word ('ở', 'cũng', 'vẫn', 'còn', 'là'...),
            # pull that trailing word into the next cue so lines break at natural phrase boundaries!
            pulled: list[str] = []
            while len(cur_atoms) >= 2 and _ends_with_dangling_word(cur_atoms):
                # Only pull back if remaining current cue keeps >= 2 syllables
                if sum(_syllable_count(x) for x in cur_atoms[:-1]) < 2:
                    break
                pulled.insert(0, cur_atoms.pop())
            chunks_atoms.append(cur_atoms)
            cur_atoms = [*pulled, atom]
            cur_syl = sum(_syllable_count(x) for x in cur_atoms)
            continue

        cur_atoms.append(atom)
        cur_syl += a_syl

    if cur_atoms:
        # Merge tiny trailing orphan (<3 syllables) into previous chunk if it stays within comfortable cap
        if chunks_atoms and cur_syl < 3:
            prev_syl = sum(_syllable_count(x) for x in chunks_atoms[-1])
            merged_str = " ".join([*chunks_atoms[-1], *cur_atoms])
            if prev_syl + cur_syl <= max_syllables + 2 and len(merged_str) <= max_chars + 8:
                chunks_atoms[-1].extend(cur_atoms)
            else:
                chunks_atoms.append(cur_atoms)
        else:
            chunks_atoms.append(cur_atoms)

    # Second pass: fix any remaining dangling cue ending between adjacent chunks
    for i in range(len(chunks_atoms) - 1):
        while len(chunks_atoms[i]) >= 2 and _ends_with_dangling_word(chunks_atoms[i]):
            moved = chunks_atoms[i][-1]
            cand_next = " ".join([moved, *chunks_atoms[i + 1]])
            if (
                sum(_syllable_count(x) for x in chunks_atoms[i][:-1]) >= 2
                and sum(_syllable_count(x) for x in chunks_atoms[i + 1]) + _syllable_count(moved) <= max_syllables + 2
                and len(cand_next) <= max_chars + 8
            ):
                chunks_atoms[i].pop()
                chunks_atoms[i + 1].insert(0, moved)
            else:
                break

    return [" ".join(ca) for ca in chunks_atoms if ca]


def _interpolate_time_in_segments(word_pos: float, segs: list[tuple[float, float, float, float]]) -> float:
    """Maps a cumulative word position onto piecewise-linear timestamps across merged raw SRT blocks."""
    if not segs:
        return 0.0
    for w0, w1, t0, t1 in segs:
        if word_pos <= w1 or segs[-1] == (w0, w1, t0, t1):
            span_w = max(1e-6, w1 - w0)
            frac = max(0.0, min(1.0, (word_pos - w0) / span_w))
            return t0 + frac * max(0.0, t1 - t0)
    return segs[-1][3]


def split_srt_block_smart(
    text: str,
    start: float,
    end: float,
    target_syllables: int = 5,
    max_syllables: int = 6,
    max_chars: int = 38,
    reference_plain_text: str = "",
    time_segments: list[tuple[float, float, float, float]] | None = None,
) -> list[dict[str, Any]]:
    """
    Takes a raw SRT cue block (or a joined multi-block sentence with piecewise `time_segments`)
    and produces clean, symbol-restored, clause-respecting, compound-safe Vietnamese subtitle cues.
    """
    clean = STRAY_SYMBOLS_RE.sub("", unicodedata.normalize("NFC", text or ""))
    clean = re.sub(r"\[[^\]]*\]", " ", clean)
    clean = re.sub(r"\s+([,.;:?!%])", r"\1", clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean or end <= start:
        return []

    clean = restore_display_symbols_for_subtitles(clean, reference_plain_text=reference_plain_text)

    # Split at sentence boundaries (. ! ?) FIRST, then clause punctuation (, ; : —)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", clean) if s.strip()]
    all_chunks: list[str] = []

    for sent in sentences:
        clauses = [c.strip() for c in re.split(r"(?<=[,;:\—])\s+", sent) if c.strip()]
        # Merge consecutive SHORT clauses inside the SAME sentence ONLY if the WHOLE combined clauses fit
        # cleanly within max_syllables & max_chars (never creating "clause A, first-2-words-of-clause-B"!)
        grouped_clauses: list[str] = []
        for cl in clauses:
            if (
                grouped_clauses
                and _syllable_count(grouped_clauses[-1]) + _syllable_count(cl) <= max_syllables
                and len(grouped_clauses[-1]) + 1 + len(cl) <= max_chars
            ):
                grouped_clauses[-1] = f"{grouped_clauses[-1]} {cl}"
            else:
                grouped_clauses.append(cl)

        for cl in grouped_clauses:
            ch = split_clause_into_balanced_chunks(
                cl,
                target_syllables=target_syllables,
                max_syllables=max_syllables,
                max_chars=max_chars,
            )
            for item in ch:
                if (
                    all_chunks
                    and not all_chunks[-1].endswith((".", "!", "?"))
                    and _syllable_count(item) == 1
                    and _syllable_count(all_chunks[-1]) < max_syllables
                    and len(all_chunks[-1]) + 1 + len(item) <= max_chars + 4
                ):
                    all_chunks[-1] = f"{all_chunks[-1]} {item}"
                else:
                    all_chunks.append(item)

    if not all_chunks:
        return []

    # Weight timing by syllable count + slight pause weight on trailing punctuation
    weights: list[float] = []
    for ch in all_chunks:
        w = float(_syllable_count(ch))
        if ch.endswith((".", "?", "!")):
            w += 0.55
        elif ch.endswith((",", ":", ";", "—")):
            w += 0.30
        weights.append(w)

    total_w = sum(weights) or 1.0
    cues: list[dict[str, Any]] = []
    if time_segments:
        total_seg_w = time_segments[-1][1]
        cum_w = 0.0
        for idx, (ch, w) in enumerate(zip(all_chunks, weights)):
            pos_s = (cum_w / total_w) * total_seg_w
            cum_w += w
            pos_e = total_seg_w if idx == len(all_chunks) - 1 else (cum_w / total_w) * total_seg_w
            c_start = start if idx == 0 else _interpolate_time_in_segments(pos_s, time_segments)
            c_end = end if idx == len(all_chunks) - 1 else _interpolate_time_in_segments(pos_e, time_segments)
            cues.append({"start": round(c_start, 3), "end": round(max(c_start + 0.16, c_end), 3), "text": ch})
    else:
        dur = max(0.25, end - start)
        cursor = start
        for idx, (ch, w) in enumerate(zip(all_chunks, weights)):
            c_end = end if idx == len(all_chunks) - 1 else (cursor + dur * (w / total_w))
            cues.append({"start": round(cursor, 3), "end": round(c_end, 3), "text": ch})
            cursor = c_end

    return cues


def escape_ass(s: str) -> str:
    return s.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def format_ass_phrase_highlight(
    cue_text: str,
    highlight_phrases: list[str] | None = None,
    impact_phrases: list[str] | None = None,
    is_long_16x9: bool = False,
) -> str:
    """
    Editorial dual-color subtitle styling:
      - 16:9 Long-Form (Netflix / Vox / CD Media style): Smooth fade-in/out (`\fad(70,50)`),
        warm editorial gold (`&H003BD4FF&`) on key metrics/nouns, zero jarring pop-in.
      - 9:16 Short-Form (Cleo Abram / Spiderum style): Clean punctuation-trimmed cues,
        crisp subtle pop-in (`96% -> 100%`), warm gold highlights.
    """
    clean_cue = STRAY_SYMBOLS_RE.sub("", cue_text or "").strip()
    if not is_long_16x9:
        clean_cue = re.sub(r"[,.;:]+$", "", clean_cue).strip()
    if not clean_cue:
        return ""

    # 0 = white, 1 = editorial gold (#FFD43B -> &H003BD4FF&), 2 = warm coral (#FF7B54 -> &H00547BFF&)
    n = len(clean_cue)
    hl_code = [0] * n

    has_cjk = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]", clean_cue))

    default_impacts = [
        "tập kích", "đứt gãy", "đánh chặn", "tranh cãi gay gắt",
        "đóng băng", "tiêu hao", "sụt giảm", "chui xuống hầm",
    ]
    all_impacts = list({*(impact_phrases or []), *default_impacts})

    for phrase in sorted(all_impacts, key=lambda x: len(x), reverse=True):
        p_clean = STRAY_SYMBOLS_RE.sub("", phrase).strip()
        if len(p_clean) < (2 if has_cjk else 4):
            continue
        pat = (
            re.compile(re.escape(p_clean), re.IGNORECASE | re.UNICODE)
            if has_cjk
            else re.compile(rf"(?<!\w){re.escape(p_clean)}(?!\w)", re.IGNORECASE | re.UNICODE)
        )
        for m in pat.finditer(clean_cue):
            for k in range(m.start(), m.end()):
                hl_code[k] = 2

    for phrase in sorted(highlight_phrases or [], key=lambda x: len(x), reverse=True):
        p_clean = STRAY_SYMBOLS_RE.sub("", phrase).strip()
        if len(p_clean) < 2:
            continue
        pat = (
            re.compile(re.escape(p_clean), re.IGNORECASE | re.UNICODE)
            if has_cjk
            else re.compile(rf"(?<!\w){re.escape(p_clean)}(?!\w)", re.IGNORECASE | re.UNICODE)
        )
        for m in pat.finditer(clean_cue):
            for k in range(m.start(), m.end()):
                hl_code[k] = 1

    # Numbers, currencies & Japanese/metric counters always get Gold priority as one crisp unit
    num_pat = (
        r"(?:[$€£¥₩±]\s*)?\d+(?:[.,]\d+)*(?:兆円|億円|万円|千円|円|年間|年目|年|ヶ月|カ月|か月|週間|日間|時間|%|％|度|秒|分|発|名|門|輪|倍|割|件|社|店|歳|人|本|杯|台|キロ|ミリ|km|mm)?"
        if has_cjk
        else r"(?:[$€£¥₩±]\s*)?\b\d+(?:[.,]\d+)*(?:\s*(?:%|°[CF]?|₫|km²|m²|m³))?"
    )
    for m in re.finditer(num_pat, clean_cue, flags=re.IGNORECASE | re.UNICODE):
        for k in range(m.start(), m.end()):
            hl_code[k] = 1

    out_parts: list[str] = []
    i = 0
    while i < n:
        code = hl_code[i]
        j = i + 1
        while j < n and hl_code[j] == code:
            j += 1
        seg = escape_ass(clean_cue[i:j])
        if code == 1:
            out_parts.append(r"{\c&H003BD4FF&}" + seg + r"{\c&H00FAF8F5&}")
        elif code == 2:
            out_parts.append(r"{\c&H00547BFF&}" + seg + r"{\c&H00FAF8F5&}")
        else:
            out_parts.append(seg)
        i = j

    anim_tag = r"{\fad(70,50)}" if is_long_16x9 else r"{\fscx96\fscy96\t(0,65,\fscx100\fscy100)}"
    return anim_tag + "".join(out_parts)


# Obscure specialist acronyms that confuse general viewers if dropped raw into spoken script without explanation
OBSCURE_JARGON_ACRONYMS: dict[str, str] = {
    "ISR": "trinh sát tình báo",
    "EW": "tác chiến điện tử",
    "ATGM": "tên lửa chống tăng",
    "MANPADS": "tên lửa phòng không vác vai",
    "IFV": "xe chiến đấu bộ binh",
    "APC": "xe thiết giáp chở quân",
    "SEAD": "chế áp phòng không",
    "BVR": "không chiến ngoài tầm nhìn",
    "C4ISR": "hệ thống chỉ huy và trinh sát",
    "SLCM-N": "tên lửa hành trình hạt nhân phóng từ tàu ngầm",
}

# Regex matching alphanumeric model/weapon/chip codes like MQ-9, RQ-4, AGM-88, CH-47, RTX5090, DF-21D
ALPHANUM_CODE_RE = re.compile(r"\b([A-Z]{1,4})-?(\d{1,4})([A-Z])?\b")
KNOWN_PRONOUNCEABLE_PREFIXES = {"SU", "MIG", "WIN", "MAC", "IOS", "COVID", "RAM", "PIN", "TOP"}
_VI_CURRENCY_SCALE = r"(?:(?:nghìn|ngàn|triệu)\s+(?:tỷ|tỉ)|tỷ|tỉ|triệu|nghìn|ngàn)(?!\w)"


def expand_special_symbols_for_tts(directed_text: str) -> str:
    """
    Expands currency signs, percentages, temperature/area symbols, and numeric shorthands
    ONLY for TTS input (`narration_directed.txt`), while keeping crisp compact symbols
    (`$5.259`, `4,93%`, `€139,6 tỷ`, `¥500`, `60 m²`) intact on rendered subtitles!
    """
    txt = directed_text or ""
    num = r"(\d+(?:[.,]\d+)*)"
    scale = rf"(?:\s*({_VI_CURRENCY_SCALE}))?"

    # 1. Currency prefixes attached to numbers: $5.259, $15,3 tỷ, US$500, €139,6 tỷ, CN¥500, ¥10.000, £500
    def _sub_curr(unit_vi: str):
        def _repl(m: re.Match) -> str:
            n_str = m.group(1)
            sc = re.sub(r"\s+", " ", (m.group(2) or "").strip())
            return f"{n_str} {sc} {unit_vi}" if sc else f"{n_str} {unit_vi}"
        return _repl

    txt = re.sub(rf"(?:US\$|\$)\s*{num}{scale}", _sub_curr("đô la"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"€\s*{num}{scale}", _sub_curr("ơ rô"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"(?:CN¥|RMB¥)\s*{num}{scale}", _sub_curr("nhân dân tệ"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"¥\s*{num}{scale}", _sub_curr("yên"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"£\s*{num}{scale}", _sub_curr("bảng Anh"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"₩\s*{num}{scale}", _sub_curr("uôn"), txt, flags=re.IGNORECASE | re.UNICODE)

    # 2. Trailing currency suffixes: 500.000₫, 500.000đ, 5.259$
    txt = re.sub(rf"{num}{scale}\s*\$", _sub_curr("đô la"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}{scale}\s*€", _sub_curr("ơ rô"), txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}{scale}\s*(?:₫|đ)(?!\w)", _sub_curr("đồng"), txt, flags=re.UNICODE)

    # 3. Percentages, temperatures, angles, areas & physical metric units (TTS-only, preserves clean subtitle symbols)
    txt = re.sub(rf"{num}\s*%", r"\1 phần trăm", txt)
    txt = re.sub(rf"{num}\s*°\s*C\b", r"\1 độ xê", txt, flags=re.IGNORECASE)
    txt = re.sub(rf"{num}\s*°\s*F\b", r"\1 độ ép", txt, flags=re.IGNORECASE)
    txt = re.sub(rf"{num}\s*°", r"\1 độ", txt)
    txt = re.sub(rf"{num}\s*km²", r"\1 ki lô mét vuông", txt, flags=re.IGNORECASE)
    txt = re.sub(rf"{num}\s*m²", r"\1 mét vuông", txt, flags=re.IGNORECASE)
    txt = re.sub(rf"{num}\s*m³", r"\1 mét khối", txt, flags=re.IGNORECASE)
    txt = re.sub(rf"{num}\s*kV\b", r"\1 ki lô vôn", txt)
    txt = re.sub(rf"{num}\s*MW\b", r"\1 mê ga oát", txt)
    txt = re.sub(rf"{num}\s*GW\b", r"\1 gi ga oát", txt)
    txt = re.sub(rf"{num}\s*kW\b", r"\1 ki lô oát", txt)
    txt = re.sub(rf"{num}\s*cm\b", r"\1 xen ti mét", txt)
    txt = re.sub(rf"{num}\s*kg\b", r"\1 ki lô gam", txt)
    txt = re.sub(rf"{num}\s*ha\b", r"\1 héc ta", txt)
    # Strictly lowercase 'm' after number -> 'mét' (never touches uppercase model codes like '83M' or 'T-90M'!)
    txt = re.sub(rf"{num}\s*m(?![A-Za-zÀ-ỹ0-9²³])", r"\1 mét", txt)
    txt = re.sub(rf"±\s*{num}", r"cộng trừ \1", txt)
    txt = re.sub(r"\s*&\s*", " và ", txt)
    # Restore known '&' acronyms that have dedicated dictionary entries
    txt = re.sub(r"\bR\s+và\s+D\b", "R&D", txt)
    txt = re.sub(r"\bM\s+và\s+A\b", "M&A", txt)
    txt = re.sub(r"\bF\s+và\s+B\b", "F&B", txt)
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    return txt


def restore_display_symbols_for_subtitles(text: str, reference_plain_text: str = "") -> str:
    """
    Restores compact, broadcast-grade visual symbols (`%`, `$`, `€`, `£`, `¥`, `₩`, `₫`,
    `°C`, `°F`, `km²`, `m²`, `m³`, `±`) on rendered subtitles after `vndub` generates SRT
    from expanded TTS prose (`70 phần trăm` -> `70%`, `300 tỷ đô la` -> `$300 tỷ`).
    """
    txt = text or ""
    ref = reference_plain_text or ""
    num = r"(\d+(?:[.,]\d+)*)"
    scale = rf"(?:\s+({_VI_CURRENCY_SCALE}))?"

    # 1. Percentages: '70 phần trăm' -> '70%', '30 đến 35 phần trăm' -> '30 đến 35%', '0,03 phần trăm' -> '0,03%'
    txt = re.sub(rf"{num}\s+phần\s+trăm\b", r"\1%", txt, flags=re.IGNORECASE | re.UNICODE)

    # 2. Currencies:
    #    - USD: '300 tỷ đô la' -> '$300 tỷ' (or '300 tỷ USD' if reference explicitly wrote 'USD' instead of '$')
    #    - EUR: '139,6 tỷ ơ rô' -> '€139,6 tỷ'
    #    - GBP: '500 bảng Anh' -> '£500'
    #    - JPY / CNY / KRW: '10.000 yên' -> '¥10.000', '500 nhân dân tệ' -> '¥500', '50.000 uôn' -> '₩50.000'
    def _fmt_curr_prefix(sym: str, prefer_usd_suffix: bool = False):
        def _repl(m: re.Match) -> str:
            n_str = m.group(1)
            sc = re.sub(r"\s+", " ", (m.group(2) or "").strip())
            if prefer_usd_suffix:
                return f"{n_str} {sc} USD" if sc else f"{n_str} USD"
            return f"{sym}{n_str} {sc}" if sc else f"{sym}{n_str}"

        return _repl

    ref_uses_usd_not_dollar = bool(re.search(r"\bUSD\b", ref)) and ("$" not in ref)
    txt = re.sub(
        rf"{num}{scale}\s+đô\s+la(?:\s+Mỹ)?\b",
        _fmt_curr_prefix("$", prefer_usd_suffix=ref_uses_usd_not_dollar),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )
    txt = re.sub(
        rf"{num}{scale}\s+(?:ơ\s+rô|ơ-rô)\b",
        _fmt_curr_prefix("€"),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )
    txt = re.sub(
        rf"{num}{scale}\s+bảng\s+Anh\b",
        _fmt_curr_prefix("£"),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )
    txt = re.sub(
        rf"{num}{scale}\s+nhân\s+dân\s+tệ\b",
        _fmt_curr_prefix("CN¥" if "CN¥" in ref else "¥"),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )
    txt = re.sub(
        rf"{num}{scale}\s+yên(?:\s+Nhật)?\b",
        _fmt_curr_prefix("¥"),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )
    txt = re.sub(
        rf"{num}{scale}\s+uôn(?:\s+Hàn\s+Quốc)?\b",
        _fmt_curr_prefix("₩"),
        txt,
        flags=re.IGNORECASE | re.UNICODE,
    )

    # Restore '₫' or 'đ' ONLY for exact numeric values where original reference text used '₫'/'đ'
    if ref and ("₫" in ref or re.search(r"\d\s*đ(?!\w)", ref)):
        for sym_vnd in ("₫", "đ"):
            for m_ref in re.finditer(rf"(\d+(?:[.,]\d+)*(?:\s+{_VI_CURRENCY_SCALE})?)\s*{sym_vnd}(?!\w)", ref):
                num_part = re.escape(m_ref.group(1).strip())
                txt = re.sub(rf"\b{num_part}\s+đồng\b", f"{m_ref.group(1).strip()}{sym_vnd}", txt, flags=re.IGNORECASE)

    # 3. Temperatures, areas, volumes & math symbols
    txt = re.sub(rf"{num}\s+độ\s+xê\b", r"\1°C", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}\s+độ\s+ép\b", r"\1°F", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}\s+ki\s+lô\s+mét\s+vuông\b", r"\1 km²", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}\s+mét\s+vuông\b", r"\1 m²", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"{num}\s+mét\s+khối\b", r"\1 m³", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(rf"\bcộng\s+trừ\s+{num}", r"±\1", txt, flags=re.IGNORECASE | re.UNICODE)
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    return txt.strip()


def build_runtime_pronunciation_dict(
    narration_text: str, base_json_path: Path, out_json_path: Path
) -> Path:
    """
    Combines the curated 3-tier `pronunciation_vi.json` rules with automatic `<en>...</en>`
    letter-spelling generation for any newly encountered alphanumeric weapon/hardware codes
    (e.g. `MQ-9` -> `<en>m q</en> 9`, `AGM-88` -> `<en>a g m</en> 88`, `DF-21D` -> `<en>d f</en> 21 <en>d</en>`)
    while leaving real English words (`Ukraine`, `Berlin`, `NATO`, `Kevlar`, `drone`, `Lynx`, `Starlink`,
    `OpenAI`, `Nvidia`) untouched so `sea_g2p` pronounces them in native English IPA!
    """
    entries: list[dict[str, Any]] = []
    if base_json_path.exists():
        entries = json.loads(base_json_path.read_text(encoding="utf-8"))

    seen_keys = {
        (e["word"] if e.get("match_case", True) else e["word"].lower())
        for e in entries
        if e.get("word")
    }

    clean_sample = re.sub(r"\[[^\]]*\]", " ", narration_text or "")
    for m in ALPHANUM_CODE_RE.finditer(clean_sample):
        full_tok = m.group(0)
        prefix, digits, suffix = m.group(1), m.group(2), m.group(3) or ""
        if full_tok in seen_keys or full_tok.lower() in seen_keys:
            continue
        if prefix.upper() in KNOWN_PRONOUNCEABLE_PREFIXES:
            continue
        letters_spaced = " ".join(prefix.lower())
        reading = f"<en>{letters_spaced}</en> {digits}"
        if suffix:
            reading += f" <en>{suffix.lower()}</en>"
        entries.append({"word": full_tok, "reading": reading, "match_case": True})
        seen_keys.add(full_tok)

    out_json_path.parent.mkdir(parents=True, exist_ok=True)
    out_json_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_json_path


def verify_clean_subtitles(cues: list[dict[str, Any]], ass_content: str) -> None:
    """
    Hard post-render assertion guaranteeing ZERO internal tags (`VTAG`, `<en>`, `<|emotion`),
    ZERO stray asterisks `*`, and ZERO raw markdown ever appear on rendered subtitles.
    """
    forbidden_substrings = ("VTAG", "<en>", "</en>", "<|emotion", "*")
    spelled_symbol_re = re.compile(
        rf"\d+(?:[.,]\d+)*\s+(?:phần\s+trăm|(?:{_VI_CURRENCY_SCALE}\s+)?(?:đô\s+la|ơ\s+rô|độ\s+xê|độ\s+ép|ki\s+lô\s+mét\s+vuông))\b",
        flags=re.IGNORECASE | re.UNICODE,
    )
    for idx, c in enumerate(cues, 1):
        txt = c.get("text") or ""
        for bad in forbidden_substrings:
            if bad in txt:
                raise RuntimeError(f"Subtitle QA Gate blocked leaked token '{bad}' in SRT cue #{idx}: {txt!r}")
        m_sym = spelled_symbol_re.search(txt)
        if m_sym:
            raise RuntimeError(
                f"Subtitle QA Gate blocked spelled-out TTS symbol '{m_sym.group(0)}' in SRT cue #{idx}: {txt!r}. "
                f"Phải hiển thị ký tự (%, $, €, °C, km²) thay vì viết thành chữ!"
            )
    for ln in ass_content.splitlines():
        if ln.startswith("Dialogue:"):
            payload = ln.split(",,", 1)[-1]
            # Strip valid ASS override blocks {...} before checking visible text
            visible = re.sub(r"\{[^}]*\}", "", payload)
            for bad in forbidden_substrings:
                if bad in visible:
                    raise RuntimeError(f"Subtitle QA Gate blocked leaked token '{bad}' in ASS line: {visible!r}")


def compute_script_burstiness(clean_plain: str) -> dict[str, Any]:
    """
    Measures sentence-length variation (Burstiness CV = stdev / mean) and short punchy sentence count.
    Human viral creators (Cleo Abram, Ryan McBeth, Duy Luân) exhibit CV = 0.50–0.70 with >=2 short
    2–8 word punches; monotonous AI scripts exhibit CV = 0.05–0.28 with uniform 22–28 word sentences.
    """
    sentences = [s.strip() for s in re.split(r"[.!?]+", clean_plain or "") if s.strip()]
    lens = [len(s.split()) for s in sentences if len(s.split()) >= 1]
    if not lens:
        return {
            "sentence_count": 0,
            "word_counts": [],
            "min_words": 0,
            "max_words": 0,
            "mean_words": 0.0,
            "stdev_words": 0.0,
            "burstiness_cv": 0.0,
            "short_punch_count": 0,
        }
    mean_w = sum(lens) / len(lens)
    variance = sum((x - mean_w) ** 2 for x in lens) / max(1, len(lens) - 1) if len(lens) > 1 else 0.0
    sd_w = math.sqrt(variance)
    cv = (sd_w / mean_w) if mean_w > 0 else 0.0
    short_punches = sum(1 for x in lens if 2 <= x <= 8)
    return {
        "sentence_count": len(lens),
        "word_counts": lens,
        "min_words": min(lens),
        "max_words": max(lens),
        "mean_words": round(mean_w, 1),
        "stdev_words": round(sd_w, 1),
        "burstiness_cv": round(cv, 2),
        "short_punch_count": short_punches,
    }


MACRO_PLASTIC_PHRASES_VI: list[str] = [
    "bài toán sinh tồn",
    "bàn cờ tỷ đô",
    "bàn cờ hạ tầng",
    "mỏ neo địa tô",
    "phép thử sòng phẳng",
    "phép thử thực địa",
    "bản lĩnh điều phối",
    "chìm trong định phí",
    "sức hấp thụ đô thị",
    "sức hấp thụ dài hạn",
    "thước đo thanh khoản cốt lõi",
    "chìa khóa quyết định",
    "bức tranh toàn cảnh",
    "nút thắt cốt lõi",
    "cú hích chiến lược",
    "cú đảo chiều học thuyết",
    "sức ép tài khóa khổng lồ",
    "gánh nặng chi phí vốn",
    "kỷ luật vận hành thương mại",
    "phần cứng kỳ vĩ",
    "mỏ vàng dịch vụ",
    "mỏ vàng đêm",
    "mỏ tiền dễ hái",
    "ánh đèn sân khấu khép lại",
    "tiếng nhạc khép màn",
    "bức màn nhung khép lại",
    "cú bắt tay chiến lược",
    "cú bắt tay tỷ đô",
    "ván cược sinh tử",
    "cỗ máy in tiền",
    "cơn địa chấn địa chính trị",
    "sổ cái triệu tỷ",
    "kinh tế học bên trong lòng chảo",
    "gã khổng lồ đứng sau hậu trường",
    "thế lực ngầm đứng sau",
]

COUNTABLE_EVIDENCE_RE = re.compile(
    r"(?:\b\d+(?:[.,]\d+)*\s*(?:hàng|chiếc|viên|quả|tấn|hạt|cân|ký|kg|mét|km|ly|mm|ha|hecta|độ|giây|phút|giờ|ngày|tháng|năm|tuổi|tầng|ca|kíp|người|lính|công nhân|kỹ sư|chỗ|tỷ|triệu|nghìn|ngàn|đô|đô la|usd|euro|đồng|lần|vụ|tờ|suất|hãng|nhà máy|%)"
    r"|\b(?:năm|tháng|ngày|thập niên)\s+\d{1,4}\b)",
    re.IGNORECASE | re.UNICODE,
)

TANGIBLE_SPOKEN_BRIDGE_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\btức là\b", "tức là"),
    (r"\btính ra\b", "tính ra"),
    (r"\bcứ\s+\d+[^.!?]{1,50}\bthì\b", "cứ X... thì Y..."),
    (r"\bđơn giản là vì\b", "đơn giản là vì"),
    (r"\bcho nên\b", "cho nên"),
    (r"\bvậy mà\b", "vậy mà"),
    (r"\b(?:nhưng\s+)?điều trớ trêu\b|\btrớ trêu (?:là|ở chỗ)\b", "điều trớ trêu"),
    (r"\bngược đời ở chỗ\b", "ngược đời ở chỗ"),
    (r"\bgấp\s+(?:đôi|ba|bốn|\d+(?:[.,]\d+)?)\b", "gấp N lần"),
    (r"\b(?:chưa đến|chưa đầy|chỉ mất(?:\s+đúng)?)\s+\d+\b", "chưa đầy / chỉ mất N"),
    (r"\bđủ (?:tiền|sức|để)\b", "đủ tiền/sức/để"),
    (r"\bnói (?:dễ hiểu|nôm na)\b", "nói dễ hiểu/nôm na"),
]


def compute_forensic_grounding(clean_plain: str) -> dict[str, Any]:
    """
    Measures @PSMH1437-style 'Forensic Human Grounding':
      1. Countable physical/temporal evidence units ('6 hàng tiêu binh', '3,2 triệu tấn', 'năm 1959')
      2. Spoken causal & tangible-ratio bridges ('tức là cứ 10 hạt... thì 4 hạt', 'đơn giản là vì', 'vậy mà')
    """
    low = (clean_plain or "").casefold()
    unit_matches = [m.group(0).strip() for m in COUNTABLE_EVIDENCE_RE.finditer(clean_plain or "")]
    bridge_hits: list[str] = []
    for pat, label in TANGIBLE_SPOKEN_BRIDGE_PATTERNS_VI:
        if re.search(pat, low, flags=re.IGNORECASE | re.UNICODE):
            bridge_hits.append(label)
    return {
        "countable_unit_count": len(unit_matches),
        "countable_unit_samples": unit_matches[:8],
        "spoken_bridge_count": len(bridge_hits),
        "spoken_bridges": bridge_hits,
    }

SIGNPOSTING_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\btrước hết là mấy con số\b", "câu đọc mục lục 'Trước hết là mấy con số...' (mùi AI Kỷ Nguyên Vươn Mình)"),
    (r"\bcho rõ quy mô\b", "câu chuyển đoạn giảng bài '...cho rõ quy mô'"),
    (r"\btheo dõi (?:ba|bốn|năm|\d+) chỉ báo\b", "câu giới thiệu mục lục '...chỉ báo thực địa' (mùi AI X-Economy)"),
    (r"\bchỉ báo (?:đầu tiên|thứ nhất|thứ hai|thứ ba)\b", "đếm mục lục 'Chỉ báo đầu tiên / thứ hai / thứ ba'"),
    (r"\bđiểm danh vào (?:cuối |đầu )?năm\b", "nhân hóa gượng ép '...điểm danh vào năm...'"),
    (r"(?:^|[.!?]\s+)(?:thứ nhất|thứ hai|thứ ba) là\b", "lối mòn liệt kê tập làm văn 'Thứ nhất là / Thứ hai là / Thứ ba là'"),
    (r"(?:^|[.!?]\s+)đầu tiên là\b", "lối mòn mở ý 'Đầu tiên là...'"),
    (r"\bbí mật đầu tiên nằm ở\b", "khuôn văn mẫu 'Bí mật đầu tiên nằm ở...'"),
    (r"\bnhanh nhờ (?:ba|bốn|\d+) cách\b", "câu tóm tắt dàn bài trước khi kể"),
]

EPISTEMIC_HEDGING_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\btheo những gì đã được công bố\b", "rò rỉ lời rào đón nguồn tin của Bot ('Theo những gì đã được công bố...')"),
    (r"\bnên tôi không so là gấp mấy lần\b", "rò rỉ giải trình tính toán của Bot ngay trên sóng"),
    (r"\bhái lần đếm có thể không|hai lần đếm có thể không\b", "rò rỉ kiểm chứng nguồn nội bộ lên lời đọc"),
    (r"\bnếu bám sát lộ trình\b", "câu rào đón văn bản hành chính 'nếu bám sát lộ trình'"),
]

PATRONIZING_FILLER_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\bcông trường cũng vậy,\s*chỉ là to hơn\b", "ví von ngô nghê kiểu sách tiểu học ('...cũng vậy, chỉ là to hơn rất nhiều')"),
    (r"\bcó thể ở chính quê bạn\b", "mồi chài giả tạo '...có thể ở chính quê bạn'"),
    (r"\bnhà bạn có người đi công trình\b", "mở bài giảng đạo gượng ép"),
    (r"\bbạn nghĩ tới một gian bếp\b", "ví von dàn trải kiểu AI giả bình dân"),
]

MELODRAMA_AI_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\bnghe thật vô lý\b|\bnghe hơi ngược đời\b", "câu cảm thán làm màu kiểu AI ('Nghe thật vô lý / Nghe hơi ngược đời')"),
    (r"\blẽ nào\b[^?]{3,80}\?\s*có chứ\b", "cặp câu hỏi–đáp kịch nói dịch máy ('Lẽ nào...? Có chứ.')"),
    (r"\blẽ nào\b", "từ hỏi tu từ sến kiểu văn dịch ('Lẽ nào...') — hãy dùng 'Tại sao' hoặc nói thẳng dữ kiện"),
    (r"\bbi kịch nằm ở\b|\bcay đắng nhất là\b|\btrớ trêu thay\b|\bcú lừa nằm ở\b", "từ gồng cảm xúc hộ khán giả ('Bi kịch nằm ở / Cay đắng nhất là / Cú lừa nằm ở')"),
    (r"\b(?:bí mật|điểm đắt giá|điểm ăn tiền|đáng gờm nhất)\s+nằm ở(?:\s+chỗ)?\b", "khuôn dẫn chuyện công nghiệp của AI ('...nằm ở chỗ') — hãy kể thẳng chi tiết/con số thực địa"),
    (r"\bhóa thành tro bụi\b|\bxóa sổ hơn\b|\bcách nửa vòng trái đất\b", "ẩn dụ tiểu thuyết hóa rẻ tiền ('hóa thành tro bụi / xóa sổ / cách nửa vòng Trái Đất')"),
    (r"\bánh đèn sân khấu khép lại\b|\btiếng nhạc khép màn\b|\bmỏ tiền dễ hái\b", "ẩn dụ sân khấu hóa kiểu X-Economy ('ánh đèn sân khấu khép lại / mỏ tiền dễ hái')"),
    (r"\bgã khổng lồ\b[^.!?]{0,35}\bđứng sau hậu trường\b", "nhãn dán giật gân sáo rỗng ('gã khổng lồ... đứng sau hậu trường') — hãy gọi thẳng tên hãng và quy mô thật"),
    (r"\bpháo đài bay tối tân\b|\bcỗ máy chiến tranh tối tân\b", "danh xưng mỹ miều sáo rỗng ('pháo đài bay tối tân') — hãy gọi thẳng tên khí tài (ví dụ: 'chiếc B-2')"),
    (r"\bkhông [^.!?]{2,30}\.\s*cũng chẳng [^.!?]{2,30}\.", "cấu trúc chặt câu cộc lốc kiểu trailer AI ('Không X. Cũng chẳng Y.')"),
    (r"\b(?:sự thật|thực tế|con số|bài học|kết luận)\s+(?:lạnh lùng|phũ phàng|tàn khốc|đắng lòng|trần trụi)\b", "câu chốt sáo rỗng đậm mùi AI ('sự thật lạnh lùng / thực tế phũ phàng / bài học đắng lòng') — hãy nêu thẳng dữ kiện cụ thể"),
    (r"\bnhắc (?:tôi|chúng ta|người xem)\s+(?:một\s+)?(?:sự thật|bài học|điều)\b", "khuôn kết bài giảng đạo kiểu AI ('nhắc tôi một sự thật / nhắc chúng ta một bài học') — hãy chốt thẳng bằng chi tiết thực tế"),
    (r"\bhồi chuông cảnh tỉnh\b|\bcú tát thực tế\b|\bbức tranh toàn cảnh\b", "cụm từ văn mẫu AI sáo rỗng ('hồi chuông cảnh tỉnh / cú tát thực tế / bức tranh toàn cảnh')"),
]

CONTRAST_CRUTCH_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\bthay vì\b", "Thay vì..."),
    (r"\bkhông còn là\b", "Không còn là..."),
    (r"\b(?:thước đo |vấn đề |câu trả lời )?không nằm ở\b", "Không nằm ở..."),
    (r"\bkhông chỉ\b[^.!?]{3,60}\bmà còn\b", "Không chỉ... mà còn..."),
    (r"\btrong khi\b[^.!?]{5,80}\blại (?:bứt phá|tăng trưởng)\b", "Trong khi A..., B lại..."),
]

BINARY_ENDING_PATTERNS_VI: list[tuple[str, str]] = [
    (r"\bhóa thành\b[^?]{3,60}\bhay\b", "kết bài nhị phân đóng hộp 'hóa thành [A] hay [B]' (mùi X-Economy)"),
    (r"\bmỏ vàng\b[^.!?]{2,40}\bhay gánh nặng\b", "kết bài sáo rỗng 'mỏ vàng hay gánh nặng'"),
    (r"\bliệu\b[^?]{5,90}\bhay (?:bước vào|chỉ là|hóa thành)\b", "câu hỏi kết nhị phân văn mẫu 'Liệu A... hay B?'"),
    (r"\bliệu\b[^?]{5,90}\bcó khiến\b[^?]{3,50}\bhết thời\b", "câu hỏi kết văn mẫu 'Liệu... có khiến... hết thời?'"),
    (r"\bthực sự đáng tiền\b[^?]{3,60}\bhay chỉ là\b", "câu hỏi kết văn mẫu 'đáng tiền hay chỉ là...'"),
]


def audit_vietnamese_editorial_quality(raw_narration: str, titles: list[str], callouts: list[dict[str, Any]]) -> list[str]:
    """
    7-Layer Anti-AI-Slop & Broadcast Vietnamese Quality Firewall:
      1. Blocks stray markdown/code characters (*, _, #, ~, `, <, >) & leaked VTAG tokens
      2. Blocks unexplained obscure acronyms (ISR, EW, ATGM, MANPADS...)
      3. Blocks 2026 'Macro-Plastic' GPT/DeepResearch nouns ('bàn cờ tỷ đô', 'bài toán sinh tồn'...)
      4. Blocks essay signposting ('Thứ nhất là / Thứ hai là', 'Chỉ báo đầu tiên', 'Trước hết là mấy con số')
      5. Blocks Claude-style epistemic hedging leaks & patronizing folksy filler
      6. Caps 'Not X, But Y' / 'Thay vì X' contrast crutches (<=1 per short script) & blocks binary cliché endings
      7. Enforces rhythmic sentence-length variation (`Burstiness CV >= 0.38` & `>= 2` short 2–8 word punches)
    """
    issues: list[str] = []
    for label, sample in [
        ("narration_text", raw_narration),
        *[(f"title '{t[:25]}'", t) for t in titles],
        *[(f"callout '{c.get('text', '')[:25]}'", c.get("text", "")) for c in callouts],
    ]:
        if re.search(r"[*_~`|<>{}]|VTAG\d*", sample or ""):
            issues.append(
                f"Phát hiện ký tự đánh dấu lạ (*, _, ~, `, |, <, >, VTAG) trong {label}. "
                f"Không được chèn '*' hay thẻ lạ vào lời đọc; hãy đưa từ khóa cần tô vàng vào mảng 'highlight_terms'!"
            )

    clean_plain, _, _ = sanitize_narration_and_extract_highlights(raw_narration)

    found_obscure = []
    for acr, vn_meaning in OBSCURE_JARGON_ACRONYMS.items():
        if re.search(rf"\b{re.escape(acr)}\b", clean_plain):
            found_obscure.append(f"{acr} (hãy viết rõ là '{vn_meaning}')")
    if found_obscure:
        issues.append(
            "Phát hiện từ viết tắt chuyên ngành hẹp gây khó hiểu cho người nghe phổ thông: "
            + ", ".join(found_obscure)
            + "."
        )

    # Plain-Language Audience Gate: block academic/statistical/report jargon in spoken narration & on-screen graphics
    ACADEMIC_AUDIENCE_JARGON_VI: list[tuple[str, str]] = [
        (r"\btrung vị\b", "'trung vị' (thuật ngữ thống kê khó hiểu với số đông — hãy đổi sang 'mức phổ biến', 'mặt bằng thực tế' hoặc 'mức ở khoảng giữa')"),
        (r"\b(?:tứ |bách )?phân vị\b", "'phân vị' (thuật ngữ thống kê — hãy đổi sang 'nhóm tốp đầu / nhóm giữa / nhóm dưới')"),
        (r"\bđộ lệch chuẩn\b|\bphương sai\b", "'độ lệch chuẩn / phương sai' (thuật ngữ toán thống kê — hãy đổi sang 'mức chênh lệch')"),
        (r"\b(?:hồi quy|nội suy|ngoại suy)\b", "'hồi quy / nội suy / ngoại suy' (thuật ngữ học thuật — hãy đổi sang 'ước tính theo đà' hoặc 'dự phóng')"),
        (r"\btăng trưởng kép\b|\bcagr\b", "'tăng trưởng kép / CAGR' (hãy đổi sang 'tăng đều mỗi năm')"),
        (r"\b(?:yoy|qoq|mom)\b", "'YoY / QoQ / MoM' (từ viết tắt báo cáo tài chính — hãy viết rõ 'so với cùng kỳ năm ngoái / quý trước / tháng trước')"),
        (r"\bbất đối xứng thông tin\b", "'bất đối xứng thông tin' (văn sách giáo khoa kinh tế — hãy nói thẳng 'người bán biết rõ còn người mua mù mờ')"),
        (r"\bbiên độ dao động\b", "'biên độ dao động' (văn báo cáo — hãy đổi sang 'mức trồi sụt' hoặc 'khoảng chênh')"),
        (r"\btối ưu hóa nguồn lực\b", "'tối ưu hóa nguồn lực' (khẩu hiệu báo cáo — hãy nói cụ thể cắt giảm hay dồn tiền vào việc gì)"),
        (r"\bhệ sinh thái đa phương thức\b|\bđa tác nhân\b", "'đa phương thức / đa tác nhân' (từ dịch học thuật — hãy mô tả thẳng công cụ làm được việc gì)"),
    ]
    all_audience_samples: list[tuple[str, str]] = [
        ("lời đọc", clean_plain),
        *[(f"tiêu đề '{t[:28]}'", t) for t in titles if t],
        *[(f"đồ họa '{(c.get('text') or '')[:28]}'", str(c.get("text") or "")) for c in callouts if c.get("text")],
    ]
    jargon_hits: list[str] = []
    for src_lbl, txt_sample in all_audience_samples:
        low_s = txt_sample.casefold()
        for pat, advice in ACADEMIC_AUDIENCE_JARGON_VI:
            if re.search(pat, low_s, flags=re.IGNORECASE | re.UNICODE):
                jargon_hits.append(f"[{src_lbl}] {advice}")
    if jargon_hits:
        issues.append(
            "Phát hiện từ ngữ học thuật / báo cáo gây khó hiểu với khán giả đại chúng: "
            + "; ".join(dict.fromkeys(jargon_hits))
            + "."
        )

    AI_TRANSLATIONESE_PATTERNS: list[tuple[str, str]] = [
        (r"\bvậy chắc hẳn\b", "'Vậy chắc hẳn...' là văn dịch từ 'So surely...' — hãy dùng câu văn nói tự nhiên"),
        (r"\bchúng được (?:khai hỏa|phóng đi|trang bị|sử dụng)\b", "cấu trúc bị động dịch máy ('chúng được...') — hãy đổi sang chủ động có chủ ngữ rõ ràng"),
        (r"\bđáng chú ý là\b", "'Đáng chú ý là' mang mùi văn viết báo cáo AI — hãy đi thẳng vào chi tiết đắt giá"),
        (r"\btrong bối cảnh hiện nay\b", "'Trong bối cảnh hiện nay' là sáo ngữ mở bài AI"),
        (r"\bkhông thể không nhắc đến\b", "'Không thể không nhắc đến' là sáo ngữ văn mẫu"),
        (r"\bcó thể nói rằng\b", "'Có thể nói rằng' rườm rà văn viết"),
        (r"\bbởi lẽ\b", "'Bởi lẽ' là từ nối văn viết sách vở — hãy dùng văn nói tự nhiên ('vì', 'đơn giản là vì', 'cho nên')"),
        (r"\bqua đó cho thấy\b", "'Qua đó cho thấy' là văn báo cáo — hãy dùng 'tức là' hoặc nói thẳng hệ quả thực tế"),
        (r"\bđiều này minh chứng cho\b", "'Điều này minh chứng cho' mang mùi luận văn dịch máy"),
        (r"\bxét trên bình diện\b", "'Xét trên bình diện' là sáo ngữ hành chính vĩ mô"),
        (r"\btựu trung lại\b", "'Tựu trung lại' là sáo ngữ kết bài văn viết"),
    ]
    low_plain = clean_plain.casefold()
    for pat, msg in AI_TRANSLATIONESE_PATTERNS:
        if re.search(pat, low_plain):
            issues.append(f"Phát hiện mùi văn dịch / văn mẫu AI ({msg}).")

    # Layer 3: Macro-Plastic Abstract Nouns ('X-Economy' syndrome)
    plastic_hits = [p for p in MACRO_PLASTIC_PHRASES_VI if p in low_plain]
    if plastic_hits:
        issues.append(
            f"Phát hiện cụm danh từ 'nhựa vĩ mô' đặc mùi văn AI ({plastic_hits}): "
            f"hãy thay bằng động từ vật lý và hình ảnh nhìn thấy được bằng mắt!"
        )

    # Layer 4: Signposting & Enumerative Skeletons
    for pat, msg in SIGNPOSTING_PATTERNS_VI:
        if re.search(pat, low_plain, flags=re.IGNORECASE | re.UNICODE):
            issues.append(f"Phát hiện lỗi lộ dàn bài AI ({msg}) — hãy xóa câu dẫn mục lục và kể thẳng tình tiết!")

    # Layer 5: Epistemic Bot-Hedging, Patronizing Folksy Filler & Theatrical AI Melodrama
    for pat, msg in [*EPISTEMIC_HEDGING_PATTERNS_VI, *PATRONIZING_FILLER_PATTERNS_VI]:
        if re.search(pat, low_plain, flags=re.IGNORECASE | re.UNICODE):
            issues.append(f"Phát hiện dấu vân tay văn AI giả bình dân / tự thanh minh ({msg}).")
    for pat, msg in MELODRAMA_AI_PATTERNS_VI:
        if re.search(pat, low_plain, flags=re.IGNORECASE | re.UNICODE):
            issues.append(f"Phát hiện văn AI 'diễn sâu / tiểu thuyết hóa' ({msg}) — hãy viết trung tính, tỉnh táo, chỉ thẳng vào cơ chế!")

    # Layer 6: Contrast / Negation Formula Overuse Cap ('Không phải X mà là Y' / 'Thay vì X')
    total_words = len(clean_plain.split())
    max_contrast_allowed = 1 if total_words <= 400 else max(2, total_words // 350)
    contrast_hits: list[str] = []
    for pat, label in CONTRAST_CRUTCH_PATTERNS_VI:
        matches = re.findall(pat, low_plain, flags=re.IGNORECASE | re.UNICODE)
        contrast_hits.extend([label] * len(matches))
    if len(contrast_hits) > max_contrast_allowed:
        issues.append(
            f"Lạm dụng cấu trúc câu đối xứng/phủ định làm màu của AI ({len(contrast_hits)} lần > tối đa {max_contrast_allowed} lần: {contrast_hits}). "
            f"Hãy viết câu trần thuật hành động trực tiếp thay vì lặp 'Thay vì X / Không nằm ở X'!"
        )

    sentences = [s.strip() for s in re.split(r"[.!?]+", clean_plain) if s.strip()]
    if sentences:
        tail_blob = " ".join(sentences[-2:]).casefold()
        for pat, msg in BINARY_ENDING_PATTERNS_VI:
            if re.search(pat, tail_blob, flags=re.IGNORECASE | re.UNICODE):
                issues.append(
                    f"Phát hiện {msg}. Hãy kết bằng chi tiết thực tế sắc lạnh hoặc vòng lặp nối về câu mở đầu, và đẩy câu hỏi tranh luận sang 'pinned_comment'!"
                )

    # Layer 7: Natural Vietnamese Sentence Variation (blocks robotic CV < 0.25 without forcing fake English staccato)
    b_stats = compute_script_burstiness(clean_plain)
    if b_stats["sentence_count"] >= 8 and b_stats["burstiness_cv"] < 0.26:
        issues.append(
            f"Nhịp câu đều tăm tắp như máy đếm nhịp AI (Burstiness CV = {b_stats['burstiness_cv']:.2f} < 0.26; độ dài các câu: {b_stats['word_counts']}). "
            f"Hãy đan xen câu ngắn tự nhiên (8–14 chữ) với câu giải thích cơ chế (18–34 chữ)!"
        )

    # Layer 8: @PSMH1437 Forensic Grounding & Tangible Spoken Bridge Gate (scales proportionally for Long-Form!)
    f_stats = compute_forensic_grounding(clean_plain)
    if total_words >= 120:
        min_units_req = 3 if total_words <= 500 else max(4, total_words // 180)
        min_bridges_req = 1 if total_words <= 500 else min(5, max(2, total_words // 600))
        if f_stats["countable_unit_count"] < min_units_req:
            issues.append(
                f"Thiếu mật độ bằng chứng định lượng gắn đơn vị vật lý/thời gian cụ thể (hiện có {f_stats['countable_unit_count']} mốc < {min_units_req} mốc tối thiểu cho bài {total_words} từ). "
                f"Chuẩn PSMH yêu cầu rải đều chi tiết đếm được ('6 hàng tiêu binh', '3,2 triệu tấn', 'năm 1959') xuyên suốt kịch bản thay vì nhận định chung chung!"
            )
        if f_stats["spoken_bridge_count"] < min_bridges_req:
            issues.append(
                f"Thiếu độ đa dạng cầu nối giải thích/quy đổi bằng văn nói tự nhiên kiểu PSMH (hiện có {f_stats['spoken_bridge_count']} dạng < {min_bridges_req} dạng tối thiểu cho bài {total_words} từ: "
                f"'tức là...', 'tính ra', 'cứ 10... thì 4...', 'đơn giản là vì...', 'cho nên...', 'vậy mà...', 'gấp N lần'). Hãy chuyển từ văn nghị luận sang giọng người kể chuyện thực chứng!"
            )

    # Title template diversity check (blocks 'Colon + Question' rut across all options)
    if len(titles) >= 2 and all(":" in t and "?" in t for t in titles):
        issues.append(
            "Tất cả phương án tiêu đề đều lặp khuôn '[Chủ thể]: [Câu hỏi?]' (mùi kênh AI công nghiệp). "
            "Hãy đa dạng hóa cấu trúc tiêu đề (khẳng định nghịch lý, con số đối lập, câu chuyện kỹ thuật)!"
        )

    for idx, s in enumerate(sentences, 1):
        wc = len(s.split())
        if wc > 48:
            issues.append(
                f"Câu #{idx} quá dài ({wc} chữ > 48 chữ tối đa): '{s[:55]}...'. "
                f"Hãy tách thành câu văn nói mạch lạc!"
            )
        clauses = [cl.strip() for cl in re.split(r"[,;:—]+", s) if cl.strip()]
        for cl in clauses:
            c_wc = len(cl.split())
            if c_wc > 30:
                issues.append(
                    f"Vế câu trong câu #{idx} dài {c_wc} chữ không có dấu phẩy nghỉ hơi ('{cl[:50]}...'). "
                    f"Hãy thêm dấu phẩy theo nhịp nói tự nhiên!"
                )
    return issues
