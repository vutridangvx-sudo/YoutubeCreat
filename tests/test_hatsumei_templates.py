#!/usr/bin/env python3
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from hyperframes_renderer import BUILTIN_TEMPLATES, TEMPLATES_DIR, _prepare_html_with_props  # noqa: E402

HATSUMEI = ("hatsumei_archival_story", "hatsumei_era_card", "hatsumei_short_punch", "material_cutaway")


class TestHatsumeiTemplates(unittest.TestCase):
    def test_registered_and_files_exist(self) -> None:
        for name in HATSUMEI:
            self.assertIn(name, BUILTIN_TEMPLATES)
            self.assertTrue((TEMPLATES_DIR / f"{name}.html").is_file())

    def test_templates_follow_motion_guard_and_inject_props(self) -> None:
        for name in HATSUMEI:
            src = (TEMPLATES_DIR / f"{name}.html").read_text(encoding="utf-8")
            self.assertNotIn('ease: "linear"', src)
            self.assertNotIn("border-radius", src)
            out = _prepare_html_with_props(src, props={"title": "青色LED"}, width=1920, height=1080, duration=5)
            self.assertIn('data-width="1920"', out)
            self.assertIn("青色LED", out)

    def test_channel_visual_style_references_real_templates(self) -> None:
        cfg = json.loads((ROOT_DIR / "config" / "channels" / "doboku_shikumi_jp.json").read_text(encoding="utf-8"))
        style = cfg["visual_and_editing_rules"]["visual_style"]
        rules = cfg["visual_and_editing_rules"]
        self.assertFalse(rules["show_top_hook_banner_short"])
        self.assertTrue(rules["burn_subtitles_short"])
        self.assertEqual(style["templates"]["short"], "hatsumei_short_punch")
        self.assertEqual(style["templates"]["cutaway"], "material_cutaway")
        for tpl in style["templates"].values():
            self.assertIn(tpl, BUILTIN_TEMPLATES)
        self.assertAlmostEqual(sum(style["shot_mix_target"].values()), 1.0, places=2)


if __name__ == "__main__":
    unittest.main()
