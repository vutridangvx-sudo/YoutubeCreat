import json
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from compliance_guard import audit_hook_and_outro_slop
from graphics_guard import audit_graphics_and_visual_mix
from packaging_guard import audit_packaging
from visual_matcher import audit_scenes_semantic_alignment


class TestLongformRetentionCtrGuards(unittest.TestCase):
    def test_graphics_guard_blocks_single_card_template_monoculture(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            tdir = Path(tmpd)
            real_vid = tdir / "broll_01" / "raw_video.mp4"
            real_vid.parent.mkdir(parents=True)
            real_vid.write_bytes(b"00")
            (real_vid.parent / "manifest.json").write_text(
                json.dumps({"source_type": "external_cc", "title": "Store interior counter"}),
                encoding="utf-8",
            )

            mono_clips = []
            for i in range(12):
                mono_clips.append({"source_video_path": str(real_vid), "start": 0.0, "end": 5.0})
                gfx_dir = tdir / f"source_gfx_{i:02d}"
                gfx_dir.mkdir(parents=True)
                gfx_vid = gfx_dir / "raw_video.mp4"
                gfx_vid.write_bytes(b"00")
                (gfx_dir / "manifest.json").write_text(
                    json.dumps(
                        {
                            "source_type": "generated_editorial_graphics",
                            "template": "battlecry_backdrop_progress",
                            "engine": "editorial_harmony_v3_2",
                        }
                    ),
                    encoding="utf-8",
                )
                mono_clips.append({"source_video_path": str(gfx_vid), "start": 0.0, "end": 6.0})

            dna = {"compliance_policy": {"production_archetype": "editorial_commentary"}}
            plan = {"video_format": "long_16x9", "target_market": "ja"}
            res_mono = audit_graphics_and_visual_mix(
                plan, dna, mono_clips, max_allowed_cut=18.5, min_cuts=10
            )
            self.assertFalse(res_mono["passed"])
            self.assertTrue(
                any("Template Monoculture Gate" in v for v in res_mono["violations"]),
                res_mono["violations"],
            )

            # Replacing repeated progress cards with quantitative charts passes
            diverse_clips = []
            chart_modes = ["bar_chart", "line_chart", "donut_breakdown", "bar_chart"]
            for i in range(8):
                diverse_clips.append({"source_video_path": str(real_vid), "start": 0.0, "end": 5.0})
                diverse_clips.append(
                    {
                        "visual_layer": {
                            "type": "chart",
                            "chart_type": "bar" if i % 2 == 0 else "line",
                            "palette": "tactile_doc_dark",
                        },
                        "duration_sec": 5.0,
                    }
                )
            res_div = audit_graphics_and_visual_mix(
                plan, dna, diverse_clips, max_allowed_cut=18.5, min_cuts=10
            )
            self.assertTrue(res_div["passed"], res_div["violations"])

    def test_graphics_guard_blocks_dense_micro_text_diagram_in_first_25s(self) -> None:
        dna = {"compliance_policy": {"production_archetype": "editorial_commentary"}}
        plan = {"video_format": "long_16x9", "target_market": "ja"}
        dense_hf = {
            "template": "causal_flow_diagram",
            "props": {
                "headline": "渋谷駅から代官山までの過密区間では仮線スペースが完全にゼロで商業ビルと雑居ビルが密着",
                "body": "深夜の終電から始発までわずか3時間46分で1200人の作業員が線路を地下へ切り替える前代未聞の作戦",
            },
        }
        clips_early = [{"hyperframes": dense_hf, "duration_sec": 18.0}]
        res_early = audit_graphics_and_visual_mix(
            plan, dna, clips_early, max_allowed_cut=20.0, min_cuts=1
        )
        self.assertFalse(res_early["passed"])
        self.assertTrue(
            any("SƠ ĐỒ CHỮ NHỎ TRONG HOOK 25 GIÂY ĐẦU" in v for v in res_early["violations"]),
            res_early["violations"],
        )

    def test_visual_matcher_blocks_multimarket_lazy_drone_on_household_topics(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            tdir = Path(tmpd)
            drone_dir = tdir / "sources" / "drone_01"
            (drone_dir / "shot_grid").mkdir(parents=True)
            drone_vid = drone_dir / "raw_video.mp4"
            drone_vid.write_bytes(b"00")
            (drone_dir / "manifest.json").write_text(
                json.dumps({"source_type": "external_cc", "title": "Tokyo night skyline drone 空撮"}),
                encoding="utf-8",
            )
            (drone_dir / "shot_grid" / "grid_index.json").write_text(
                json.dumps({"frames": [{"timestamp": 2.5}], "detected_scenes": [{"start": 0.0, "end": 10.0}]}),
                encoding="utf-8",
            )

            plan_ja = {
                "channel_id": "hokai_keizai_jp",
                "target_market": "ja",
                "video_format": "long_16x9",
                "scenes": [
                    {
                        "scene_id": "s01",
                        "narration": "コンビニの冷凍弁当とレジの電子マネーを最速で導入しました。",
                        "visual_intent": "コンビニ店舗の冷凍弁当棚とレジ決済の手元",
                        "shots": [
                            {
                                "source_video_path": str(drone_vid),
                                "start": 0.5,
                                "end": 4.5,
                                "visual_verified": "Tokyo night drone skyline 空撮",
                            }
                        ],
                    }
                ],
            }
            rep_ja = audit_scenes_semantic_alignment(plan_ja, video_format="long_16x9")
            self.assertFalse(rep_ja["passed"])
            self.assertTrue(
                any("CẢNH FLYCAM LƯỜI BIẾNG" in v for v in rep_ja["violations"]),
                rep_ja["violations"],
            )

    def test_packaging_guard_penalizes_crash_arrow_and_black_left_void(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            tdir = Path(tmpd)
            void_bg = tdir / "void_bg.jpg"
            im = Image.new("RGB", (1280, 720), (4, 5, 7))
            for x in range(640, 1280):
                for y in range(720):
                    im.putpixel((x, y), (120, 150, 190))
            im.save(void_bg, format="JPEG")

            plan = {
                "video_format": "long_16x9",
                "channel_id": "hokai_keizai_jp",
                "video_description": "00:00 導入\n02:00 崩壊の構造\n05:00 まとめ",
                "title_options": [
                    "クレディ・スイスはなぜ赤字でも巨額の賞与を払い続けたのか",
                    "公的支援37兆円でも救えなかった名門銀行の内部崩壊",
                    "顧客預金流出が止まらない…スイス金融危機の真実",
                ],
                "thumbnail": {
                    "template": "ja_jouhou_bold",
                    "highlight_metric": "167年の信用が",
                    "headline": "たった4日で消滅",
                    "subline": "",
                    "bg_image_path": str(void_bg),
                    "right_overlay": {"mode": "crash_arrow", "badge": "CS"},
                },
                "scenes": [
                    {"narration": "167年の歴史を持つ銀行がたった4日で消滅しました。"}
                ],
            }
            res_bad = audit_packaging(plan, plan_path=tdir / "script_plan.json")
            self.assertLessEqual(res_bad["score"], 82)
            self.assertIn("pitch_black_left_void", res_bad["stats"]["bg_aspect_issue"])
            self.assertTrue(any("crash_arrow" in w for w in res_bad["warnings"]))

            candid_bg = tdir / "candid_bg.jpg"
            Image.new("RGB", (1280, 720), (96, 84, 72)).save(candid_bg, format="JPEG")
            plan["thumbnail"]["bg_image_path"] = str(candid_bg)
            plan["thumbnail"].pop("right_overlay", None)
            res_good = audit_packaging(plan, plan_path=tdir / "script_plan.json")
            self.assertGreaterEqual(res_good["score"], 95)

    def test_outro_value_like_cta_detection(self) -> None:
        no_like_plan = {
            "scenes": [
                {"narration": "毎月15万円を払っても元金が減らない逆転現象が起きています。"},
                {"narration": "ご意見があればコメント欄でお知らせください。チャンネル登録もよろしくお願いします。ご視聴ありがとうございました。"},
            ]
        }
        res_no_like = audit_hook_and_outro_slop(
            no_like_plan,
            target_market="ja",
            video_format="long_16x9",
            archetype="editorial_commentary",
            channel_id="hokai_keizai_jp",
        )
        self.assertTrue(res_no_like["passed"])
        self.assertFalse(res_no_like["outro_has_value_like_cta"])
        self.assertTrue(len(res_no_like["suggestions"]) >= 1)

        with_like_plan = {
            "scenes": [
                {"narration": "毎月15万円を払っても元金が減らない逆転現象が起きています。"},
                {"narration": "今回の試算が参考になりましたら、後で見返せるよう高評価とチャンネル登録もよろしくお願いします。コメントもお待ちしています。ご視聴ありがとうございました。"},
            ]
        }
        res_with_like = audit_hook_and_outro_slop(
            with_like_plan,
            target_market="ja",
            video_format="long_16x9",
            archetype="editorial_commentary",
            channel_id="hokai_keizai_jp",
        )
        self.assertTrue(res_with_like["passed"])
        self.assertTrue(res_with_like["outro_has_value_like_cta"])
        self.assertEqual(res_with_like["suggestions"], [])


if __name__ == "__main__":
    unittest.main()
