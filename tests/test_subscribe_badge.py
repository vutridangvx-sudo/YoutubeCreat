#!/usr/bin/env python3
"""Unit tests for Standout Logo Floating Subscribe Badge & Watermarks (`src/subscribe_badge.py`)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

import subscribe_badge as sb  # noqa: E402


class TestSubscribeBadge(unittest.TestCase):
    def test_01_market_defaults_and_exemptions(self) -> None:
        for mkt, expected in (
            ("vi", "Đăng ký"),
            ("ja", "チャンネル登録"),
            ("pl", "Subskrybuj"),
            ("de", "Abonnieren"),
        ):
            cfg = sb.resolve_subscribe_badge_config(
                {}, None, video_format="long_16x9", target_market=mkt, channel_id="goc_nhin_vu"
            )
            self.assertTrue(cfg["active"], mkt)
            self.assertEqual(cfg["label"], expected)
            self.assertEqual(cfg["corner"], "bottom_right")
            self.assertTrue(Path(cfg["resolved_logo_path"]).is_file())

        short_cfg = sb.resolve_subscribe_badge_config(
            {}, None, video_format="short_9x16", target_market="vi", channel_id="goc_nhin_vu"
        )
        self.assertFalse(short_cfg["active"])

        short_optin = sb.resolve_subscribe_badge_config(
            {"subscribe_corner_badge": {"enabled_short": True}},
            None,
            video_format="short_9x16",
            target_market="vi",
            channel_id="goc_nhin_vu",
        )
        self.assertTrue(short_optin["active"])

        for sleep_cid in ("kosmos_nauka_pl", "kosmos_wissen_de"):
            scfg = sb.resolve_subscribe_badge_config(
                {}, None, video_format="long_16x9", target_market="pl", channel_id=sleep_cid
            )
            self.assertFalse(scfg["active"], sleep_cid)

    def test_02_all_channels_have_full_subscribe_button_suite(self) -> None:
        cfgs = sorted((REPO_ROOT / "config" / "channels").glob("*.json"))
        self.assertGreaterEqual(len(cfgs), 14)
        for cp in cfgs:
            dna = json.loads(cp.read_text(encoding="utf-8"))
            cid = dna["channel_id"]
            cfg = sb.resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=cid)
            self.assertTrue(cfg["resolved_logo_path"], f"Missing logo for {cid}")
            self.assertTrue(Path(cfg["resolved_logo_path"]).is_file(), f"Missing logo file for {cid}")

            ch_dir = REPO_ROOT / "assets" / cid
            wm = ch_dir / "watermark_150x150.png"
            corner = ch_dir / "subscribe_badge_corner.png"
            cta = ch_dir / "subscribe_cta_card.png"
            cta_sub = ch_dir / "subscribe_cta_card_subscribed.png"
            anim = ch_dir / "subscribe_cta_anim.webm"

            for fp in (wm, corner, cta, cta_sub, anim):
                self.assertTrue(fp.is_file(), f"Missing {fp.name} for {cid}")
                self.assertGreater(fp.stat().st_size, 512, f"Empty/corrupt {fp.name} for {cid}")

            with Image.open(wm) as wim:
                self.assertEqual(wim.size, (150, 150))
                self.assertEqual(wim.mode, "RGBA")

            with Image.open(cta) as cim:
                self.assertEqual(cim.mode, "RGBA")
                self.assertEqual(cim.width % 2, 0)
                self.assertEqual(cim.height % 2, 0)
                self.assertEqual(cim.getpixel((0, 0))[3], 0)
                # Verify strict AI-slop ban: zero pure neon red (#FF0000) and red ratio <= 5% of 1080p frame
                raw_rgba = cim.tobytes()
                red_px = 0
                for off in range(0, len(raw_rgba), 4):
                    r = raw_rgba[off]
                    g = raw_rgba[off + 1]
                    b = raw_rgba[off + 2]
                    a = raw_rgba[off + 3]
                    if a > 32:
                        self.assertFalse(r >= 250 and g <= 10 and b <= 10, f"Pure #FF0000 found in {cid}")
                        if r > 170 and g < 100 and b < 80:
                            red_px += 1
                self.assertLessEqual(red_px / (1920 * 1080), 0.01, f"Frame red area exceeded 1% (limit 5%) in {cid}")
                self.assertLessEqual(red_px / (cim.width * cim.height), 0.09, f"Card red area exceeded 9% in {cid}")

    def test_03_render_rgba_png_all_markets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            for cid, expected_label in (
                ("goc_nhin_vu", "Đăng ký"),
                ("doboku_shikumi_jp", "チャンネル登録"),
                ("rozsadny_portfel_pl", "Subskrybuj"),
                ("klartext_kasse_de", "Abonnieren"),
            ):
                dna = json.loads((REPO_ROOT / "config" / "channels" / f"{cid}.json").read_text(encoding="utf-8"))
                cfg = sb.resolve_subscribe_badge_config({}, dna, video_format="long_16x9", channel_id=cid)
                self.assertEqual(cfg["label"], expected_label)
                out_png = Path(td) / f"badge_{cid}.png"
                sb.render_subscribe_badge_png(out_png, cfg, canvas_w=1920, canvas_h=1080)
                self.assertTrue(out_png.exists())
                with Image.open(out_png) as im:
                    self.assertEqual(im.mode, "RGBA")
                    self.assertGreater(im.width, 140)
                    self.assertGreater(im.height, 55)
                    self.assertEqual(im.getpixel((0, 0))[3], 0)
                    self.assertGreater(im.getpixel((im.width // 2, im.height // 2))[3], 120)

    def test_04_overlay_expressions_and_cache_fingerprint(self) -> None:
        cfg_always = sb.resolve_subscribe_badge_config(
            {}, None, video_format="long_16x9", target_market="vi", channel_id="goc_nhin_vu"
        )
        expr_always = sb.build_overlay_expr(cfg_always, canvas_w=1920, canvas_h=1080, duration_sec=300.0)
        self.assertIn("overlay=W-w-36:H-h-32:format=auto", expr_always)
        self.assertNotIn("enable=", expr_always)

        cfg_outro = sb.resolve_subscribe_badge_config(
            {"subscribe_corner_badge": {"display_mode": "outro", "corner": "bottom_left"}},
            None,
            video_format="long_16x9",
            target_market="vi",
            channel_id="goc_nhin_vu",
        )
        expr_outro = sb.build_overlay_expr(
            cfg_outro, canvas_w=1920, canvas_h=1080, duration_sec=120.0, seg_offset_s=100.0
        )
        self.assertIn("overlay=36:H-h-32:format=auto:enable='gte((t+100.000),102.00)'", expr_outro)

        fp1 = sb.badge_cache_fingerprint(cfg_always, 1920, 1080)
        fp2 = sb.badge_cache_fingerprint(cfg_outro, 1920, 1080)
        self.assertNotEqual(fp1, fp2)

    def test_05_short_display_name_and_cta_card_states(self) -> None:
        self.assertEqual(
            sb.short_channel_display_name("世界を変えた日本の発明｜仕組みと挑戦の記録"),
            "世界を変えた日本の発明",
        )
        self.assertEqual(
            sb.short_channel_display_name("大人の灯り【人情と品格の朗読】"),
            "大人の灯り",
        )
        self.assertEqual(
            sb.short_channel_display_name("사이다 심리학 | 인간 행동의 반전"),
            "사이다 심리학",
        )
        with tempfile.TemporaryDirectory() as td:
            p0 = Path(td) / "cta0.png"
            p1 = Path(td) / "cta1.png"
            sb.render_subscribe_cta_card_png(p0, "saida_simri_ko", subscribed=False)
            sb.render_subscribe_cta_card_png(p1, "saida_simri_ko", subscribed=True)
            self.assertNotEqual(p0.read_bytes(), p1.read_bytes())


if __name__ == "__main__":
    unittest.main()
