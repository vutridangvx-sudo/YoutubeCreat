#!/usr/bin/env python3
from __future__ import annotations

import re
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from audio_mastering import (
    SR,
    _apply_stereo_pan,
    _synth_loupe_glass,
    _synth_pencil_ring,
    _synth_playhead_tick,
    _synth_ruler_snap,
    _synth_sfx_by_kind,
)
from graphics_guard import audit_graphics_and_visual_mix, estimate_hyperframes_min_hold_sec
from hyperframes_renderer import (
    BUILTIN_TEMPLATES,
    HYPERFRAMES_DIR,
    TEMPLATES_DIR,
    VENDOR_DIR,
    _probe_media,
    default_sfx_events_for_hyperframes,
    readcheck_hyperframes_clip,
    render_hyperframes_clip,
)
from visual_style_router import recommend_scene_visual


class TestOfflineVendorAndTemplates(unittest.TestCase):
    def test_vendor_assets_present_and_zero_external_cdn_links(self) -> None:
        gsap_path = VENDOR_DIR / "gsap.min.js"
        math_path = VENDOR_DIR / "motion_math.js"
        self.assertTrue(gsap_path.exists() and gsap_path.stat().st_size > 50_000)
        self.assertTrue(math_path.exists() and math_path.stat().st_size > 2_000)

        self.assertTrue(
            {"evidence_loupe_overlay", "sync_playhead_overlay"}.issubset(BUILTIN_TEMPLATES)
        )

        cdn_pat = re.compile(r"""(?:src|href)\s*=\s*["']https?://""", re.I)
        html_files = sorted(TEMPLATES_DIR.glob("*.html"))
        self.assertGreaterEqual(len(html_files), 9)
        for fp in html_files:
            txt = fp.read_text(encoding="utf-8")
            self.assertIsNone(cdn_pat.search(txt), f"External CDN reference found in {fp.name}")
            self.assertIn("assets/vendor/gsap.min.js", txt, f"Missing offline gsap in {fp.name}")
            self.assertIn("assets/vendor/motion_math.js", txt, f"Missing motion_math.js in {fp.name}")


class TestReadcheckQAGate(unittest.TestCase):
    def test_readcheck_passes_valid_multimarket_templates(self) -> None:
        r_loupe = readcheck_hyperframes_clip(
            template="evidence_loupe_overlay",
            props={
                "source_tag": "HỒ SƠ // BÁO CÁO QUÝ IV",
                "headline": "Tỷ lệ nợ vượt ngưỡng",
                "excerpt": "Chi phí lãi vay tăng mạnh.",
                "highlight_value": "73,4% NỢ",
            },
            duration=4.5,
        )
        self.assertTrue(r_loupe["passed"], f"Loupe readcheck failed: {r_loupe}")
        self.assertEqual(r_loupe["overflow_violations"], [])
        self.assertEqual(r_loupe["hold_time_violations"], [])
        self.assertGreaterEqual(len(r_loupe["events"]), 3)

        r_playhead = readcheck_hyperframes_clip(
            template="sync_playhead_overlay",
            props={
                "kicker": "時系列分析",
                "headline": "設備投資の急減速",
                "metric_value": "-42.8%",
                "sublabel": "ピーク比",
            },
            duration=4.0,
        )
        self.assertTrue(r_playhead["passed"], f"Playhead readcheck failed: {r_playhead}")

        r_cosmos = readcheck_hyperframes_clip(
            template="cosmos_deep_card",
            props={
                "kicker": "CISZA KOSMOSU",
                "headline": "Horyzont zdarzeń",
                "body": "Granica czasoprzestrzeni.",
                "stat_label": "MASA",
                "stat_value": "4,3 mln",
                "stat_unit": "mas Słońca",
            },
            duration=4.5,
        )
        self.assertTrue(r_cosmos["passed"], f"Cosmos readcheck failed: {r_cosmos}")
        self.assertEqual(r_cosmos["events"], [])

    def test_readcheck_flags_short_hold_and_container_overflow(self) -> None:
        r_short = readcheck_hyperframes_clip(
            template="evidence_loupe_overlay",
            props={
                "headline": "Tỷ lệ đòn bẩy tài chính vượt quá giới hạn an toàn nghiêm trọng",
                "excerpt": "Khoản nợ ngắn hạn đáo hạn dồn dập khiến chi phí lãi vay ăn mòn toàn bộ lợi nhuận hoạt động.",
                "highlight_value": "73,4%",
            },
            duration=1.2,
            strict_hold=True,
        )
        self.assertFalse(r_short["passed"])
        self.assertTrue(len(r_short["hold_time_violations"]) > 0)

        with tempfile.TemporaryDirectory(prefix="hf_ovf_") as tmp_str:
            custom_html = Path(tmp_str) / "overflow_test.html"
            custom_html.write_text(
                """<!doctype html><html><head><meta charset="utf-8"/>
                <script src="assets/vendor/gsap.min.js"></script>
                <script src="assets/vendor/motion_math.js"></script>
                <style>
                  html,body,#root{width:{{WIDTH}}px;height:{{HEIGHT}}px;margin:0;overflow:hidden;}
                  .box{width:180px;overflow:hidden;white-space:nowrap;font-size:32px;}
                </style></head><body><div id="root"><div class="box" id="de-word">Donaudampfschifffahrtselektrizitaetenhauptbetriebswerkbauunterbeamtengesellschaft</div></div>
                <script>window.__timelines["main"]=gsap.timeline({paused:true});</script></body></html>""",
                encoding="utf-8",
            )
            r_ovf = readcheck_hyperframes_clip(composition_path=custom_html, duration=3.0)
            self.assertFalse(r_ovf["passed"])
            self.assertTrue(len(r_ovf["overflow_violations"]) > 0)


