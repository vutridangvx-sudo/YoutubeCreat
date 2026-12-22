"""
YouTube Metadata SEO & Compliance Validator / Formatter (`D:\\social-video-pipeline`).

Enforces YouTube Studio hard limits & algorithm best practices across all channels:
  - Hard-blocks angle brackets (`<` and `>`) across Title, Description, Caption,
    YouTube Tags, Hashtags, and Chapters (YouTube Studio rejects `<` / `>` outright,
    including `->`, `=>`, `>=`, `<=`, `<3`, `<10%`, `>50%`, and raw HTML tags).
  - Enforces hard limits: Title <= 100 chars (optimal 50-65), Description <= 5,000 chars
    (UTF-8 API byte safety), YouTube Tags <= 500 chars total (including commas and
    YouTube's implicit quotes around multi-word tags), Hashtags <= 15 (optimal 3-5;
    YouTube ignores all if > 60).
  - Detects description keyword/tag stuffing (comma-separated tag dumps inside
    video_description violate YouTube's Spam, Deceptive Practices & Scams policy).
  - Validates explicit YouTube chapters (must start at 00:00 / 0:00, >= 3 entries,
    ascending order, >= 10s per chapter when parseable).
  - Provides clean formatting helpers for `write_post_package()` in `video_builder.py`.
"""

from __future__ import annotations

import re
from typing import Any


YOUTUBE_TITLE_HARD_MAX = 100
YOUTUBE_TITLE_OPTIMAL_MAX = 70
YOUTUBE_DESC_HARD_MAX = 5000
YOUTUBE_TAGS_HARD_MAX = 500
YOUTUBE_TAGS_SAFE_MAX = 450
YOUTUBE_HASHTAGS_RECOMMENDED_MAX = 5
YOUTUBE_HASHTAGS_HARD_MAX = 15  # YouTube ignores all > 60; > 15 is already spammy

# YouTube Studio Right-Sidebar Elements ("Chi tiết video" -> Lên lịch, Phụ đề, Màn hình kết thúc, Thẻ i, Câu đố vui)
YOUTUBE_END_SCREEN_MIN_VIDEO_SEC = 25.0
YOUTUBE_END_SCREEN_MIN_SEC = 5
YOUTUBE_END_SCREEN_MAX_SEC = 20
YOUTUBE_END_SCREEN_MAX_ELEMENTS = 4

YOUTUBE_INFO_CARDS_MAX_COUNT = 5
YOUTUBE_INFO_CARD_TEXT_HARD_MAX = 30  # Both teaser_text and custom_message are capped at 30 chars in YouTube Studio
YOUTUBE_INFO_CARD_MIN_SAFE_SEC = 45  # Avoid placing clickable exit cards inside the first 45s retention hook

YOUTUBE_QUIZ_MAX_COUNT = 10
YOUTUBE_QUIZ_QUESTION_SAFE_MAX = 150
YOUTUBE_QUIZ_MIN_OPTIONS = 2
YOUTUBE_QUIZ_MAX_OPTIONS = 4
YOUTUBE_QUIZ_OPTION_HARD_MAX = 80  # YouTube Studio text answer limit (<= 65 recommended for mobile)
YOUTUBE_QUIZ_EXPLANATION_HARD_MAX = 500

VALID_VISIBILITY_MODES = frozenset({"scheduled", "public", "unlisted", "private"})
VALID_INFO_CARD_TYPES = frozenset({"video", "playlist", "channel", "link"})

# Internal production/pipeline labels that MUST NEVER leak into public YouTube descriptions/credits
INTERNAL_PRODUCTION_LEAK_RE = re.compile(
    r"(?:\bPreset\s+[A-Z](?:/[A-Z])?\b|\bOriginal\s+Studio\s+Production\b|"
    r"\bEditorial\s+Research\s+Reference\b|\bPublic\s+Market\s+Data\s+Reference\b)",
    re.IGNORECASE,
)

_INTERNAL_PARENS_STRIP_RE = re.compile(
    r"\s*\([^)]*(?:Preset\s+[A-Z](?:/[A-Z])?|Original\s+Studio\s+Production|"
    r"Editorial\s+Research\s+Reference|Public\s+Market\s+Data\s+Reference)[^)]*\)",
    re.IGNORECASE,
)

_SELF_STUDIO_ART_LINE_RE = re.compile(
    r"(?:autorskie\s+ilustracje\s+redakcyjne|Original\s+Studio\s+Production|Preset\s+[A-Z](?:/[A-Z])?)",
    re.IGNORECASE,
)


def get_localized_credits_header(target_market: str = "vi") -> str:
    mkt = (target_market or "vi").strip().lower().split("-")[0]
    return {
        "ja": "出典・素材クレジット:",
        "vi": "Nguồn tư liệu & bản quyền:",
        "pl": "Źródła i materiały:",
        "de": "Quellen & Hinweise:",
        "ko": "출처 및 참고 자료:",
    }.get(mkt, "Sources & References:")


def sanitize_public_source_credits(raw_credits: Any, target_market: str = "vi") -> list[str]:
    """
    Format and sanitize `source_credits` for public YouTube descriptions:
      - Drops self-referential studio boilerplate lines (e.g. `Preset B`, `Original Studio Production`).
      - Strips internal license/preset parentheticals while keeping real public/editorial sources.
      - Removes `<` and `>` characters rejected by YouTube Studio.
    """
    if isinstance(raw_credits, str):
        items: list[Any] = [ln.strip() for ln in raw_credits.splitlines() if ln.strip()]
    elif isinstance(raw_credits, list):
        items = raw_credits
    else:
        return []

    clean_lines: list[str] = []
    seen: set[str] = set()
    for c in items:
        if isinstance(c, dict):
            nm = str(c.get("name") or c.get("title") or "").strip()
            lc = str(c.get("license") or "").strip()
            # Drop self-referential studio art entries
            if _SELF_STUDIO_ART_LINE_RE.search(nm) or re.fullmatch(
                r"(?:Original\s+Studio\s+Production|Internal\s+Studio)", lc, re.IGNORECASE
            ):
                continue
            # Drop internal-only license tags from public display
            if lc and INTERNAL_PRODUCTION_LEAK_RE.search(lc):
                lc = ""
            txt = f"{nm} ({lc})" if (nm and lc) else (nm or lc)
        else:
            txt = str(c).strip()
            if _SELF_STUDIO_ART_LINE_RE.search(txt):
                continue

        txt = _INTERNAL_PARENS_STRIP_RE.sub("", txt)
        txt = txt.replace("<", "").replace(">", "").strip(" -—–")
        if txt and txt.lower() not in seen:
            seen.add(txt.lower())
            clean_lines.append(txt)
    return clean_lines

# Official 15 Uploadable YouTube Studio Video Categories (`Hiện thêm -> Danh mục`)
YOUTUBE_CATEGORIES: dict[str, dict[str, Any]] = {
    "film_animation": {"id": 1, "vi": "Phim và hoạt hình", "en": "Film & Animation", "ja": "映画とアニメ", "pl": "Film i animacja", "de": "Film & Animation"},
    "autos_vehicles": {"id": 2, "vi": "Ô tô và xe cộ", "en": "Autos & Vehicles", "ja": "自動車と乗り物", "pl": "Motoryzacja", "de": "Autos & Fahrzeuge"},
    "music": {"id": 10, "vi": "Âm nhạc", "en": "Music", "ja": "音楽", "pl": "Muzyka", "de": "Musik"},
    "pets_animals": {"id": 15, "vi": "Thú cưng và động vật", "en": "Pets & Animals", "ja": "ペットと動物", "pl": "Zwierzęta", "de": "Tiere"},
    "sports": {"id": 17, "vi": "Thể thao", "en": "Sports", "ja": "スポーツ", "pl": "Sport", "de": "Sport"},
    "travel_events": {"id": 19, "vi": "Du lịch và sự kiện", "en": "Travel & Events", "ja": "旅行とイベント", "pl": "Podróże i wydarzenia", "de": "Reisen & Events"},
    "gaming": {"id": 20, "vi": "Trò chơi", "en": "Gaming", "ja": "ゲーム", "pl": "Gry", "de": "Gaming"},
    "people_blogs": {"id": 22, "vi": "Mọi người và blog", "en": "People & Blogs", "ja": "ブログ", "pl": "Ludzie i blogi", "de": "Menschen & Blogs"},
    "comedy": {"id": 23, "vi": "Hài kịch", "en": "Comedy", "ja": "コメディ", "pl": "Komedia", "de": "Komödie"},
    "entertainment": {"id": 24, "vi": "Giải trí", "en": "Entertainment", "ja": "エンターテイメント", "pl": "Rozrywka", "de": "Unterhaltung"},
    "news_politics": {"id": 25, "vi": "Tin tức và chính trị", "en": "News & Politics", "ja": "ニュースと政治", "pl": "Wiadomości i polityka", "de": "Nachrichten & Politik"},
    "howto_style": {"id": 26, "vi": "Hướng dẫn và phong cách", "en": "Howto & Style", "ja": "ハウツーとスタイル", "pl": "Poradniki i styl", "de": "Praktische Tipps & Styling"},
    "education": {"id": 27, "vi": "Giáo dục", "en": "Education", "ja": "教育", "pl": "Edukacja", "de": "Bildung"},
    "science_technology": {"id": 28, "vi": "Khoa học và công nghệ", "en": "Science & Technology", "ja": "科学と技術", "pl": "Nauka i technika", "de": "Wissenschaft & Technik"},
    "nonprofits_activism": {"id": 29, "vi": "Hoạt động phi lợi nhuận và chủ nghĩa tích cực", "en": "Nonprofits & Activism", "ja": "非営利団体と社会活動", "pl": "Działalność społeczna i non-profit", "de": "Soziales Engagement"},
}

