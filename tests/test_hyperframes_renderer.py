#!/usr/bin/env python3
from __future__ import annotations

import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from graphics_guard import audit_graphics_and_visual_mix
from hyperframes_renderer import (
    BUILTIN_TEMPLATES,
    _prepare_html_with_props,
    _probe_media,
    compute_hyperframes_hash,
    enforce_hyperframes_map_policy,
    is_hyperframes_overlay_spec,
    is_hyperframes_ready,
    render_hyperframes_clip,
)


class TestHyperFramesRendererPolicy(unittest.TestCase):
    def test_ready_and_builtin_templates_present(self) -> None:
        ok, detail = is_hyperframes_ready()
        self.assertTrue(ok, f"HyperFrames should be ready: {detail}")
        self.assertTrue(
            {"editorial_overlay_card", "metric_comparison", "intl_corridor_map", "cosmos_deep_card"}.issubset(
                BUILTIN_TEMPLATES
            )
        )

    def test_map_sovereignty_policy_blocks_only_vietnam_market(self) -> None:
        # Vietnam market (explicit or default) MUST block HyperFrames map templates/compositions
        with self.assertRaises(ValueError):
            enforce_hyperframes_map_policy(target_market="vi", template="intl_corridor_map")
        with self.assertRaises(ValueError):
            enforce_hyperframes_map_policy(target_market="", template="world-map")
        with self.assertRaises(ValueError):
            enforce_hyperframes_map_policy(target_market="vi-VN", composition_path="custom_east_sea_map.html")
        with self.assertRaises(ValueError):
            enforce_hyperframes_map_policy(target_market="vi", template="editorial_overlay_card", is_map=True)

        # Vietnam market allows non-map overlays and charts
        enforce_hyperframes_map_policy(target_market="vi", template="editorial_overlay_card")
        enforce_hyperframes_map_policy(target_market="vi", template="metric_comparison")

        # Foreign markets (ja, pl, en, id...) allow map templates/compositions freely
        for mkt in ("ja", "ja-JP", "pl", "pl-PL", "en", "id"):
            enforce_hyperframes_map_policy(target_market=mkt, template="intl_corridor_map")
            enforce_hyperframes_map_policy(target_market=mkt, composition_path="world_map.html", is_map=True)

    def test_overlay_spec_detection(self) -> None:
        self.assertTrue(is_hyperframes_overlay_spec({"engine": "hyperframes", "template": "editorial_overlay_card"}))
        self.assertTrue(is_hyperframes_overlay_spec({"mode": "hyperframes_overlay", "headline": "Test"}))
        self.assertFalse(is_hyperframes_overlay_spec({"mode": "spec_counter", "target_value": 10}))
        self.assertFalse(is_hyperframes_overlay_spec(None))

    def test_html_props_injection_escapes_script_and_preserves_unicode(self) -> None:
        tpl = "<html><head><meta content='{{WIDTH}}x{{HEIGHT}} {{DURATION}}'></head><script>/*__HF_PROPS_INJECT__*/</script></html>"
        out = _prepare_html_with_props(
            tpl,
            props={"vi": "Đứt gãy chuỗi cung ứng", "ja": "世界経済", "pl": "Łańcuchy dostaw", "x": "</script>"},
            width=1920,
            height=1080,
            duration=3.5,
        )
        self.assertIn("1920x1080 3.500", out)
        self.assertIn("Đứt gãy chuỗi cung ứng", out)
        self.assertIn("世界経済", out)
        self.assertIn("Łańcuchy dostaw", out)
        self.assertNotIn('"</script>"', out)
        self.assertIn("<\\/script>", out)

    def test_hash_changes_on_inputs(self) -> None:
        base = compute_hyperframes_hash(
            template_id="editorial_overlay_card",
            html_source="<div/>",
            props={"headline": "A"},
            duration=3.0,
            width=1920,
            height=1080,
            fps=30,
            render_format="webm",
            target_market="vi",
        )
        diff_props = compute_hyperframes_hash(
            template_id="editorial_overlay_card",
            html_source="<div/>",
            props={"headline": "B"},
            duration=3.0,
            width=1920,
            height=1080,
            fps=30,
            render_format="webm",
            target_market="vi",
        )
        diff_fmt = compute_hyperframes_hash(
            template_id="editorial_overlay_card",
            html_source="<div/>",
            props={"headline": "A"},
            duration=3.0,
            width=1920,
            height=1080,
            fps=30,
            render_format="mp4",
            target_market="vi",
        )
        self.assertNotEqual(base, diff_props)
        self.assertNotEqual(base, diff_fmt)

    def test_graphics_guard_enforces_vi_map_block_and_allows_foreign_maps(self) -> None:
        vi_dna = {"target_market": "vi", "compliance_policy": {"production_archetype": "editorial_commentary"}}
        ja_dna = {"target_market": "ja", "compliance_policy": {"production_archetype": "map_motion_doc"}}

        clip_map = {
            "start": 0.0,
            "end": 3.5,
            "hyperframes": {"template": "intl_corridor_map", "title": "Global Trade"},
        }
        res_vi = audit_graphics_and_visual_mix(
            {"target_market": "vi", "video_format": "long_16x9"},
            vi_dna,
            [clip_map],
            max_allowed_cut=5.5,
            min_cuts=6,
        )
        self.assertFalse(res_vi["passed"])
        self.assertTrue(any("CHỦ QUYỀN BẢN ĐỒ" in v for v in res_vi["violations"]))

        res_ja = audit_graphics_and_visual_mix(
            {"target_market": "ja", "video_format": "long_16x9"},
            ja_dna,
            [clip_map],
            max_allowed_cut=5.5,
            min_cuts=6,
        )
        self.assertTrue(res_ja["passed"], f"Expected JA map to pass, got: {res_ja['violations']}")

        # HyperFrames alpha overlay on top of real B-roll counts as real B-roll (not synthetic slide)
        clip_broll_overlay = {
            "start": 0.0,
            "end": 3.0,
            "source_video_path": str(ROOT_DIR / "README.md"),  # non-synthetic path placeholder
            "kinetic_overlay": {
                "engine": "hyperframes",
                "template": "editorial_overlay_card",
                "headline": "Tỷ trọng vốn",
                "target_value": 73,
                "suffix": "%",
            },
        }
        res_ov = audit_graphics_and_visual_mix(
            {"target_market": "vi", "video_format": "long_16x9"},
            vi_dna,
            [clip_broll_overlay],
            max_allowed_cut=5.5,
            min_cuts=6,
        )
        self.assertTrue(res_ov["passed"], f"Expected VI alpha overlay to pass, got: {res_ov['violations']}")
        self.assertEqual(res_ov["real_broll_ratio"], 1.0)
        self.assertEqual(res_ov["synthetic_ratio"], 0.0)


