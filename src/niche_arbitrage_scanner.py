#!/usr/bin/env python3
"""
Cross-Market Niche & Format Arbitrage Scanner + Skill Scaffolder (`niche_arbitrage_scanner.py`)

Zero-paid-API-required (with optional YOUTUBE_API_KEY support) workflow:
  1. `discover`       — Find outlier videos breaking out in the last week/month on small/mid
                        channels (views vs channel median & subs) and track 7-day / 30-day
                        view gains via SQLite snapshots.
  2. `audit`          — Evaluate YPP Reused/Inauthentic Content risk vs. Format Clonability,
                        detect Multi-Language Audio tracks on source videos, and score
                        supply/demand arbitrage gaps across target language markets.
  3. `scaffold-skill` — Generate a localized, YPP-safe production SKILL.md + references/
                        (+ optional .zip bundle) mapped to D:\\social-video-pipeline engines.
  4. `pipeline`       — End-to-end discover -> audit -> scaffold-skill run into runs\\arbitrage\\<slug>.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import shutil
import sqlite3
import statistics
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

import feedparser
import httpx
import yt_dlp
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

# Ensure sibling modules under src/ are importable regardless of working directory
SRC_DIR = Path(__file__).resolve().parent
REPO_ROOT = SRC_DIR.parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from compliance_guard import BLOCKED_CATEGORIES, HIGH_STRIKE_ENTITIES  # noqa: E402

DEFAULT_DB_PATH = REPO_ROOT / "data" / "niche_arbitrage.db"
DEFAULT_RUNS_DIR = REPO_ROOT / "runs" / "_lab" / "arbitrage"
DEFAULT_SKILLS_DIR = REPO_ROOT / ".agents" / "skills"
CHANNEL_CACHE_TTL_HOURS = 72

UPLOAD_WINDOWS: dict[str, dict[str, Any]] = {
    "week": {"days": 7, "sp": "EgIIAw%3D%3D", "default_age_days": 5, "label": "7 ngày qua (Week)"},
    "month": {"days": 30, "sp": "EgIIBA%3D%3D", "default_age_days": 15, "label": "30 ngày qua (Month)"},
    "year": {"days": 365, "sp": "EgIIBQ%3D%3D", "default_age_days": 120, "label": "1 năm qua (Year)"},
    "all": {"days": None, "sp": "", "default_age_days": 90, "label": "Toàn thời gian (All)"},
}

console = Console()


def build_ytdlp_search_spec(query: str, limit: int, upload_window: str = "month") -> tuple[str, int]:
    clean_q = re.sub(r"[#]+", " ", query or "").strip()
    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "all"
    sp = UPLOAD_WINDOWS[w]["sp"]
    if w == "all" or not sp:
        return (f"ytsearch{limit}:{clean_q}", limit)
    return (
        f"https://www.youtube.com/results?search_query={quote_plus(clean_q)}&sp={sp}",
        max(limit * 2, 16),
    )


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Built-in Market Profiles (Relative RPM tiers, WPM pacing, Cultural Context)
# ---------------------------------------------------------------------------

MARKET_PROFILES: dict[str, dict[str, Any]] = {
    "en": {
        "label": "English (US/UK/Global)",
        "hl": "en-US",
        "gl": "US",
        "wpm": 150,
        "rpm_tier": "Tier-1 High RPM",
        "rpm_weight": 14.0,
        "currency_examples": ["USD ($)", "$1,000", "$1B"],
        "local_context_examples": [
            "US/UK/Global cities, Wall Street, Silicon Valley, Medicare, college dorms",
            "Imperial + metric dual units where relevant (miles / km, °F / °C)",
        ],
        "taboo_foreign_markers": ["trung quốc hóa thô", "dịch word-by-word thiếu tự nhiên"],
        "audience_psychology": {
            "preferred_genres": [
                "personal_finance",
                "psychology",
                "true_crime",
                "economy_business",
                "science_space",
                "tech_ai",
                "history_mystery",
            ],
            "moderate_genres": [
                "geopolitics_map",
                "health_medical",
                "nature_survival",
                "ranking_infographic",
                "biography_sports",
                "stories_horror",
            ],
            "low_affinity_genres": ["culture_food"],
            "psychological_drivers": [
                "High-stakes curiosity gap & counter-intuitive payoff in first 25s",
                "Self-optimization, wealth mechanics & hidden-system explanations",
                "Deep investigative storytelling with clear narrative stakes",
            ],
            "viewing_context": "Mobile + Desktop/TV mixed; 10–22 min high-retention pacing; demands fast hook payoff.",
            "avoid_patterns": [
                "Slow throat-clearing intros",
                "Dry textbook lectures without narrative stakes",
                "Generic AI-slop voiceover or visuals",
            ],
        },
    },
    "vi": {
        "label": "Tiếng Việt (Vietnam)",
        "hl": "vi",
        "gl": "VN",
        "wpm": 285,
        "rpm_tier": "Tier-2 Local Cultural Advantage",
        "rpm_weight": 10.0,
        "currency_examples": ["VNĐ / đồng", "tỷ đồng", "$100M (quy đổi tỷ đồng)"],
        "local_context_examples": [
            "Hà Nội, TP.HCM, Đà Nẵng, đại học, ký túc xá, tuần quân sự, Zalo, xe máy",
            "Hệ mét chuẩn (°C, km, m²), quy đổi số liệu sang giá trị đời thường Việt Nam",
        ],
        "taboo_foreign_markers": [
            "Bắc Kinh",
            "vạn tệ",
            "nhân dân tệ (nếu bối cảnh VN)",
            "WeChat",
            "thiếu gia",
            "tiểu thư nhà họ",
            "đường lưỡi bò",
        ],
        "audience_psychology": {
            "preferred_genres": [
                "economy_business",
                "personal_finance",
                "stories_horror",
                "true_crime",
                "psychology",
                "health_medical",
                "geopolitics_map",
            ],
            "moderate_genres": [
                "history_mystery",
                "tech_ai",
                "nature_survival",
                "biography_sports",
                "culture_food",
            ],
            "low_affinity_genres": ["science_space", "ranking_infographic"],
            "psychological_drivers": [
                "Tâm lý thực dụng gắn túi tiền, công việc, nhà cửa, vàng & đời sống thường ngày",
                "Kể chuyện gần gũi, góc nhìn phản biện sắc sảo nhưng đời thường",
                "Tò mò vụ án có thật, tâm linh/kinh dị nghe đêm khuya & bài học nhân sinh",
            ],
            "viewing_context": "Mobile-first + nghe thụ động buổi tối/lái xe; ưa câu ngắn 15–20 từ, ví dụ quy đổi sang đời sống VN.",
            "avoid_patterns": [
                "Dịch máy mùi ngoại (vạn tệ, thiếu gia, WeChat)",
                "Lý thuyết hàn lâm xa rời thực tế đời sống",
                "Giọng đọc cứng hoặc sai chuẩn bản đồ Việt Nam",
            ],
        },
    },
    "ja": {
        "label": "日本語 (Japan)",
        "hl": "ja",
        "gl": "JP",
        "wpm": 320,
        "rpm_tier": "Tier-1.5 Mid-High RPM",
        "rpm_weight": 12.5,
        "currency_examples": ["円 (JPY)", "億円", "万円"],
        "local_context_examples": [
            "Tokyo, Osaka, Shinkansen, LINE, convenience stores (konbini), 自治体",
            "Connected-TV living-room viewing sweet spot: 17–25 min structured documentary",
            "Zero-fluff intro ('タイパ' — time-performance), polite documentary tone (です・ます調)",
            "Bracketed genre tags in titles (e.g. 【地図でわかる】, 【歴史解説】) + dense on-screen telop captions",
        ],
        "taboo_foreign_markers": [
            "アニメ・TV番組・J-POPの無断転載",
            "実在個人への誹謗中傷",
            "コピペ量産型ゆっくり解説",
            "不自然な機械翻訳調",
        ],
        "audience_psychology": {
            "preferred_genres": [
                "economy_business",
                "geopolitics_map",
                "history_mystery",
                "health_medical",
                "psychology",
                "ranking_infographic",
                "nature_survival",
            ],
            "moderate_genres": [
                "tech_ai",
                "science_space",
                "true_crime",
                "personal_finance",
                "culture_food",
            ],
            "low_affinity_genres": ["stories_horror", "biography_sports"],
            "psychological_drivers": [
                "Tư duy nhân–quả & cấu trúc tổ chức (なぜ崩壊したのか — vì sao sụp đổ/thành công)",
                "Tối ưu thời gian (タイパ — vào thẳng luận điểm không vòng vo)",
                "An tâm tri thức, so sánh vị thế Nhật Bản với thế giới & sức khỏe tuổi thọ",
            ],
            "viewing_context": "Connected TV phòng khách + tàu điện; ngọt nhất 15–25 phút, giọng điềm tĩnh です・ます調, telop rõ nét.",
            "avoid_patterns": [
                "Clickbait giật gân la hét kiểu Mỹ thiếu số liệu",
                "Công kích cá nhân hoặc văn phong thiếu lịch sự",
                "Mở bài dài dòng lan man mất thời gian",
            ],
        },
    },
    "id": {
        "label": "Bahasa Indonesia (Indonesia)",
        "hl": "id",
        "gl": "ID",
        "wpm": 145,
        "rpm_tier": "Tier-3 High-Volume / Long-Session Market",
        "rpm_weight": 8.5,
        "currency_examples": ["Rp (Rupiah)", "juta rupiah", "miliar rupiah", "USD ($)"],
        "local_context_examples": [
            "Jakarta, Surabaya, Nusantara, Selat Malaka, Jawa, Sumatera, WhatsApp, UMKM",
            "Bahasa Indonesia naratif sinematik (mengalir seperti dokumenter, tidak kaku terjemahan mesin, tidak memakai slang sempit)",
            "Sistem metrik (°C, km, m²), durasi ideal 18–35 menit untuk memaksimalkan mid-roll & watch time",
        ],
        "taboo_foreign_markers": [
            "konflik SARA (Suku, Agama, Ras, Antargolongan)",
            "penistaan agama / simbol tidak halal",
            "judi online / slot / gacor",
            "terjemahan kaku kata-per-kata",
        ],
        "audience_psychology": {
            "preferred_genres": [
                "history_mystery",
                "stories_horror",
                "nature_survival",
                "geopolitics_map",
                "true_crime",
                "biography_sports",
                "culture_food",
            ],
            "moderate_genres": [
                "science_space",
                "personal_finance",
                "economy_business",
                "ranking_infographic",
                "health_medical",
            ],
            "low_affinity_genres": ["tech_ai", "psychology"],
            "psychological_drivers": [
                "Tò mò bí ẩn chưa lời giải, lịch sử Nusantara, hàng hải & chuyện kỳ bí (Misteri / Mistis)",
                "Kể chuyện điện ảnh giàu cảm xúc, kịch tính sinh tồn & tự hào địa chính trị/lịch sử",
                "Chuyện sinh kế UMKM & tài chính gia đình thực tế dễ đồng cảm",
            ],
            "viewing_context": "Mobile-first 130M+ khán giả, phiên xem dài buổi tối 18–35 phút kiểu mini-doc Netflix tối ưu mid-roll.",
            "avoid_patterns": [
                "Xung đột SARA (sắc tộc, tôn giáo, chủng tộc, giai cấp)",
                "Bài giảng khô khan thiếu cốt truyện cảm xúc",
                "Tiếng Indonesia dịch máy cứng nhắc",
            ],
        },
    },
    "es": {
        "label": "Español (LATAM & Spain)",
        "hl": "es-419",
        "gl": "MX",
        "wpm": 160,
        "rpm_tier": "Tier-2 Global Volume",
        "rpm_weight": 9.0,
        "currency_examples": ["USD ($)", "MXN", "EUR (€)"],
        "local_context_examples": [
            "Neutral Latin American Spanish (español neutro), universal metric units",
            "Strong narrative hook & curiosity-gap pacing in first 25 seconds",
        ],
        "taboo_foreign_markers": ["tiếng lóng quá cục bộ 1 vùng làm mất khán giả LATAM/ES"],
        "audience_psychology": {
            "preferred_genres": [
                "history_mystery",
                "true_crime",
                "stories_horror",
                "science_space",
                "biography_sports",
                "nature_survival",
                "psychology",
            ],
            "moderate_genres": [
                "geopolitics_map",
                "economy_business",
                "personal_finance",
                "health_medical",
                "culture_food",
            ],
            "low_affinity_genres": ["tech_ai", "ranking_infographic"],
            "psychological_drivers": [
                "Kịch tính cảm xúc mạnh, bí ẩn văn minh cổ đại & câu chuyện có thật gây sốc",
                "Huyền thoại thể thao/nhân vật & sinh tồn cực hạn",
                "Tò mò vũ trụ, giả định What-If & tâm lý con người",
            ],
            "viewing_context": "Mobile + TV gia đình đa quốc gia (MX, CO, AR, ES); cần Español neutro, hook kịch tính trong 25s đầu.",
            "avoid_patterns": [
                "Tiếng lóng quá cục bộ 1 quốc gia làm rơi khán giả vùng khác",
                "Mở đầu chậm rãi quá học thuật",
            ],
        },
    },
    "ko": {
        "label": "한국어 (South Korea)",
        "hl": "ko",
        "gl": "KR",
        "wpm": 240,
        "rpm_tier": "Tier-1.5 Mid-High RPM",
        "rpm_weight": 12.0,
        "currency_examples": ["원 (KRW)", "억원", "만원"],
        "local_context_examples": [
            "Seoul, KakaoTalk, university/corporate framing, fast subtitle emphasis",
            "Crisp visual callouts and statistical comparison cards",
        ],
        "taboo_foreign_markers": ["dịch máy thiếu kính ngữ phù hợp (존댓말)"],
        "audience_psychology": {
            "preferred_genres": [
                "economy_business",
                "personal_finance",
                "psychology",
                "true_crime",
                "ranking_infographic",
                "tech_ai",
                "geopolitics_map",
            ],
            "moderate_genres": [
                "health_medical",
                "history_mystery",
                "culture_food",
                "science_space",
                "biography_sports",
            ],
            "low_affinity_genres": ["stories_horror", "nature_survival"],
            "psychological_drivers": [
                "Áp lực cạnh tranh, bất động sản, chaebol, sự sụp đổ doanh nghiệp & vị thế kinh tế",
                "Phân tích nhanh bằng số liệu so sánh trực quan, nhịp dựng gấp 2–3.5s/cảnh",
                "Tâm lý quan hệ xã hội & hồ sơ vụ án có thật",
            ],
            "viewing_context": "Mobile tốc độ cao trên tàu điện ngầm; cực ưa nhịp cắt nhanh, thẻ so sánh đối xứng và kính ngữ 존댓말.",
            "avoid_patterns": [
                "Nhịp dựng chậm kéo dài lê thê",
                "Dịch máy sai kính ngữ hoặc thiếu số liệu kiểm chứng",
            ],
        },
    },
    "de": {
        "label": "Deutsch (DACH)",
        "hl": "de",
        "gl": "DE",
        "wpm": 140,
        "rpm_tier": "Tier-1 High RPM",
        "rpm_weight": 14.0,
        "currency_examples": ["EUR (€)", "Mio. €", "Mrd. €"],
        "local_context_examples": [
            "DACH region (Germany, Austria, Switzerland), metric units, source citations",
            "Analytical, factual tone with clear historical/economic dates",
        ],
        "taboo_foreign_markers": ["clickbait phóng đại thiếu số liệu nguồn"],
        "audience_psychology": {
            "preferred_genres": [
                "economy_business",
                "geopolitics_map",
                "science_space",
                "history_mystery",
                "tech_ai",
                "personal_finance",
            ],
            "moderate_genres": ["health_medical", "nature_survival", "true_crime", "psychology"],
            "low_affinity_genres": ["stories_horror", "ranking_infographic"],
            "psychological_drivers": [
                "Tư duy thực chứng, phân tích kỹ thuật/kinh tế sâu, trích nguồn minh bạch",
                "Địa chính trị châu Âu, năng lượng, công nghiệp & lịch sử có hệ thống",
            ],
            "viewing_context": "Desktop/TV cao, khán giả kiên nhẫn với tài liệu 15–25 phút nếu lập luận chặt và trung lập.",
            "avoid_patterns": [
                "Giật tít phóng đại kiểu Mỹ thiếu số liệu",
                "Kịch tính hóa cảm xúc quá mức",
            ],
        },
    },
    "pt": {
        "label": "Português (Brazil & PT)",
        "hl": "pt-BR",
        "gl": "BR",
        "wpm": 155,
        "rpm_tier": "Tier-2 Global Volume",
        "rpm_weight": 9.0,
        "currency_examples": ["R$ (BRL)", "USD ($)"],
        "local_context_examples": [
            "Brazilian Portuguese storytelling cadence, metric units",
        ],
        "taboo_foreign_markers": ["dùng cấu trúc cứng nhắc của tiếng Bồ Đào Nha châu Âu cho tệp Brazil"],
        "audience_psychology": {
            "preferred_genres": [
                "true_crime",
                "history_mystery",
                "biography_sports",
                "personal_finance",
                "stories_horror",
                "psychology",
                "nature_survival",
            ],
            "moderate_genres": [
                "economy_business",
                "geopolitics_map",
                "science_space",
                "health_medical",
                "culture_food",
            ],
            "low_affinity_genres": ["tech_ai", "ranking_infographic"],
            "psychological_drivers": [
                "Kể chuyện gần gũi giàu năng lượng (PT-BR), câu chuyện nhân vật & bóng đá/thể thao",
                "Tài chính cá nhân thực chiến, bí ẩn lịch sử & hồ sơ vụ án",
            ],
            "viewing_context": "Mobile-first tại Brazil; nhịp kể nhanh, giọng thân thiện trực diện.",
            "avoid_patterns": [
                "Văn phong Bồ Đào Nha châu Âu cứng nhắc với tệp Brazil",
                "Bài giảng khô khan không có cao trào",
            ],
        },
    },
    "fr": {
        "label": "Français (FR/CA)",
        "hl": "fr",
        "gl": "FR",
        "wpm": 155,
        "rpm_tier": "Tier-1.5 Mid-High RPM",
        "rpm_weight": 12.0,
        "currency_examples": ["EUR (€)", "M€", "Md€"],
        "local_context_examples": [
            "Francophone editorial framing, metric units, historical/geographical rigor",
        ],
        "taboo_foreign_markers": ["lỗi dấu và văn phong dịch máy Anh-Pháp"],
        "audience_psychology": {
            "preferred_genres": [
                "geopolitics_map",
                "history_mystery",
                "economy_business",
                "science_space",
                "psychology",
                "culture_food",
            ],
            "moderate_genres": ["true_crime", "health_medical", "tech_ai", "nature_survival", "biography_sports"],
            "low_affinity_genres": ["ranking_infographic", "stories_horror"],
            "psychological_drivers": [
                "Phản biện tri thức, địa chính trị, lịch sử sâu & bản sắc văn hóa",
                "Lập luận mạch lạc kiểu báo chí phân tích Pháp",
            ],
            "viewing_context": "Desktop + TV + Mobile; chuộng phong cách essay/tài liệu tri thức 14–22 phút.",
            "avoid_patterns": [
                "Clickbait rẻ tiền thiếu chiều sâu",
                "Lỗi dấu và dịch máy Anh–Pháp",
            ],
        },
    },
    "pl": {
        "label": "Polski (Poland)",
        "hl": "pl",
        "gl": "PL",
        "wpm": 145,
        "rpm_tier": "Tier-1.5/2 Central Europe",
        "rpm_weight": 11.0,
        "currency_examples": ["zł (PLN)", "mld zł", "EUR (€)", "mld USD ($)"],
        "local_context_examples": [
            "Warsaw, Gdańsk, Baltic Sea, EU single market, NATO eastern flank, Visegrád & Central-Eastern Europe",
            "Metric units (km, °C, m²), natural analytical Polish without English-to-Polish calques",
            "Optimal 13–20 min documentary pacing for mid-roll retention",
        ],
        "taboo_foreign_markers": [
            "kalka językowa z angielskiego",
            "sensacyjny clickbait bez danych",
            "materiały z telewizji polskiej z prawami autorskimi",
        ],
        "audience_psychology": {
            "preferred_genres": [
                "geopolitics_map",
                "economy_business",
                "history_mystery",
                "tech_ai",
                "science_space",
                "true_crime",
            ],
            "moderate_genres": ["personal_finance", "nature_survival", "psychology", "health_medical", "biography_sports"],
            "low_affinity_genres": ["stories_horror", "ranking_infographic"],
            "psychological_drivers": [
                "Địa chính trị Trung–Đông Âu, an ninh NATO/EU, năng lượng & tăng trưởng kinh tế bằng số liệu",
                "Lịch sử châu Âu/Thế chiến/Chiến tranh Lạnh khách quan, có dữ kiện kiểm chứng",
            ],
            "viewing_context": "Desktop/TV + Mobile; nhịp tài liệu báo chí 13–20 phút, ưu tiên bản đồ 2D/3D và dữ kiện kiểm chứng.",
            "avoid_patterns": [
                "Kalka językowa (dịch từng chữ từ tiếng Anh)",
                "Giật gân thiếu dữ liệu nguồn",
            ],
        },
    },
}


def get_market_profile(lang: str) -> dict[str, Any]:
    code = (lang or "en").strip().lower().split("-")[0]
    if code in MARKET_PROFILES:
        return {"code": code, **MARKET_PROFILES[code]}
    return {
        "code": code,
        "label": f"Market ({code.upper()})",
        "hl": code,
        "gl": code.upper() if len(code) == 2 else "US",
        "wpm": 155,
        "rpm_tier": "Tier-2 Regional",
        "rpm_weight": 9.0,
        "currency_examples": ["Local currency / USD ($)"],
        "local_context_examples": ["Localized idioms, native metric/local units, local places"],
        "taboo_foreign_markers": ["literal machine translation"],
        "audience_psychology": {
            "preferred_genres": ["economy_business", "history_mystery", "psychology", "geopolitics_map"],
            "moderate_genres": ["personal_finance", "health_medical", "true_crime", "science_space"],
            "low_affinity_genres": [],
            "psychological_drivers": ["Localized relevance, clear curiosity gap, authentic native phrasing"],
            "viewing_context": "General mobile/desktop documentary pacing (12–20 min).",
            "avoid_patterns": ["Literal machine translation", "Unlocalized foreign cultural references"],
        },
    }


def slugify(text: str, max_len: int = 48) -> str:
    s = (text or "").strip().lower().replace("đ", "d")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not s:
        s = "niche-arbitrage"
    return s[:max_len].strip("-")


def _utcnow_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def _parse_iso(ts: str) -> dt.datetime:
    s = (ts or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    parsed = dt.datetime.fromisoformat(s)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed


# ---------------------------------------------------------------------------
# SQLite Persistence & Weekly / Monthly Velocity Tracking
# ---------------------------------------------------------------------------


def init_db(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS video_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            view_count INTEGER NOT NULL,
            channel_id TEXT,
            query TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_video_snapshots_vid_time
            ON video_snapshots (video_id, observed_at);

        CREATE TABLE IF NOT EXISTS channel_baselines (
            channel_key TEXT PRIMARY KEY,
            updated_at TEXT NOT NULL,
            channel_title TEXT,
            subs INTEGER,
            median_views INTEGER,
            sample_size INTEGER,
            recent_json TEXT
        );

        CREATE TABLE IF NOT EXISTS arbitrage_runs (
            slug TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            source_query TEXT,
            source_market TEXT,
            winning_market TEXT,
            report_json_path TEXT,
            report_md_path TEXT
        );
        """
    )
    conn.commit()
    return conn


