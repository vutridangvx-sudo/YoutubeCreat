#!/usr/bin/env python3
"""
Semantic Visual-Commentary Alignment & Shot-Grid Inspector (`visual_matcher.py`)
Solves automated video B-roll mismatch ("visuals unrelated to spoken commentary"):

Core Rules Enforced:
  1. Sentence-to-Scene 1:1 Decomposition: Every spoken sentence/beat maps to a dedicated `scene`
     with explicit `visual_intent` and `visual_verified` descriptions.
  2. Multi-Domain Bilingual Visual Anchor Rule: Maps Vietnamese narration & visual_intent concepts
     (military, economy, factories, EVs, real estate, semiconductors, education, heritage, cuisine...)
     to required visual concepts verified in `visual_verified` + source `manifest.json`.
  3. Brand & Country Contradiction Firewall: Reads real `manifest.json` titles/descriptions of source
     videos to block wrong-brand/wrong-country B-roll (e.g. showing BYD factory while claiming VinFast).
  4. Anti-Lazy-Drone & Shot-Density Gate: Blocks generic skyline/drone filler on concrete-object scenes,
     catches shot-overrun risk BEFORE render, and enforces `shot_grid` visual inspection coverage.
  5. Talking-Head Cap (<= 32% of scenes) & Visual Contact-Sheet + Pre-Render Verify-Sheet Builders.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import re
import subprocess
import textwrap
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
import numpy as np

WATERMARK_MANIFEST_MARKERS = (
    "shutterstock", "gettyimages", "getty images", "istock", "pond5",
    "storyblocks", "envato", "depositphotos", "alamy", "123rf", "dreamstime",
    "all footage", "all rights reserved", "are rights reserved", "stock footage",
    "buy footage", "mua footage", "bán footage", "liên hệ mua", "không watermark",
    "bản không logo", "preview watermark",
    "hoangtrinhland", "land go fly", "ikuxaniv", "top 10 ", "countdown timer",
)

NEGATIVE_VISUAL_TOPIC_PAIRS: tuple[dict[str, Any], ...] = (
    {
        "name": "Cấm ghép du thuyền/resort xa hoa vào cảnh đứt vốn/thất nghiệp/xuất khẩu gãy",
        "narration_triggers": ("đứt vốn", "mất việc", "thất nghiệp", "đóng cửa xưởng", "xưởng gỗ", "xuất khẩu đứt"),
        "forbidden_visual_any": ("du thuyền", "yacht", "luxury resort", "cruise ship", "nghỉ dưỡng hạng sang", "biển mây"),
    },
    {
        "name": "Cấm ghép máy khâu dệt may hoặc bánh xích xe tăng vào công nghiệp/độ êm ô tô",
        "narration_triggers": ("làm được ô tô", "công nghiệp ô tô", "độ êm ái", "hệ thống treo", "khung gầm ô tô", "hãng xe"),
        "forbidden_visual_any": ("máy khâu", "sewing machine", "dệt may", "garment worker", "may áo", "bánh xích xe tăng", "tank track", "military tank"),
    },
    {
        "name": "Cấm ghép nhà gỗ/biệt thự ven hồ kiểu Mỹ vào nhà ở xã hội & thuế đất Việt Nam",
        "narration_triggers": ("nhà ở xã hội", "1 triệu căn", "thuế đất 0,03%", "thuế bất động sản việt nam"),
        "forbidden_visual_any": ("suburban house usa", "american lake house", "biệt thự ven hồ mỹ", "nhà gỗ mỹ", "us mansion", "manhattan construction"),
    },
    {
        "name": "Cấm ghép TVC quảng cáo hân hoan vào đoạn cắt giảm nhân sự/khủng hoảng",
        "narration_triggers": ("cắt giảm nhân sự", "sa thải hàng chục nghìn", "đóng cửa nhà máy tại đức", "chật vật cắt giảm"),
        "forbidden_visual_any": ("only volkswagen can build", "tvc quảng cáo", "car commercial smile", "diễn viên cười tươi khoe xe"),
    },
    {
        "name": "Cấm ghép kho gạch graffiti châu Âu vào nhà máy Mê Linh Việt Nam",
        "narration_triggers": ("nhà máy mê linh", "xuân kiên", "bỏ hoang ở mê linh"),
        "forbidden_visual_any": ("varisse", "european red brick graffiti", "abandoned warehouse europe"),
    },
)
WATERMARK_PHONE_RE = re.compile(
    r"(?<!\d)(?:0[35789]\d{1,2}[\s.\-]?\d{3}[\s.\-]?\d{3,4}|\+84[\s.\-]?\d{8,10})(?!\d)"
)


def detect_persistent_center_watermark(frame_paths: list[Path]) -> dict[str, Any]:
    """
    Detects burned-in horizontal text/logo watermarks (e.g. '© all footage, are rights reserved 0915...')
    in moving video footage using temporal-median static-edge analysis (pure PIL + numpy).
    """
    valid = [p for p in frame_paths if p.exists()]
    if len(valid) < 4:
        return {"checked": False, "watermark_suspected": False, "reason": "insufficient_frames"}

    # Sample up to 10 evenly spaced frames
    step = max(1, len(valid) // 10)
    sampled = valid[::step][:10]
    arrs: list[np.ndarray] = []
    for fp in sampled:
        try:
            with Image.open(fp) as im:
                g = im.convert("L").resize((640, 360), Image.Resampling.BILINEAR)
                arrs.append(np.asarray(g, dtype=np.float32))
        except Exception:
            continue
    if len(arrs) < 4:
        return {"checked": False, "watermark_suspected": False, "reason": "load_failed"}

    stack = np.stack(arrs, axis=0)
    med = np.median(stack, axis=0)
    std = np.std(stack, axis=0)

    # Ignore top-left timestamp badge (y < 60, x < 220) when computing motion
    overall_motion = float(np.mean(std[60:, :]))
    if overall_motion < 5.5:
        return {
            "checked": True,
            "watermark_suspected": False,
            "overall_motion": round(overall_motion, 2),
            "reason": "low_motion_video",
        }

    gx = np.abs(np.diff(med, axis=1, prepend=med[:, :1]))
    gy = np.abs(np.diff(med, axis=0, prepend=med[:1, :]))
    grad = gx + gy

    # Burned-in text/marker stays sharp in temporal median yet has abnormally low temporal std
    std_thresh = min(11.0, 0.32 * overall_motion)
    static_edges = (grad > 24.0) & (std < std_thresh)

    # Scan center watermark zone (y = 22%..78%, x = 8%..92%) in 24px horizontal strips
    x0, x1 = int(640 * 0.08), int(640 * 0.92)
    y_start, y_end = int(360 * 0.22), int(360 * 0.78)
    best_density = 0.0
    best_span = 0.0
    best_y = 0
    for y in range(y_start, y_end - 24, 8):
        strip = static_edges[y : y + 24, x0:x1]
        density = float(np.mean(strip))
        col_hits = np.any(strip, axis=0)
        span = float(np.mean(col_hits))
        if density > best_density:
            best_density = density
            best_span = span
            best_y = y

    suspected = (best_density >= 0.028) and (best_span >= 0.28)
    return {
        "checked": True,
        "watermark_suspected": bool(suspected),
        "overall_motion": round(overall_motion, 2),
        "max_strip_density": round(best_density, 4),
        "max_span_ratio": round(best_span, 3),
        "band_y_px": best_y,
    }

# Military / OSINT anchors (preserved for conflict_osint)
CONCEPT_VISUAL_ANCHORS: list[dict[str, Any]] = [
    {
        "name": "fighter_jet_hangar",
        "narration_triggers": ["tiêm kích", "không quân anh", "giấu máy bay vào hầm", "chui xuống hầm"],
        "required_visual_any": [
            "tiêm kích", "máy bay chiến đấu", "chiến đấu cơ", "fighter", "jet", "typhoon",
            "f-35", "f-16", "hangar", "hầm", "vòm bê tông", "nhà chứa máy bay", "lưới", "drone",
        ],
        "forbidden_if_only": ["ngoại trưởng", "họp báo", "quốc hội"],
    },
    {
        "name": "uav_factory_production",
        "narration_triggers": ["đặt nhà máy", "dây chuyền", "khâu lắp ráp", "nhà xưởng", "di tản công nghiệp"],
        "required_visual_any": [
            "nhà máy", "xưởng", "lắp ráp", "dây chuyền", "kỹ sư", "sản xuất", "factory",
            "assembly", "uav", "drone", "hồ sơ hậu cần", "hud", "robot", "công nghiệp",
        ],
        "forbidden_if_only": ["họp báo moscow"],
    },
    {
        "name": "long_range_missile",
        "narration_triggers": ["tầm bắn của tên lửa", "tên lửa tầm xa", "tên lửa hành trình", "tên lửa đạn đạo"],
        "required_visual_any": [
            "tên lửa", "phóng", "missile", "launch", "tập kích", "radar", "hud", "tầm bắn",
        ],
        "forbidden_if_only": ["quốc hội", "ngoại trưởng"],
    },
    {
        "name": "armored_lynx_counter_uav",
        "narration_triggers": ["lynx kf41", "xe thiết giáp", "rheinmetall"],
        "required_visual_any": [
            "lynx", "kf41", "thiết giáp", "tháp pháo", "rheinmetall", "quang điện tử", "khóa mục tiêu",
        ],
        "forbidden_if_only": ["họp báo", "quốc hội"],
    },
    {
        "name": "parliament_budget_economy",
        "narration_triggers": ["quốc hội đức", "139,6 tỷ euro", "sản lượng công nghiệp đức", "tăng trưởng tới 54%"],
        "required_visual_any": [
            "quốc hội đức", "bundestag", "nghị sĩ", "ngân sách", "139,6", "54%", "10,8%", "hud", "kinh tế",
        ],
        "forbidden_if_only": [],
    },
    {
        "name": "diplomacy_moscow_nato",
        "narration_triggers": ["đối thoại với moscow", "đóng băng đối thoại"],
        "required_visual_any": [
            "moscow", "lavrov", "ngoại giao", "họp báo", "nato", "ba lan", "hud",
        ],
        "forbidden_if_only": [],
    },
    {
        "name": "archer_howitzer_mrsi",
        "narration_triggers": ["pháo tự hành archer", "nòng pháo", "liều phóng", "radar phản pháo", "sáu quả đạn"],
        "required_visual_any": [
            "archer", "pháo", "155mm", "nòng", "đạn", "quỹ đạo", "radar", "liều phóng", "khai hỏa", "volvo",
        ],
        "forbidden_if_only": ["họp báo", "quốc hội"],
    },
]

# Multi-domain bilingual visual anchors (Economy, Tech, Society, Current Affairs)
BILINGUAL_VISUAL_CONCEPTS: list[dict[str, Any]] = [
    {
        "name": "ev_and_auto_manufacturing",
        "triggers": ["ô tô điện", "xe điện", "hãng xe", "sản xuất ô tô", "vinfast", "vinaxuki", "xe hơi"],
        "required_visual_any": [
            "xe", "ô tô", "ev", "car", "auto", "automotive", "factory", "nhà máy", "robot",
            "lắp ráp", "hàn khung", "dây chuyền", "sạc", "charging", "showroom",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "factory_and_assembly",
        "triggers": ["nhà máy lắp ráp", "dây chuyền sản xuất", "công nghiệp chế tạo", "nhà xưởng", "gia công"],
        "required_visual_any": [
            "nhà máy", "xưởng", "dây chuyền", "lắp ráp", "robot", "công nhân", "kỹ sư",
            "factory", "assembly", "plant", "manufacturing", "automation", "fanuc", "smt", "pcb", "fab",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "semiconductor_chip_fab",
        "triggers": ["bán dẫn", "vi mạch", "con chip", "đúc chip", "phòng sạch", "wafer"],
        "required_visual_any": [
            "chip", "bán dẫn", "vi mạch", "phòng sạch", "clean room", "cleanroom", "fab",
            "semiconductor", "wafer", "pcb", "bo mạch", "intel", "smt", "kỹ sư",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "seaport_container_export",
        "triggers": ["cảng biển", "cảng container", "tàu hàng", "xuất nhập khẩu", "kim ngạch xuất khẩu"],
        "required_visual_any": [
            "cảng", "container", "tàu", "port", "terminal", "cargo", "ship", "vận tải", "logistics", "xuất khẩu",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "real_estate_land_plots",
        "triggers": ["phân lô", "đất nền", "5x20", "4x15", "lô đất", "bỏ hoang mọc cỏ"],
        "required_visual_any": [
            "đất", "phân lô", "lô đất", "cỏ", "bỏ hoang", "biệt thự", "dự án", "nhà",
            "land", "real estate", "ghost", "mansion", "plot", "đô thị",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "metro_urban_rail",
        "triggers": ["tàu điện metro", "tuyến metro", "đường sắt đô thị"],
        "required_visual_any": [
            "metro", "tàu điện", "ga tàu", "đường sắt", "train", "rail", "subway",
        ],
        "allow_kinetic_bypass": False,
    },
    {
        "name": "classroom_education_pisa",
        "triggers": ["học sinh", "lớp học", "điểm pisa", "trường học", "giảng đường"],
        "required_visual_any": [
            "lớp học", "học sinh", "sinh viên", "trường", "giáo dục", "bảng", "đại học",
            "classroom", "student", "school", "university", "education", "exam",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "temple_pagoda_confucian",
        "triggers": ["văn miếu", "chùa cổ", "chùa tháp", "khoa cử", "tiến sĩ", "đền cổ"],
        "required_visual_any": [
            "chùa", "văn miếu", "đền", "bia đá", "câu đối", "hoành phi", "tháp",
            "pagoda", "temple", "shrine", "wat", "palace", "heritage", "di sản",
        ],
        "allow_kinetic_bypass": False,
    },
    {
        "name": "cuisine_tet_chopsticks",
        "triggers": ["mâm cơm", "cầm đũa", "đôi đũa", "ẩm thực", "bún chả", "tô phở"],
        "required_visual_any": [
            "cơm", "đũa", "ẩm thực", "món ăn", "bún", "phở", "chợ", "bữa ăn",
            "food", "noodle", "meal", "chopstick", "street food", "kitchen",
        ],
        "allow_kinetic_bypass": False,
    },
    {
        "name": "parliament_assembly",
        "triggers": ["nghị trường quốc hội", "phiên họp quốc hội", "đại biểu quốc hội"],
        "required_visual_any": [
            "quốc hội", "nghị trường", "đại biểu", "parliament", "assembly", "congress", "hội trường",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "precision_screw_steel",
        "triggers": ["con ốc vít", "sắt thép", "thép ray", "luyện kim", "cơ khí chính xác"],
        "required_visual_any": [
            "ốc vít", "screw", "bolt", "cnc", "cơ khí", "máy", "robot", "hàn", "thép", "steel", "dây chuyền",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "construction_highrise",
        "triggers": ["công trường xây dựng", "cần cẩu tháp", "vật liệu xây dựng", "thi công dự án"],
        "required_visual_any": [
            "xây dựng", "thi công", "cần cẩu", "công trình", "chung cư", "cao ốc",
            "construction", "skyscraper", "crane", "building", "đô thị",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "banking_finance_market",
        "triggers": ["ngân hàng thương mại", "tài sản thế chấp", "sàn chứng khoán", "tín dụng"],
        "required_visual_any": [
            "ngân hàng", "bank", "tài chính", "finance", "chứng khoán", "stock", "trụ sở",
            "thế chấp", "bất động sản", "nhà", "tòa nhà", "cảng", "đô thị",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "hospital_healthcare",
        "triggers": ["bệnh viện", "phòng mổ", "y tế công", "bác sĩ"],
        "required_visual_any": [
            "bệnh viện", "bác sĩ", "y tế", "hospital", "doctor", "medical", "clinic",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "aviation_airport",
        "triggers": ["sân bay", "hàng không", "máy bay thương mại", "nhà ga hành khách"],
        "required_visual_any": [
            "sân bay", "máy bay", "hàng không", "airport", "flight", "aircraft", "terminal",
        ],
        "allow_kinetic_bypass": True,
    },
    {
        "name": "agriculture_rice_mekong",
        "triggers": ["nông nghiệp", "đồng lúa", "xuất khẩu gạo", "nông dân"],
        "required_visual_any": [
            "lúa", "nông nghiệp", "ruộng", "nông dân", "đồng bằng", "rice", "farm", "agriculture", "mekong",
        ],
        "allow_kinetic_bypass": True,
    },
]

# Concrete subjects that shouldn't be substituted solely with generic city drone/skyline shots (multi-market VI/JA/PL/DE/EN)
CONCRETE_OBJECT_TRIGGERS = (
    # Vietnamese
    "con ốc vít", "ốc vít", "lớp học", "học sinh", "tàu điện metro", "tuyến metro",
    "mâm cơm", "cầm đũa", "đôi đũa", "phòng sạch", "đúc chip", "dây chuyền lắp ráp",
    "nhà máy ô tô", "nghị trường quốc hội", "bệnh viện", "sân bay",
    "hóa đơn điện", "cửa hàng tiện lợi", "siêu thị", "bảng lương", "hợp đồng vay",
    # Japanese (household finance, retail, convenience stores, factories)
    "コンビニ", "冷凍弁当", "とれたて弁当", "レジ", "電子マネー", "請求書", "明細書",
    "通帳", "住宅ローン", "修繕積立金", "洗濯機", "冷蔵庫", "スーパー", "値札",
    # Polish (household utility bills, appliances, grocery receipts)
    "faktura", "rachunek za prąd", "opłata handlowa", "licznik", "paragon",
    "pralka", "lodówka", "przy kasie",
    # German (DACH household & retail traps)
    "stromrechnung", "kassenbon", "supermarkt", "waschmaschine", "kühlschrank", "mietvertrag",
)

GENERIC_AERIAL_MARKERS = (
    "flycam", "drone", "skyline", "đường chân trời", "toàn cảnh", "không ảnh",
    "from above", "aerial", "cityscape", "đại lộ",
    "空撮", "ドローン", "夜景空撮", "ビル群空撮",
    "lot z drona", "panorama miasta", "luftaufnahme", "drohnenaufnahme",
)

AUTO_EV_BRAND_TOKENS: dict[str, tuple[str, ...]] = {
    "vinfast": ("vinfast", "vingroup", "vf3", "vf5", "vf6", "vf7", "vf8", "vf9", "vfe34"),
    "vinaxuki": ("vinaxuki",),
    "byd": ("byd", "atto3", "atto 3", "yangwang"),
    "xiaomi": ("xiaomi", "su7"),
    "tesla": ("tesla", "gigafactory", "cybertruck"),
    "toyota": ("toyota",),
    "hyundai": ("hyundai",),
    "honda": ("honda",),
    "ford": ("ford",),
    "thaco": ("thaco",),
    "mercedes": ("mercedes",),
    "bmw": ("bmw",),
}

TECH_BRAND_TOKENS: dict[str, tuple[str, ...]] = {
    "intel": ("intel",),
    "tsmc": ("tsmc",),
    "samsung": ("samsung",),
    "apple": ("apple", "iphone", "ipad", "macbook"),
    "nvidia": ("nvidia",),
    "viettel": ("viettel",),
    "fpt": ("fpt",),
    "huawei": ("huawei",),
}

COUNTRY_MARKER_GROUPS: dict[str, tuple[str, ...]] = {
    "vietnam": ("việt nam", "vietnam", "hà nội", "hanoi", "tp.hcm", "sài gòn", "saigon", "hải phòng", "hội an", "ninh bình", "bắc ninh", "đăk lăk", "phú thọ", "vinhomes"),
    "china": ("trung quốc", "china", "chinese", "evergrande", "shenzhen", "beijing", "shanghai", "byd"),
    "korea": ("hàn quốc", "korea", "seoul", "ulsan", "busan"),
    "japan": ("nhật bản", "japan", "tokyo", "kyoto", "akihabara", "osaka"),
    "thailand": ("thái lan", "thailand", "bangkok", "chiang mai", "phuket"),
    "usa": ("hoa kỳ", "nước mỹ", "usa", "united states", "american", "california", "texas", "new york"),
    "singapore": ("singapore", "marina bay"),
    "india": ("ấn độ", "india", "kochi", "mumbai", "delhi"),
    "philippines": ("philippines", "davao", "manila"),
}

TALKING_HEAD_MARKERS = (
    "phát biểu", "họp báo", "nghị sĩ", "ngoại trưởng", "bộ trưởng", "phòng thu", "micro", "quốc hội",
)


_CJK_RE = re.compile(r"[\u3000-\u30ff\u4e00-\u9fff\uff00-\uffef]")
_HIST_YEAR_RE = re.compile(r"(?<!\d)(18\d{2}|19\d{2}|200[0-5])(?:年|s|\b)")
_HIST_ERA_PHRASES = (
    "独立当時", "戦後", "戦前", "高度経済成長", "バブル崩壊", "明治", "大正", "昭和", "平成初期",
    "thập niên 19", "thời kỳ độc lập", "những năm 19", "chiến tranh thế giới", "thế kỷ 19", "thế kỷ 20",
    "in the 1960s", "in the 1970s", "in the 1980s", "post-war",
)
_ARCHIVAL_VISUAL_HINTS = (
    "archival", "archive", "historical", "vintage", "monochrome", "black and white", "black & white",
    "sepia", "wikimedia", "public domain", "old photo", "classic photo", "newspaper", "dossier",
    "1950", "1960", "1965", "1970", "1980", "1990",
    "白黒", "モノクロ", "歴史写真", "当時写真", "アーカイブ", "公文書", "記録写真",
    "tư liệu lịch sử", "ảnh lưu trữ", "ảnh cũ", "báo cũ", "tài liệu", "đen trắng",
)
_MODERN_VISUAL_HINTS = (
    "4k", "8k", "drone", "ドローン", "空撮", "flycam", "timelapse", "gopro", "ultra hd", "uhd",
    "現代", "近代高層", "新幹線", "2020", "2021", "2022", "2023", "2024", "2025", "2026",
)


def _load_pil_font(size: int, bold: bool = False, text: str = "") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    project_fonts = Path(__file__).resolve().parent.parent / "assets" / "fonts"
    if text and re.search(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]", text):
        ko_candidates = (
            [
                str(project_fonts / "NotoSansKR-Bold.ttf"),
                r"C:\Windows\Fonts\malgunbd.ttf",
                r"C:\Windows\Fonts\malgun.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            ]
            if bold
            else [
                str(project_fonts / "NotoSansKR-Regular.ttf"),
                r"C:\Windows\Fonts\malgun.ttf",
                r"C:\Windows\Fonts\malgunbd.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            ]
        )
        for fp in ko_candidates:
            if Path(fp).exists():
                try:
                    return ImageFont.truetype(fp, size=size)
                except Exception:
                    continue
    if text and _CJK_RE.search(text):
        cjk_candidates = (
            [
                str(project_fonts / "NotoSansJP-Bold.ttf"),
                r"C:\Windows\Fonts\YuGothB.ttc",
                r"C:\Windows\Fonts\meiryob.ttc",
                r"C:\Windows\Fonts\YuGothM.ttc",
                r"C:\Windows\Fonts\msgothic.ttc",
                "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
                "/System/Library/Fonts/Hiragino Sans GB.ttc",
                "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
            ]
            if bold
            else [
                str(project_fonts / "NotoSansJP-Regular.ttf"),
                r"C:\Windows\Fonts\YuGothM.ttc",
                r"C:\Windows\Fonts\meiryo.ttc",
                r"C:\Windows\Fonts\YuGothR.ttc",
                r"C:\Windows\Fonts\msgothic.ttc",
                "/System/Library/Fonts/ヒラギノ角ゴシック W3.ttc",
                "/System/Library/Fonts/Hiragino Sans GB.ttc",
                "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            ]
        )
        for fp in cjk_candidates:
            if Path(fp).exists():
                try:
                    return ImageFont.truetype(fp, size=size)
                except Exception:
                    continue
    candidates = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf",
            r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\tahomabd.ttf",
            r"C:\Windows\Fonts\segoeui.ttf",
            str(project_fonts / "BeVietnamPro-Bold.ttf"),
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            r"C:\Windows\Fonts\segoeui.ttf",
            r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\tahoma.ttf",
            str(project_fonts / "BeVietnamPro-Regular.ttf"),
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _clip_label(text: str, max_chars: int = 62) -> str:
    s = re.sub(r"\s+", " ", (text or "").strip())
    return (s[: max_chars - 3] + "...") if len(s) > max_chars else s


def _anchor_matches_narration(anchor: str, narration: str, is_cjk: bool = False) -> bool:
    """
    Verifies that a shot's `spoken_anchor` actually appears in (or closely matches) the scene's `narration`.
    Prevents agents from writing fake/off-script `spoken_anchor` strings to bypass sync gates.
    """
    from vn_editorial import restore_display_symbols_for_subtitles

    def _norm(txt: str) -> str:
        s = re.sub(r"\[[^\]]+\]", " ", txt or "")
        s = restore_display_symbols_for_subtitles(s).casefold()
        s = re.sub(r"[^\w\s]", " ", s, flags=re.UNICODE)
        return re.sub(r"\s+", " ", s).strip()

    anc_clean = _norm(anchor)
    nar_clean = _norm(narration)
    if not anc_clean or not nar_clean:
        return False

    if is_cjk:
        anc_c = re.sub(r"\s+", "", anc_clean)
        nar_c = re.sub(r"\s+", "", nar_clean)
        if not anc_c:
            return False
        if len(anc_c) >= 3 and anc_c in nar_c:
            return True
        if len(anc_c) == 2 and anc_c in nar_c:
            return True
        # Ordered bigram / character coverage >= 70%
        if len(anc_c) >= 4:
            bigrams = [anc_c[i : i + 2] for i in range(len(anc_c) - 1)]
            hits = sum(1 for bg in bigrams if bg in nar_c)
            if hits / max(1, len(bigrams)) >= 0.70:
                return True
        return False

    if anc_clean in nar_clean:
        return True

    anc_words = anc_clean.split()
    nar_words = nar_clean.split()
    if len(anc_words) == 1:
        return anc_words[0] in nar_words

    # Ordered token match >= 70% (with minimum 2 matched words)
    nar_idx = 0
    matched = 0
    for w in anc_words:
        while nar_idx < len(nar_words) and nar_words[nar_idx] != w:
            nar_idx += 1
        if nar_idx < len(nar_words):
            matched += 1
            nar_idx += 1
    if matched >= 2 and (matched / len(anc_words)) >= 0.70:
        return True
    # Fallback unordered overlap >= 75% (handles minor punctuation/word adjustments)
    nar_set = set(nar_words)
    unordered = sum(1 for w in anc_words if w in nar_set)
    return unordered >= 2 and (unordered / len(anc_words)) >= 0.75


def _audit_historical_era_shot(
    sh: dict[str, Any],
    *,
    sid: str,
    sh_idx: int,
    narr_plain: str,
    shots_in_scene: int,
    mf: dict[str, Any],
    v_desc: str,
) -> str | None:
    """Blocks anachronisms: historical-year commentary paired with modern 4K/drone video footage."""
    from project_isolation import is_trusted_generated_manifest

    era_flag = str(sh.get("era_verified") or "").strip().lower()
    src_vid = str(sh.get("source_video_path") or "").strip()
    src_type_sh = str(sh.get("source_type") or "").strip().lower()
    if not src_vid or src_type_sh == "synthetic_card" or isinstance(sh.get("remotion"), dict):
        return None
    mf_src_type = str(mf.get("source_type") or "").strip().lower()
    if mf_src_type.startswith("archival_") or (mf_src_type.startswith("generated_") and is_trusted_generated_manifest(mf)[0]):
        return None

    anchor = (sh.get("spoken_anchor") or "").strip()
    target_speech = anchor if (shots_in_scene > 1 and anchor) else narr_plain
    if not target_speech:
        return None

    # Allow explicit present-day contrast anchors ("から約60年で", "現在", "今") when multi-shot
    if any(now_c in target_speech for now_c in ("現在", "今日", "2020年", "2023年", "2024年", "2025年", "bây giờ", "ngày nay")):
        if not _HIST_YEAR_RE.search(target_speech):
            return None

    m_yr = _HIST_YEAR_RE.search(target_speech)
    era_hit = m_yr.group(0) if m_yr else next((p for p in _HIST_ERA_PHRASES if p in target_speech.casefold()), "")
    if not era_hit:
        return None

    vis_mf_blob = f"{v_desc} {mf.get('title', '')} {mf.get('description', '')[:250]} {sh.get('loc_tag', '')}".casefold()
    modern_hit = next((h for h in _MODERN_VISUAL_HINTS if h in vis_mf_blob), "")

    if era_flag == "modern_contrast":
        return None
    if era_flag in ("archival", "historical"):
        # Do NOT let agent blindly bypass modern 4K/drone external video with `era_verified="archival"`
        if src_vid and modern_hit and not str(sh.get("source_image_path") or "").strip():
            return (
                f"CỜ `era_verified='{era_flag}'` MÂU THUẪN NGUỒN tại '{sid}' shot #{sh_idx}: "
                f"Nguồn video '{Path(src_vid).parent.name}' có dấu hiệu quay hiện đại ('{modern_hit}') trong khi thoại nhắc mốc '{era_hit}'. "
                f"Hãy đổi sang tư liệu lưu trữ thật hoặc chỉ đặt `era_verified: \"modern_contrast\"` nếu câu thoại thực sự đang đối chiếu hiện tại!"
            )
        return None

    if any(h in vis_mf_blob for h in _ARCHIVAL_VISUAL_HINTS):
        return None

    if modern_hit or src_vid:
        return (
            f"LỆCH THỜI ĐẠI (Historical Era Mismatch) tại '{sid}' shot #{sh_idx}: "
            f"Thoại nhắc mốc lịch sử ('{era_hit}') nhưng hình lại dùng B-roll hiện đại"
            + (f" ('{modern_hit}')" if modern_hit else "")
            + f" ['{v_desc[:60]}']. Hãy thay bằng ảnh/tư liệu lưu trữ (Wikimedia Commons PD / `source_image_path` + `era_verified: \"archival\"`), `dossier_highlight` hoặc `line_chart`!"
        )
    return None


def _read_source_manifest(source_video_path: str) -> dict[str, Any]:
    if not source_video_path:
        return {}
    p = Path(source_video_path)
    mf = p.parent / "manifest.json"
    if not mf.exists():
        return {}
    try:
        return json.loads(mf.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _detect_brands(text_low: str, group_map: dict[str, tuple[str, ...]]) -> set[str]:
    found: set[str] = set()
    for brand, kws in group_map.items():
        for kw in kws:
            if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", text_low, flags=re.UNICODE):
                found.add(brand)
                break
    return found


def _detect_countries(text_low: str) -> set[str]:
    found: set[str] = set()
    for ctry, kws in COUNTRY_MARKER_GROUPS.items():
        for kw in kws:
            if re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", text_low, flags=re.UNICODE):
                found.add(ctry)
                break
    return found


def _format_kinetic_summary(ko: dict[str, Any] | None) -> str:
    if not isinstance(ko, dict) or not ko:
        return ""
    from tactical_graphics import normalize_kinetic_overlay_spec

    n = normalize_kinetic_overlay_spec(ko)
    m = n["mode"]
    if m == "versus_split":
        return (
            f"[versus_split] {n.get('left_tag','')} {n.get('left_prefix','')}{n.get('left_val','')}{n.get('left_suffix','')} "
            f"vs {n.get('right_tag','')} {n.get('right_prefix','')}{n.get('right_val','')}{n.get('right_suffix','')}"
        )
    if m == "spec_counter":
        return f"[spec_counter] {n.get('label','')}: {n.get('prefix','')}{n.get('target_value','')}{n.get('suffix','')}"
    if m in ("reticle_stat", "vexr_stat"):
        val = n.get("display_text") or f"{n.get('prefix','')}{n.get('target_value','')}{n.get('suffix','')}"
        return f"[{m}] {val} | {n.get('label','')}"
    if m == "dossier_highlight":
        return f"[dossier_highlight] {n.get('kicker','')}: {n.get('highlight_line','')}"
    if m == "unit_grid":
        return f"[unit_grid] {n.get('active_count','')}/{n.get('total_count','')} {n.get('title','')}"
    if m == "flow_chain":
        return f"[flow_chain] {n.get('kicker','')}: {n.get('title','')}"
    if m == "dossier_profile":
        return f"[dossier_profile] {n.get('name','')} | {n.get('role','')}"
    if m == "timeline_bar":
        return f"[timeline_bar] {n.get('start_year','')}->{n.get('end_year','')} {n.get('headline','')}"
    return f"[{m}]"


def _audit_kinetic_overlay_shot(
    ko: dict[str, Any],
    sid: str,
    sh_idx: int,
    narr_plain: str,
    spoken_anchor: str,
    shots_in_scene: int,
    strict_numeric_match: bool = True,
) -> tuple[list[str], list[str]]:
    """
    Validates `kinetic_overlay` schema completeness (preventing fallback to 'NGÂN SÁCH QUỐC PHÒNG: 100,0')
    AND checks that metric numbers align with the scene's narration & spoken_anchor!
    """
    from tactical_graphics import normalize_kinetic_overlay_spec, undrawn_overlay_text
    from vn_editorial import restore_display_symbols_for_subtitles

    errs: list[str] = []
    warns: list[str] = []
    norm = normalize_kinetic_overlay_spec(ko)
    mode = norm["mode"]
    valid_modes = {
        "spec_counter", "dossier_highlight", "unit_grid", "versus_split",
        "reticle_stat", "target_circle", "salvo_arcs", "vexr_stat",
        "map_zoom", "chapter_card", "parchment_diagram",
        "bar_chart", "line_chart", "sankey_flow", "donut_breakdown",
        "flow_chain", "dossier_profile", "timeline_bar",
    }
    if mode not in valid_modes:
        errs.append(f"OVERLAY SAI CHẾ ĐỘ tại '{sid}' shot #{sh_idx}: mode='{mode}' không hợp lệ (chỉ hỗ trợ {sorted(valid_modes)}).")
        return errs, warns

    # 1. Required fields per mode (zero silent placeholder fallback!)
    if mode == "spec_counter":
        if not norm.get("label"):
            errs.append(f"OVERLAY THIẾU NHÃN tại '{sid}' shot #{sh_idx}: `spec_counter` bắt buộc khai báo `'label'` (cấm bỏ trống!).")
        if norm.get("target_value") is None:
            errs.append(f"OVERLAY THIẾU GIÁ TRỊ tại '{sid}' shot #{sh_idx}: `spec_counter` bắt buộc khai báo `'target_value'` (tránh rơi về 100,0!).")
    elif mode == "versus_split":
        missing_vs = [k for k in ("left_tag", "right_tag", "left_val", "right_val") if norm.get(k) in (None, "")]
        if missing_vs:
            errs.append(f"OVERLAY THIẾU TRƯỜNG tại '{sid}' shot #{sh_idx}: `versus_split` thiếu {missing_vs}.")
    elif mode in ("reticle_stat", "vexr_stat"):
        if not norm.get("display_text") and norm.get("target_value") is None:
            errs.append(f"OVERLAY THIẾU CHỈ SỐ tại '{sid}' shot #{sh_idx}: `{mode}` cần `'display_text'` hoặc `'target_value'`.")
    elif mode == "dossier_highlight":
        if not norm.get("highlight_line"):
            errs.append(f"OVERLAY THIẾU DÒNG NHẤN tại '{sid}' shot #{sh_idx}: `dossier_highlight` cần `'highlight_line'`.")
    elif mode == "flow_chain":
        if not norm.get("nodes"):
            errs.append(f"OVERLAY THIẾU NODE tại '{sid}' shot #{sh_idx}: `flow_chain` cần danh sách `'nodes'` khác rỗng.")
    elif mode == "dossier_profile":
        if not norm.get("name"):
            errs.append(f"OVERLAY THIẾU TÊN tại '{sid}' shot #{sh_idx}: `dossier_profile` bắt buộc khai báo `'name'`.")
    elif mode == "timeline_bar":
        if not norm.get("start_year") or not norm.get("end_year"):
            errs.append(f"OVERLAY THIẾU MỐC NĂM tại '{sid}' shot #{sh_idx}: `timeline_bar` cần `'start_year'` và `'end_year'`.")

    undrawn = undrawn_overlay_text(ko)
    if undrawn:
        warns.append(
            f"CHỮ KHÔNG LÊN HÌNH tại '{sid}' shot #{sh_idx}: `{mode}` không vẽ trường {undrawn}. "
            f"Chuyển nội dung sang `label`/`sublabel`/`title` hoặc xóa."
        )

    # 2. Enforce spoken_anchor on non-opening overlay shots in multi-shot scenes
    if shots_in_scene >= 2 and sh_idx >= 2 and not spoken_anchor.strip():
        errs.append(
            f"CHỈ SỐ KHÔNG KHÓA MỐC THOẠI tại '{sid}' shot #{sh_idx} ({_format_kinetic_summary(norm)}): "
            f"Shot có `kinetic_overlay` trong phân cảnh nhiều shot BẮT BUỘC phải gắn `'spoken_anchor'` "
            f"(4-8 từ đầu câu nói nhắc tới con số đó) để chỉ số hiện đúng mili-giây lời đọc!"
        )

    # 3. Verify overlay numeric metric actually appears in the scene's narration (not misplaced from another scene!)
    narr_norm = restore_display_symbols_for_subtitles(narr_plain).casefold()
    narr_digits_raw = re.findall(r"\d+(?:[.,]\d+)*", narr_norm)
    narr_num_floats: list[float] = []
    for ds in narr_digits_raw:
        try:
            # Handle Vietnamese thousand separator (175.099) vs decimal comma (1,91)
            if "," in ds and "." in ds:
                narr_num_floats.append(float(ds.replace(".", "").replace(",", ".")))
            elif "," in ds:
                narr_num_floats.append(float(ds.replace(",", ".")))
            elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", ds):
                narr_num_floats.append(float(ds.replace(".", "")))
            else:
                narr_num_floats.append(float(ds))
        except ValueError:
            pass

    ov_blob = " ".join(
        str(norm.get(k) or "") for k in ("display_text", "target_value", "left_val", "right_val", "active_count")
    )
    ov_nums = re.findall(r"\d+(?:[.,]\d+)*", ov_blob)
    salient_ov_nums = [x for x in ov_nums if len(re.sub(r"\D", "", x)) >= 2 or "," in x or "." in x]
    if salient_ov_nums and narr_num_floats:
        matched_any = False
        for tok in salient_ov_nums:
            # Direct substring match or numeric proximity (allows e.g. 148.773 <-> ~149, 5.259 <-> 5.26)
            if tok in narr_norm or tok.replace(".", ",") in narr_norm or tok.replace(",", ".") in narr_norm:
                matched_any = True
                break
            try:
                if "," in tok and "." in tok:
                    v = float(tok.replace(".", "").replace(",", "."))
                elif "," in tok:
                    v = float(tok.replace(",", "."))
                elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+", tok):
                    v = float(tok.replace(".", ""))
                else:
                    v = float(tok)
                for nf in narr_num_floats:
                    # Also handle 148.773 tỷ vs 149 nghìn tỷ (factor 1000) or 5.259 vs 5.26
                    for scale_f in (1.0, 1000.0, 0.001):
                        if abs(v * scale_f - nf) <= max(1.0, abs(nf) * 0.03):
                            matched_any = True
                            break
                    if matched_any:
                        break
            except ValueError:
                pass
            if matched_any:
                break
        if not matched_any:
            msg_num = (
                f"CHỈ SỐ LỆCH PHÂN CẢNH tại '{sid}' shot #{sh_idx}: overlay hiện {salient_ov_nums} "
                f"nhưng lời bình cảnh này chỉ có các số {narr_digits_raw[:8]}. Hãy kiểm tra lại đặt đúng cảnh chưa!"
            )
            if strict_numeric_match:
                errs.append(msg_num)
            else:
                warns.append(msg_num)

    return errs, warns


def _collect_inspected_timestamps(src_dir: Path) -> tuple[bool, list[float]]:
    """Returns `(has_dense_shot_grid, sorted_inspected_timestamps)`."""
    ts_list: list[float] = []
    sg_dir = src_dir / "shot_grid"
    has_shot_grid = False
    if sg_dir.exists():
        idx_file = sg_dir / "grid_index.json"
        if idx_file.exists():
            try:
                data = json.loads(idx_file.read_text(encoding="utf-8"))
                for fr in data.get("frames") or []:
                    if "timestamp_sec" in fr:
                        ts_list.append(float(fr["timestamp_sec"]))
            except Exception:
                pass
        for jpg in sg_dir.glob("ts_*s.jpg"):
            m = re.search(r"ts_(\d+(?:\.\d+)?)s", jpg.stem)
            if m:
                ts_list.append(float(m.group(1)))
        if ts_list:
            has_shot_grid = True

    fr_dir = src_dir / "frames"
    if fr_dir.exists():
        for jpg in fr_dir.glob("frame_*_*s.jpg"):
            m = re.search(r"_(\d+(?:\.\d+)?)s$", jpg.stem)
            if m:
                ts_list.append(float(m.group(1)))

    return has_shot_grid, sorted(set(ts_list))


def _collect_detected_scenes(src_dir: Path | None, mf: dict[str, Any]) -> list[dict[str, Any]]:
    if src_dir is not None:
        gi_path = src_dir / "shot_grid" / "grid_index.json"
        if gi_path.exists():
            try:
                gi = json.loads(gi_path.read_text(encoding="utf-8"))
                ds = gi.get("detected_scenes") or []
                if isinstance(ds, list) and ds:
                    return ds
            except Exception:
                pass
    sc = mf.get("scenes") or []
    return sc if isinstance(sc, list) else []


def _find_crossed_cut_boundaries(
    sh_st: float,
    sh_en: float,
    detected_scenes: list[dict[str, Any]],
    margin_sec: float = 0.45,
) -> list[float]:
    if not detected_scenes or sh_en - sh_st <= margin_sec * 2:
        return []
    lo = sh_st + margin_sec
    hi = sh_en - margin_sec
    cuts: list[float] = []
    for sc in detected_scenes:
        try:
            b = float(sc.get("end", 0.0))
        except (TypeError, ValueError):
            continue
        if lo < b < hi:
            cuts.append(round(b, 2))
    return sorted(set(cuts))


def _split_narration_by_shot_anchors(
    narration: str,
    shots: list[dict[str, Any]],
    is_cjk: bool = False,
) -> list[str]:
    """
    Maps each shot in a scene to its estimated spoken slice in `narration` using `spoken_anchor`
    positions monotonically. Falls back cleanly to proportional text slices when anchors are absent.
    """
    clean_narr = re.sub(r"\[[^\]]+\]", " ", (narration or "").strip())
    clean_narr = re.sub(r"\s+", " ", clean_narr).strip()
    n = len(shots)
    if n == 0:
        return []
    if n == 1 or not clean_narr:
        return [clean_narr] * n

    narr_low = clean_narr.casefold()
    starts: list[int | None] = [None] * n
    starts[0] = 0
    cursor = 0
    for idx in range(1, n):
        anc = re.sub(r"\[[^\]]+\]", " ", str(shots[idx].get("spoken_anchor") or "")).strip()
        anc = re.sub(r"\s+", " ", anc)
        if not anc:
            continue
        anc_low = anc.casefold()
        hit = narr_low.find(anc_low, cursor)
        if hit < 0:
            # Try shorter prefix (first 3 words or 6 CJK chars)
            short_anc = anc_low[:8] if is_cjk else " ".join(anc_low.split()[:3])
            if len(short_anc) >= 3:
                hit = narr_low.find(short_anc, cursor)
        if hit > cursor:
            starts[idx] = hit
            cursor = hit + 1

    # Fill missing positions proportionally between known anchors
    known = [(i, pos) for i, pos in enumerate(starts) if pos is not None]
    known.append((n, len(clean_narr)))
    for k_i in range(len(known) - 1):
        i0, p0 = known[k_i]
        i1, p1 = known[k_i + 1]
        span_slots = i1 - i0
        if span_slots > 1:
            for j in range(1, span_slots):
                starts[i0 + j] = p0 + int(round((p1 - p0) * (j / span_slots)))

    slices: list[str] = []
    for idx in range(n):
        p_st = starts[idx] if starts[idx] is not None else 0
        p_en = starts[idx + 1] if idx + 1 < n and starts[idx + 1] is not None else len(clean_narr)
        p_en = max(p_st, p_en)
        slices.append(clean_narr[p_st:p_en].strip())
    return slices


def _probe_video_dimensions(video_path: Path) -> tuple[int, int] | None:
    """Return (width, height) of first video stream using ffprobe, or None on error."""
    try:
        res = subprocess.run(
            [
                "ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=8,
        )
        raw = (res.stdout or "").strip().splitlines()[0]
        w_s, h_s = raw.split("x", 1)
        return int(w_s), int(h_s)
    except Exception:
        return None


def compute_plan_shots_hash(plan: dict[str, Any]) -> str:
    """Compute a deterministic 16-char hash of all shot selections, trims, overlays, and anchors."""
    canonical: list[dict[str, Any]] = []
    for s_idx, sc in enumerate(plan.get("scenes") or [], 1):
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        for sh in sc.get("shots") or []:
            canonical.append(
                {
                    "scene_id": sid,
                    "source_video_path": str(sh.get("source_video_path") or "").strip(),
                    "source_image_path": str(sh.get("source_image_path") or "").strip(),
                    "start": round(float(sh.get("start", 0.0)), 3),
                    "end": round(float(sh.get("end", 0.0)), 3),
                    "duration_sec": round(float(sh["duration_sec"]), 3) if sh.get("duration_sec") is not None else None,
                    "crop_expr": str(sh.get("crop_expr") or "").strip(),
                    "camera_motion": str(sh.get("camera_motion") or "").strip(),
                    "kinetic_overlay": sh.get("kinetic_overlay"),
                    "remotion": sh.get("remotion"),
                    "visual_layer": sh.get("visual_layer"),
                    "spoken_anchor": str(sh.get("spoken_anchor") or "").strip(),
                }
            )
    payload = json.dumps(canonical, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def validate_blind_qa_verdict(
    plan: dict[str, Any],
    plan_path: Path,
    *,
    require_file: bool = True,
) -> dict[str, Any]:
    """
    Validate `verify_sheets/blind_verify_manifest.json` freshness and
    `verify_sheets/blind_qa_verdict.json` completeness/status against current shots.
    """
    total_shots = sum(len(sc.get("shots") or []) for sc in (plan.get("scenes") or []))
    current_hash = compute_plan_shots_hash(plan)
    verify_dir = plan_path.parent / "verify_sheets"
    manifest_file = verify_dir / "blind_verify_manifest.json"
    verdict_file = verify_dir / "blind_qa_verdict.json"
    violations: list[str] = []

    manifest_hash = ""
    if manifest_file.exists():
        try:
            m_raw = json.loads(manifest_file.read_text(encoding="utf-8"))
            if isinstance(m_raw, dict):
                manifest_hash = str(m_raw.get("plan_shots_hash") or "").strip()
                if manifest_hash and manifest_hash != current_hash:
                    violations.append(
                        "VERIFY SHEET CŨ (STALE): script_plan.json đã thay đổi sau lần render "
                        "blind_verify_sheet gần nhất — chạy lại render-verify-sheet --blind và chấm lại!"
                    )
        except Exception as exc:
            violations.append(f"MANIFEST BLIND VERIFY HỎNG JSON (`{manifest_file.name}`): {exc}")

    if not verdict_file.exists():
        if require_file:
            violations.append(
                "THIẾU BIÊN BẢN KIỂM TOÁN MÙ ĐỘC LẬP (`verify_sheets/blind_qa_verdict.json`) — "
                "bắt buộc chạy `render-verify-sheet --blind` và giao Subagent `research` độc lập chấm từng shot!"
            )
    else:
        try:
            v_raw = json.loads(verdict_file.read_text(encoding="utf-8"))
            v_items = v_raw.get("shots") if isinstance(v_raw, dict) else (v_raw if isinstance(v_raw, list) else [])
            valid_items = [it for it in (v_items or []) if isinstance(it, dict)]
            if len(valid_items) != total_shots:
                violations.append(
                    f"BIÊN BẢN BLIND QA LỆCH SỐ LƯỢNG SHOT: `blind_qa_verdict.json` có {len(valid_items)} mục "
                    f"nhưng `script_plan.json` có {total_shots} shot — bắt buộc chấm lại đủ 100% shot!"
                )
            if isinstance(v_raw, dict):
                v_hash = str(v_raw.get("plan_shots_hash") or "").strip()
                if v_hash and v_hash != current_hash:
                    violations.append(
                        "BIÊN BẢN BLIND QA CŨ (STALE): plan_shots_hash không khớp script_plan.json hiện tại — "
                        "bắt buộc render-verify-sheet --blind và chấm lại!"
                    )
                elif manifest_hash and not v_hash:
                    violations.append(
                        "BIÊN BẢN BLIND QA CŨ (STALE): `blind_qa_verdict.json` thiếu `plan_shots_hash` "
                        "để đối khớp với `blind_verify_manifest.json` — bắt buộc chấm lại theo sheet mới nhất!"
                    )
            for item in valid_items:
                v_status = str(item.get("verdict") or "").strip().upper()
                if v_status != "PASS":
                    v_sid = item.get("shot_id") or (
                        f"{item.get('scene_id')}:Shot #{item.get('shot_num', '?')}"
                        if item.get("scene_id")
                        else f"Shot #{item.get('shot_num', '?')}"
                    )
                    v_reason = str(item.get("reason") or "Lệch hình–thoại").strip()
                    violations.append(f"BLIND QA FAILED tại '{v_sid}': {v_reason}")
        except Exception as exc:
            violations.append(f"BIÊN BẢN BLIND QA HỎNG JSON (`{verdict_file.name}`): {exc}")

    return {
        "passed": len(violations) == 0,
        "violations": violations,
        "reason": "; ".join(violations),
        "plan_shots_hash": current_hash,
        "total_shots": total_shots,
    }


_HTML_FILE_IMG_RE = re.compile(r"file:///[^\s\"'()<>]+?\.(?:jpg|jpeg|png|webp)", re.IGNORECASE)
_HTML_DATA_IMG_RE = re.compile(r"data:image/[a-zA-Z0-9+.\-]+;base64,([A-Za-z0-9+/=]{64,260})")


def _extract_shot_still_and_template(
    sh: dict[str, Any],
    src_dir: Path | None,
    mf: dict[str, Any],
) -> tuple[set[str], str]:
    """
    Returns `(underlying_image_keys, template_name)` for a shot so Short anti-repetition guard
    can catch duplicate embedded background photos and overused schematic templates.
    """
    photo_keys: set[str] = set()
    b64_keys: set[str] = set()
    template_name = str(mf.get("template") or "").strip().casefold()

    def _add_path_val(val: Any) -> None:
        if isinstance(val, str) and val.strip():
            s = val.strip()
            if s.startswith("data:image/"):
                m_b = _HTML_DATA_IMG_RE.search(s)
                if m_b:
                    h = hashlib.sha256(m_b.group(1).encode("ascii", errors="ignore")).hexdigest()[:16]
                    b64_keys.add(f"b64:{h}")
            else:
                clean_s = s.split("?")[0]
                if clean_s.lower().startswith("file:///"):
                    clean_s = clean_s[8:]
                p_obj = Path(clean_s)
                name = p_obj.name.casefold()
                if re.search(r"\.(?:jpg|jpeg|png|webp)$", name):
                    if p_obj.exists() and p_obj.is_file():
                        try:
                            digest = hashlib.sha256(p_obj.read_bytes()).hexdigest()[:16]
                            photo_keys.add(f"photo_sha:{digest}({p_obj.parent.name}/{name})")
                            return
                        except Exception:
                            pass
                    if name in ("photo.jpg", "photo.jpeg", "photo.png", "photo.webp", "image.jpg", "image.png") and p_obj.parent.name:
                        photo_keys.add(f"photo:{p_obj.parent.name.casefold()}/{name}")
                    else:
                        photo_keys.add(f"photo:{name}")
        elif isinstance(val, dict):
            for k in ("local_path", "image_path", "path", "source_id", "url"):
                v = val.get(k)
                if isinstance(v, str) and v.strip():
                    if k == "source_id":
                        photo_keys.add(f"photo_id:{v.strip().casefold()}")
                    else:
                        _add_path_val(v)
                    break

    _add_path_val(sh.get("source_image_path"))
    for mk in ("embedded_photo", "image_path", "source_image", "bg_image", "photo_path"):
        _add_path_val(mf.get(mk))

    if src_dir is not None and src_dir.exists():
        pr_p = src_dir / "props.json"
        if pr_p.exists():
            try:
                pr = json.loads(pr_p.read_text(encoding="utf-8"))
                if isinstance(pr, dict):
                    if not template_name and pr.get("template"):
                        template_name = str(pr.get("template")).strip().casefold()
                    for pk in ("image_path", "bg_image", "photo_path", "source_image"):
                        _add_path_val(pr.get(pk))
                    inner = pr.get("props")
                    if isinstance(inner, dict):
                        if not template_name and inner.get("template"):
                            template_name = str(inner.get("template")).strip().casefold()
                        for pk in ("image_path", "bg_image", "photo_path", "source_image"):
                            _add_path_val(inner.get(pk))
            except Exception:
                pass

        ch_p = src_dir / "composition.html"
        if ch_p.exists():
            try:
                html_txt = ch_p.read_text(encoding="utf-8", errors="ignore")
                for m_f in _HTML_FILE_IMG_RE.findall(html_txt):
                    _add_path_val(m_f)
                for m_d in _HTML_DATA_IMG_RE.findall(html_txt):
                    h = hashlib.sha256(m_d.encode("ascii", errors="ignore")).hexdigest()[:16]
                    b64_keys.add(f"b64:{h}")
                if not template_name:
                    html_low = html_txt[:12000].casefold()
                    if "material_cutaway" in html_low or "cutaway-slab" in html_low:
                        template_name = "material_cutaway"
                    elif "hatsumei_short_punch" in html_low:
                        template_name = "hatsumei_short_punch"
                    elif "hatsumei_archival_story" in html_low:
                        template_name = "hatsumei_archival_story"
            except Exception:
                pass

    return (photo_keys if photo_keys else b64_keys), template_name


def _inspect_short_frame_signature(src_dir: Path | None) -> tuple[bool, np.ndarray | None, float]:
    """
    Inspects the midpoint `shot_grid/ts_*.jpg` frame of a generated Short clip to determine:
      - `is_light_paper`: True when >=48% of the frame is bright low-saturation off-white paper (`#F7F5F0` / `#FFFFFF`).
      - `upper_dhash`: 64-bit horizontal gradient dHash of the upper background band (`y=0.06..0.42`).
      - `upper_gx`: Mean horizontal pixel gradient in that upper band (filters out flat gradient headers).
    """
    if src_dir is None or not src_dir.exists():
        return False, None, 0.0
    sg = src_dir / "shot_grid"
    if not sg.exists():
        return False, None, 0.0
    jpgs = sorted(sg.glob("ts_*.jpg"))
    if not jpgs:
        return False, None, 0.0
    fp = jpgs[len(jpgs) // 2]
    try:
        with Image.open(fp) as im:
            rgb_small = np.asarray(im.convert("RGB").resize((64, 114), Image.Resampling.BILINEAR), dtype=np.float32)
            bright = (rgb_small[:, :, 0] > 212) & (rgb_small[:, :, 1] > 210) & (rgb_small[:, :, 2] > 202)
            low_sat = (np.max(rgb_small, axis=2) - np.min(rgb_small, axis=2)) < 25
            is_light = float(np.mean(bright & low_sat)) >= 0.48

            g = im.convert("L")
            w, h = g.size
            crop = g.crop((int(w * 0.08), int(h * 0.06), int(w * 0.92), int(h * 0.42)))
            arr_full = np.asarray(crop, dtype=np.float32)
            gx = float(np.mean(np.abs(np.diff(arr_full, axis=1))))
            r = np.asarray(crop.resize((9, 8), Image.Resampling.BILINEAR), dtype=np.float32)
            bits = (r[:, 1:] > r[:, :-1]).flatten()
            return is_light, bits, gx
    except Exception:
        return False, None, 0.0


def audit_short_visual_anti_repetition(
    plan: dict[str, Any],
    *,
    manifest_cache: dict[str, dict[str, Any]] | None = None,
    aba_pingpong_events: list[str] | None = None,
) -> dict[str, Any]:
    """
    Deterministic Zero-Repetition Visual Guard for `short_9x16`:
      1. Blocks slicing/reusing any generated graphic/card clip (`generated_*`) across >1 shot.
      2. Blocks A->B->A ping-pong and excessive/close-range reuse of real B-roll in Shorts.
      3. Blocks reusing any underlying still image (`source_image_path`, `props.json`, `manifest.json`, `composition.html`) >1 time.
      4. Blocks template stamp-out (`material_cutaway` >1, any single card template >4, consecutive light-paper schematics >=2, or light-paper saturation >28%).
      5. Blocks baked-in duplicate background photos across generated cards via upper-band perceptual dHash.
    """
    from project_isolation import is_trusted_generated_manifest

    violations: list[str] = []
    warnings: list[str] = []
    mf_map = manifest_cache if manifest_cache is not None else {}

    gen_clip_shots: dict[str, list[str]] = {}
    broll_clip_shots: dict[str, list[tuple[int, str, float, float]]] = {}
    still_image_shots: dict[str, list[str]] = {}
    template_counts: dict[str, list[str]] = {}
    light_card_flags: list[tuple[int, str, bool]] = []
    perceptual_bg_records: list[tuple[int, str, str, np.ndarray, float]] = []

    g_idx = 0
    for s_idx, sc in enumerate(plan.get("scenes") or [], 1):
        sid = str(sc.get("scene_id") or f"scene_{s_idx:02d}")
        for sh_idx, sh in enumerate(sc.get("shots") or [], 1):
            g_idx += 1
            shot_ref = f"{sid}#{sh_idx}(G{g_idx:02d})"
            svp = str(sh.get("source_video_path") or "").strip()
            src_dir = Path(svp).parent if svp else None
            src_name = src_dir.name if src_dir else f"inline_{g_idx:02d}"
            mf = mf_map.get(svp) if svp in mf_map else _read_source_manifest(svp)
            src_type = str(mf.get("source_type") or "").strip().lower()
            is_self_gen = (
                bool(src_type.startswith("generated_") and is_trusted_generated_manifest(mf)[0])
                or (not svp and isinstance(sh.get("remotion"), dict))
            )

            if svp:
                norm_svp = str(Path(svp).resolve()).casefold() if Path(svp).exists() else svp.casefold()
                if is_self_gen:
                    gen_clip_shots.setdefault(src_name, []).append(shot_ref)
                else:
                    st_f = float(sh.get("start", 0.0))
                    en_f = float(sh.get("end", st_f))
                    broll_clip_shots.setdefault(norm_svp, []).append((g_idx, f"{shot_ref}:{src_name}", st_f, en_f))

            img_keys, tpl_name = _extract_shot_still_and_template(sh, src_dir, mf)
            for ik in img_keys:
                still_image_shots.setdefault(ik, []).append(shot_ref)
            if tpl_name:
                template_counts.setdefault(tpl_name, []).append(shot_ref)

            is_light = tpl_name in ("material_cutaway", "flow_2d", "layer_stack")
            dhash_bits: np.ndarray | None = None
            upper_gx = 0.0
            if is_self_gen and src_dir is not None:
                fr_light, dhash_bits, upper_gx = _inspect_short_frame_signature(src_dir)
                is_light = is_light or fr_light
                if not is_light and dhash_bits is not None and upper_gx >= 3.6:
                    perceptual_bg_records.append((g_idx, shot_ref, src_name, dhash_bits, upper_gx))
            light_card_flags.append((g_idx, shot_ref, is_light))

    total_shots = g_idx

    # 1. Block multi-sliced generated graphic/card clips in Shorts
    for g_name, refs in gen_clip_shots.items():
        if len(refs) > 1:
            violations.append(
                f"LẶP ĐỒ HỌA SHORT (`SHORT_GEN_CLIP_REUSE`): Clip đồ họa '{g_name}' bị cắt lặp lại {len(refs)} lần tại {refs}. "
                f"Trong Short 9:16, mỗi shot đồ họa phải là 1 sơ đồ/chuyển động riêng biệt (tối đa 1 shot/clip đồ họa)!"
            )

    # 2. Block A->B->A ping-pong & over-sliced real B-roll in Shorts
    if aba_pingpong_events:
        violations.append(
            f"NHẢY CẢNH BÓNG BÀN TRONG SHORT (`SHORT_ABA_PINGPONG`): Phát hiện đổi qua lại A->B->A giữa cùng nguồn video ({'; '.join(aba_pingpong_events[:3])}). "
            f"Hãy dùng mỗi shot 1 nguồn/góc máy độc lập!"
        )
    for _, b_recs in broll_clip_shots.items():
        if len(b_recs) > 2:
            b_label = b_recs[0][1].split(":")[-1]
            violations.append(
                f"LẶP NGUỒN B-ROLL QUÁ 2 LẦN TRONG SHORT (`SHORT_BROLL_REUSE`): Nguồn '{b_label}' xuất hiện {len(b_recs)} lần "
                f"({[r[1].split(':')[0] for r in b_recs]}). Short 9:16 tối đa 2 cảnh hoàn toàn khác nhau từ 1 video dài (khuyến nghị 1 shot/nguồn)!"
            )
        elif len(b_recs) == 2:
            (idx_a, ref_a, st_a, en_a), (idx_b, ref_b, st_b, en_b) = b_recs
            mid_gap = abs(((st_a + en_a) / 2.0) - ((st_b + en_b) / 2.0))
            if abs(idx_b - idx_a) < 3 or mid_gap < 10.0:
                violations.append(
                    f"LẶP GÓC QUAY B-ROLL GẦN NHAU TRONG SHORT (`SHORT_BROLL_CLOSE_REUSE`): '{ref_a}' [{st_a:.1f}-{en_a:.1f}s] và '{ref_b}' [{st_b:.1f}-{en_b:.1f}s] "
                    f"cách nhau chỉ {abs(idx_b - idx_a)} shot / {mid_gap:.1f}s trong video gốc. Phải cách >=3 shot và >=10s sang cảnh quay khác hẳn (hoặc đổi nguồn mới)!"
                )

    # 3. Block underlying still-image reuse across multiple shots in a Short
    for ik, refs in still_image_shots.items():
        if len(refs) > 1:
            violations.append(
                f"TÁI SỬ DỤNG ẢNH TĨNH TRONG SHORT (`SHORT_STILL_IMAGE_REUSE`): Ảnh nền '{ik}' bị lặp lại {len(refs)} lần tại {refs}. "
                f"Mỗi ảnh tư liệu/ảnh nền trong Short 9:16 chỉ được xuất hiện ĐÚNG 1 LẦN!"
            )

    # 4. Block template monotony & consecutive light-paper schematic cards
    if total_shots >= 8:
        cutaway_refs = template_counts.get("material_cutaway") or []
        if len(cutaway_refs) > 1:
            violations.append(
                f"LẶP KHUNG CẮT LỚP 3 TẤM (`SHORT_TEMPLATE_MONOTONY`): Template 'material_cutaway' bị dùng {len(cutaway_refs)} lần tại {cutaway_refs} (tối đa 1 lần/Short). "
                f"Hãy vẽ sơ đồ SVG vật lý chuyên biệt theo đúng cơ chế thật hoặc dùng B-roll quay thật!"
            )
        for tpl, refs in template_counts.items():
            if tpl not in ("material_cutaway", "fullbleed_archival_plate") and len(refs) > 4:
                violations.append(
                    f"LẠM DỤNG 1 MẪU CARD ĐỒ HỌA (`SHORT_TEMPLATE_MONOTONY`): Template '{tpl}' lặp lại {len(refs)}/{total_shots} shot tại {refs} (tối đa 4 lần/Short). "
                    f"Hãy xen kẽ B-roll chuyển động thật, ảnh tư liệu toàn khung và sơ đồ kỹ thuật riêng!"
                )

        light_refs = [ref for _, ref, fl in light_card_flags if fl]
        max_light = max(5, int(math.ceil(total_shots * 0.28)))
        if len(light_refs) > max_light:
            violations.append(
                f"QUÁ NHIỀU SƠ ĐỒ NỀN SÁNG GIỐNG SLIDE (`SHORT_LIGHT_CARD_SATURATION`): Có {len(light_refs)}/{total_shots} shot nền giấy sáng ({light_refs}, vượt trần {max_light}). "
                f"Hãy tăng tỷ lệ B-roll quay thật và ảnh tư liệu đa chất liệu!"
            )
        for idx_l in range(1, len(light_card_flags)):
            if light_card_flags[idx_l - 1][2] and light_card_flags[idx_l][2]:
                violations.append(
                    f"HAI SƠ ĐỒ NỀN SÁNG ĐỨNG LIỀN NHAU (`SHORT_CONSECUTIVE_LIGHT_CARDS`): {light_card_flags[idx_l - 1][1]} và {light_card_flags[idx_l][1]} "
                    f"đều là card đồ họa nền sáng liên tiếp gây cảm giác lặp slide. Bắt buộc xen cảnh quay thật hoặc tư liệu đậm màu ở giữa!"
                )

    # 5. Perceptual upper-band duplicate background photo detector across generated cards
    seen_bg_pairs: int = 0
    for i_p in range(len(perceptual_bg_records)):
        g_a, ref_a, name_a, bits_a, _ = perceptual_bg_records[i_p]
        for j_p in range(i_p + 1, len(perceptual_bg_records)):
            g_b, ref_b, name_b, bits_b, _ = perceptual_bg_records[j_p]
            if name_a == name_b:
                continue  # already caught by Check 1 (`SHORT_GEN_CLIP_REUSE`)
            hamming = int(np.sum(bits_a != bits_b))
            if hamming <= 8:
                seen_bg_pairs += 1
                if seen_bg_pairs <= 4:
                    violations.append(
                        f"TRÙNG ẢNH NỀN ĐỒ HỌA PHÁT HIỆN QUA THỊ GIÁC (`SHORT_PERCEPTUAL_BG_REUSE`): "
                        f"{ref_a} ('{name_a}') và {ref_b} ('{name_b}') có vùng ảnh nền trùng khớp (dHash dist={hamming}/64 <= 8). "
                        f"Cấm dùng chung 1 bức ảnh nền cho nhiều card chữ khác nhau trong Short!"
                    )

    return {
        "passed": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
        "generated_clip_counts": {k: len(v) for k, v in gen_clip_shots.items()},
        "still_image_counts": {k: len(v) for k, v in still_image_shots.items()},
        "template_counts": {k: len(v) for k, v in template_counts.items()},
        "light_paper_cards_count": sum(1 for _, _, fl in light_card_flags if fl),
        "perceptual_bg_collisions": seen_bg_pairs,
    }


def audit_scenes_semantic_alignment(
    plan: dict[str, Any],
    require_scenes: bool = False,
    max_single_cut_sec: float = 4.8,
    video_format: str = "",
    plan_path: Path | None = None,
    require_spoken_anchor_match: bool = True,
    strict_overlay_numeric_match: bool = True,
    strict_cut_boundary: bool = False,
    require_blind_qa: bool = False,
) -> dict[str, Any]:
    """
    Audits `plan["scenes"]` for:
      1. Presence of scene-locked structure
      2. Non-empty `visual_verified` description & valid source file
      3. Multi-domain semantic match between `narration + visual_intent` and `visual_verified + manifest`
      4. Brand & country contradiction firewall against source `manifest.json`
      5. Anti-lazy-drone check, shot-density overrun check, & per-shot anchor span overrun check
      6. `shot_grid` / `frames` midpoint coverage & cross-cut jump boundary check
      7. Talking-head ratio cap (<= 32%)
    """
    scenes = plan.get("scenes") or []
    violations: list[str] = []
    warnings: list[str] = []
    scene_checks: list[dict[str, Any]] = []
    entity_mismatches: list[str] = []
    overrun_risk_scenes: list[dict[str, Any]] = []
    shot_overruns: list[dict[str, Any]] = []
    uninspected_shots: list[str] = []

    if plan_path is not None:
        from project_isolation import audit_project_source_isolation

        iso_rep = audit_project_source_isolation(plan, plan_path, check_used_db=True, check_sibling_manifests=True)
        if not iso_rep["passed"]:
            violations.extend(iso_rep["violations"])

    if not scenes:
        if require_scenes:
            violations.append(
                "Thiếu cấu trúc 'scenes[]' khóa chặt Hình - Lời bình theo từng câu! "
                "Cấm dùng danh sách 'clips[]' chạy trôi tự do gây lệch hình và tiếng."
            )
        return {
            "has_scenes": False,
            "passed": len(violations) == 0,
            "violations": violations,
            "warnings": warnings,
            "talking_head_ratio": 0.0,
            "uninspected_shots_count": 0,
            "entity_mismatches": [],
            "overrun_risk_scenes": [],
            "source_reuse_summary": {},
            "scene_checks": [],
        }

    fmt = (video_format or plan.get("video_format") or "short_9x16").strip().lower()
    raw_speed = float(plan.get("speed") or 1.0)
    est_wps = (4.35 if fmt == "long_16x9" else 4.10) * max(0.7, raw_speed)
    target_mkt = str(plan.get("target_market") or plan.get("language") or "vi").strip().lower().split("-")[0]
    is_cjk_mkt = target_mkt in ("ja", "zh")
    est_cps = 5.33 * max(0.7, raw_speed)

    total_shots = 0
    talking_head_shots = 0
    real_broll_shots = 0
    generic_aerial_broll_shots = 0
    manifest_cache: dict[str, dict[str, Any]] = {}
    inspected_cache: dict[str, tuple[bool, list[float]]] = {}
    detected_scenes_cache: dict[str, list[dict[str, Any]]] = {}
    dim_cache: dict[str, tuple[int, int] | None] = {}
    source_usage_counts: dict[str, int] = {}
    video_slice_records: list[dict[str, Any]] = []
    duplicate_clip_slices: list[dict[str, Any]] = []

    for s_idx, sc in enumerate(scenes, 1):
        sid = sc.get("scene_id") or f"scene_{s_idx:02d}"
        narr = (sc.get("narration") or "").strip()
        vis_intent = (sc.get("visual_intent") or "").strip()
        narr_low = narr.casefold()
        intent_low = vis_intent.casefold()
        scene_context_low = f"{narr_low} {intent_low}"
        shots = sc.get("shots") or []

        if not narr:
            violations.append(f"Scene '{sid}' thiếu lời bình 'narration'.")
            continue
        if not shots:
            violations.append(f"Scene '{sid}' không có 'shots' hình ảnh minh họa cho câu: '{narr[:45]}...'")
            continue

        visual_blobs: list[str] = []
        combined_vis_manifest_blobs: list[str] = []
        has_kinetic = False
        all_shots_generic_aerial = True
        planned_out_sum = 0.0
        shot_planned_durs: list[float] = []

        for sh_idx, sh in enumerate(shots, 1):
            total_shots += 1
            v_desc = (sh.get("visual_verified") or "").strip()
            src_path_str = (sh.get("source_video_path") or "").strip()
            src_raw = src_path_str.casefold()
            if "source_hud" in src_raw:
                violations.append(
                    f"Scene '{sid}' shot #{sh_idx} dùng slide nền đen 'source_hud' kiểu cũ — ĐÃ CẤM! "
                    f"Bắt buộc dùng cảnh quay thật kèm 'kinetic_overlay' (spec_counter / dossier_highlight / unit_grid / versus_split)."
                )
            if len(v_desc) < 10:
                violations.append(
                    f"Scene '{sid}' shot #{sh_idx} thiếu mô tả kiểm chứng thị giác 'visual_verified' (>=10 ký tự) "
                    f"— bắt buộc xem keyframe thật trước khi ghép vào câu!"
                )

            sh_st = float(sh.get("start", 0.0))
            sh_en = float(sh.get("end", 0.0))
            sh_spd = max(0.5, float(sh.get("speed", 1.04)))
            if sh_en > sh_st:
                sh_out_dur = max(0.4, (sh_en - sh_st) / sh_spd)
            else:
                sh_out_dur = max(0.4, float(sh.get("duration_sec") or 0.4) / sh_spd)
            planned_out_sum += sh_out_dur
            shot_planned_durs.append(sh_out_dur)

            if isinstance(sh.get("kinetic_overlay"), dict) and sh.get("kinetic_overlay"):
                has_kinetic = True
                ko_errs, ko_warns = _audit_kinetic_overlay_shot(
                    sh["kinetic_overlay"],
                    sid=sid,
                    sh_idx=sh_idx,
                    narr_plain=narr,
                    spoken_anchor=str(sh.get("spoken_anchor") or ""),
                    shots_in_scene=len(shots),
                    strict_numeric_match=strict_overlay_numeric_match,
                )
                violations.extend(ko_errs)
                warnings.extend(ko_warns)

            # Validate explicit spoken_anchor really exists in scene narration
            sh_anchor = str(sh.get("spoken_anchor") or "").strip()
            if sh_anchor and require_spoken_anchor_match:
                if not _anchor_matches_narration(sh_anchor, narr, is_cjk=is_cjk_mkt):
                    violations.append(
                        f"SPOKEN_ANCHOR GIẢ / KHÔNG KHỚP LỜI THOẠI tại '{sid}' shot #{sh_idx}: "
                        f"`spoken_anchor='{sh_anchor[:50]}'` không xuất hiện trong lời bình của phân cảnh này!"
                    )
            # Check 8: Mid-sentence anchor hygiene (catch anchors like 'vuông. Điện thoại...')
            if sh_anchor and re.search(r"(?<!\d)[.!?]\s+\S", sh_anchor[:28]):
                warnings.append(
                    f"MỐC THOẠI CẮT NGANG CUỐI CÂU CŨ (MID-SENTENCE ANCHOR) tại '{sid}' shot #{sh_idx}: "
                    f"'{sh_anchor[:48]}' — nên đặt `spoken_anchor` bắt đầu đúng đầu câu/vế ý mới."
                )

            # Read source manifest
            if src_path_str not in manifest_cache:
                manifest_cache[src_path_str] = _read_source_manifest(src_path_str)
            mf = manifest_cache[src_path_str]
            src_type = (mf.get("source_type") or "").lower()
            from project_isolation import is_trusted_generated_manifest

            is_self_gen = (
                bool(src_type.startswith("generated_") and is_trusted_generated_manifest(mf)[0])
                or (not src_path_str and isinstance(sh.get("remotion"), dict))
            )
            mf_title = (mf.get("title") or "").strip()
            mf_blob = f"{mf_title} {mf.get('description', '')[:300]}".casefold()

            src_dir = Path(src_path_str).parent if src_path_str else None
            src_key = src_dir.name if src_dir else f"unknown_{sh_idx}"
            source_usage_counts[src_key] = source_usage_counts.get(src_key, 0) + 1
            if src_path_str and not is_self_gen:
                st_f = float(sh.get("start", 0.0))
                en_f = float(sh.get("end", st_f))
                if en_f > st_f:
                    video_slice_records.append(
                        {
                            "global_shot_idx": total_shots,
                            "src_norm": str(Path(src_path_str).resolve()).casefold(),
                            "src_key": src_key,
                            "scene_id": sid,
                            "shot_in_scene": sh_idx,
                            "start": st_f,
                            "end": en_f,
                        }
                    )
                # Pillarbox / vertical source guard on 16:9 builds
                raw_crop_expr = (sh.get("crop_expr") or "").strip()
                if fmt == "long_16x9" and raw_crop_expr:
                    # Deep-crop anti-blur gate: forbid zooming >22% (crop < 0.78w or < 0.75h) just to hide watermarks/subtitles
                    m_cw = re.search(r"iw\*([0-9.]+)", raw_crop_expr)
                    m_ch = re.search(r"ih\*([0-9.]+)", raw_crop_expr)
                    cw_val = float(m_cw.group(1)) if m_cw else 1.0
                    ch_val = float(m_ch.group(1)) if m_ch else 1.0
                    if cw_val < 0.78 or ch_val < 0.75:
                        violations.append(
                            f"CROP QUÁ SÂU GÂY VỠ NÉT tại '{sid}' shot #{sh_idx} ('{src_key}', crop={raw_crop_expr}): "
                            f"Tỷ lệ crop ({cw_val:.2f}w x {ch_val:.2f}h) < ngưỡng 0.78x0.75 sẽ phóng đại gây mờ. Hãy thay nguồn sạch thay vì crop sâu!"
                        )
                if fmt == "long_16x9" and not raw_crop_expr:
                    p_src = Path(src_path_str)
                    if p_src.exists():
                        if src_path_str not in dim_cache:
                            dim_cache[src_path_str] = _probe_video_dimensions(p_src)
                        dims = dim_cache[src_path_str]
                        if dims and dims[0] > 0 and dims[1] > 0 and dims[0] < dims[1] * 1.35:
                            violations.append(
                                f"VIDEO DỌC / VUÔNG LỌT VÀO KHUNG 16:9 (PILLARBOX) tại '{sid}' shot #{sh_idx} "
                                f"('{src_key}', {dims[0]}x{dims[1]}) — cấm nhét video dọc có viền đen hai bên vào video ngang 16:9!"
                            )

            # Watermark / stock-sales guard on source manifest & shot_grid/grid_index.json
            if not is_self_gen:
                wm_hit = next((m for m in WATERMARK_MANIFEST_MARKERS if m in mf_blob), "")
                if wm_hit:
                    violations.append(
                        f"NGUỒN DÍNH WATERMARK/STOCK tại '{sid}' shot #{sh_idx} ('{src_key}'): "
                        f"Metadata chứa '{wm_hit}' (không thể bỏ qua bằng `watermark_cleared`). Hãy thay bằng nguồn sạch!"
                    )
                elif WATERMARK_PHONE_RE.search(mf_blob) and any(
                    k in mf_blob for k in ("footage", "stock", "flycam", "drone", "rights", "mua", "bán", "zalo", "hotline")
                ):
                    violations.append(
                        f"NGUỒN BÁN FOOTAGE/SỐ ĐIỆN THOẠI tại '{sid}' shot #{sh_idx} ('{src_key}'): "
                        f"Metadata chứa số điện thoại liên hệ mua footage. Hãy thay nguồn sạch!"
                    )
                elif src_dir is not None:
                    gi_path = src_dir / "shot_grid" / "grid_index.json"
                    if gi_path.exists():
                        try:
                            gi_data = json.loads(gi_path.read_text(encoding="utf-8"))
                            wm_rep = gi_data.get("watermark_report") or {}
                            if wm_rep.get("watermark_suspected"):
                                wm_cleared = bool(sh.get("watermark_cleared"))
                                wm_reason = str(sh.get("watermark_clear_reason") or "").strip()
                                if not wm_cleared or len(wm_reason) < 10:
                                    violations.append(
                                        f"PHÁT HIỆN WATERMARK GIỮA KHUNG HÌNH tại '{sid}' shot #{sh_idx} ('{src_key}', "
                                        f"density={wm_rep.get('max_strip_density')}, span={wm_rep.get('max_span_ratio')}). "
                                        f"CẤM dùng nguồn gắn chữ/số điện thoại bản quyền giữa màn hình — hãy thay nguồn sạch "
                                        f"(hoặc nếu là false-positive sau khi soi ảnh thật, phải ghi `watermark_cleared: true` + `watermark_clear_reason` >=10 ký tự)!"
                                    )
                        except Exception:
                            pass

            v_low = v_desc.casefold()
            visual_blobs.append(v_low)
            combined_vis_manifest_blobs.append(f"{v_low} {mf_blob}")

            era_err = _audit_historical_era_shot(
                sh,
                sid=sid,
                sh_idx=sh_idx,
                narr_plain=narr,
                shots_in_scene=len(shots),
                mf=mf,
                v_desc=v_desc,
            )
            if era_err:
                violations.append(era_err)
                entity_mismatches.append(era_err)

            is_shot_generic_aerial = any(gm in f"{v_low} {mf_title.casefold()}" for gm in GENERIC_AERIAL_MARKERS)
            if not is_shot_generic_aerial:
                all_shots_generic_aerial = False
            if not is_self_gen and src_path_str:
                real_broll_shots += 1
                if is_shot_generic_aerial:
                    generic_aerial_broll_shots += 1

            if any(th in v_low for th in TALKING_HEAD_MARKERS) and "hud" not in v_low:
                talking_head_shots += 1

            # Check 2: Brand & Country Contradiction Firewall against source manifest.json
            if mf_title and not is_self_gen:
                anchor_text = (sh.get("spoken_anchor") or narr).casefold()
                # Brand check (only when manifest explicitly names an exclusive brand not mentioned in narration)
                for b_group_name, b_map in (("ô tô/EV", AUTO_EV_BRAND_TOKENS), ("công nghệ", TECH_BRAND_TOKENS)):
                    src_brands = _detect_brands(mf_title.casefold(), b_map)
                    narr_brands = _detect_brands(narr_low, b_map)
                    anchor_brands = _detect_brands(anchor_text, b_map)
                    target_brands = anchor_brands or narr_brands
                    if src_brands and target_brands and not (src_brands & narr_brands):
                        msg = (
                            f"XUNG ĐỘT THƯƠNG HIỆU NGUỒN tại '{sid}' shot #{sh_idx}: "
                            f"Thoại nói về {sorted(target_brands)}, nhưng video nguồn '{src_key}' "
                            f"lại là của hãng đối thủ {sorted(src_brands)} ('{mf_title[:65]}')!"
                        )
                        violations.append(msg)
                        entity_mismatches.append(msg)

                # Country/location check vs loc_tag
                loc_tag_low = (sh.get("loc_tag") or "").casefold()
                if loc_tag_low:
                    loc_countries = _detect_countries(loc_tag_low)
                    mf_title_countries = _detect_countries(mf_title.casefold())
                    if loc_countries and mf_title_countries and not (loc_countries & mf_title_countries):
                        # Only flag if the source country isn't even mentioned in the scene narration
                        if not (mf_title_countries & _detect_countries(narr_low)):
                            msg = (
                                f"LỆCH ĐỊA DANH NGUỒN tại '{sid}' shot #{sh_idx}: "
                                f"Nhãn địa điểm ghi '{sh.get('loc_tag')}' ({sorted(loc_countries)}), "
                                f"nhưng tiêu đề nguồn '{src_key}' thuộc {sorted(mf_title_countries)} ('{mf_title[:65]}')!"
                            )
                            violations.append(msg)
                            entity_mismatches.append(msg)

            # Check 5a: Visual Inspection Coverage (even when shot_grid exists, eliminate >9s blind gaps!)
            if src_dir is not None and not is_self_gen and Path(src_path_str).exists():
                dir_key = str(src_dir.resolve())
                if dir_key not in inspected_cache:
                    inspected_cache[dir_key] = _collect_inspected_timestamps(src_dir)
                has_sg, ts_list = inspected_cache[dir_key]
                t_mid_shot = (sh_st + sh_en) / 2.0 if sh_en > sh_st else sh_st
                nearest_dist = min((abs(t - t_mid_shot) for t in ts_list), default=999.0)
                if not has_sg and nearest_dist > 18.0:
                    u_msg = (
                        f"CHƯA SOI KHUNG HÌNH NGUỒN tại '{sid}' shot #{sh_idx}: "
                        f"Nguồn '{src_key}' chưa có 'shot_grid/' và frame gần nhất cách {t_mid_shot:.1f}s tới {nearest_dist:.1f}s. "
                        f"Chạy `visual_matcher.py inspect-shots` và xem contact_sheet.jpg trước khi chọn!"
                    )
                    violations.append(u_msg)
                    uninspected_shots.append(f"{sid}#shot{sh_idx}:{src_key}@{sh_st:.1f}s")
                elif nearest_dist > 9.0:
                    u_msg = (
                        f"KHOẢNG MÙ CHƯA SOI KHUNG HÌNH tại '{sid}' shot #{sh_idx}: "
                        f"Nguồn '{src_key}' frame gần nhất cách giữa shot ({t_mid_shot:.1f}s) tới {nearest_dist:.1f}s (> 9.0s). "
                        f"Hãy chạy `visual_matcher.py inspect-shots --max-frames 96` hoặc `inspect-window --start {sh_st:.1f} --end {sh_en:.1f}`!"
                    )
                    violations.append(u_msg)
                    uninspected_shots.append(f"{sid}#shot{sh_idx}:{src_key}@{t_mid_shot:.1f}s")

                # Check 5b: Cross-Cut Jump Detection (prevents slicing across scene cuts into unrelated footage)
                if dir_key not in detected_scenes_cache:
                    detected_scenes_cache[dir_key] = _collect_detected_scenes(src_dir, mf)
                det_sc = detected_scenes_cache[dir_key]
                crossed_cuts = _find_crossed_cut_boundaries(sh_st, sh_en, det_sc, margin_sec=0.45)
                if len(crossed_cuts) >= 2:
                    violations.append(
                        f"CẮT ĐÈ NHIỀU CẢNH TRONG 1 SHOT tại '{sid}' shot #{sh_idx} ('{src_key}' {sh_st:.1f}s-{sh_en:.1f}s): "
                        f"Đoạn cắt đi ngang {len(crossed_cuts)} điểm chuyển cảnh gốc tại {crossed_cuts} -> cực dễ lọt cảnh lạ! "
                        f"Hãy chia thành từng shot nằm gọn trong 1 cảnh đơn."
                    )
                elif len(crossed_cuts) == 1:
                    cut_msg = (
                        f"CẮT QUA ĐIỂM CHUYỂN CẢNH tại '{sid}' shot #{sh_idx} ('{src_key}' {sh_st:.1f}s-{sh_en:.1f}s): "
                        f"Đoạn cắt đi qua điểm nhảy cảnh tại {crossed_cuts[0]}s. Nên cắt gọn trước/sau mốc này."
                    )
                    if strict_cut_boundary:
                        violations.append(cut_msg)
                    else:
                        warnings.append(cut_msg)

        joined_vis = " | ".join(visual_blobs)
        joined_vis_and_mf = " | ".join(combined_vis_manifest_blobs)
        matched_rules: list[str] = []

        # Check 0: Multi-shot scene spoken_anchor coverage (prevents long scenes from drifting off-script!)
        if len(shots) >= 3:
            subsequent = shots[1:]
            required_anchors = max(1, math.ceil(len(subsequent) * 0.5))
            anchored_cnt = sum(1 for sh in subsequent if (sh.get("spoken_anchor") or "").strip())
            if anchored_cnt < required_anchors:
                violations.append(
                    f"THIẾU MỐC KHÓA THOẠI ('spoken_anchor') tại '{sid}': phân cảnh có {len(shots)} shot "
                    f"nhưng chỉ {anchored_cnt}/{len(subsequent)} shot sau gắn `spoken_anchor` (tối thiểu {required_anchors}) "
                    f"-> hình sẽ chạy trôi lệch khỏi câu nói! Hãy gắn `spoken_anchor` (4-8 từ đầu vế thoại) khớp với lời bình."
                )

        # Check 1a: Military / OSINT Concept Anchors
        for rule in CONCEPT_VISUAL_ANCHORS:
            if any(trig in narr_low for trig in rule["narration_triggers"]):
                matched_rules.append(rule["name"])
                has_req = any(req in joined_vis_and_mf for req in rule["required_visual_any"])
                if not has_req:
                    violations.append(
                        f"LỆCH HÌNH–TIẾNG tại '{sid}': Lời bình nhắc tới [{rule['name']}] ('{narr[:50]}...'), "
                        f"nhưng cảnh hình ảnh lại là '{joined_vis[:75]}' (thiếu vật thể khớp ngữ cảnh: {rule['required_visual_any'][:5]})!"
                    )

        # Check 1b: Multi-domain Bilingual Visual Concepts
        for rule in BILINGUAL_VISUAL_CONCEPTS:
            if any(trig in scene_context_low for trig in rule["triggers"]):
                matched_rules.append(rule["name"])
                has_req = any(req in joined_vis_and_mf for req in rule["required_visual_any"])
                if not has_req and not (rule.get("allow_kinetic_bypass") and has_kinetic):
                    violations.append(
                        f"LỆCH HÌNH–TIẾNG tại '{sid}': Kịch bản/visual_intent nhắc tới [{rule['name']}] ('{narr[:50]}...'), "
                        f"nhưng các shot hiện tại ('{joined_vis[:75]}') không có vật thể phù hợp ({rule['required_visual_any'][:5]})!"
                    )

        # Check 1c: Hard Negative Visual-Topic Blacklist (blocks absurd visual contradictions)
        for neg_rule in NEGATIVE_VISUAL_TOPIC_PAIRS:
            if any(nt in narr_low for nt in neg_rule["narration_triggers"]):
                bad_hit = next((bv for bv in neg_rule["forbidden_visual_any"] if bv in joined_vis_and_mf), "")
                if bad_hit:
                    violations.append(
                        f"GHÉP HÌNH PHẢN TÁC DỤNG (NEGATIVE BLACKLIST) tại '{sid}': {neg_rule['name']} — "
                        f"phát hiện '{bad_hit}' trong nguồn/mô tả cảnh khi lời bình đang nói '{narr[:60]}...'!"
                    )

        # Check 3: Anti-Lazy-Drone check
        needs_concrete_obj = any(ct in scene_context_low for ct in CONCRETE_OBJECT_TRIGGERS)
        allows_city_aerial = any(
            ok in intent_low
            for ok in (
                "toàn cảnh đô thị",
                "toàn cảnh thành phố",
                "flycam",
                "đường chân trời",
                "都市全景",
                "空撮で俯瞰",
                "panorama miasta",
                "stadtpanorama",
                "city skyline",
            )
        )
        if needs_concrete_obj and not allows_city_aerial and not has_kinetic and all_shots_generic_aerial:
            violations.append(
                f"CẢNH FLYCAM LƯỜI BIẾNG tại '{sid}': Kịch bản cần vật thể/bối cảnh cụ thể ('{vis_intent[:60]}...'), "
                f"nhưng 100% shot lại chỉ là flycam/toàn cảnh chung chung!"
            )

        # Check 4: Shot-Density vs Estimated Spoken Duration (blocks silent FFmpeg bleed past `end`)
        plain_narr_no_tags = re.sub(r"\[[^\]]+\]", " ", narr)
        if is_cjk_mkt:
            clean_narr_words = len(re.sub(r"\s+", "", plain_narr_no_tags))
            est_scene_dur = max(1.5, clean_narr_words / est_cps)
        else:
            clean_narr_words = len(re.findall(r"\w+", plain_narr_no_tags))
            est_scene_dur = max(1.5, clean_narr_words / est_wps)
        est_per_shot = est_scene_dur / max(1, len(shots))
        if est_scene_dur > planned_out_sum * 1.38 or est_per_shot > max_single_cut_sec * 1.18:
            overrun_info = {
                "scene_id": sid,
                "words": clean_narr_words,
                "est_spoken_sec": round(est_scene_dur, 1),
                "planned_shots_sec": round(planned_out_sum, 1),
                "shots_count": len(shots),
                "est_sec_per_shot": round(est_per_shot, 1),
            }
            overrun_risk_scenes.append(overrun_info)
            violations.append(
                f"THIẾU SHOT / NGUY CƠ TRÀN KHUNG HÌNH tại '{sid}': Thoại ~{clean_narr_words} từ (~{est_scene_dur:.1f}s đọc), "
                f"nhưng chỉ có {len(shots)} shot (tổng cửa sổ đã duyệt {planned_out_sum:.1f}s -> mỗi shot bị kéo ~{est_per_shot:.1f}s "
                f"vượt ngưỡng {max_single_cut_sec:.1f}s và đọc tràn quá `end`). Hãy chia nhỏ thêm shot!"
            )

        # Check 4b: Per-Shot Anchor Span Overrun (catches 1 shot carrying 2-3 sentences while others are short)
        anchored_sub_cnt = sum(1 for sh in shots[1:] if (sh.get("spoken_anchor") or "").strip()) if len(shots) >= 2 else 0
        if len(shots) >= 2 and anchored_sub_cnt >= 1:
            shot_slices = _split_narration_by_shot_anchors(narr, shots, is_cjk=is_cjk_mkt)
            for idx_sh, (sl_txt, sh_planned_d) in enumerate(zip(shot_slices, shot_planned_durs), 1):
                if is_cjk_mkt:
                    sl_cnt = len(re.sub(r"\s+", "", sl_txt))
                    est_sh_sec = max(1.0, sl_cnt / est_cps)
                else:
                    sl_cnt = len(re.findall(r"\w+", sl_txt))
                    est_sh_sec = max(1.0, sl_cnt / est_wps)
                if est_sh_sec > sh_planned_d * 1.45 and (est_sh_sec - sh_planned_d) > 1.8:
                    ov_rec = {
                        "scene_id": sid,
                        "shot_in_scene": idx_sh,
                        "planned_out_sec": round(sh_planned_d, 2),
                        "est_spoken_sec": round(est_sh_sec, 2),
                        "overrun_sec": round(est_sh_sec - sh_planned_d, 2),
                        "spoken_preview": sl_txt[:75],
                    }
                    shot_overruns.append(ov_rec)
                    violations.append(
                        f"TRÔI MỐC THOẠI CẤP SHOT (SHOT ANCHOR OVERRUN) tại '{sid}' shot #{idx_sh}: "
                        f"cửa sổ hình chỉ {sh_planned_d:.1f}s nhưng phải gánh đoạn thoại ~{est_sh_sec:.1f}s "
                        f"(vượt +{est_sh_sec - sh_planned_d:.1f}s: '{sl_txt[:55]}...'). "
                        f"Hãy chèn thêm shot trung gian hoặc dời `spoken_anchor` của shot sau!"
                    )

        scene_checks.append(
            {
                "scene_id": sid,
                "narration_preview": narr[:65],
                "shots_count": len(shots),
                "planned_shots_sec": round(planned_out_sum, 2),
                "est_spoken_sec": round(est_scene_dur, 2),
                "verified_visuals": joined_vis[:110],
                "matched_anchors": matched_rules,
            }
        )

    th_ratio = talking_head_shots / max(1, total_shots)
    if th_ratio > 0.32:
        violations.append(
            f"Tỷ lệ cảnh người ngồi phát biểu tĩnh (talking-head) quá cao ({th_ratio*100:.0f}% > 32% tối đa). "
            f"Hãy thay bằng cảnh khí tài, nhà xưởng, hiện trường hoặc đồ họa dữ liệu trực quan!"
        )

    plan_cid = str(plan.get("channel_id") or "").strip().lower()
    if (
        fmt == "long_16x9"
        and total_shots >= 20
        and real_broll_shots >= 10
        and plan_cid not in ("map_keizai_jp", "mapa_ekonomii_pl")
    ):
        aerial_share = generic_aerial_broll_shots / max(1, real_broll_shots)
        if aerial_share > 0.40:
            violations.append(
                f"LẠM DỤNG FLYCAM ĐÔ THỊ CHUNG CHUNG (Anti-Lazy-Drone Gate): {generic_aerial_broll_shots}/{real_broll_shots} "
                f"shot B-roll thật ({aerial_share*100:.0f}% > 40% tối đa) là cảnh flycam/toàn cảnh thành phố vô hồn — "
                f"hãy thay bằng cận cảnh vật thể thật (hóa đơn, cửa hàng, dây chuyền, con người đời thực)!"
            )
        elif aerial_share > 0.28:
            warnings.append(
                f"Cảnh flycam/toàn cảnh chiếm {aerial_share*100:.0f}% B-roll thật ({generic_aerial_broll_shots}/{real_broll_shots}) — "
                f"nên tăng cận cảnh vật thể sát lời thoại để giữ chân phút 1–5."
            )

    # Check 6: Over-reusing a single source across the whole episode
    distinct_src = len(source_usage_counts)
    if distinct_src >= 4 and total_shots >= 12:
        max_src_name, max_src_cnt = max(source_usage_counts.items(), key=lambda x: x[1])
        reuse_share = max_src_cnt / total_shots
        hard_cap = 0.40 if fmt == "long_16x9" else 0.50
        if reuse_share > hard_cap:
            violations.append(
                f"Lặp lại 1 nguồn quá dày ('{max_src_name}': {max_src_cnt}/{total_shots} shot = {reuse_share*100:.0f}% > {hard_cap*100:.0f}%). "
                f"Hãy phân bổ B-roll đều sang các nguồn đã săn khác!"
            )
        elif reuse_share > 0.35:
            warnings.append(
                f"Nguồn '{max_src_name}' chiếm {reuse_share*100:.0f}% ({max_src_cnt}/{total_shots} shot) — nên đa dạng hóa thêm cảnh quay."
            )

    # Check 7: Intra-Episode Duplicate Timestamp Slice Blocker & Stretched Consecutive Clip Warning
    for i_rec in range(len(video_slice_records)):
        r1 = video_slice_records[i_rec]
        for j_rec in range(i_rec + 1, len(video_slice_records)):
            r2 = video_slice_records[j_rec]
            if r1["src_norm"] != r2["src_norm"]:
                continue
            ov = min(r1["end"], r2["end"]) - max(r1["start"], r2["start"])
            min_dur = max(0.1, min(r1["end"] - r1["start"], r2["end"] - r2["start"]))
            if ov >= 1.0 or (ov > 0.0 and ov >= 0.5 * min_dur):
                dup_item = {
                    "source": r1["src_key"],
                    "shot_a": f"{r1['scene_id']}#{r1['shot_in_scene']}",
                    "range_a": [r1["start"], r1["end"]],
                    "shot_b": f"{r2['scene_id']}#{r2['shot_in_scene']}",
                    "range_b": [r2["start"], r2["end"]],
                    "overlap_sec": round(ov, 2),
                }
                duplicate_clip_slices.append(dup_item)
                violations.append(
                    f"TRÙNG LẶP ĐOẠN CLIP TRONG CÙNG TẬP (DUPLICATE SLICE): '{r1['scene_id']}' shot #{r1['shot_in_scene']} "
                    f"[{r1['start']:.1f}-{r1['end']:.1f}s] và '{r2['scene_id']}' shot #{r2['shot_in_scene']} "
                    f"[{r2['start']:.1f}-{r2['end']:.1f}s] dùng chồng lấn {ov:.1f}s cùng nguồn '{r1['src_key']}'!"
                )
            elif r1["scene_id"] == r2["scene_id"] and r2["shot_in_scene"] == r1["shot_in_scene"] + 1:
                gap = r2["start"] - r1["end"]
                if 0.0 <= gap < 1.5:
                    warnings.append(
                        f"KÉO DÀI 1 GÓC MÁY QUA 2 SHOT LIÊN TIẾP tại '{r1['scene_id']}' shot #{r1['shot_in_scene']}->#{r2['shot_in_scene']} "
                        f"('{r1['src_key']}' [{r1['start']:.1f}-{r1['end']:.1f}s] -> [{r2['start']:.1f}-{r2['end']:.1f}s]) — "
                        f"kiểm tra xem 2 câu thoại có đang nhắc 2 vật thể khác nhau không."
                    )

    # Check 8: Anti-Ping-Pong (A->B->A Thrash) & Anti-Choppy-Cut Gate (Long 16:9 Viewer Comfort)
    is_long_fmt = fmt == "long_16x9"
    aba_pingpong_events: list[str] = []
    if len(video_slice_records) >= 3:
        for idx_r in range(2, len(video_slice_records)):
            cur_r = video_slice_records[idx_r]
            prev1 = video_slice_records[idx_r - 1]
            prev2 = video_slice_records[idx_r - 2]
            span_shots = int(cur_r.get("global_shot_idx", idx_r)) - int(prev2.get("global_shot_idx", idx_r - 2))
            if span_shots <= 3 and cur_r["src_norm"] and cur_r["src_norm"] == prev2["src_norm"] and cur_r["src_norm"] != prev1["src_norm"]:
                aba_pingpong_events.append(
                    f"{prev2['scene_id']}#{prev2['shot_in_scene']}->{prev1['scene_id']}#{prev1['shot_in_scene']}->{cur_r['scene_id']}#{cur_r['shot_in_scene']} ({cur_r['src_key']} <-> {prev1['src_key']})"
                )
    if is_long_fmt and len(video_slice_records) >= 20:
        if len(aba_pingpong_events) > 6:
            sample_pp = "; ".join(aba_pingpong_events[:3])
            violations.append(
                f"CHẶN LỖI NHẢY CẢNH BÓNG BÀN (A-B-A PING-PONG): Phát hiện {len(aba_pingpong_events)} lần đổi qua lại lặp đi lặp lại giữa cùng 2 nguồn video ({sample_pp}) gây chóng mặt người xem! "
                f"CẤM làm tắt bằng cách xen kẽ 2 clip ngắn qua lại; hãy kéo dài 1 shot ổn định 5–8s hoặc chuyển sang nguồn quay mới hoàn toàn."
            )
        elif len(aba_pingpong_events) > 2:
            warnings.append(
                f"Có {len(aba_pingpong_events)} nhịp lặp A-B-A giữa cùng 2 nguồn video — nên giảm xuống <= 2 để hình ảnh mượt mắt hơn."
            )
        vid_durs = [max(0.1, float(r["end"]) - float(r["start"])) for r in video_slice_records]
        avg_vid_dur = sum(vid_durs) / max(1, len(vid_durs))
        under_3_ratio = sum(1 for d in vid_durs if d < 3.0) / max(1, len(vid_durs))
        if avg_vid_dur < 3.6 or under_3_ratio > 0.45:
            violations.append(
                f"CHẶN NHỊP CẮT QUÁ VỤN GÂY CHÓNG MẶT (CHOPPY PACING): Trung bình chỉ {avg_vid_dur:.2f}s/shot "
                f"({under_3_ratio*100:.0f}% shot dưới 3s). Video dài 16:9 phải giữ nhịp tài liệu êm mắt 5.0–8.5s/shot ở phần thân "
                f"(chỉ cắt nhanh 3.0–4.5s trong 30 giây Hook đầu)."
            )

    # Check 8b: Short 9:16 Zero-Repetition Visual Guard (blocks multi-sliced graphics, duplicate background photos, template stamp-out & A-B-A ping-pong)
    short_repetition_report: dict[str, Any] = {}
    if fmt == "short_9x16":
        short_repetition_report = audit_short_visual_anti_repetition(
            plan,
            manifest_cache=manifest_cache,
            aba_pingpong_events=aba_pingpong_events,
        )
        violations.extend(short_repetition_report["violations"])
        warnings.extend(short_repetition_report["warnings"])

    # Check 9: Blind QA Verdict Gate (`verify_sheets/blind_qa_verdict.json`)
    if plan_path is not None:
        bqa_res = validate_blind_qa_verdict(plan, plan_path, require_file=require_blind_qa)
        violations.extend(bqa_res["violations"])

    return {
        "has_scenes": True,
        "passed": len(violations) == 0,
        "violations": violations,
        "warnings": warnings,
        "talking_head_ratio": round(th_ratio, 3),
        "uninspected_shots_count": len(uninspected_shots),
        "uninspected_shots": uninspected_shots,
        "entity_mismatches": entity_mismatches,
        "overrun_risk_scenes": overrun_risk_scenes,
        "shot_overruns_count": len(shot_overruns),
        "shot_overruns": shot_overruns,
        "duplicate_clip_slices_count": len(duplicate_clip_slices),
        "duplicate_clip_slices": duplicate_clip_slices,
        "short_repetition_report": short_repetition_report,
        "source_reuse_summary": dict(sorted(source_usage_counts.items(), key=lambda x: -x[1])),
        "scene_checks": scene_checks,
    }


def _fmt_mmss(sec: float) -> str:
    m, s = divmod(max(0, int(round(sec))), 60)
    return f"{m:02d}:{s:02d}"


def build_source_contact_sheet(
    frame_records: list[dict[str, Any]],
    out_sheet: Path,
    source_label: str = "",
    duration_sec: float = 0.0,
    dims_label: str = "",
    cols: int = 4,
    page_label: str = "",
) -> Path | None:
    if not frame_records:
        return None

    cell_w, cell_h = 400, 225
    pad = 12
    header_h = 54
    rows = math.ceil(len(frame_records) / cols)
    canvas_w = cols * cell_w + (cols + 1) * pad
    canvas_h = header_h + rows * cell_h + (rows + 1) * pad

    sheet = Image.new("RGB", (canvas_w, canvas_h), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    font_hdr = _load_pil_font(22, bold=True)
    font_ts = _load_pil_font(18, bold=True)

    hdr_text = f"{source_label} | Duration: {duration_sec:.1f}s ({_fmt_mmss(duration_sec)})"
    if dims_label:
        hdr_text += f" | {dims_label}"
    hdr_text += f" | {len(frame_records)} keyframes"
    if page_label:
        hdr_text += f" | {page_label}"
    draw.rectangle([0, 0, canvas_w, header_h], fill=(28, 32, 40))
    draw.text((pad, 13), hdr_text, font=font_hdr, fill=(245, 247, 250))

    for i, rec in enumerate(frame_records):
        r = i // cols
        c = i % cols
        x0 = pad + c * (cell_w + pad)
        y0 = header_h + pad + r * (cell_h + pad)
        fp = Path(rec["frame_path"])
        if not fp.exists():
            continue
        with Image.open(fp) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
            bg = Image.new("RGB", (cell_w, cell_h), (10, 10, 12))
            ox = (cell_w - rgb.width) // 2
            oy = (cell_h - rgb.height) // 2
            bg.paste(rgb, (ox, oy))
            sheet.paste(bg, (x0, y0))

        ts = float(rec["timestamp_sec"])
        cut_tag = f" [{rec['cut_range']}]" if rec.get("cut_range") else ""
        badge = f" {_fmt_mmss(ts)} ({ts:.0f}s){cut_tag} "
        bbox = draw.textbbox((0, 0), badge, font=font_ts)
        bw, bh = bbox[2] - bbox[0] + 10, bbox[3] - bbox[1] + 8
        draw.rectangle([x0 + 6, y0 + 6, x0 + 6 + bw, y0 + 6 + bh], fill=(0, 0, 0))
        draw.text((x0 + 11, y0 + 8), badge, font=font_ts, fill=(255, 224, 66))

    out_sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out_sheet, format="JPEG", quality=88)
    return out_sheet


def _build_scene_aware_timestamps(
    dur: float,
    step_sec: float,
    max_frames: int,
    detected_scenes: list[dict[str, Any]],
) -> list[tuple[float, str]]:
    if dur <= 0.5:
        return []
    safe_hi = max(0.5, dur - 0.35)
    # 1. Collect midpoint of every real scene >= 1.2s
    anchors: list[tuple[float, str]] = []
    for sc in detected_scenes or []:
        try:
            s_t = float(sc.get("start", 0.0))
            e_t = float(sc.get("end", 0.0))
            d_t = float(sc.get("duration", e_t - s_t))
        except (TypeError, ValueError):
            continue
        if d_t >= 1.2:
            mid_t = min(safe_hi, max(0.3, s_t + d_t * 0.5))
            anchors.append((round(mid_t, 2), f"Cut {s_t:.1f}-{e_t:.1f}s"))

    # 2. Fill any gap larger than max_gap (<= 6.0s) so no long scene has blind zones
    max_gap = min(6.0, max(3.5, float(step_sec))) if dur > 30 else max(2.5, float(step_sec))
    anchors.sort(key=lambda x: x[0])
    merged: list[tuple[float, str]] = []
    # Deduplicate scene anchors closer than 1.0s
    for t_val, lbl in anchors:
        if not merged or (t_val - merged[-1][0]) >= 1.0:
            merged.append((t_val, lbl))

    filled: list[tuple[float, str]] = []
    prev_t = 0.0
    for t_val, lbl in merged:
        while t_val - prev_t > max_gap + 0.5:
            next_t = round(min(safe_hi, prev_t + max_gap), 2)
            if next_t >= t_val - 0.9:
                break
            filled.append((next_t, ""))
            prev_t = next_t
        filled.append((t_val, lbl))
        prev_t = t_val

    while safe_hi - prev_t > max_gap:
        next_t = round(prev_t + max_gap, 2)
        if next_t >= safe_hi:
            break
        filled.append((next_t, ""))
        prev_t = next_t

    if not filled:
        t_cur = 1.0 if dur > 2.0 else 0.3
        while t_cur < safe_hi:
            filled.append((round(t_cur, 2), ""))
            t_cur += max(2.0, float(step_sec))

    # Map every filled timestamp without a cut label to its enclosing scene range if available
    if detected_scenes:
        enriched: list[tuple[float, str]] = []
        for t_val, lbl in filled:
            if not lbl:
                for sc in detected_scenes:
                    s_t = float(sc.get("start", 0.0))
                    e_t = float(sc.get("end", 0.0))
                    if s_t <= t_val <= e_t:
                        lbl = f"Cut {s_t:.1f}-{e_t:.1f}s"
                        break
            enriched.append((t_val, lbl))
        filled = enriched

    eff_cap = max(int(max_frames), 96 if dur > 240 and max_frames <= 24 else int(max_frames))
    if len(filled) > eff_cap:
        idxs = np.linspace(0, len(filled) - 1, num=eff_cap, dtype=int)
        seen_i: set[int] = set()
        sampled: list[tuple[float, str]] = []
        for idx in idxs:
            ii = int(idx)
            if ii not in seen_i:
                seen_i.add(ii)
                sampled.append(filled[ii])
        return sampled
    return filled


def extract_dense_timestamp_frames(
    video_path: Path,
    out_dir: Path,
    step_sec: float = 4.0,
    max_frames: int = 96,
    make_contact_sheet: bool = True,
    detected_scenes: list[dict[str, Any]] | None = None,
    per_page: int = 28,
) -> list[dict[str, Any]]:
    """
    Extracts scene-aware timestamped frames (midpoint of every detected scene + <=6.0s gap fill,
    no 22s blind gaps) AND builds paginated contact sheets (`contact_sheet.jpg`, `contact_sheet_p02.jpg`, ...)
    with `detected_scenes` recorded in `grid_index.json`.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    pr = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_entries", "format=duration:stream=codec_type,width,height",
            str(video_path),
        ],
        capture_output=True, text=True, check=True,
    )
    pdata = json.loads(pr.stdout or "{}")
    dur = float((pdata.get("format") or {}).get("duration") or 0.0)
    v_stream = next((s for s in (pdata.get("streams") or []) if s.get("codec_type") == "video"), {})
    w_px = int(v_stream.get("width") or 0)
    h_px = int(v_stream.get("height") or 0)
    if dur <= 0.5:
        return []

    scenes_list = list(detected_scenes) if detected_scenes else []
    if not scenes_list:
        mf_path = video_path.parent / "manifest.json"
        if mf_path.exists():
            try:
                mf_data = json.loads(mf_path.read_text(encoding="utf-8"))
                if isinstance(mf_data.get("scenes"), list) and mf_data["scenes"]:
                    scenes_list = mf_data["scenes"]
            except Exception:
                pass
    if not scenes_list:
        try:
            from smart_editor import detect_scenes

            scenes_list = detect_scenes(video_path, threshold=27.0, min_scene_len_sec=0.8)
        except Exception:
            scenes_list = []

    target_points = _build_scene_aware_timestamps(dur, step_sec=step_sec, max_frames=max_frames, detected_scenes=scenes_list)
    results: list[dict[str, Any]] = []
    font_ts = _load_pil_font(20, bold=True)

    for t, cut_lbl in target_points:
        out_jpg = out_dir / f"ts_{int(round(t)):04d}s.jpg"
        if out_jpg.exists():
            out_jpg = out_dir / f"ts_{int(round(t * 10)):05d}ds.jpg"
        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video_path),
                "-vf", "scale=640:-2",
                "-frames:v", "1", "-q:v", "4", str(out_jpg),
            ],
            capture_output=True, check=True,
        )
        if out_jpg.exists():
            try:
                with Image.open(out_jpg) as im:
                    rgb = im.convert("RGB")
                    dr = ImageDraw.Draw(rgb)
                    lbl = f" {_fmt_mmss(t)} ({t:.0f}s) "
                    bb = dr.textbbox((0, 0), lbl, font=font_ts)
                    dr.rectangle([8, 8, 18 + (bb[2] - bb[0]), 16 + (bb[3] - bb[1])], fill=(0, 0, 0))
                    dr.text((13, 10), lbl, font=font_ts, fill=(255, 224, 66))
                    rgb.save(out_jpg, format="JPEG", quality=86)
            except Exception:
                pass
            results.append(
                {
                    "timestamp_sec": round(t, 2),
                    "cut_range": cut_lbl,
                    "frame_path": str(out_jpg.resolve()),
                }
            )

    sheet_pages: list[str] = []
    if make_contact_sheet and results:
        dims_lbl = f"{w_px}x{h_px}" if w_px and h_px else ""
        page_sz = max(4, int(per_page))
        total_pages = math.ceil(len(results) / page_sz)
        for p_idx in range(total_pages):
            chunk = results[p_idx * page_sz : (p_idx + 1) * page_sz]
            sheet_name = "contact_sheet.jpg" if p_idx == 0 else f"contact_sheet_p{p_idx + 1:02d}.jpg"
            pg_lbl = f"Page {p_idx + 1}/{total_pages}" if total_pages > 1 else ""
            sp = build_source_contact_sheet(
                chunk,
                out_dir / sheet_name,
                source_label=video_path.parent.name,
                duration_sec=dur,
                dims_label=dims_lbl,
                page_label=pg_lbl,
            )
            if sp is not None:
                sheet_pages.append(str(sp.resolve()))
        if sheet_pages:
            for r in results:
                r["contact_sheet_path"] = sheet_pages[0]

    watermark_report = detect_persistent_center_watermark([Path(r["frame_path"]) for r in results])
    index_payload = {
        "video_path": str(video_path.resolve()),
        "duration_sec": round(dur, 2),
        "width": w_px,
        "height": h_px,
        "contact_sheet_path": sheet_pages[0] if sheet_pages else "",
        "contact_sheet_pages": sheet_pages,
        "detected_scenes": scenes_list,
        "watermark_report": watermark_report,
        "frames": results,
    }
    (out_dir / "grid_index.json").write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def _compose_three_frame_strip(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    out_path: Path,
    tmp_dir: Path,
    prefix: str = "win",
    panel_w: int = 250,
    panel_h: int = 165,
    header_text: str = "",
    crop_expr: str = "",
) -> bool:
    t_st = max(0.05, float(start_sec) + 0.15)
    t_en = max(t_st + 0.1, float(end_sec) - 0.15)
    t_mid = (t_st + t_en) / 2.0
    pts = [("START", t_st), ("MID", t_mid), ("END", t_en)]

    vf_parts: list[str] = []
    raw_crop = (crop_expr or "").strip()
    if raw_crop:
        vf_parts.append(raw_crop if raw_crop.startswith("crop=") else f"crop={raw_crop}")
    vf_parts.append(f"scale={panel_w * 2}:-2")
    vf_expr = ",".join(vf_parts)

    panels: list[tuple[str, float, Path]] = []
    for tag, ts in pts:
        fp = tmp_dir / f"{prefix}_{tag}.jpg"
        for _attempt in range(3):
            try:
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-ss", f"{ts:.2f}", "-i", str(video_path),
                        "-vf", vf_expr,
                        "-frames:v", "1", "-q:v", "4", str(fp),
                    ],
                    capture_output=True, check=False,
                )
                break
            except PermissionError:
                import time as _time
                _time.sleep(0.25 * (_attempt + 1))
        if fp.exists():
            panels.append((tag, ts, fp))

    if not panels:
        return False

    gap = 4
    hdr_h = 34 if header_text else 0
    total_w = len(panels) * panel_w + max(0, len(panels) - 1) * gap
    strip = Image.new("RGB", (total_w, hdr_h + panel_h), (14, 16, 20))
    dr = ImageDraw.Draw(strip)
    if header_text:
        dr.rectangle([0, 0, total_w, hdr_h], fill=(30, 36, 48))
        dr.text((8, 7), _clip_label(header_text, 85), font=_load_pil_font(16, bold=True, text=header_text), fill=(255, 218, 90))

    font_tag = _load_pil_font(14, bold=True)
    for i, (tag, ts, fp) in enumerate(panels):
        x0 = i * (panel_w + gap)
        with Image.open(fp) as im:
            rgb = im.convert("RGB")
            rgb.thumbnail((panel_w, panel_h), Image.Resampling.LANCZOS)
            bg = Image.new("RGB", (panel_w, panel_h), (10, 10, 12))
            bg.paste(rgb, ((panel_w - rgb.width) // 2, (panel_h - rgb.height) // 2))
            strip.paste(bg, (x0, hdr_h))
        badge = f" {tag} {ts:.1f}s "
        bb = dr.textbbox((0, 0), badge, font=font_tag)
        dr.rectangle([x0 + 4, hdr_h + 4, x0 + 10 + (bb[2] - bb[0]), hdr_h + 10 + (bb[3] - bb[1])], fill=(0, 0, 0))
        dr.text((x0 + 7, hdr_h + 6), badge, font=font_tag, fill=(255, 224, 66))
        fp.unlink(missing_ok=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    strip.save(out_path, format="JPEG", quality=88)
    return True


def inspect_video_window(
    video_path: Path,
    start_sec: float,
    end_sec: float,
    out_path: Path,
) -> dict[str, Any]:
    vp = Path(video_path).resolve()
    if not vp.exists():
        raise FileNotFoundError(f"Video not found: {vp}")
    mf = _read_source_manifest(str(vp))
    det_sc = _collect_detected_scenes(vp.parent, mf)
    crossed = _find_crossed_cut_boundaries(start_sec, end_sec, det_sc, margin_sec=0.35)
    cut_note = f" | WARNING: crosses {len(crossed)} cut(s) at {crossed}" if crossed else " | Clean single-scene window"
    hdr = f"{vp.parent.name} [{start_sec:.2f}s - {end_sec:.2f}s]{cut_note}"
    tmp_dir = out_path.parent / "_tmp_inspect_win"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    ok = _compose_three_frame_strip(
        vp,
        start_sec,
        end_sec,
        out_path,
        tmp_dir,
        prefix="win",
        panel_w=420,
        panel_h=240,
        header_text=hdr,
    )
    try:
        tmp_dir.rmdir()
    except OSError:
        pass
    return {
        "video": str(vp),
        "start_sec": start_sec,
        "end_sec": end_sec,
        "crossed_cuts": crossed,
        "clean_single_scene": len(crossed) == 0,
        "strip_path": str(out_path.resolve()) if ok and out_path.exists() else "",
    }


def _wrap_text_lines(text: str, max_chars: int = 58, max_lines: int = 2) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return [""]
    if _CJK_RE.search(clean) and " " not in clean[:max_chars]:
        lines = [clean[i : i + max_chars] for i in range(0, len(clean), max_chars)]
    else:
        lines = textwrap.wrap(clean, width=max_chars, break_long_words=True) or [clean]
    if len(lines) > max_lines:
        kept = lines[:max_lines]
        kept[-1] = kept[-1][: max(4, max_chars - 3)].rstrip() + "..."
        return kept
    return lines


def load_blind_qa_cache(out_dir: Path) -> dict[str, dict[str, Any]]:
    """Load per-shot verified hashes from `blind_qa_cache.json` (or auto-seed from passed blind verdict)."""
    cache_path = out_dir / "blind_qa_cache.json"
    passed_hashes: dict[str, dict[str, Any]] = {}
    if cache_path.exists():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and isinstance(raw.get("passed_hashes"), dict):
                passed_hashes.update(raw["passed_hashes"])
        except Exception:
            pass

    # Auto-seed from existing passed blind_qa_verdict.json + blind_verify_manifest.json
    verdict_path = out_dir / "blind_qa_verdict.json"
    manifest_path = out_dir / "blind_verify_manifest.json"
    if verdict_path.exists() and manifest_path.exists():
        try:
            verdict = json.loads(verdict_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            status = str(verdict.get("status") or verdict.get("verdict") or "").strip().upper()
            if status in ("PASS", "PASSED") and isinstance(manifest.get("shot_hashes"), dict):
                for shot_key, sh_hash in manifest["shot_hashes"].items():
                    if sh_hash and sh_hash not in passed_hashes:
                        passed_hashes[sh_hash] = {"shot_key": shot_key, "source": "blind_qa_verdict"}
        except Exception:
            pass
    return passed_hashes


def save_blind_qa_cache(out_dir: Path, passed_hashes: dict[str, dict[str, Any]]) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_path = out_dir / "blind_qa_cache.json"
    payload = {
        "schema_version": 1,
        "passed_count": len(passed_hashes),
        "passed_hashes": passed_hashes,
    }
    cache_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cache_path


def _load_synced_timeline(
    tl_file: Path, scenes: list[dict[str, Any]]
) -> tuple[dict[tuple[str, int], str], dict[tuple[str, int], tuple[float, float]]]:
    """
    Reads `scene_sync_timeline.json` from the last build, dropping scenes edited since then.
    Otherwise the blind auditor judges pictures against narration that no longer exists.
    Spoken text needs an exact match; timestamps tolerate small wording edits.
    """
    spoken: dict[tuple[str, int], str] = {}
    times: dict[tuple[str, int], tuple[float, float]] = {}
    if not tl_file.exists():
        return spoken, times
    try:
        tl_data = json.loads(tl_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"[verify-sheet] Bỏ qua {tl_file.name} không đọc được: {exc}")
        return spoken, times

    def plain(txt: Any) -> str:
        return re.sub(r"[\W_]+", "", str(txt or "")).casefold()

    by_id = {str(sc.get("scene_id") or f"scene_{i:02d}"): sc for i, sc in enumerate(scenes, 1)}
    for sc_tl in tl_data if isinstance(tl_data, list) else []:
        sid = str(sc_tl.get("scene_id") or "")
        tl_shots = sc_tl.get("shots") or []
        scene = by_id.get(sid)
        if scene is None or len(tl_shots) != len(scene.get("shots") or []):
            continue
        slices = [str(sh.get("spoken_text_at_shot") or "").strip() for sh in tl_shots]
        built, current = plain("".join(slices)), plain(scene.get("narration"))
        same_text = built == current
        close_text = same_text or SequenceMatcher(None, built, current, autojunk=False).ratio() >= 0.8
        for idx, sh in enumerate(tl_shots, 1):
            if same_text and slices[idx - 1]:
                spoken[(sid, idx)] = slices[idx - 1]
            if close_text and "shot_start_s" in sh and "shot_end_s" in sh:
                times[(sid, idx)] = (float(sh["shot_start_s"]), float(sh["shot_end_s"]))
    return spoken, times


def render_plan_verification_sheets(
    plan_path: Path,
    out_dir: Path,
    per_page: int = 6,
    blind: bool = False,
    incremental: bool = False,
) -> dict[str, Any]:
    """
    Extracts 3-frame strips (`START | MID | END`) for EVERY video shot (or full frame for
    archival photos / graphic cards) in `script_plan.json` and pairs them with the shot's
    full spoken dialogue slice onto 2x3 verification sheets.
    When `blind=True`, outputs `blind_verify_sheet_*.jpg` with `Source:` and self-declared
    `Visual:` (`visual_verified`) hidden so an independent auditor inspects real images only.
    When `incremental=True`, skips shots whose SHA-256 fingerprint is already verified in
    `blind_qa_cache.json`, rendering ONLY dirty/new shots to cut VLM audit tokens.
    """
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    from project_isolation import enforce_project_source_isolation
    from plan_delta import compute_shot_fingerprint

    enforce_project_source_isolation(plan, plan_path, context_label="visual_matcher.render-verify-sheet")
    scenes = plan.get("scenes") or []
    cached_passed_hashes = load_blind_qa_cache(out_dir) if incremental else {}
    if not scenes:
        raise ValueError(f"No 'scenes' found in {plan_path}")

    target_mkt = str(plan.get("target_market") or plan.get("language") or "vi").strip().lower().split("-")[0]
    is_cjk_mkt = target_mkt in ("ja", "zh")

    # Pre-synced spoken slices & output timestamps, only where they still match this narration
    synced_spoken_map, synced_time_map = _load_synced_timeline(plan_path.parent / "scene_sync_timeline.json", scenes)

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = out_dir / "_tmp_shots"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    shot_cards: list[dict[str, Any]] = []
    manifest_cache: dict[str, str] = {}
    all_shot_hashes: dict[str, str] = {}
    skipped_cached_shots: list[dict[str, Any]] = []

    global_idx = 0
    cum_sec = 0.0
    for s_idx, sc in enumerate(scenes, 1):
        sid = sc.get("scene_id") or f"scene_{s_idx:02d}"
        narr = (sc.get("narration") or "").strip()
        shots = sc.get("shots") or []
        est_slices = _split_narration_by_shot_anchors(narr, shots, is_cjk=is_cjk_mkt or bool(_CJK_RE.search(narr)))

        for sh_idx, sh in enumerate(shots, 1):
            global_idx += 1
            src_str = (sh.get("source_video_path") or "").strip()
            img_str = (sh.get("source_image_path") or "").strip()
            src_p = Path(src_str) if src_str else None
            img_p = Path(img_str) if img_str else None
            st = float(sh.get("start", 0.0))
            en = float(sh["end"]) if sh.get("end") is not None else (st + float(sh.get("duration_sec") or 3.0))
            dur = max(0.5, en - st)
            if (sid, sh_idx) in synced_time_map:
                out_start, out_end = synced_time_map[(sid, sh_idx)]
                cum_sec = out_end
            else:
                out_start = cum_sec
                out_end = cum_sec + dur
                cum_sec = out_end
            t_mid = max(0.2, (st + en) / 2.0)

            spoken_slice_pre = (
                synced_spoken_map.get((sid, sh_idx))
                or (est_slices[sh_idx - 1] if sh_idx - 1 < len(est_slices) else "")
                or (sh.get("spoken_anchor") or narr)
            ).strip()
            shot_fp = compute_shot_fingerprint(sid, sh, spoken_slice=spoken_slice_pre)
            shot_id_key = f"{sid}#{sh_idx}"
            all_shot_hashes[shot_id_key] = shot_fp
            if incremental and shot_fp in cached_passed_hashes:
                skipped_cached_shots.append(
                    {"shot_num": global_idx, "scene_id": sid, "shot_in_scene": sh_idx, "hash": shot_fp}
                )
                continue

            ko = sh.get("kinetic_overlay") if isinstance(sh.get("kinetic_overlay"), dict) else None
            rem_cfg = sh.get("remotion") if isinstance(sh.get("remotion"), dict) else None
            vl_cfg = sh.get("visual_layer") if isinstance(sh.get("visual_layer"), dict) else None

            if src_str:
                if src_str not in manifest_cache:
                    mf = _read_source_manifest(src_str)
                    manifest_cache[src_str] = (mf.get("title") or (src_p.parent.name if src_p else "") or "unknown").strip()
                source_title_val = manifest_cache[src_str]
                source_name_val = src_p.parent.name if src_p else "video"
            elif img_str:
                if img_str not in manifest_cache:
                    mf_img = _read_source_manifest(img_str)
                    manifest_cache[img_str] = (mf_img.get("title") or (img_p.name if img_p else "") or "archival_photo").strip()
                source_title_val = manifest_cache[img_str]
                source_name_val = f"img:{img_p.name}" if img_p else "archival_photo"
            else:
                gfx_mode = (ko or {}).get("mode") or (rem_cfg or {}).get("composition") or (vl_cfg or {}).get("type") or "graphic"
                gfx_title = (ko or {}).get("title") or (vl_cfg or {}).get("title") or (rem_cfg or {}).get("title") or sh.get("visual_verified") or gfx_mode
                source_title_val = str(gfx_title).strip()
                source_name_val = f"graphic:{gfx_mode}"

            thumb_p = tmp_dir / f"shot_{global_idx:03d}.jpg"
            if src_p is not None and src_p.exists():
                _compose_three_frame_strip(
                    src_p,
                    st,
                    en,
                    thumb_p,
                    tmp_dir,
                    prefix=f"s{global_idx:03d}",
                    panel_w=252,
                    panel_h=240,
                    crop_expr=str(sh.get("crop_expr") or ""),
                )
            elif img_p is not None and img_p.exists():
                try:
                    with Image.open(img_p) as im_src:
                        rgb_src = im_src.convert("RGB")
                        img_ce = str(sh.get("crop_expr") or "").strip()
                        if img_ce and ":" in img_ce:
                            parts = img_ce.split(":")
                            if len(parts) == 4:
                                iw_v, ih_v = float(rgb_src.width), float(rgb_src.height)
                                def _eval_ce_dim(expr_s: str, base_w: float, base_h: float) -> float:
                                    s_clean = expr_s.strip().lower().replace("iw", str(base_w)).replace("ih", str(base_h))
                                    if "**" in s_clean or not re.fullmatch(r"[\d.+\-*/ ()]+", s_clean):
                                        return 0.0
                                    def _eval_node(node: ast.AST) -> float:
                                        if isinstance(node, ast.Expression):
                                            return _eval_node(node.body)
                                        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
                                            return float(node.value)
                                        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                                            val = _eval_node(node.operand)
                                            return val if isinstance(node.op, ast.UAdd) else -val
                                        if isinstance(node, ast.BinOp):
                                            left, right = _eval_node(node.left), _eval_node(node.right)
                                            if isinstance(node.op, ast.Add):
                                                return left + right
                                            if isinstance(node.op, ast.Sub):
                                                return left - right
                                            if isinstance(node.op, ast.Mult):
                                                return left * right
                                            if isinstance(node.op, ast.Div) and right != 0:
                                                return left / right
                                        raise ValueError("Unsupported crop expression")
                                    try:
                                        return _eval_node(ast.parse(s_clean, mode="eval"))
                                    except (SyntaxError, ValueError, ZeroDivisionError):
                                        return 0.0
                                cw = int(round(_eval_ce_dim(parts[0], iw_v, ih_v)))
                                ch = int(round(_eval_ce_dim(parts[1], iw_v, ih_v)))
                                cx = int(round(_eval_ce_dim(parts[2], iw_v, ih_v)))
                                cy = int(round(_eval_ce_dim(parts[3], iw_v, ih_v)))
                                if cw > 64 and ch > 64:
                                    cx = max(0, min(cx, rgb_src.width - 1))
                                    cy = max(0, min(cy, rgb_src.height - 1))
                                    rgb_src = rgb_src.crop((cx, cy, min(rgb_src.width, cx + cw), min(rgb_src.height, cy + ch)))
                        rgb_src.thumbnail((760, 340), Image.Resampling.LANCZOS)
                        rgb_src.save(thumb_p, format="JPEG", quality=88)
                except Exception:
                    pass
            else:
                tile = Image.new("RGB", (760, 300), (34, 41, 54))
                td = ImageDraw.Draw(tile)
                gfx_kicker = str((ko or {}).get("kicker") or source_name_val).strip()
                gfx_head = _clip_label(source_title_val, 36)
                gfx_sub = _clip_label(str((ko or {}).get("subtitle") or (ko or {}).get("hero_stat") or ""), 44)
                f_tk = _load_pil_font(20, bold=True, text=gfx_kicker)
                f_th = _load_pil_font(28, bold=True, text=gfx_head)
                f_ts = _load_pil_font(20, bold=False, text=gfx_sub)
                td.rectangle([28, 24, 732, 276], outline=(212, 149, 42), width=2)
                td.text((48, 44), gfx_kicker, font=f_tk, fill=(255, 214, 74))
                td.text((48, 100), gfx_head, font=f_th, fill=(248, 250, 252))
                if gfx_sub:
                    td.text((48, 162), gfx_sub, font=f_ts, fill=(170, 210, 255))
                td.text((48, 224), f"[GRAPHIC CARD] {sh.get('loc_tag') or ''}", font=_load_pil_font(18, text=str(sh.get('loc_tag') or '')), fill=(130, 235, 175))
                tile.save(thumb_p, format="JPEG", quality=88)

            spoken_slice = (
                synced_spoken_map.get((sid, sh_idx))
                or (est_slices[sh_idx - 1] if sh_idx - 1 < len(est_slices) else "")
                or (sh.get("spoken_anchor") or narr)
            ).strip()
            req_objs_raw = sh.get("required_objects") or []
            req_objs_str = ", ".join(str(x).strip() for x in req_objs_raw if str(x).strip()) if isinstance(req_objs_raw, list) else str(req_objs_raw).strip()
            shot_cards.append(
                {
                    "shot_num": global_idx,
                    "scene_id": sid,
                    "shot_in_scene": sh_idx,
                    "source_name": source_name_val,
                    "source_title": source_title_val,
                    "start": st,
                    "end": en,
                    "dur": round(dur, 2),
                    "out_start": round(out_start, 2),
                    "out_end": round(out_end, 2),
                    "t_mid": round(t_mid, 2),
                    "spoken": spoken_slice,
                    "required_objects": req_objs_str,
                    "visual_verified": (sh.get("visual_verified") or "").strip(),
                    "overlay_summary": _format_kinetic_summary(sh.get("kinetic_overlay")),
                    "thumb_path": str(thumb_p) if thumb_p.exists() else "",
                }
            )

    cols = 2
    rows_per_page = max(1, math.ceil(per_page / cols))
    card_w, img_h, info_h = 770, 260, 185
    card_h = img_h + info_h
    pad = 18
    global_topic = str(plan.get("topic") or plan.get("title") or (plan.get("title_options") or [""])[0] or "").strip()
    hdr_h = 112 if blind else (84 if global_topic else 56)
    canvas_w = cols * card_w + (cols + 1) * pad
    canvas_h = hdr_h + rows_per_page * card_h + (rows_per_page + 1) * pad

    font_hdr = _load_pil_font(22, bold=True)
    sheet_paths: list[str] = []
    total_pages = math.ceil(len(shot_cards) / per_page)
    sheet_prefix = "blind_verify_sheet" if blind else "verify_sheet"
    hdr_tag = "BLIND VERIFY SHEET" if blind else "VERIFY SHEET"

    for page_i in range(total_pages):
        chunk = shot_cards[page_i * per_page : (page_i + 1) * per_page]
        canvas = Image.new("RGB", (canvas_w, canvas_h), (16, 18, 22))
        dr = ImageDraw.Draw(canvas)
        dr.rectangle([0, 0, canvas_w, hdr_h], fill=(38, 24, 28) if blind else (26, 30, 38))
        dr.text(
            (pad, 12 if global_topic else 14),
            f"{hdr_tag} {page_i + 1}/{total_pages} — {plan.get('project_name', plan_path.parent.name)} ({len(shot_cards)} shots)",
            font=font_hdr,
            fill=(248, 250, 252),
        )
        mkt_badge = f"MARKET: {target_mkt.upper()} (Check Cultural/Geographic Grounding!)"
        topic_line = (
            f"{mkt_badge} | GLOBAL CONTEXT: {_clip_label(global_topic, 92)}"
            if global_topic
            else mkt_badge
        )
        dr.text(
            (pad, 46),
            topic_line,
            font=_load_pil_font(17, bold=False, text=topic_line),
            fill=(130, 220, 255),
        )
        if blind:
            fail_rule_line = (
                "HARD FAIL: (1) Chain-link fence/mesh/window pillar obstructing view "
                "(2) 4:3 black pillarbox/letterbox bars (3) Clipped header or bottom telop overlap "
                "(4) Opaque text/chapter slide in 0-15s Cold Open!"
            )
            dr.text(
                (pad, 78),
                fail_rule_line,
                font=_load_pil_font(15, bold=True, text=fail_rule_line),
                fill=(255, 160, 122),
            )

        for idx, card in enumerate(chunk):
            r = idx // cols
            c = idx % cols
            x0 = pad + c * (card_w + pad)
            y0 = hdr_h + pad + r * (card_h + pad)
            dr.rectangle([x0, y0, x0 + card_w, y0 + card_h], fill=(26, 29, 35), outline=(65, 72, 86), width=2)

            if card["thumb_path"]:
                with Image.open(card["thumb_path"]) as im:
                    rgb = im.convert("RGB")
                    rgb.thumbnail((card_w - 4, img_h - 4), Image.Resampling.LANCZOS)
                    bg = Image.new("RGB", (card_w - 4, img_h - 4), (10, 10, 12))
                    bg.paste(rgb, ((card_w - 4 - rgb.width) // 2, (img_h - 4 - rgb.height) // 2))
                    canvas.paste(bg, (x0 + 2, y0 + 2))

            iy = y0 + img_h + 6
            if blind:
                # Strict anti-self-grading: NEVER print author's Must See / visual_verified hints on blind sheets!
                line1 = (
                    f"[{card['scene_id']}] Shot #{card['shot_num']} | "
                    f"Out ~{_fmt_mmss(card['out_start'])}-{_fmt_mmss(card['out_end'])} | "
                    f"Dur {card['dur']:.1f}s (Src {card['start']:.1f}-{card['end']:.1f}s)"
                )
                dr.text((x0 + 10, iy), line1, font=_load_pil_font(16, bold=True, text=line1), fill=(255, 224, 66))
                cur_y = iy + 26
                voice_lines = _wrap_text_lines(f"Voice: {card['spoken']}", max_chars=66, max_lines=4)
                for vl in voice_lines:
                    dr.text((x0 + 10, cur_y), vl, font=_load_pil_font(16, bold=False, text=vl), fill=(255, 255, 255))
                    cur_y += 23
                if card.get("overlay_summary"):
                    line_ov = f"Overlay: {_clip_label(card['overlay_summary'], 62)}"
                    dr.text((x0 + 10, cur_y + 4), line_ov, font=_load_pil_font(16, bold=False, text=line_ov), fill=(82, 255, 160))
            else:
                line1 = (
                    f"[{card['scene_id']}] Shot #{card['shot_num']} | {card['source_name']} | "
                    f"Out ~{_fmt_mmss(card['out_start'])}-{_fmt_mmss(card['out_end'])} | "
                    f"Dur {card['dur']:.1f}s (Src {card['start']:.1f}-{card['end']:.1f}s)"
                )
                line2 = f"Source: {_clip_label(card['source_title'], 60)}"
                voice_lines = _wrap_text_lines(f"Voice: {card['spoken']}", max_chars=64, max_lines=2)
                line4 = f"Must See: {_clip_label(card.get('required_objects') or card['visual_verified'], 60)}"

                dr.text((x0 + 10, iy), line1, font=_load_pil_font(16, bold=True, text=line1), fill=(255, 224, 66))
                dr.text((x0 + 10, iy + 26), line2, font=_load_pil_font(15, bold=False, text=line2), fill=(130, 220, 255))
                cur_y = iy + 50
                for vl in voice_lines:
                    dr.text((x0 + 10, cur_y), vl, font=_load_pil_font(16, bold=False, text=vl), fill=(255, 255, 255))
                    cur_y += 23
                dr.text((x0 + 10, cur_y + 2), line4, font=_load_pil_font(15, bold=False, text=line4), fill=(190, 198, 210))
                if card.get("overlay_summary"):
                    line5 = f"Overlay: {_clip_label(card['overlay_summary'], 60)}"
                    dr.text((x0 + 10, cur_y + 26), line5, font=_load_pil_font(15, bold=False, text=line5), fill=(82, 255, 160))

        out_jpg = out_dir / f"{sheet_prefix}_{page_i + 1:02d}.jpg"
        canvas.save(out_jpg, format="JPEG", quality=88)
        sheet_paths.append(str(out_jpg.resolve()))

    for f in tmp_dir.glob("*.jpg"):
        f.unlink(missing_ok=True)
    try:
        tmp_dir.rmdir()
    except OSError:
        pass

    total_plan_shots = global_idx
    skipped_count = len(skipped_cached_shots)
    token_saving_pct = round((skipped_count / max(1, total_plan_shots)) * 100.0, 1) if incremental else 0.0
    manifest = {
        "plan_path": str(plan_path.resolve()),
        "plan_mtime": plan_path.stat().st_mtime,
        "plan_shots_hash": compute_plan_shots_hash(plan),
        "target_market": target_mkt,
        "global_topic": global_topic,
        "blind_mode": blind,
        "incremental_mode": incremental,
        "total_plan_shots": total_plan_shots,
        "skipped_cached_shots": skipped_count,
        "total_shots": len(shot_cards),
        "estimated_vlm_token_saving_pct": token_saving_pct,
        "sheets_count": len(sheet_paths),
        "sheets": sheet_paths,
        "shot_hashes": all_shot_hashes,
        "shot_keys": [f"{c['scene_id']}:{c['source_name']}:{c['start']}-{c['end']}" for c in shot_cards],
        "qa_hard_fail_rules": [
            "Foreground obstruction: chain-link fence, wire mesh, dirty train window frame, or utility pole blocking main subject",
            "Aspect defect: 4:3 pillarbox or letterbox black bars inside 16:9 / 9:16 frame",
            "Graphic layout defect: top headline clipped/touching topbar rule or bottom box colliding with burned-in telop zone",
            "Cold Open defect: opaque flat dark-navy chapter_card / text slide in 0-15s of Video-First channels",
        ],
    }
    manifest_name = "blind_verify_manifest.json" if blind else "verify_manifest.json"
    (out_dir / manifest_name).write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Semantic Visual-Commentary Matcher & Shot Inspector")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ins = sub.add_parser("inspect-shots", help="Extract scene-aware timestamped frames + paginated contact_sheet.jpg from a video")
    p_ins.add_argument("--video", required=True)
    p_ins.add_argument("--out-dir", required=True)
    p_ins.add_argument("--step", type=float, default=4.0)
    p_ins.add_argument("--max-frames", type=int, default=96)

    p_win = sub.add_parser("inspect-window", help="Extract 3-frame strip (START | MID | END) for a candidate [start, end] window")
    p_win.add_argument("--video", required=True)
    p_win.add_argument("--start", type=float, required=True)
    p_win.add_argument("--end", type=float, required=True)
    p_win.add_argument("--out", required=True)

    p_aud = sub.add_parser("audit-scenes", help="Audit scene-level visual-commentary alignment in script_plan.json")
    p_aud.add_argument("--plan", required=True)
    p_aud.add_argument("--strict-exit", action="store_true")
    p_aud.add_argument("--strict-cuts", action="store_true", help="Treat single cross-cut boundaries inside a shot as hard violations")
    p_aud.add_argument("--require-blind-qa", action="store_true", help="Require verify_sheets/blind_qa_verdict.json covering 100% of shots with PASS")

    p_ver = sub.add_parser("render-verify-sheet", help="Render 2x3 visual verification sheets pairing START|MID|END strips with dialogue")
    p_ver.add_argument("--plan", required=True)
    p_ver.add_argument("--out-dir", "--out", dest="out_dir", required=True)
    p_ver.add_argument("--per-page", type=int, default=6)
    p_ver.add_argument("--blind", action="store_true", help="Hide source title & self-declared visual_verified for unbiased frame audit")
    p_ver.add_argument("--incremental", action="store_true", help="Skip already-passed shots cached in blind_qa_cache.json to save VLM tokens")

    p_cache = sub.add_parser("mark-qa-cache", help="Persist verified shot hashes from verify manifest into blind_qa_cache.json")
    p_cache.add_argument("--out-dir", required=True)

    args = parser.parse_args()
    if args.cmd == "inspect-shots":
        res = extract_dense_timestamp_frames(
            Path(args.video), Path(args.out_dir), step_sec=args.step, max_frames=args.max_frames
        )
        print(json.dumps({"extracted_count": len(res), "contact_sheet": (res[0].get("contact_sheet_path", "") if res else ""), "frames": res}, ensure_ascii=False, indent=2))
    elif args.cmd == "inspect-window":
        rep = inspect_video_window(Path(args.video), args.start, args.end, Path(args.out))
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "audit-scenes":
        from channel_manager import load_channel_dna

        p_plan = Path(args.plan).resolve()
        plan = json.loads(p_plan.read_text(encoding="utf-8"))
        dna = load_channel_dna(plan.get("channel_id"))
        v_fmt = str(
            plan.get("video_format")
            or (dna.get("visual_and_editing_rules") or {}).get("default_video_format")
            or "short_9x16"
        ).strip().lower()
        stream_cfg = (dna.get("dual_video_streams") or {}).get(v_fmt) or {}
        vis_rules = dna.get("visual_and_editing_rules") or {}
        comp_policy = dna.get("compliance_policy") or {}
        max_cut_cfg = float(
            stream_cfg.get("max_single_cut_sec", vis_rules.get("max_single_cut_sec", 4.8))
        )
        rep = audit_scenes_semantic_alignment(
            plan,
            require_scenes=True,
            max_single_cut_sec=max_cut_cfg,
            video_format=v_fmt,
            plan_path=p_plan,
            require_spoken_anchor_match=bool(comp_policy.get("require_spoken_anchor_match", True)),
            strict_overlay_numeric_match=bool(comp_policy.get("strict_overlay_numeric_match", True)),
            strict_cut_boundary=bool(args.strict_cuts),
            require_blind_qa=bool(args.require_blind_qa),
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        if args.strict_exit and not rep["passed"]:
            raise SystemExit(2)
    elif args.cmd == "render-verify-sheet":
        rep = render_plan_verification_sheets(
            Path(args.plan),
            Path(args.out_dir),
            per_page=args.per_page,
            blind=bool(args.blind),
            incremental=bool(args.incremental),
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "mark-qa-cache":
        od = Path(args.out_dir).resolve()
        existing = load_blind_qa_cache(od)
        for mname in ("blind_verify_manifest.json", "verify_manifest.json"):
            mp = od / mname
            if mp.exists():
                mdata = json.loads(mp.read_text(encoding="utf-8"))
                for sk, sh_h in (mdata.get("shot_hashes") or {}).items():
                    if sh_h:
                        existing[sh_h] = {"shot_key": sk, "source": mname}
        saved = save_blind_qa_cache(od, existing)
        print(json.dumps({"cache_path": str(saved), "passed_count": len(existing)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