class TestGraphicsGuardAndStyleRouter(unittest.TestCase):
    def test_graphics_guard_reading_budget(self) -> None:
        est, chars = estimate_hyperframes_min_hold_sec(
            {
                "props": {
                    "headline": "Cú rơi lợi nhuận kỷ lục trong ngành bán dẫn",
                    "excerpt": "Chi phí cố định tăng vọt làm sụt giảm biên lợi nhuận ròng.",
                }
            }
        )
        self.assertGreater(chars, 50)
        self.assertGreater(est, 4.0)

        vi_dna = {"target_market": "vi", "compliance_policy": {"production_archetype": "editorial_commentary"}}
        short_clip = {
            "start": 0.0,
            "end": 1.6,
            "source_video_path": str(ROOT_DIR / "README.md"),
            "kinetic_overlay": {
                "engine": "hyperframes",
                "template": "evidence_loupe_overlay",
                "headline": "Cú rơi lợi nhuận kỷ lục trong ngành bán dẫn",
                "excerpt": "Chi phí cố định tăng vọt làm sụt giảm biên lợi nhuận ròng.",
            },
        }
        res = audit_graphics_and_visual_mix(
            {"target_market": "vi", "video_format": "long_16x9"},
            vi_dna,
            [short_clip],
            max_allowed_cut=5.5,
            min_cuts=6,
        )
        self.assertFalse(res["passed"])
        self.assertTrue(any("NGÂN SÁCH THỜI GIAN ĐỌC HYPERFRAMES" in v for v in res["violations"]))

    def test_visual_style_router_picks_loupe_and_playhead(self) -> None:
        r_loupe = recommend_scene_visual(
            "Theo tài liệu báo cáo quý IV, nợ ngắn hạn chiếm tới 73% tổng nguồn vốn.",
            channel_id="goc_nhin_vu",
            archetype="editorial_commentary",
            target_market="vi",
            scene_position="body",
            has_real_broll=True,
            has_archival_photo=False,
        )
        self.assertEqual(r_loupe["treatment"], "real_broll_with_overlay")
        self.assertEqual(r_loupe["template"], "evidence_loupe_overlay")

        r_playhead = recommend_scene_visual(
            "Từ năm 2020 đến 2024, thị phần giảm từ 64% xuống còn 34%.",
            channel_id="hokai_keizai_jp",
            archetype="editorial_commentary",
            target_market="ja",
            scene_position="body",
            has_real_broll=True,
            consecutive_full_graphics=1,
            current_full_graphic_ratio=0.40,
        )
        self.assertEqual(r_playhead["treatment"], "real_broll_with_overlay")
        self.assertEqual(r_playhead["template"], "sync_playhead_overlay")


class TestProceduralMicroFoleyAndLiveAlphaRenders(unittest.TestCase):
    def test_procedural_sfx_synths_pan_and_cosmos_silence(self) -> None:
        for fn in (_synth_pencil_ring, _synth_loupe_glass, _synth_playhead_tick, _synth_ruler_snap):
            arr = fn(SR)
            self.assertEqual(arr.ndim, 2)
            self.assertEqual(arr.shape[1], 2)
            self.assertFalse(np.isnan(arr).any())
            self.assertLessEqual(float(np.abs(arr).max()), 0.96)

        resolved = _synth_sfx_by_kind("pencil_ring", SR)
        self.assertGreater(len(resolved), 1000)

        panned = _apply_stereo_pan(resolved, pan=-0.6)
        self.assertGreater(float(np.mean(panned[:, 0] ** 2)), float(np.mean(panned[:, 1] ** 2)))

        self.assertEqual(default_sfx_events_for_hyperframes("cosmos_deep_card", {}, 5.0), [])
        loupe_evs = default_sfx_events_for_hyperframes("evidence_loupe_overlay", {}, 4.0)
        self.assertEqual([e["type"] for e in loupe_evs], ["loupe_glass", "pencil_ring", "marker_swipe"])

    def test_live_alpha_webm_and_cosmos_mp4(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hf_lemo_live_") as tmp_str:
            tmp = Path(tmp_str)
            cache_dir = tmp / "cache"

            loupe_webm = render_hyperframes_clip(
                template="evidence_loupe_overlay",
                props={
                    "source_tag": "ARCHIVE // RECORD",
                    "headline": "Tỷ lệ đòn bẩy vượt ngưỡng",
                    "highlight_value": "73,4%",
                },
                duration=2.0,
                width=1920,
                height=1080,
                fps=30,
                render_format="webm",
                target_market="vi",
                out_path=tmp / "loupe.webm",
                cache_dir=cache_dir,
                use_cache=True,
            )
            pr_l = _probe_media(loupe_webm)
            self.assertTrue(pr_l["ok"])
            self.assertEqual(pr_l["codec"], "vp9")
            self.assertEqual(pr_l["alpha_mode"], "1")

            playhead_webm = render_hyperframes_clip(
                template="sync_playhead_overlay",
                props={
                    "kicker": "時系列",
                    "headline": "利益率推移",
                    "metric_value": "-42%",
                },
                duration=2.0,
                width=1920,
                height=1080,
                fps=30,
                render_format="webm",
                target_market="ja",
                out_path=tmp / "playhead.webm",
                cache_dir=cache_dir,
                use_cache=True,
            )
            pr_p = _probe_media(playhead_webm)
            self.assertTrue(pr_p["ok"])
            self.assertEqual(pr_p["codec"], "vp9")
            self.assertEqual(pr_p["alpha_mode"], "1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
