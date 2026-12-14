import tempfile
import unittest
from pathlib import Path
from PIL import Image

import sys

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from packaging_guard import audit_packaging
from playwright_thumbnail import _prepare_vertical_bg_pil


class TestShortThumbnailQuality(unittest.TestCase):
    def test_packaging_guard_flags_landscape_bg_on_short_9x16(self) -> None:
        with tempfile.TemporaryDirectory() as tmpd:
            tdir = Path(tmpd)
            land_bg = tdir / "landscape_bg.jpg"
            Image.new("RGB", (1920, 1080), (24, 30, 42)).save(land_bg, format="JPEG")
            plan_path = tdir / "script_plan.json"
            plan = {
                "video_format": "short_9x16",
                "channel_id": "hokai_keizai_jp",
                "title_options": [
                    "なぜ150億ドルを集めた欧州電池の星は自滅したのか？",
                    "受注8兆円でも現金枯渇：装置産業が陥る拡大の罠",
                    "契約書だけでは電池は作れない。北欧工場崩壊の真相",
                ],
                "thumbnail": {
                    "kicker": "",
                    "highlight_metric": "良品1%未満",
                    "headline": "2兆円消失の罠",
                    "bg_image_path": str(land_bg),
                },
                "scenes": [
                    {
                        "narration": "良品率は1%未満にとどまり、2.2兆円もの資金が消えたのです。"
                    }
                ],
            }
            res_bad = audit_packaging(plan, plan_path=plan_path)
            self.assertIn("landscape_on_short", res_bad["stats"]["bg_aspect_issue"])
            self.assertLessEqual(res_bad["score"], 85)

            port_bg = tdir / "portrait_bg.png"
            Image.new("RGB", (1080, 1920), (40, 80, 120)).save(port_bg, format="PNG")
            plan["thumbnail"]["bg_image_path"] = str(port_bg)
            res_good = audit_packaging(plan, plan_path=plan_path)
            self.assertEqual(res_good["stats"]["bg_aspect_issue"], "")
            self.assertEqual(res_good["score"], 100)

    def test_prepare_vertical_bg_avoids_black_left_wall(self) -> None:
        # Left 55% pure black wall, right 45% bright textured subject
        im = Image.new("RGB", (1920, 1080), (4, 4, 6))
        px = im.load()
        for y in range(1080):
            for x in range(1060, 1920):
                px[x, y] = (180 if (x + y) % 16 < 8 else 65, 150, 210)
        cropped = _prepare_vertical_bg_pil(im, target_w=1080, target_h=1920)
        self.assertEqual(cropped.size, (1080, 1920))
        # Center of cropped image should contain the bright right-side region, not pure black
        r, g, b = cropped.getpixel((540, 600))
        self.assertGreater(r + g + b, 100)


if __name__ == "__main__":
    unittest.main()
