#!/usr/bin/env python3
"""Offline unit tests for src/youtube_seo_intel.py (no live network calls)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import httpx

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import youtube_metadata as ym  # noqa: E402
import youtube_seo_intel as ysi  # noqa: E402


class TestYouTubeSeoIntel(unittest.TestCase):
    def test_01_fetch_youtube_autocomplete_parses_and_expands(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            q = request.url.params.get("q", "")
            if q == "vinfast":
                payload = ["vinfast", ["vinfast mỹ", "vinfast lỗ", "VinFast Mỹ"]]
            elif q.endswith("vì sao"):
                payload = [q, ["vinfast vì sao lỗ", "vinfast mỹ"]]
            else:
                payload = [q, [f"{q} 2026"]]
            return httpx.Response(200, json=payload)

        client = httpx.Client(transport=httpx.MockTransport(handler))
        res = ysi.fetch_youtube_autocomplete(
            "vinfast",
            lang="vi",
            geo="VN",
            expand_modifiers=True,
            max_modifiers=2,
            client=client,
        )
        client.close()

        self.assertEqual(res["seed_suggestions"], ["vinfast mỹ", "vinfast lỗ"])
        self.assertIn("vinfast vì sao lỗ", res["expanded_suggestions"])
        # Case-insensitive dedup across seed and expanded
        lows = [k.casefold() for k in res["all_keywords"]]
        self.assertEqual(len(lows), len(set(lows)))
        self.assertEqual(res["errors"], [])

    def test_02_analyze_title_structure_multilingual(self) -> None:
        vi = ysi.analyze_title_structure(
            "VinFast Lỗ 2,8 Tỷ USD: Vì Sao Vẫn Mở Nhà Máy?",
            target_query="vinfast lỗ",
        )
        self.assertTrue(vi["mobile_safe"])
        self.assertTrue(vi["front_loaded_query"])
        self.assertTrue(vi["has_question"])
        self.assertTrue(vi["has_number"])
        self.assertTrue(vi["has_separator"])
        self.assertIn("[N]", vi["skeleton"])

        ja = ysi.analyze_title_structure("なぜトヨタはEVに慎重なのか？【経済解説】", target_query="トヨタ EV")
        self.assertTrue(ja["is_cjk"])
        self.assertTrue(ja["mobile_safe"])
        self.assertTrue(ja["has_brackets"])
        self.assertTrue(ja["has_question"])

        en = ysi.analyze_title_structure("Why Intel Collapsed vs TSMC", target_query="Intel vs TSMC")
        self.assertTrue(en["has_versus"])
        self.assertTrue(en["has_curiosity_signal"])

    def test_03_score_video_seo_onpage_strong_vs_weak_and_zero_tags(self) -> None:
        strong_vid = {
            "title": "VinFast Lỗ Đậm: Vì Sao Vẫn Xây Nhà Máy? | Phân Tích",
            "description": (
                "VinFast lỗ tỷ đô nhưng vẫn xây nhà máy: nhìn vào dòng tiền và chuỗi cung ứng xe điện.\n\n"
                + ("Phân tích chuyên sâu dữ liệu tài chính công khai. " * 10)
                + "\n00:00 Mở đầu\n02:30 Dòng tiền\n05:00 Kết luận\n#VinFast #XeDien #KinhTe"
            ),
            "above_the_fold": "VinFast lỗ tỷ đô nhưng vẫn xây nhà máy: nhìn vào dòng tiền và chuỗi cung ứng xe điện.",
            "tags": ["vinfast", "xe dien", "phan tich kinh doanh", "nha may vinfast"],
            "hashtags": ["#VinFast", "#XeDien", "#KinhTe"],
            "chapters": [
                {"time": "00:00", "start_time": 0, "title": "Mở đầu"},
                {"time": "02:30", "start_time": 150, "title": "Dòng tiền"},
                {"time": "05:00", "start_time": 300, "title": "Kết luận"},
            ],
            "has_chapters_from_zero": True,
        }
        weak_zero_tag_vid = {
            "title": "Phân tích về một hãng xe điện mới ra mắt thị trường toàn cầu năm nay rất đáng chú ý",
            "description": "Tags: vinfast, xe dien, oto, tin tuc, moi nhat, hot nhat, phan tich, kinh te, thi truong",
            "above_the_fold": "Tags: vinfast, xe dien, oto, tin tuc",
            "tags": [],
            "hashtags": [],
            "chapters": [],
            "has_chapters_from_zero": False,
        }

        s_strong = ysi.score_video_seo_onpage(strong_vid, target_query="vinfast lỗ nhà máy")
        s_weak = ysi.score_video_seo_onpage(weak_zero_tag_vid, target_query="vinfast lỗ nhà máy")

        self.assertGreaterEqual(s_strong["score"], 80)
        self.assertEqual(s_strong["grade"], "A")
        self.assertLess(s_weak["score"], 40)
        self.assertTrue(s_weak["has_tag_dump_in_desc"])
        self.assertIn("0 tags", s_weak["tag_note"])

    def test_04_extract_and_sanitize_tags_filters_competitor_brands_and_enforces_budget(self) -> None:
        videos = [
            {
                "id": "v1",
                "search_rank": 1,
                "channel": "Drivegreen",
                "uploader_id": "@DrivegreenVN",
                "view_count": 200_000,
                "tags": [
                    "Drivegreen",
                    "drivegreenvn",
                    "vinfast",
                    "nhà máy vinfast tại mỹ",
                    "#xe_dien",
                    "xe,dien",
                    "xe<dien>",
                    "tiktok",
                ],
            },
            {
                "id": "v2",
                "search_rank": 2,
                "channel": "Mèo Giải Thích",
                "uploader_id": "@MeoGiaiThich",
                "view_count": 325_000,
                "tags": [
                    "Mèo Giải Thích",
                    "meo giai thich",
                    "vinfast",
                    "xe điện Trung Quốc",
                    "ô tô điện",
                ],
            },
        ]
        res = ysi.extract_and_sanitize_tags(
            videos,
            target_query="vinfast mỹ",
            autocomplete_keywords=["vinfast mỹ vì sao", "cổ phiếu vinfast"],
            own_brand_tags=["Góc Nhìn Của Vũ"],
            lang="vi",
            max_tags=12,
            max_budget=450,
        )

        safe = res["recommended_safe_tags"]
        low_safe = [t.casefold() for t in safe]
        self.assertIn("góc nhìn của vũ", low_safe)
        self.assertNotIn("drivegreen", low_safe)
        self.assertNotIn("drivegreenvn", low_safe)
        self.assertNotIn("mèo giải thích", low_safe)
        self.assertNotIn("meo giai thich", low_safe)
        self.assertNotIn("tiktok", low_safe)
        self.assertTrue(all("#" not in t and "," not in t and "<" not in t and ">" not in t for t in safe))
        self.assertLessEqual(res["budget_chars"], 450)
        self.assertEqual(res["budget_chars"], ym.compute_youtube_tags_budget(safe))

        reasons = {(x["tag"].casefold(), x["reason"]) for x in res["filtered_out_tags"]}
        self.assertIn(("drivegreen", "competitor_brand_name"), reasons)
        self.assertIn(("mèo giải thích", "competitor_brand_name"), reasons)
        self.assertIn(("tiktok", "rival_platform"), reasons)
        self.assertIn(("#xe_dien", "forbidden_chars"), reasons)
        self.assertIn(("xe,dien", "forbidden_chars"), reasons)
        self.assertIn(("xe<dien>", "forbidden_chars"), reasons)

    def test_05_synthesize_title_playbook_and_opportunity(self) -> None:
        videos = [
            {
                "id": "a",
                "search_rank": 1,
                "channel": "Kenh A",
                "subs": 40_000,
                "view_count": 120_000,
                "views_per_day": 1200.0,
                "views_to_subs_ratio": 3.0,
                "title": "VinFast Lỗ 2,8 Tỷ USD: Vì Sao Vẫn Mở Rộng?",
                "has_chapters_from_zero": False,
                "tags": [],
                "seo_audit": {"score": 52, "title_analysis": {"mobile_safe": True}},
            },
            {
                "id": "b",
                "search_rank": 2,
                "channel": "Kenh B",
                "subs": 60_000,
                "view_count": 80_000,
                "views_per_day": 600.0,
                "views_to_subs_ratio": 1.33,
                "title": "Giải Mã Chiến Lược Xe Điện VinFast Và BYD",
                "has_chapters_from_zero": False,
                "tags": ["vinfast"],
                "seo_audit": {"score": 58, "title_analysis": {"mobile_safe": True}},
            },
        ]
        playbook = ysi.synthesize_title_playbook(videos, target_query="vinfast lỗ", lang="vi")
        self.assertEqual(playbook["sample_size"], 2)
        self.assertEqual(len(playbook["ab_title_blueprints"]), 3)
        self.assertGreater(playbook["length_stats"]["median"], 20)

        opp = ysi.compute_keyword_opportunity(
            "vinfast lỗ",
            videos,
            {"all_keywords": ["vinfast lỗ", "vinfast lỗ bao nhiêu", "vì sao vinfast lỗ"]},
        )
        self.assertGreaterEqual(opp["opportunity_score"], 50)
        self.assertEqual(opp["difficulty"], "Low")
        self.assertTrue(any("Chapters" in g for g in opp["serp_gaps"]))

    def test_06_enrich_plan_with_seo_passes_audit_youtube_metadata(self) -> None:
        report = {
            "tag_intel": {
                "recommended_safe_tags": [
                    "Góc Nhìn Của Vũ",
                    "vinfast mỹ",
                    "nhà máy vinfast",
                    "xe điện",
                    "xe dien",
                ]
            }
        }
        plan_obj = {
            "title_options": [
                "VinFast Lỗ Tỷ Đô: Vì Sao Vẫn Xây Nhà Máy Ở Mỹ?",
                "Giải Mã Canh Bạc Chuỗi Cung Ứng Xe Điện VinFast",
                "Áp Lực Tồn Kho Và Bài Toán Quy Mô Xe Điện",
            ],
            "video_description": "Vì sao VinFast vẫn đầu tư mở rộng nhà máy giữa áp lực lỗ lũy kế? Phân tích cấu trúc vốn và thị trường xe điện.",
            "youtube_tags": ["Góc Nhìn Của Vũ", "goc nhin cua vu"],
            "hashtags": ["GocNhinCuaVu", "VinFast", "XeDien"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "script_plan.json"
            p.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=2), encoding="utf-8")
            out = ysi.enrich_plan_with_seo(p, report, mode="merge")
            self.assertEqual(out["audit"]["hard_errors"], [])
            self.assertLessEqual(out["tags_budget"], ym.YOUTUBE_TAGS_SAFE_MAX)
            saved = json.loads(p.read_text(encoding="utf-8"))
            self.assertIn("nhà máy vinfast", saved["youtube_tags"])

    def test_07_render_seo_report_markdown_has_all_sections(self) -> None:
        report = {
            "generated_at": "2026-12-04T10:00:00+00:00",
            "locale": {"channel_id": "goc_nhin_vu", "lang": "vi", "gl": "VN"},
            "topic": "vinfast lỗ",
            "opportunity": {
                "opportunity_score": 76,
                "difficulty": "Low",
                "median_top_subs": 45000,
                "median_views_per_day": 900.0,
                "avg_top_seo_score": 55.0,
                "serp_gaps": ["Thiếu Chapters từ 00:00"],
            },
            "autocomplete": {
                "seed_suggestions": ["vinfast lỗ bao nhiêu"],
                "expanded_suggestions": ["vinfast lỗ vì sao"],
                "all_keywords": ["vinfast lỗ bao nhiêu", "vinfast lỗ vì sao"],
            },
            "top_videos": [
                {
                    "id": "v1",
                    "url": "https://www.youtube.com/watch?v=v1",
                    "search_rank": 1,
                    "channel": "Demo",
                    "subs": 45000,
                    "title": "Vì Sao VinFast Lỗ?",
                    "view_count": 90000,
                    "views_per_day": 900.0,
                    "tags": ["vinfast"],
                    "chapters": [],
                    "has_chapters_from_zero": False,
                    "seo_audit": {"score": 55, "grade": "C"},
                }
            ],
            "competitor_channels": [],
            "title_playbook": {
                "length_stats": {"min": 18, "median": 18, "max": 18, "mobile_safe_pct": 100.0, "front_loaded_pct": 100.0, "curiosity_pct": 100.0},
                "formula_distribution": {"question_why": 100.0},
                "ab_title_blueprints": [{"angle": "1. Nghịch lý", "template": "Test"}],
            },
            "tag_intel": {
                "recommended_safe_tags": ["Góc Nhìn Của Vũ", "vinfast"],
                "recommended_tags_csv": "Góc Nhìn Của Vũ, vinfast",
                "budget_chars": 26,
                "hard_limit": 500,
                "filtered_out_tags": [{"tag": "Demo", "reason": "competitor_brand_name", "source_channel": "Demo"}],
                "per_video_raw_tags": [{"search_rank": 1, "channel": "Demo", "view_count": 90000, "raw_tags": ["vinfast"]}],
            },
        }
        md = ysi.render_seo_report_markdown(report)
        self.assertIn("## 1. Từ Khóa Tìm Kiếm Thực Tế Từ YouTube Autocomplete", md)
        self.assertIn("## 2. Kiểm Định SEO Top Video Đối Thủ", md)
        self.assertIn("## 4. Công Thức Đặt Tiêu Đề Từ Đối Thủ & Gợi Ý 3 Góc A/B", md)
        self.assertIn("## 5. Bộ Thẻ Video YouTube (`youtube_tags`) Đã Lọc Sạch Để Copy", md)
        self.assertIn("Góc Nhìn Của Vũ, vinfast", md)
        self.assertIn("competitor_brand_name", md)


if __name__ == "__main__":
    unittest.main()