def record_and_compute_period_velocity(
    conn: sqlite3.Connection,
    video_id: str,
    views: int,
    channel_id: str = "",
    query: str = "",
    observed_at: str | None = None,
) -> dict[str, Any]:
    now_iso = observed_at or _utcnow_iso()
    now_dt = _parse_iso(now_iso)

    rows = conn.execute(
        """
        SELECT observed_at, view_count
        FROM video_snapshots
        WHERE video_id = ?
        ORDER BY observed_at ASC
        """,
        (video_id,),
    ).fetchall()

    conn.execute(
        """
        INSERT INTO video_snapshots (video_id, observed_at, view_count, channel_id, query)
        VALUES (?, ?, ?, ?, ?)
        """,
        (video_id, now_iso, int(views), channel_id, query),
    )
    conn.commit()

    if not rows:
        return {
            "snapshot_count": 1,
            "previous_views": None,
            "elapsed_days": 0.0,
            "views_gain_7d": None,
            "views_gain_30d": None,
            "observed_views_per_week": None,
            "observed_views_per_month": None,
        }

    row_deltas: list[tuple[sqlite3.Row, float]] = []
    for r in rows:
        try:
            delta_days = (now_dt - _parse_iso(r["observed_at"])).total_seconds() / 86400.0
        except Exception:
            continue
        if delta_days > 0:
            row_deltas.append((r, delta_days))

    if not row_deltas:
        return {
            "snapshot_count": len(rows) + 1,
            "previous_views": int(rows[-1]["view_count"]),
            "elapsed_days": 0.0,
            "views_gain_7d": None,
            "views_gain_30d": None,
            "observed_views_per_week": None,
            "observed_views_per_month": None,
        }

    cand_7d = [(r, d) for r, d in row_deltas if 3.0 <= d <= 14.0]
    row_7d = min(cand_7d, key=lambda x: abs(x[1] - 7.0))[0] if cand_7d else None
    views_gain_7d = int(views) - int(row_7d["view_count"]) if row_7d is not None else None

    cand_30d = [(r, d) for r, d in row_deltas if 15.0 <= d <= 45.0]
    row_30d = min(cand_30d, key=lambda x: abs(x[1] - 30.0))[0] if cand_30d else None
    views_gain_30d = int(views) - int(row_30d["view_count"]) if row_30d is not None else None

    day_anchors = [(r, d) for r, d in row_deltas if d >= 1.0]
    if day_anchors:
        anchor_row, anchor_days = day_anchors[0]
        vpd = (int(views) - int(anchor_row["view_count"])) / anchor_days
        observed_views_per_week = round(vpd * 7.0, 1)
        observed_views_per_month = round(vpd * 30.0, 1)
        elapsed_days = round(anchor_days, 2)
        prev_views = int(anchor_row["view_count"])
    else:
        last_r, last_days = row_deltas[-1]
        observed_views_per_week = None
        observed_views_per_month = None
        elapsed_days = round(last_days, 2)
        prev_views = int(last_r["view_count"])

    return {
        "snapshot_count": len(rows) + 1,
        "previous_views": prev_views,
        "elapsed_days": elapsed_days,
        "views_gain_7d": views_gain_7d,
        "views_gain_30d": views_gain_30d,
        "observed_views_per_week": observed_views_per_week,
        "observed_views_per_month": observed_views_per_month,
    }