class TestHyperFramesLiveRender(unittest.TestCase):
    def test_live_render_mp4_ja_map_cache_and_webm_vi_alpha(self) -> None:
        with tempfile.TemporaryDirectory(prefix="hf_unit_test_") as tmp_str:
            tmp = Path(tmp_str)
            cache_dir = tmp / "cache"

            # 1. Full-frame JA international corridor map (MP4 normalized 30fps)
            mp4_out = tmp / "ja_map.mp4"
            p1 = render_hyperframes_clip(
                template="intl_corridor_map",
                props={
                    "kicker": "地図で解く世界経済",
                    "title": "海上輸送コスト急騰 +64%",
                    "subtitle": "東京から欧州への主要航路",
                    "origin_label": "TOKYO",
                    "mid_label": "CHOKEPOINT",
                    "dest_label": "EU HUB",
                },
                duration=2.0,
                width=1920,
                height=1080,
                fps=30,
                render_format="mp4",
                target_market="ja",
                out_path=mp4_out,
                cache_dir=cache_dir,
                use_cache=True,
            )
            self.assertTrue(p1.exists())
            pr1 = _probe_media(p1)
            self.assertTrue(pr1["ok"], f"Invalid MP4 probe: {pr1}")
            self.assertEqual(pr1["codec"], "h264")
            self.assertEqual((pr1["width"], pr1["height"]), (1920, 1080))
            self.assertAlmostEqual(pr1["duration"], 2.0, delta=0.2)

            # 2. Repeat call must hit SHA-256 cache rapidly
            t0 = time.perf_counter()
            mp4_out2 = tmp / "ja_map_cached.mp4"
            p1_cached = render_hyperframes_clip(
                template="intl_corridor_map",
                props={
                    "kicker": "地図で解く世界経済",
                    "title": "海上輸送コスト急騰 +64%",
                    "subtitle": "東京から欧州への主要航路",
                    "origin_label": "TOKYO",
                    "mid_label": "CHOKEPOINT",
                    "dest_label": "EU HUB",
                },
                duration=2.0,
                width=1920,
                height=1080,
                fps=30,
                render_format="mp4",
                target_market="ja",
                out_path=mp4_out2,
                cache_dir=cache_dir,
                use_cache=True,
            )
            cache_elapsed = time.perf_counter() - t0
            self.assertTrue(p1_cached.exists())
            self.assertLess(cache_elapsed, 2.0, f"Cache hit should be fast, took {cache_elapsed:.2f}s")

            # 3. Transparent VP9 alpha overlay for VI channel (WebM ALPHA_MODE=1)
            webm_out = tmp / "vi_overlay.webm"
            p2 = render_hyperframes_clip(
                template="editorial_overlay_card",
                props={
                    "kicker": "GÓC NHÌN CỦA VŨ",
                    "headline": "Doanh nghiệp chịu áp lực vốn",
                    "target_value": 73,
                    "suffix": "%",
                    "sublabel": "khảo sát quý gần nhất",
                },
                duration=2.0,
                width=1920,
                height=1080,
                fps=30,
                render_format="webm",
                target_market="vi",
                out_path=webm_out,
                cache_dir=cache_dir,
                use_cache=True,
            )
            self.assertTrue(p2.exists())
            pr2 = _probe_media(p2)
            self.assertTrue(pr2["ok"], f"Invalid WebM probe: {pr2}")
            self.assertEqual(pr2["codec"], "vp9")
            self.assertEqual(pr2["alpha_mode"], "1")
            self.assertEqual((pr2["width"], pr2["height"]), (1920, 1080))


if __name__ == "__main__":
    unittest.main(verbosity=2)
