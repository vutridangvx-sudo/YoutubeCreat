#!/usr/bin/env python3
"""Unit tests for the 5 YouTube Studio right-sidebar elements in `youtube_metadata.py` & `video_builder.py`."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_manager import load_channel_dna  # noqa: E402
from timeline_manifest import (  # noqa: E402
    compile_manifest_to_script_plan,
    compile_script_plan_to_manifest,
)
from video_builder import write_post_package  # noqa: E402
from youtube_metadata import (  # noqa: E402
    audit_youtube_metadata,
    build_youtube_studio_elements_markdown,
    extract_youtube_studio_elements,
    resolve_youtube_category_spec,
)


class TestYouTubeStudioElements(unittest.TestCase):
    def test_01_valid_explicit_elements_and_post_package_render(self) -> None:
        plan = {
            "project_name": "demo_studio_elements",
            "channel_id": "goc_nhin_vu",
            "video_format": "long_16x9",
            "title_options": [
                "Vì Sao Kho Tiền 14 Triệu Tỷ Đầy Mà Lãi Vay Mua Nhà Lên 15%?",
                "Cú Sốc Sau 24 Tháng Ân Hạn: Ai Đang Gánh Chi Phí Vốn?",
                "Nghịch Lý Thanh Khoản Ngân Hàng Và Lãi Suất Thả Nổi Cuối 2026",
            ],
            "video_description": (
                "Kho tiền gửi vượt 14 triệu tỷ nhưng lãi vay thả nổi vẫn vọt lên 14–15%.\n\n"
                "00:00 Cú sốc sau 24 tháng ân hạn\n"
                "02:10 Nghịch lý tiền gửi kỷ lục\n"
                "04:30 Cấu trúc kỳ hạn nguồn vốn\n"
                "07:15 Bài học từ thị trường Đông Á\n"
                "09:20 Hai chỉ báo tự vệ năm 2027"
            ),
            "youtube_tags": ["Góc Nhìn Của Vũ", "lãi suất thả nổi", "ân hạn nợ gốc"],
            "hashtags": ["GocNhinCuaVu", "KinhTeViMo", "LaiSuat"],
            "publish_schedule": {
                "visibility": "scheduled",
                "premiere": False,
                "target_window_local": "20:00 Thứ Năm",
                "vn_time_window": "20:00 giờ VN (UTC+7)",
            },
            "end_screen": {
                "duration_sec": 15,
                "elements": [
                    {"type": "video_best_for_viewer", "note": "Tự khớp người xem"},
                    {"type": "playlist", "target_hint": "Chuỗi Kinh tế - Dòng tiền"},
                    {"type": "subscribe", "note": "Đăng ký kênh"},
                ],
                "verbal_bridge": "Mời bạn xem tiếp phân tích cấu trúc tín dụng ở góc màn hình.",
            },
            "info_cards": [
                {
                    "time": "04:30",
                    "card_type": "video",
                    "target_hint": "Tập giải mã tỷ lệ LDR ngân hàng",
                    "teaser_text": "Vì sao ngân hàng thiếu vốn dài",
                    "custom_message": "Xem tiếp bài toán kỳ hạn vốn",
                }
            ],
            "video_quizzes": [
                {
                    "time": "03:10",
                    "question": "Khi hết 24 tháng ân hạn nợ gốc và lãi ưu đãi, khoản trả hàng tháng tăng vọt vì hai yếu tố nào cộng hưởng?",
                    "options": [
                        "Chỉ do phí phạt trả nợ trước hạn",
                        "Lãi suất chuyển sang thả nổi cộng với bắt đầu trả nợ gốc",
                        "Do thuế chuyển nhượng bất động sản tăng gấp đôi",
                        "Do ngân hàng rút ngắn một nửa thời hạn vay",
                    ],
                    "correct_index": 1,
                    "explanation": "Người vay chịu tác động kép: vừa bắt đầu phải trả phần nợ gốc hàng tháng, vừa chịu biên độ lãi thả nổi cao hơn mức ưu đãi đầu kỳ.",
                }
            ],
        }
        rep = audit_youtube_metadata(plan)
        self.assertEqual(rep["hard_errors"], [])
        self.assertEqual(rep["stats"]["info_cards_count"], 1)
        self.assertEqual(rep["stats"]["video_quizzes_count"], 1)
        self.assertTrue(rep["stats"]["has_publish_schedule"])
        self.assertTrue(rep["stats"]["has_end_screen"])

        dna = load_channel_dna("goc_nhin_vu")
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            mp4 = run_dir / "final_long_16x9.mp4"
            mp4.write_bytes(b"fake_mp4")
            srt = run_dir / "subtitles.srt"
            srt.write_text(
                "1\n00:00:00,000 --> 00:00:03,500\nKho tiền 14 triệu tỷ đồng.\n\n"
                "2\n00:00:03,600 --> 00:00:07,200\nLãi vay lên 15%.\n",
                encoding="utf-8",
            )
            post_md = run_dir / "post_package.md"
            write_post_package(plan, mp4, 608.0, post_md, dna=dna)
            txt = post_md.read_text(encoding="utf-8")

            self.assertIn("File Phụ đề sạch (.srt — tải lên mục Phụ đề YouTube Studio):", txt)
            self.assertIn("**Danh mục YouTube Studio (`Hiện thêm → Danh mục`):** **`Giáo dục`** (`Education` · ID `27`)", txt)
            self.assertIn("## 3b. Thông Số Cài Đặt YouTube Studio", txt)
            self.assertIn("### 3b.0. Danh mục Video (`Hiện thêm → Danh mục`)", txt)
            self.assertIn("### 3b.1. Chế độ hiển thị (`Đã lên lịch`)", txt)
            self.assertIn("### 3b.2. Phụ đề (`Subtitles`)", txt)
            self.assertIn("`2` câu", txt)
            self.assertIn("### 3b.3. Màn hình kết thúc (`End screen`)", txt)
            self.assertIn("`09:53 – 10:08`", txt)
            self.assertIn("### 3b.4. Thẻ thông tin chữ `(i)`", txt)
            self.assertIn("Vì sao ngân hàng thiếu vốn dài", txt)
            self.assertIn("### 3b.5. Câu đố vui (`Quiz`", txt)
            self.assertIn("[ĐÁP ÁN ĐÚNG ✓]", txt)
            self.assertNotIn("<", txt)
            self.assertNotIn(">", txt.replace("> ", ""))

    def test_02_hard_limit_violations_caught(self) -> None:
        bad_plan = {
            "channel_id": "hokai_keizai_jp",
            "video_format": "long_16x9",
            "title_options": ["なぜ行列の高級食パン店は一斉に消えたのか？構造の罠"],
            "video_description": "00:00 導入\n01:30 第1章\n03:00 第2章\n05:00 第3章\n07:00 結論",
            "publish_schedule": {"visibility": "invalid_mode", "note": "Giờ đăng -> 19:00"},
            "end_screen": {"duration_sec": 28, "elements": [1, 2, 3, 4, 5]},
            "info_cards": [
                {
                    "time": "00:15",
                    "card_type": "video",
                    "teaser_text": "Chuỗi ký tự dài vượt quá giới hạn 30 ký tự của YouTube Studio",
                    "custom_message": "Chứa ký tự cấm <script>",
                }
            ],
            "video_quizzes": [
                {
                    "time": "99:99",
                    "question": "Câu hỏi chứa dấu cấm -> sai chuẩn?",
                    "options": [
                        "Đáp án duy nhất dài quá 80 ký tự " + ("A" * 60),
                    ],
                    "correct_index": 3,
                    "explanation": "X" * 510,
                }
            ],
        }
        rep = audit_youtube_metadata(bad_plan)
        joined_err = "\n".join(rep["hard_errors"])
        self.assertIn("publish_schedule.visibility", joined_err)
        self.assertIn("publish_schedule.note", joined_err)
        self.assertIn("end_screen.duration_sec", joined_err)
        self.assertIn("end_screen.elements", joined_err)
        self.assertIn("teaser_text` dài", joined_err)
        self.assertIn("custom_message` chứa `<`", joined_err)
        self.assertIn("video_quizzes[1].time", joined_err)
        self.assertIn("video_quizzes[1].question` chứa `<`", joined_err)
        self.assertIn("video_quizzes[1].options` có 1 lựa chọn", joined_err)
        self.assertIn("options[1]` dài", joined_err)
        self.assertIn("correct_index", joined_err)
        self.assertIn("explanation` dài", joined_err)
        self.assertTrue(any("00:15" in w for w in rep["warnings"]))

    def test_03_market_localization_sleep_and_short_modes(self) -> None:
        ja_dna = load_channel_dna("hokai_keizai_jp")
        ja_md = build_youtube_studio_elements_markdown(
            {"channel_id": "hokai_keizai_jp", "video_format": "long_16x9"},
            duration_s=540.0,
            dna=ja_dna,
        )
        self.assertIn("17:00–19:30 giờ VN", ja_md)
        self.assertIn("telop cháy trên hình", ja_md)
        self.assertIn("`08:45 – 09:00`", ja_md)

        sleep_dna = load_channel_dna("kosmos_nauka_pl")
        sleep_md = build_youtube_studio_elements_markdown(
            {"channel_id": "kosmos_nauka_pl", "video_format": "long_16x9"},
            duration_s=1200.0,
            dna=sleep_dna,
        )
        self.assertIn("21:30–23:00 giờ Ba Lan", sleep_md)
        self.assertIn("Không bật Câu đố vui giữa/cuối video", sleep_md)

        de_sleep_dna = load_channel_dna("kosmos_wissen_de")
        de_sleep_md = build_youtube_studio_elements_markdown(
            {"channel_id": "kosmos_wissen_de", "video_format": "long_16x9"},
            duration_s=1200.0,
            dna=de_sleep_dna,
        )
        self.assertIn("21:30–23:00 giờ Đức", de_sleep_md)
        self.assertIn("Không bật Câu đố vui giữa/cuối video", de_sleep_md)

        short_md = build_youtube_studio_elements_markdown(
            {"channel_id": "goc_nhin_vu", "video_format": "short_9x16"},
            duration_s=52.0,
            dna=load_channel_dna("goc_nhin_vu"),
        )
        self.assertIn("Không gắn Màn hình kết thúc 16:9", short_md)
        self.assertIn("Related video", short_md)

    def test_04_manifest_roundtrip_preserves_studio_elements(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            plan_in = tdir / "script_plan.json"
            manifest_mid = tdir / "timeline_manifest.json"
            plan_out = tdir / "roundtrip_plan.json"
            plan_data = {
                "project_name": "rt_test",
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "title_options": ["Tiêu đề kiểm thử vòng lặp Manifest"],
                "video_description": "00:00 Mở đầu\n01:00 Thân bài\n02:00 Kết bài",
                "publish_schedule": {"visibility": "scheduled", "vn_time_window": "20:00 giờ VN"},
                "end_screen": {"duration_sec": 14},
                "info_cards": [{"time": "01:15", "card_type": "video", "teaser_text": "Xem thêm cơ chế"}],
                "video_quizzes": [
                    {
                        "time": "01:05",
                        "question": "Đâu là tỷ lệ đúng?",
                        "options": ["10%", "25%", "70%"],
                        "correct_index": 2,
                        "explanation": "Theo dữ liệu thực tế là 70%.",
                    }
                ],
                "scenes": [
                    {"narration": "Câu dẫn mở màn với tỷ lệ 70%."},
                ],
            }
            import json

            plan_in.write_text(json.dumps(plan_data, ensure_ascii=False, indent=2), encoding="utf-8")
            compile_script_plan_to_manifest(plan_in, manifest_mid)
            rt = compile_manifest_to_script_plan(manifest_mid, plan_out)
            elems = extract_youtube_studio_elements(rt)
            self.assertEqual(elems["publish_schedule"]["vn_time_window"], "20:00 giờ VN")
            self.assertEqual(elems["end_screen"]["duration_sec"], 14)
            self.assertEqual(len(elems["info_cards"]), 1)
            self.assertEqual(len(elems["video_quizzes"]), 1)
            self.assertEqual(elems["video_quizzes"][0]["correct_index"], 2)

    def test_05_youtube_category_resolution_pillar_switch_and_warnings(self) -> None:
        # 1. Economics/commentary channel default -> Education (27) + Concept overview
        vu_cat = resolve_youtube_category_spec({"channel_id": "goc_nhin_vu"}, dna=load_channel_dna("goc_nhin_vu"))
        self.assertEqual(vu_cat["category_key"], "education")
        self.assertEqual(vu_cat["category_id"], 27)
        self.assertEqual(vu_cat["label_vi"], "Giáo dục")
        self.assertEqual(vu_cat["education_type_vi"], "Tổng quan về khái niệm")

        # 2. Pillar-aware auto-switch on goc_nhin_vu (`cong_nghe_ai` -> Science & Technology 28)
        vu_tech = resolve_youtube_category_spec(
            {"channel_id": "goc_nhin_vu", "pillar": "cong_nghe_ai"},
            dna=load_channel_dna("goc_nhin_vu"),
        )
        self.assertEqual(vu_tech["category_key"], "science_technology")
        self.assertEqual(vu_tech["category_id"], 28)
        self.assertEqual(vu_tech["label_vi"], "Khoa học và công nghệ")

        # 3. Polish space channel -> Science & Technology (`Nauka i technika`, ID 28)
        pl_space = resolve_youtube_category_spec(
            {"channel_id": "kosmos_nauka_pl"},
            dna=load_channel_dna("kosmos_nauka_pl"),
        )
        self.assertEqual(pl_space["category_id"], 28)
        self.assertEqual(pl_space["label_market"], "Nauka i technika")

        # 3b. German space channel -> Science & Technology (`Wissenschaft & Technik`, ID 28)
        de_space = resolve_youtube_category_spec(
            {"channel_id": "kosmos_wissen_de"},
            dna=load_channel_dna("kosmos_wissen_de"),
        )
        self.assertEqual(de_space["category_id"], 28)
        self.assertEqual(de_space["label_market"], "Wissenschaft & Technik")

        # 4. Polish household finance -> Education (`Edukacja`, ID 27) + Real-life application
        pl_fin = resolve_youtube_category_spec(
            {"channel_id": "rozsadny_portfel_pl"},
            dna=load_channel_dna("rozsadny_portfel_pl"),
        )
        self.assertEqual(pl_fin["category_id"], 27)
        self.assertEqual(pl_fin["education_type_key"], "real_life_application")

        # 5. Invalid category -> hard error; News & Politics on analysis channel -> warning
        rep_bad_cat = audit_youtube_metadata(
            {
                "channel_id": "goc_nhin_vu",
                "title_options": ["Kiểm tra danh mục không tồn tại"],
                "youtube_category": "danh_muc_ao",
            }
        )
        self.assertTrue(any("youtube_category" in e for e in rep_bad_cat["hard_errors"]))

        rep_news_warn = audit_youtube_metadata(
            {
                "channel_id": "goc_nhin_vu",
                "title_options": ["Kiểm tra cảnh báo chọn nhầm Tin tức và chính trị"],
                "youtube_category": "Tin tức và chính trị",
            }
        )
        self.assertEqual(rep_news_warn["hard_errors"], [])
        self.assertEqual(rep_news_warn["stats"]["youtube_category_id"], 25)
        self.assertTrue(any("Tin tức và chính trị" in w for w in rep_news_warn["warnings"]))


if __name__ == "__main__":
    unittest.main()