def record_arbitrage_run(
    conn: sqlite3.Connection,
    slug: str,
    source_query: str,
    source_market: str,
    winning_market: str,
    report_json_path: Path,
    report_md_path: Path,
) -> None:
    conn.execute(
        """
        INSERT INTO arbitrage_runs (
            slug, created_at, source_query, source_market, winning_market, report_json_path, report_md_path
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            created_at = excluded.created_at,
            source_query = excluded.source_query,
            source_market = excluded.source_market,
            winning_market = excluded.winning_market,
            report_json_path = excluded.report_json_path,
            report_md_path = excluded.report_md_path
        """,
        (
            slug,
            _utcnow_iso(),
            source_query,
            source_market,
            winning_market,
            str(report_json_path),
            str(report_md_path),
        ),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# Discovery & Metadata Probes (yt-dlp default, optional YouTube Data API v3)
# ---------------------------------------------------------------------------


def _parse_iso8601_duration(dur_str: str) -> int:
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", dur_str or "")
    if not m:
        return 0
    h = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    sec = int(m.group(3) or 0)
    return h * 3600 + mins * 60 + sec


def _extract_youtube_id(url_or_id: str) -> str:
    s = (url_or_id or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", s):
        return s
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", s)
    return m.group(1) if m else s


def fetch_google_trends_seeds(geo: str = "US", limit: int = 5) -> list[str]:
    url = f"https://trends.google.com/trending/rss?geo={geo.upper()}"
    try:
        resp = httpx.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0"},
            timeout=12.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        feed = feedparser.parse(resp.text)
    except Exception as exc:
        console.print(f"[yellow]Google Trends RSS ({geo}) fallback warning: {exc}[/yellow]")
        return []
    seeds: list[str] = []
    for entry in feed.entries[:limit]:
        title = (entry.get("title") or "").strip()
        if title:
            seeds.append(title)
    return seeds


def _search_via_youtube_api(
    query: str,
    limit: int,
    min_duration: int,
    max_duration: int,
    api_key: str,
    region_code: str = "",
    relevance_lang: str = "",
    upload_window: str = "month",
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "part": "snippet",
        "q": query,
        "type": "video",
        "maxResults": min(max(limit, 1), 25),
        "key": api_key,
    }
    if region_code:
        params["regionCode"] = region_code.upper()
    if relevance_lang:
        params["relevanceLanguage"] = relevance_lang.lower()
    w = (upload_window or "month").strip().lower()
    win_days = UPLOAD_WINDOWS.get(w, {}).get("days")
    if isinstance(win_days, int):
        params["publishedAfter"] = (
            (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=win_days))
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )

    resp = httpx.get("https://www.googleapis.com/youtube/v3/search", params=params, timeout=15.0)
    resp.raise_for_status()
    items = resp.json().get("items") or []
    vid_ids = [it.get("id", {}).get("videoId") for it in items if it.get("id", {}).get("videoId")]
    if not vid_ids:
        return []

    v_resp = httpx.get(
        "https://www.googleapis.com/youtube/v3/videos",
        params={"part": "snippet,contentDetails,statistics", "id": ",".join(vid_ids), "key": api_key},
        timeout=15.0,
    )
    v_resp.raise_for_status()
    now_dt = dt.datetime.now(dt.timezone.utc)
    out: list[dict[str, Any]] = []
    for v in v_resp.json().get("items") or []:
        vid = v.get("id", "")
        snip = v.get("snippet") or {}
        stats = v.get("statistics") or {}
        cdet = v.get("contentDetails") or {}
        dur = _parse_iso8601_duration(cdet.get("duration", ""))
        if dur and (dur < min_duration or dur > max_duration):
            continue
        pub_at = snip.get("publishedAt") or ""
        days_old = 30
        if pub_at:
            try:
                days_old = max(1, int((now_dt - _parse_iso(pub_at)).total_seconds() // 86400))
            except Exception:
                days_old = 30
        ch_id = snip.get("channelId") or ""
        out.append(
            {
                "id": vid,
                "url": f"https://www.youtube.com/watch?v={vid}",
                "title": snip.get("title") or "",
                "view_count": int(stats.get("viewCount") or 0),
                "duration_sec": dur,
                "channel": snip.get("channelTitle") or "",
                "channel_id": ch_id,
                "channel_url": f"https://www.youtube.com/channel/{ch_id}" if ch_id else "",
                "days_old": days_old,
                "description_snippet": (snip.get("description") or "")[:400],
            }
        )
    return out


def search_youtube_candidates(
    query: str,
    limit: int = 12,
    min_duration: int = 60,
    max_duration: int = 5400,
    youtube_api_key: str = "",
    region_code: str = "",
    relevance_lang: str = "",
    upload_window: str = "month",
) -> list[dict[str, Any]]:
    clean_q = re.sub(r"[#]+", " ", query or "").strip()
    if not clean_q:
        return []

    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "all"

    api_key = (youtube_api_key or os.environ.get("YOUTUBE_API_KEY", "")).strip()
    if api_key:
        try:
            api_hits = _search_via_youtube_api(
                clean_q, limit, min_duration, max_duration, api_key, region_code, relevance_lang, upload_window=w
            )
            if api_hits:
                return api_hits
        except Exception as exc:
            console.print(f"[yellow]YouTube Data API fallback to yt-dlp ({exc})[/yellow]")

    search_spec, fetch_count = build_ytdlp_search_spec(clean_q, limit, w)
    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "noplaylist": True,
        "playlistend": fetch_count,
    }
    if relevance_lang.strip():
        ydl_opts["http_headers"] = {"Accept-Language": f"{relevance_lang.strip().lower()},en;q=0.4"}
    now_ts = dt.datetime.now(dt.timezone.utc).timestamp()
    default_age = int(UPLOAD_WINDOWS[w]["default_age_days"])
    candidates: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(search_spec, download=False)
            for e in (info or {}).get("entries") or []:
                if not e or not e.get("id"):
                    continue
                if w != "all" and e.get("view_count") is None:
                    continue
                dur = int(e.get("duration") or 0)
                if dur and (dur < min_duration or dur > max_duration):
                    continue
                ts = e.get("release_timestamp") or e.get("timestamp")
                if ts:
                    days_old = max(1, int((now_ts - float(ts)) // 86400))
                else:
                    days_old = default_age
                ch_url = e.get("channel_url") or e.get("uploader_url") or ""
                if not ch_url and e.get("channel_id"):
                    ch_url = f"https://www.youtube.com/channel/{e['channel_id']}"
                candidates.append(
                    {
                        "id": e["id"],
                        "url": f"https://www.youtube.com/watch?v={e['id']}",
                        "title": e.get("title") or "",
                        "view_count": int(e.get("view_count") or 0),
                        "duration_sec": dur,
                        "channel": e.get("channel") or e.get("uploader") or "",
                        "channel_id": e.get("channel_id") or "",
                        "channel_url": ch_url,
                        "days_old": days_old,
                        "description_snippet": (e.get("description") or "")[:400],
                    }
                )
    except Exception as exc:
        console.print(f"[yellow]yt-dlp search warning ({clean_q}): {exc}[/yellow]")
    return candidates[:limit]


def fetch_channel_baseline(
    conn: sqlite3.Connection,
    channel_url: str,
    max_recent: int = 15,
    refresh: bool = False,
) -> dict[str, Any]:
    raw_url = (channel_url or "").strip().rstrip("/")
    if not raw_url:
        return {"channel_title": "", "subs": 0, "median_views": 0, "sample_size": 0, "entries": []}

    cache_key = raw_url.lower()
    if not refresh:
        row = conn.execute(
            "SELECT * FROM channel_baselines WHERE channel_key = ?",
            (cache_key,),
        ).fetchone()
        if row:
            try:
                age_hours = (dt.datetime.now(dt.timezone.utc) - _parse_iso(row["updated_at"])).total_seconds() / 3600.0
                # A row with real median views but subs=0 means yt-dlp dropped the follower
                # count on that fetch (intermittent YouTube layout) -> treat as stale and refetch.
                subs_missing = int(row["subs"] or 0) <= 0 and int(row["median_views"] or 0) > 0
                if age_hours < CHANNEL_CACHE_TTL_HOURS and not subs_missing:
                    return {
                        "channel_title": row["channel_title"] or "",
                        "subs": int(row["subs"] or 0),
                        "median_views": int(row["median_views"] or 0),
                        "sample_size": int(row["sample_size"] or 0),
                        "entries": json.loads(row["recent_json"] or "[]"),
                        "from_cache": True,
                    }
            except Exception:
                pass

    target_url = raw_url if raw_url.endswith(("/videos", "/shorts", "/streams")) else f"{raw_url}/videos"
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "playlistend": max_recent,
    }
    subs = 0
    channel_title = ""
    entries_clean: list[dict[str, Any]] = []
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(target_url, download=False) or {}
            subs = int(info.get("channel_follower_count") or 0)
            channel_title = info.get("title") or info.get("channel") or ""
            for e in info.get("entries") or []:
                if not e or not e.get("id"):
                    continue
                entries_clean.append(
                    {
                        "id": e["id"],
                        "title": e.get("title") or "",
                        "view_count": int(e.get("view_count") or 0),
                        "duration_sec": int(e.get("duration") or 0),
                    }
                )
    except Exception as exc:
        console.print(f"[yellow]Channel baseline warning ({raw_url}): {exc}[/yellow]")

    if subs <= 0 and entries_clean:
        # The channel tab sometimes omits channel_follower_count; the watch page of one of
        # its videos carries it reliably. Without this, subs=0 silently bypasses --max-subs.
        subs = int(inspect_video_deep(entries_clean[0]["id"]).get("channel_follower_count") or 0)

    views_list = [x["view_count"] for x in entries_clean if x["view_count"] > 0]
    median_views = int(statistics.median(views_list)) if views_list else 0

    conn.execute(
        """
        INSERT INTO channel_baselines (
            channel_key, updated_at, channel_title, subs, median_views, sample_size, recent_json
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(channel_key) DO UPDATE SET
            updated_at = excluded.updated_at,
            channel_title = excluded.channel_title,
            subs = excluded.subs,
            median_views = excluded.median_views,
            sample_size = excluded.sample_size,
            recent_json = excluded.recent_json
        """,
        (
            cache_key,
            _utcnow_iso(),
            channel_title,
            subs,
            median_views,
            len(views_list),
            json.dumps(entries_clean, ensure_ascii=False),
        ),
    )
    conn.commit()
    return {
        "channel_title": channel_title,
        "subs": subs,
        "median_views": median_views,
        "sample_size": len(views_list),
        "entries": entries_clean,
        "from_cache": False,
    }


def inspect_video_deep(video_id_or_url: str) -> dict[str, Any]:
    vid = _extract_youtube_id(video_id_or_url)
    url = f"https://www.youtube.com/watch?v={vid}" if not video_id_or_url.startswith("http") else video_id_or_url
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            v = ydl.extract_info(url, download=False) or {}
    except Exception as exc:
        console.print(f"[yellow]Deep inspect warning ({vid}): {exc}[/yellow]")
        return {"id": vid, "url": url, "error": str(exc)}

    audio_langs = sorted(
        {
            (f.get("language") or "").split("-")[0].lower()
            for f in (v.get("formats") or [])
            if f.get("acodec") not in (None, "none") and f.get("language")
        }
    )
    sub_langs = sorted({k.split("-")[0].lower() for k in (v.get("subtitles") or {}).keys()})
    auto_cap_langs = sorted({k.split("-")[0].lower() for k in (v.get("automatic_captions") or {}).keys()})

    upload_date = v.get("upload_date") or ""
    days_old = 30
    if len(upload_date) == 8 and upload_date.isdigit():
        try:
            up_dt = dt.datetime(
                int(upload_date[:4]), int(upload_date[4:6]), int(upload_date[6:8]), tzinfo=dt.timezone.utc
            )
            days_old = max(1, int((dt.datetime.now(dt.timezone.utc) - up_dt).total_seconds() // 86400))
        except ValueError:
            days_old = 30

    return {
        "id": v.get("id") or vid,
        "url": v.get("webpage_url") or url,
        "title": v.get("title") or "",
        "channel": v.get("channel") or v.get("uploader") or "",
        "channel_id": v.get("channel_id") or "",
        "channel_url": v.get("channel_url") or v.get("uploader_url") or "",
        "channel_follower_count": int(v.get("channel_follower_count") or 0),
        "view_count": int(v.get("view_count") or 0),
        "like_count": int(v.get("like_count") or 0),
        "comment_count": int(v.get("comment_count") or 0),
        "duration_sec": int(v.get("duration") or 0),
        "upload_date": upload_date,
        "days_old": days_old,
        "audio_languages": audio_langs,
        "has_multi_lang_audio": len(audio_langs) > 1,
        "subtitle_languages": sub_langs,
        "auto_caption_languages": auto_cap_langs,
        "license": v.get("license") or "Standard YouTube License",
        "categories": v.get("categories") or [],
        "tags": (v.get("tags") or [])[:20],
        "description": (v.get("description") or "")[:1500],
    }


# ---------------------------------------------------------------------------
# Pure Scoring & Classification Functions
# ---------------------------------------------------------------------------


def compute_outlier_metrics(
    view_count: int,
    median_channel_views: int,
    subs: int,
    days_old: int,
    max_subs_target: int = 150_000,
) -> dict[str, Any]:
    views = max(0, int(view_count))
    has_baseline = median_channel_views > 0 or subs > 0
    if not has_baseline:
        views_per_day = round(views / max(days_old, 1), 1)
        velocity_pts = min(25.0, math.log10(max(views_per_day, 1.0) + 1.0) * 5.0)
        return {
            "outlier_multiplier": 0.0,
            "views_to_subs_ratio": 0.0,
            "views_per_day": views_per_day,
            "views_per_week": round(views_per_day * 7.0, 1),
            "views_per_month": round(views_per_day * 30.0, 1),
            "is_small_channel_breakout": False,
            "baseline_available": False,
            "breakout_score": round(velocity_pts, 1),
        }

    median_base = max(100, int(median_channel_views)) if median_channel_views > 0 else max(100, int(subs * 0.25))
    outlier_multiplier = round(views / median_base, 2)
    views_to_subs_ratio = round(views / max(subs, 100), 2) if subs > 0 else 0.0
    views_per_day = round(views / max(days_old, 1), 1)

    is_small_channel_breakout = bool(0 < subs <= max_subs_target and outlier_multiplier >= 3.0)

    # Components (0..100)
    mult_pts = min(40.0, math.log2(max(outlier_multiplier, 1.0) + 1.0) * 11.5)
    ratio_pts = min(25.0, math.log10(max(views_to_subs_ratio, 0.1) + 1.0) * 14.0) if subs > 0 else 10.0
    velocity_pts = min(20.0, math.log10(max(views_per_day, 1.0) + 1.0) * 4.5)
    small_bonus = 15.0 if is_small_channel_breakout else (8.0 if (0 < subs <= max_subs_target) else 0.0)

    breakout_score = round(min(100.0, mult_pts + ratio_pts + velocity_pts + small_bonus), 1)
    return {
        "outlier_multiplier": outlier_multiplier,
        "views_to_subs_ratio": views_to_subs_ratio,
        "views_per_day": views_per_day,
        "views_per_week": round(views_per_day * 7.0, 1),
        "views_per_month": round(views_per_day * 30.0, 1),
        "is_small_channel_breakout": is_small_channel_breakout,
        "baseline_available": True,
        "breakout_score": breakout_score,
    }


def classify_visual_reproducibility(
    title: str,
    description: str = "",
    categories: list[str] | None = None,
    duration_sec: int = 0,
) -> dict[str, Any]:
    blob = f"{title} {description} {' '.join(categories or [])}".lower()

    map_kw = (
        "map", "border", "empire", "geography", "terrain", "geopolitics", "satellite",
        "battle", "frontline", "invasion", "countryball", "bản đồ", "địa lý", "chiến thuật",
        "đế chế", "lãnh thổ", "地図", "領土", "mapa", "imperio", "지도", "peta",
    )
    infographic_kw = (
        "explained", "ranking", "tier list", "finance", "economy", "what if",
        "science", "timeline", "chart", "animation", "2d", "3d", "how ", "why ",
        "comparison", "vs ", "top 10", "top 5", "health", "sleep", "longevity", "nutrition",
        "brain", "medical", "salary", "money", "investing", "career",
        "xếp hạng", "giải thích", "tài chính", "khoa học", "sức khỏe", "so sánh",
        "解説", "ランキング", "比較", "健康", "睡眠", "お金", "投資", "科学",
        "랭킹", "비교", "건강", "재테크", "과학",
        "peringkat", "kesehatan", "keuangan", "sains", "explicado", "finanzas", "salud",
    )
    illustrated_kw = (
        "psychology", "stoicism", "philosophy", "self improvement", "habit", "mindset",
        "true crime", "cold case", "murder", "forensic", "unsolved", "mystery",
        "mythology", "folklore", "legend", "biography", "dark side", "creepypasta",
        "scary", "ghost", "paranormal", "urban legend", "horror", "survival story",
        "tâm lý", "triết lý", "phát triển bản thân", "vụ án", "pháp y", "bí ẩn", "kinh dị", "truyền thuyết",
        "心理学", "自己啓発", "習慣", "未解決事件", "怖い話", "都市伝説", "怪談", "神話", "伝記",
        "심리학", "미스터리", "괴담", "공포", "사건", "철학",
        "psikologi", "misteri", "horor", "kisah nyata", "kasus",
        "psicologia", "misterio", "terror", "crimen", "filosofia", "mitologia",
    )
    audio_kw = (
        "audiobook", "reddit stories", "storytime", "horror story", "sleep story",
        "bedtime story", "rain story", "ambient", "podcast", "calm story", "guided",
        "truyện audio", "kể chuyện", "ngôn tình", "hoa khôi", "trà xanh", "đọc truyện", "truyện ma",
        "audio story", "full story", "朗読", "睡眠用", "聞き流し", "作業用", "오디오북", "수면",
        "cerita tidur", "dongeng", "audiolibro", "relatos",
    )
    vlog_kw = (
        "vlog", "prank", "mukbang", "daily life", "my morning", "q&a", "reaction",
        "podcast clip", "concert", "full match", "highlights", "gameplay", "livestream",
    )

    if any(k in blob for k in vlog_kw):
        return {
            "production_mode": "personality_or_live_vlog",
            "recommended_archetype": "manual_talent",
            "reproducibility_score": 28.0,
            "pipeline_engine": "Manual / Original Talent Required (low faceless clonability)",
            "requires_vn_map_sovereignty_gate": False,
            "summary": "Format phụ thuộc nhân vật quay trực tiếp, bản quyền thể thao/sự kiện hoặc reaction — khó nhân bản tự động.",
        }

    if any(k in blob for k in map_kw):
        return {
            "production_mode": "code_map_3d",
            "recommended_archetype": "map_motion_doc",
            "reproducibility_score": 92.0,
            "pipeline_engine": "src/map_animator.py + src/doc_renderer.py + src/thumbnail_builder.py",
            "requires_vn_map_sovereignty_gate": True,
            "summary": "Format bản đồ / địa lý / lịch sử quân sự — tái tạo sạch 100% bằng engine bản đồ vector nội bộ.",
        }

    if duration_sec >= 1500 or any(k in blob for k in audio_kw):
        return {
            "production_mode": "audio_storytelling",
            "recommended_archetype": "audio_first_ambient",
            "reproducibility_score": 93.0,
            "pipeline_engine": "TTS theo cấu hình kênh (VieNeu-TTS cho VI / Edge TTS bản địa cho JA-PL-ID) + ambient visuals + src/video_builder.py",
            "requires_vn_map_sovereignty_gate": False,
            "summary": "Format truyện audio / kể chuyện dài hơi / nghe ngủ — thắng bằng kịch bản và giọng đọc, nền hình dịu nhẹ.",
        }

    if any(k in blob for k in illustrated_kw):
        return {
            "production_mode": "illustrated_storytelling",
            "recommended_archetype": "illustrated_storytelling",
            "reproducibility_score": 90.0,
            "pipeline_engine": "Consistent AI/Vector illustrations (Ken Burns/Parallax) + sound design + src/video_builder.py",
            "requires_vn_map_sovereignty_gate": False,
            "summary": "Format kể chuyện minh họa (tâm lý, kinh dị, true crime, triết lý, tiểu sử) — dùng chuỗi minh họa đồng nhất có chuyển động máy quay.",
        }

    if any(k in blob for k in infographic_kw):
        return {
            "production_mode": "code_2d_infographic",
            "recommended_archetype": "explainer_motion_2d",
            "reproducibility_score": 89.0,
            "pipeline_engine": "remotion/ + src/doc_renderer.py + src/editorial_graphics.py + src/web_graphics.py",
            "requires_vn_map_sovereignty_gate": False,
            "summary": "Format giải thích / xếp hạng / sức khỏe / tài chính / khoa học — dựng chủ đạo bằng motion graphics 2D & biểu đồ trực quan.",
        }

    return {
        "production_mode": "multi_source_broll",
        "recommended_archetype": "documentary_broll",
        "reproducibility_score": 82.0,
        "pipeline_engine": "src/shot_asset_hunter.py + src/compliance_guard.py + src/video_builder.py",
        "requires_vn_map_sovereignty_gate": False,
        "summary": "Format B-roll đa nguồn (thiên nhiên, công nghệ, văn hóa, ẩm thực, thể thao, tài liệu) — săn footage sạch cô lập từng tập.",
    }


def evaluate_reup_vs_clone_policy(
    video_meta: dict[str, Any],
    visual_info: dict[str, Any],
) -> dict[str, Any]:
    title = (video_meta.get("title") or "").lower()
    desc = (video_meta.get("description") or "").lower()
    channel = (video_meta.get("channel") or "").lower()
    categories = [c.lower() for c in (video_meta.get("categories") or [])]
    license_str = str(video_meta.get("license") or "Standard YouTube License")
    audio_langs = [a.lower() for a in (video_meta.get("audio_languages") or [])]

    blob = f"{title} {desc} {channel}"
    strike_hits = [ent for ent in HIGH_STRIKE_ENTITIES if ent in blob]
    blocked_cat_hits = [cat for cat in categories if cat in BLOCKED_CATEGORIES]

    risk_reasons = [
        "YouTube YPP 'Reused Content': Lấy video bên thứ 3 rồi dịch AI/lồng tiếng đè hoặc crop/lật hình vẫn bị từ chối bật kiếm tiền.",
        "YouTube YPP 'Inauthentic Content': Nhân bản rập khuôn không có giá trị bình luận & bối cảnh bản địa mới dễ bị quét hàng loạt.",
        "Content ID & Copyright Match Tool: Chủ kênh gốc có thể quét trùng khớp hình ảnh xuyên ngôn ngữ.",
    ]
    if len(audio_langs) > 1:
        risk_reasons.append(
            f"Kênh gốc đã gắn sẵn đa track âm thanh ({', '.join(audio_langs)}) — reup dịch lại sẽ đụng trực tiếp bản chính chủ."
        )
    if strike_hits:
        risk_reasons.append(f"Chứa thực thể rủi ro bản quyền cao: {', '.join(strike_hits)}.")
    if blocked_cat_hits:
        risk_reasons.append(f"Danh mục rủi ro bản quyền cao: {', '.join(blocked_cat_hits)}.")

    is_cc = "creative commons" in license_str.lower()
    cc_warning = (
        "Giấy phép Creative Commons chỉ miễn trừ một phần bản quyền nếu ghi nguồn đúng, "
        "NHƯNG vẫn trượt YPP 'Reused Content' nếu không biên tập lại sâu và bổ sung lời bình/giá trị mới."
        if is_cc
        else ""
    )

    base_score = float(visual_info.get("reproducibility_score") or 75.0)
    penalty = 0.0
    if strike_hits:
        penalty += 30.0
    if blocked_cat_hits:
        penalty += 25.0
    if len(audio_langs) > 1:
        penalty += 5.0  # slightly tighter competition, though format itself can still be transcreated

    format_clonability_score = round(max(5.0, min(100.0, base_score - penalty)), 1)

    return {
        "raw_reup_allowed": False,
        "raw_reup_verdict": "BLOCKED_FOR_YPP",
        "raw_reup_risk_reasons": risk_reasons,
        "creative_commons_detected": is_cc,
        "raw_reup_ypp_warning": cc_warning,
        "high_strike_hits": strike_hits,
        "blocked_category_hits": blocked_cat_hits,
        "format_clonability_score": format_clonability_score,
        "recommended_strategy": "TRANSCREATE_AND_REBUILD_ASSETS",
    }


def translate_query_auto(query: str, source_lang: str, target_lang: str) -> str:
    src = (source_lang or "en").strip().lower().split("-")[0]
    tgt = (target_lang or "vi").strip().lower().split("-")[0]
    if not query or src == tgt:
        return query
    try:
        resp = httpx.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": src, "tl": tgt, "dt": "t", "q": query},
            timeout=5.0,
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list) and data and isinstance(data[0], list):
            translated = "".join(seg[0] for seg in data[0] if isinstance(seg, list) and seg and seg[0])
            if translated.strip():
                return translated.strip()
    except Exception:
        pass
    return query


GENRE_INFERENCE_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("geopolitics_map", ("geopolitic", "map", "border", "strait", "canal", "bản đồ", "địa lý", "địa chính trị", "地図", "地政学", "peta", "mapa", "geopolityka")),
    ("economy_business", ("econom", "business", "company", "collapse", "bankrupt", "chaebol", "kinh tế", "doanh nghiệp", "thương trường", "経済", "崩壊", "企業", "ekonomi", "gospodarka", "왜 망했을까")),
    ("personal_finance", ("finance", "invest", "money", "wealth", "salary", "tài chính", "đầu tư", "kiếm tiền", "thu nhập", "投資", "資産", "keuangan", "umkm", "finanse")),
    ("psychology", ("psycholog", "stoic", "habit", "mindset", "behavior", "tâm lý", "triết lý", "thói quen", "心理学", "脳科学", "psikologi", "심리")),
    ("health_medical", ("health", "medical", "sleep", "aging", "longevity", "diet", "body", "sức khỏe", "y học", "giấc ngủ", "lão hóa", "睡眠", "健康", "老化", "kesehatan")),
    ("science_space", ("space", "universe", "physics", "what if", "planet", "black hole", "khoa học", "vũ trụ", "giả định", "宇宙", "科学", "sains", "antariksa")),
    ("true_crime", ("true crime", "murder", "forensic", "unsolved case", "vụ án", "pháp y", "điều tra", "未解決事件", "kasus", "미제사건")),
    ("stories_horror", ("horror", "ghost", "creepy", "sleep story", "bedtime", "mistis", "kinh dị", "truyện ma", "nghe ngủ", "truyện audio", "怪談", "horor")),
    ("history_mystery", ("history", "empire", "ancient", "civilization", "mystery", "disappear", "lịch sử", "đế chế", "bí ẩn", "歴史", "謎", "sejarah", "misteri", "historia")),
    ("nature_survival", ("nature", "animal", "wildlife", "deep sea", "ocean", "survival", "thiên nhiên", "động vật", "đại dương", "sinh tồn", "深海", "動物", "サバイバル", "laut dalam")),
    ("tech_ai", ("ai ", "artificial intelligence", "engineering", "megastructure", "chip", "robot", "công nghệ", "kỹ thuật", "巨大建造物", "構造", "teknologi")),
    ("culture_food", ("culture", "food", "cuisine", "street food", "travel", "văn hóa", "ẩm thực", "du lịch", "文化", "料理", "kuliner")),
    ("biography_sports", ("biography", "athlete", "football", "soccer", "legend", "chân dung", "thể thao", "huyền thoại", "伝記", "スポーツ", "biografi")),
    ("ranking_infographic", ("ranking", "tier list", "comparison", "size comparison", "top 10", "xếp hạng", "so sánh", "ランキング", "比較")),
]


def infer_content_genre(text: str, explicit_genre: str = "") -> str:
    g = (explicit_genre or "").strip().lower()
    if g and g in GENRE_TAXONOMY:
        return g
    low = f" {(text or '').strip().lower()} "
    if not low.strip():
        return ""
    for genre_key, keywords in GENRE_INFERENCE_PATTERNS:
        if any(kw in low for kw in keywords):
            return genre_key
    return ""


def score_audience_psychology_fit(
    target_lang: str,
    genre: str = "",
    text: str = "",
    target_max_views: int = 0,
    high_view_competitors: int = 0,
) -> dict[str, Any]:
    lang_code = (target_lang or "vi").strip().lower().split("-")[0]
    profile = get_market_profile(lang_code)
    psych = profile.get("audience_psychology") or {}
    preferred = list(psych.get("preferred_genres") or [])
    moderate = list(psych.get("moderate_genres") or [])
    low_aff = list(psych.get("low_affinity_genres") or [])
    drivers = list(psych.get("psychological_drivers") or [])
    viewing_ctx = str(psych.get("viewing_context") or "")
    avoid_patterns = list(psych.get("avoid_patterns") or [])

    resolved_genre = infer_content_genre(text=text, explicit_genre=genre)
    if resolved_genre in preferred:
        rank_idx = preferred.index(resolved_genre)
        # Top-3 preferred genres get 92..100, others in preferred get 82..90
        fit_score = max(82.0, round(98.0 - rank_idx * 2.5, 1))
        fit_pts = round(13.0 + max(0.0, 2.0 - rank_idx * 0.4), 1)
        fit_tier = "HIGH_FIT"
        fit_note = f"Khớp mạnh tâm lý khán giả {lang_code.upper()} (top gu ưa thích: `{resolved_genre}`)."
    elif resolved_genre in moderate:
        fit_score = 64.0
        fit_pts = 9.0
        fit_tier = "MODERATE_FIT"
        fit_note = f"Phù hợp mức trung bình tại {lang_code.upper()} (`{resolved_genre}`); cần bản địa hóa góc hook theo gu sở tại."
    elif resolved_genre in low_aff:
        fit_score = 32.0
        fit_pts = 3.5
        fit_tier = "LOW_FIT"
        fit_note = f"Khán giả {lang_code.upper()} ít chuộng thể loại `{resolved_genre}` dạng faceless — cẩn trọng bẫy khoảng trống ảo."
    else:
        fit_score = 55.0
        fit_pts = 7.5
        fit_tier = "UNKNOWN"
        fit_note = f"Chưa rõ thể loại cụ thể cho {lang_code.upper()}; cần đối chiếu thêm hành vi xem thực tế."

    # False Vacuum Trap detection:
    # 0 strong competitors + almost zero local views + low/unknown cultural fit
    false_vacuum_risk = bool(
        high_view_competitors == 0
        and target_max_views < 5_000
        and fit_tier in ("LOW_FIT", "UNKNOWN")
    )
    if false_vacuum_risk:
        fit_note += " [CẢNH BÁO: Khoảng trống ảo — chưa thấy cầu nội địa và lệch tâm lý người xem mục tiêu]"

    return {
        "target_market": lang_code,
        "resolved_genre": resolved_genre or "unclassified",
        "genre_label": GENRE_TAXONOMY.get(resolved_genre, "Chưa phân loại"),
        "audience_fit_score": fit_score,
        "audience_fit_pts": fit_pts,
        "audience_fit_tier": fit_tier,
        "false_vacuum_risk": false_vacuum_risk,
        "preferred_genres": preferred,
        "low_affinity_genres": low_aff,
        "psychological_drivers": drivers,
        "viewing_context": viewing_ctx,
        "avoid_patterns": avoid_patterns,
        "fit_note": fit_note,
    }


def score_target_market_gap(
    source_peak_views: int,
    source_median_views: int,
    target_lang: str,
    target_query: str,
    target_candidates: list[dict[str, Any]],
    source_audio_langs: list[str],
    genre: str = "",
    source_text: str = "",
) -> dict[str, Any]:
    lang_code = (target_lang or "vi").strip().lower().split("-")[0]
    profile = get_market_profile(lang_code)
    source_langs_norm = {x.strip().lower().split("-")[0] for x in (source_audio_langs or []) if x}
    already_dubbed = lang_code in source_langs_norm

    target_views = [int(c.get("view_count") or 0) for c in target_candidates]
    target_max_views = max(target_views) if target_views else 0
    target_median_views = int(statistics.median(target_views)) if target_views else 0

    comp_threshold = max(50_000, int(max(source_median_views, 10_000) * 0.25))
    strong_channels = {
        (c.get("channel_id") or c.get("channel") or c.get("id"))
        for c in target_candidates
        if int(c.get("view_count") or 0) >= comp_threshold
    }
    high_view_competitors = len(strong_channels)

    # Target audience psychology fit (0..15) + False Vacuum detection
    psych_fit = score_audience_psychology_fit(
        target_lang=lang_code,
        genre=genre,
        text=f"{source_text} {target_query}".strip(),
        target_max_views=target_max_views,
        high_view_competitors=high_view_competitors,
    )
    audience_fit_pts = float(psych_fit["audience_fit_pts"])
    false_vacuum_risk = bool(psych_fit["false_vacuum_risk"])

    # 1. Demand proof from source market (0..30)
    demand_proof_pts = min(30.0, math.log10(max(source_peak_views, 100) + 1) * 4.6)

    # 2. Supply vacuum (0..32) — highest when strong competitors <= 2 AND local demand/fit is credible
    if high_view_competitors == 0:
        supply_vacuum_pts = 30.0 if not false_vacuum_risk else 14.0
    elif high_view_competitors == 1:
        supply_vacuum_pts = 28.0
    elif high_view_competitors == 2:
        supply_vacuum_pts = 23.0
    elif high_view_competitors <= 4:
        supply_vacuum_pts = 15.0
    else:
        supply_vacuum_pts = 7.0

    # Local signal bonus: target market already shows modest interest without saturation (proves appetite!)
    if 5_000 <= target_max_views < comp_threshold:
        supply_vacuum_pts = min(32.0, supply_vacuum_pts + 2.0)

    # 3. RPM / Monetization tier weight (0..15)
    rpm_pts = float(profile["rpm_weight"])

    # 4. Entry barrier bonus (0..8)
    entry_barrier_bonus = 8.0 if not already_dubbed else 0.0

    raw_score = demand_proof_pts + supply_vacuum_pts + audience_fit_pts + rpm_pts + entry_barrier_bonus
    if already_dubbed:
        raw_score -= 25.0
    if false_vacuum_risk:
        raw_score -= 10.0

    arbitrage_score = round(max(0.0, min(100.0, raw_score)), 1)
    if false_vacuum_risk and arbitrage_score < 60.0:
        verdict = "FALSE_VACUUM_LOW_FIT"
    elif arbitrage_score >= 72.0:
        verdict = "PRIME_GAP"
    elif arbitrage_score >= 52.0:
        verdict = "VIABLE_NICHE"
    else:
        verdict = "COMPETITIVE_OR_DUBBED"

    return {
        "target_market": lang_code,
        "market_label": profile["label"],
        "rpm_tier": profile["rpm_tier"],
        "target_query": target_query,
        "already_dubbed_by_source": already_dubbed,
        "target_sample_count": len(target_candidates),
        "target_max_views": target_max_views,
        "target_median_views": target_median_views,
        "high_view_competitors": high_view_competitors,
        "resolved_genre": psych_fit["resolved_genre"],
        "audience_fit_score": psych_fit["audience_fit_score"],
        "audience_fit_pts": round(audience_fit_pts, 1),
        "audience_fit_tier": psych_fit["audience_fit_tier"],
        "false_vacuum_risk": false_vacuum_risk,
        "audience_fit_note": psych_fit["fit_note"],
        "psychological_drivers": psych_fit["psychological_drivers"],
        "viewing_context": psych_fit["viewing_context"],
        "demand_proof_pts": round(demand_proof_pts, 1),
        "supply_vacuum_pts": round(supply_vacuum_pts, 1),
        "rpm_pts": round(rpm_pts, 1),
        "entry_barrier_bonus": round(entry_barrier_bonus, 1),
        "arbitrage_score": arbitrage_score,
        "verdict": verdict,
        "top_target_examples": [
            {
                "title": c.get("title"),
                "channel": c.get("channel"),
                "views": c.get("view_count"),
                "url": c.get("url"),
            }
            for c in sorted(target_candidates, key=lambda x: int(x.get("view_count") or 0), reverse=True)[:3]
        ],
    }


# ---------------------------------------------------------------------------
# Discovery & Audit Orchestrators
# ---------------------------------------------------------------------------


def run_discover(
    conn: sqlite3.Connection,
    query: str = "",
    from_trends: bool = False,
    geo: str = "US",
    channel_url: str = "",
    max_subs: int = 200_000,
    min_outlier: float = 2.0,
    min_duration: int = 60,
    max_duration: int = 5400,
    limit: int = 10,
    max_channel_probes: int = 8,
    youtube_api_key: str = "",
    refresh_cache: bool = False,
    upload_window: str = "month",
) -> dict[str, Any]:
    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "all"
    effective_query = query.strip()
    trend_seeds: list[str] = []
    if from_trends:
        trend_seeds = fetch_google_trends_seeds(geo=geo, limit=5)
        if not effective_query and trend_seeds:
            effective_query = trend_seeds[0]

    raw_candidates: list[dict[str, Any]] = []
    if channel_url.strip():
        baseline = fetch_channel_baseline(conn, channel_url, max_recent=limit, refresh=refresh_cache)
        for e in baseline["entries"]:
            dur = int(e.get("duration_sec") or 0)
            if dur and (dur < min_duration or dur > max_duration):
                continue
            raw_candidates.append(
                {
                    "id": e["id"],
                    "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "title": e["title"],
                    "view_count": e["view_count"],
                    "duration_sec": dur,
                    "channel": baseline["channel_title"],
                    "channel_id": "",
                    "channel_url": channel_url.strip(),
                    "days_old": int(UPLOAD_WINDOWS[w]["default_age_days"]),
                    "description_snippet": "",
                }
            )
    else:
        raw_candidates = search_youtube_candidates(
            effective_query,
            limit=limit,
            min_duration=min_duration,
            max_duration=max_duration,
            youtube_api_key=youtube_api_key,
            region_code=geo if from_trends else "",
            upload_window=w,
        )

    # Probe channels with highest view_count first so max_channel_probes isn't spent on <50-view noise
    raw_candidates.sort(key=lambda x: int(x.get("view_count") or 0), reverse=True)

    channel_cache: dict[str, dict[str, Any]] = {}
    probed_channels = 0
    outliers: list[dict[str, Any]] = []

    for c in raw_candidates:
        ch_url = (c.get("channel_url") or "").strip()
        if not ch_url and probed_channels < max_channel_probes and int(c.get("view_count") or 0) >= 5_000:
            deep = inspect_video_deep(c["id"])
            ch_url = (deep.get("channel_url") or "").strip()
            if ch_url:
                c["channel_url"] = ch_url
            if deep.get("channel"):
                c["channel"] = deep["channel"]
            if deep.get("channel_id"):
                c["channel_id"] = deep["channel_id"]
            if deep.get("days_old"):
                c["days_old"] = int(deep["days_old"])

        if ch_url:
            if ch_url not in channel_cache and probed_channels < max_channel_probes:
                channel_cache[ch_url] = fetch_channel_baseline(conn, ch_url, max_recent=15, refresh=refresh_cache)
                probed_channels += 1
            base = channel_cache.get(ch_url, {"subs": 0, "median_views": 0, "sample_size": 0})
        else:
            base = {"subs": 0, "median_views": 0, "sample_size": 0}

        subs = int(base.get("subs") or 0)
        if subs > max_subs > 0:
            continue

        median_views = int(base.get("median_views") or 0)
        metrics = compute_outlier_metrics(
            view_count=int(c.get("view_count") or 0),
            median_channel_views=median_views,
            subs=subs,
            days_old=int(c.get("days_old") or UPLOAD_WINDOWS[w]["default_age_days"]),
            max_subs_target=max_subs,
        )
        vel = record_and_compute_period_velocity(
            conn,
            video_id=c["id"],
            views=int(c.get("view_count") or 0),
            channel_id=c.get("channel_id") or "",
            query=effective_query or channel_url,
        )
        if not metrics.get("baseline_available", True):
            continue
        if metrics["outlier_multiplier"] < min_outlier and len(raw_candidates) > 3:
            if median_views > 0:
                continue

        outliers.append(
            {
                **c,
                "subs": subs,
                "subs_known": subs > 0,
                "channel_median_views": median_views,
                "channel_sample_size": int(base.get("sample_size") or 0),
                **metrics,
                **vel,
            }
        )

    outliers.sort(key=lambda x: (x["breakout_score"], x["outlier_multiplier"]), reverse=True)
    return {
        "generated_at": _utcnow_iso(),
        "query": effective_query,
        "channel_url": channel_url,
        "upload_window": w,
        "upload_window_label": UPLOAD_WINDOWS[w]["label"],
        "trend_seeds": trend_seeds,
        "max_subs_filter": max_subs,
        "min_outlier_filter": min_outlier,
        "total_probed": len(raw_candidates),
        "outliers": outliers,
    }


def _parse_market_queries(items: list[str] | None) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            continue
        k, v = item.split("=", 1)
        lang = k.strip().lower().split("-")[0]
        val = v.strip()
        if lang and val:
            parsed[lang] = val
    return parsed


def run_audit(
    conn: sqlite3.Connection,
    query: str = "",
    url: str = "",
    source_market: str = "en",
    target_markets: list[str] | None = None,
    market_queries: dict[str, str] | None = None,
    limit_per_market: int = 8,
    max_subs: int = 250_000,
    youtube_api_key: str = "",
    refresh_cache: bool = False,
    upload_window: str = "month",
) -> dict[str, Any]:
    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "month"
    targets = [m.strip().lower().split("-")[0] for m in (target_markets or ["vi", "ja", "es"]) if m.strip()]
    mq_map = dict(market_queries or {})

    ref_video: dict[str, Any] = {}
    source_outliers: list[dict[str, Any]] = []

    if url.strip():
        deep = inspect_video_deep(url.strip())
        ch_url = deep.get("channel_url") or ""
        base = (
            fetch_channel_baseline(conn, ch_url, max_recent=15, refresh=refresh_cache)
            if ch_url
            else {"subs": deep.get("channel_follower_count", 0), "median_views": 0}
        )
        subs = int(deep.get("channel_follower_count") or base.get("subs") or 0)
        median_views = int(base.get("median_views") or 0)
        metrics = compute_outlier_metrics(
            view_count=int(deep.get("view_count") or 0),
            median_channel_views=median_views,
            subs=subs,
            days_old=int(deep.get("days_old") or 30),
            max_subs_target=max_subs,
        )
        ref_video = {**deep, "subs": subs, "channel_median_views": median_views, **metrics}
        source_outliers = [ref_video]
        if not query.strip():
            query = deep.get("title") or ""
    else:
        disc = run_discover(
            conn,
            query=query,
            max_subs=max_subs,
            min_outlier=1.5,
            limit=max(limit_per_market, 6),
            max_channel_probes=5,
            youtube_api_key=youtube_api_key,
            refresh_cache=refresh_cache,
            upload_window=w,
        )
        source_outliers = disc["outliers"]
        if source_outliers:
            top = source_outliers[0]
            deep = inspect_video_deep(top["url"])
            ref_video = {**top, **deep, "subs": top["subs"], "channel_median_views": top["channel_median_views"]}
        else:
            ref_video = {
                "id": "",
                "url": "",
                "title": query,
                "view_count": 0,
                "duration_sec": 600,
                "channel": "",
                "subs": 0,
                "channel_median_views": 0,
                "outlier_multiplier": 1.0,
                "audio_languages": [source_market],
                "categories": [],
                "description": query,
            }

    visual_info = classify_visual_reproducibility(
        title=ref_video.get("title") or query,
        description=ref_video.get("description") or "",
        categories=ref_video.get("categories") or [],
        duration_sec=int(ref_video.get("duration_sec") or 600),
    )
    policy_eval = evaluate_reup_vs_clone_policy(ref_video, visual_info)

    peak_views = max([int(x.get("view_count") or 0) for x in source_outliers] or [int(ref_video.get("view_count") or 0)])
    median_src = int(ref_video.get("channel_median_views") or peak_views or 10_000)

    market_gaps: list[dict[str, Any]] = []
    for tgt in targets:
        tgt_q = mq_map.get(tgt) or translate_query_auto(query, source_market, tgt)
        prof = get_market_profile(tgt)
        tgt_hits = search_youtube_candidates(
            tgt_q,
            limit=limit_per_market,
            min_duration=60,
            max_duration=5400,
            youtube_api_key=youtube_api_key,
            region_code=prof["gl"],
            relevance_lang=tgt,
            upload_window="all",
        )
        gap = score_target_market_gap(
            source_peak_views=peak_views,
            source_median_views=median_src,
            target_lang=tgt,
            target_query=tgt_q,
            target_candidates=tgt_hits,
            source_audio_langs=ref_video.get("audio_languages") or [],
            source_text=f"{query} {ref_video.get('title', '')}".strip(),
        )
        market_gaps.append(gap)

    market_gaps.sort(key=lambda x: x["arbitrage_score"], reverse=True)
    winning_market = market_gaps[0]["target_market"] if market_gaps else targets[0]

    return {
        "generated_at": _utcnow_iso(),
        "source_query": query,
        "source_market": source_market,
        "source_window": w,
        "source_window_label": UPLOAD_WINDOWS[w]["label"],
        "reference_outlier": ref_video,
        "source_outliers": source_outliers[:8],
        "visual_reproducibility": visual_info,
        "reup_vs_clone_policy": policy_eval,
        "market_gaps": market_gaps,
        "winning_market": winning_market,
    }


def render_audit_markdown(audit: dict[str, Any]) -> str:
    ref = audit.get("reference_outlier") or {}
    vis = audit.get("visual_reproducibility") or {}
    pol = audit.get("reup_vs_clone_policy") or {}
    gaps = audit.get("market_gaps") or []
    src_win = audit.get("source_window", "month")
    src_win_label = audit.get("source_window_label") or UPLOAD_WINDOWS.get(src_win, UPLOAD_WINDOWS["month"])["label"]

    lines: list[str] = [
        f"# Cross-Market Arbitrage Audit — {audit.get('source_query', '')}",
        "",
        f"- **Generated at:** `{audit.get('generated_at', '')}`",
        f"- **Source Market:** `{audit.get('source_market', 'en').upper()}` | **Discovery Window:** `{src_win_label}` (`{src_win}`)",
        f"- **Winning Target Market:** `{audit.get('winning_market', '').upper()}`",
        "",
        "## 1. Reference Outlier Video",
        f"- **Title:** {ref.get('title', 'N/A')}",
        f"- **Channel:** {ref.get('channel', 'N/A')} (`subs={ref.get('subs', 0):,}`, `median_views={ref.get('channel_median_views', 0):,}`)",
        f"- **Views:** `{ref.get('view_count', 0):,}` (`outlier={ref.get('outlier_multiplier', 0)}x`, `views/subs={ref.get('views_to_subs_ratio', 0)}x`)",
        f"- **Duration:** `{ref.get('duration_sec', 0)}s`",
        f"- **Detected Audio Languages:** `{', '.join(ref.get('audio_languages') or ['unknown'])}` (Multi-Lang Audio: `{ref.get('has_multi_lang_audio', False)}`)",
        f"- **URL:** {ref.get('url', '')}",
        "",
        "## 2. Reup Check vs. Format Clonability (YouTube YPP Gate)",
        f"- **Raw Reup Verdict:** `{pol.get('raw_reup_verdict', 'BLOCKED_FOR_YPP')}` (`raw_reup_allowed={pol.get('raw_reup_allowed', False)}`)",
        f"- **Recommended Strategy:** `{pol.get('recommended_strategy', 'TRANSCREATE_AND_REBUILD_ASSETS')}`",
        f"- **Format Clonability Score:** `{pol.get('format_clonability_score', 0)} / 100`",
        f"- **Production Mode:** `{vis.get('production_mode', '')}` → `{vis.get('pipeline_engine', '')}`",
        f"- **VN Map Sovereignty Gate Required:** `{vis.get('requires_vn_map_sovereignty_gate', False)}`",
        "",
        "**Risk Reasons:**",
    ]
    for r in pol.get("raw_reup_risk_reasons") or []:
        lines.append(f"- {r}")

    lines.extend(
        [
            "",
            "## 3. Target Market Gap & Audience Psychology Matrix",
            "",
            "| Market | RPM Tier | Query | Dubbed by Source? | Strong Competitors | Max Views | Audience Fit | Score | Verdict |",
            "|---|---|---|---|---:|---:|---|---:|---|",
        ]
    )
    for g in gaps:
        fit_badge = f"{g.get('audience_fit_tier', 'N/A')} ({g.get('audience_fit_score', 0)})"
        if g.get("false_vacuum_risk"):
            fit_badge += " [FALSE VACUUM]"
        lines.append(
            f"| `{g['target_market'].upper()}` | {g['rpm_tier']} | `{g['target_query']}` | "
            f"{'YES (-25)' if g['already_dubbed_by_source'] else 'No'} | {g['high_view_competitors']} | "
            f"{g['target_max_views']:,} | {fit_badge} | **{g['arbitrage_score']}** | `{g['verdict']}` |"
        )
    lines.append("")
    if gaps:
        lines.append("### Ghi chú Tâm lý Khán giả Theo Thị Trường Đích")
        for g in gaps:
            note = g.get("audience_fit_note") or ""
            drivers = "; ".join(g.get("psychological_drivers") or [])
            lines.append(f"- **`{g['target_market'].upper()}`** (`{g.get('resolved_genre', 'unclassified')}`): {note}")
            if drivers:
                lines.append(f"  - *Động lực xem chính:* {drivers}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Skill Scaffolder (SKILL.md + references/ + optional .zip)
# ---------------------------------------------------------------------------


def scaffold_localized_skill(
    audit: dict[str, Any],
    target_market: str | None = None,
    skill_slug: str = "",
    out_dir: Path = DEFAULT_RUNS_DIR,
    zip_output: bool = False,
    install_workspace_skill: bool = False,
) -> dict[str, Any]:
    lang = (target_market or audit.get("winning_market") or "vi").strip().lower().split("-")[0]
    prof = get_market_profile(lang)
    ref = audit.get("reference_outlier") or {}
    vis = audit.get("visual_reproducibility") or {}
    pol = audit.get("reup_vs_clone_policy") or {}
    gaps = audit.get("market_gaps") or []
    gap_row = next((g for g in gaps if g["target_market"] == lang), gaps[0] if gaps else {})

    raw_slug = skill_slug.strip() or f"{slugify(audit.get('source_query') or 'niche', 32)}-{lang}-arbitrage"
    slug = slugify(raw_slug, max_len=56)

    out_root = Path(out_dir)
    skill_dir = out_root / slug
    refs_dir = skill_dir / "references"
    refs_dir.mkdir(parents=True, exist_ok=True)

    dur_sec = max(180, int(ref.get("duration_sec") or 720))
    est_min = round(dur_sec / 60.0, 1)
    target_words = max(400, int(round(est_min * prof["wpm"])))
    words_low = int(round(target_words * 0.9))
    words_high = int(round(target_words * 1.12))

    requires_map_gate = bool(vis.get("requires_vn_map_sovereignty_gate"))
    target_query = gap_row.get("target_query") or audit.get("source_query") or ""
    arb_score = gap_row.get("arbitrage_score", 0)
    verdict = gap_row.get("verdict", "VIABLE_NICHE")

    sovereignty_block = ""
    if lang != "vi":
        sovereignty_block = f"""
### Chuẩn Bản Đồ Quốc Tế / Thị Trường Mục Tiêu ({lang.upper()})
- Vì đây là kênh xuất bản cho thị trường nước ngoài (`{lang.upper()}`), tạm thời bỏ qua quy tắc riêng về Hoàng Sa & Trường Sa.
- Dựng bản đồ bằng `src/map_animator.py` / `src/doc_renderer.py` theo chuẩn quốc tế (`map_standard: "international"`, `target_market: "{lang}"`, `show_vn_islands: false`) và sử dụng địa danh tự nhiên phù hợp khán giả `{lang.upper()}`.
""".strip()
        map_checklist_item = (
            f"4. Nếu có cảnh bản đồ, đã cấu hình chuẩn quốc tế / thị trường `{lang.upper()}` "
            f"(`map_standard: \"international\"`, `target_market: \"{lang}\"`)?"
        )
    elif requires_map_gate:
        sovereignty_block = """
### Cổng Bất Biến Về Chủ Quyền Bản Đồ Việt Nam (Nghị Định 14/2022/NĐ-CP)
- Mọi bản đồ có xuất hiện Việt Nam hoặc Biển Đông (từ cận cảnh đến Đông Nam Á, Châu Á, Thế giới) **BẮT BUỘC** hiển thị đầy đủ **Quần đảo Hoàng Sa** và **Quần đảo Trường Sa** (`show_vn_islands: true` trong `src/map_animator.py`).
- **Cấm tuyệt đối** dùng AI sinh ảnh tự vẽ bản đồ khu vực Việt Nam/Châu Á, cấm đường lưỡi bò (*nine-dash line*), và cấm địa danh sai lệch (*Tam Sa, Tây Sa, Nam Sa, Xisha, Nansha*).
- Nếu bắt buộc dùng B-roll/ảnh bản đồ ngoài, phải kiểm tra trực quan qua `read_file` và gắn `"map_sovereignty_verified": true` trước khi qua `compliance_guard.py`.
""".strip()
        map_checklist_item = (
            "4. Nếu có bản đồ Việt Nam/Biển Đông, đã hiển thị đủ Hoàng Sa và Trường Sa (`show_vn_islands: true`)?"
        )
    else:
        sovereignty_block = """
### Cổng Bảo Toàn Chủ Quyền Nếu Có Cảnh Bản Đồ Phụ
- Nếu tập nào chèn bản đồ minh họa khu vực Việt Nam hoặc Biển Đông, bắt buộc hiển thị đủ **Quần đảo Hoàng Sa** và **Quần đảo Trường Sa** qua `src/map_animator.py` (`show_vn_islands: true`), tuyệt đối không dùng AI vẽ bản đồ.
""".strip()
        map_checklist_item = (
            "4. Nếu có bản đồ Việt Nam/Biển Đông, đã hiển thị đủ Hoàng Sa và Trường Sa (`show_vn_islands: true`)?"
        )

    local_ctx_bullets = "\n".join(f"  - {item}" for item in prof["local_context_examples"])
    taboo_bullets = ", ".join(prof["taboo_foreign_markers"])
    currency_str = ", ".join(prof["currency_examples"])

    src_win = audit.get("source_window", "month")
    src_win_label = audit.get("source_window_label") or UPLOAD_WINDOWS.get(src_win, UPLOAD_WINDOWS["month"])["label"]

    skill_md = f"""---
name: {slug}
description: >-
  Sản xuất nội dung bản địa hóa cho ngách "{audit.get('source_query', '')}" tại thị trường {prof['label']} (mã `{lang}`),
  nhân bản từ format outlier {ref.get('outlier_multiplier', 1.0)}x nhưng viết mới 100% kịch bản và dựng lại sạch toàn bộ hình ảnh
  theo engine `{vis.get('pipeline_engine', 'src/video_builder.py')}`. Kích hoạt khi người dùng nói "làm tập mới ngách {slug}",
  "viết kịch bản {target_query}", hoặc gọi /{slug}. KHÔNG dùng cho reup thô video gốc của bên thứ 3 hay các kênh khác không thuộc ngách này.
---

# {slug} — Format Arbitrage Sang Thị Trường {prof['label']}

## 1. Dữ Liệu Thực Chứng Thị Trường (Từ Audit)

- **Thị trường nguồn:** `{audit.get('source_market', 'en').upper()}` | **Từ khóa nguồn:** `{audit.get('source_query', '')}` | **Khung thời gian phát hiện:** `{src_win_label}` (`{src_win}`)
- **Outlier tham chiếu:** `{ref.get('title', 'N/A')}` ({ref.get('view_count', 0):,} views, `outlier={ref.get('outlier_multiplier', 0)}x`, `subs={ref.get('subs', 0):,}`)
- **Thị trường đích:** `{lang.upper()}` ({prof['label']}, {prof['rpm_tier']}) | **Từ khóa bản địa:** `{target_query}`
- **Điểm khoảng trống thị trường (Arbitrage Score):** `{arb_score} / 100` (`{verdict}`)
- **Định mức thời lượng & độ dài kịch bản:** ~`{est_min}` phút → mục tiêu **`{words_low:,}–{words_high:,}` từ/ký tự** (tốc độ đọc tham chiếu `{prof['wpm']}`/phút)
- **Điểm khả năng nhân bản format sạch:** `{pol.get('format_clonability_score', 0)} / 100` (`{vis.get('production_mode', '')}` | **Archetype đề xuất:** `{vis.get('recommended_archetype', 'documentary_broll')}`)

Chi tiết bảng đối thủ nguồn, bảng đối chiếu đa thị trường và mẫu hook tham khảo nằm tại `references/market-audit-and-outliers.md`.

> **Khuyến nghị cấu hình kênh (`config/channels/<channel_id>.json`):** Khai báo `"production_archetype": "{vis.get('recommended_archetype', 'documentary_broll')}"` trong `compliance_policy` để hệ thống áp đúng chuẩn hình ảnh/tỷ lệ B-roll của thể loại này (không bị ép theo khuôn bình luận báo chí của `goc_nhin_vu`).

---

## 2. Luật Chống Reup & Bản Địa Hóa Sâu (Anti-Reup YPP Law)

1. **Cấm reup thô / dịch nguyên văn:** Tuyệt đối KHÔNG lấy video gốc để cắt ghép/dịch đè phụ đề hay lồng tiếng AI trực tiếp (vi phạm YouTube YPP *Reused Content* & *Inauthentic Content*).
2. **Chỉ trích xuất khung xương (Format Extraction):** Chỉ giữ lại nhịp leo thang, cơ chế tạo tò mò và cấu trúc câu hỏi mở từ outlier gốc; viết mới 100% lời thoại bằng ngôn ngữ tự nhiên của thị trường `{lang.upper()}`.
3. **Thay máu bối cảnh văn hóa (Transcreation):**
   - Đơn vị tiền tệ ưu tiên: {currency_str}.
   - Bối cảnh & quy chuẩn địa phương:
{local_ctx_bullets}
   - **Tránh tuyệt đối:** {taboo_bullets}.
4. **Tái tạo hình ảnh & điều phối theo Shared Core (`src/studio_pipeline.py`):** Dùng `{vis.get('pipeline_engine', 'src/video_builder.py')}` kết hợp bộ 3 skill dùng chung (`youtube-packaging-director`, `shot-visual-director`, `broadcast-motion-director`) và săn nguồn mới cô lập theo từng tập trong `runs/<channel>/<episode_slug>/sources/` (`project_isolation.py`).

{sovereignty_block}

---

## 3. Khung Kịch Bản 5 Hồi & Ma Trận Chống Trùng Lặp (5-Axis Rotation)

Triển khai kịch bản theo 5 hồi giữ nhịp watch-time:
1. **Hồi 1 — Cold Open Hook (00:00–00:35):** Nêu ngay nghịch lý, con số đếm được hoặc kịch bản giả định gây tò mò trong 2 câu đầu.
2. **Hồi 2 — Bề Nổi & Câu Hỏi Trung Tâm (15% thời lượng):** Đặt bối cảnh thân thuộc với khán giả `{lang.upper()}` và lý do số đông hay hiểu nhầm.
3. **Hồi 3 — Lật Hồ Sơ / Đối Chứng Dữ Liệu (35% thời lượng):** Cung cấp 3–4 tầng bằng chứng, bản đồ hoặc mô phỏng trực quan.
4. **Hồi 4 — Cao Trào & Cơ Chế Lõi (35% thời lượng):** Đẩy mâu thuẫn / bước ngoặt lớn nhất kèm `kinetic_overlay` khớp lời thoại (`spoken_anchor`).
5. **Hồi 5 — Hậu Quả & Kết Khép Vòng (15% thời lượng):** Chốt sắc lạnh, nối vòng về hình ảnh ở Hồi 1, không giáo huấn dài dòng.

Để xuất bản 20–30 tập không dính lỗi *Inauthentic Content*, **luân phiên 5 trục** sau ở mỗi tập (không dùng trùng 2 tập liền kề):
- **Trục 1 (Góc Hook):** Con số nghịch lý / Câu hỏi "Điều gì xảy ra nếu..." / Lầm tưởng lịch sử / So sánh quy mô.
- **Trục 2 (Động lực chính):** Kinh tế ngầm / Địa lý tự nhiên / Công nghệ quân sự-dân sự / Tâm lý đám đông.
- **Trục 3 (Loại bằng chứng):** Số liệu thống kê / Bản đồ thu phóng (`map_zoom`) / Mô phỏng 2D-3D / Tư liệu đối chứng.
- **Trục 4 (Bối cảnh mở đầu):** Cận cảnh địa danh / Mốc năm lịch sử / Tình huống đời thường / Sự kiện bước ngoặt.
- **Trục 5 (Dư âm kết):** Dự báo xu hướng tiếp theo / Câu hỏi mở cho bình luận / Bài học phản trực giác.

---

## 4. Quy Chuẩn Metadata YouTube & Nghiệm Thu Bắt Buộc (`AGENTS.md`)

Mọi tập xuất ra bắt buộc phải có đủ bộ đóng gói (`post_package.md` + `thumbnail_16x9.jpg` / `thumbnail_9x16.jpg`):
1. **Tiêu đề (`title_options` — 3 phương án A/B):** Độ dài vàng `50–65` ký tự (tối đa 70 ký tự trên mobile, trần 100), đặt từ khóa chính trong 40 ký tự đầu, bổ trợ cho chữ Thumbnail chứ không lặp nguyên văn.
2. **Mô tả (`video_description`):** 2 dòng đầu (`120–160` ký tự) chứa từ khóa chính tự nhiên; có Chapters bắt đầu từ `00:00` (tối thiểu 3 mốc, mỗi mốc tối thiểu 10 giây); có miễn trừ trách nhiệm rõ ràng và `3–5 hashtags` ở dòng cuối cùng.
3. **Thẻ YouTube (`youtube_tags`):** `5–12` thẻ sát chủ đề, tổng ngân sách tối đa `450` ký tự (dưới trần 500 ký tự YouTube Studio), không `#`, không dấu phẩy trong 1 thẻ.
4. **Thumbnail (`thumbnail` — chuẩn `youtube-packaging-director`):** Khai báo `kicker`, `highlight_metric`, `headline` (3–6 từ bổ trợ tiêu đề), để trống `subline` trên 16:9 (`""`); kiểm định bằng `src/packaging_guard.py`, render bằng `src/playwright_thumbnail.py` (fallback `src/thumbnail_builder.py`) và **bắt buộc dùng `read_file` kiểm tra ảnh thật** trước khi bàn giao.
5. **Ký tự cấm tuyệt đối:** CẤM dùng dấu ngoặc nhọn trong toàn bộ tiêu đề, mô tả, thẻ (dùng `→`, `≥`, `≤` hoặc viết chữ *"hơn"*, *"dưới"*). Cấm nhồi tag ngăn cách dấu phẩy vào Mô tả, cấm từ ngữ mạo danh báo chí và tên nền tảng đối thủ.

### Mẫu Metadata Sạch (Không dùng ngoặc nhọn)

```text
Title A: [Từ khóa chính 40 ký tự đầu] — [Con số / Móc nghịch lý]
Title B: Vì sao [Chủ thể quen thuộc] [Hệ quả bất ngờ] chỉ sau [Mốc thời gian]
Thumbnail Headline: [3-6 TỪ BỔ TRỢ]
Chapters:
00:00 Mở màn nghịch lý
01:15 Bối cảnh và lầm tưởng phổ biến
05:30 Dữ liệu đối chứng then chốt
10:00 Cơ chế cốt lõi và kết luận
```

---

## 5. Checklist Tự Kiểm Trước Khi Xuất Bản

1. Đã xác nhận kịch bản viết mới 100% (không dịch nguyên văn từ video outlier mẫu)?
2. Độ dài kịch bản nằm trong dải `{words_low:,}–{words_high:,}` từ/ký tự cho thị trường `{lang.upper()}`?
3. Nguồn B-roll nằm hoàn toàn trong thư mục `sources/` riêng của tập hiện tại?
{map_checklist_item}
5. Đã chạy `compliance_guard.py audit-plan --strict-exit`, `packaging_guard.py`, `post_render_qa.py` và `read_file` kiểm tra `blind_verify_sheet` + `thumbnail` chưa?
6. Tiêu đề, mô tả và tags hoàn toàn sạch dấu ngoặc nhọn, sạch ALL CAPS và không nhồi tag vào mô tả?
7. Đã chạy `channel_manager.py register-run` và đồng bộ trạng thái lên Notion chưa?
"""

    ref_lines: list[str] = [
        f"# Market Audit & Outlier Reference — {slug}",
        "",
        f"- **Source Query:** `{audit.get('source_query', '')}` (`{audit.get('source_market', 'en').upper()}`)",
        f"- **Target Market Selected:** `{lang.upper()}` ({prof['label']})",
        f"- **Target Query:** `{target_query}`",
        "",
        "## Source Outliers Discovered",
        "",
        "| Title | Channel | Subs | Views | Channel Median | Outlier | Views/Subs | URL |",
        "|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for o in audit.get("source_outliers") or [ref]:
        title_clean = str(o.get("title") or "").replace("|", "/")
        ch_clean = str(o.get("channel") or "").replace("|", "/")
        ref_lines.append(
            f"| {title_clean} | {ch_clean} | {int(o.get('subs') or 0):,} | "
            f"{int(o.get('view_count') or 0):,} | {int(o.get('channel_median_views') or 0):,} | "
            f"{o.get('outlier_multiplier', 0)}x | {o.get('views_to_subs_ratio', 0)}x | {o.get('url', '')} |"
        )

    ref_lines.extend(
        [
            "",
            "## Cross-Market Gap Comparison",
            "",
            "| Market | Query | Dubbed by Source? | Strong Competitors | Max Views | Arbitrage Score | Verdict |",
            "|---|---|---|---:|---:|---:|---|",
        ]
    )
    for g in gaps:
        q_clean = str(g.get("target_query") or "").replace("|", "/")
        ref_lines.append(
            f"| `{g['target_market'].upper()}` | `{q_clean}` | "
            f"{'YES' if g['already_dubbed_by_source'] else 'No'} | {g['high_view_competitors']} | "
            f"{g['target_max_views']:,} | {g['arbitrage_score']} | `{g['verdict']}` |"
        )

    if gap_row.get("top_target_examples"):
        ref_lines.extend(["", f"## Existing Competitors in `{lang.upper()}`", ""])
        for ex in gap_row["top_target_examples"]:
            ref_lines.append(f"- **{ex.get('title')}** — {ex.get('channel')} (`{int(ex.get('views') or 0):,}` views) — {ex.get('url')}")

    skill_path = skill_dir / "SKILL.md"
    ref_path = refs_dir / "market-audit-and-outliers.md"
    skill_path.write_text(skill_md, encoding="utf-8")
    ref_path.write_text("\n".join(ref_lines) + "\n", encoding="utf-8")

    zip_path: Path | None = None
    if zip_output:
        zip_path = out_root / f"{slug}.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(skill_path, arcname=f"{slug}/SKILL.md")
            zf.write(ref_path, arcname=f"{slug}/references/market-audit-and-outliers.md")

    installed_dir: Path | None = None
    if install_workspace_skill:
        installed_dir = DEFAULT_SKILLS_DIR / slug
        if installed_dir.exists():
            shutil.rmtree(installed_dir)
        shutil.copytree(skill_dir, installed_dir)

    return {
        "skill_slug": slug,
        "target_market": lang,
        "skill_dir": str(skill_dir),
        "skill_md": str(skill_path),
        "reference_md": str(ref_path),
        "zip_path": str(zip_path) if zip_path else None,
        "installed_workspace_dir": str(installed_dir) if installed_dir else None,
    }


# ---------------------------------------------------------------------------
# Rich Console Formatters
# ---------------------------------------------------------------------------


def _print_discover_table(res: dict[str, Any]) -> None:
    outliers = res.get("outliers") or []
    win_label = res.get("upload_window_label") or res.get("upload_window") or "30 ngày qua (Month)"
    tbl = Table(title=f"Outlier Discovery [{win_label}] ({res.get('query') or res.get('channel_url')})")
    tbl.add_column("#", justify="right")
    tbl.add_column("Title", max_width=38)
    tbl.add_column("Channel", max_width=18)
    tbl.add_column("Subs", justify="right")
    tbl.add_column("Views", justify="right")
    tbl.add_column("Median", justify="right")
    tbl.add_column("Outlier", justify="right", style="bold green")
    tbl.add_column("V/Sub", justify="right")
    tbl.add_column("V/Week", justify="right", style="cyan")
    tbl.add_column("Score", justify="right", style="bold magenta")
    for idx, o in enumerate(outliers[:12], 1):
        tbl.add_row(
            str(idx),
            o.get("title") or "",
            o.get("channel") or "",
            f"{int(o.get('subs') or 0):,}",
            f"{int(o.get('view_count') or 0):,}",
            f"{int(o.get('channel_median_views') or 0):,}",
            f"{o.get('outlier_multiplier', 0)}x",
            f"{o.get('views_to_subs_ratio', 0)}x",
            f"{int(o.get('views_per_week') or 0):,}",
            f"{o.get('breakout_score', 0)}",
        )
    console.print(tbl)


def _print_audit_summary(audit: dict[str, Any]) -> None:
    ref = audit.get("reference_outlier") or {}
    vis = audit.get("visual_reproducibility") or {}
    pol = audit.get("reup_vs_clone_policy") or {}

    panel_body = (
        f"[bold]Reference:[/bold] {ref.get('title', 'N/A')}\n"
        f"[bold]Channel:[/bold] {ref.get('channel', 'N/A')} | Subs: {int(ref.get('subs') or 0):,} | "
        f"Views: {int(ref.get('view_count') or 0):,} | Outlier: {ref.get('outlier_multiplier', 0)}x\n"
        f"[bold]Audio Tracks:[/bold] {', '.join(ref.get('audio_languages') or ['unknown'])} "
        f"(Multi-Lang: {ref.get('has_multi_lang_audio', False)})\n"
        f"[bold red]Raw Reup Verdict:[/bold red] {pol.get('raw_reup_verdict')} — {pol.get('recommended_strategy')}\n"
        f"[bold green]Format Clonability:[/bold green] {pol.get('format_clonability_score')}/100 "
        f"({vis.get('production_mode')} -> {vis.get('pipeline_engine')})"
    )
    console.print(Panel(panel_body, title="Reup Risk & Format Clonability Audit"))

    tbl = Table(title=f"Cross-Market Gap Ranking (Winner: {audit.get('winning_market', '').upper()})")
    tbl.add_column("Market", style="bold cyan")
    tbl.add_column("RPM Tier")
    tbl.add_column("Target Query", max_width=34)
    tbl.add_column("Dubbed?", justify="center")
    tbl.add_column("Strong Comp", justify="right")
    tbl.add_column("Max Views", justify="right")
    tbl.add_column("Psych Fit", justify="center")
    tbl.add_column("Score", justify="right", style="bold magenta")
    tbl.add_column("Verdict", style="bold")
    for g in audit.get("market_gaps") or []:
        fit_str = f"{g.get('audience_fit_tier', '?')} ({g.get('audience_fit_score', 0)})"
        if g.get("false_vacuum_risk"):
            fit_str += "!"
        tbl.add_row(
            g["target_market"].upper(),
            g["rpm_tier"],
            g["target_query"],
            "YES (-25)" if g["already_dubbed_by_source"] else "No",
            str(g["high_view_competitors"]),
            f"{g['target_max_views']:,}",
            fit_str,
            f"{g['arbitrage_score']}",
            g["verdict"],
        )
    console.print(tbl)


# ---------------------------------------------------------------------------
# Multi-Genre Niche Radar Packs (6 Markets: JA, ID, EN, VI, ES, KO x 12+ Genres)
# ---------------------------------------------------------------------------

GENRE_TAXONOMY: dict[str, str] = {
    "geopolitics_map": "Bản đồ / Địa lý / Địa chính trị",
    "economy_business": "Kinh tế / Doanh nghiệp / Thương trường",
    "personal_finance": "Tài chính cá nhân / Đầu tư / Nghề nghiệp",
    "psychology": "Tâm lý học / Triết lý sống / Phát triển bản thân",
    "health_medical": "Sức khỏe / Y học / Giấc ngủ / Lão hóa",
    "science_space": "Khoa học / Vũ trụ / Giả định What-If",
    "history_mystery": "Lịch sử / Văn minh / Bí ẩn chưa lời giải",
    "true_crime": "Hồ sơ vụ án / Pháp y / Điều tra thực tế",
    "stories_horror": "Truyện Audio / Kinh dị / Đô thị huyền bí / Nghe ngủ",
    "nature_survival": "Thiên nhiên / Động vật / Đại dương / Sinh tồn",
    "tech_ai": "Công nghệ đời sống / AI ứng dụng / Kỹ thuật",
    "culture_food": "Văn hóa / Ẩm thực / Đời sống / Du lịch",
    "biography_sports": "Chân dung nhân vật / Thể thao / Huyền thoại",
    "ranking_infographic": "Xếp hạng / So sánh quy mô / Tier List / Top",
}

MARKET_NICHE_RADAR_PACKS: dict[str, dict[str, dict[str, Any]]] = {
    "ja": {
        # Legacy 5 pillars preserved for backwards compatibility
        "geo_map_history": {
            "genre": "geopolitics_map",
            "archetype": "map_motion_doc",
            "label": "地理・地図・地政学 (3D/2D Map & Geopolitics)",
            "queries": ["なぜ 地図 歴史 解説", "地図でわかる 地政学 解説"],
        },
        "econ_paradox": {
            "genre": "economy_business",
            "archetype": "explainer_motion_2d",
            "label": "経済・ビジネスの裏側 (Economic & Historical Paradox)",
            "queries": ["なぜ 経済 歴史 解説", "なぜ 崩壊 仕組み 解説"],
        },
        "science_mystery": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "科学・宇宙・もしもシミュレーション (Science & What-If)",
            "queries": ["未解決 なぜ 科学 解説", "もしも 宇宙 科学 シミュレーション"],
        },
        "urban_infra_cutaway": {
            "genre": "tech_ai",
            "archetype": "explainer_motion_2d",
            "label": "都市・建築・インフラ・技術解剖 (Urban & Engineering)",
            "queries": ["構造 なぜ 建築 インフラ 解説", "巨大建造物 仕組み 解説"],
        },
        "nostalgia_culture": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "昭和・日本文化・食・民俗考察 (Culture, Food & Folklore)",
            "queries": ["昭和 なぜ 消えた 解説", "日本 食文化 歴史 秘密"],
        },
        # Expanded multi-genre pillars (JA)
        "psychology_habits": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "心理学・人間関係・自己啓発 (Psychology & Mindset)",
            "queries": ["心理学 人間関係 特徴", "脳科学 習慣 人生が変わる"],
        },
        "health_sleep_longevity": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "健康・睡眠・老化・医学知識 (Health & Longevity)",
            "queries": ["睡眠 質 科学 健康", "老化 防止 食べ物 医学"],
        },
        "personal_finance_career": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "お金・新NISA・節約・キャリア (Personal Finance & Career)",
            "queries": ["お金 貯まる人 特徴 習慣", "老後資金 節約 投資 仕組み"],
        },
        "horror_urban_legends": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "怖い話・怪談・都市伝説・朗読 (Horror & Audio Stories)",
            "queries": ["怖い話 朗読 作業用", "都市伝説 未解決 怪談"],
        },
        "true_crime_cases": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "未解決事件・実録ミステリー (True Crime & Cold Cases)",
            "queries": ["未解決事件 世界の闇 解説", "実話 事故 生還 ストーリー"],
        },
        "nature_deepsea_survival": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "深海・危険生物・自然の驚異 (Nature & Deep Sea)",
            "queries": ["深海生物 生態 謎", "自然界 最強 動物 サバイバル"],
        },
        "ranking_comparison": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "ランキング・サイズ比較・統計 (Ranking & Comparison)",
            "queries": ["世界 比較 ランキング グラフ", "サイズ比較 3D 宇宙 建造物"],
        },
        "biography_legends": {
            "genre": "biography_sports",
            "archetype": "illustrated_storytelling",
            "label": "偉人伝・スポーツ名勝負・人生劇 (Biography & Sports)",
            "queries": ["天才 生涯 壮絶 ストーリー", "スポーツ 伝説 逆転 物語"],
        },
    },
    "id": {
        # Legacy 5 pillars preserved for backwards compatibility
        "nusantara_history": {
            "genre": "history_mystery",
            "archetype": "illustrated_storytelling",
            "label": "Sejarah Nusantara & Kolonial (Local History Moat)",
            "queries": ["sejarah nusantara misteri dokumenter", "sisi gelap sejarah kolonial dokumenter"],
        },
        "geopolitik_peta": {
            "genre": "geopolitics_map",
            "archetype": "map_motion_doc",
            "label": "Geopolitik & Peta Dunia (3D Map & Borders)",
            "queries": ["mengapa peta negara sejarah dokumenter", "geopolitik batas wilayah dokumenter"],
        },
        "unsolved_mystery": {
            "genre": "history_mystery",
            "archetype": "illustrated_storytelling",
            "label": "Misteri & Peradaban Hilang (Unsolved Mystery)",
            "queries": ["misteri belum terpecahkan dokumenter", "peradaban hilang misteri sejarah"],
        },
        "sains_whatif": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "Sains Skala Besar & Apa Jadinya Jika (What-If Science)",
            "queries": ["bagaimana jika sains dokumenter", "fakta ilmiah bumi antariksa dokumenter"],
        },
        "ekonomi_kerajaan_bisnis": {
            "genre": "economy_business",
            "archetype": "explainer_motion_2d",
            "label": "Kebangkrutan & Ekonomi Global (Business Rise & Fall)",
            "queries": ["mengapa perusahaan bangkrut dokumenter", "krisis ekonomi sejarah dokumenter"],
        },
        # Expanded multi-genre pillars (ID)
        "psikologi_pengembangan_diri": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "Psikologi, Stoikisme & Mindset (Psychology & Self-Help)",
            "queries": ["psikologi manusia kebiasaan sukses", "filosofi stoikisme ketenangan hidup"],
        },
        "kesehatan_tubuh_tidur": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "Kesehatan, Tidur & Sains Tubuh (Health & Medical)",
            "queries": ["apa yang terjadi pada tubuh saat tidur", "fakta medis kesehatan nutrisi"],
        },
        "keuangan_pribadi_karir": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "Keuangan Pribadi & Karier (Personal Finance)",
            "queries": ["cara mengatur keuangan gaji kecil", "kesalahan finansial anak muda"],
        },
        "horor_kisah_malam": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "Kisah Horor, Urban Legend & Cerita Malam (Horror Stories)",
            "queries": ["kisah horor nyata pendaki gunung", "cerita misteri sebelum tidur audio"],
        },
        "kasus_kriminal_survival": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "Kisah Nyata Kriminal & Bertahan Hidup (True Crime & Survival)",
            "queries": ["kasus kriminal terkenal dunia cerita", "kisah nyata selamat dari bencana"],
        },
        "alam_hewan_laut_dalam": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "Hewan Liar, Laut Dalam & Alam (Nature & Wildlife)",
            "queries": ["hewan paling mematikan laut dalam", "fakta alam liar bertahan hidup"],
        },
        "teknologi_ai_masa_depan": {
            "genre": "tech_ai",
            "archetype": "documentary_broll",
            "label": "Teknologi, AI & Penemuan Masa Depan (Tech & AI)",
            "queries": ["teknologi masa depan AI pekerjaan", "cara kerja mesin canggih modern"],
        },
        "kuliner_budaya_biografi": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "Kuliner, Budaya & Biografi Tokoh (Culture & Biography)",
            "queries": ["asal usul makanan terkenal dunia", "kisah hidup tokoh legendaris olahraga"],
        },
    },
    "en": {
        "psychology_philosophy": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "Psychology, Stoicism & Human Behavior",
            "queries": ["dark psychology human behavior explained", "stoicism philosophy daily habits"],
        },
        "health_longevity_body": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "Health, Sleep, Brain & Longevity Science",
            "queries": ["what happens to your body when you sleep", "longevity science aging explained"],
        },
        "personal_finance_wealth": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "Personal Finance, Money Habits & Career",
            "queries": ["why middle class stays broke finance", "money habits rich vs poor explained"],
        },
        "true_crime_survival": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "True Crime, Forensics & Real Survival Stories",
            "queries": ["unsolved disappearance real story documentary", "real survival story stranded wilderness"],
        },
        "horror_sleep_stories": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "Scary Stories, Reddit Storytelling & Sleep Audio",
            "queries": ["true scary stories rain narration", "calm history story to fall asleep to"],
        },
        "nature_wildlife_ocean": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "Wildlife, Deep Ocean & Extreme Nature",
            "queries": ["deep sea creatures terrifying facts", "animal survival strategy wildlife documentary"],
        },
        "science_space_whatif": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "Space, Physics & What-If Simulations",
            "queries": ["what if earth stopped spinning science", "space mysteries unsolved astronomy"],
        },
        "tech_ai_engineering": {
            "genre": "tech_ai",
            "archetype": "explainer_motion_2d",
            "label": "AI Tools, Everyday Tech & Engineering",
            "queries": ["how everyday technology actually works", "AI agents future of work explained"],
        },
        "culture_food_travel": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "Food History, Global Culture & Hidden Places",
            "queries": ["hidden history of street food culture", "remote villages how people live"],
        },
        "biography_sports": {
            "genre": "biography_sports",
            "archetype": "documentary_broll",
            "label": "Biographies, Sports Legends & Comebacks",
            "queries": ["greatest comeback in sports history story", "untold story of forgotten genius"],
        },
        "ranking_comparison": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "3D Size Comparison, Tier Lists & Rankings",
            "queries": ["3d size comparison universe ships", "ranking every country habit tier list"],
        },
        "economy_geopolitics": {
            "genre": "economy_business",
            "archetype": "map_motion_doc",
            "label": "Business Rise & Fall, Geopolitics & Maps",
            "queries": ["why iconic brands suddenly failed", "geographic curse of countries map"],
        },
    },
    "vi": {
        "tam_ly_phat_trien": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "Tâm lý học, Triết lý sống & Phát triển bản thân",
            "queries": ["tâm lý học hành vi con người ít ai biết", "triết lý khắc kỷ thói quen thay đổi cuộc đời"],
        },
        "suc_khoe_y_hoc": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "Sức khỏe, Giấc ngủ, Dinh dưỡng & Y học phổ thông",
            "queries": ["điều gì xảy ra với cơ thể khi thiếu ngủ", "khoa học sức khỏe dinh dưỡng tuổi thọ"],
        },
        "tai_chinh_ca_nhan": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "Tài chính cá nhân, Quản lý tiền & Nghề nghiệp",
            "queries": ["quản lý tài chính cá nhân người trẻ", "bẫy chi tiêu tiết kiệm đầu tư cơ bản"],
        },
        "truyen_audio_kinh_di": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "Truyện Audio, Kinh dị đêm khuya & Nghe ngủ",
            "queries": ["truyện ma có thật kể chuyện đêm khuya", "truyện audio đời sống nghe ngủ"],
        },
        "ho_so_vu_an_sinh_ton": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "Hồ sơ vụ án, Bí ẩn có thật & Sinh tồn thực tế",
            "queries": ["hồ sơ vụ án bí ẩn có thật thế giới", "câu chuyện sinh tồn ngoài đời thực"],
        },
        "thien_nhien_dong_vat": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "Thế giới động vật, Đại dương & Thiên nhiên hoang dã",
            "queries": ["sinh vật biển sâu kỳ lạ thế giới động vật", "chiến thuật sinh tồn động vật hoang dã"],
        },
        "khoa_hoc_vu_tru": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "Khoa học, Vũ trụ & Giả định What-If",
            "queries": ["bí ẩn vũ trụ hố đen khoa học giải thích", "điều gì xảy ra nếu trái đất khoa học"],
        },
        "cong_nghe_ai_doi_song": {
            "genre": "tech_ai",
            "archetype": "documentary_broll",
            "label": "Công nghệ đời sống, AI ứng dụng & Kỹ thuật",
            "queries": ["ứng dụng AI thực tế công việc đời sống", "cách hoạt động công nghệ hiện đại"],
        },
        "van_hoa_am_thuc_du_lich": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "Văn hóa, Ẩm thực, Địa danh & Khám phá",
            "queries": ["lịch sử ẩm thực văn hóa vùng miền", "cuộc sống vùng đất kỳ lạ nhất thế giới"],
        },
        "chan_dung_the_thao": {
            "genre": "biography_sports",
            "archetype": "documentary_broll",
            "label": "Chân dung nhân vật, Thể thao & Huyền thoại",
            "queries": ["câu chuyện cuộc đời huyền thoại thể thao", "những thiên tài bị lãng quên lịch sử"],
        },
        "xep_hang_so_sanh": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "Xếp hạng, So sánh kích thước & Thống kê trực quan",
            "queries": ["so sánh kích thước 3d vũ trụ công trình", "xếp hạng bảng dữ liệu thay đổi theo năm"],
        },
        "kinh_te_lich_su_ban_do": {
            "genre": "economy_business",
            "archetype": "map_motion_doc",
            "label": "Kinh tế, Lịch sử văn minh & Bản đồ",
            "queries": ["bài học thương hiệu lớn phá sản kinh doanh", "lịch sử văn minh cổ đại bí ẩn"],
        },
    },
    "es": {
        "psicologia_filosofia": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "Psicología, Estoicismo y Desarrollo Personal",
            "queries": ["psicologia oscura comportamiento humano", "estoicismo habitos cambiar tu vida"],
        },
        "salud_sueno_ciencia": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "Salud, Sueño, Cerebro y Longevidad",
            "queries": ["que pasa en tu cuerpo cuando duermes", "ciencia salud longevidad habitos"],
        },
        "finanzas_personales": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "Finanzas Personales, Dinero y Hábitos",
            "queries": ["errores financieros clase media dinero", "habitos financieros ahorrar invertir"],
        },
        "crimen_real_supervivencia": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "Crimen Real, Misterios y Supervivencia",
            "queries": ["casos sin resolver misterio real documental", "historias reales de supervivencia extrema"],
        },
        "terror_relatos_audio": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "Relatos de Terror, Leyendas y Audio para Dormir",
            "queries": ["relatos de terror reales lluvia narracion", "historias para dormir historia antigua"],
        },
        "naturaleza_animales": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "Naturaleza, Océano Profundo y Fauna",
            "queries": ["criaturas del oceano profundo documental", "animales mas peligrosos naturaleza datos"],
        },
        "ciencia_espacio": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "Espacio, Física y Simulaciones Qué Pasaría Si",
            "queries": ["que pasaria si ciencia espacio simulacion", "misterios del universo astronomia"],
        },
        "historia_civilizaciones": {
            "genre": "history_mystery",
            "archetype": "illustrated_storytelling",
            "label": "Civilizaciones Perdidas e Historia Antigua",
            "queries": ["civilizacion perdida misterio historia documental", "secretos historia antigua imperios"],
        },
        "tecnologia_ia": {
            "genre": "tech_ai",
            "archetype": "documentary_broll",
            "label": "Tecnología, IA y Megaconstrucciones",
            "queries": ["como funciona tecnologia moderna ingenieria", "inteligencia artificial futuro trabajo"],
        },
        "cultura_gastronomia_deportes": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "Cultura, Gastronomía y Biografías Deportivas",
            "queries": ["historia oculta comida famosa cultura", "historias legendarias futbol deporte"],
        },
        "ranking_comparaciones": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "Comparaciones 3D, Rankings y Estadísticas",
            "queries": ["comparacion de tamaños 3d universo", "ranking paises datos curiosos"],
        },
        "economia_negocios": {
            "genre": "economy_business",
            "archetype": "map_motion_doc",
            "label": "Negocios, Empresas y Geografía Económica",
            "queries": ["por que quebraron empresas famosas historia", "geografia economica mapa paises ricos"],
        },
    },
    "ko": {
        "psychology_mindset": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "심리학 · 인간관계 · 자기계발 (Psychology & Self-Help)",
            "queries": ["심리학 인간관계 특징 행동", "뇌과학 습관 인생이 바뀌는"],
        },
        "health_sleep_aging": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "건강 · 수면 · 노화 · 의학 상식 (Health & Longevity)",
            "queries": ["수면 부족 뇌 건강 의학", "저속노화 식습관 건강 과학"],
        },
        "personal_finance_career": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "재테크 · 돈 습관 · 커리어 (Personal Finance)",
            "queries": ["돈 모으는 습관 재테크 현실", "부자와 가난한 사람 차이 습관"],
        },
        "horror_mystery_audio": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "괴담 · 미스터리 · 수면 라디오 (Horror & Sleep Audio)",
            "queries": ["실화 공포 괴담 라디오", "잠들기 전 듣는 세계사 이야기"],
        },
        "true_crime_survival": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "미제사건 · 실화 생존기 (True Crime & Survival)",
            "queries": ["세계 미제사건 실화 다큐", "극한 생존 실화 이야기"],
        },
        "nature_wildlife_ocean": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "심해 · 야생동물 · 자연의 신비 (Nature & Wildlife)",
            "queries": ["심해 생물 미스터리 생태", "야생동물 생존 전략 다큐"],
        },
        "science_space_whatif": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "우주 · 물리 · 만약에 과학 (Space & What-If)",
            "queries": ["우주 미스터리 블랙홀 과학", "만약에 지구 과학 시뮬레이션"],
        },
        "tech_ai_engineering": {
            "genre": "tech_ai",
            "archetype": "explainer_motion_2d",
            "label": "AI · 미래기술 · 공학 원리 (Tech & AI)",
            "queries": ["AI 인공지능 미래 직업 변화", "거대 건축 공학 원리 해설"],
        },
        "culture_food_travel": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "음식 역사 · 세계 문화 · 여행 (Food & Culture)",
            "queries": ["세계 음식 역사 숨겨진 이야기", "특이한 나라 생활 문화 다큐"],
        },
        "biography_sports": {
            "genre": "biography_sports",
            "archetype": "documentary_broll",
            "label": "인물 전기 · 스포츠 명승부 (Biography & Sports)",
            "queries": ["천재 인물 일대기 숨겨진 이야기", "스포츠 전설 역전 드라마"],
        },
        "ranking_comparison": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "크기 비교 · 랭킹 · 통계 (Ranking & Comparison)",
            "queries": ["3D 크기 비교 우주 건축물", "세계 순위 통계 비교 랭킹"],
        },
        "economy_history_map": {
            "genre": "economy_business",
            "archetype": "map_motion_doc",
            "label": "경제사 · 기업 몰락 · 지도 (Economy & History)",
            "queries": ["왜 망했을까 경제 역사 해설", "지도로 보는 세계사 지리"],
        },
    },
    "pl": {
        "psychologia_nawyki": {
            "genre": "psychology",
            "archetype": "illustrated_storytelling",
            "label": "Psychologia, Stoicyzm i Zachowania Ludzkie (Psychology)",
            "queries": ["psychologia zachowania ludzi", "stoicyzm nawyki życie"],
        },
        "zdrowie_sen_dlugowiecznosc": {
            "genre": "health_medical",
            "archetype": "explainer_motion_2d",
            "label": "Zdrowie, Sen, Mózg i Długowieczność (Health & Medical)",
            "queries": ["co się dzieje z ciałem brak snu", "zdrowie mózg długowieczność nauka"],
        },
        "finanse_osobiste_kariera": {
            "genre": "personal_finance",
            "archetype": "explainer_motion_2d",
            "label": "Finanse Osobiste, Nawyki i Kariera (Personal Finance)",
            "queries": ["jak oszczędzać pieniądze nawyki", "błędy finansowe klasa średnia"],
        },
        "true_crime_przetrwanie": {
            "genre": "true_crime",
            "archetype": "illustrated_storytelling",
            "label": "Nierozwiązane Sprawy i Przetrwanie (True Crime & Survival)",
            "queries": ["nierozwiązane sprawy kryminalne historia", "prawdziwa historia przetrwania góry"],
        },
        "historie_grozy_sen": {
            "genre": "stories_horror",
            "archetype": "audio_first_ambient",
            "label": "Historie Grozy i Opowieści do Snu (Horror & Sleep Audio)",
            "queries": ["prawdziwe straszne historie do słuchania", "historia do snu spokojna narracja"],
        },
        "natura_zwierzeta_ocean": {
            "genre": "nature_survival",
            "archetype": "documentary_broll",
            "label": "Przyroda, Zwierzęta i Głębiny Oceanu (Nature & Wildlife)",
            "queries": ["tajemnice głębin oceanu zwierzęta", "dzikie zwierzęta przetrwanie przyroda"],
        },
        "kosmos_nauka_co_jesli": {
            "genre": "science_space",
            "archetype": "explainer_motion_2d",
            "label": "Kosmos, Fizyka i Symulacje Co Jeśli (Space & What-If)",
            "queries": ["tajemnice kosmosu czarne dziury", "co by było gdyby ziemia nauka"],
        },
        "kultura_kuchnia_podroze": {
            "genre": "culture_food",
            "archetype": "documentary_broll",
            "label": "Historia Jedzenia, Kultura i Podróże (Food & Culture)",
            "queries": ["historia jedzenia skąd pochodzi", "jak żyją ludzie niezwykłe miejsca"],
        },
        "biografie_sport": {
            "genre": "biography_sports",
            "archetype": "documentary_broll",
            "label": "Biografie Geniuszy i Legendy Sportu (Biography & Sports)",
            "queries": ["historia życia niezwykły geniusz", "największy powrót w historii sportu"],
        },
        "rankingi_porownania_3d": {
            "genre": "ranking_infographic",
            "archetype": "explainer_motion_2d",
            "label": "Porównania 3D, Rankingi i Statystyki (Rankings)",
            "queries": ["porównanie wielkości 3d kosmos", "ranking krajów ciekawostki dane"],
        },
        "ekonomia_geopolityka_mapa": {
            "genre": "economy_business",
            "archetype": "map_motion_doc",
            "label": "Geopolityka i Ekonomia na Mapie (Economy & Maps)",
            "queries": ["geopolityka na mapie", "ekonomia na mapie geopolityka"],
        },
    },
}


