#!/usr/bin/env python3
"""Unit tests for src/channel_skill_extractor.py (no live network required)."""

from __future__ import annotations

import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import channel_skill_extractor as cse  # noqa: E402


class TestChannelSkillExtractor(unittest.TestCase):
    def test_analyze_winners_vs_losers_splits_and_computes_lift(self) -> None:
        uploads = [
            {"id": "w1", "url": "u1", "title": "Why Maritime Empire Collapsed [3D Map]", "view_count": 400_000, "duration_sec": 1500},
            {"id": "w2", "url": "u2", "title": "Why Trade Strait Changed History [3D Map]", "view_count": 320_000, "duration_sec": 1380},
            {"id": "w3", "url": "u3", "title": "Why This Ancient Fleet Vanished (2026)", "view_count": 260_000, "duration_sec": 1440},
            {"id": "m1", "url": "u4", "title": "Short History Update", "view_count": 50_000, "duration_sec": 480},
            {"id": "m2", "url": "u5", "title": "Quick Geography Fact", "view_count": 40_000, "duration_sec": 420},
            {"id": "l1", "url": "u6", "title": "Channel Vlog Q&A", "view_count": 12_000, "duration_sec": 300},
            {"id": "l2", "url": "u7", "title": "Behind the Scenes Clip", "view_count": 10_000, "duration_sec": 240},
            {"id": "l3", "url": "u8", "title": "Audio Test Stream", "view_count": 8_000, "duration_sec": 180},
        ]
        res = cse.analyze_winners_vs_losers(uploads, subs=85_000)

        self.assertEqual(res["sample_size"], 8)
        self.assertEqual(res["median_views"], 45_000)
        self.assertEqual(len(res["winners"]), 3)
        self.assertEqual(len(res["losers"]), 3)
        self.assertGreater(res["winner_median_duration_min"], res["loser_median_duration_min"])
        self.assertGreater(res["duration_lift_ratio"], 20.0)
        tokens = {t["token"] for t in res["winning_tokens"]}
        self.assertIn("map", tokens)
        self.assertGreater(res["structural_title_patterns"]["has_brackets_pct"], 50.0)

    def test_measure_transcript_dna_en_and_ja(self) -> None:
        en_text = (
            'Why did a fleet of 300 ships vanish overnight in 1642? "Nobody survived," said the captain. '
            "The sea floor hid the truth for three centuries. Every map omitted the reef."
        )
        en_dna = cse.measure_transcript_dna(en_text, duration_sec=60)
        self.assertFalse(en_dna["is_cjk_heavy"])
        self.assertEqual(en_dna["unit_label"], "words/min")
        self.assertGreater(en_dna["word_count"], 20)
        self.assertEqual(en_dna["quote_count"], 1)
        self.assertEqual(en_dna["hook_pattern"], "question_paradox")

        ja_text = (
            "なぜ現代の大国は昔のように植民地を作らなくなったのでしょうか？"
            "「実はコストが合わなくなったのです」と専門家は語ります。1950年以降、経済構造が大きく変わりました。"
        )
        ja_dna = cse.measure_transcript_dna(ja_text, duration_sec=60)
        self.assertTrue(ja_dna["is_cjk_heavy"])
        self.assertEqual(ja_dna["unit_label"], "chars/min")
        self.assertEqual(ja_dna["quote_count"], 1)
        self.assertEqual(ja_dna["hook_pattern"], "question_paradox")
        self.assertEqual(ja_dna["sentence_count"], 3)

    def test_generate_twin_skills_compliance_and_zips(self) -> None:
        dna_report = {
            "generated_at": "2026-12-03T00:00:00+00:00",
            "channel_title": "DeepSeaHistory",
            "channel_url": "https://www.youtube.com/@DeepSeaHistory",
            "subs": 95_000,
            "winners_vs_losers": {
                "sample_size": 10,
                "median_views": 30_000,
                "winner_avg_views": 280_000,
                "loser_avg_views": 14_000,
                "winner_median_duration_min": 22.0,
                "loser_median_duration_min": 6.5,
                "duration_lift_ratio": 20.0,
                "winning_tokens": [{"token": "mystery", "winner_hits": 3, "loser_hits": 0, "lift": 10.0}],
                "structural_title_patterns": {
                    "has_number_pct": 66.7,
                    "has_brackets_pct": 33.3,
                    "has_question_pct": 66.7,
                    "has_separator_pct": 33.3,
                },
                "winners": [
                    {
                        "id": "abc12345678",
                        "title": "Why 12 Ships Vanished in 1945?",
                        "view_count": 280_000,
                        "duration_sec": 1320,
                        "outlier_vs_channel": 9.33,
                        "url": "https://www.youtube.com/watch?v=abc12345678",
                    }
                ],
                "losers": [
                    {
                        "id": "def12345678",
                        "title": "Quick Ship Fact",
                        "view_count": 14_000,
                        "duration_sec": 390,
                        "outlier_vs_channel": 0.47,
                        "url": "https://www.youtube.com/watch?v=def12345678",
                    }
                ],
            },
            "transcript_dnas": [],
            "avg_sentence_length": 17.5,
            "avg_quote_count": 14,
            "dominant_hook_pattern": "question_paradox",
            "visual_pacing": None,
            "visual_classification": {
                "production_mode": "code_map_3d",
                "pipeline_engine": "src/map_animator.py + src/doc_renderer.py",
                "requires_vn_map_sovereignty_gate": True,
            },
        }

        with tempfile.TemporaryDirectory() as tmp:
            res = cse.generate_twin_skills_from_dna(
                dna_report=dna_report,
                target_market="id",
                slug="maritim-test",
                out_dir=Path(tmp),
                zip_output=True,
                install_workspace_skills=False,
            )
            kb_md = Path(res["kichban_skill_md"])
            td_md = Path(res["tieu_de_skill_md"])
            kb_zip = Path(res["kichban_zip"])
            td_zip = Path(res["tieu_de_zip"])

            self.assertTrue(kb_md.is_file())
            self.assertTrue(td_md.is_file())
            self.assertTrue(kb_zip.is_file())
            self.assertTrue(td_zip.is_file())

            kb_txt = kb_md.read_text(encoding="utf-8")
            td_txt = td_md.read_text(encoding="utf-8")

            self.assertIn("international", kb_txt)
            self.assertIn("show_vn_islands: false", kb_txt)
            self.assertNotIn("show_vn_islands: true", kb_txt)
            self.assertIn("international", td_txt)
            self.assertIn("show_vn_islands: false", td_txt)
            self.assertNotIn("show_vn_islands: true", td_txt)
            self.assertNotIn("/mnt/user-data/uploads", td_txt)

            # Strict AGENTS.md check: no '<' or '>' in YouTube metadata section
            meta_part = td_txt.split("## 3. Quy Chuẩn Metadata YouTube", 1)[1]
            self.assertNotIn("<", meta_part)
            self.assertNotIn(">", meta_part)

            with zipfile.ZipFile(kb_zip, "r") as zf:
                self.assertIn("kichban-maritim-test/SKILL.md", set(zf.namelist()))
                self.assertIn("kichban-maritim-test/references/cau-truc-va-motif.md", set(zf.namelist()))
            with zipfile.ZipFile(td_zip, "r") as zf:
                self.assertIn("tieu-de-thumb-maritim-test/SKILL.md", set(zf.namelist()))
                self.assertIn("tieu-de-thumb-maritim-test/references/du-lieu-doi-thu.md", set(zf.namelist()))

        # Vietnam market ('vi') MUST still enforce Hoàng Sa & Trường Sa
        with tempfile.TemporaryDirectory() as tmp_vi:
            res_vi = cse.generate_twin_skills_from_dna(
                dna_report=dna_report,
                target_market="vi",
                slug="ban-do-vi-test",
                out_dir=Path(tmp_vi),
                zip_output=False,
                install_workspace_skills=False,
            )
            kb_vi = Path(res_vi["kichban_skill_md"]).read_text(encoding="utf-8")
            td_vi = Path(res_vi["tieu_de_skill_md"]).read_text(encoding="utf-8")
            self.assertIn("Hoàng Sa", kb_vi)
            self.assertIn("Trường Sa", kb_vi)
            self.assertIn("show_vn_islands: true", kb_vi)
            self.assertIn("Hoàng Sa", td_vi)
            self.assertIn("Trường Sa", td_vi)
            self.assertIn("show_vn_islands: true", td_vi)

    def test_save_transcript_artifacts_writes_timed_txt_and_json(self) -> None:
        raw_transcripts = [
            {
                "available": True,
                "video_id": "vid001",
                "title": "Sample Winner Video",
                "language": "ja-orig",
                "duration_sec": 120,
                "chapters": [{"start_time": 0, "title": "Intro"}, {"start_time": 45, "title": "Mechanism"}],
                "segments": [
                    {"start_sec": 0.5, "text": "Why do restaurants fail?"},
                    {"start_sec": 8.2, "text": "Fixed costs rise faster than revenue."},
                ],
                "full_text": "Why do restaurants fail? Fixed costs rise faster than revenue.",
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            saved = cse.save_transcript_artifacts(raw_transcripts, Path(tmp))
            self.assertEqual(len(saved), 1)
            txt_p = Path(saved[0]["timed_txt_path"])
            json_p = Path(saved[0]["json_path"])
            self.assertTrue(txt_p.is_file())
            self.assertTrue(json_p.is_file())
            txt_content = txt_p.read_text(encoding="utf-8")
            self.assertIn("[00:00]", txt_content)
            self.assertIn("[00:08]", txt_content)
            self.assertIn("Chapters:", txt_content)

    def test_generate_twin_skills_with_deep_analysis_injects_real_blueprint(self) -> None:
        dna_report = {
            "generated_at": "2026-12-03T00:00:00+00:00",
            "channel_title": "Paradoxa",
            "channel_url": "https://www.youtube.com/channel/UC123",
            "subs": 7110,
            "winners_vs_losers": {
                "sample_size": 12,
                "median_views": 36000,
                "winner_avg_views": 353667,
                "loser_avg_views": 3267,
                "winner_median_duration_min": 12.9,
                "loser_median_duration_min": 14.7,
                "duration_lift_ratio": 108.25,
                "winning_tokens": [{"token": "paradox", "winner_hits": 2, "loser_hits": 0, "lift": 10.0}],
                "structural_title_patterns": {"has_number_pct": 33.3, "has_brackets_pct": 33.3, "has_question_pct": 100.0, "has_separator_pct": 0.0},
                "winners": [{"id": "NPeOtrRYFoE", "title": "Why Michelin Hurts?", "view_count": 594000, "duration_sec": 774, "outlier_vs_channel": 16.5, "url": "u"}],
                "losers": [{"id": "low1", "title": "Bad Boss", "view_count": 3800, "duration_sec": 891, "outlier_vs_channel": 0.11, "url": "u2"}],
            },
            "transcript_dnas": [],
            "avg_sentence_length": 49.5,
            "avg_quote_count": 18,
            "dominant_hook_pattern": "question_paradox",
            "visual_pacing": {"available": True, "cuts_per_minute": 14.5, "avg_shot_sec": 4.14},
            "visual_classification": {"production_mode": "multi_source_broll", "pipeline_engine": "src/video_builder.py"},
        }
        deep_analysis = {
            "narrative_beats": [
                {"beat": "Hook Nghịch Lý", "time_range": "00:00-00:45", "pct": "6%", "technique": "Cross-domain paradox < 100 > 50", "example_from_source": "Michelin vs Literary Prize"}
            ],
            "retention_devices": ["Open loop trước mỗi chuyển đoạn"],
            "visual_style_blueprint": {
                "observed_format": "Motion graphics 2D minh họa + biểu đồ kinh tế",
                "color_palette": "Nền kem #F5F1E8 + chữ đen + nhấn đỏ",
                "on_screen_text_and_charts": "Chữ ngắn 3-5 từ + chart tăng giảm",
                "local_pipeline_mapping": "remotion/ + src/editorial_graphics.py + B-roll",
            },
            "thumbnail_ctr_formula": {
                "winner_visual_patterns": ["1 vật thể biểu tượng lớn bên trái + 4 chữ Nhật vàng trắng"],
                "loser_antipatterns": ["Chữ quá nhỏ <= 5 từ nhưng dàn trải thiếu tương phản"],
                "text_on_thumb_rules": "Giữ 3-5 từ, không < hay >",
                "title_thumb_synergy": "Thumbnail đặt câu hỏi nghịch lý -> Tiêu đề giải thích cơ chế",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            res = cse.generate_twin_skills_from_dna(
                dna_report=dna_report,
                target_market="vi",
                slug="v2-test",
                out_dir=Path(tmp),
                zip_output=True,
                install_workspace_skills=False,
                deep_analysis=deep_analysis,
            )
            kb_txt = Path(res["kichban_skill_md"]).read_text(encoding="utf-8")
            td_txt = Path(res["tieu_de_skill_md"]).read_text(encoding="utf-8")
            self.assertIn("narrative_beats", kb_txt)
            self.assertIn("visual_style_blueprint", kb_txt)
            self.assertIn("Open loop", kb_txt)
            self.assertIn("14.5 cuts/min", kb_txt)
            self.assertIn("thumbnail_ctr_formula", td_txt)
            meta_part = td_txt.split("## 3. Quy Chuẩn Metadata YouTube", 1)[1]
            self.assertNotIn("<", meta_part)
            self.assertNotIn(">", meta_part)
            # Also check injected thumbnail formula before ## 3 was sanitized of < and >
            self.assertNotIn("< hay >", td_txt)
            self.assertTrue((Path(tmp) / "v2-test" / "deep_analysis.json").is_file())


if __name__ == "__main__":
    unittest.main()
