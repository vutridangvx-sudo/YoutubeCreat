#!/usr/bin/env python3
"""
Cross-Language Purity, Copy-Paste Mistake & Thumbnail Asset Guard (`language_asset_guard.py`)

Protects operators who do NOT read the target channel's foreign language (`ja`, `pl`, `en`, `id`, etc.)
from publishing wrong-language leaks, copy-paste artifacts, or wrong/broken thumbnails:

1. Script & Language Purity Check (`audit_text_language_purity`):
   - Detects Vietnamese-exclusive diacritics (`ă, â, đ, ơ, ư` & stacked tone marks — carefully
     excluding `ó` which is valid Polish!) leaking into foreign-channel Titles, Descriptions,
     Tags, Thumbnails, Pinned Comments, Info Cards, Quizzes, or Community Posts.
   - Verifies target language script presence:
     * `ja`: Must contain Japanese Hiragana/Katakana (`[\u3040-\u30ff]`), zero Vietnamese/Polish/Hangul leaks.
     * `pl`: Latin/Polish script, zero Vietnamese-exclusive diacritics, zero CJK/Hangul/Cyrillic leaks.
     * `vi`: Must contain Vietnamese diacritics, zero CJK/Hangul/Polish-exclusive leaks.
2. Copy-Paste Artifact Detector (`detect_copy_paste_artifacts`):
   - Catches markdown bullets (`- `, `* `), numbered prefixes (`1. `, `Phương án 1:`), backticks `` ` ``,
     length notes `*(32 ký tự)*`, bilingual labels (`Dịch Việt:`, `[VI]`), or multi-line pasted titles.
3. Zero-Dependency Binary Image Header Inspector (`inspect_thumbnail_file`):
   - Reads exact `width x height` from PNG / JPEG / WEBP headers in < 1 ms without heavy libraries.
   - Enforces YouTube Studio's hard `< 2 MB` (`2,097,152` bytes) limit, verifies `16:9` landscape for
     `long_16x9` vs `9:16` vertical for `short_9x16`, blocks raw text-free `thumb_bg`/`bg_thumb` files,
     and ensures the image resides inside the episode's own directory.
4. Read-Only Bilingual Gloss Extractor (`extract_bilingual_vi_guide`):
   - Parses `bilingual_review.md` (if present) so the Dashboard & Chrome Extension display Vietnamese
     meanings of foreign Titles, Thumbnail text, and Episode summary in `user-select: none` boxes
     (so operators understand 100% of what they are publishing without ever copying Vietnamese by mistake).
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from typing import Any

YOUTUBE_THUMB_MAX_BYTES = 2 * 1024 * 1024  # Hard 2.0 MB limit in YouTube Studio

# Characters strictly exclusive to Vietnamese (excludes single acute/grave vowels like `ó`, `é`, `á`
# that appear in Polish or Western European loanwords).
VI_EXCLUSIVE_CHARS_RE = re.compile(
    r"[ăâđơưĂÂĐƠƯ"
    r"ảẩẫậắằẳẵặẻểễệỉịỏổỗộớờởỡợủửữựỷỵỹ"
    r"ẢẨẪẬẮẰẲẴẶẺỂỄỆỈỊỎỔỖỘỚỜỞỠỢỦỬỮỰỶỴỸ]"
)

VI_META_LABEL_RE = re.compile(
    r"(?:\b(?:dịch\s*việt|tiêu\s*đề|phương\s*án|mô\s*tả|bình\s*luận\s*ghim|ký\s*tự|ảnh\s*bìa|câu\s*đố)\b)",
    flags=re.IGNORECASE | re.UNICODE,
)

JA_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff]")
CJK_KANJI_RE = re.compile(r"[\u4e00-\u9fff]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04ff]")
PL_EXCLUSIVE_RE = re.compile(r"[ąćęłńśźżĄĆĘŁŃŚŹŻ]")

TITLE_LEADING_GARBAGE_RE = re.compile(
    r"^(?:[-*•]\s+|(?:\d+[\.)]|#\d+|phương\s*án\s*\w+|tiêu\s*đề\s*\d*|option\s*\d+|title\s*\d*|chính)\s*[:\-–]\s*)",
    flags=re.IGNORECASE | re.UNICODE,
)

INLINE_META_NOTE_RE = re.compile(
    r"(?:\*\(\d+\s*(?:ký\s*tự|chars?|文字|znaków|Zeichen)\)\*|\(\d+\s*(?:ký\s*tự|文字)\)|\[(?:dịch|vi|bản\s*dịch)\])",
    flags=re.IGNORECASE | re.UNICODE,
)

# Zero-Placeholder Gate: blocks unfilled template prompts across all channels (especially JA `（ここに...記入）`, `〇〇`, `XX:XX`, `[TODO]`)
ZERO_PLACEHOLDER_RE = re.compile(
    r"(?:（ここに|ここに各動画|記入）|を入力）|\[TODO\]|TODO\s*:|〇〇|◯◯|\bXX:XX\b|\b00:XX\b|\[Tên\s+[^\]]+\]|\[MÔ\s*TẢ\s+[^\]]+\])",
    flags=re.IGNORECASE | re.UNICODE,
)


def detect_copy_paste_artifacts(field_name: str, text: str, *, is_title: bool = False) -> list[str]:
    issues: list[str] = []
    if not text:
        return issues

    ph_m = ZERO_PLACEHOLDER_RE.search(text)
    if ph_m:
        issues.append(
            f"`{field_name}` vi phạm Zero-Placeholder Gate: còn sót chuỗi nhắc mẫu chưa điền (`{ph_m.group(0)}`)."
        )
    if "`" in text or "**" in text:
        issues.append(
            f"`{field_name}` còn dính ký tự Markdown (`` ` `` hoặc `**`) do copy-paste từ file nháp."
        )
    if INLINE_META_NOTE_RE.search(text):
        issues.append(
            f"`{field_name}` dính ghi chú độ dài / nhãn dịch thuật nội bộ (`{INLINE_META_NOTE_RE.search(text).group(0)}`)."
        )

    if is_title:
        if "\n" in text or "\r" in text:
            issues.append(f"`{field_name}` chứa dấu xuống dòng (có dấu hiệu copy gộp 2 tiêu đề cùng lúc!).")
        if TITLE_LEADING_GARBAGE_RE.search(text.strip()):
            m = TITLE_LEADING_GARBAGE_RE.search(text.strip())
            issues.append(
                f"`{field_name}` dính dấu đầu dòng / nhãn thừa ở đầu câu (`{m.group(0) if m else ''}`) do bôi đen dư."
            )
        # Detect two Japanese bracketed kickers pasted together: 【...】...【...】.
        # A single trailing genre tag (`【スカッとする話】…【朗読】`) is a deliberate title pattern, not a paste.
        body = re.sub(r"【[^】]+】\s*$", "", text.strip())
        if len(re.findall(r"【[^】]+】", body)) >= 2:
            issues.append(
                f"`{field_name}` có từ 2 cụm ngoặc `【...】` trở lên — nghi ngờ copy dính liền 2 phương án tiêu đề!"
            )

    return issues


def audit_text_language_purity(
    field_name: str,
    text: str,
    expected_lang: str,
    *,
    require_primary_script: bool = False,
) -> list[str]:
    """
    Verify that `text` strictly matches `expected_lang` (`vi`, `ja`, `pl`, `en`, `id`)
    and has zero accidental cross-language leaks.
    """
    issues: list[str] = []
    val = (text or "").strip()
    if not val:
        return issues

    lang = (expected_lang or "vi").strip().lower()

    # 1. Foreign channels (`ja`, `pl`, `en`, `id`, etc.) MUST NEVER contain Vietnamese-exclusive diacritics or labels!
    if lang != "vi":
        vi_m = VI_EXCLUSIVE_CHARS_RE.search(val)
        if vi_m:
            start = max(0, vi_m.start() - 12)
            end = min(len(val), vi_m.end() + 18)
            snippet = val[start:end].replace("\n", " ")
            issues.append(
                f"⛔ LỌT TIẾNG VIỆT VÀO KÊNH `{lang.upper()}` tại `{field_name}`: phát hiện dấu tiếng Việt trong đoạn `...{snippet}...`!"
            )
        lbl_m = VI_META_LABEL_RE.search(val)
        if lbl_m:
            issues.append(
                f"⛔ LỌT NHÃN GHI CHÚ TIẾNG VIỆT VÀO KÊNH `{lang.upper()}` tại `{field_name}`: `{lbl_m.group(0)}`!"
            )

    # 2. Target-specific script checks
    if lang == "ja":
        if HANGUL_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ HÀN (Hangul) vào kênh Nhật tại `{field_name}`!")
        if PL_EXCLUSIVE_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ BA LAN vào kênh Nhật tại `{field_name}`!")
        if CYRILLIC_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ NGA/CYRILLIC vào kênh Nhật tại `{field_name}`!")
        if require_primary_script and not JA_KANA_RE.search(val):
            issues.append(
                f"⛔ SAI NGÔN NGỮ KÊNH NHẬT (`ja`): `{field_name}` không chứa chữ Hiragana/Katakana tiếng Nhật (`{val[:45]}`)!"
            )

    elif lang == "pl":
        if JA_KANA_RE.search(val) or CJK_KANJI_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ NHẬT / HÁN TỰ vào kênh Ba Lan (`pl`) tại `{field_name}`!")
        if HANGUL_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ HÀN vào kênh Ba Lan (`pl`) tại `{field_name}`!")
        if CYRILLIC_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ CYRILLIC vào kênh Ba Lan (`pl`) tại `{field_name}`!")
        if require_primary_script and len(val) >= 25 and not PL_EXCLUSIVE_RE.search(val):
            # Soft check on longer Polish text (titles occasionally use pure ASCII Polish words, so only require on >= 80 chars like description)
            if len(val) >= 90:
                issues.append(
                    f"⛔ NGHI NGỜ SAI NGÔN NGỮ BA LAN (`pl`): `{field_name}` dài {len(val)} ký tự nhưng không có bất kỳ ký tự tiếng Ba Lan (`ą, ć, ę, ł, ń, ś, ź, ż`) nào!"
                )

    elif lang == "de":
        if JA_KANA_RE.search(val) or CJK_KANJI_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ NHẬT / HÁN TỰ vào kênh Đức (`de`) tại `{field_name}`!")
        if HANGUL_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ HÀN vào kênh Đức (`de`) tại `{field_name}`!")
        if CYRILLIC_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ CYRILLIC vào kênh Đức (`de`) tại `{field_name}`!")
        if PL_EXCLUSIVE_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ BA LAN (`ąćęłńśźż`) vào kênh Đức (`de`) tại `{field_name}`!")

    elif lang == "vi":
        if JA_KANA_RE.search(val) or CJK_KANJI_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ NHẬT / HÁN TỰ vào kênh Tiếng Việt tại `{field_name}`!")
        if HANGUL_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ HÀN vào kênh Tiếng Việt tại `{field_name}`!")
        if PL_EXCLUSIVE_RE.search(val):
            issues.append(f"⛔ LỌT CHỮ BA LAN vào kênh Tiếng Việt tại `{field_name}`!")
        if require_primary_script and len(val) >= 20 and not VI_EXCLUSIVE_CHARS_RE.search(val):
            issues.append(
                f"⛔ KHÔNG DẤU / SAI NGÔN NGỮ TIẾNG VIỆT: `{field_name}` không chứa dấu tiếng Việt (`{val[:50]}`)!"
            )

    return issues


# ---------------------------------------------------------------------------
# Pure-Python Binary Image Dimension & Thumbnail Safety Inspector
# ---------------------------------------------------------------------------


def read_image_dimensions(img_path: Path) -> tuple[int, int]:
    """Read `(width, height)` from PNG, JPEG, or WEBP headers without external libraries."""
    if not img_path.is_file():
        return (0, 0)
    with img_path.open("rb") as fh:
        head = fh.read(64)
        if len(head) < 24:
            return (0, 0)

        # 1. PNG
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24])
            return (int(w), int(h))

        # 2. WEBP
        if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
            chunk_type = head[12:16]
            if chunk_type == b"VP8 " and len(head) >= 30:
                w, h = struct.unpack("<HH", head[26:30])
                return (w & 0x3FFF, h & 0x3FFF)
            if chunk_type == b"VP8L" and len(head) >= 25:
                bits = struct.unpack("<I", head[21:25])[0]
                w = (bits & 0x3FFF) + 1
                h = ((bits >> 14) & 0x3FFF) + 1
                return (int(w), int(h))
            if chunk_type == b"VP8X" and len(head) >= 30:
                w = int.from_bytes(head[24:27], "little") + 1
                h = int.from_bytes(head[27:30], "little") + 1
                return (w, h)

        # 3. JPEG (scan SOF0..SOF15 markers)
        if head[:2] == b"\xff\xd8":
            fh.seek(2)
            while True:
                b = fh.read(1)
                if not b:
                    break
                if b != b"\xff":
                    continue
                while b == b"\xff":
                    b = fh.read(1)
                if not b:
                    break
                marker = b[0]
                if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                    continue
                seg_len_bytes = fh.read(2)
                if len(seg_len_bytes) < 2:
                    break
                seg_len = struct.unpack(">H", seg_len_bytes)[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    sof = fh.read(5)
                    if len(sof) == 5:
                        h, w = struct.unpack(">HH", sof[1:5])
                        return (int(w), int(h))
                    break
                fh.seek(max(0, seg_len - 2), 1)

    return (0, 0)


def inspect_thumbnail_file(
    thumb_path: Path | None,
    *,
    is_long_16x9: bool,
    allowed_dirs: list[Path] | None = None,
) -> dict[str, Any]:
    if not thumb_path or not thumb_path.is_file():
        return {
            "exists": False,
            "width": 0,
            "height": 0,
            "size_kb": 0.0,
            "errors": ["Chưa có file ảnh bìa Thumbnail thành phẩm!"] if is_long_16x9 else [],
            "warnings": [],
        }

    resolved = thumb_path.resolve()
    size_bytes = resolved.stat().st_size
    size_kb = round(size_bytes / 1024.0, 1)
    w, h = read_image_dimensions(resolved)
    low_name = resolved.name.lower()

    errors: list[str] = []
    warnings: list[str] = []

    if allowed_dirs:
        if not any(resolved.is_relative_to(d.resolve()) for d in allowed_dirs if d):
            errors.append(
                f"⛔ LẤY NHẦM THUMBNAIL TẬP KHÁC: File `{resolved.name}` không nằm trong thư mục của tập hiện tại!"
            )

    if "thumb_bg" in low_name or "bg_thumb" in low_name:
        errors.append(
            f"⛔ CHỌN NHẦM ẢNH NỀN THÔ CHƯA GHÉP CHỮ (`{resolved.name}`)! Hãy chọn `thumbnail_16x9.jpg` hoặc `thumb_ab_*.jpg`."
        )

    if size_bytes >= YOUTUBE_THUMB_MAX_BYTES:
        errors.append(
            f"⛔ THUMBNAIL VƯỢT TRẦN 2 MB CỦA YOUTUBE (`{size_kb} KB` >= 2048 KB): YouTube Studio sẽ từ chối tải ảnh này!"
        )
    elif size_bytes < 8_000:
        warnings.append(f"Dung lượng Thumbnail quá nhỏ (`{size_kb} KB`) — kiểm tra xem ảnh có bị lỗi đen hình không.")

    if w > 0 and h > 0:
        ratio = w / h
        if is_long_16x9:
            if w <= h:
                errors.append(
                    f"⛔ SAI TỶ LỆ THUMBNAIL (`{w}x{h}`): Tập Video Dài `16:9` đang gắn nhầm ảnh dọc/vuông của Shorts!"
                )
            elif not (1.65 <= ratio <= 1.85):
                warnings.append(
                    f"Tỷ lệ Thumbnail `{w}x{h}` ({ratio:.2f}) hơi lệch chuẩn 16:9 (`1280x720` = 1.78)."
                )
            if w < 1280 or h < 720:
                warnings.append(
                    f"Độ phân giải Thumbnail `{w}x{h}` thấp hơn chuẩn HD `1280x720` của YouTube."
                )
        else:
            if h <= w:
                errors.append(
                    f"⛔ SAI TỶ LỆ THUMBNAIL SHORTS (`{w}x{h}`): Tập Shorts `9:16` đang gắn nhầm ảnh ngang 16:9!"
                )

    return {
        "exists": True,
        "name": resolved.name,
        "path": str(resolved),
        "width": w,
        "height": h,
        "size_kb": size_kb,
        "errors": errors,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Safe Vietnamese Reference Extractor (`bilingual_review.md` -> Read-Only UI)
# ---------------------------------------------------------------------------


def extract_bilingual_vi_guide(episode_dir: Path, stream_dir: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """
    Extract Vietnamese glosses from `bilingual_review.md` (or `plan`) so non-Japanese / non-Polish
    operators can visually verify the exact meaning of every Title, Thumbnail line, and Episode topic
    in Vietnamese WITHOUT Vietnamese text ever touching any copyable field!
    """
    guide: dict[str, Any] = {
        "has_bilingual_file": False,
        "bilingual_path": "",
        "episode_summary_vi": "",
        "title_glosses_vi": [],
        "thumbnail_gloss_vi": {},
    }

    cand_files = [
        stream_dir / "bilingual_review.md",
        episode_dir / "bilingual_review.md",
    ]
    bfile = next((f for f in cand_files if f.is_file()), None)
    if not bfile:
        return guide

    guide["has_bilingual_file"] = True
    guide["bilingual_path"] = str(bfile.resolve())
    txt = bfile.read_text(encoding="utf-8", errors="ignore")

    # 1. Extract `*Dịch Việt:* ...` lines under title_options
    for m in re.finditer(r"\*Dịch\s*Việt\s*:\*\s*(.+)", txt, flags=re.IGNORECASE):
        val = m.group(1).strip()
        if val:
            guide["title_glosses_vi"].append(val)

    # 2. Extract Thumbnail line translations like `- **Kicker:** `...` *(Sự thật sụp đổ tổ chức)*`
    thumb_gloss: dict[str, str] = {}
    for key_label, norm_key in (
        ("Kicker", "kicker"),
        ("Highlight Metric", "highlight_metric"),
        ("Headline", "headline"),
        ("Subline", "subline"),
    ):
        pat = re.compile(rf"-\s*\*\*{re.escape(key_label)}\s*:\*\*[^\n]*?\*\(([^)]+)\)\*", flags=re.IGNORECASE)
        km = pat.search(txt)
        if km:
            thumb_gloss[norm_key] = km.group(1).strip()
    guide["thumbnail_gloss_vi"] = thumb_gloss

    # 3. Extract Scene `s01` Vietnamese meaning column from markdown table:
    # `| s01 | block_1_hook | <foreign> | <vietnamese> | <visual> |` or `| s01 | <foreign> | <vietnamese> | <visual> |`
    for line in txt.splitlines():
        s = line.strip()
        if not (s.startswith("|") and ("`s01`" in s or "| s01 |" in s)):
            continue
        cols = [c.strip() for c in s.strip("|").split("|")]
        # Find the first column after `s01` that contains clear Vietnamese diacritics
        for col in cols[1:]:
            if VI_EXCLUSIVE_CHARS_RE.search(col) and not col.startswith("**Badge"):
                summary = re.sub(r"\s+", " ", col).strip()
                guide["episode_summary_vi"] = summary[:320] + ("..." if len(summary) > 320 else "")
                break
        if guide["episode_summary_vi"]:
            break

    return guide


# ---------------------------------------------------------------------------
# Full Episode Language + Copy-Paste + Thumbnail Parameter Verification
# ---------------------------------------------------------------------------


def run_prepublish_parameter_verification(
    *,
    plan: dict[str, Any],
    expected_lang: str,
    is_long_16x9: bool,
    title_options: list[str],
    description: str,
    caption: str,
    youtube_tags: list[str],
    hashtags: list[str],
    pinned_comment: str,
    studio_elements: dict[str, Any],
    companion_posts: dict[str, Any],
    selected_thumb_path: Path | None,
    allowed_thumb_dirs: list[Path],
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Titles: copy-paste artifacts + language purity + Japan mobile length check
    # (waived for original-fiction story channels, whose 70–100 char 【スカッとする話】 titles are the niche norm)
    from fiction_guard import is_original_fiction

    skip_ja_mobile_len = is_original_fiction(plan)
    for idx, t in enumerate(title_options, 1):
        fname = f"title_options[{idx}]"
        errors.extend(detect_copy_paste_artifacts(fname, t, is_title=True))
        errors.extend(audit_text_language_purity(fname, t, expected_lang, require_primary_script=True))
        if expected_lang == "ja" and len(t) > 46 and not skip_ja_mobile_len:
            warnings.append(
                f"`{fname}` tiếng Nhật dài {len(t)} ký tự (> 42 ký tự chuẩn mobile Nhật) — dễ bị cắt trên điện thoại."
            )

    # 2. Description & Caption
    if not description:
        errors.append("⛔ THIẾU MÔ TẢ VIDEO (`description` đang rỗng)!")
    else:
        errors.extend(detect_copy_paste_artifacts("video_description", description))
        errors.extend(
            audit_text_language_purity("video_description", description, expected_lang, require_primary_script=True)
        )
    if caption:
        errors.extend(detect_copy_paste_artifacts("caption", caption))
        errors.extend(audit_text_language_purity("caption", caption, expected_lang))

    # 3. Tags, Hashtags & Pinned Comment
    for idx, tg in enumerate(youtube_tags, 1):
        errors.extend(audit_text_language_purity(f"youtube_tags[{idx}]", tg, expected_lang))
        if "," in tg or "#" in tg:
            errors.append(f"`youtube_tags[{idx}]` ('{tg}') chứa dấu `,` hoặc `#` không hợp lệ.")
    for idx, ht in enumerate(hashtags, 1):
        errors.extend(audit_text_language_purity(f"hashtags[{idx}]", ht, expected_lang))
    if pinned_comment:
        errors.extend(detect_copy_paste_artifacts("pinned_comment", pinned_comment))
        errors.extend(
            audit_text_language_purity("pinned_comment", pinned_comment, expected_lang, require_primary_script=True)
        )

    # 4. Thumbnail text layers (`plan["thumbnail"]`) + Binary Thumbnail Image Check
    thumb_cfg = plan.get("thumbnail") if isinstance(plan.get("thumbnail"), dict) else {}
    thumb_text_layers = {
        "kicker": str(thumb_cfg.get("kicker") or "").strip(),
        "highlight_metric": str(thumb_cfg.get("highlight_metric") or "").strip(),
        "headline": str(thumb_cfg.get("headline") or "").strip(),
        "subline": str(thumb_cfg.get("subline") or "").strip(),
    }
    for tk, tv in thumb_text_layers.items():
        if tv:
            errors.extend(detect_copy_paste_artifacts(f"thumbnail.{tk}", tv, is_title=False))
            errors.extend(audit_text_language_purity(f"thumbnail.{tk}", tv, expected_lang))
    if is_long_16x9 and thumb_text_layers["subline"]:
        warnings.append(
            f"`thumbnail.subline` trên 16:9 đang có chữ ('{thumb_text_layers['subline']}') — quy chuẩn khuyên để trống `\"\"` tránh rối ảnh bìa."
        )
    # Check Title <-> Thumbnail 100% verbatim duplication
    full_thumb_str = " ".join(v for v in thumb_text_layers.values() if v).strip().casefold()
    if full_thumb_str and title_options:
        if full_thumb_str in title_options[0].casefold() and len(full_thumb_str) >= 12:
            warnings.append(
                "Chữ trên Thumbnail đang lặp nguyên văn một cụm dài trong Tiêu đề #1 — nên bổ trợ thay vì lặp lại."
            )

    thumb_inspection = inspect_thumbnail_file(
        selected_thumb_path,
        is_long_16x9=is_long_16x9,
        allowed_dirs=allowed_thumb_dirs,
    )
    errors.extend(thumb_inspection["errors"])
    warnings.extend(thumb_inspection["warnings"])

    # 5. Info Cards & Video Quizzes language check
    for ci, card in enumerate(studio_elements.get("info_cards") or [], 1):
        for ck in ("teaser_text", "custom_message"):
            cval = str(card.get(ck) or "").strip()
            if cval:
                errors.extend(audit_text_language_purity(f"info_cards[{ci}].{ck}", cval, expected_lang))

    for qi, qz in enumerate(studio_elements.get("video_quizzes") or [], 1):
        q_txt = str(qz.get("question") or "").strip()
        if q_txt:
            errors.extend(
                audit_text_language_purity(f"video_quizzes[{qi}].question", q_txt, expected_lang, require_primary_script=True)
            )
        for oi, opt in enumerate(qz.get("options") or [], 1):
            errors.extend(audit_text_language_purity(f"video_quizzes[{qi}].options[{oi}]", str(opt), expected_lang))
        expl = str(qz.get("explanation") or "").strip()
        if expl:
            errors.extend(audit_text_language_purity(f"video_quizzes[{qi}].explanation", expl, expected_lang))

    # 6. Companion Posts language check (supports both string and `{"body": "...", "vi_translation": "..."}` dict)
    if isinstance(companion_posts, dict):
        raw_ct = companion_posts.get("youtube_community_text")
        ct = str(raw_ct.get("body") if isinstance(raw_ct, dict) else (raw_ct or "")).strip()
        if ct:
            errors.extend(audit_text_language_purity("companion_posts.youtube_community_text", ct, expected_lang))
        poll = companion_posts.get("youtube_community_poll")
        if isinstance(poll, dict):
            pq = str(poll.get("question") or "").strip()
            if pq:
                errors.extend(audit_text_language_purity("companion_posts.poll.question", pq, expected_lang))
            for pi, po in enumerate(poll.get("options") or [], 1):
                errors.extend(audit_text_language_purity(f"companion_posts.poll.options[{pi}]", str(po), expected_lang))

    return {
        "passed": len(errors) == 0,
        "expected_language": expected_lang,
        "errors": errors,
        "warnings": warnings,
        "thumbnail_text_layers": thumb_text_layers,
        "thumbnail_inspection": thumb_inspection,
    }