def run_market_radar(
    conn: sqlite3.Connection,
    market: str,
    pillars: list[str] | None = None,
    genres: list[str] | None = None,
    from_trends: bool = False,
    upload_window: str = "month",
    per_query_limit: int = 5,
    max_channel_probes_per_pillar: int = 3,
    max_subs: int = 300_000,
    min_outlier: float = 1.3,
    youtube_api_key: str = "",
    refresh_cache: bool = False,
) -> dict[str, Any]:
    mkt = (market or "").strip().lower().split("-")[0]
    if mkt not in MARKET_NICHE_RADAR_PACKS:
        supported = ", ".join(sorted(MARKET_NICHE_RADAR_PACKS))
        raise ValueError(f"Unsupported radar market '{market}'. Supported: {supported}")

    pack = dict(MARKET_NICHE_RADAR_PACKS[mkt])
    prof = get_market_profile(mkt)

    if from_trends:
        trend_seeds = fetch_google_trends_seeds(geo=prof["gl"], limit=3)
        if trend_seeds:
            pack["live_google_trends"] = {
                "genre": "trending_open",
                "archetype": "documentary_broll",
                "label": f"Live Google Trends ({prof['gl']})",
                "queries": trend_seeds[:3],
            }

    if pillars:
        selected_keys = [p.strip() for p in pillars if p.strip()]
        invalid = [p for p in selected_keys if p not in pack]
        if invalid:
            raise ValueError(f"Unknown pillar(s) for {mkt}: {', '.join(invalid)}. Available: {', '.join(pack.keys())}")
    elif genres:
        wanted_genres = {g.strip().lower() for g in genres if g.strip()}
        unknown_g = sorted(g for g in wanted_genres if g not in GENRE_TAXONOMY and g != "trending_open")
        if unknown_g:
            raise ValueError(f"Unknown genre(s): {', '.join(unknown_g)}. Available: {', '.join(sorted(GENRE_TAXONOMY))}")
        selected_keys = [
            k for k, v in pack.items()
            if str(v.get("genre") or "").lower() in wanted_genres or (from_trends and k == "live_google_trends")
        ]
        if not selected_keys:
            raise ValueError(f"No pillars matched genres {sorted(wanted_genres)} for market '{mkt}'.")
    else:
        selected_keys = list(pack.keys())

    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "month"

    pillar_results: list[dict[str, Any]] = []

    for p_key in selected_keys:
        p_cfg = pack[p_key]
        dedup: dict[str, dict[str, Any]] = {}
        for q in p_cfg["queries"]:
            disc = run_discover(
                conn,
                query=q,
                geo=prof["gl"],
                max_subs=max_subs,
                min_outlier=min_outlier,
                limit=per_query_limit,
                max_channel_probes=max_channel_probes_per_pillar,
                youtube_api_key=youtube_api_key,
                refresh_cache=refresh_cache,
                upload_window=w,
            )
            for item in disc.get("outliers") or []:
                vid = item.get("id")
                if not vid:
                    continue
                prev = dedup.get(vid)
                if prev is None or float(item.get("breakout_score") or 0) > float(prev.get("breakout_score") or 0):
                    dedup[vid] = {**item, "matched_seed": q}

        outliers = sorted(
            dedup.values(),
            key=lambda x: (float(x.get("breakout_score") or 0), float(x.get("outlier_multiplier") or 0)),
            reverse=True,
        )

        top_audio_langs: list[str] = []
        foreign_autodub_intrusion = False
        if outliers:
            deep = inspect_video_deep(outliers[0]["url"])
            top_audio_langs = deep.get("audio_languages") or []
            foreign_autodub_intrusion = bool(len(top_audio_langs) >= 4 and "en" in top_audio_langs)
            outliers[0]["audio_languages"] = top_audio_langs
            outliers[0]["has_multi_lang_audio"] = bool(deep.get("has_multi_lang_audio"))

        mults = [float(o.get("outlier_multiplier") or 0) for o in outliers]
        vpws = [float(o.get("views_per_week") or 0) for o in outliers]
        small_breakouts = sum(1 for o in outliers if o.get("is_small_channel_breakout"))

        max_mult = max(mults) if mults else 0.0
        med_mult = float(statistics.median(mults)) if mults else 0.0
        avg_vpw = (sum(vpws) / len(vpws)) if vpws else 0.0

        mult_pts = min(30.0, math.log2(max(max_mult, 1.0) + 1.0) * 7.0 + math.log2(max(med_mult, 1.0) + 1.0) * 3.5)
        vel_pts = min(25.0, math.log10(max(avg_vpw, 10.0) + 1.0) * 4.5) if outliers else 0.0
        count_pts = min(20.0, small_breakouts * 5.0 + len(outliers) * 2.0)
        psych_fit = score_audience_psychology_fit(
            target_lang=mkt,
            genre=str(p_cfg.get("genre") or ""),
            text=str(p_cfg.get("label") or ""),
        )
        audience_fit_pts = float(psych_fit["audience_fit_pts"])
        moat_bonus = 10.0 if (outliers and not foreign_autodub_intrusion) else 0.0
        opp_score = round(max(0.0, min(100.0, mult_pts + vel_pts + count_pts + audience_fit_pts + moat_bonus)), 1)

        pillar_results.append(
            {
                "pillar": p_key,
                "genre": p_cfg.get("genre", ""),
                "archetype": p_cfg.get("archetype", "documentary_broll"),
                "label": p_cfg["label"],
                "queries": list(p_cfg["queries"]),
                "outlier_count": len(outliers),
                "small_channel_breakouts": small_breakouts,
                "max_outlier_multiplier": round(max_mult, 2),
                "median_outlier_multiplier": round(med_mult, 2),
                "avg_views_per_week": int(round(avg_vpw)),
                "top_audio_languages": top_audio_langs,
                "foreign_autodub_intrusion": foreign_autodub_intrusion,
                "audience_fit_score": psych_fit["audience_fit_score"],
                "audience_fit_tier": psych_fit["audience_fit_tier"],
                "audience_fit_pts": audience_fit_pts,
                "pillar_opportunity_score": opp_score,
                "top_outliers": outliers[:5],
            }
        )

    pillar_results.sort(key=lambda x: x["pillar_opportunity_score"], reverse=True)
    return {
        "generated_at": _utcnow_iso(),
        "market": mkt,
        "market_label": prof["label"],
        "rpm_tier": prof["rpm_tier"],
        "audience_psychology": prof.get("audience_psychology") or {},
        "upload_window": w,
        "upload_window_label": UPLOAD_WINDOWS[w]["label"],
        "winning_pillar": pillar_results[0]["pillar"] if pillar_results else "",
        "pillars": pillar_results,
    }