YOUTUBE_EDUCATION_SUBTYPES: dict[str, dict[str, str]] = {
    "concept_overview": {"vi": "Tổng quan về khái niệm", "en": "Concept overview", "ja": "概念の概要", "pl": "Omówienie pojęcia", "de": "Konzeptüberblick"},
    "real_life_application": {"vi": "Ứng dụng thực tế", "en": "Real-life application", "ja": "実生活での応用", "pl": "Zastosowanie w praktyce", "de": "Praxisanwendung"},
    "problem_walkthrough": {"vi": "Giải quyết vấn đề", "en": "Problem walkthrough", "ja": "問題の解説", "pl": "Rozwiązywanie problemu", "de": "Problemlösung"},
    "tips": {"vi": "Mẹo", "en": "Tips", "ja": "ヒント", "pl": "Wskazówki", "de": "Tipps"},
    "howto": {"vi": "Hướng dẫn cách làm", "en": "How-to", "ja": "ハウツー", "pl": "Instrukcja krok po kroku", "de": "Anleitung"},
    "lecture": {"vi": "Bài giảng", "en": "Lecture", "ja": "講義", "pl": "Wykład", "de": "Vorlesung"},
}

CHANNEL_DEFAULT_CATEGORY_MAP: dict[str, tuple[str, str]] = {
    "goc_nhin_vu": ("education", "concept_overview"),
    "hokai_keizai_jp": ("education", "concept_overview"),
    "map_keizai_jp": ("education", "concept_overview"),
    "mapa_ekonomii_pl": ("education", "concept_overview"),
    "rozsadny_portfel_pl": ("education", "real_life_application"),
    "kosmos_nauka_pl": ("science_technology", ""),
    "kosmos_wissen_de": ("science_technology", ""),
    "tech_decode": ("science_technology", ""),
    "conflict_osint": ("science_technology", ""),
    "conflict_osint_jp": ("science_technology", ""),
}


def normalize_youtube_category_key(raw_val: Any) -> str | None:
    """Resolve a category key, numeric ID, or localized Vi/En/Ja/Pl/De name to a canonical `YOUTUBE_CATEGORIES` key."""
    if raw_val is None:
        return None
    if isinstance(raw_val, dict):
        cand = raw_val.get("category_key") or raw_val.get("key") or raw_val.get("id") or raw_val.get("name")
        return normalize_youtube_category_key(cand)
    s = str(raw_val).strip()
    if not s:
        return None
    low = s.casefold()
    if low in YOUTUBE_CATEGORIES:
        return low
    # Match numeric category ID
    if low.isdigit():
        num = int(low)
        for k, meta in YOUTUBE_CATEGORIES.items():
            if meta["id"] == num:
                return k
    # Match localized names or common aliases
    alias_norm = re.sub(r"[\s&/_\-]+", " ", low).strip()
    common_aliases = {
        "science and technology": "science_technology",
        "wissenschaft und technik": "science_technology",
        "khoa học & công nghệ": "science_technology",
        "khoa hoc va cong nghe": "science_technology",
        "giao duc": "education",
        "tin tuc va chinh tri": "news_politics",
        "news and politics": "news_politics",
        "moi nguoi va blog": "people_blogs",
        "people and blogs": "people_blogs",
        "huong dan va phong cach": "howto_style",
        "howto and style": "howto_style",
    }
    if alias_norm in common_aliases:
        return common_aliases[alias_norm]
    for k, meta in YOUTUBE_CATEGORIES.items():
        for lang_k in ("vi", "en", "ja", "pl", "de"):
            if low == str(meta[lang_k]).casefold():
                return k
    return None


