#!/usr/bin/env python3
"""
Shot-Level Visual Decomposition & Video-First Asset Hunter (`shot_asset_hunter.py`)

Solves B-roll / commentary mismatch across all channels with a strict Video-First policy:
  1. `decompose`: Splits each scene's `narration` into short visual beats (<= 5.5s each)
     with exact `spoken_anchor`, `recommended_asset_type` (`video_broll` | `video_with_overlay`
     | `map_zoom` | `chart_card` | `archival_photo`), and concrete visual `search_queries`.
  2. `hunt-shots`: Hunts Video B-Roll FIRST (YouTube via yt-dlp filtered by channel
     `used_sources` & watermark markers, with `--cc-only` support, plus optional Pexels &
     Pixabay video APIs). Static photos (Wikimedia Commons / Openverse) are hunted ONLY for
     deep-historical `archival_photo` beats, `--include-photos`, or as fallback when no video
     candidates exist.
  3. `ingest-photo`: Downloads & verifies a photo (>= 800px) into the episode's isolated
     `sources/<slot>/` with `manifest.json` (`source_type: "archival_photo"`) ready for
     `source_image_path` and automatic `source_credits`, enforcing `project_isolation.py`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import math
import os
import re
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from PIL import Image
from rich.console import Console

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from channel_manager import extract_canonical_source_id, get_conn, get_status_payload, load_channel_dna
from project_isolation import (
    RUNS_DIR,
    _is_subpath,
    _scan_sibling_channel_manifests,
    infer_channel_id_for_path,
    is_same_episode_slug,
    resolve_episode_root,
)
from trend_forecaster import (
    compute_query_relevance,
    enrich_video_metadata,
    fast_youtube_flat_probe,
    fast_youtube_shorts_probe,
    is_forbidden_off_brand,
    is_youtube_bot_blocked,
)

console = Console()

WIKIMEDIA_USER_AGENT = "SocialVideoPipeline/2.0 (https://github.com/local/social-video-pipeline; contact@local.invalid)"
OPENVERSE_USER_AGENT = WIKIMEDIA_USER_AGENT

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
WATERMARK_TEXT_MARKERS = (
    "shutterstock", "gettyimages", "getty images", "istock", "pond5",
    "storyblocks", "envato", "depositphotos", "alamy", "123rf", "dreamstime",
    "all footage", "all rights reserved", "are rights reserved", "stock footage",
    "buy footage", "mua footage", "bán footage", "preview watermark",
)

_CJK_RE = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef]")
_HIST_YEAR_RE = re.compile(r"(?<!\d)(18\d{2}|19\d{2})(?:年|s|\b)")
_HIST_ERA_KW = (
    "thập niên 19", "chiến tranh thế giới", "thế kỷ 19", "thế kỷ 20",
    "独立当時", "戦後", "戦前", "高度経済成長", "昭和",
    "in the 1960s", "in the 1970s", "in the 1980s", "post-war",
)
_CHART_EXPLICIT_KW = (
    "biểu đồ", "bảng so sánh", "xếp hạng", "so sánh quốc tế", "推移", "ランキング",
)
_MAP_KW = (
    "bản đồ", "eo biển", "hải trình", "tuyến đường biển", "biên giới", "khu vực",
    "châu á", "đông nam á", "biển đông", "vị trí địa lý", "cửa ngõ", "lãnh thổ",
    "地図", "海峡", "位置", "ルート", "航路", "地政学", "国境",
    "map", "strait", "route", "geopolitics", "border", "maritime",
)
_NUM_TOKEN_RE = re.compile(r"(?:\$|€|£|¥)?\d+(?:[.,]\d+)?(?:\s*(?:%|％|tỷ|triệu|nghìn|lần|倍|ドル|円|m2|m²))?")

_METAPHOR_KW = (
    "cứ tưởng tượng", "hãy tưởng tượng", "giống như", "như thể", "ví như",
    "động cơ phản lực", "khung gầm", "bánh răng ngầm", "cái bẫy", "vầng hào quang",
    "lời nguyền", "tấm vé đổi đời", "con dao hai lưỡi", "hiệu ứng domino",
    "imagine", "metaphor", "like a ", "jet engine", "hidden gears",
)

# Broad multi-domain visual cue dictionary (specific literal object cues MUST come before broad venue cues!)
_VISUAL_CONCEPT_MAP: list[tuple[tuple[str, ...], str]] = [
    (("điện thoại", "quầy lễ tân", "rung liên tục", "đặt bàn", "reception", "telephone"), "restaurant reception desk telephone ringing reservation book"),
    (("danh sách chờ", "xếp hàng", "đứng chờ", "vỉa hè", "kín đặc", "waitlist", "queue"), "long queue people waiting outside restaurant street"),
    (("sổ sách", "hóa đơn", "chi phí", "kế toán", "sổ cái", "dòng chi phí", "accounting", "ledger", "invoice"), "accounting ledger calculator invoices desk closeup"),
    (("cánh cửa", "đóng cửa", "sập tiệm", "phá sản", "ngừng hoạt động", "padlock", "shuttered"), "closed restaurant shuttered storefront padlock empty dining"),
    (("giáo sư", "nghiên cứu", "trường quản lý", "tạp chí", "ucl", "journal", "study"), "university campus library academic journal research paper"),
    (("xe chở hàng", "động cơ phản lực", "khung gầm", "bánh răng", "jet engine", "gears"), "delivery truck highway mechanical gears industrial engine"),
    (("tấm biển", "biển đỏ", "biển hiệu", "gắn sao", "bảng hiệu", "signboard", "plaque"), "michelin guide plaque restaurant exterior"),
    (("tiệm vàng", "mua vàng", "gold shop", "gold"), "gold jewelry shop counter bullion bars"),
    (("đầu bếp", "bếp trưởng", "căn bếp", "nấu ăn", "món ăn", "chef", "kitchen", "culinary"), "michelin chef plating kitchen closeup"),
    (("nhà hàng", "quán ăn", "michelin", "thực khách", "bàn ăn", "phòng ăn", "restaurant", "dining"), "fine dining restaurant interior kitchen service"),
    (("lạm phát", "tiền mất giá", "tiền mặt", "chợ dân sinh", "đi chợ", "inflation", "market"), "vietnam traditional street market cash shopping"),
    (("ngân hàng", "lãi suất", "tín dụng", "nợ xấu", "thế chấp", "chứng khoán", "bank", "finance"), "modern bank building financial district skyline"),
    (("nhà máy", "dây chuyền", "lắp ráp", "nhà xưởng", "công nhân", "công nghiệp", "factory", "assembly"), "industrial factory assembly line workers manufacturing"),
    (("đóng tàu", "tàu thủy", "ụ nổi", "xưởng tàu", "thân tàu", "shipyard", "dry dock", "rusty ship"), "shipyard dry dock cargo vessel construction"),
    (("ô tô điện", "xe điện", "xe hơi", "ô tô", "vinfast", "byd", "tesla", "electric car"), "electric vehicle automotive factory assembly"),
    (("cảng", "container", "xuất khẩu", "tàu hàng", "eo biển", "port", "cargo ship", "maritime"), "container port cargo ship maritime terminal"),
    (("đất nền", "phân lô", "lô đất", "bất động sản", "bỏ hoang", "chung cư", "đô thị", "real estate"), "urban apartment buildings construction crane aerial"),
    (("tàu điện", "metro", "đường sắt", "ga tàu", "train", "railway", "shinkansen"), "modern metro train urban railway station"),
    (("chip", "bán dẫn", "vi mạch", "phòng sạch", "wafer", "semiconductor", "cleanroom"), "semiconductor cleanroom wafer fabrication lab"),
    (("robot", "tự động hóa", "trí tuệ nhân tạo", "máy chủ", "data center", "automation"), "industrial robotics data center server room"),
    (("lớp học", "học sinh", "sinh viên", "trường học", "đại học", "giáo dục", "classroom", "school"), "university classroom students lecture hall"),
    (("bệnh viện", "bác sĩ", "y tế", "phòng mổ", "hospital", "medical"), "modern hospital medical laboratory doctor"),
    (("sân bay", "máy bay", "hàng không", "airport", "aviation"), "international airport terminal commercial aircraft"),
    (("quốc hội", "nghị trường", "chính phủ", "tòa án", "luật pháp", "parliament", "government"), "national parliament assembly hall architecture"),
    (("nông nghiệp", "đồng lúa", "nông dân", "lúa gạo", "agriculture", "rice field"), "rice fields agriculture harvest aerial"),
    (("thép", "luyện kim", "gang thép", "lò cao", "steel", "metallurgy"), "steel mill furnace molten metal manufacturing"),
    (("tòa nhà văn phòng", "tài chính", "trung tâm", "skyline", "cbd", "marina bay", "丸の内", "金融街", "高層ビル"), "financial district skyscrapers business center"),
    (("mâm cơm", "cầm đũa", "đôi đũa", "ẩm thực", "bún", "phở", "bánh chưng", "street food"), "asian family meal street food dining"),
    (("văn miếu", "chùa", "đền cổ", "di sản", "temple", "heritage"), "historic asian temple heritage architecture"),
]

_PROPER_NOUN_ALIASES: list[tuple[str, str]] = [
    ("michelin", "michelin star restaurant"),
    ("new york", "new york city"),
    ("manhattan", "manhattan new york"),
    ("london", "london"),
    ("singapore", "singapore"),
    ("tokyo", "tokyo japan"),
    ("シンガポール", "singapore"),
    ("東京", "tokyo"),
    ("マラッカ海峡", "malacca strait shipping"),
    ("vinashin", "vietnam shipyard"),
    ("vinalines", "vietnam shipping port"),
    ("vinfast", "vinfast"),
    ("vingroup", "vingroup vietnam"),
    ("byd", "byd ev"),
    ("tesla", "tesla"),
    ("viettel", "viettel telecom"),
    ("fpt", "fpt software vietnam"),
    ("hòa phát", "hoa phat steel"),
    ("samsung", "samsung"),
    ("tsmc", "tsmc semiconductor"),
    ("intel", "intel"),
    ("nvidia", "nvidia"),
    ("seoul", "seoul korea"),
    ("bangkok", "bangkok thailand"),
    ("hà nội", "hanoi vietnam"),
    ("tp.hcm", "ho chi minh city"),
    ("sài gòn", "ho chi minh city"),
    ("hải phòng", "hai phong port"),
]


def _load_dotenv_if_present() -> None:
    env_path = ROOT_DIR / ".env"
    if not env_path.exists():
        return
    try:
        for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
    except Exception:
        pass


def _norm_ascii(text: str) -> str:
    s = (text or "").strip().lower().replace("đ", "d").replace("ł", "l").replace("ø", "o")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def _is_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(text or ""))


def _estimate_read_sec(text: str, is_cjk: bool, speed: float = 1.0) -> float:
    clean = re.sub(r"\[[^\]]+\]", " ", text or "").strip()
    if not clean:
        return 1.5
    if is_cjk:
        chars = len(re.sub(r"\s+", "", clean))
        cps = 5.33 * max(0.7, speed)
        return round(max(1.5, chars / cps), 2)
    words = len(re.findall(r"\w+", clean))
    wps = 4.20 * max(0.7, speed)
    return round(max(1.5, words / wps), 2)


def _extract_spoken_anchor(text: str, is_cjk: bool) -> str:
    clean = re.sub(r"\[[^\]]+\]", " ", text or "").strip()
    if not clean:
        return ""
    if is_cjk:
        # Take first clause up to punctuation or first 10-14 characters
        head = re.split(r"[、。！？]", clean)[0].strip()
        if len(head) >= 5:
            return head[:14]
        return re.sub(r"\s+", "", clean)[:12]
    words = re.findall(r"[^\s,;:.!?\"'()]+", clean)
    return " ".join(words[:6])


def _split_long_sentence(sent: str, is_cjk: bool, max_sec: float = 5.5, speed: float = 1.0) -> list[str]:
    est = _estimate_read_sec(sent, is_cjk, speed=speed)
    if est <= max_sec:
        return [sent.strip()]

    if is_cjk:
        clauses = [c.strip() for c in re.split(r"(?<=[、。！？])", sent) if c.strip()]
        if len(clauses) <= 1:
            return [sent.strip()]
        target_chars = max(16, int(round(max_sec * 5.0 * speed)))
        out: list[str] = []
        buf = ""
        for cl in clauses:
            if buf and len(buf) + len(cl) > target_chars:
                out.append(buf.strip())
                buf = cl
            else:
                buf += cl
        if buf.strip():
            out.append(buf.strip())
        return out or [sent.strip()]

    # Space-delimited languages (VI / EN / ID / ES): split at commas / semicolons / colons / conjunctions
    parts = [p.strip() for p in re.split(r"(?<=[,;:])\s+", sent) if p.strip()]
    if len(parts) <= 1:
        # Try splitting near midpoint on coordinating conjunctions
        words = sent.split()
        if len(words) > 26:
            mid = len(words) // 2
            return [" ".join(words[:mid]).strip(), " ".join(words[mid:]).strip()]
        return [sent.strip()]

    target_words = max(12, int(round(max_sec * 4.0 * speed)))
    out = []
    cur: list[str] = []
    cur_wc = 0
    for p in parts:
        pwc = len(p.split())
        if cur and cur_wc + pwc > target_words:
            out.append(" ".join(cur).strip())
            cur = [p]
            cur_wc = pwc
        else:
            cur.append(p)
            cur_wc += pwc
    if cur:
        out.append(" ".join(cur).strip())
    return out or [sent.strip()]


def split_narration_to_beats(narration: str, is_cjk: bool = False, max_beat_sec: float = 5.5, speed: float = 1.0) -> list[str]:
    raw = re.sub(r"\s+", " ", (narration or "").strip())
    if not raw:
        return []
    if is_cjk:
        sentences = [s.strip() for s in re.split(r"(?<=[。！？])", raw) if s.strip()]
    else:
        # Avoid splitting decimal numbers like 38.5 or 1.91
        sentences = [s.strip() for s in re.split(r"(?<!\d)(?<=[.!?])\s+", raw) if s.strip()]

    raw_beats: list[str] = []
    for s in sentences:
        raw_beats.extend(_split_long_sentence(s, is_cjk=is_cjk, max_sec=max_beat_sec, speed=speed))

    # Merge ultra-tiny trailing fragments (< 1.7s) into previous beat if combined <= max_beat_sec + 1.0
    merged: list[str] = []
    for b in raw_beats:
        if not b:
            continue
        if merged and _estimate_read_sec(b, is_cjk, speed=speed) < 1.7:
            comb = f"{merged[-1]} {b}".strip()
            if _estimate_read_sec(comb, is_cjk, speed=speed) <= max_beat_sec + 1.1:
                merged[-1] = comb
                continue
        merged.append(b)
    return merged


def classify_beat_asset_type(spoken_text: str, visual_intent: str = "") -> str:
    spoken_low = (spoken_text or "").casefold()
    combined_low = f"{spoken_text} {visual_intent}".casefold()
    if _HIST_YEAR_RE.search(spoken_text) or any(kw in combined_low for kw in _HIST_ERA_KW):
        return "archival_photo"
    if any(kw in combined_low for kw in _MAP_KW):
        return "map_zoom"
    nums = _NUM_TOKEN_RE.findall(spoken_text)
    has_chart_kw = any(kw in combined_low for kw in _CHART_EXPLICIT_KW)
    has_stat_unit = any(
        k in spoken_low
        for k in ("%", "％", "$", "€", "£", "¥", "tỷ", "triệu", "倍", "ドル", "円", "gdp", "gấp", "tăng", "giảm")
    )
    if (len(nums) >= 3 and has_stat_unit) or (len(nums) >= 2 and has_chart_kw) or has_chart_kw:
        return "chart_card"
    if 1 <= len(nums) <= 2 and has_stat_unit:
        return "video_with_overlay"
    if any(kw in spoken_low for kw in _METAPHOR_KW):
        return "concept_visual"
    return "video_broll"


def classify_visual_grammar_role(spoken_text: str, visual_intent: str = "", asset_type: str = "video_broll") -> str:
    """Map beat to 4 PSMH1437 x BattleCry visual grammar roles."""
    if asset_type == "map_zoom":
        return "progressive_map"
    if asset_type in ("video_with_overlay", "chart_card"):
        return "broll_plus_hud"
    if asset_type in ("concept_visual", "archival_photo"):
        return "concept_visual"
    return "literal_broll"


_REQUIRED_OBJECT_CUES: list[tuple[tuple[str, ...], str]] = [
    (("điện thoại", "quầy lễ tân", "rung liên tục"), "điện thoại / quầy lễ tân"),
    (("danh sách chờ", "xếp hàng", "đứng chờ", "vỉa hè"), "hàng người xếp hàng / sổ đặt bàn kín"),
    (("sổ sách", "hóa đơn", "chi phí", "kế toán", "sổ cái"), "sổ sách kế toán / hóa đơn chi phí"),
    (("cánh cửa", "đóng cửa", "sập tiệm", "phá sản"), "cửa đóng / ổ khóa / nhà hàng trống"),
    (("tấm biển", "biển đỏ", "biển hiệu", "gắn sao"), "tấm biển sao đỏ trên tường ngoài"),
    (("giáo sư", "nghiên cứu", "trường quản lý", "tạp chí", "ucl"), "tài liệu nghiên cứu / trường đại học"),
    (("xe chở hàng", "động cơ phản lực", "khung gầm"), "xe chở hàng gắn động cơ phản lực (ẩn dụ)"),
    (("bánh răng ngầm", "cái bẫy", "huy chương"), "bánh răng cơ khí / huy chương ẩn dụ"),
    (("tiền mặt", "két sắt", "máy tính tiền", "doanh thu"), "máy tính tiền / dòng tiền mặt"),
    (("đầu bếp", "bếp trưởng", "căn bếp", "nấu ăn"), "đầu bếp / căn bếp nhà hàng"),
    (("bản đồ", "eo biển", "hải trình", "biên giới", "châu âu", "new york"), "bản đồ địa lý khớp địa danh"),
]


def extract_required_objects(spoken_text: str, asset_type: str = "video_broll") -> list[str]:
    """Extract 1-3 concrete objects that MUST appear in the visual frame for blind QA."""
    low = (spoken_text or "").casefold()
    found: list[str] = []
    for triggers, label in _REQUIRED_OBJECT_CUES:
        if any(tr in low for tr in triggers) and label not in found:
            found.append(label)
        if len(found) >= 3:
            break
    if not found:
        if asset_type == "video_with_overlay":
            nums = _NUM_TOKEN_RE.findall(spoken_text)
            if nums:
                found.append(f"số liệu HUD ({', '.join(nums[:2])}) trên B-roll liên quan")
        elif asset_type == "concept_visual":
            found.append("ảnh minh họa ẩn dụ đúng hình ảnh trong câu thoại")
        elif asset_type == "map_zoom":
            found.append("bản đồ highlight đúng địa danh đang đọc")
    return found[:3]


# Multi-market geographic & cultural grounding tables (`vi`, `ja`, `pl`, `id`, `en`)
_TARGET_MARKET_TO_GEO: dict[str, str] = {
    "vi": "vn",
    "vn": "vn",
    "ja": "jp",
    "jp": "jp",
    "pl": "pl",
    "de": "de",
    "id": "id",
}

_GEO_ENGLISH_NAME: dict[str, str] = {
    "vn": "Vietnam",
    "jp": "Japan",
    "pl": "Poland",
    "id": "Indonesia",
    "us": "USA",
    "cn": "China",
    "de": "Germany",
    "kr": "South Korea",
    "kp": "North Korea",
    "sg": "Singapore",
    "uk": "UK",
    "fr": "France",
    "ua": "Ukraine",
    "ru": "Russia",
}

_GEO_NATIVE_LABEL: dict[str, str] = {
    "vn": "Việt Nam",
    "jp": "日本",
    "pl": "Polska",
    "de": "Deutschland",
    "id": "Indonesia",
}

_EXPLICIT_GEO_CUES: list[tuple[str, tuple[str, ...]]] = [
    ("vn", ("việt nam", "vietnam", "hà nội", "hanoi", "tp.hcm", "sài gòn", "ho chi minh", "đà nẵng", "hải phòng", "ベトナム", "ハノイ", "ホーチミン", "wietnam", "wietnamie")),
    ("jp", ("nhật bản", "japan", "tokyo", "osaka", "kyoto", "nagoya", "nhk", "nikkei", "日本", "東京", "大阪", "日本の", "japonia", "japonii", "japoński", "tokio")),
    ("pl", ("ba lan", "poland", "polska", "polski", "polsce", "polską", "warszawa", "warszawie", "warsaw", "kraków", "krakowie", "krakow", "gdańsk", "gdansk", "wrocław", "wroclaw", "wisłą", "ポーランド", "ワルシャワ")),
    ("id", ("indonesia", "jakarta", "surabaya", "nusantara", "インドネシア", "indonezja", "indonezji")),
    # North Korea before South Korea: PL/VI/JA inflections ("Korei Północnej", "KRLD") must not fall back to home market.
    ("kp", ("triều tiên", "bình nhưỡng", "north korea", "pyongyang", "dprk", "北朝鮮", "平壌", "korea północna", "korei północnej", "koreą północną", "koreę północną", "krld", "pjongjang", "phenian", "kim ir sen", "kim dzong")),
    ("kr", ("hàn quốc", "seoul", "samsung", "south korea", "韓国", "ソウル", "korea południowa", "korei południowej", "koreą południową", "koreę południową", "seul", "seulu", "bank korei", "banku korei", "bank of korea", "hyundai", "chaebol", "czebol")),
    ("us", ("hoa kỳ", "nước mỹ", "tại mỹ", "ở mỹ", "new york", "manhattan", "washington", "stanford", "massachusetts", "mit", "silicon valley", "wall street", "アメリカ", "米国", "ニューヨーク", "united states", "usa", "stany zjednoczone", "stanach zjednoczonych", "ameryk")),
    ("cn", ("trung quốc", "bắc kinh", "thượng hải", "thâm quyến", "china", "beijing", "shanghai", "shenzhen", "中国", "北京", "上海", "深圳", "chiny", "chinach", "chiński", "pekin")),
    ("de", ("nước đức", "tại đức", "berlin", "munich", "volkswagen", "germany", "ドイツ", "ベルリン", "niemcy", "niemczech", "niemiecki")),
    ("sg", ("singapore", "marina bay", "シンガポール", "singapur")),
    ("uk", ("anh quốc", "luân đôn", "london", "britain", "イギリス", "ロンドン", "wielka brytania", "wielkiej brytanii", "londyn")),
    ("fr", ("nước pháp", "tại pháp", "paris", "france", "フランス", "パリ", "francja", "francji", "paryż")),
    ("ua", ("ukraine", "ukraina", "ukrainie", "kyiv", "ウクライナ")),
    ("ru", ("nước nga", "tại nga", "moscow", "mát-xcơ-va", "russia", "ロシア", "モスクワ", "rosja", "rosji")),
]

_UNIVERSAL_SPACE_SCIENCE_KW: tuple[str, ...] = (
    "vũ trụ", "thiên hà", "hố đen", "hành tinh", "ngôi sao", "hệ mặt trời", "kính viễn vọng",
    "hubble", "james webb", "jwst", "nasa", "esa", "siêu tân tinh", "tinh vân",
    "wszechświat", "kosmos", "galaktyka", "czarna dziura", "planeta", "gwiazda", "mgławica", "teleskop", "układ słoneczny",
    "weltraum", "universum", "galaxie", "schwarzes loch", "schwarze löcher", "exoplanet", "stern", "nebel", "teleskop", "sonnensystem", "milchstraße", "urknall", "lichtjahre",
    "宇宙", "銀河", "ブラックホール", "惑星", "恒星", "星雲", "望遠鏡",
    "galaxy", "nebula", "black hole", "exoplanet", "supernova", "solar system",
)


def _kw_in_text(text_low: str, kw: str) -> bool:
    """Match keyword safely: require Unicode word boundaries for short ASCII tokens to avoid substring traps (e.g., 'esa' in 'prezesa', 'mit' in 'limit')."""
    k = kw.strip().casefold()
    if not k:
        return False
    if k.isascii() and len(k) <= 5 and " " not in k:
        return bool(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", text_low))
    return k in text_low

# Native-language B-roll queries per domestic market (`vn`, `jp`, `pl`, `id`) for common social/economic beats
_MARKET_LOCAL_CONCEPTS: list[tuple[tuple[str, ...], dict[str, str], str]] = [
    (
        ("tốt nghiệp", "cử nhân", "bằng đại học", "lễ tốt nghiệp", "graduation", "卒業", "大卒", "dyplom", "absolwent", "ukończenie studiów"),
        {
            "vn": "lễ tốt nghiệp trao bằng sinh viên đại học Việt Nam",
            "jp": "日本の大学 卒業式 大学生 風景",
            "pl": "uniwersytet absolwenci rozdanie dyplomów Polska",
            "id": "wisuda mahasiswa universitas Indonesia",
        },
        "university graduation students ceremony",
    ),
    (
        ("giảng đường", "sinh viên", "đại học", "học sinh", "lớp học", "trường học", "university", "lecture", "大学", "講義", "学生", "教室", "studenci", "uczelnia", "wykład", "szkoła"),
        {
            "vn": "sinh viên học tập trong giảng đường đại học Việt Nam",
            "jp": "日本の大学 講義室 授業 大学生",
            "pl": "studenci wykład sala wykładowa uniwersytet Polska",
            "id": "mahasiswa kuliah ruang kelas universitas Indonesia",
        },
        "university classroom students lecture hall",
    ),
    (
        ("thợ điện", "thợ máy", "học nghề", "sửa máy", "cơ khí", "kỹ thuật viên", "đứng xưởng", "technician", "electrician", "machinist", "職人", "技術者", "町工場", "整備士", "mechanik", "elektryk", "technik", "warsztat", "fachowiec"),
        {
            "vn": "kỹ thuật viên thợ cơ khí điện vận hành máy móc nhà xưởng Việt Nam",
            "jp": "日本の町工場 製造業 技術者 機械加工 作業",
            "pl": "technik mechanik warsztat maszyny przemysł Polska",
            "id": "teknisi mekanik bengkel mesin pabrik Indonesia",
        },
        "industrial technician mechanic operating machinery workshop",
    ),
    (
        ("nhà máy", "nhà xưởng", "dây chuyền", "khu công nghiệp", "sản xuất", "công nhân", "factory", "manufacturing", "工場", "製造ライン", "生産現場", "fabryka", "zakład produkcyjny", "linia produkcyjna"),
        {
            "vn": "nhà máy sản xuất dây chuyền công nhân khu công nghiệp Việt Nam",
            "jp": "日本の工場 生産ライン 製造業 現場",
            "pl": "fabryka linia produkcyjna przemysł pracownicy Polska",
            "id": "pabrik industri manufaktur pekerja Indonesia",
        },
        "industrial factory production line workers manufacturing",
    ),
    (
        ("kỹ sư", "lập trình", "công nghệ", "phần mềm", "code", "it ", "full-stack", "software", "developer", "エンジニア", "プログラミング", "IT企業", "programista", "informatyk", "branża IT"),
        {
            "vn": "kỹ sư lập trình viên làm việc văn phòng công nghệ Việt Nam",
            "jp": "日本 IT企業 エンジニア プログラミング オフィス",
            "pl": "programiści biuro firma IT Warszawa Polska",
            "id": "programmer engineer kantor teknologi Jakarta Indonesia",
        },
        "software engineers coding modern tech office",
    ),
    (
        ("ký hợp đồng", "chữ ký", "hồ sơ thuế", "pháp lý", "hợp đồng", "luật", "contract", "signature", "契約書", "署名", "法務", "書類", "umowa", "podpis", "dokumenty", "prawo"),
        {
            "vn": "nhân viên văn phòng ký duyệt hợp đồng hồ sơ doanh nghiệp Việt Nam",
            "jp": "日本 ビジネス 契約書 書類 確認 オフィス",
            "pl": "podpisywanie umowy dokumenty biuro firma Polska",
            "id": "tanda tangan kontrak dokumen kantor Indonesia",
        },
        "signing legal contract business documents desk closeup",
    ),
    (
        ("ngân hàng", "quầy giao dịch", "tài chính", "lãi suất", "tín dụng", "bank", "銀行", "金融", "窓口", "bankowość", "oddział banku", "finanse"),
        {
            "vn": "quầy giao dịch ngân hàng thương mại Việt Nam",
            "jp": "日本の銀行 店舗 金融街 丸の内",
            "pl": "bank dzielnica finansowa wieżowce Warszawa Polska",
            "id": "bank gedung keuangan Jakarta Indonesia",
        },
        "commercial bank branch financial district",
    ),
    (
        ("văn phòng", "nhân viên", "tuyển dụng", "xin việc", "phỏng vấn", "bảng lương", "doanh nghiệp", "công ty", "office", "会社員", "オフィス", "採用", "面接", "biuro", "pracownicy", "rekrutacja", "praca"),
        {
            "vn": "nhân viên văn phòng làm việc công ty doanh nghiệp Việt Nam",
            "jp": "東京 オフィス 会社員 働く風景 ビジネス街",
            "pl": "pracownicy biurowi nowoczesne biuro Warszawa Polska",
            "id": "karyawan kantor bekerja perusahaan Jakarta Indonesia",
        },
        "modern corporate office employees working",
    ),
]


def _detect_explicit_geos(text: str) -> list[str]:
    low = f" {(text or '').casefold()} "
    hits: list[str] = []
    for geo, cues in _EXPLICIT_GEO_CUES:
        if any(_kw_in_text(low, c) for c in cues) and geo not in hits:
            hits.append(geo)
    return hits


def resolve_beat_geography(
    spoken_text: str,
    visual_intent: str = "",
    episode_context: str = "",
    target_market: str = "vi",
) -> str:
    """
    Determine the real-world geographic/cultural grounding for a single visual beat:
      - 'universal' if astronomy / space / pure non-geographic cosmos (`kosmos_nauka_pl` etc.)
      - explicit country code ('us', 'de', 'cn', 'kr', 'vn', 'jp', 'pl', ...) if beat/intent names it
      - episode-level foreign country if the entire episode is about a foreign country
      - otherwise channel home market ('vn' for vi, 'jp' for ja, 'pl' for pl, 'id' for id, 'global' for en)
    """
    beat_blob = f"{spoken_text or ''} {visual_intent or ''}".casefold()
    ep_blob = (episode_context or "").casefold()
    if any(_kw_in_text(beat_blob, kw) for kw in _UNIVERSAL_SPACE_SCIENCE_KW) or (
        any(_kw_in_text(ep_blob, kw) for kw in _UNIVERSAL_SPACE_SCIENCE_KW) and not _detect_explicit_geos(beat_blob)
    ):
        return "universal"

    beat_geos = _detect_explicit_geos(spoken_text or "") or _detect_explicit_geos(visual_intent or "")
    if beat_geos:
        return beat_geos[0]

    home_geo = _TARGET_MARKET_TO_GEO.get((target_market or "").strip().lower().split("-")[0], "global")
    ep_geos = _detect_explicit_geos(ep_blob)
    if ep_geos and home_geo not in ep_geos:
        return ep_geos[0]

    return home_geo


def derive_beat_queries(
    spoken_text: str,
    visual_intent: str = "",
    explicit_queries: list[str] | None = None,
    asset_type: str = "video_broll",
    episode_context: str = "",
    target_market: str = "vi",
) -> list[str]:
    if explicit_queries:
        cleaned = [str(q).strip() for q in explicit_queries if str(q).strip()]
        if cleaned:
            return cleaned[:3]

    beat_geo = resolve_beat_geography(
        spoken_text,
        visual_intent=visual_intent,
        episode_context=episode_context,
        target_market=target_market,
    )
    geo_en = _GEO_ENGLISH_NAME.get(beat_geo, "")
    geo_native = _GEO_NATIVE_LABEL.get(beat_geo, "")

    spoken_low = (spoken_text or "").casefold()
    intent_low = (visual_intent or "").casefold()
    ep_low = (episode_context or "").casefold()
    combined_beat_low = f"{spoken_low} {intent_low}"

    # 0. Multi-market localized concept pairing (`vn`, `jp`, `pl`, `id` + explicit foreign countries):
    #    Prioritize triggers in the beat's OWN spoken_text first before scene-level visual_intent!
    #    Query #1 = Native-language local reality query (for YouTube local footage)
    #    Query #2 = Country-anchored English B-roll query (for Pexels/Pixabay & EN-titled footage)
    if beat_geo != "universal" and asset_type != "archival_photo":
        for source_text in (spoken_low, intent_low):
            if not source_text:
                continue
            for triggers, native_map, en_tpl in _MARKET_LOCAL_CONCEPTS:
                if any(_kw_in_text(source_text, tr) for tr in triggers):
                    out_local: list[str] = []
                    if beat_geo in native_map:
                        out_local.append(native_map[beat_geo])
                    anchored_en = f"{geo_en} {en_tpl}".strip() if geo_en else en_tpl
                    if anchored_en not in out_local:
                        out_local.append(anchored_en)
                    if len(out_local) >= 2:
                        return out_local[:2]

    spoken_entities: list[str] = []
    intent_entities: list[str] = []
    episode_entities: list[str] = []
    for key, en_alias in _PROPER_NOUN_ALIASES:
        if key in spoken_low and en_alias not in spoken_entities:
            spoken_entities.append(en_alias)
        elif key in intent_low and en_alias not in intent_entities:
            intent_entities.append(en_alias)
        if ep_low and key in ep_low and en_alias not in episode_entities:
            episode_entities.append(en_alias)
    if ep_low and not episode_entities:
        for dom_kw, dom_en in (
            ("nhà hàng", "restaurant"),
            ("quán ăn", "restaurant"),
            ("bếp trưởng", "restaurant chef"),
            ("xe điện", "electric vehicle"),
            ("bán dẫn", "semiconductor"),
        ):
            if dom_kw in ep_low and dom_en not in episode_entities:
                episode_entities.append(dom_en)
    entities = spoken_entities or intent_entities or episode_entities
    if geo_en and beat_geo != "universal" and not any(geo_en.lower() in e.lower() for e in entities):
        entities = [geo_en, *entities]

    queries: list[str] = []
    # 1. Prioritize triggers in the beat's OWN spoken_text first so adjacent beats get distinct queries!
    for triggers, tpl in _VISUAL_CONCEPT_MAP:
        if any(tr in spoken_low for tr in triggers):
            prefix = " ".join(entities[:2]).strip()
            if prefix:
                prefix_words = [w for w in prefix.split() if w.lower() not in tpl.lower()]
                q = f"{' '.join(prefix_words)} {tpl}".strip() if prefix_words else tpl
            else:
                q = tpl
            if q not in queries:
                queries.append(q)
            if len(queries) >= 2:
                break

    # 2. Only fall back to scene visual_intent if spoken_text matched fewer than 2 queries
    if len(queries) < 2 and intent_low:
        for triggers, tpl in _VISUAL_CONCEPT_MAP:
            if any(tr in intent_low for tr in triggers):
                prefix = " ".join(entities[:2]).strip()
                if prefix:
                    prefix_words = [w for w in prefix.split() if w.lower() not in tpl.lower()]
                    q = f"{' '.join(prefix_words)} {tpl}".strip() if prefix_words else tpl
                else:
                    q = tpl
                if q not in queries:
                    queries.append(q)
                if len(queries) >= 2:
                    break

    if asset_type == "archival_photo":
        yrs = _HIST_YEAR_RE.findall(spoken_text)
        yr_str = yrs[0] if yrs else ""
        prefix = " ".join(entities[:2]).strip()
        if prefix or yr_str:
            arch_q = " ".join(x for x in [prefix, yr_str, "historical photo"] if x).strip()
            if arch_q not in queries:
                queries.insert(0, arch_q)

    if not queries:
        cap_words = re.findall(r"\b[A-Z][A-Za-z0-9\-]{2,}\b", f"{spoken_text} {visual_intent}")
        ascii_words = [
            w for w in re.findall(r"[a-z0-9]+", _norm_ascii(spoken_text or visual_intent))
            if len(w) >= 3 and w not in {"the", "and", "for", "with", "canh", "hinh", "anh", "trong", "nhung", "cua", "nay"}
        ]
        parts = list(dict.fromkeys([*entities[:2], *[c.lower() for c in cap_words[:3]], *ascii_words[:5]]))
        fallback = " ".join(parts[:6]).strip() or (f"{geo_en} documentary scene".strip() if geo_en else "documentary editorial scene")
        if geo_native and beat_geo in ("jp", "pl", "vn", "id"):
            queries.append(f"{geo_native} {spoken_text[:28].strip()}".strip())
        queries.append(fallback)

    return queries[:2]


def decompose_plan_to_shot_sheet(
    plan_path: Path,
    max_beat_sec: float = 5.5,
    out_path: Path | None = None,
) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    scenes = plan.get("scenes") or []
    if not scenes:
        raise ValueError(f"No 'scenes' found in {plan_path}")

    speed = float(plan.get("speed") or 1.0)
    target_mkt = str(plan.get("target_market") or plan.get("language") or "vi").strip().lower().split("-")[0]
    episode_topic = str(plan.get("topic") or plan.get("title") or (plan.get("title_options") or [""])[0] or "").strip()

    beats: list[dict[str, Any]] = []
    global_idx = 0
    for s_idx, sc in enumerate(scenes, 1):
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        narr = str(sc.get("narration") or "").strip()
        vis_intent = str(sc.get("visual_intent") or "").strip()
        explicit_qs = [str(q).strip() for q in (sc.get("search_queries") or []) if str(q).strip()]
        broll_qs = [str(q).strip() for q in (sc.get("broll_queries") or []) if str(q).strip()]
        is_cjk = target_mkt in ("ja", "zh") or _is_cjk(narr)

        chunks = split_narration_to_beats(narr, is_cjk=is_cjk, max_beat_sec=max_beat_sec, speed=speed)
        for b_idx, chunk in enumerate(chunks, 1):
            global_idx += 1
            asset_type = classify_beat_asset_type(chunk, vis_intent)
            grammar_role = classify_visual_grammar_role(chunk, vis_intent, asset_type=asset_type)
            req_objs = extract_required_objects(chunk, asset_type=asset_type)
            beat_geo = resolve_beat_geography(
                chunk,
                visual_intent=vis_intent,
                episode_context=episode_topic,
                target_market=target_mkt,
            )
            qs = derive_beat_queries(
                chunk,
                vis_intent,
                explicit_queries=explicit_qs if b_idx == 1 else None,
                asset_type=asset_type,
                episode_context=episode_topic,
                target_market=target_mkt,
            )
            if broll_qs:
                rot = (b_idx - 1) % len(broll_qs)
                rotated_broll = broll_qs[rot:] + broll_qs[:rot]
                # Prepend explicit English broll_queries ahead of generic CJK sentence fallbacks
                non_prose_qs = [q for q in qs if not (_is_cjk(q) and any(p in q for p in ("。", "、", "？", "?")) and len(q) > 16)]
                qs = list(dict.fromkeys([*rotated_broll[:1], *non_prose_qs, *rotated_broll[1:]]))[:3]
            beats.append(
                {
                    "shot_num": global_idx,
                    "shot_id": f"{sid}__b{b_idx:02d}",
                    "scene_id": sid,
                    "beat_index": b_idx,
                    "beats_in_scene": len(chunks),
                    "spoken_text": chunk,
                    "spoken_anchor": _extract_spoken_anchor(chunk, is_cjk=is_cjk),
                    "est_duration_sec": _estimate_read_sec(chunk, is_cjk=is_cjk, speed=speed),
                    "recommended_asset_type": asset_type,
                    "visual_grammar_role": grammar_role,
                    "beat_geography": beat_geo,
                    "required_objects": req_objs,
                    "search_queries": qs,
                    "scene_visual_intent": vis_intent,
                }
            )

    payload = {
        "generated_at": dt.datetime.now().isoformat(),
        "plan_path": str(plan_path.resolve()),
        "channel_id": plan.get("channel_id") or "",
        "video_format": str(plan.get("video_format") or ""),
        "target_market": target_mkt,
        "episode_topic": episode_topic,
        "scenes_count": len(scenes),
        "total_beats": len(beats),
        "beats": beats,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(f"[bold green]Decomposed {len(scenes)} scenes -> {len(beats)} visual beats -> {out_path.resolve()}[/bold green]")
    return payload


def _strip_html(raw: str) -> str:
    txt = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


_PHOTO_NOISE_WORDS = frozenset(
    {
        "4k", "8k", "b-roll", "broll", "footage", "closeup", "close-up", "aerial",
        "timelapse", "time-lapse", "modern", "service", "interior", "scene", "checking",
        "historical", "photo", "cinematic", "drone", "flycam",
    }
)


def _compact_photo_query(query: str, max_words: int = 3) -> str:
    raw_words = [w for w in re.split(r"\s+", (query or "").strip()) if w]
    if len(raw_words) <= max_words:
        return " ".join(raw_words)
    kept = [w for w in raw_words if w.lower() not in _PHOTO_NOISE_WORDS]
    if not kept:
        kept = raw_words
    return " ".join(kept[:max_words])


_VIDEO_QUERY_NOISE_WORDS = _PHOTO_NOISE_WORDS | frozenset(
    {
        "high", "speed", "massive", "mega", "deep", "blue", "calm", "wide",
        "exterior", "lighting", "view", "sunset", "dusk", "night", "sailing",
        "entering", "loading", "crossing", "international", "documentary",
    }
)
_ALLOWED_OPEN_VIDEO_EXTS = {".webm", ".mp4", ".ogv", ".ogg", ".mpg", ".mpeg", ".mov"}
_NASA_TRIGGER_KW = (
    "space", "earth", "globe", "satellite", "orbit", "ocean", "sea", "night lights",
    "cosmos", "universe", "planet", "solar", "astronomy", "tectonic", "research vessel",
)


def _compact_open_video_queries(query: str) -> list[str]:
    q = (query or "").strip()
    if not q:
        return []
    # Skip full CJK narration sentences that won't match media archive filenames
    if _is_cjk(q) and (any(p in q for p in ("。", "、", "？", "?")) or len(q.replace(" ", "")) > 14):
        ascii_only = " ".join(re.findall(r"[A-Za-z0-9]{2,}", q))
        if not ascii_only:
            return []
        q = ascii_only
    raw_words = [w for w in re.split(r"[\s,/]+", q) if len(w) >= 2]
    kept = [w for w in raw_words if w.lower() not in _VIDEO_QUERY_NOISE_WORDS]
    if not kept:
        kept = [w for w in raw_words if w.lower() not in _PHOTO_NOISE_WORDS] or raw_words
    candidates: list[str] = []
    if len(kept) >= 3:
        candidates.append(" ".join(kept[:3]))
    if len(kept) >= 2:
        q2_front = " ".join(kept[:2])
        q2_tail = " ".join(kept[-2:])
        if q2_front not in candidates:
            candidates.append(q2_front)
        if q2_tail not in candidates:
            candidates.append(q2_tail)
    elif kept:
        candidates.append(kept[0])
    return candidates[:3]


_RAIL_QUERY_INTENT_RE = re.compile(
    r"(?:\btrain(?:s)?\b|\brail(?:way|road)?\b|\bshinkansen\b|\bsubway\b|\bmetro\b|\blocomotive\b|\bstation\b|電車|鉄道|新幹線|駅|列車)",
    re.I,
)
_AMATEUR_RAILFAN_SPOTTER_RE = re.compile(
    r"(?:\btreinstel\b|\bsneltrein\b|\bspoorlijn\b|\bbahnhof\b|\btrains?\s+pass(?:ing)?\b|\bfrom\s+the\s+\w+\s+overpass\b|\bplatform\s+screen\b)",
    re.I,
)
_RAW_HANDHELD_DUMP_RE = re.compile(r"video---\d{4}-\d{2}-\d{2}\s+\d{3}", re.I)


def search_wikimedia_videos(
    query: str,
    limit: int = 4,
    min_width: int = 640,
    max_bytes: int = 220_000_000,
) -> list[dict[str, Any]]:
    url = "https://commons.wikimedia.org/w/api.php"
    attempt_queries = _compact_open_video_queries(query)
    if not attempt_queries:
        return []

    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for q_try in attempt_queries:
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"{q_try} filetype:video",
            "gsrlimit": str(max(8, limit * 3)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
        }
        try:
            resp = httpx.get(url, params=params, headers={"User-Agent": WIKIMEDIA_USER_AGENT}, timeout=12.0, follow_redirects=True)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            console.print(f"[yellow]Wikimedia Video warning ({q_try}): {exc}[/yellow]")
            continue

        pages = (data.get("query") or {}).get("pages") or {}
        for _, page in pages.items():
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            vid_url = str(info.get("url") or "").strip()
            if not vid_url or vid_url in seen_urls:
                continue
            ext = Path(urlparse(vid_url).path).suffix.lower()
            mime = str(info.get("mime") or "").lower()
            if ext not in _ALLOWED_OPEN_VIDEO_EXTS and not mime.startswith("video/"):
                continue
            w = int(info.get("width") or 0)
            h = int(info.get("height") or 0)
            fsize = int(info.get("size") or 0)
            if w and w < min_width and h < min_width:
                continue
            if fsize and fsize > max_bytes:
                continue
            meta = info.get("extmetadata") or {}
            lic = _strip_html((meta.get("LicenseShortName") or {}).get("value") or "")
            artist = _strip_html((meta.get("Artist") or {}).get("value") or "")
            desc = _strip_html((meta.get("ImageDescription") or {}).get("value") or "")
            title = str(page.get("title") or "").replace("File:", "").strip()
            blob_low = f"{title} {desc} {lic}".casefold()
            if any(wm in blob_low for wm in WATERMARK_TEXT_MARKERS):
                continue
            wants_rail = bool(_RAIL_QUERY_INTENT_RE.search(query))
            if not wants_rail and _AMATEUR_RAILFAN_SPOTTER_RE.search(f"{title} {desc[:160]}"):
                continue
            rel = compute_query_relevance(query, f"{title} {desc[:160]}", channel=artist)
            raw_rel = float(rel["relevance_score"] or 0.0)
            if raw_rel < 18.0 and not rel["matched_tokens"]:
                continue
            hd_bonus = 8.0 if w >= 1280 or h >= 1280 else 0.0
            handheld_penalty = 14.0 if _RAW_HANDHELD_DUMP_RE.search(title) else 0.0
            score = round(min(96.0, max(18.0, raw_rel + hd_bonus - handheld_penalty)), 1)
            seen_urls.add(vid_url)
            results.append(
                {
                    "provider": "wikimedia_video",
                    "asset_type": "video",
                    "source_id": extract_canonical_source_id(vid_url),
                    "url": vid_url,
                    "page_url": info.get("descriptionurl") or vid_url,
                    "title": title,
                    "channel": artist[:80] or "Wikimedia Commons",
                    "description_snippet": desc[:280],
                    "duration_sec": 30.0,
                    "width": w,
                    "height": h,
                    "aspect": "vertical" if h > w else "horizontal",
                    "license": lic or "CC BY-SA (Wikimedia Commons)",
                    "credit_line": f"Video: {title} by {artist[:80] or 'Wikimedia contributor'} (Wikimedia Commons, {lic or 'CC'})",
                    "matched_query": q_try,
                    "relevance_score": score,
                    "matched_tokens": rel["matched_tokens"],
                }
            )
            if len(results) >= limit:
                return results
        if len(results) >= max(2, limit):
            break
    return results


def search_internet_archive_videos(
    query: str,
    limit: int = 2,
    max_duration: int = 480,
    max_bytes: int = 220_000_000,
    cc_only: bool = False,
) -> list[dict[str, Any]]:
    attempt_queries = _compact_open_video_queries(query)
    if not attempt_queries:
        return []
    lic_clause = (
        " AND (licenseurl:*creativecommons* OR licenseurl:*publicdomain* OR collection:prelinger OR collection:fedflix)"
        if cc_only
        else ""
    )
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for q_try in attempt_queries[:2]:
        ia_q = f"({q_try}) AND mediatype:movies AND NOT collection:tvarchive AND NOT identifier:youtube-*{lic_clause}"
        try:
            resp = httpx.get(
                "https://archive.org/advancedsearch.php",
                params=[
                    ("q", ia_q),
                    ("fl[]", "identifier"),
                    ("fl[]", "title"),
                    ("fl[]", "description"),
                    ("fl[]", "creator"),
                    ("fl[]", "licenseurl"),
                    ("rows", str(max(4, limit * 2))),
                    ("output", "json"),
                ],
                headers={"User-Agent": WIKIMEDIA_USER_AGENT},
                timeout=12.0,
                follow_redirects=True,
            )
            resp.raise_for_status()
            docs = ((resp.json().get("response") or {}).get("docs") or [])
        except Exception as exc:
            console.print(f"[yellow]Internet Archive warning ({q_try}): {exc}[/yellow]")
            continue

        for doc in docs:
            ident = str(doc.get("identifier") or "").strip()
            if not ident or ident.lower().startswith("youtube-"):
                continue
            title = str(doc.get("title") or ident).strip()
            raw_desc = doc.get("description") or ""
            desc = " ".join(raw_desc) if isinstance(raw_desc, list) else str(raw_desc)
            creator_raw = doc.get("creator") or "Internet Archive"
            creator = ", ".join(creator_raw) if isinstance(creator_raw, list) else str(creator_raw)
            lic_url = str(doc.get("licenseurl") or "").strip()
            blob_low = f"{title} {desc[:200]} {creator}".casefold()
            if any(wm in blob_low for wm in WATERMARK_TEXT_MARKERS):
                continue
            try:
                f_resp = httpx.get(
                    f"https://archive.org/metadata/{quote(ident)}/files",
                    headers={"User-Agent": WIKIMEDIA_USER_AGENT},
                    timeout=8.0,
                    follow_redirects=True,
                )
                f_resp.raise_for_status()
                files = f_resp.json().get("result") or []
            except Exception:
                continue

            best_mp4: dict[str, Any] | None = None
            for f in files:
                fname = str(f.get("name") or "").strip()
                if not fname.lower().endswith(".mp4") or fname.lower().endswith(".ia.mp4"):
                    pass
                if not fname.lower().endswith(".mp4"):
                    continue
                try:
                    fsize = int(f.get("size") or 0)
                except ValueError:
                    fsize = 0
                if fsize and (fsize > max_bytes or fsize < 50_000):
                    continue
                dur = 0.0
                raw_len = str(f.get("length") or "").strip()
                if raw_len:
                    try:
                        if ":" in raw_len:
                            parts = [float(p) for p in raw_len.split(":")]
                            for p in parts:
                                dur = dur * 60.0 + p
                        else:
                            dur = float(raw_len)
                    except ValueError:
                        dur = 0.0
                if dur and (dur < 3.0 or dur > max_duration):
                    continue
                best_mp4 = {"name": fname, "dur": dur or 45.0, "w": int(f.get("width") or 0), "h": int(f.get("height") or 0)}
                if not fname.lower().endswith(".ia.mp4"):
                    break
            if not best_mp4:
                continue
            dl_url = f"https://archive.org/download/{quote(ident)}/{quote(best_mp4['name'])}"
            if dl_url in seen_urls:
                continue
            seen_urls.add(dl_url)
            rel = compute_query_relevance(query, f"{title} {desc[:160]}", channel=creator)
            lic_label = "Creative Commons / Public Domain (Internet Archive)" if not lic_url else f"Open License ({lic_url})"
            results.append(
                {
                    "provider": "internet_archive_video",
                    "asset_type": "video",
                    "source_id": extract_canonical_source_id(dl_url),
                    "url": dl_url,
                    "page_url": f"https://archive.org/details/{quote(ident)}",
                    "title": title,
                    "channel": creator[:80] or "Internet Archive",
                    "description_snippet": _strip_html(desc)[:280],
                    "duration_sec": round(float(best_mp4["dur"]), 1),
                    "width": best_mp4["w"],
                    "height": best_mp4["h"],
                    "aspect": "vertical" if best_mp4["h"] > best_mp4["w"] > 0 else "horizontal",
                    "license": lic_label,
                    "credit_line": f"Archival Video: {title} ({creator[:60]}, Internet Archive)",
                    "matched_query": q_try,
                    "relevance_score": round(min(92.0, max(50.0, rel["relevance_score"])), 1),
                    "matched_tokens": rel["matched_tokens"],
                }
            )
            if len(results) >= limit:
                return results
        if results:
            break
    return results


def search_nasa_videos(query: str, limit: int = 2) -> list[dict[str, Any]]:
    attempt_queries = _compact_open_video_queries(query)
    if not attempt_queries:
        return []
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for q_try in attempt_queries[:1]:
        try:
            resp = httpx.get(
                "https://images-api.nasa.gov/search",
                params={"q": q_try, "media_type": "video", "page_size": str(max(3, limit * 2))},
                headers={"User-Agent": WIKIMEDIA_USER_AGENT},
                timeout=10.0,
                follow_redirects=True,
            )
            resp.raise_for_status()
            items = ((resp.json().get("collection") or {}).get("items") or [])
        except Exception:
            continue

        for it in items:
            d0 = (it.get("data") or [{}])[0]
            href = str(it.get("href") or "").strip()
            if not href:
                continue
            try:
                c_resp = httpx.get(href, headers={"User-Agent": WIKIMEDIA_USER_AGENT}, timeout=8.0, follow_redirects=True)
                c_resp.raise_for_status()
                urls = [str(u) for u in (c_resp.json() or []) if str(u).lower().endswith(".mp4")]
            except Exception:
                continue
            if not urls:
                continue
            chosen = (
                next((u for u in urls if "~large.mp4" in u.lower()), None)
                or next((u for u in urls if "~medium.mp4" in u.lower()), None)
                or next((u for u in urls if "~orig.mp4" in u.lower()), None)
                or urls[0]
            )
            if chosen in seen_urls:
                continue
            seen_urls.add(chosen)
            title = str(d0.get("title") or d0.get("nasa_id") or q_try).strip()
            desc = str(d0.get("description") or "")[:240]
            rel = compute_query_relevance(query, f"{title} {desc}", channel="NASA")
            results.append(
                {
                    "provider": "nasa_video",
                    "asset_type": "video",
                    "source_id": extract_canonical_source_id(chosen),
                    "url": chosen,
                    "page_url": f"https://images.nasa.gov/details/{d0.get('nasa_id') or ''}",
                    "title": title,
                    "channel": str(d0.get("center") or "NASA"),
                    "description_snippet": _strip_html(desc)[:260],
                    "duration_sec": 35.0,
                    "width": 1920,
                    "height": 1080,
                    "aspect": "horizontal",
                    "license": "Public Domain (NASA)",
                    "credit_line": f"Video: {title} (NASA Public Domain)",
                    "matched_query": q_try,
                    "relevance_score": round(min(94.0, max(54.0, rel["relevance_score"] + 6.0)), 1),
                    "matched_tokens": rel["matched_tokens"],
                }
            )
            if len(results) >= limit:
                return results
    return results


def search_wikimedia_photos(query: str, limit: int = 5, min_width: int = 960) -> list[dict[str, Any]]:
    url = "https://commons.wikimedia.org/w/api.php"
    compact_q = _compact_photo_query(query, max_words=3)
    attempt_queries = [compact_q]
    words_2 = " ".join(compact_q.split()[:2])
    if words_2 and words_2 != compact_q:
        attempt_queries.append(words_2)

    results: list[dict[str, Any]] = []
    for q_try in attempt_queries:
        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrsearch": f"{q_try} filetype:bitmap",
            "gsrlimit": str(max(8, limit * 3)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1920",
        }
        try:
            resp = httpx.get(url, params=params, headers={"User-Agent": WIKIMEDIA_USER_AGENT}, timeout=15.0, follow_redirects=True)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            console.print(f"[yellow]Wikimedia Commons warning ({q_try}): {exc}[/yellow]")
            continue

        pages = (data.get("query") or {}).get("pages") or {}
        for _, page in pages.items():
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            img_url = str(info.get("url") or "").strip()
            if not img_url:
                continue
            ext = Path(urlparse(img_url).path).suffix.lower()
            if ext not in ALLOWED_IMAGE_EXTS:
                continue
            w = int(info.get("width") or 0)
            h = int(info.get("height") or 0)
            if w < min_width:
                continue
            meta = info.get("extmetadata") or {}
            lic = _strip_html((meta.get("LicenseShortName") or {}).get("value") or "")
            artist = _strip_html((meta.get("Artist") or {}).get("value") or "")
            desc = _strip_html((meta.get("ImageDescription") or {}).get("value") or "")
            title = str(page.get("title") or "").replace("File:", "").strip()
            blob_low = f"{title} {desc} {lic}".casefold()
            if any(wm in blob_low for wm in WATERMARK_TEXT_MARKERS):
                continue
            dl_url = str(info.get("thumburl") or img_url) if w > 3200 and info.get("thumburl") else img_url
            results.append(
                {
                    "provider": "wikimedia_commons",
                    "asset_type": "photo",
                    "source_id": extract_canonical_source_id(img_url),
                    "url": dl_url,
                    "original_page": info.get("descriptionurl") or img_url,
                    "title": title,
                    "description": desc[:280],
                    "width": w,
                    "height": h,
                    "license": lic or "Wikimedia Commons",
                    "artist": artist[:120],
                    "credit_line": f"Photo: {title} by {artist or 'Wikimedia contributor'} (Wikimedia Commons, {lic or 'Free License'})",
                }
            )
            if len(results) >= limit:
                return results
        if results:
            break
    return results


def search_openverse_photos(query: str, limit: int = 5, min_width: int = 960) -> list[dict[str, Any]]:
    url = "https://api.openverse.org/v1/images/"
    compact_q = _compact_photo_query(query, max_words=3)
    params = {
        "q": compact_q,
        "license_type": "commercial,modification",
        "page_size": str(max(10, limit * 3)),
    }
    results: list[dict[str, Any]] = []
    try:
        resp = httpx.get(url, params=params, headers={"User-Agent": OPENVERSE_USER_AGENT}, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
        data = resp.json()
    except Exception as exc:
        console.print(f"[yellow]Openverse warning ({query}): {exc}[/yellow]")
        return results

    for item in data.get("results") or []:
        img_url = str(item.get("url") or "").strip()
        if not img_url:
            continue
        ext = Path(urlparse(img_url).path).suffix.lower()
        if ext and ext not in ALLOWED_IMAGE_EXTS:
            continue
        w = int(item.get("width") or 0)
        h = int(item.get("height") or 0)
        if w and w < min_width:
            continue
        title = str(item.get("title") or "").strip()
        lic = f"{item.get('license') or ''} {item.get('license_version') or ''}".strip().upper()
        creator = str(item.get("creator") or "").strip()
        if any(wm in f"{title} {img_url}".casefold() for wm in WATERMARK_TEXT_MARKERS):
            continue
        results.append(
            {
                "provider": "openverse",
                "asset_type": "photo",
                "source_id": extract_canonical_source_id(img_url),
                "url": img_url,
                "original_page": item.get("foreign_landing_url") or img_url,
                "title": title,
                "description": "",
                "width": w,
                "height": h,
                "license": lic or "CC",
                "artist": creator[:120],
                "credit_line": f"Photo: {title or 'Archive'} by {creator or 'Openverse author'} (Openverse, {lic or 'CC'})",
            }
        )
        if len(results) >= limit:
            break
    return results


def search_pexels_assets(
    query: str,
    limit: int = 4,
    orientation: str = "landscape",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    api_key = (os.environ.get("PEXELS_API_KEY") or "").strip()
    if not api_key:
        return [], []
    orient = "portrait" if str(orientation or "").strip().lower() == "portrait" else "landscape"
    headers = {"Authorization": api_key, "User-Agent": WIKIMEDIA_USER_AGENT}
    videos: list[dict[str, Any]] = []
    photos: list[dict[str, Any]] = []
    try:
        rv = httpx.get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": limit, "orientation": orient},
            headers=headers,
            timeout=12.0,
        )
        if rv.status_code == 200:
            for v in (rv.json().get("videos") or [])[:limit]:
                raw_files = v.get("video_files") or []
                if orient == "portrait":
                    files = sorted(
                        [
                            f
                            for f in raw_files
                            if int(f.get("height") or 0) > int(f.get("width") or 0)
                            and int(f.get("height") or 0) >= 720
                        ],
                        key=lambda x: (abs(int(x.get("height") or 0) - 1920), -int(x.get("width") or 0)),
                    )
                else:
                    files = sorted(
                        [f for f in raw_files if (f.get("width") or 0) >= 1280],
                        key=lambda x: abs(int(x.get("height") or 0) - 1080),
                    )
                if not files:
                    continue
                vf = files[0]
                vw = int(vf.get("width") or 0)
                vh = int(vf.get("height") or 0)
                videos.append(
                    {
                        "provider": "pexels_video",
                        "asset_type": "video",
                        "source_id": extract_canonical_source_id(vf["link"]),
                        "url": vf["link"],
                        "page_url": v.get("url") or "",
                        "title": f"Pexels Video #{v.get('id')}: {query}",
                        "channel": (v.get("user") or {}).get("name") or "Pexels",
                        "duration_sec": float(v.get("duration") or 0),
                        "width": vw,
                        "height": vh,
                        "aspect": "vertical" if vh > vw else "horizontal",
                        "license": "Pexels Free Commercial License",
                        "relevance_score": 85.0,
                    }
                )
    except Exception:
        pass
    try:
        rp = httpx.get(
            "https://api.pexels.com/v1/search",
            params={"query": query, "per_page": limit, "orientation": orient},
            headers=headers,
            timeout=12.0,
        )
        if rp.status_code == 200:
            for p in (rp.json().get("photos") or [])[:limit]:
                src = p.get("src") or {}
                dl = src.get("large2x") or src.get("original") or ""
                if not dl:
                    continue
                pw = int(p.get("width") or 0)
                ph = int(p.get("height") or 0)
                photos.append(
                    {
                        "provider": "pexels_photo",
                        "asset_type": "photo",
                        "source_id": extract_canonical_source_id(dl),
                        "url": dl,
                        "original_page": p.get("url") or dl,
                        "title": p.get("alt") or f"Pexels Photo #{p.get('id')}",
                        "width": pw,
                        "height": ph,
                        "aspect": "vertical" if ph > pw else "horizontal",
                        "license": "Pexels Free Commercial License",
                        "artist": p.get("photographer") or "Pexels",
                        "credit_line": f"Photo by {p.get('photographer') or 'Pexels'} (Pexels)",
                    }
                )
    except Exception:
        pass
    return videos, photos


def search_pixabay_assets(
    query: str,
    limit: int = 4,
    orientation: str = "landscape",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    api_key = (os.environ.get("PIXABAY_API_KEY") or "").strip()
    if not api_key:
        return [], []
    orient = "portrait" if str(orientation or "").strip().lower() == "portrait" else "landscape"
    videos: list[dict[str, Any]] = []
    photos: list[dict[str, Any]] = []
    try:
        v_per_page = min(20, max(limit * 3, 10)) if orient == "portrait" else limit
        rv = httpx.get(
            "https://pixabay.com/api/videos/",
            params={"key": api_key, "q": query, "per_page": v_per_page},
            timeout=12.0,
        )
        if rv.status_code == 200:
            for h in rv.json().get("hits") or []:
                vdict = h.get("videos") or {}
                cand = vdict.get("large") or vdict.get("medium") or {}
                v_url = str(cand.get("url") or "").strip()
                if not v_url:
                    continue
                vw = int(cand.get("width") or 0)
                vh = int(cand.get("height") or 0)
                if orient == "portrait" and vh <= vw:
                    continue
                videos.append(
                    {
                        "provider": "pixabay_video",
                        "asset_type": "video",
                        "source_id": extract_canonical_source_id(v_url),
                        "url": v_url,
                        "page_url": h.get("pageURL") or "",
                        "title": f"Pixabay Video #{h.get('id')}: {h.get('tags') or query}",
                        "channel": h.get("user") or "Pixabay",
                        "duration_sec": float(h.get("duration") or 0),
                        "width": vw,
                        "height": vh,
                        "aspect": "vertical" if vh > vw else "horizontal",
                        "license": "Pixabay Content License",
                        "relevance_score": 82.0,
                    }
                )
                if len(videos) >= limit:
                    break
    except Exception:
        pass
    try:
        rp = httpx.get(
            "https://pixabay.com/api/",
            params={
                "key": api_key,
                "q": query,
                "image_type": "photo",
                "orientation": "vertical" if orient == "portrait" else "horizontal",
                "per_page": limit,
            },
            timeout=12.0,
        )
        if rp.status_code == 200:
            for h in (rp.json().get("hits") or [])[:limit]:
                p_url = str(h.get("largeImageURL") or h.get("fullHDURL") or "").strip()
                if not p_url:
                    continue
                pw = int(h.get("imageWidth") or 0)
                ph = int(h.get("imageHeight") or 0)
                photos.append(
                    {
                        "provider": "pixabay_photo",
                        "asset_type": "photo",
                        "source_id": extract_canonical_source_id(p_url),
                        "url": p_url,
                        "original_page": h.get("pageURL") or p_url,
                        "title": str(h.get("tags") or f"Pixabay #{h.get('id')}"),
                        "width": pw,
                        "height": ph,
                        "aspect": "vertical" if ph > pw else "horizontal",
                        "license": "Pixabay Content License",
                        "artist": h.get("user") or "Pixabay",
                        "credit_line": f"Photo by {h.get('user') or 'Pixabay'} (Pixabay)",
                    }
                )
    except Exception:
        pass
    return videos, photos


def _probe_video_candidates_for_query(
    vq: str,
    *,
    orient: str,
    cc_only: bool,
    max_duration: int,
    per_shot: int,
    dna: dict[str, Any],
    used_ids: set[str],
    sib_used: dict[str, Any],
    has_pexels: bool,
    has_pixabay: bool,
    yt_probe_cache: dict[str, list[dict[str, Any]]],
    no_youtube: bool = False,
    open_video_cache: dict[str, list[dict[str, Any]]] | None = None,
) -> list[dict[str, Any]]:
    is_portrait = orient == "portrait"
    yt_disabled = bool(no_youtube) or is_youtube_bot_blocked()
    q_key = f"{vq}::cc={cc_only}::orient={orient}::noyt={yt_disabled}"
    if q_key not in yt_probe_cache:
        filtered_hits: list[dict[str, Any]] = []
        if not yt_disabled:
            yt_q = f"{vq} creative commons" if cc_only else vq
            hits = (
                fast_youtube_shorts_probe(yt_q, limit=12)
                if is_portrait
                else fast_youtube_flat_probe(yt_q, limit=10, min_dur=10, max_dur=max_duration)
            )
            for item in hits:
                vid_sid = f"yt:{item['id']}"
                if vid_sid in used_ids or vid_sid in sib_used:
                    continue
                t_low = (item.get("title") or "").casefold()
                if is_forbidden_off_brand(item.get("title") or "", dna):
                    continue
                if any(wm in t_low for wm in WATERMARK_TEXT_MARKERS):
                    continue
                rel = compute_query_relevance(vq, item.get("title") or "", channel=item.get("channel") or "")
                is_short = bool(item.get("is_short_url")) or "/shorts/" in str(item.get("url") or "").lower()
                filtered_hits.append(
                    {
                        "provider": "youtube",
                        "asset_type": "video",
                        "source_id": vid_sid,
                        "url": item["url"],
                        "is_short_url": is_short,
                        "aspect": "vertical" if is_short else "unknown",
                        "title": item.get("title") or "",
                        "channel": item.get("channel") or "",
                        "duration_sec": item.get("duration_sec") or 0,
                        "view_count": item.get("view_count") or 0,
                        "matched_query": vq,
                        "relevance_score": rel["relevance_score"],
                        "matched_tokens": rel["matched_tokens"],
                    }
                )
        if has_pexels:
            px_v, _ = search_pexels_assets(vq, limit=per_shot, orientation=orient)
            filtered_hits.extend(px_v)
        if has_pixabay:
            pb_v, _ = search_pixabay_assets(vq, limit=per_shot, orientation=orient)
            filtered_hits.extend(pb_v)

        # Combine 0-key Direct-HTTP open video providers (Wikimedia Commons Video + Internet Archive + NASA)
        ov_cache = open_video_cache if open_video_cache is not None else {}
        compact_keys = _compact_open_video_queries(vq)
        cache_sig = f"open::{'|'.join(compact_keys)}::cc={cc_only}"
        if compact_keys:
            if cache_sig not in ov_cache:
                open_hits: list[dict[str, Any]] = []
                open_hits.extend(search_wikimedia_videos(vq, limit=max(2, per_shot)))
                vq_low = vq.casefold()
                if any(k in vq_low for k in _NASA_TRIGGER_KW):
                    open_hits.extend(search_nasa_videos(vq, limit=2))
                is_archival_q = any(k in vq_low for k in ("historic", "archive", "steam", "vintage", "1950", "1960", "1970", "1980"))
                if is_archival_q or len(open_hits) < 2:
                    open_hits.extend(
                        search_internet_archive_videos(vq, limit=2, max_duration=max(300, max_duration), cc_only=cc_only)
                    )
                ov_cache[cache_sig] = open_hits
            for oh in ov_cache[cache_sig]:
                if oh["source_id"] in used_ids or oh["source_id"] in sib_used:
                    continue
                filtered_hits.append(oh)

        def _provider_quality_tier(prov: str) -> int:
            p_low = (prov or "").strip().lower()
            if p_low in ("pexels", "pixabay", "nasa", "nasa_video"):
                return 2
            if p_low in ("wikimedia_video", "wikimedia", "internet_archive", "openverse"):
                return 1
            return 0

        filtered_hits.sort(
            key=lambda x: (
                (1 if x.get("aspect") == "vertical" else 0) if is_portrait else 0,
                _provider_quality_tier(str(x.get("provider") or "")),
                float(x.get("relevance_score") or 0.0),
                math.log10(max(1, int(x.get("view_count") or 1)) + 10),
            ),
            reverse=True,
        )
        yt_probe_cache[q_key] = filtered_hits
    return yt_probe_cache[q_key]


def hunt_assets_for_shots(
    shot_sheet_or_plan: Path,
    channel_id: str = "",
    per_shot: int = 3,
    cc_only: bool = False,
    max_duration: int = 240,
    limit_beats: int = 0,
    scene_filter: set[str] | None = None,
    include_photos: bool = False,
    orientation: str = "auto",
    portrait_fallback: bool = True,
    no_youtube: bool = False,
    out_path: Path | None = None,
) -> dict[str, Any]:
    _load_dotenv_if_present()
    if channel_id:
        os.environ["SVP_CHANNEL"] = channel_id.strip()
    if no_youtube:
        os.environ["SVP_NO_YOUTUBE"] = "1"

    raw_data = json.loads(shot_sheet_or_plan.read_text(encoding="utf-8"))
    if "beats" in raw_data:
        sheet = raw_data
    else:
        sheet = decompose_plan_to_shot_sheet(shot_sheet_or_plan)

    req_orient = str(orientation or "auto").strip().lower()
    if req_orient not in ("auto", "portrait", "landscape"):
        req_orient = "auto"
    if req_orient == "auto":
        fmt = str(sheet.get("video_format") or "").strip().lower()
        effective_orient = "portrait" if fmt == "short_9x16" else "landscape"
    else:
        effective_orient = req_orient

    beats = list(sheet.get("beats") or [])
    if scene_filter:
        beats = [b for b in beats if str(b.get("scene_id") or "") in scene_filter]
    if limit_beats > 0:
        beats = beats[:limit_beats]

    conn = get_conn(channel_id or None)
    status = get_status_payload(conn)
    dna = load_channel_dna(channel_id or None)
    used_ids = set(status["used_source_ids"])
    conn.close()

    ep_root = resolve_episode_root(shot_sheet_or_plan)
    sib_used = _scan_sibling_channel_manifests(ep_root) if _is_subpath(ep_root, RUNS_DIR) else {}

    has_pexels = bool((os.environ.get("PEXELS_API_KEY") or "").strip())
    has_pixabay = bool((os.environ.get("PIXABAY_API_KEY") or "").strip())

    shot_results: list[dict[str, Any]] = []
    yt_probe_cache: dict[str, list[dict[str, Any]]] = {}
    open_video_cache: dict[str, list[dict[str, Any]]] = {}
    photo_cache: dict[str, list[dict[str, Any]]] = {}

    for b in beats:
        queries = [str(q).strip() for q in (b.get("search_queries") or []) if str(q).strip()]
        if not queries:
            queries = derive_beat_queries(b.get("spoken_text") or "", b.get("scene_visual_intent") or "")
        asset_type = str(b.get("recommended_asset_type") or "video_broll")

        photo_cands: list[dict[str, Any]] = []
        video_cands: list[dict[str, Any]] = []

        # Video-First: hunt video B-roll FIRST for every non-map beat
        if asset_type in ("video_broll", "video_with_overlay", "archival_photo", "chart_card"):
            for vq in queries[:2]:
                cached = _probe_video_candidates_for_query(
                    vq,
                    orient=effective_orient,
                    cc_only=cc_only,
                    max_duration=max_duration,
                    per_shot=per_shot,
                    dna=dna,
                    used_ids=used_ids,
                    sib_used=sib_used,
                    has_pexels=has_pexels,
                    has_pixabay=has_pixabay,
                    yt_probe_cache=yt_probe_cache,
                    no_youtube=no_youtube,
                    open_video_cache=open_video_cache,
                )
                for vc in cached:
                    if vc["source_id"] in used_ids or vc["source_id"] in sib_used:
                        continue
                    if effective_orient == "portrait" and not portrait_fallback and vc.get("aspect") != "vertical":
                        continue
                    if not any(x["url"] == vc["url"] for x in video_cands):
                        video_cands.append(vc)

            if effective_orient == "portrait" and portrait_fallback and not any(v.get("aspect") == "vertical" for v in video_cands):
                for vq in queries[: (2 if not video_cands else 1)]:
                    fb_cached = _probe_video_candidates_for_query(
                        vq,
                        orient="landscape",
                        cc_only=cc_only,
                        max_duration=max_duration,
                        per_shot=per_shot,
                        dna=dna,
                        used_ids=used_ids,
                        sib_used=sib_used,
                        has_pexels=has_pexels,
                        has_pixabay=has_pixabay,
                        yt_probe_cache=yt_probe_cache,
                        no_youtube=no_youtube,
                        open_video_cache=open_video_cache,
                    )
                    for vc in fb_cached:
                        if vc["source_id"] in used_ids or vc["source_id"] in sib_used:
                            continue
                        if not any(x["url"] == vc["url"] for x in video_cands):
                            fb_item = dict(vc)
                            fb_item["fallback_horizontal"] = True
                            video_cands.append(fb_item)

            if effective_orient == "portrait":
                video_cands.sort(
                    key=lambda x: (
                        1 if x.get("aspect") == "vertical" else 0,
                        0 if x.get("fallback_horizontal") else 1,
                        float(x.get("relevance_score") or 0.0),
                        math.log10(max(1, int(x.get("view_count") or 1)) + 10),
                    ),
                    reverse=True,
                )

            if cc_only and video_cands:
                # Enrich top YouTube hits to filter strictly on Creative Commons license when --cc-only
                yt_urls = (
                    []
                    if (no_youtube or is_youtube_bot_blocked())
                    else [v["url"] for v in video_cands if v.get("provider") == "youtube"][: max(3, per_shot * 2)]
                )
                enriched = {e["url"]: e for e in enrich_video_metadata(yt_urls)} if yt_urls else {}
                strict_videos: list[dict[str, Any]] = []
                for v in video_cands:
                    if v.get("provider") != "youtube":
                        strict_videos.append(v)
                        continue
                    em = enriched.get(v["url"])
                    if not em:
                        continue
                    lic = (em.get("license") or "").lower()
                    if "creative commons" in lic or "cc" in lic:
                        v["license"] = em.get("license")
                        strict_videos.append(v)
                video_cands = strict_videos

        # Hunt static photos ONLY for deep archival_photo, explicit --include-photos, or video fallback
        should_hunt_photos = (
            asset_type == "archival_photo"
            or include_photos
            or (asset_type != "map_zoom" and len(video_cands) == 0)
        )
        if should_hunt_photos:
            for pq in queries[:2]:
                pq_key = f"{pq}::orient={effective_orient}"
                if pq_key not in photo_cache:
                    wm = search_wikimedia_photos(pq, limit=max(3, per_shot))
                    if len(wm) < 2:
                        ov = search_openverse_photos(pq, limit=max(3, per_shot))
                        wm.extend(ov)
                    if has_pexels:
                        _, px_p = search_pexels_assets(pq, limit=per_shot, orientation=effective_orient)
                        wm.extend(px_p)
                    if has_pixabay:
                        _, pb_p = search_pixabay_assets(pq, limit=per_shot, orientation=effective_orient)
                        wm.extend(pb_p)
                    if effective_orient == "portrait":
                        wm.sort(
                            key=lambda p: (
                                1 if int(p.get("height") or 0) > int(p.get("width") or 0) else 0,
                                float(p.get("relevance_score") or 0.0),
                            ),
                            reverse=True,
                        )
                    photo_cache[pq_key] = wm
                for pc in photo_cache[pq_key]:
                    sid = pc.get("source_id") or ""
                    if sid in used_ids or sid in sib_used:
                        continue
                    if not any(x["url"] == pc["url"] for x in photo_cands):
                        photo_cands.append(pc)

        shot_results.append(
            {
                "shot_num": b.get("shot_num"),
                "shot_id": b.get("shot_id"),
                "scene_id": b.get("scene_id"),
                "spoken_text": b.get("spoken_text"),
                "spoken_anchor": b.get("spoken_anchor"),
                "est_duration_sec": b.get("est_duration_sec"),
                "recommended_asset_type": asset_type,
                "queries": queries,
                "video_candidates": video_cands[:per_shot],
                "photo_candidates": photo_cands[:per_shot],
            }
        )

    report = {
        "hunted_at": dt.datetime.now().isoformat(),
        "source_sheet": str(shot_sheet_or_plan.resolve()),
        "channel_id": channel_id or sheet.get("channel_id") or "",
        "orientation": effective_orient,
        "requested_orientation": req_orient,
        "portrait_fallback": bool(portrait_fallback),
        "video_first_policy": True,
        "include_photos": include_photos,
        "cc_only": cc_only,
        "providers_active": {
            "wikimedia_commons": True,
            "wikimedia_video": True,
            "internet_archive_video": True,
            "nasa_video": True,
            "openverse": True,
            "youtube_ytdlp": not (bool(no_youtube) or is_youtube_bot_blocked()),
            "pexels_api": has_pexels,
            "pixabay_api": has_pixabay,
        },
        "beats_hunted": len(shot_results),
        "shots": shot_results,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(f"[bold green]Hunted assets for {len(shot_results)} shots -> {out_path.resolve()}[/bold green]")
    return report


def build_scene_candidates_from_shot_report(
    shot_report: dict[str, Any],
    plan_path: Path,
    existing_scene_broll: dict[str, Any] | None = None,
    out_path: Path | None = None,
) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8-sig"))
    scenes = plan.get("scenes") or []
    by_url: dict[str, dict[str, Any]] = {}
    scene_urls: dict[str, list[str]] = {str(s.get("scene_id") or f"scene_{i:02d}"): [] for i, s in enumerate(scenes, 1)}

    if existing_scene_broll:
        for c in existing_scene_broll.get("candidates") or []:
            u = str(c.get("url") or "").strip()
            if u:
                by_url[u] = dict(c)
                for sid in c.get("for_scenes") or []:
                    if sid in scene_urls and u not in scene_urls[sid]:
                        scene_urls[sid].append(u)

    for sh in shot_report.get("shots") or []:
        sid = str(sh.get("scene_id") or "")
        for vc in sh.get("video_candidates") or []:
            u = str(vc.get("url") or "").strip()
            if not u:
                continue
            if u not in by_url:
                by_url[u] = {
                    **vc,
                    "for_scenes": [sid] if sid else [],
                    "views_per_day": float(vc.get("views_per_day") or 1.0),
                }
            elif sid and sid not in by_url[u].setdefault("for_scenes", []):
                by_url[u]["for_scenes"].append(sid)
            if sid in scene_urls and u not in scene_urls[sid]:
                scene_urls[sid].append(u)

    scene_records: list[dict[str, Any]] = []
    for idx, sc in enumerate(scenes, 1):
        sid = str(sc.get("scene_id") or f"scene_{idx:02d}")
        u_list = scene_urls.get(sid) or []
        c_list = sorted([by_url[u] for u in u_list if u in by_url], key=lambda x: float(x.get("relevance_score") or 0.0), reverse=True)
        scene_records.append(
            {
                "scene_id": sid,
                "visual_intent": str(sc.get("visual_intent") or ""),
                "derived_queries": list(sc.get("broll_queries") or sc.get("search_queries") or []),
                "candidate_urls": [c["url"] for c in c_list],
                "candidates": c_list,
            }
        )

    all_cands = sorted(by_url.values(), key=lambda x: float(x.get("relevance_score") or 0.0), reverse=True)
    merged = {
        "hunted_at": dt.datetime.now().isoformat(),
        "plan_path": str(plan_path.resolve()),
        "scenes_count": len(scenes),
        "excluded_used_sources_count": int((existing_scene_broll or {}).get("excluded_used_sources_count") or 0),
        "scenes": scene_records,
        "candidates": all_cands,
    }
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    return merged


def ingest_photo_asset(
    url_or_path: str,
    run_dir: Path,
    slot: str = "source_photo",
    title: str = "",
    license_name: str = "",
    credit_line: str = "",
    min_width: int = 800,
) -> dict[str, Any]:
    clean_slot = re.sub(r"[^a-zA-Z0-9_-]", "_", slot.strip()) or "source_photo"
    src_dir = run_dir / clean_slot
    episode_root = resolve_episode_root(run_dir)
    episode_slug = episode_root.name

    local_cand = Path(url_or_path)
    if local_cand.exists() and local_cand.is_file():
        local_res = local_cand.resolve()
        if _is_subpath(local_res, RUNS_DIR) and not _is_subpath(local_res, episode_root):
            other_ep = resolve_episode_root(local_res).name
            raise RuntimeError(
                f"[shot_asset_hunter.ingest-photo] BLOCKED cross-project copy: '{local_res}' thuộc dự án khác '{other_ep}', "
                f"CẤM chép sang '{episode_slug}'!"
            )
    else:
        sid = extract_canonical_source_id(url_or_path)
        if sid and _is_subpath(episode_root, RUNS_DIR):
            cid = infer_channel_id_for_path(run_dir)
            try:
                conn = get_conn(cid or None)
                row = conn.execute(
                    "SELECT source_id, used_in_run, title FROM used_sources WHERE source_id = ?",
                    (sid,),
                ).fetchone()
                conn.close()
                if row and not is_same_episode_slug(str(row["used_in_run"] or ""), episode_slug):
                    raise RuntimeError(
                        f"[shot_asset_hunter.ingest-photo] BLOCKED duplicate cross-project photo URL: '{sid}' "
                        f"đã dùng ở '{row['used_in_run']}'!"
                    )
            except RuntimeError:
                raise
            except Exception:
                pass
            sib_used = _scan_sibling_channel_manifests(episode_root)
            if sid in sib_used:
                sib = sib_used[sid]
                raise RuntimeError(
                    f"[shot_asset_hunter.ingest-photo] BLOCKED duplicate sibling photo URL: '{sid}' "
                    f"đã tồn tại ở '{sib['episode_slug']}'!"
                )

    src_dir.mkdir(parents=True, exist_ok=True)
    if local_cand.exists() and local_cand.is_file():
        ext = local_cand.suffix.lower() if local_cand.suffix.lower() in ALLOWED_IMAGE_EXTS else ".jpg"
        target_img = src_dir / f"photo{ext}"
        shutil.copy2(local_cand, target_img)
    else:
        parsed_ext = Path(urlparse(url_or_path).path).suffix.lower()
        ext = parsed_ext if parsed_ext in ALLOWED_IMAGE_EXTS else ".jpg"
        target_img = src_dir / f"photo{ext}"
        resp = httpx.get(url_or_path, headers={"User-Agent": WIKIMEDIA_USER_AGENT}, timeout=25.0, follow_redirects=True)
        resp.raise_for_status()
        target_img.write_bytes(resp.content)

    with Image.open(target_img) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        if max(w, h) < min_width:
            target_img.unlink(missing_ok=True)
            raise ValueError(f"Ảnh quá nhỏ ({w}x{h} < {min_width}px): {url_or_path}")
        # Re-save normalized RGB jpg if webp/exotic mode to ensure universal FFmpeg/PIL compatibility
        if target_img.suffix.lower() == ".webp":
            norm_img = src_dir / "photo.jpg"
            rgb.save(norm_img, format="JPEG", quality=94)
            target_img.unlink(missing_ok=True)
            target_img = norm_img

    manifest = {
        "source_type": "archival_photo",
        "source_id": extract_canonical_source_id(url_or_path),
        "original_url": str(local_cand.resolve()) if local_cand.exists() else url_or_path,
        "title": title.strip() or target_img.stem,
        "license": license_name.strip() or "Public Domain / CC",
        "credit_line": credit_line.strip() or f"Photo: {title.strip() or target_img.stem}",
        "image_path": str(target_img.resolve()),
        "media": {"width": w, "height": h},
    }
    (src_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(f"[bold green]Ingested photo ({w}x{h}) -> {target_img.resolve()}[/bold green]")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Shot-Level Script Decomposer & Multi-Modal Asset Hunter")
    parser.add_argument("--channel", default="", help="Optional channel_id (e.g. goc_nhin_vu, map_keizai_jp)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_dec = sub.add_parser("decompose", help="Decompose script_draft.json/script_plan.json scenes into <=5.5s visual beats")
    p_dec.add_argument("--plan", required=True, help="Path to script_draft.json or script_plan.json")
    p_dec.add_argument("--max-beat-sec", type=float, default=5.5, help="Max target spoken duration per visual beat (default: 5.5s)")
    p_dec.add_argument("--out", required=True, help="Output shot_sheet.json path")

    p_hunt = sub.add_parser("hunt-shots", help="Video-First hunter: hunt video B-roll per beat first (photos only for archival_photo, --include-photos, or fallback)")
    grp = p_hunt.add_mutually_exclusive_group(required=True)
    grp.add_argument("--shot-sheet", help="Path to shot_sheet.json from `decompose`")
    grp.add_argument("--plan", help="Path to script_draft.json or script_plan.json (auto-decomposes)")
    p_hunt.add_argument("--per-shot", type=int, default=3, help="Max candidates per provider/type per beat (default: 3)")
    p_hunt.add_argument("--cc-only", action="store_true", help="Restrict YouTube video candidates to Creative Commons licenses")
    p_hunt.add_argument(
        "--no-youtube",
        action="store_true",
        help="Skip YouTube yt-dlp probes and hunt exclusively via Direct-HTTP open/stock APIs (Wikimedia, Internet Archive, NASA, Pexels, Pixabay)",
    )
    p_hunt.add_argument("--include-photos", action="store_true", help="Also hunt static photos even when video candidates exist")
    p_hunt.add_argument("--max-duration", type=int, default=240, help="Max YouTube candidate duration in seconds")
    p_hunt.add_argument("--limit-beats", type=int, default=0, help="Optional limit on number of beats to hunt (0 = all)")
    p_hunt.add_argument("--scene-ids", nargs="*", default=None, help="Optional subset of scene_ids for subagent batching")
    p_hunt.add_argument(
        "--orientation",
        choices=["auto", "portrait", "landscape"],
        default="auto",
        help="Preferred video/photo orientation (auto detects portrait for short_9x16)",
    )
    p_hunt.add_argument(
        "--no-portrait-fallback",
        action="store_true",
        help="When orientation=portrait, do not fall back to landscape hits if no vertical candidates are found",
    )
    p_hunt.add_argument("--out", required=True, help="Output shot_candidates.json path")

    p_img = sub.add_parser("ingest-photo", help="Download & verify a high-res photo into episode sources/<slot>/")
    p_img.add_argument("--url", required=True, help="Remote photo URL or local image path")
    p_img.add_argument("--run-dir", required=True, help="Episode sources dir (e.g. runs/<ch>/<slug>/sources)")
    p_img.add_argument("--slot", default="source_photo", help="Slot folder name (recommend source_photo_01)")
    p_img.add_argument("--title", default="", help="Descriptive photo title")
    p_img.add_argument("--license", default="", help="License string (e.g. Public Domain, CC BY-SA 4.0)")
    p_img.add_argument("--credit", default="", help="Attribution line for YouTube source_credits")
    p_img.add_argument("--min-width", type=int, default=800, help="Minimum max(width, height) in px (default: 800)")

    args = parser.parse_args()
    if args.channel:
        os.environ["SVP_CHANNEL"] = args.channel.strip()

    if args.cmd == "decompose":
        decompose_plan_to_shot_sheet(Path(args.plan), max_beat_sec=args.max_beat_sec, out_path=Path(args.out))
    elif args.cmd == "hunt-shots":
        src_p = Path(args.shot_sheet or args.plan)
        sc_filter = set(args.scene_ids) if args.scene_ids else None
        hunt_assets_for_shots(
            src_p,
            channel_id=args.channel,
            per_shot=args.per_shot,
            cc_only=args.cc_only,
            max_duration=args.max_duration,
            limit_beats=args.limit_beats,
            scene_filter=sc_filter,
            include_photos=bool(args.include_photos),
            orientation=args.orientation,
            portrait_fallback=not bool(args.no_portrait_fallback),
            no_youtube=bool(args.no_youtube),
            out_path=Path(args.out),
        )
    elif args.cmd == "ingest-photo":
        ingest_photo_asset(
            args.url,
            Path(args.run_dir),
            slot=args.slot,
            title=args.title,
            license_name=args.license,
            credit_line=args.credit,
            min_width=args.min_width,
        )


if __name__ == "__main__":
    main()