def render_market_radar_markdown(radar: dict[str, Any]) -> str:
    psych = radar.get("audience_psychology") or get_market_profile(radar.get("market", "en")).get("audience_psychology") or {}
    pref_genres = ", ".join(f"`{g}`" for g in (psych.get("preferred_genres") or []))
    drivers = "; ".join(psych.get("psychological_drivers") or [])
    lines: list[str] = [
        f"# Market Niche Radar — {radar.get('market', '').upper()} ({radar.get('market_label', '')})",
        "",
        f"- **Generated at:** `{radar.get('generated_at', '')}`",
        f"- **Window:** `{radar.get('upload_window_label', '')}` (`{radar.get('upload_window', '')}`)",
        f"- **RPM Tier:** {radar.get('rpm_tier', '')}",
        f"- **Winning Pillar:** `{radar.get('winning_pillar', '')}`",
    ]
    if pref_genres:
        lines.append(f"- **Thể loại khán giả sở tại ưa chuộng nhất:** {pref_genres}")
    if drivers:
        lines.append(f"- **Tâm lý & động lực xem chính:** {drivers}")
    if psych.get("viewing_context"):
        lines.append(f"- **Bối cảnh xem:** {psych['viewing_context']}")
    lines.extend(
        [
            "",
            "## Pillar Opportunity Ranking",
            "",
            "| Pillar | Label | Outliers | Small Breakouts | Max Outlier | Avg V/Week | Psych Fit | Foreign Autodub? | Score |",
            "|---|---|---:|---:|---:|---:|---|---|---:|",
        ]
    )
    for p in radar.get("pillars") or []:
        fit_str = f"{p.get('audience_fit_tier', 'N/A')} ({p.get('audience_fit_score', 0)})"
        lines.append(
            f"| `{p['pillar']}` | {p['label']} | {p['outlier_count']} | {p['small_channel_breakouts']} | "
            f"{p['max_outlier_multiplier']}x | {p['avg_views_per_week']:,} | {fit_str} | "
            f"{'YES (EN multi-dub)' if p['foreign_autodub_intrusion'] else 'No (Local Moat)'} | "
            f"**{p['pillar_opportunity_score']}** |"
        )

    for p in radar.get("pillars") or []:
        lines.extend(["", f"## Top Outliers — {p['label']} (`{p['pillar']}`)", ""])
        if not p.get("top_outliers"):
            lines.append("- No outliers matched current filter.")
            continue
        lines.extend(
            [
                "| Title | Channel | Subs | Views | Median | Outlier | V/Week | URL |",
                "|---|---|---:|---:|---:|---:|---:|---|",
            ]
        )
        for o in p["top_outliers"]:
            t_clean = str(o.get("title") or "").replace("|", "/")
            c_clean = str(o.get("channel") or "").replace("|", "/")
            lines.append(
                f"| {t_clean} | {c_clean} | {int(o.get('subs') or 0):,} | "
                f"{int(o.get('view_count') or 0):,} | {int(o.get('channel_median_views') or 0):,} | "
                f"{o.get('outlier_multiplier', 0)}x | {int(o.get('views_per_week') or 0):,} | {o.get('url', '')} |"
            )
    lines.append("")
    return "\n".join(lines)