def resolve_youtube_category_spec(
    plan: dict[str, Any],
    dna: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Resolve the effective YouTube Studio category (`Hiện thêm -> Danh mục`) for an episode,
    combining explicit `plan["youtube_category"]` overrides with `dna["pipeline_profile"]["youtube_category"]`
    and channel defaults.
    """
    box = plan.get("youtube_studio_elements") if isinstance(plan.get("youtube_studio_elements"), dict) else {}
    raw_cat = plan.get("youtube_category")
    if raw_cat is None:
        raw_cat = box.get("youtube_category") or box.get("category")

    pp = (dna or {}).get("pipeline_profile") if isinstance((dna or {}).get("pipeline_profile"), dict) else {}
    cid = str(plan.get("channel_id") or (dna or {}).get("channel_id") or "").strip()
    mkt = str(plan.get("target_market") or (dna or {}).get("target_market") or "vi").strip().lower()
    pillar = str(plan.get("pillar") or plan.get("content_pillar") or "").strip().lower()

    explicit_supplied = raw_cat is not None and (
        (isinstance(raw_cat, str) and bool(raw_cat.strip()))
        or (isinstance(raw_cat, dict) and bool(raw_cat))
        or isinstance(raw_cat, int)
    )
    cat_key = normalize_youtube_category_key(raw_cat) if explicit_supplied else None
    edu_subtype = ""
    custom_reason = ""
    if isinstance(raw_cat, dict):
        edu_subtype = str(raw_cat.get("education_type") or raw_cat.get("subtype") or "").strip().lower()
        custom_reason = str(raw_cat.get("reason") or raw_cat.get("note") or "").strip()

    if not cat_key:
        dna_cat = pp.get("youtube_category")
        cat_key = normalize_youtube_category_key(dna_cat)
        if not edu_subtype:
            if isinstance(dna_cat, dict):
                edu_subtype = str(dna_cat.get("education_type") or "").strip().lower()
            else:
                edu_subtype = str(pp.get("youtube_education_type") or "").strip().lower()

    # Smart pillar-aware auto-switch when episode didn't explicitly lock category
    if not explicit_supplied and cid == "goc_nhin_vu" and pillar in ("cong_nghe_ai", "tech", "ai"):
        cat_key = "science_technology"
        edu_subtype = ""

    if not cat_key:
        def_cat, def_edu = CHANNEL_DEFAULT_CATEGORY_MAP.get(cid, ("education", "concept_overview"))
        cat_key = def_cat
        if not edu_subtype:
            edu_subtype = def_edu

    if cat_key == "education" and not edu_subtype:
        edu_subtype = "real_life_application" if cid == "rozsadny_portfel_pl" else "concept_overview"
    elif cat_key != "education":
        edu_subtype = ""

    meta = YOUTUBE_CATEGORIES[cat_key]
    edu_meta = YOUTUBE_EDUCATION_SUBTYPES.get(edu_subtype) if edu_subtype else None

    if not custom_reason:
        if cat_key == "education":
            if cid == "goc_nhin_vu":
                custom_reason = (
                    "Định vị kênh phân tích kiến thức kinh tế - xã hội thực chứng (mở khóa tính năng Câu đố vui & tệp quảng cáo RPM tài chính/giáo dục). "
                    "Tránh chọn `Tin tức và chính trị` để không vướng kiểm duyệt quảng cáo hạn chế ($ vàng) và giữ chuẩn bình luận cá nhân theo NĐ 147/2024."
                )
            elif cid == "rozsadny_portfel_pl":
                custom_reason = (
                    "Tối ưu tệp quảng cáo Tài chính cá nhân / Ngân hàng / Tiết kiệm năng lượng tại Ba Lan (RPM cao hơn `Hướng dẫn và phong cách`) và hỗ trợ tốt `Câu đố vui`."
                )
            else:
                custom_reason = (
                    "Phân tích cơ chế kinh tế, tổ chức và địa kinh tế chuyên sâu — thu hút nhà quảng cáo tài chính/B2B/giáo dục (RPM cao, tuổi thọ tìm kiếm Evergreen) và tránh bẫy giới hạn quảng cáo của mục `Tin tức và chính trị`."
                )
        elif cat_key == "science_technology":
            if cid in ("kosmos_nauka_pl", "kosmos_wissen_de"):
                custom_reason = "Chuẩn phân loại Thiên văn học, Vật lý vũ trụ & khám phá không gian (NASA/ESA/JWST), giúp YouTube đề xuất đúng tệp khán giả yêu khoa học vũ trụ dài hạn."
            else:
                custom_reason = "Phân tích chuyên sâu công nghệ, kỹ thuật và cơ chế vận hành — khớp tệp khán giả & nhà quảng cáo Công nghệ / Khoa học."
        else:
            custom_reason = f"Phân loại nội dung khớp tệp khán giả mục `{meta['vi']}` trên YouTube."

    return {
        "explicit_supplied": explicit_supplied,
        "raw_input": raw_cat,
        "valid": (normalize_youtube_category_key(raw_cat) is not None) if explicit_supplied else True,
        "category_key": cat_key,
        "category_id": meta["id"],
        "label_vi": meta["vi"],
        "label_en": meta["en"],
        "label_market": meta.get(mkt, meta["en"]),
        "education_type_key": edu_subtype,
        "education_type_vi": edu_meta["vi"] if edu_meta else "",
        "education_type_en": edu_meta["en"] if edu_meta else "",
        "education_type_market": edu_meta.get(mkt, edu_meta["en"]) if edu_meta else "",
        "reason": custom_reason,
    }

ANGLE_BRACKET_RE = re.compile(r"[<>]")
RIVAL_PLATFORM_WORDS = ("tiktok", "douyin", "capcut", "kwai", "kuaishou")
TAG_STUFFING_LINE_RE = re.compile(
    r"(?:^|\n)\s*(?:tags?|thẻ|từ\s*khóa|keywords?)\s*[:：]\s*[^\n]{25,}",
    flags=re.IGNORECASE | re.UNICODE,
)
CHAPTER_TS_RE = re.compile(r"^\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})\b")


def extract_youtube_tags(plan: dict[str, Any]) -> list[str]:
    """Read optional `youtube_tags` (or legacy `tags`) from a script draft/plan."""
    raw = plan.get("youtube_tags")
    if raw is None:
        raw = plan.get("tags")
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",")]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw]
    else:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in items:
        if not item:
            continue
        low = item.casefold()
        if low in seen:
            continue
        seen.add(low)
        cleaned.append(item)
    return cleaned


def compute_youtube_tags_budget(tags: list[str]) -> int:
    """
    Estimate YouTube Studio's internal 500-character tag budget:
    each tag's length + 2 implicit quote chars if it contains whitespace + commas between tags.
    """
    if not tags:
        return 0
    total = 0
    for idx, t in enumerate(tags):
        if idx > 0:
            total += 1  # comma separator
        total += len(t) + (2 if re.search(r"\s", t) else 0)
    return total


def format_youtube_tags_csv(tags: list[str]) -> str:
    """Format cleaned tags as a copy-pasteable comma-separated string for YouTube Studio."""
    return ", ".join(t.strip() for t in tags if t and t.strip())


def _parse_timestamp_sec(line: str) -> int | None:
    m = CHAPTER_TS_RE.match(line or "")
    if not m:
        return None
    h = int(m.group(1) or 0)
    mins = int(m.group(2))
    secs = int(m.group(3))
    if secs >= 60 or (m.group(1) is not None and mins >= 60):
        return None
    return h * 3600 + mins * 60 + secs


def format_timestamp_mmss(seconds: float | int) -> str:
    """Format seconds as `MM:SS` (or `HH:MM:SS` when >= 1 hour)."""
    sec_int = max(0, int(round(float(seconds))))
    h, rem = divmod(sec_int, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def extract_youtube_studio_elements(plan: dict[str, Any]) -> dict[str, Any]:
    """
    Extract normalized YouTube Studio sidebar elements from `plan`:
      - `publish_schedule` (Chế độ hiển thị / Đã lên lịch)
      - `subtitles` (Phụ đề / CC)
      - `end_screen` (Màn hình kết thúc)
      - `info_cards` (Thẻ thông tin chữ `i` — distinct from `youtube_tags`)
      - `video_quizzes` (Câu đố vui tương tác trên video dài)

    Supports declaring inside `plan["youtube_studio_elements"]` or directly at top-level keys.
    """
    box = plan.get("youtube_studio_elements")
    box_dict = box if isinstance(box, dict) else {}

    sched_raw = plan.get("publish_schedule")
    if sched_raw is None:
        sched_raw = box_dict.get("publish_schedule") or box_dict.get("schedule")
    publish_schedule = dict(sched_raw) if isinstance(sched_raw, dict) else (
        {"target_window_local": str(sched_raw).strip()} if isinstance(sched_raw, str) and sched_raw.strip() else {}
    )

    subs_raw = plan.get("subtitles_config") or box_dict.get("subtitles")
    subtitles_cfg = dict(subs_raw) if isinstance(subs_raw, dict) else {}

    end_raw = plan.get("end_screen")
    if end_raw is None:
        end_raw = box_dict.get("end_screen")
    end_screen = dict(end_raw) if isinstance(end_raw, dict) else {}

    cards_raw = plan.get("info_cards")
    if cards_raw is None:
        cards_raw = box_dict.get("info_cards") or box_dict.get("cards")
    info_cards = [dict(c) for c in cards_raw if isinstance(c, dict)] if isinstance(cards_raw, list) else []

    quizzes_raw = plan.get("video_quizzes")
    if quizzes_raw is None:
        quizzes_raw = plan.get("quizzes")
    if quizzes_raw is None:
        quizzes_raw = box_dict.get("video_quizzes") or box_dict.get("quizzes") or box_dict.get("quiz")
    if isinstance(quizzes_raw, dict):
        video_quizzes = [dict(quizzes_raw)]
    elif isinstance(quizzes_raw, list):
        video_quizzes = [dict(q) for q in quizzes_raw if isinstance(q, dict)]
    else:
        video_quizzes = []

    return {
        "publish_schedule": publish_schedule,
        "subtitles": subtitles_cfg,
        "end_screen": end_screen,
        "info_cards": info_cards,
        "video_quizzes": video_quizzes,
    }


def _default_schedule_recommendation(
    market: str,
    *,
    is_long_16x9: bool,
    is_sleep_channel: bool = False,
) -> dict[str, str]:
    mkt = (market or "vi").strip().lower()
    if mkt == "ko":
        if is_long_16x9:
            return {
                "market_label": "Hàn Quốc (KST · UTC+9)",
                "target_window_local": "19:00–21:30 KST (tối ngày thường) hoặc 10:00–12:00 / 18:30–21:00 KST (Cuối tuần)",
                "vn_time_window": "17:00–19:30 giờ VN (UTC+7, ngày thường) hoặc 08:00–10:00 / 16:30–19:00 giờ VN (Cuối tuần)",
            }
        return {
            "market_label": "Hàn Quốc (KST · UTC+9)",
            "target_window_local": "07:30–08:30 KST (tàu điện ngầm sáng) hoặc 18:00–19:30 KST (tan tầm)",
            "vn_time_window": "05:30–06:30 hoặc 16:00–17:30 giờ VN (UTC+7)",
        }
    if mkt == "ja":
        if is_long_16x9:
            return {
                "market_label": "Nhật Bản (JST · UTC+9)",
                "target_window_local": "19:00–21:30 JST (Thứ Ba–Thứ Sáu) hoặc 09:30–11:30 / 18:30–21:00 JST (Cuối tuần)",
                "vn_time_window": "17:00–19:30 giờ VN (UTC+7, ngày thường) hoặc 07:30–09:30 / 16:30–19:00 giờ VN (Cuối tuần)",
            }
        return {
            "market_label": "Nhật Bản (JST · UTC+9)",
            "target_window_local": "07:30–08:30 JST (giờ tàu điện sáng) hoặc 18:00–19:30 JST",
            "vn_time_window": "05:30–06:30 hoặc 16:00–17:30 giờ VN (UTC+7)",
        }
    if mkt == "pl":
        if is_sleep_channel:
            return {
                "market_label": "Ba Lan (Europe/Warsaw · CET UTC+1 / CEST UTC+2)",
                "target_window_local": "21:30–23:00 giờ Ba Lan (khung chuẩn bị đi ngủ)",
                "vn_time_window": "03:30–05:00 sáng hôm sau giờ VN (mùa đông CET) / 02:30–04:00 sáng giờ VN (mùa hè CEST)",
            }
        if is_long_16x9:
            return {
                "market_label": "Ba Lan (Europe/Warsaw · CET UTC+1 / CEST UTC+2)",
                "target_window_local": "18:00–20:30 giờ Ba Lan (tối ngày thường) hoặc 10:00–12:00 (Chủ Nhật)",
                "vn_time_window": "00:00–02:30 sáng hôm sau giờ VN (mùa đông CET) / 23:00–01:30 giờ VN (mùa hè CEST)",
            }
        return {
            "market_label": "Ba Lan (Europe/Warsaw · CET UTC+1 / CEST UTC+2)",
            "target_window_local": "16:30–18:30 giờ Ba Lan",
            "vn_time_window": "22:30–00:30 giờ VN (CET) / 21:30–23:30 giờ VN (CEST)",
        }
    if mkt == "de":
        if is_sleep_channel:
            return {
                "market_label": "Đức / DACH (Europe/Berlin · CET UTC+1 / CEST UTC+2)",
                "target_window_local": "21:30–23:00 giờ Đức (khung chuẩn bị đi ngủ)",
                "vn_time_window": "03:30–05:00 sáng hôm sau giờ VN (mùa đông CET) / 02:30–04:00 sáng giờ VN (mùa hè CEST)",
            }
        if is_long_16x9:
            return {
                "market_label": "Đức / DACH (Europe/Berlin · CET UTC+1 / CEST UTC+2)",
                "target_window_local": "18:00–20:30 giờ Đức (tối ngày thường) hoặc 10:00–12:00 (Chủ Nhật)",
                "vn_time_window": "00:00–02:30 sáng hôm sau giờ VN (mùa đông CET) / 23:00–01:30 giờ VN (mùa hè CEST)",
            }
        return {
            "market_label": "Đức / DACH (Europe/Berlin · CET UTC+1 / CEST UTC+2)",
            "target_window_local": "16:30–18:30 giờ Đức",
            "vn_time_window": "22:30–00:30 giờ VN (CET) / 21:30–23:30 giờ VN (CEST)",
        }
    # Default Vietnam (`vi`, UTC+7)
    if is_long_16x9:
        return {
            "market_label": "Việt Nam (ICT · UTC+7)",
            "target_window_local": "19:30–21:00 (tối Thứ Ba–Thứ Năm / Chủ Nhật) hoặc 09:00–10:30 (Thứ Bảy / Chủ Nhật)",
            "vn_time_window": "19:30–21:00 hoặc 09:00–10:30 giờ VN (UTC+7)",
        }
    return {
        "market_label": "Việt Nam (ICT · UTC+7)",
        "target_window_local": "11:30–13:00 (nghỉ trưa) hoặc 18:30–20:00 (buổi tối)",
        "vn_time_window": "11:30–13:00 hoặc 18:30–20:00 giờ VN (UTC+7)",
    }


def _count_srt_cues(srt_path: Any) -> int:
    try:
        from pathlib import Path

        p = Path(srt_path)
        if not p.is_file():
            return 0
        txt = p.read_text(encoding="utf-8", errors="ignore").strip()
        if not txt:
            return 0
        return sum(1 for line in txt.splitlines() if "-->" in line)
    except Exception:
        return 0


def build_youtube_studio_elements_markdown(
    plan: dict[str, Any],
    *,
    duration_s: float,
    srt_path: Any | None = None,
    dna: dict[str, Any] | None = None,
    scene_timeline: list[dict[str, Any]] | None = None,
) -> str:
    """
    Render the 5 YouTube Studio sidebar sections matching the exact YouTube Studio UI order:
      1. Chế độ hiển thị -> Đã lên lịch (Visibility / Schedule)
      2. Phụ đề (Subtitles / .srt upload)
      3. Màn hình kết thúc (End screen)
      4. Thẻ (Info Cards — chữ `i`, distinct from SEO Tags)
      5. Câu đố vui (Interactive Video Quiz)
    """
    from pathlib import Path

    elems = extract_youtube_studio_elements(plan)
    cid = str(plan.get("channel_id") or (dna or {}).get("channel_id") or "").strip()
    mkt = str(plan.get("target_market") or (dna or {}).get("target_market") or "vi").strip().lower()
    v_fmt = str(plan.get("video_format") or "short_9x16").strip().lower()
    is_long = v_fmt == "long_16x9"
    ck_pol = (
        ((dna or {}).get("pipeline_profile") or {}).get("companion_kit")
        if isinstance(((dna or {}).get("pipeline_profile") or {}).get("companion_kit"), dict)
        else {}
    )
    is_sleep = str(ck_pol.get("companion_short_policy") or "") == "optional_sleep_safe" or cid in ("kosmos_nauka_pl", "kosmos_wissen_de")
    vis_rules = (dna or {}).get("visual_and_editing_rules") if isinstance((dna or {}).get("visual_and_editing_rules"), dict) else {}
    burn_subs = bool(
        plan.get("burn_subtitles")
        if plan.get("burn_subtitles") is not None
        else vis_rules.get("burn_subtitles_long" if is_long else "burn_subtitles_short", mkt == "ja")
    )

    def _clean_ab(s: Any) -> str:
        return str(s or "").replace("<", "").replace(">", "").strip()

    # --- 0. Danh mục Video (Hiện thêm -> Danh mục) ---
    cat_spec = resolve_youtube_category_spec(plan, dna=dna)
    mkt_cat_note = (
        f" · Giao diện bản địa: `{cat_spec['label_market']}`"
        if mkt not in ("vi", "en") and cat_spec["label_market"] != cat_spec["label_en"]
        else ""
    )
    edu_sub_line = ""
    if cat_spec["category_key"] == "education" and cat_spec["education_type_vi"]:
        edu_mkt_tail = (
            f" / `{cat_spec['education_type_market']}`"
            if mkt not in ("vi", "en") and cat_spec["education_type_market"] != cat_spec["education_type_en"]
            else ""
        )
        edu_sub_line = (
            f"\n- **Loại video Giáo dục (`Type` — mở ra ngay dưới ô Danh mục):** "
            f"**`{cat_spec['education_type_vi']}`** (`{cat_spec['education_type_en']}`{edu_mkt_tail})"
        )
    cat_md = (
        "### 3b.0. Danh mục Video (`Hiện thêm → Danh mục`)\n"
        f"- **Danh mục cần chọn trong YouTube Studio:** **`{cat_spec['label_vi']}`** "
        f"(`{cat_spec['label_en']}`{mkt_cat_note} · Category ID `{cat_spec['category_id']}`)"
        f"{edu_sub_line}\n"
        f"- **Lý do thuật toán & RPM quảng cáo:** {_clean_ab(cat_spec['reason'])}"
    )

    # --- 1. Chế độ hiển thị / Đã lên lịch ---
    sched = elems["publish_schedule"]
    vis_mode = _clean_ab(sched.get("visibility") or "scheduled").lower()
    vis_label_map = {
        "scheduled": "Đã lên lịch (Scheduled — Khuyến nghị chuẩn)",
        "public": "Công khai ngay (Public)",
        "unlisted": "Không công khai (Unlisted)",
        "private": "Riêng tư (Private)",
    }
    vis_label = vis_label_map.get(vis_mode, "Đã lên lịch (Scheduled)")
    premiere_flag = bool(sched.get("premiere", False))
    def_sched = _default_schedule_recommendation(mkt, is_long_16x9=is_long, is_sleep_channel=is_sleep)
    local_win = _clean_ab(sched.get("target_window_local") or sched.get("publish_at") or def_sched["target_window_local"])
    vn_win = _clean_ab(sched.get("vn_time_window") or def_sched["vn_time_window"])
    sched_note = _clean_ab(
        sched.get("note")
        or "Tải video lên ở chế độ Đã lên lịch trước giờ mở công khai tối thiểu 1–2 tiếng để YouTube xử lý xong chuẩn VP9/HD, quét bản quyền và lập chỉ mục phụ đề `.srt`."
    )

    sched_md = (
        "### 3b.1. Chế độ hiển thị (`Đã lên lịch`)\n"
        f"- **Chế độ chọn trong YouTube Studio:** **`{vis_label}`**\n"
        f"- **Đặt làm Công chiếu (`Premiere`):** `{'BẬT (có người trực live chat)' if premiere_flag else 'TẮT (khuyến nghị mặc định để người xem vào thẳng nội dung 0–5s)'}`\n"
        f"- **Khung giờ vàng thị trường đích ({def_sched['market_label']}):** `{local_win}`\n"
        f"- **Giờ cài đặt tương ứng tại Việt Nam (`UTC+7`):** **`{vn_win}`**\n"
        f"- **Lưu ý vận hành:** {sched_note}"
    )

    # --- 2. Phụ đề (Subtitles / CC) ---
    lang_label_map = {
        "vi": "Tiếng Việt (Vietnamese — `vi`)",
        "ja": "Tiếng Nhật (日本語 — `ja`)",
        "pl": "Tiếng Ba Lan (Polski — `pl`)",
        "de": "Tiếng Đức (Deutsch — `de`)",
        "id": "Tiếng Indonesia (Bahasa Indonesia — `id`)",
        "en": "Tiếng Anh (English — `en`)",
    }
    lang_label = str(elems["subtitles"].get("language_label") or lang_label_map.get(mkt, f"Ngôn ngữ gốc (`{mkt}`)"))
    srt_p = Path(srt_path) if srt_path else None
    has_srt = bool(srt_p and srt_p.is_file() and srt_p.stat().st_size > 0)
    cue_count = _count_srt_cues(srt_p) if has_srt else 0
    srt_size_kb = round(srt_p.stat().st_size / 1024.0, 1) if has_srt and srt_p else 0.0
    burn_note = (
        "Video đã bật telop cháy trên hình theo chuẩn Nhật Bản, **nhưng vẫn nên tải `subtitles.srt` lên mục Phụ đề** để YouTube index chính xác 100% từ khóa Kanji/số liệu và bật dịch tự động."
        if burn_subs
        else "Kênh áp dụng **Clean Frame Default (không đốt chữ đè lên đồ họa)** — **bắt buộc tải `subtitles.srt` lên mục Phụ đề** để khán giả bật/tắt CC sạch và giúp thuật toán YouTube đọc chuẩn thực thể."
    )
    if has_srt and srt_p is not None:
        subs_file_line = f"- **File `.srt` sạch đã đồng bộ (`{cue_count}` câu · `{srt_size_kb} KB`):** `{srt_p.resolve()}`"
    else:
        subs_file_line = "- **File `.srt`:** *(Chưa tìm thấy `subtitles.srt` trong thư mục xuất — kiểm tra lại bước build)*"
    subs_md = (
        "### 3b.2. Phụ đề (`Subtitles`)\n"
        f"{subs_file_line}\n"
        f"- **Ngôn ngữ video & phụ đề:** `{lang_label}`\n"
        "- **Thao tác trong YouTube Studio:** Bấm bút chì mục **`Phụ đề`** → **`Tải tệp lên (Upload file)`** → Chọn **`Có mốc thời gian (With timing)`** → Chọn file `subtitles.srt` ở trên.\n"
        f"- **Vai trò thuật toán:** {burn_note}"
    )

    # --- 3. Màn hình kết thúc (End screen) ---
    end_cfg = elems["end_screen"]
    if not is_long or duration_s < YOUTUBE_END_SCREEN_MIN_VIDEO_SEC:
        end_md = (
            "### 3b.3. Màn hình kết thúc (`End screen`)\n"
            "- **Trạng thái áp dụng:** **`Không gắn Màn hình kết thúc 16:9`** "
            f"({'định dạng Shorts `9:16`' if not is_long else f'thời lượng `{duration_s:.1f}s` dưới 25s tối thiểu của YouTube'}).\n"
            "- **Thay thế chuẩn cho Shorts:** Sử dụng mục **`Video có liên quan (Related video)`** ngay bên dưới để trỏ thẳng khán giả sang tập Video Dài `16:9` gốc."
        )
    else:
        default_end_dur = 10 if duration_s < 90 else (12 if is_sleep else 15)
        raw_end_dur = int(round(float(end_cfg.get("duration_sec") or default_end_dur)))
        end_dur = max(
            YOUTUBE_END_SCREEN_MIN_SEC,
            min(YOUTUBE_END_SCREEN_MAX_SEC, min(raw_end_dur, int(max(YOUTUBE_END_SCREEN_MIN_SEC, duration_s - 5)))),
        )
        start_es = max(0.0, duration_s - end_dur)
        window_str = f"{format_timestamp_mmss(start_es)} – {format_timestamp_mmss(duration_s)}"
        raw_elements = end_cfg.get("elements") if isinstance(end_cfg.get("elements"), list) else []
        if raw_elements:
            elem_lines = []
            for idx, el in enumerate(raw_elements[:YOUTUBE_END_SCREEN_MAX_ELEMENTS], 1):
                if isinstance(el, dict):
                    etype = _clean_ab(el.get("type") or "video_best_for_viewer")
                    ehint = _clean_ab(el.get("target_hint") or el.get("note") or el.get("title") or "")
                    elem_lines.append(f"  {idx}. `{etype}`" + (f" — {ehint}" if ehint else ""))
                else:
                    elem_lines.append(f"  {idx}. {_clean_ab(el)}")
        else:
            elem_lines = [
                "  1. **`Video: Phù hợp nhất với người xem (Best for viewer)`** *(đặt bên trái — để YouTube tự khớp lịch sử xem từng người)*",
                "  2. **`Video cụ thể hoặc Danh sách phát cùng chủ đề (Playlist)`** *(đặt bên phải — kéo xem chuỗi tập cùng Pillar)*",
                "  3. **`Nút Đăng ký (Subscribe)`** *(góc dưới hoặc giữa)*",
            ]
        bridge_note = _clean_ab(end_cfg.get("verbal_bridge") or "")
        bridge_line = f"\n- **Câu bắc cầu giữ chân cuối bài:** {bridge_note}" if bridge_note else ""
        sleep_es_note = (
            f"\n- **Lưu ý kênh Nghe ngủ (`{cid or 'kosmos_nauka_pl'}`):** Giữ nền tối dịu ở 12s cuối, chỉ gắn 1 Playlist nghe ngủ liên tục + 1 Video phù hợp nhất để không làm chói mắt người đang ngủ."
            if is_sleep
            else ""
        )
        if burn_subs:
            template_pick_line = (
                "- **Mẫu bố cục bấm chọn trên popup YouTube Studio:** **`Ô Hàng 1 — Cột Phải: 1 video, 1 đăng ký (nằm ở NỬA TRÊN khung hình)`** "
                "*(ô Video góc trên-trái, nút tròn Đăng ký góc trên-phải — kéo nhẹ nút tròn xuống dưới watermark góc phải; "
                "**KHÔNG chọn ô Hàng 1 — Cột Trái ở nửa dưới** để tránh che khuất dòng phụ đề telop cháy ở đáy màn hình! Khi kênh đã có ≥ 3 video dài có thể chọn mẫu `2 video` và kéo lên nửa trên)*.\n"
            )
        else:
            template_pick_line = (
                "- **Mẫu bố cục bấm chọn trên popup YouTube Studio:** "
                "**`Ô Hàng 1 — Cột Phải: 1 video, 1 đăng ký (nửa trên)`** *(khi kênh mới có 1–2 video đã đăng)* "
                "hoặc **`Ô Hàng 2 — Cột Phải: 2 video`** *(khi kênh đã có ≥ 3 video dài, kèm `+ Thành phần → Đăng ký`)*.\n"
            )
        end_md = (
            "### 3b.3. Màn hình kết thúc (`End screen`)\n"
            f"- **Khung thời gian cài đặt (`{end_dur}s` cuối):** **`{window_str}`**\n"
            + template_pick_line
            + "- **Cấu hình từng phần tử sau khi bấm chọn mẫu:**\n"
            + "\n".join(elem_lines)
            + bridge_line
            + sleep_es_note
        )

    # --- 4. Thẻ chữ (i) — Info Cards ---
    cards = elems["info_cards"]
    if not is_long or duration_s < 60.0:
        cards_md = (
            "### 3b.4. Thẻ thông tin chữ `(i)` (`Info Cards` — khác với ô Thẻ SEO ở mục 2c)\n"
            "- **Trạng thái áp dụng:** **`Không gắn Thẻ (i)`** trên video ngắn dưới 60s / Shorts `9:16` để giữ trọn tỷ lệ xem hết 100%."
        )
    elif cards:
        card_lines = []
        for idx, c in enumerate(cards[:YOUTUBE_INFO_CARDS_MAX_COUNT], 1):
            ts = _clean_ab(c.get("time") or "03:00")
            ctype = _clean_ab(c.get("card_type") or c.get("type") or "video")
            target = _clean_ab(c.get("target_hint") or c.get("target") or "Video / Danh sách phát cùng Pillar")
            teaser = _clean_ab(c.get("teaser_text") or "")
            msg = _clean_ab(c.get("custom_message") or "")
            extra_txt = []
            if teaser:
                extra_txt.append(f"Văn bản giới thiệu (`{len(teaser)}/30`): `{teaser}`")
            if msg:
                extra_txt.append(f"Thông điệp tùy chỉnh (`{len(msg)}/30`): `{msg}`")
            tail = (" · " + " | ".join(extra_txt)) if extra_txt else ""
            card_lines.append(f"- **Thẻ #{idx} tại `{ts}`** (`{ctype}` → {target}){tail}")
        cards_md = (
            "### 3b.4. Thẻ thông tin chữ `(i)` (`Info Cards` — khác với ô Thẻ SEO ở mục 2c)\n"
            + "\n".join(card_lines)
            + "\n- **Nguyên tắc giữ AVD:** Không đặt Thẻ `(i)` trong `00:00–00:45` đầu video; chỉ đặt tại điểm chuyển ý từ giữa đến cuối bài."
        )
    elif is_sleep:
        early_ts = format_timestamp_mmss(min(max(60.0, duration_s * 0.15), 180.0))
        cards_md = (
            "### 3b.4. Thẻ thông tin chữ `(i)` (`Info Cards` — khác với ô Thẻ SEO ở mục 2c)\n"
            f"- **Chính sách kênh Nghe ngủ (`{cid or 'kosmos_nauka_pl'}`):** Để trống `0` thẻ giữa/cuối bài (hoặc chỉ đặt tối đa **1 thẻ Playlist** thật sớm quanh **`{early_ts}`**) để không bật thông báo sáng màn hình khi khán giả đã nhắm mắt."
        )
    else:
        default_teaser_by_mkt = {
            "vi": ("Xem thêm phân tích cùng chủ đề", "Đào sâu cơ chế liên quan"),
            "ja": ("関連する構造解説はこちら", "あわせて見たい深掘り回"),
            "pl": ("Zobacz powiązaną analizę", "Więcej danych w serii"),
            "de": ("Passende Analyse ansehen", "Mehr aus dieser Reihe"),
        }
        t1_txt, m1_txt = default_teaser_by_mkt.get(mkt, ("Related deep-dive video", "Watch next in this series"))
        slot1_s = max(50.0, duration_s * 0.48)
        slot2_s = max(slot1_s + 30.0, duration_s * 0.78)
        slot_lines = [
            f"- **Gợi ý Thẻ #1 tại `{format_timestamp_mmss(slot1_s)}`** (`video` cùng Pillar) · Văn bản giới thiệu (`{len(t1_txt)}/30`): `{t1_txt}` | Thông điệp tùy chỉnh (`{len(m1_txt)}/30`): `{m1_txt}`"
        ]
        if duration_s >= 240.0 and slot2_s < duration_s - 25.0:
            slot_lines.append(
                f"- **Gợi ý Thẻ #2 tại `{format_timestamp_mmss(slot2_s)}`** (`playlist` danh sách phát chính của kênh) · Giữ luồng xem liên hoàn trước khi vào kết bài."
            )
        cards_md = (
            "### 3b.4. Thẻ thông tin chữ `(i)` (`Info Cards` — khác với ô Thẻ SEO ở mục 2c)\n"
            + "\n".join(slot_lines)
            + "\n- *(Mẹo: Khai báo mảng `\"info_cards\"` trong `script_plan.json` để ghim chính xác mốc giây và chữ giới thiệu ≤ 30 ký tự theo từng câu thoại).*"
        )

    # --- 5. Câu đố vui (Video Quizzes) ---
    quizzes = elems["video_quizzes"]
    if not is_long:
        quiz_md = (
            "### 3b.5. Câu đố vui (`Quiz`)\n"
            "- **Trạng thái áp dụng:** Tính năng **`Câu đố vui`** trong Video Elements dành cho Video Dài `16:9` (với tương tác nhanh dạng bình chọn rời, dùng mục **YouTube Community Poll** trong `social_posts.md`)."
        )
    elif quizzes:
        q_blocks: list[str] = []
        for q_idx, q in enumerate(quizzes[:YOUTUBE_QUIZ_MAX_COUNT], 1):
            q_ts = _clean_ab(q.get("time") or format_timestamp_mmss(max(45.0, duration_s * 0.38)))
            q_text = _clean_ab(q.get("question") or "")
            opts = [_clean_ab(o) for o in (q.get("options") or []) if _clean_ab(o)]
            corr_idx = int(q.get("correct_index", 0) or 0)
            expl = _clean_ab(q.get("explanation") or "")
            opt_lines = []
            for oi, opt in enumerate(opts):
                letter = chr(ord("A") + oi)
                badge = " **`[ĐÁP ÁN ĐÚNG ✓]`**" if oi == corr_idx else ""
                opt_lines.append(f"  - **{letter}.** `{opt}` *({len(opt)}/80 ký tự)*{badge}")
            expl_line = (
                f"\n  - **Giải thích đáp án đúng (`{len(expl)}/500` ký tự):** `{expl}`"
                if expl
                else ""
            )
            q_blocks.append(
                f"- **Câu đố #{q_idx} — Đặt tại mốc `{q_ts}`:**\n"
                f"  - **Câu hỏi:** `{q_text}`\n"
                + "\n".join(opt_lines)
                + expl_line
            )
        quiz_md = (
            "### 3b.5. Câu đố vui (`Quiz` — Tăng tương tác trực tiếp trên trang xem)\n"
            "- **Lưu ý YouTube Studio:** Sau khi bấm **Lưu (Save)** Câu đố vui, YouTube **không cho sửa chữ trực tiếp** (muốn sửa phải xóa tạo lại). Hãy copy nguyên văn các dòng đã kiểm định dưới đây:\n\n"
            + "\n\n".join(q_blocks)
        )
    elif is_sleep:
        quiz_md = (
            "### 3b.5. Câu đố vui (`Quiz`)\n"
            f"- **Chính sách kênh Nghe ngủ (`{cid or 'kosmos_nauka_pl'}`):** **`Không bật Câu đố vui giữa/cuối video`** để bảo vệ trải nghiệm nghe thư giãn / đi vào giấc ngủ (nếu muốn đố kiến thức vũ trụ, chỉ đặt 1 câu thật sớm trong `01:00–02:30` hoặc đăng ở Tab Cộng đồng)."
        )
    else:
        rec_ts = format_timestamp_mmss(max(35.0, min(duration_s * 0.40, max(35.0, duration_s - 25.0))))
        quiz_md = (
            "### 3b.5. Câu đố vui (`Quiz` — Tăng tương tác trực tiếp trên trang xem)\n"
            f"- **Mốc đặt gợi ý:** **`{rec_ts}`** *(ngay trước hoặc sau đoạn bóc tách con số nghịch lý đắt giá nhất trong bài)*.\n"
            "- **Cấu hình chuẩn YouTube Studio:** `1–2` câu hỏi trắc nghiệm · `3–4` đáp án (`≤ 80` ký tự/đáp án, tối ưu `≤ 65` ký tự) · chọn `1` đáp án đúng + Giải thích ngắn (`≤ 500` ký tự, không chứa dấu ngoặc nhọn).\n"
            "- *(Khai báo mảng `\"video_quizzes\"` trong `script_draft.json` / `script_plan.json` khi viết kịch bản để tự động xuất sẵn câu hỏi + đáp án + lời giải copy-paste tại đây!)*"
        )

    return (
        "## 3b. Thông Số Cài Đặt YouTube Studio (Danh Mục · Lên Lịch · Phụ Đề · Màn Hình Kết Thúc · Thẻ (i) · Câu Đố Vui)\n\n"
        f"{cat_md}\n\n{sched_md}\n\n{subs_md}\n\n{end_md}\n\n{cards_md}\n\n{quiz_md}\n"
    )


def _is_shouty_all_caps(text: str) -> bool:
    letters = [ch for ch in text if ch.isalpha()]
    if len(letters) < 12:
        return False
    upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
    return upper_ratio >= 0.78


def _has_comma_keyword_dump(desc: str) -> bool:
    """Detect spammy comma-separated keyword stuffing blocks inside a YouTube description."""
    if TAG_STUFFING_LINE_RE.search(desc):
        return True
    for raw_line in desc.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or CHAPTER_TS_RE.match(line):
            continue
        # A single line with >= 8 commas and short fragments (avg <= 4 words) is a classic tag dump
        parts = [p.strip() for p in line.split(",") if p.strip()]
        if len(parts) >= 9:
            avg_words = sum(len(p.split()) for p in parts) / len(parts)
            if avg_words <= 4.2:
                return True
    return False


def audit_youtube_metadata(
    plan: dict[str, Any],
    *,
    label_prefix: str = "",
) -> dict[str, Any]:
    """
    Audit titles, description, caption, youtube_tags, hashtags, and explicit chapters
    against YouTube Studio hard restrictions and algorithm optimization guidelines.

    Returns:
      {
        "hard_errors": list[str],
        "warnings": list[str],
        "stats": dict[str, Any],
      }
    """
    prefix = f"[{label_prefix}] " if label_prefix else ""
    hard_errors: list[str] = []
    warnings: list[str] = []

    # Original-fiction story channels use 70–100 char 【スカッとする話】 titles; the 100-char hard cap still applies.
    from fiction_guard import is_original_fiction

    _fiction_long_titles = is_original_fiction(plan)

    titles = [
        str(t).strip()
        for t in (plan.get("title_options") or ([plan["title"]] if plan.get("title") else []))
        if str(t).strip()
    ]
    video_description = (plan.get("video_description") or "").strip()
    caption = (plan.get("caption") or "").strip()
    pinned_comment = (plan.get("pinned_comment") or "").strip()
    tags = extract_youtube_tags(plan)
    raw_hashtags = plan.get("hashtags") or []
    hashtags = [str(h).strip() for h in raw_hashtags if str(h).strip()]
    explicit_chapters = plan.get("chapters") or []

    # 1. Angle brackets (`<` and `>`) — HARD REJECTION by YouTube Studio
    fields_to_check: list[tuple[str, str]] = [
        *[(f"title_options[{i + 1}] ('{t[:28]}')", t) for i, t in enumerate(titles)],
        ("video_description", video_description),
        ("caption", caption),
        *[(f"youtube_tags[{i + 1}] ('{tg[:24]}')", tg) for i, tg in enumerate(tags)],
        *[(f"hashtags[{i + 1}] ('{h[:24]}')", h) for i, h in enumerate(hashtags)],
    ]
    for idx, ch in enumerate(explicit_chapters):
        ch_txt = (
            f"{ch.get('time', '')} {ch.get('title', '')}".strip()
            if isinstance(ch, dict)
            else str(ch).strip()
        )
        if ch_txt:
            fields_to_check.append((f"chapters[{idx + 1}]", ch_txt))

    for field_name, val in fields_to_check:
        if val and ANGLE_BRACKET_RE.search(val):
            hard_errors.append(
                f"{prefix}Phát hiện dấu ngoặc nhọn `<` hoặc `>` trong `{field_name}` — "
                f"YouTube Studio cấm tuyệt đối `<` / `>` (kể cả `->`, `=>`, `>=`, `<=`, `<3`). "
                f"Hãy đổi sang `→`, `≥`, `≤` hoặc diễn đạt bằng chữ tiếng Việt."
            )

    # 2. Title length, ALL CAPS, markdown/spam punctuation, proper-noun typos & hashtag clutter
    _VI_PROPER_TYPO_MAP: tuple[tuple[str, str], ...] = (
        (r"\bViệt nam\b", "Việt Nam"),
        (r"\bviệt nam\b", "Việt Nam"),
        (r"\bHà nội\b", "Hà Nội"),
        (r"\bSài gòn\b", "Sài Gòn"),
        (r"\bĐà nẵng\b", "Đà Nẵng"),
        (r"\bTrung quốc\b", "Trung Quốc"),
        (r"\bNhật bản\b", "Nhật Bản"),
        (r"\bHàn quốc\b", "Hàn Quốc"),
        (r"\bHưng yên\b", "Hưng Yên"),
        (r"\bHải phòng\b", "Hải Phòng"),
        (r"\bvingroup\b", "Vingroup"),
        (r"\bvinfast\b", "VinFast"),
    )
    for i, t in enumerate(titles):
        for pat_typo, fixed_name in _VI_PROPER_TYPO_MAP:
            if re.search(pat_typo, t):
                hard_errors.append(
                    f"{prefix}Tiêu đề #{i + 1} sai chính tả/viết hoa tên riêng -> phải viết chuẩn `{fixed_name}` ('{t[:55]}')."
                )
                break
        if len(t) > YOUTUBE_TITLE_HARD_MAX:
            hard_errors.append(
                f"{prefix}Tiêu đề #{i + 1} dài {len(t)} ký tự > giới hạn cứng {YOUTUBE_TITLE_HARD_MAX} ký tự của YouTube ('{t[:40]}...')."
            )
        elif len(t) > YOUTUBE_TITLE_OPTIMAL_MAX and not _fiction_long_titles:
            warnings.append(
                f"{prefix}Tiêu đề #{i + 1} dài {len(t)} ký tự (> {YOUTUBE_TITLE_OPTIMAL_MAX} ký tự) — "
                f"dễ bị cắt cụt trên điện thoại; tối ưu nên trong khoảng 50–65 ký tự."
            )
        if _is_shouty_all_caps(t):
            warnings.append(
                f"{prefix}Tiêu đề #{i + 1} viết HOA gần như toàn bộ (ALL CAPS) — dễ bị đánh giá spam/clickbait kém uy tín trên YouTube."
            )
        if re.search(r"[!?]{3,}", t):
            warnings.append(
                f"{prefix}Tiêu đề #{i + 1} lạm dụng chuỗi dấu cảm thán/hỏi (`!!!`/`???`) — nên bỏ để giữ uy tín kênh."
            )
        if "#" in t:
            warnings.append(
                f"{prefix}Tiêu đề #{i + 1} chứa `#hashtag` — nên chuyển hashtag xuống cuối phần Mô tả để tiêu đề sạch, tối ưu CTR."
            )

    # 3. Description length, above-the-fold hook & anti-keyword-stuffing
    if video_description:
        if len(video_description) > YOUTUBE_DESC_HARD_MAX:
            hard_errors.append(
                f"{prefix}`video_description` dài {len(video_description)} ký tự > giới hạn cứng {YOUTUBE_DESC_HARD_MAX} ký tự của YouTube."
            )
        elif len(video_description.encode("utf-8")) > YOUTUBE_DESC_HARD_MAX:
            warnings.append(
                f"{prefix}`video_description` vượt 5.000 bytes UTF-8 ({len(video_description.encode('utf-8'))} bytes) — "
                f"YouTube Data API có thể từ chối; hãy rút gọn dưới ~2.500 ký tự."
            )
        if _has_comma_keyword_dump(video_description):
            hard_errors.append(
                f"{prefix}`video_description` có dấu hiệu nhồi danh sách từ khóa/tag ngăn cách dấu phẩy — "
                f"vi phạm chính sách Spam, Deceptive Practices & Scams của YouTube! Hãy chuyển từ khóa vào mảng `youtube_tags`."
            )
        if re.search(r"[*_~`{}]", video_description):
            warnings.append(
                f"{prefix}`video_description` còn ký tự markdown/ngoặc nhọn lạ (`*`, `_`, `~`, `` ` ``, `{{`, `}}`) — "
                f"hãy dùng văn bản thuần tự nhiên."
            )

    # 4. YouTube Tags (`youtube_tags`) validation (optional field, strict when supplied)
    tags_budget = compute_youtube_tags_budget(tags)
    if tags:
        if tags_budget > YOUTUBE_TAGS_HARD_MAX:
            hard_errors.append(
                f"{prefix}`youtube_tags` vượt giới hạn cứng 500 ký tự của YouTube (ước tính {tags_budget}/500 ký tự gồm dấu phẩy & ngoặc kép ngầm). Hãy lược bớt còn 5–12 thẻ tinh gọn."
            )
        elif tags_budget > YOUTUBE_TAGS_SAFE_MAX:
            warnings.append(
                f"{prefix}`youtube_tags` sát trần 500 ký tự ({tags_budget}/500) — nên giữ <= {YOUTUBE_TAGS_SAFE_MAX} ký tự để tránh vượt ngưỡng khi dán vào YouTube Studio."
            )
        if len(tags) > 15:
            warnings.append(
                f"{prefix}`youtube_tags` có {len(tags)} thẻ — YouTube khuyến nghị chất lượng hơn số lượng (tối ưu 5–12 thẻ sát chủ đề, tránh spam)."
            )
        for tg in tags:
            if tg.startswith("#"):
                hard_errors.append(
                    f"{prefix}Thẻ YouTube `{tg}` chứa dấu `#` — ô Tags của YouTube Studio không dùng `#` (chỉ dùng `#` trong mảng `hashtags`)."
                )
            if "," in tg:
                hard_errors.append(
                    f"{prefix}Thẻ YouTube `{tg}` chứa dấu phẩy `,` — YouTube sẽ tự cắt thành nhiều thẻ vỡ nghĩa."
                )
            low_tg = tg.lower()
            for rv in RIVAL_PLATFORM_WORDS:
                if re.search(rf"\b{rv}\b", low_tg):
                    hard_errors.append(
                        f"{prefix}Thẻ YouTube `{tg}` nhắc nền tảng đối thủ `{rv}`."
                    )

    # 5. Hashtags & Format-Consistency Pre-Publish Gate (block #Shorts / short-form copy in 16:9 Long)
    vid_fmt = str(plan.get("video_format") or plan.get("aspect_ratio") or "").strip().lower()
    is_long_16x9 = (
        vid_fmt in ("long_16x9", "16:9", "16x9", "landscape")
        or (int(plan.get("canvas_width") or 0) > int(plan.get("canvas_height") or 0))
    )
    if is_long_16x9:
        if video_description and re.search(
            r"(?:trong\s+chưa\s+đầy\s+[12]\s+phút|trong\s+(?:60|90)\s+giây|video\s+ngắn\s+này|#shorts\b)",
            video_description,
            re.IGNORECASE,
        ):
            hard_errors.append(
                f"{prefix}Pre-Publish Gate: Video dài 16:9 nhưng `video_description` bị dán nhầm nội dung/hashtag của bản Shorts (`trong chưa đầy 2 phút` / `#Shorts`). Hãy viết mô tả riêng cho bản 16:9!"
            )
        for h in hashtags:
            if h.lstrip("#").strip().lower() in ("shorts", "short", "youtubeshort", "youtubeshorts"):
                hard_errors.append(
                    f"{prefix}Pre-Publish Gate: Video dài 16:9 bị gắn thẻ `{h}` — sẽ làm loạn tín hiệu thuật toán YouTube! Hãy xóa `{h}` khỏi `hashtags`."
                )

    if len(hashtags) > YOUTUBE_HASHTAGS_HARD_MAX:
        hard_errors.append(
            f"{prefix}Quá nhiều `hashtags` ({len(hashtags)} > {YOUTUBE_HASHTAGS_HARD_MAX}) — dễ bị đánh giá over-tagging/spam (YouTube chỉ hiện tối đa 3 hashtag trên tiêu đề và hủy toàn bộ nếu > 60)."
        )
    elif len(hashtags) > YOUTUBE_HASHTAGS_RECOMMENDED_MAX:
        warnings.append(
            f"{prefix}Có {len(hashtags)} `hashtags` — tối ưu YouTube là 3–5 hashtag sát chủ đề đặt ở cuối mô tả."
        )
    for h in hashtags:
        clean_h = h[1:] if h.startswith("#") else h
        if re.search(r"\s", clean_h):
            hard_errors.append(
                f"{prefix}Hashtag `{h}` chứa khoảng trắng — hashtag YouTube phải viết liền không dấu cách."
            )
        low_h = clean_h.lower()
        for rv in RIVAL_PLATFORM_WORDS:
            if rv in low_h:
                hard_errors.append(
                    f"{prefix}Hashtag `{h}` chứa tên nền tảng đối thủ `{rv}`."
                )

    # 6. Explicit & Embedded Chapters validation (Pre-Publish Gate: >=5 real chapters from 00:00 on long 16:9)
    embedded_desc_secs: list[int] = []
    if video_description:
        for raw_ln in video_description.splitlines():
            ts_val = _parse_timestamp_sec(raw_ln.strip())
            if ts_val is not None:
                embedded_desc_secs.append(ts_val)

    full_narr_text = " ".join(
        str(sc.get("narration") or "") for sc in (plan.get("scenes") or []) if isinstance(sc, dict)
    ).strip() or str(plan.get("narration") or "").strip()
    is_full_long_ep = is_long_16x9 and (len(full_narr_text.split()) >= 450 or len(plan.get("scenes") or []) >= 10)

    if explicit_chapters or embedded_desc_secs or is_full_long_ep:
        parsed_secs: list[int] = []
        if explicit_chapters:
            for ch in explicit_chapters:
                if isinstance(ch, dict):
                    if ch.get("time"):
                        s = _parse_timestamp_sec(str(ch["time"]))
                    elif ch.get("start_s") is not None:
                        s = int(round(float(ch["start_s"])))
                    else:
                        s = None
                else:
                    s = _parse_timestamp_sec(str(ch))
                if s is not None:
                    parsed_secs.append(s)
        elif embedded_desc_secs:
            parsed_secs = list(embedded_desc_secs)

        min_ch_needed = 5 if is_long_16x9 else 3
        if is_full_long_ep and len(parsed_secs) < min_ch_needed:
            hard_errors.append(
                f"{prefix}Pre-Publish Gate: Video dài 16:9 bắt buộc có tối thiểu {min_ch_needed} mốc chia chương (`chapters` hoặc mốc `00:00` trong `video_description`), hiện mới có {len(parsed_secs)} mốc!"
            )
        if parsed_secs:
            if parsed_secs[0] != 0:
                hard_errors.append(
                    f"{prefix}Danh sách `chapters` bắt buộc phải mở đầu tại `00:00` để YouTube kích hoạt thanh phân chương."
                )
            elif len(parsed_secs) < min_ch_needed and not is_full_long_ep:
                warnings.append(
                    f"{prefix}Danh sách `chapters` mới có {len(parsed_secs)} mốc — khuyến nghị tối thiểu {min_ch_needed} mốc thời gian thực tế bắt đầu từ `00:00`."
                )
            for idx in range(1, len(parsed_secs)):
                gap = parsed_secs[idx] - parsed_secs[idx - 1]
                if gap <= 0:
                    hard_errors.append(
                        f"{prefix}Thứ tự thời gian trong `chapters` không tăng dần tại mốc #{idx + 1}."
                    )
                    break
                if gap < 10:
                    warnings.append(
                        f"{prefix}Chương #{idx} ngắn hơn 10 giây ({gap}s) — YouTube yêu cầu mỗi chương dài tối thiểu 10 giây."
                    )
            # Check chapter overflow against actual/estimated video duration when known
            known_dur_raw = plan.get("actual_duration_s") or plan.get("duration_s")
            try:
                known_dur = float(known_dur_raw) if known_dur_raw is not None else 0.0
            except (TypeError, ValueError):
                known_dur = 0.0
            if known_dur >= 30.0 and parsed_secs[-1] >= (known_dur - 2.0):
                hard_errors.append(
                    f"{prefix}Mốc chương cuối ({parsed_secs[-1]}s) vượt quá hoặc sát thời lượng thật của video ({known_dur:.1f}s) — YouTube sẽ tự cắt bỏ chương này."
                )

    # 6b. Internal production label leak guard (zero `Preset A/B`, `Original Studio Production` in public metadata)
    if video_description and INTERNAL_PRODUCTION_LEAK_RE.search(video_description):
        leak_m = INTERNAL_PRODUCTION_LEAK_RE.search(video_description)
        hard_errors.append(
            f"{prefix}`video_description` lộ nhãn kỹ thuật nội bộ (`{leak_m.group(0)}`) — bắt buộc xóa sạch trước khi xuất bản."
        )
    for c_idx, cr in enumerate(plan.get("source_credits") or [], 1):
        cr_str = str(cr.get("name", "") if isinstance(cr, dict) else cr)
        if INTERNAL_PRODUCTION_LEAK_RE.search(cr_str):
            leak_m = INTERNAL_PRODUCTION_LEAK_RE.search(cr_str)
            warnings.append(
                f"{prefix}`source_credits[{c_idx}]` chứa nhãn nội bộ (`{leak_m.group(0)}`) — sẽ bị lọc tự động khi xuất `post_package.md`, nên dọn sạch ngay trong plan."
            )

    # 6c. Polish TTS numeral & declension hazard guard (`pl`)
    target_mkt = str(plan.get("target_market") or "").strip().lower().split("-")[0]
    if target_mkt == "pl" and full_narr_text:
        try:
            from pl_editorial import audit_pl_narration_for_tts_hazards

            for pl_err in audit_pl_narration_for_tts_hazards(full_narr_text):
                hard_errors.append(f"{prefix}{pl_err}")
        except Exception:
            pass

    # 7. Pinned comment angle brackets warning (nice hygiene)
    if pinned_comment and ANGLE_BRACKET_RE.search(pinned_comment):
        warnings.append(
            f"{prefix}`pinned_comment` chứa `<` hoặc `>` — nên đổi sang `→`, `≥`, `≤` cho đồng nhất."
        )

    # 8. YouTube Studio Sidebar Elements & Video Category validation
    cat_spec = resolve_youtube_category_spec(plan)
    if cat_spec["explicit_supplied"] and not cat_spec["valid"]:
        hard_errors.append(
            f"{prefix}`youtube_category` ('{cat_spec['raw_input']}') không thuộc 15 danh mục chuẩn của YouTube Studio "
            f"({sorted(YOUTUBE_CATEGORIES.keys())})."
        )
    if isinstance(cat_spec["raw_input"], dict):
        raw_edu_t = str(cat_spec["raw_input"].get("education_type") or cat_spec["raw_input"].get("subtype") or "").strip().lower()
        if raw_edu_t and raw_edu_t not in YOUTUBE_EDUCATION_SUBTYPES:
            hard_errors.append(
                f"{prefix}`youtube_category.education_type` ('{raw_edu_t}') không hợp lệ — chỉ dùng {sorted(YOUTUBE_EDUCATION_SUBTYPES.keys())}."
            )
        raw_cat_reason = str(cat_spec["raw_input"].get("reason") or cat_spec["raw_input"].get("note") or "").strip()
        if raw_cat_reason and ANGLE_BRACKET_RE.search(raw_cat_reason):
            hard_errors.append(
                f"{prefix}`youtube_category.reason` chứa dấu ngoặc nhọn `<` hoặc `>`."
            )
    cid_for_cat = str(plan.get("channel_id") or "").strip()
    if cat_spec["category_key"] == "news_politics" and cid_for_cat in (
        "goc_nhin_vu",
        "hokai_keizai_jp",
        "map_keizai_jp",
        "mapa_ekonomii_pl",
        "rozsadny_portfel_pl",
    ):
        warnings.append(
            f"{prefix}Đang chọn danh mục `Tin tức và chính trị` (ID 25) cho kênh phân tích `{cid_for_cat}` — "
            f"dễ bị thuật toán YouTube giới hạn quảng cáo ($ vàng) và xung đột ranh giới không mạo danh báo chí (NĐ 147/2024). Khuyến nghị đổi sang `Giáo dục` (`education`, ID 27)."
        )

    studio_elems = extract_youtube_studio_elements(plan)
    sched_cfg = studio_elems["publish_schedule"]
    end_cfg = studio_elems["end_screen"]
    info_cards = studio_elems["info_cards"]
    video_quizzes = studio_elems["video_quizzes"]

    if sched_cfg:
        vis_val = str(sched_cfg.get("visibility") or "scheduled").strip().lower()
        if vis_val not in VALID_VISIBILITY_MODES:
            hard_errors.append(
                f"{prefix}`publish_schedule.visibility` không hợp lệ ('{vis_val}') — chỉ chấp nhận {sorted(VALID_VISIBILITY_MODES)}."
            )
        for sk in ("target_window_local", "vn_time_window", "publish_at", "note"):
            sv = str(sched_cfg.get(sk) or "").strip()
            if sv and ANGLE_BRACKET_RE.search(sv):
                hard_errors.append(
                    f"{prefix}`publish_schedule.{sk}` chứa dấu ngoặc nhọn `<` hoặc `>`."
                )

    if end_cfg:
        if end_cfg.get("duration_sec") is not None:
            try:
                es_dur = float(end_cfg["duration_sec"])
                if not (YOUTUBE_END_SCREEN_MIN_SEC <= es_dur <= YOUTUBE_END_SCREEN_MAX_SEC):
                    hard_errors.append(
                        f"{prefix}`end_screen.duration_sec` ({es_dur}s) nằm ngoài giới hạn {YOUTUBE_END_SCREEN_MIN_SEC}–{YOUTUBE_END_SCREEN_MAX_SEC} giây của YouTube Studio."
                    )
            except (TypeError, ValueError):
                hard_errors.append(f"{prefix}`end_screen.duration_sec` phải là số giây từ 5 đến 20.")
        es_elems = end_cfg.get("elements")
        if isinstance(es_elems, list) and len(es_elems) > YOUTUBE_END_SCREEN_MAX_ELEMENTS:
            hard_errors.append(
                f"{prefix}`end_screen.elements` có {len(es_elems)} phần tử > tối đa {YOUTUBE_END_SCREEN_MAX_ELEMENTS} phần tử của YouTube Studio."
            )
        vb_txt = str(end_cfg.get("verbal_bridge") or "").strip()
        if vb_txt and ANGLE_BRACKET_RE.search(vb_txt):
            hard_errors.append(f"{prefix}`end_screen.verbal_bridge` chứa `<` hoặc `>`.")

    if len(info_cards) > YOUTUBE_INFO_CARDS_MAX_COUNT:
        hard_errors.append(
            f"{prefix}`info_cards` có {len(info_cards)} thẻ > giới hạn tối đa {YOUTUBE_INFO_CARDS_MAX_COUNT} Thẻ (i) trên 1 video YouTube."
        )
    for c_idx, card in enumerate(info_cards, 1):
        c_ts_str = str(card.get("time") or "").strip()
        c_sec = _parse_timestamp_sec(c_ts_str) if c_ts_str else None
        if not c_ts_str or c_sec is None:
            hard_errors.append(
                f"{prefix}`info_cards[{c_idx}].time` ('{c_ts_str}') không đúng định dạng `MM:SS`."
            )
        elif is_long_16x9 and c_sec < YOUTUBE_INFO_CARD_MIN_SAFE_SEC:
            warnings.append(
                f"{prefix}`info_cards[{c_idx}]` đặt quá sớm tại `{c_ts_str}` (< {YOUTUBE_INFO_CARD_MIN_SAFE_SEC}s) — dễ kéo người xem thoát khỏi video ngay đoạn Hook 0–45s đầu."
            )
        ctype = str(card.get("card_type") or card.get("type") or "video").strip().lower()
        if ctype not in VALID_INFO_CARD_TYPES:
            hard_errors.append(
                f"{prefix}`info_cards[{c_idx}].card_type` ('{ctype}') không hợp lệ — chỉ dùng {sorted(VALID_INFO_CARD_TYPES)}."
            )
        for ck_field in ("teaser_text", "custom_message"):
            cval = str(card.get(ck_field) or "").strip()
            if not cval:
                continue
            if len(cval) > YOUTUBE_INFO_CARD_TEXT_HARD_MAX:
                hard_errors.append(
                    f"{prefix}`info_cards[{c_idx}].{ck_field}` dài {len(cval)}/{YOUTUBE_INFO_CARD_TEXT_HARD_MAX} ký tự ('{cval}') — YouTube Studio chặn cứng văn bản Thẻ (i) > 30 ký tự!"
                )
            if ANGLE_BRACKET_RE.search(cval):
                hard_errors.append(
                    f"{prefix}`info_cards[{c_idx}].{ck_field}` chứa `<` hoặc `>` (bị YouTube Studio chặn)."
                )
            low_cval = cval.casefold()
            for rv in RIVAL_PLATFORM_WORDS:
                if re.search(rf"\b{re.escape(rv)}\b", low_cval):
                    hard_errors.append(
                        f"{prefix}`info_cards[{c_idx}].{ck_field}` nhắc tên nền tảng đối thủ `{rv}`."
                    )

    if len(video_quizzes) > YOUTUBE_QUIZ_MAX_COUNT:
        hard_errors.append(
            f"{prefix}`video_quizzes` có {len(video_quizzes)} câu đố > giới hạn tối đa {YOUTUBE_QUIZ_MAX_COUNT} Câu đố vui trên 1 video YouTube."
        )
    if video_quizzes and not is_long_16x9:
        warnings.append(
            f"{prefix}`video_quizzes` đang khai báo trên định dạng không phải `long_16x9` — tính năng Câu đố vui trong Video Elements chỉ hiển thị chuẩn trên video dài."
        )
    for q_idx, quiz in enumerate(video_quizzes, 1):
        q_ts_str = str(quiz.get("time") or "").strip()
        q_sec = _parse_timestamp_sec(q_ts_str) if q_ts_str else None
        if not q_ts_str or q_sec is None:
            hard_errors.append(
                f"{prefix}`video_quizzes[{q_idx}].time` ('{q_ts_str}') không đúng định dạng `MM:SS`."
            )
        q_text = str(quiz.get("question") or "").strip()
        if not q_text:
            hard_errors.append(f"{prefix}`video_quizzes[{q_idx}].question` đang để trống.")
        else:
            if ANGLE_BRACKET_RE.search(q_text):
                hard_errors.append(
                    f"{prefix}`video_quizzes[{q_idx}].question` chứa `<` hoặc `>` (bị YouTube Studio chặn)."
                )
            if len(q_text) > YOUTUBE_QUIZ_QUESTION_SAFE_MAX:
                warnings.append(
                    f"{prefix}`video_quizzes[{q_idx}].question` hơi dài ({len(q_text)} ký tự > {YOUTUBE_QUIZ_QUESTION_SAFE_MAX}) — nên viết gọn <= 120 ký tự để dễ đọc trên điện thoại."
                )
            for rv in RIVAL_PLATFORM_WORDS:
                if re.search(rf"\b{re.escape(rv)}\b", q_text.casefold()):
                    hard_errors.append(
                        f"{prefix}`video_quizzes[{q_idx}].question` nhắc tên nền tảng đối thủ `{rv}`."
                    )

        raw_opts = quiz.get("options")
        opts = [str(o).strip() for o in raw_opts if str(o).strip()] if isinstance(raw_opts, list) else []
        if not (YOUTUBE_QUIZ_MIN_OPTIONS <= len(opts) <= YOUTUBE_QUIZ_MAX_OPTIONS):
            hard_errors.append(
                f"{prefix}`video_quizzes[{q_idx}].options` có {len(opts)} lựa chọn — YouTube Studio yêu cầu từ {YOUTUBE_QUIZ_MIN_OPTIONS} đến {YOUTUBE_QUIZ_MAX_OPTIONS} đáp án."
            )
        for o_idx, opt in enumerate(opts, 1):
            if len(opt) > YOUTUBE_QUIZ_OPTION_HARD_MAX:
                hard_errors.append(
                    f"{prefix}`video_quizzes[{q_idx}].options[{o_idx}]` dài {len(opt)}/{YOUTUBE_QUIZ_OPTION_HARD_MAX} ký tự ('{opt[:45]}...') — YouTube Studio chặn cứng đáp án Câu đố vui > 80 ký tự!"
                )
            elif len(opt) > 65:
                warnings.append(
                    f"{prefix}`video_quizzes[{q_idx}].options[{o_idx}]` dài {len(opt)} ký tự — khuyến nghị <= 65 ký tự để không bị tràn dòng trên mobile."
                )
            if ANGLE_BRACKET_RE.search(opt):
                hard_errors.append(
                    f"{prefix}`video_quizzes[{q_idx}].options[{o_idx}]` chứa `<` hoặc `>` (bị YouTube Studio chặn)."
                )
            for rv in RIVAL_PLATFORM_WORDS:
                if re.search(rf"\b{re.escape(rv)}\b", opt.casefold()):
                    hard_errors.append(
                        f"{prefix}`video_quizzes[{q_idx}].options[{o_idx}]` nhắc tên nền tảng đối thủ `{rv}`."
                    )

        corr_raw = quiz.get("correct_index")
        if corr_raw is None or not isinstance(corr_raw, int) or isinstance(corr_raw, bool):
            hard_errors.append(
                f"{prefix}`video_quizzes[{q_idx}].correct_index` phải là số nguyên chỉ đáp án đúng (0..{max(0, len(opts) - 1)})."
            )
        elif opts and not (0 <= corr_raw < len(opts)):
            hard_errors.append(
                f"{prefix}`video_quizzes[{q_idx}].correct_index` ({corr_raw}) nằm ngoài phạm vi {len(opts)} đáp án (0..{len(opts) - 1})."
            )

        expl = str(quiz.get("explanation") or "").strip()
        if expl:
            if len(expl) > YOUTUBE_QUIZ_EXPLANATION_HARD_MAX:
                hard_errors.append(
                    f"{prefix}`video_quizzes[{q_idx}].explanation` dài {len(expl)}/{YOUTUBE_QUIZ_EXPLANATION_HARD_MAX} ký tự — vượt giới hạn 500 ký tự giải thích của YouTube Studio."
                )
            if ANGLE_BRACKET_RE.search(expl):
                hard_errors.append(
                    f"{prefix}`video_quizzes[{q_idx}].explanation` chứa `<` hoặc `>` (bị YouTube Studio chặn)."
                )
            for rv in RIVAL_PLATFORM_WORDS:
                if re.search(rf"\b{re.escape(rv)}\b", expl.casefold()):
                    hard_errors.append(
                        f"{prefix}`video_quizzes[{q_idx}].explanation` nhắc tên nền tảng đối thủ `{rv}`."
                    )

    cid_cur = str(plan.get("channel_id") or "").strip()
    is_sleep_cur = cid_cur in ("kosmos_nauka_pl", "kosmos_wissen_de")
    if is_full_long_ep and not is_sleep_cur and not video_quizzes:
        warnings.append(
            f"{prefix}Chưa khai báo `video_quizzes` (Câu đố vui YouTube Studio) cho tập dài 16:9 — khuyến nghị thêm 1–2 câu đố trắc nghiệm tại mốc cao trào để tăng tương tác trực tiếp trên trang xem."
        )

    return {
        "hard_errors": hard_errors,
        "warnings": warnings,
        "stats": {
            "titles_count": len(titles),
            "max_title_len": max((len(t) for t in titles), default=0),
            "desc_len": len(video_description),
            "youtube_tags_count": len(tags),
            "youtube_tags_budget": tags_budget,
            "hashtags_count": len(hashtags),
            "info_cards_count": len(info_cards),
            "video_quizzes_count": len(video_quizzes),
            "has_publish_schedule": bool(sched_cfg),
            "has_end_screen": bool(end_cfg),
            "youtube_category_key": cat_spec["category_key"],
            "youtube_category_id": cat_spec["category_id"],
        },
    }