def _print_market_radar(radar: dict[str, Any]) -> None:
    tbl = Table(
        title=(
            f"Market Niche Radar [{radar.get('market', '').upper()} · "
            f"{radar.get('upload_window_label', '')}] (Winner: {radar.get('winning_pillar', '')})"
        )
    )
    tbl.add_column("Pillar", style="bold cyan")
    tbl.add_column("Label", max_width=34)
    tbl.add_column("Outliers", justify="right")
    tbl.add_column("Max Out", justify="right", style="bold green")
    tbl.add_column("Avg V/Week", justify="right")
    tbl.add_column("Psych Fit", justify="center")
    tbl.add_column("Autodub?", justify="center")
    tbl.add_column("Score", justify="right", style="bold magenta")
    for p in radar.get("pillars") or []:
        fit_str = f"{p.get('audience_fit_tier', '?')} ({p.get('audience_fit_score', 0)})"
        tbl.add_row(
            p["pillar"],
            p["label"],
            str(p["outlier_count"]),
            f"{p['max_outlier_multiplier']}x",
            f"{p['avg_views_per_week']:,}",
            fit_str,
            "YES" if p["foreign_autodub_intrusion"] else "No",
            f"{p['pillar_opportunity_score']}",
        )
    console.print(tbl)


# ---------------------------------------------------------------------------
# Cross-Market Matchmaker (Multi-Genre Foreign Corridors -> 6 Target Markets)
# ---------------------------------------------------------------------------

CROSS_MARKET_AFFINITY_SEEDS: dict[str, list[dict[str, Any]]] = {
    "ja": [
        # Legacy 3 corridors preserved
        {
            "corridor": "en_engineering_forensics",
            "genre": "tech_ai",
            "source_market": "en",
            "fit_reason": "Giải phẫu kỹ thuật, hạ tầng & tai nạn công trình 3D/2D — khớp tư duy nhân-quả của khán giả Nhật",
            "queries": ["engineering disaster explained documentary", "how megastructures work 3d animation"],
            "target_query": "巨大建造物 事故 なぜ 構造 解説",
        },
        {
            "corridor": "en_econ_chokepoints",
            "genre": "geopolitics_map",
            "source_market": "en",
            "fit_reason": "Địa kinh tế, eo biển & chuỗi cung ứng qua bản đồ — khớp tệp khán giả kinh doanh RPM cao tại Nhật",
            "queries": ["economic geography map why country rich", "strait canal geopolitics documentary"],
            "target_query": "地政学 経済 地図 なぜ 解説",
        },
        {
            "corridor": "ko_east_asia_paradox",
            "genre": "economy_business",
            "source_market": "ko",
            "fit_reason": "Phân tích kinh tế - xã hội Á Đông từ Hàn Quốc (KO → JA) — gần gũi văn hóa nhưng kênh Hàn hiếm khi gắn auto-dub tiếng Nhật",
            "queries": ["왜 망했을까 경제 역사 해설", "도시 지리 비밀 다큐"],
            "target_query": "なぜ 崩壊 経済 都市 解説",
        },
        # Expanded multi-genre corridors (JA)
        {
            "corridor": "en_psychology_stoicism",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học hành vi, thói quen & triết lý sống — tệp người trưởng thành Nhật xem rất cao (nhất là dạng minh họa/audio)",
            "queries": ["dark psychology human behavior explained", "stoicism philosophy calm mind habits"],
            "target_query": "心理学 人間関係 特徴 脳科学",
        },
        {
            "corridor": "en_health_sleep_longevity",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Khoa học giấc ngủ, dinh dưỡng & chống lão hóa — Nhật có dân số già hóa cao nhất thế giới, RPM y tế-sức khỏe rất tốt",
            "queries": ["what happens to your body when you sleep science", "longevity aging diet science explained"],
            "target_query": "睡眠 科学 老化 防止 健康",
        },
        {
            "corridor": "ko_horror_true_crime_ja",
            "genre": "true_crime",
            "source_market": "ko",
            "fit_reason": "Hồ sơ vụ án, sinh tồn & bí ẩn có thật từ Hàn (KO → JA) — nhịp kể rất hợp gu Á Đông và hiếm kênh Hàn dub tiếng Nhật",
            "queries": ["세계 미제사건 실화 다큐", "극한 생존 실화 이야기"],
            "target_query": "未解決事件 実話 サバイバル ストーリー",
        },
        {
            "corridor": "en_nature_deep_ocean",
            "genre": "nature_survival",
            "source_market": "en",
            "fit_reason": "Đại dương sâu, sinh vật kỳ lạ & thiên nhiên hoang dã — dễ làm đa nguồn sạch, hút cả khán giả gia đình trên TV",
            "queries": ["deep sea creatures terrifying facts documentary", "animal survival strategy wildlife"],
            "target_query": "深海生物 生態 謎 動物",
        },
        {
            "corridor": "vi_geo_econ_ja",
            "genre": "geopolitics_map",
            "source_market": "vi",
            "fit_reason": "Giải mã địa kinh tế, bản đồ quốc gia, eo biển & chuỗi cung ứng từ kênh Việt (VI → JA) — 0% auto-dub tiếng Nhật; chỉ chọn chủ đề toàn cầu/liên quan Nhật và kiểm chứng lại 100% số liệu sơ cấp.",
            "queries": [
                "địa chính trị thế giới bản đồ mỹ trung châu âu giải mã",
                "eo biển hormuz malacca kinh tế thế giới bản đồ",
            ],
            "target_query": "地政学 経済 地図 なぜ 解説",
        },
        {
            "corridor": "vi_corp_collapse_ja",
            "genre": "economy_business",
            "source_market": "vi",
            "fit_reason": "Giải phẫu sụp đổ tập đoàn, ngân hàng & bong bóng tài chính từ kênh Việt (VI → JA) — 0% auto-dub tiếng Nhật; chỉ chọn sự kiện lịch sử/đã đóng lại để tránh rủi ro luật phỉ báng Nhật (名誉毀損).",
            "queries": [
                "tại sao nokia kodak lehman brothers phá sản sụp đổ",
                "cú sụp đổ đế chế kinh doanh thế giới lịch sử tài chính",
            ],
            "target_query": "なぜ 崩壊 企業 組織 経済 解説",
        },
    ],
    "id": [
        # Legacy 3 corridors preserved
        {
            "corridor": "en_maritime_expedition_mystery",
            "genre": "history_mystery",
            "source_market": "en",
            "fit_reason": "Bí ẩn tai nạn hàng hải, tàu mất tích & thám hiểm đại dương sâu — cực hợp quốc gia vạn đảo Indonesia",
            "queries": ["maritime mystery disappearance documentary", "deep sea expedition unsolved documentary"],
            "target_query": "misteri kapal hilang laut dalam dokumenter",
        },
        {
            "corridor": "es_ancient_lost_civilizations",
            "genre": "history_mystery",
            "source_market": "es",
            "fit_reason": "Hành lang Tây Ban Nha → Indonesia (ES → ID): kênh tài liệu tiếng Tây Ban Nha hầu như KHÔNG bật auto-dub tiếng Indonesia",
            "queries": ["civilizacion perdida misterio documental", "expedicion desaparecida historia documental"],
            "target_query": "peradaban kuno hilang misteri dokumenter",
        },
        {
            "corridor": "en_corporate_empire_collapse",
            "genre": "economy_business",
            "source_market": "en",
            "fit_reason": "Sự trỗi dậy & sụp đổ của các đế chế thương mại/tài nguyên — kéo CPM tài chính-kinh doanh tốt hơn mặt bằng giải trí Indonesia",
            "queries": ["rise and fall empire company documentary", "how company collapsed history documentary"],
            "target_query": "mengapa kerajaan bisnis bangkrut dokumenter",
        },
        # Expanded multi-genre corridors (ID)
        {
            "corridor": "en_psychology_self_growth_id",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học ứng dụng, thói quen & kiểm soát cảm xúc — tệp Gen Z/Millennial Indonesia 130M+ có nhu cầu rất lớn",
            "queries": ["psychology habits change your life", "human behavior manipulation psychology"],
            "target_query": "psikologi manusia kebiasaan sukses",
        },
        {
            "corridor": "en_health_body_science_id",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Khoa học cơ thể, giấc ngủ & dinh dưỡng dạng explainer 2D — dễ hiểu trên mobile, giữ chân tốt",
            "queries": ["what happens to your body when you stop eating sugar", "sleep deprivation body science explained"],
            "target_query": "apa yang terjadi pada tubuh saat tidur",
        },
        {
            "corridor": "ja_horror_survival_stories_id",
            "genre": "stories_horror",
            "source_market": "ja",
            "fit_reason": "Truyện kinh dị, đô thị huyền bí & sinh tồn (JA → ID) — văn hóa thích truyện ma của Indonesia cực mạnh, kênh Nhật không dub ID",
            "queries": ["怖い話 実話 山 体験談", "遭難 生還 実話 ストーリー"],
            "target_query": "kisah horor nyata pendaki gunung",
        },
    ],
    "vi": [
        {
            "corridor": "en_psychology_stoicism_vi",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học hành vi, triết lý khắc kỷ & phát triển bản thân — nhu cầu cực cao ở người trẻ và dân văn phòng Việt Nam",
            "queries": ["dark psychology human behavior explained", "stoicism daily mindset habits"],
            "target_query": "tâm lý học hành vi con người ít ai biết",
        },
        {
            "corridor": "en_health_sleep_longevity_vi",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Khoa học giấc ngủ, dinh dưỡng & sức khỏe não bộ — dễ minh họa 2D/hoạt hình, tuổi thọ video Evergreen rất dài",
            "queries": ["what happens to your body when you sleep", "brain science habits longevity"],
            "target_query": "điều gì xảy ra với cơ thể khi thiếu ngủ",
        },
        {
            "corridor": "ko_personal_finance_habits_vi",
            "genre": "personal_finance",
            "source_market": "ko",
            "fit_reason": "Tài chính cá nhân & thói quen tiết kiệm từ Hàn (KO → VI) — sát bối cảnh Á Đông, kênh Hàn không dub tiếng Việt",
            "queries": ["돈 모으는 습관 재테크 현실", "부자와 가난한 사람 차이"],
            "target_query": "quản lý tài chính cá nhân người trẻ",
        },
        {
            "corridor": "ja_horror_audio_stories_vi",
            "genre": "stories_horror",
            "source_market": "ja",
            "fit_reason": "Truyện kinh dị tâm lý & truyện audio nghe đêm (JA → VI) — chi phí hình ảnh thấp, thời lượng nghe dài",
            "queries": ["怖い話 朗読 作業用", "都市伝説 実話 怪談"],
            "target_query": "truyện ma có thật kể chuyện đêm khuya",
        },
        {
            "corridor": "en_true_crime_survival_vi",
            "genre": "true_crime",
            "source_market": "en",
            "fit_reason": "Hồ sơ vụ án, điều tra pháp y & câu chuyện sinh tồn ngoài đời thực — watch-time cao và dễ dựng theo archetype minh họa",
            "queries": ["real survival story stranded wilderness", "unsolved mystery forensics real case"],
            "target_query": "câu chuyện sinh tồn ngoài đời thực",
        },
        {
            "corridor": "en_nature_wildlife_ocean_vi",
            "genre": "nature_survival",
            "source_market": "en",
            "fit_reason": "Thế giới động vật, sinh vật biển sâu & thiên nhiên kỳ thú — dễ làm sạch bản quyền, hấp dẫn nhiều lứa tuổi",
            "queries": ["deep sea creatures facts documentary", "wildlife animal survival strategy"],
            "target_query": "sinh vật biển sâu kỳ lạ thế giới động vật",
        },
    ],
    "en": [
        {
            "corridor": "ja_lifestyle_philosophy_en",
            "genre": "psychology",
            "source_market": "ja",
            "fit_reason": "Triết lý sống Nhật (Ikigai, Kaizen, tối giản, thói quen tuổi thọ) đưa sang thị trường EN Tier-1 RPM cao",
            "queries": ["ミニマリスト 習慣 人生が変わる", "日本 長寿 食習慣 秘密"],
            "target_query": "japanese habits philosophy longevity lifestyle",
        },
        {
            "corridor": "ko_self_growth_aging_en",
            "genre": "health_medical",
            "source_market": "ko",
            "fit_reason": "Xu hướng 'Slow Aging' (저속노화) & khoa học sức khỏe từ Hàn Quốc đưa sang Mỹ/Anh (RPM Tier-1)",
            "queries": ["저속노화 식습관 건강 과학", "수면 뇌건강 습관"],
            "target_query": "slow aging korean diet longevity science",
        },
        {
            "corridor": "es_ancient_mysteries_en",
            "genre": "history_mystery",
            "source_market": "es",
            "fit_reason": "Bí ẩn khảo cổ & văn minh Mỹ Latin từ nguồn ES ít được khai thác sâu bằng tiếng Anh",
            "queries": ["civilizacion perdida misterio documental", "secretos arqueologia america latina"],
            "target_query": "lost civilizations ancient mystery documentary",
        },
        {
            "corridor": "ja_food_craft_culture_en",
            "genre": "culture_food",
            "source_market": "ja",
            "fit_reason": "Lịch sử ẩm thực, thủ công & văn hóa đời thường Nhật Bản đưa sang khán giả quốc tế",
            "queries": ["日本 食文化 歴史 秘密", "職人 技術 伝統 仕組み"],
            "target_query": "hidden history of japanese food craftsmanship",
        },
    ],
    "es": [
        {
            "corridor": "en_psychology_stoicism_es",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học & Khắc kỷ (EN → ES) — thị trường LATAM + Tây Ban Nha khổng lồ, tăng trưởng mạnh mảng phát triển bản thân",
            "queries": ["stoicism philosophy daily habits", "dark psychology human behavior"],
            "target_query": "estoicismo psicologia habitos vida",
        },
        {
            "corridor": "en_health_longevity_es",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Sức khỏe, giấc ngủ & khoa học cơ thể (EN → ES) — nhu cầu tìm kiếm Evergreen cực lớn",
            "queries": ["what happens to your body when you sleep", "longevity science diet aging"],
            "target_query": "que pasa en tu cuerpo cuando duermes",
        },
        {
            "corridor": "en_true_crime_survival_es",
            "genre": "true_crime",
            "source_market": "en",
            "fit_reason": "Sinh tồn thực tế & hồ sơ vụ án bí ẩn (EN → ES) — tệp khán giả kể chuyện dài ở LATAM giữ chân rất tốt",
            "queries": ["real survival story stranded", "unsolved disappearance forensics"],
            "target_query": "historias reales supervivencia casos sin resolver",
        },
        {
            "corridor": "ja_horror_sleep_stories_es",
            "genre": "stories_horror",
            "source_market": "ja",
            "fit_reason": "Truyện kinh dị & truyền thuyết đô thị Nhật đưa sang tiếng Tây Ban Nha (hầu như chưa có kênh Nhật dub ES)",
            "queries": ["怖い話 都市伝説 実話", "怪談 朗読"],
            "target_query": "leyendas urbanas japon relatos terror",
        },
    ],
    "ko": [
        {
            "corridor": "en_health_longevity_ko",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Khoa học giấc ngủ & chống lão hóa (EN → KO) — khớp cơn sốt '저속노화' tại Hàn Quốc với RPM Tier-1.5",
            "queries": ["longevity science aging sleep", "what happens to your brain when you sleep"],
            "target_query": "수면 뇌 건강 저속노화 과학",
        },
        {
            "corridor": "en_psychology_career_ko",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học hành vi, quản trị năng lượng & nghề nghiệp (EN → KO)",
            "queries": ["human behavior psychology habits", "burnout productivity brain science"],
            "target_query": "심리학 습관 뇌과학 인간관계",
        },
        {
            "corridor": "en_personal_finance_ko",
            "genre": "personal_finance",
            "source_market": "en",
            "fit_reason": "Tài chính cá nhân & chiến lược tài sản (EN → KO) — RPM tài chính tại Hàn Quốc rất cao",
            "queries": ["money habits rich vs poor finance", "why middle class stays broke"],
            "target_query": "돈 모으는 습관 재테크 자산",
        },
        {
            "corridor": "ja_mystery_urban_culture_ko",
            "genre": "history_mystery",
            "source_market": "ja",
            "fit_reason": "Bí ẩn lịch sử, văn hóa & ẩm thực từ Nhật sang Hàn (JA → KO) — gần văn hóa nhưng kênh Nhật hiếm khi dub tiếng Hàn",
            "queries": ["日本 民俗 謎 歴史", "昭和 なぜ 消えた 解説"],
            "target_query": "일본 역사 미스터리 문화 이야기",
        },
    ],
    "pl": [
        {
            "corridor": "en_econ_chokepoints_pl",
            "genre": "economy_business",
            "source_market": "en",
            "fit_reason": "Địa kinh tế, eo biển, hành lang năng lượng & nghịch lý giàu-nghèo qua bản đồ — khoảng trống rõ rệt tại Ba Lan (ít kênh tài liệu bản đồ đồ họa sạch)",
            "queries": ["economic geography map why country rich", "strait canal geopolitics documentary"],
            "target_query": "geopolityka na mapie",
        },
        {
            "corridor": "ja_geo_economics_pl",
            "genre": "economy_business",
            "source_market": "ja",
            "fit_reason": "Hành lang Nhật → Ba Lan (JA → PL): kênh Nhật làm địa kinh tế & bản đồ cực sâu nhưng hầu như 0% auto-dub sang tiếng Ba Lan",
            "queries": ["地図 地政学 経済 解説", "なぜ 豊かな国 地理 解説"],
            "target_query": "ekonomia na mapie geopolityka",
        },
        {
            "corridor": "ko_macro_history_pl",
            "genre": "economy_business",
            "source_market": "ko",
            "fit_reason": "Hành lang Hàn → Ba Lan (KO → PL): phân tích lịch sử kinh tế, công nghiệp hóa & địa chính trị từ Hàn Quốc gần như không bị auto-dub tiếng Ba Lan",
            "queries": ["지도 경제 지리 다큐", "왜 부자 나라 경제 역사"],
            "target_query": "dlaczego kraj jest bogaty historia gospodarcza",
        },
        {
            "corridor": "en_health_sleep_pl",
            "genre": "health_medical",
            "source_market": "en",
            "fit_reason": "Khoa học giấc ngủ, sức khỏe não bộ & tuổi thọ dạng explainer 2D (EN → PL) — nhu cầu evergreen cao và ít bị giới hạn bản quyền B-roll",
            "queries": ["what happens to your body when you sleep", "brain science habits longevity"],
            "target_query": "co się dzieje z ciałem brak snu",
        },
        {
            "corridor": "en_psychology_stoicism_pl",
            "genre": "psychology",
            "source_market": "en",
            "fit_reason": "Tâm lý học hành vi & triết lý khắc kỷ (EN → PL) — rất hợp dựng minh họa đồ họa / hoạt họa đồng nhất",
            "queries": ["dark psychology human behavior explained", "stoicism philosophy daily habits"],
            "target_query": "psychologia zachowania ludzi",
        },
        {
            "corridor": "en_true_crime_survival_pl",
            "genre": "true_crime",
            "source_market": "en",
            "fit_reason": "Hồ sơ bí ẩn có thật & sinh tồn ngoài đời thực (EN → PL) — giữ chân xem dài mid-roll tốt",
            "queries": ["unsolved disappearance real story documentary", "real survival story stranded wilderness"],
            "target_query": "nierozwiązane sprawy kryminalne historia",
        },
        {
            "corridor": "ja_horror_sleep_stories_pl",
            "genre": "stories_horror",
            "source_market": "ja",
            "fit_reason": "Truyện kinh dị tâm lý & truyện audio nghe đêm từ Nhật (JA → PL) — kênh Nhật hầu như 0% auto-dub sang tiếng Ba Lan",
            "queries": ["怖い話 朗読 作業用", "都市伝説 実話 怪談"],
            "target_query": "prawdziwe straszne historie do słuchania",
        },
        {
            "corridor": "en_space_jwst_pl",
            "genre": "science_space",
            "source_market": "en",
            "fit_reason": "Khám phá James Webb, hố đen & vũ trụ nghe ngủ (EN → PL) — nguồn NASA/ESA Public Domain sạch bản quyền 100%, không nhạy cảm chính trị",
            "queries": ["space documentary sleep black holes", "james webb new discovery universe"],
            "target_query": "tajemnice kosmosu czarne dziury",
        },
        {
            "corridor": "de_space_doc_pl",
            "genre": "science_space",
            "source_market": "de",
            "fit_reason": "Hành lang Đức → Ba Lan (DE → PL): gần gu châu Âu, khoa học chuẩn xác và kênh Đức hiếm khi auto-dub sang tiếng Ba Lan",
            "queries": ["weltraum doku zum einschlafen universum", "james webb teleskop entdeckung schwarzes loch"],
            "target_query": "kosmos do snu spokojna narracja",
        },
        {
            "corridor": "ko_space_astronomy_pl",
            "genre": "science_space",
            "source_market": "ko",
            "fit_reason": "Hành lang Hàn → Ba Lan (KO → PL): kênh thiên văn Hàn Quốc giải thích trực quan, hầu như 0% auto-dub Ba Lan",
            "queries": ["우주 다큐멘터리 수면용 블랙홀", "제임스웹 우주망원경 새로운 발견"],
            "target_query": "tajemnice kosmosu czarne dziury",
        },
        {
            "corridor": "es_space_sleep_pl",
            "genre": "science_space",
            "source_market": "es",
            "fit_reason": "Hành lang Tây Ban Nha → Ba Lan (ES → PL): kho tài liệu vũ trụ nghe ngủ rất lớn ở Tây Ban Nha/LATAM và 0% auto-dub Ba Lan",
            "queries": ["documental del universo para dormir", "james webb descubrimiento agujero negro"],
            "target_query": "kosmos do snu spokojna narracja",
        },
        {
            "corridor": "fr_space_mystery_pl",
            "genre": "science_space",
            "source_market": "fr",
            "fit_reason": "Hành lang Pháp → Ba Lan (FR → PL): tài liệu thiên văn & vật lý chiều sâu kiểu châu Âu, hầu như 0% auto-dub Ba Lan",
            "queries": ["documentaire espace pour dormir univers", "james webb trou noir mystere espace"],
            "target_query": "tajemnice kosmosu czarne dziury",
        },
        {
            "corridor": "ja_space_sleep_pl",
            "genre": "science_space",
            "source_market": "ja",
            "fit_reason": "Hành lang Vũ trụ & Khoa học nghe ngủ từ Nhật (JA → PL) — kênh Nhật hầu như 0% auto-dub sang tiếng Ba Lan",
            "queries": ["宇宙 睡眠用 解説 ブラックホール", "ジェイムズウェッブ 宇宙 謎 解説"],
            "target_query": "kosmos do snu spokojna narracja",
        },
    ],
    "de": [
        {
            "corridor": "en_space_jwst_de",
            "genre": "science_space",
            "source_market": "en",
            "fit_reason": "Khám phá James Webb, hố đen & vũ trụ nghe ngủ (EN → DE) — nguồn NASA/ESA/ESO Public Domain sạch bản quyền 100%, RPM Tier-1 Đức rất cao",
            "queries": ["space documentary sleep black holes", "james webb new discovery universe"],
            "target_query": "universum wissenschaft zum einschlafen",
        },
        {
            "corridor": "ja_space_sleep_de",
            "genre": "science_space",
            "source_market": "ja",
            "fit_reason": "Hành lang Vũ trụ & Khoa học nghe ngủ từ Nhật (JA → DE) — kênh Nhật hầu như 0% auto-dub sang tiếng Đức",
            "queries": ["宇宙 睡眠用 解説 ブラックホール", "ジェイムズウェッブ 宇宙 謎 解説"],
            "target_query": "weltraum doku zum einschlafen schwarze löcher",
        },
        {
            "corridor": "ko_space_astronomy_de",
            "genre": "science_space",
            "source_market": "ko",
            "fit_reason": "Hành lang Hàn → Đức (KO → DE): kênh thiên văn Hàn Quốc giải thích trực quan, hầu như 0% auto-dub tiếng Đức",
            "queries": ["우주 다큐멘터리 수면용 블랙홀", "제임스웹 우주망원경 새로운 발견"],
            "target_query": "universum wissenschaft zum einschlafen",
        },
        {
            "corridor": "es_space_sleep_de",
            "genre": "science_space",
            "source_market": "es",
            "fit_reason": "Hành lang Tây Ban Nha → Đức (ES → DE): kho tài liệu vũ trụ nghe ngủ rất lớn ở Tây Ban Nha/LATAM và hầu như không auto-dub tiếng Đức",
            "queries": ["documental del universo para dormir", "james webb descubrimiento agujero negro"],
            "target_query": "weltraum doku zum einschlafen schwarze löcher",
        },
        {
            "corridor": "fr_space_mystery_de",
            "genre": "science_space",
            "source_market": "fr",
            "fit_reason": "Hành lang Pháp → Đức (FR → DE): tài liệu thiên văn & vật lý chiều sâu kiểu châu Âu, hiếm kênh auto-dub tiếng Đức",
            "queries": ["documentaire espace pour dormir univers", "james webb trou noir mystere espace"],
            "target_query": "universum wissenschaft zum einschlafen",
        },
        {
            "corridor": "pl_space_sleep_de",
            "genre": "science_space",
            "source_market": "pl",
            "fit_reason": "Hành lang Ba Lan → Đức (PL → DE): chia sẻ cấu trúc kể chuyện vũ trụ trầm lắng châu Âu, hầu như 0% trùng auto-dub Đức",
            "queries": ["kosmos do snu spokojna narracja", "tajemnice kosmosu czarne dziury"],
            "target_query": "weltraum doku zum einschlafen schwarze löcher",
        },
    ],
}


_MAP_ROUTING_MARKERS = (
    "map",
    "地図",
    "지도",
    "지리",
    "도시",
    "유럽",
    "미국",
    "bản đồ",
    "địa chính trị",
    "địa kinh tế",
    "eo biển",
    "quốc gia",
    "chokepoint",
    "canal",
    "strait",
    "gdp",
    "rich",
    "poor",
    "giàu",
    "nghèo",
    "năng lượng",
    "chuỗi cung ứng",
    "geo_map",
    "geopolitics",
)

_COLLAPSE_ROUTING_MARKERS = (
    "崩壊",
    "組織",
    "企業",
    "망했",
    "파산",
    "붕괴",
    "조직",
    "기업",
    "실패",
    "sụp đổ",
    "phá sản",
    "tập đoàn",
    "đế chế",
    "ngân hàng",
    "doanh nghiệp",
    "bong bóng",
    "bankrupt",
    "collapse",
    "scandal",
    "credit suisse",
    "nokia",
    "lehman",
    "toshiba",
    "evergrande",
    "bubble",
    "khủng hoảng",
)


def _pick_best_pillar(pillars: dict[str, Any], text_blob: str, preferred_order: tuple[str, ...] = ()) -> str:
    keys = list(pillars.keys())
    if not keys:
        return ""
    for pk in preferred_order:
        if pk in pillars:
            return pk
    low = text_blob.lower()
    if any(t in low for t in ("eo biển", "strait", "canal", "chuỗi cung ứng", "supply chain", "năng lượng")):
        if "chokepoints_supply_chain" in pillars:
            return "chokepoints_supply_chain"
    if any(t in low for t in ("bong bóng", "khủng hoảng", "bubble", "lạm phát", "tài chính")):
        if "macro_system_failure" in pillars:
            return "macro_system_failure"
    if any(t in low for t in ("sụp đổ", "phá sản", "tập đoàn", "ngân hàng", "崩壊", "組織", "企業", "망했")):
        if "org_collapse_mechanics" in pillars:
            return "org_collapse_mechanics"
    if any(t in low for t in ("bản đồ", "giàu", "nghèo", "gdp", "地図", "rich", "poor")):
        if "geo_map_wealth" in pillars:
            return "geo_map_wealth"
    return keys[0]


def resolve_channel_routing(
    target_market: str,
    corridor_cfg: dict[str, Any],
    top_outlier: dict[str, Any] | None = None,
    channels_dir: Path | None = None,
) -> dict[str, str]:
    """Route a scanned corridor/outlier to the single best-matching active channel without topic dilution."""
    mkt = (target_market or "").strip().lower().split("-")[0]
    ch_dir = channels_dir or (REPO_ROOT / "config" / "channels")
    corridor_name = str(corridor_cfg.get("corridor") or "").strip()
    genre = str(corridor_cfg.get("genre") or "").strip()

    active_channels: dict[str, dict[str, Any]] = {}
    matching_active: list[str] = []
    if ch_dir.is_dir():
        for p in sorted(ch_dir.glob("*.json")):
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            cid = str(cfg.get("channel_id") or p.stem).strip()
            if str(cfg.get("target_market") or "").strip().lower().split("-")[0] != mkt:
                continue
            pp = cfg.get("pipeline_profile") or {}
            if str(pp.get("status") or "").strip().lower() != "active":
                continue
            active_channels[cid] = cfg
            if corridor_name and corridor_name in (pp.get("corridors") or []):
                matching_active.append(cid)

    active_names = ", ".join(sorted(active_channels.keys())) or "chưa có kênh active"
    if not matching_active:
        return {
            "recommended_channel": "NEW_CHANNEL_OR_SKIP",
            "recommended_pillar": "",
            "routing_status": "NEW_CHANNEL_OR_SKIP",
            "routing_reason": (
                f"Chủ đề nhóm `{genre or corridor_name}` không nằm trong `corridors` của các kênh `{mkt.upper()}` "
                f"đang active ({active_names}) — KHÔNG ghép ép vào kênh sẵn có để tránh loãng thuật toán; nên mở kênh mới riêng hoặc bỏ qua."
            ),
        }

    def _finalize_routing(chosen_ch: str, chosen_pil: str, base_reason: str) -> dict[str, str]:
        r_status = "READY"
        reason_out = base_reason
        if top_outlier and channels_dir is None:
            try:
                from channel_manager import audit_topic_for_channel

                top_url = str(top_outlier.get("url") or "")
                audit = audit_topic_for_channel(
                    chosen_ch,
                    top_title,
                    pillar=chosen_pil,
                    reference_url=top_url,
                )
                a_stat = audit.get("status", "OK")
                if a_stat == "BLOCKED_DUPLICATE":
                    r_status = "ALREADY_PRODUCED"
                    reason_out = f"[ĐÃ LÀM / TRÙNG CHỦ ĐỀ — BỎ QUA] {' | '.join(audit.get('reasons') or [])} ({base_reason})"
                elif a_stat == "BLOCKED_LOCAL_OR_POLICY":
                    r_status = "REJECTED_OFF_MARKET"
                    reason_out = f"[LOẠI — NỘI ĐỊA / LỆCH THỊ TRƯỜNG ĐÍCH] {' | '.join(audit.get('reasons') or [])}"
                elif a_stat == "BLOCKED_WRONG_CHANNEL":
                    r_status = "WRONG_CHANNEL"
                    reason_out = f"[SAI KÊNH -> {audit.get('suggested_channel')}] {' | '.join(audit.get('reasons') or [])}"
                else:
                    q_info = audit.get("pillar_quota") or {}
                    reason_out = (
                        f"{base_reason} | Kho kênh `{chosen_ch}`: {q_info.get('total_published', 0)} đã đăng / "
                        f"{q_info.get('total_rendered_pending', 0)} chờ đăng; trụ cột ưu tiên tiếp theo: `{q_info.get('recommended_next_pillar', chosen_pil)}`."
                    )
                    if audit.get("warnings"):
                        reason_out += f" Lưu ý: {audit['warnings'][0]}"
            except Exception:
                pass
        return {
            "recommended_channel": chosen_ch,
            "recommended_pillar": chosen_pil,
            "routing_status": r_status,
            "routing_reason": reason_out,
        }

    top_title = str((top_outlier or {}).get("title") or "")
    signal_parts = [
        top_title,
        corridor_name,
        genre,
        str(corridor_cfg.get("fit_reason") or ""),
        " ".join(corridor_cfg.get("queries") or []),
    ]
    signal_blob = " ".join(signal_parts).lower()

    if len(matching_active) == 1:
        chosen = matching_active[0]
        cfg = active_channels[chosen]
        pillars = cfg.get("content_pillars") or {}
        pillar = _pick_best_pillar(pillars, signal_blob)
        siblings = [c for c in sorted(active_channels.keys()) if c != chosen]
        excl_note = f" Loại trừ {', '.join(siblings)} để giữ mỗi kênh một trục nội dung thống nhất." if siblings else ""
        ch_label = cfg.get("channel_name") or chosen
        return _finalize_routing(
            chosen,
            pillar,
            (
                f"Khớp trực tiếp DNA kênh `{chosen}` ({ch_label}) qua hành lang `{corridor_name}` "
                f"(trụ cột `{pillar or 'chính'}`).{excl_note}"
            ),
        )

    # Multiple active channels share this corridor -> weight candidate title 3x over corridor background
    title_low = top_title.lower()
    meta_low = " ".join(signal_parts[1:]).lower()
    map_hits = sum(3 for tok in _MAP_ROUTING_MARKERS if tok in title_low) + sum(
        1 for tok in _MAP_ROUTING_MARKERS if tok in meta_low
    )
    collapse_hits = sum(3 for tok in _COLLAPSE_ROUTING_MARKERS if tok in title_low) + sum(
        1 for tok in _COLLAPSE_ROUTING_MARKERS if tok in meta_low
    )

    if "hokai_keizai_jp" in matching_active and "map_keizai_jp" in matching_active:
        if collapse_hits > map_hits:
            chosen = "hokai_keizai_jp"
            excluded = [c for c in matching_active if c != chosen]
            pillar = _pick_best_pillar(
                active_channels[chosen].get("content_pillars") or {},
                signal_blob,
                preferred_order=("org_collapse_mechanics", "macro_system_failure", "historical_econ_paradox"),
            )
            reason = (
                f"Trọng tâm phân tích sụp đổ tập đoàn/tổ chức/bong bóng tài chính (`collapse={collapse_hits}` vs `map={map_hits}`) "
                f"— hợp kênh `{chosen}` (trụ cột `{pillar}`); không đăng sang `{', '.join(excluded)}` (chuyên bản đồ địa kinh tế) để tránh loãng kênh."
            )
        else:
            chosen = "map_keizai_jp"
            excluded = [c for c in matching_active if c != chosen]
            pillar = _pick_best_pillar(
                active_channels[chosen].get("content_pillars") or {},
                signal_blob,
                preferred_order=("geo_map_wealth", "chokepoints_supply_chain", "economic_paradox_history"),
            )
            reason = (
                f"Trọng tâm bản đồ địa kinh tế, so sánh quốc gia/chuỗi cung ứng (`map={map_hits}` vs `collapse={collapse_hits}`) "
                f"— hợp kênh `{chosen}` (trụ cột `{pillar}`); không đăng sang `{', '.join(excluded)}` (chuyên giải phẫu sụp đổ tổ chức) để giữ chủ đề thống nhất."
            )
        return _finalize_routing(chosen, pillar, reason)

    chosen = sorted(matching_active)[0]
    pillars = active_channels[chosen].get("content_pillars") or {}
    pillar = _pick_best_pillar(pillars, signal_blob)
    excluded = [c for c in matching_active if c != chosen]
    return _finalize_routing(
        chosen,
        pillar,
        (
            f"Khớp hành lang `{corridor_name}` với kênh `{chosen}` (trụ cột `{pillar or 'chính'}`); "
            f"tách khỏi `{', '.join(excluded)}` để tránh trùng/loãng chủ đề."
        ),
    )


def run_cross_market_matchmaker(
    conn: sqlite3.Connection,
    target_market: str,
    corridors: list[str] | None = None,
    upload_window: str = "month",
    per_query_limit: int = 4,
    max_channel_probes: int = 2,
    max_subs: int = 350_000,
    youtube_api_key: str = "",
    refresh_cache: bool = False,
) -> dict[str, Any]:
    mkt = (target_market or "").strip().lower().split("-")[0]
    if mkt not in CROSS_MARKET_AFFINITY_SEEDS:
        supported = ", ".join(sorted(CROSS_MARKET_AFFINITY_SEEDS))
        raise ValueError(f"Unsupported matchmaker target '{target_market}'. Supported: {supported}")

    all_corridors = CROSS_MARKET_AFFINITY_SEEDS[mkt]
    if corridors:
        wanted = {c.strip() for c in corridors if c.strip()}
        selected = [c for c in all_corridors if c["corridor"] in wanted]
        if not selected:
            avail = ", ".join(c["corridor"] for c in all_corridors)
            raise ValueError(f"No matching corridors for {mkt}. Available: {avail}")
    else:
        selected = list(all_corridors)

    w = (upload_window or "month").strip().lower()
    if w not in UPLOAD_WINDOWS:
        w = "month"

    tgt_prof = get_market_profile(mkt)
    corridor_results: list[dict[str, Any]] = []

    for c_cfg in selected:
        src_mkt = c_cfg["source_market"]
        src_prof = get_market_profile(src_mkt)
        dedup: dict[str, dict[str, Any]] = {}
        for q in c_cfg["queries"]:
            disc = run_discover(
                conn,
                query=q,
                geo=src_prof["gl"],
                max_subs=max_subs,
                min_outlier=1.3,
                limit=per_query_limit,
                max_channel_probes=max_channel_probes,
                youtube_api_key=youtube_api_key,
                refresh_cache=refresh_cache,
                upload_window=w,
            )
            for item in disc.get("outliers") or []:
                vid = item.get("id")
                if not vid:
                    continue
                prev = dedup.get(vid)
                if prev is None or float(item.get("breakout_score") or 0) > float(prev.get("breakout_score") or 0):
                    dedup[vid] = {**item, "matched_query": q}

        outliers = sorted(
            dedup.values(),
            key=lambda x: (float(x.get("breakout_score") or 0), float(x.get("outlier_multiplier") or 0)),
            reverse=True,
        )

        top_out = outliers[0] if outliers else None
        audio_langs: list[str] = []
        target_already_dubbed = False
        if top_out:
            deep = inspect_video_deep(top_out["url"])
            audio_langs = deep.get("audio_languages") or []
            target_already_dubbed = mkt in {a.lower().split("-")[0] for a in audio_langs if a}
            top_out["audio_languages"] = audio_langs
            top_out["has_multi_lang_audio"] = bool(deep.get("has_multi_lang_audio"))

        tgt_hits = search_youtube_candidates(
            c_cfg["target_query"],
            limit=6,
            min_duration=60,
            max_duration=5400,
            youtube_api_key=youtube_api_key,
            region_code=tgt_prof["gl"],
            relevance_lang=mkt,
            upload_window="all",
        )

        peak_views = max([int(o.get("view_count") or 0) for o in outliers] or [0])
        median_src = int(top_out.get("channel_median_views") or peak_views or 10_000) if top_out else 10_000
        gap = score_target_market_gap(
            source_peak_views=peak_views,
            source_median_views=median_src,
            target_lang=mkt,
            target_query=c_cfg["target_query"],
            target_candidates=tgt_hits,
            source_audio_langs=audio_langs,
            genre=str(c_cfg.get("genre") or ""),
            source_text=f"{c_cfg.get('fit_reason', '')} {' '.join(c_cfg.get('queries') or [])}".strip(),
        )

        breakout_score = float(top_out.get("breakout_score") or 0.0) if top_out else 0.0
        arbitrage_score = float(gap.get("arbitrage_score") or 0.0)
        match_score = round(0.45 * breakout_score + 0.55 * arbitrage_score, 1) if top_out else round(0.35 * arbitrage_score, 1)
        routing = resolve_channel_routing(mkt, c_cfg, top_out)

        corridor_results.append(
            {
                "corridor": c_cfg["corridor"],
                "genre": str(c_cfg.get("genre") or gap.get("resolved_genre") or ""),
                "source_market": src_mkt,
                "target_market": mkt,
                "recommended_channel": routing["recommended_channel"],
                "recommended_pillar": routing["recommended_pillar"],
                "routing_status": routing.get("routing_status", "READY"),
                "routing_reason": routing["routing_reason"],
                "fit_reason": c_cfg["fit_reason"],
                "source_queries": list(c_cfg["queries"]),
                "target_query": c_cfg["target_query"],
                "outlier_count": len(outliers),
                "target_already_dubbed": target_already_dubbed,
                "audio_languages": audio_langs,
                "breakout_score": round(breakout_score, 1),
                "audience_fit_score": gap.get("audience_fit_score", 0.0),
                "audience_fit_tier": gap.get("audience_fit_tier", "UNKNOWN"),
                "false_vacuum_risk": bool(gap.get("false_vacuum_risk", False)),
                "arbitrage_score": arbitrage_score,
                "match_score": match_score,
                "gap_verdict": gap["verdict"],
                "high_view_competitors": gap["high_view_competitors"],
                "top_source_outlier": {
                    "title": top_out.get("title"),
                    "channel": top_out.get("channel"),
                    "channel_url": top_out.get("channel_url"),
                    "subs": top_out.get("subs"),
                    "view_count": top_out.get("view_count"),
                    "channel_median_views": top_out.get("channel_median_views"),
                    "outlier_multiplier": top_out.get("outlier_multiplier"),
                    "duration_sec": top_out.get("duration_sec"),
                    "url": top_out.get("url"),
                }
                if top_out
                else None,
                "top_outliers": outliers[:4],
            }
        )

    corridor_results.sort(key=lambda x: x["match_score"], reverse=True)
    return {
        "generated_at": _utcnow_iso(),
        "target_market": mkt,
        "target_label": tgt_prof["label"],
        "audience_psychology": tgt_prof.get("audience_psychology") or {},
        "upload_window": w,
        "upload_window_label": UPLOAD_WINDOWS[w]["label"],
        "winning_corridor": corridor_results[0]["corridor"] if corridor_results else "",
        "corridors": corridor_results,
    }


def render_matchmake_markdown(res: dict[str, Any]) -> str:
    psych = res.get("audience_psychology") or get_market_profile(res.get("target_market", "en")).get("audience_psychology") or {}
    pref_genres = ", ".join(f"`{g}`" for g in (psych.get("preferred_genres") or []))
    drivers = "; ".join(psych.get("psychological_drivers") or [])
    lines: list[str] = [
        f"# Cross-Market Channel Matchmaker — Target `{res.get('target_market', '').upper()}` ({res.get('target_label', '')})",
        "",
        f"- **Generated at:** `{res.get('generated_at', '')}`",
        f"- **Discovery Window:** `{res.get('upload_window_label', '')}` (`{res.get('upload_window', '')}`)",
        f"- **Winning Corridor:** `{res.get('winning_corridor', '')}`",
    ]
    if pref_genres:
        lines.append(f"- **Thể loại khán giả `{res.get('target_market', '').upper()}` ưa chuộng nhất:** {pref_genres}")
    if drivers:
        lines.append(f"- **Tâm lý & động lực xem chính:** {drivers}")
    lines.extend(
        [
            "",
            "| Corridor | Source | Target Channel | Gate | Target Query | Source Channel | Outlier | Dubbed to Target? | Psych Fit | Arbitrage | Match Score |",
            "|---|---|---|---|---|---|---:|---|---|---:|---:|",
        ]
    )
    for c in res.get("corridors") or []:
        top = c.get("top_source_outlier") or {}
        ch_name = str(top.get("channel") or "N/A").replace("|", "/")
        out_str = f"{top.get('outlier_multiplier', 0)}x" if top else "0x"
        fit_str = f"{c.get('audience_fit_tier', 'N/A')} ({c.get('audience_fit_score', 0)})"
        if c.get("false_vacuum_risk"):
            fit_str += "!"
        tgt_ch = str(c.get("recommended_channel") or "NEW_CHANNEL_OR_SKIP")
        r_stat = str(c.get("routing_status") or "READY")
        lines.append(
            f"| `{c['corridor']}` | `{c['source_market'].upper()}` | `{tgt_ch}` | `{r_stat}` | `{c['target_query']}` | "
            f"{ch_name} | {out_str} | {'YES (-25)' if c['target_already_dubbed'] else 'No'} | "
            f"{fit_str} | {c['arbitrage_score']} | **{c['match_score']}** |"
        )

    for c in res.get("corridors") or []:
        lines.extend(["", f"## {c['corridor']} (`{c['source_market'].upper()} → {c['target_market'].upper()}`)"])
        lines.append(
            f"- **Recommended Channel:** `{c.get('recommended_channel', 'NEW_CHANNEL_OR_SKIP')}` "
            f"(Pillar: `{c.get('recommended_pillar') or 'N/A'}` | Status: `{c.get('routing_status', 'READY')}`)"
        )
        if c.get("routing_reason"):
            lines.append(f"- **Routing Reason:** {c['routing_reason']}")
        lines.append(f"- **Fit Reason:** {c['fit_reason']}")
        top = c.get("top_source_outlier")
        if top:
            lines.append(
                f"- **Top Source Video:** [{top.get('title')}]({top.get('url')}) "
                f"(`{int(top.get('view_count') or 0):,}` views, `outlier={top.get('outlier_multiplier')}x`)"
            )
            lines.append(f"- **Source Channel URL:** {top.get('channel_url') or 'N/A'} (`subs={int(top.get('subs') or 0):,}`)")
        else:
            lines.append("- **Top Source Video:** No breakout outlier found in current window.")
    lines.append("")
    return "\n".join(lines)


def _print_matchmake_table(res: dict[str, Any]) -> None:
    tbl = Table(
        title=(
            f"Cross-Market Matchmaker -> {res.get('target_market', '').upper()} "
            f"[{res.get('upload_window_label', '')}] (Winner: {res.get('winning_corridor', '')})"
        )
    )
    tbl.add_column("Corridor", style="bold cyan")
    tbl.add_column("Src", justify="center")
    tbl.add_column("Target Channel", style="bold yellow")
    tbl.add_column("Gate", justify="center")
    tbl.add_column("Top Source Channel", max_width=22)
    tbl.add_column("Outlier", justify="right", style="bold green")
    tbl.add_column("Dubbed?", justify="center")
    tbl.add_column("Psych Fit", justify="center")
    tbl.add_column("Arb", justify="right")
    tbl.add_column("Match", justify="right", style="bold magenta")
    for c in res.get("corridors") or []:
        top = c.get("top_source_outlier") or {}
        fit_str = f"{c.get('audience_fit_tier', '?')} ({c.get('audience_fit_score', 0)})"
        if c.get("false_vacuum_risk"):
            fit_str += "!"
        tbl.add_row(
            c["corridor"],
            c["source_market"].upper(),
            str(c.get("recommended_channel") or "-"),
            str(c.get("routing_status") or "READY"),
            str(top.get("channel") or "None"),
            f"{top.get('outlier_multiplier', 0)}x" if top else "0x",
            "YES" if c["target_already_dubbed"] else "No",
            fit_str,
            f"{c['arbitrage_score']}",
            f"{c['match_score']}",
        )
    console.print(tbl)


# ---------------------------------------------------------------------------
# CLI Entrypoint
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Cross-Market YouTube Niche & Format Arbitrage Scanner + Skill Scaffolder"
    )
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite snapshot DB path")
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. discover
    p_disc = sub.add_parser("discover", help="Discover small-channel outlier videos in weekly/monthly windows")
    p_disc.add_argument("--query", default="", help="Niche search query")
    p_disc.add_argument(
        "--window",
        choices=["week", "month", "year", "all"],
        default="month",
        help="Upload recency window for source niche discovery (default: month = last 30 days; week = last 7 days)",
    )
    p_disc.add_argument("--from-trends", action="store_true", help="Pull seed query from Google Trends RSS")
    p_disc.add_argument("--geo", default="US", help="Country code for Google Trends / search region (default: US)")
    p_disc.add_argument("--channel-url", default="", help="Optional specific YouTube channel URL to baseline")
    p_disc.add_argument("--max-subs", type=int, default=200_000, help="Max subscriber count filter")
    p_disc.add_argument("--min-outlier", type=float, default=2.0, help="Minimum outlier multiplier")
    p_disc.add_argument("--min-duration", type=int, default=60, help="Min video duration in seconds")
    p_disc.add_argument("--max-duration", type=int, default=5400, help="Max video duration in seconds")
    p_disc.add_argument("--limit", type=int, default=10, help="Max search results")
    p_disc.add_argument("--max-channel-probes", type=int, default=8, help="Max distinct channels to baseline")
    p_disc.add_argument("--youtube-api-key", default="", help="Optional YouTube Data API v3 key")
    p_disc.add_argument("--refresh-cache", action="store_true", help="Bypass 72h channel baseline cache")
    p_disc.add_argument("--out", default="", help="Output JSON report path")

    # 2. audit
    p_aud = sub.add_parser("audit", help="Audit reup risk, clonability, and cross-market arbitrage gaps")
    p_aud.add_argument("--query", default="", help="Niche query in source market")
    p_aud.add_argument(
        "--window",
        choices=["week", "month", "year", "all"],
        default="month",
        help="Upload recency window for source niche discovery (default: month = last 30 days; week = last 7 days)",
    )
    p_aud.add_argument("--url", default="", help="Optional specific reference outlier YouTube URL")
    p_aud.add_argument("--source-market", default="en", help="Source market language code (default: en)")
    p_aud.add_argument("--target-markets", nargs="+", default=["vi", "ja", "es"], help="Target language codes")
    p_aud.add_argument(
        "--market-query",
        action="append",
        default=[],
        help='Localized search override in lang=query form (repeatable, e.g. --market-query vi="...")',
    )
    p_aud.add_argument("--limit-per-market", type=int, default=8, help="Candidates per target market")
    p_aud.add_argument("--max-subs", type=int, default=250_000, help="Max subscriber count when searching source")
    p_aud.add_argument("--youtube-api-key", default="", help="Optional YouTube Data API v3 key")
    p_aud.add_argument("--refresh-cache", action="store_true", help="Bypass 72h channel baseline cache")
    p_aud.add_argument("--out", default="", help="Output JSON path (also writes sibling .md report)")

    # 3. scaffold-skill
    p_scaf = sub.add_parser("scaffold-skill", help="Generate localized SKILL.md + references from an audit JSON")
    p_scaf.add_argument("--audit-json", required=True, help="Path to audit JSON file")
    p_scaf.add_argument("--target-market", default="", help="Target market code (defaults to winning_market)")
    p_scaf.add_argument("--skill-slug", default="", help="Custom skill directory/package slug")
    p_scaf.add_argument("--out-dir", default=str(DEFAULT_RUNS_DIR), help="Parent output directory")
    p_scaf.add_argument("--zip", action="store_true", help="Also build <skill-slug>.zip archive")
    p_scaf.add_argument(
        "--install-workspace-skill",
        action="store_true",
        help="Also install generated skill into .agents/skills/<skill-slug>/",
    )

    # 4. pipeline
    p_pipe = sub.add_parser("pipeline", help="End-to-end discover -> audit -> scaffold-skill pipeline")
    p_pipe.add_argument("--query", default="", help="Niche search query in source market")
    p_pipe.add_argument(
        "--window",
        choices=["week", "month", "year", "all"],
        default="month",
        help="Upload recency window for source niche discovery (default: month = last 30 days; week = last 7 days)",
    )
    p_pipe.add_argument("--url", default="", help="Optional specific reference outlier YouTube URL")
    p_pipe.add_argument("--source-market", default="en", help="Source market language code (default: en)")
    p_pipe.add_argument("--target-markets", nargs="+", default=["vi", "ja", "es"], help="Target language codes")
    p_pipe.add_argument("--market-query", action="append", default=[], help="Localized override lang=query")
    p_pipe.add_argument("--limit", type=int, default=8, help="Source candidates to probe")
    p_pipe.add_argument("--max-channel-probes", type=int, default=5, help="Max source channels to baseline")
    p_pipe.add_argument("--limit-per-market", type=int, default=8, help="Candidates per target market")
    p_pipe.add_argument("--max-subs", type=int, default=250_000, help="Max subscriber count filter")
    p_pipe.add_argument("--target-market", default="", help="Override winning market when scaffolding skill")
    p_pipe.add_argument("--skill-slug", default="", help="Run & skill slug")
    p_pipe.add_argument("--out-dir", default=str(DEFAULT_RUNS_DIR), help="Arbitrage runs root directory")
    p_pipe.add_argument("--youtube-api-key", default="", help="Optional YouTube Data API v3 key")
    p_pipe.add_argument("--refresh-cache", action="store_true", help="Bypass 72h channel baseline cache")
    p_pipe.add_argument("--zip", action="store_true", help="Also build <skill-slug>.zip archive")
    p_pipe.add_argument("--install-workspace-skill", action="store_true", help="Install into .agents/skills/")

    # 5. scan-market
    radar_markets = sorted(MARKET_NICHE_RADAR_PACKS.keys())
    p_scan = sub.add_parser(
        "scan-market",
        help=f"Multi-genre niche radar scan across markets ({', '.join(radar_markets)})",
    )
    p_scan.add_argument(
        "--market",
        required=True,
        choices=radar_markets,
        help=f"Target market radar pack ({', '.join(radar_markets)})",
    )
    p_scan.add_argument("--pillars", nargs="*", default=None, help="Optional subset of pillar keys")
    p_scan.add_argument(
        "--genres",
        nargs="*",
        default=None,
        help=f"Filter by genre(s): {', '.join(sorted(GENRE_TAXONOMY.keys()))}",
    )
    p_scan.add_argument(
        "--from-trends",
        action="store_true",
        help="Also inject a live Google Trends pillar for open-ended discovery beyond preset seeds",
    )
    p_scan.add_argument(
        "--list-genres",
        action="store_true",
        help="List all available genres & pillars for the chosen market and exit without network calls",
    )
    p_scan.add_argument(
        "--window",
        choices=["week", "month", "year", "all"],
        default="month",
        help="Upload recency window (default: month = last 30 days)",
    )
    p_scan.add_argument("--per-query-limit", type=int, default=5, help="Max candidates per seed query")
    p_scan.add_argument("--max-channel-probes", type=int, default=3, help="Max channel baselines per pillar")
    p_scan.add_argument("--max-subs", type=int, default=300_000, help="Max subscriber count filter")
    p_scan.add_argument("--min-outlier", type=float, default=1.3, help="Minimum outlier multiplier")
    p_scan.add_argument("--youtube-api-key", default="", help="Optional YouTube Data API v3 key")
    p_scan.add_argument("--refresh-cache", action="store_true", help="Bypass 72h channel baseline cache")
    p_scan.add_argument("--out", default="", help="Output JSON path (also writes sibling .md report)")

    # 6. matchmake
    mm_markets = sorted(CROSS_MARKET_AFFINITY_SEEDS.keys())
    p_mm = sub.add_parser(
        "matchmake",
        help=f"Hunt multi-genre foreign corridors suited for target market ({', '.join(mm_markets)})",
    )
    p_mm.add_argument(
        "--target-market",
        required=True,
        choices=mm_markets,
        help=f"Target market ({', '.join(mm_markets)})",
    )
    p_mm.add_argument("--corridors", nargs="*", default=None, help="Optional subset of corridor keys")
    p_mm.add_argument(
        "--window",
        choices=["week", "month", "year", "all"],
        default="month",
        help="Upload recency window (default: month = last 30 days)",
    )
    p_mm.add_argument("--per-query-limit", type=int, default=4, help="Max candidates per source query")
    p_mm.add_argument("--max-channel-probes", type=int, default=2, help="Max source channel baselines per corridor")
    p_mm.add_argument("--max-subs", type=int, default=350_000, help="Max subscriber count filter")
    p_mm.add_argument("--youtube-api-key", default="", help="Optional YouTube Data API v3 key")
    p_mm.add_argument("--refresh-cache", action="store_true", help="Bypass 72h channel baseline cache")
    p_mm.add_argument("--out", default="", help="Output JSON path (also writes sibling .md report)")

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    conn = init_db(Path(args.db))

    try:
        if args.command == "discover":
            if not args.query.strip() and not args.channel_url.strip() and not args.from_trends:
                parser.error("Provide --query, --channel-url, or --from-trends")
            res = run_discover(
                conn,
                query=args.query,
                from_trends=args.from_trends,
                geo=args.geo,
                channel_url=args.channel_url,
                max_subs=args.max_subs,
                min_outlier=args.min_outlier,
                min_duration=args.min_duration,
                max_duration=args.max_duration,
                limit=args.limit,
                max_channel_probes=args.max_channel_probes,
                youtube_api_key=args.youtube_api_key,
                refresh_cache=args.refresh_cache,
                upload_window=args.window,
            )
            _print_discover_table(res)
            if args.out:
                out_p = Path(args.out)
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
                console.print(f"[bold green]Saved discover report -> {out_p.resolve()}[/bold green]")
            return 0

        if args.command == "audit":
            if not args.query.strip() and not args.url.strip():
                parser.error("Provide --query or --url")
            mq_map = _parse_market_queries(args.market_query)
            audit = run_audit(
                conn,
                query=args.query,
                url=args.url,
                source_market=args.source_market,
                target_markets=args.target_markets,
                market_queries=mq_map,
                limit_per_market=args.limit_per_market,
                max_subs=args.max_subs,
                youtube_api_key=args.youtube_api_key,
                refresh_cache=args.refresh_cache,
                upload_window=args.window,
            )
            _print_audit_summary(audit)
            if args.out:
                out_json = Path(args.out)
                out_json.parent.mkdir(parents=True, exist_ok=True)
                out_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
                out_md = out_json.with_suffix(".md")
                out_md.write_text(render_audit_markdown(audit), encoding="utf-8")
                console.print(f"[bold green]Saved audit JSON -> {out_json.resolve()}[/bold green]")
                console.print(f"[bold green]Saved audit MD   -> {out_md.resolve()}[/bold green]")
            return 0

        if args.command == "scaffold-skill":
            audit_data = json.loads(Path(args.audit_json).read_text(encoding="utf-8"))
            res = scaffold_localized_skill(
                audit=audit_data,
                target_market=args.target_market or None,
                skill_slug=args.skill_slug,
                out_dir=Path(args.out_dir),
                zip_output=args.zip,
                install_workspace_skill=args.install_workspace_skill,
            )
            console.print(f"[bold green]Scaffolded skill -> {res['skill_md']}[/bold green]")
            if res.get("zip_path"):
                console.print(f"[bold green]Packaged zip     -> {res['zip_path']}[/bold green]")
            return 0

        if args.command == "pipeline":
            if not args.query.strip() and not args.url.strip():
                parser.error("Provide --query or --url")
            mq_map = _parse_market_queries(args.market_query)
            slug = slugify(args.skill_slug or args.query or "arbitrage-run", max_len=52)
            run_dir = Path(args.out_dir) / slug
            run_dir.mkdir(parents=True, exist_ok=True)

            selected_url = args.url.strip()
            disc_res: dict[str, Any] = {}
            if not selected_url:
                console.print(f"[bold cyan]1/3 Discovering outliers ({args.window}) for:[/bold cyan] {args.query}")
                disc_res = run_discover(
                    conn,
                    query=args.query,
                    max_subs=args.max_subs,
                    min_outlier=1.5,
                    limit=args.limit,
                    max_channel_probes=args.max_channel_probes,
                    youtube_api_key=args.youtube_api_key,
                    refresh_cache=args.refresh_cache,
                    upload_window=args.window,
                )
                _print_discover_table(disc_res)
                if disc_res.get("outliers"):
                    selected_url = disc_res["outliers"][0]["url"]

            console.print("[bold cyan]2/3 Auditing YPP Reup Risk & Cross-Market Gaps...[/bold cyan]")
            audit = run_audit(
                conn,
                query=args.query,
                url=selected_url,
                source_market=args.source_market,
                target_markets=args.target_markets,
                market_queries=mq_map,
                limit_per_market=args.limit_per_market,
                max_subs=args.max_subs,
                youtube_api_key=args.youtube_api_key,
                refresh_cache=args.refresh_cache,
                upload_window=args.window,
            )
            if disc_res.get("outliers"):
                audit["source_outliers"] = disc_res["outliers"][:8]
            _print_audit_summary(audit)

            report_json = run_dir / "arbitrage_report.json"
            report_md = run_dir / "arbitrage_report.md"
            report_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
            report_md.write_text(render_audit_markdown(audit), encoding="utf-8")

            console.print("[bold cyan]3/3 Scaffolding localized skill package...[/bold cyan]")
            scaf = scaffold_localized_skill(
                audit=audit,
                target_market=args.target_market or None,
                skill_slug=slug,
                out_dir=run_dir / "generated_skill",
                zip_output=args.zip,
                install_workspace_skill=args.install_workspace_skill,
            )

            record_arbitrage_run(
                conn,
                slug=slug,
                source_query=args.query or audit.get("source_query", ""),
                source_market=args.source_market,
                winning_market=scaf["target_market"],
                report_json_path=report_json,
                report_md_path=report_md,
            )

            console.print(f"[bold green]Pipeline complete -> {run_dir.resolve()}[/bold green]")
            console.print(f"  Report JSON : {report_json}")
            console.print(f"  Report MD   : {report_md}")
            console.print(f"  Skill MD    : {scaf['skill_md']}")
            if scaf.get("zip_path"):
                console.print(f"  Skill ZIP   : {scaf['zip_path']}")
            return 0

        if args.command == "scan-market":
            if args.list_genres:
                pack = MARKET_NICHE_RADAR_PACKS[args.market]
                prof = get_market_profile(args.market)
                psych = prof.get("audience_psychology") or {}
                panel_lines = [
                    f"[bold]Thể loại khán giả ưa chuộng nhất:[/bold] {', '.join(psych.get('preferred_genres') or [])}",
                    f"[bold]Thể loại kém hợp (cẩn trọng bẫy trống ảo):[/bold] {', '.join(psych.get('low_affinity_genres') or ['(không cố định)'])}",
                    f"[bold]Động lực tâm lý:[/bold] {'; '.join(psych.get('psychological_drivers') or [])}",
                    f"[bold]Bối cảnh xem:[/bold] {psych.get('viewing_context', '')}",
                    f"[bold]Cần tránh:[/bold] {'; '.join(psych.get('avoid_patterns') or [])}",
                ]
                console.print(Panel("\n".join(panel_lines), title=f"Audience Psychology Profile — {args.market.upper()} ({prof['label']})"))
                tbl = Table(title=f"Available Genres & Pillars for Market '{args.market.upper()}' ({len(pack)} pillars)")
                tbl.add_column("Pillar", style="bold cyan")
                tbl.add_column("Genre", style="green")
                tbl.add_column("Psych Fit", justify="center")
                tbl.add_column("Archetype", style="magenta")
                tbl.add_column("Label")
                for pk, pv in pack.items():
                    fit = score_audience_psychology_fit(target_lang=args.market, genre=str(pv.get("genre", "")))
                    tbl.add_row(
                        pk,
                        str(pv.get("genre", "")),
                        f"{fit['audience_fit_tier']} ({fit['audience_fit_score']})",
                        str(pv.get("archetype", "")),
                        str(pv.get("label", "")),
                    )
                console.print(tbl)
                return 0
            radar = run_market_radar(
                conn,
                market=args.market,
                pillars=args.pillars,
                genres=args.genres,
                from_trends=args.from_trends,
                upload_window=args.window,
                per_query_limit=args.per_query_limit,
                max_channel_probes_per_pillar=args.max_channel_probes,
                max_subs=args.max_subs,
                min_outlier=args.min_outlier,
                youtube_api_key=args.youtube_api_key,
                refresh_cache=args.refresh_cache,
            )
            _print_market_radar(radar)
            if args.out:
                out_json = Path(args.out)
                out_json.parent.mkdir(parents=True, exist_ok=True)
                out_json.write_text(json.dumps(radar, ensure_ascii=False, indent=2), encoding="utf-8")
                out_md = out_json.with_suffix(".md")
                out_md.write_text(render_market_radar_markdown(radar), encoding="utf-8")
                console.print(f"[bold green]Saved radar JSON -> {out_json.resolve()}[/bold green]")
                console.print(f"[bold green]Saved radar MD   -> {out_md.resolve()}[/bold green]")
            return 0

        if args.command == "matchmake":
            mm = run_cross_market_matchmaker(
                conn,
                target_market=args.target_market,
                corridors=args.corridors,
                upload_window=args.window,
                per_query_limit=args.per_query_limit,
                max_channel_probes=args.max_channel_probes,
                max_subs=args.max_subs,
                youtube_api_key=args.youtube_api_key,
                refresh_cache=args.refresh_cache,
            )
            _print_matchmake_table(mm)
            if args.out:
                out_json = Path(args.out)
                out_json.parent.mkdir(parents=True, exist_ok=True)
                out_json.write_text(json.dumps(mm, ensure_ascii=False, indent=2), encoding="utf-8")
                out_md = out_json.with_suffix(".md")
                out_md.write_text(render_matchmake_markdown(mm), encoding="utf-8")
                console.print(f"[bold green]Saved matchmake JSON -> {out_json.resolve()}[/bold green]")
                console.print(f"[bold green]Saved matchmake MD   -> {out_md.resolve()}[/bold green]")
            return 0

        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
