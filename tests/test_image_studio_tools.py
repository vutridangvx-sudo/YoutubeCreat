#!/usr/bin/env python3
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from depth_parallax import render_depth_parallax_mp4
from image_studio_tools import cutout_subject, probe_image_tools, upscale_image
from thumbnail_builder import build_thumbnail_from_plan


def _make_sample_lowres_photo(path: Path, size: tuple[int, int] = (320, 180)) -> None:
    w, h = size
    im = Image.new("RGB", (w, h), (225, 232, 240))
    draw = ImageDraw.Draw(im)
    # Sky/floor gradient + crisp architectural subject in center-right
    for y in range(h):
        shade = int(210 - (y / max(1, h - 1)) * 60)
        draw.line([(0, y), (w, y)], fill=(shade - 10, shade, shade + 18))
    draw.rectangle((int(w * 0.45), int(h * 0.2), int(w * 0.85), int(h * 0.88)), fill=(28, 52, 88), outline=(245, 200, 60), width=3)
    draw.ellipse((int(w * 0.52), int(h * 0.30), int(w * 0.78), int(h * 0.72)), fill=(215, 75, 50), outline=(255, 255, 255), width=2)
    im.save(path, format="PNG")


def _ffprobe_json(path: Path) -> dict:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


class TestImageStudioTools(unittest.TestCase):
    def test_01_probe_tools_available(self) -> None:
        info = probe_image_tools()
        self.assertTrue(info["rembg"]["available"], f"rembg unavailable: {info}")
        self.assertTrue(info["realesrgan"]["available"], f"realesrgan unavailable: {info}")
        self.assertIn("realesrgan-x4plus", info["realesrgan"]["models"])

    def test_02_upscale_image_realesrgan_cache_and_skip_hd(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            cdir = tdir / "cache"
            low_p = tdir / "low_res.png"
            _make_sample_lowres_photo(low_p, (320, 180))

            res1 = upscale_image(low_p, cache_dir=cdir, min_width=1280, min_height=720, strict=True)
            self.assertTrue(res1["upscaled"])
            self.assertFalse(res1["cached"])
            self.assertEqual(res1["engine"], "realesrgan-ncnn-vulkan")
            self.assertGreaterEqual(res1["out_size"][0], 1280)
            self.assertGreaterEqual(res1["out_size"][1], 720)
            self.assertTrue(Path(res1["path"]).is_file())

            res2 = upscale_image(low_p, cache_dir=cdir, min_width=1280, min_height=720, strict=True)
            self.assertTrue(res2["upscaled"])
            self.assertTrue(res2["cached"])
            self.assertEqual(res2["engine"], "cache_hit")

            hd_p = tdir / "hd.png"
            Image.new("RGB", (1920, 1080), (40, 80, 120)).save(hd_p, format="PNG")
            res_hd = upscale_image(hd_p, cache_dir=cdir, min_width=1280, min_height=720)
            self.assertFalse(res_hd["upscaled"])
            self.assertEqual(res_hd["engine"], "skipped_already_hd")

    def test_03_cutout_subject_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            cdir = tdir / "cache"
            subj_p = tdir / "subject.jpg"
            sample_real = ROOT_DIR / "tools" / "realesrgan" / "input.jpg"
            if sample_real.is_file():
                shutil.copy2(sample_real, subj_p)
            else:
                _make_sample_lowres_photo(subj_p, (480, 480))

            res1 = cutout_subject(subj_p, cache_dir=cdir, strict=True)
            self.assertEqual(res1["model"], "birefnet-general-lite")
            self.assertTrue(res1["valid_cutout"], f"Invalid cutout: {res1}")
            self.assertGreaterEqual(res1["solidity"], 0.75, f"Low opacity ghost cutout: {res1}")
            self.assertFalse(res1["cached"])
            out_p = Path(res1["path"])
            self.assertTrue(out_p.is_file())
            with Image.open(out_p) as im:
                self.assertEqual(im.mode, "RGBA")
                alpha = np.asarray(im.getchannel("A"), dtype=np.uint8)
                self.assertLess(int(alpha.min()), 20)
                self.assertGreater(int(alpha.max()), 200)

            res2 = cutout_subject(subj_p, cache_dir=cdir, strict=True)
            self.assertTrue(res2["cached"])

    def test_04_depth_parallax_with_subject_mask(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            img_p = tdir / "scene.jpg"
            sample_real = ROOT_DIR / "tools" / "realesrgan" / "input.jpg"
            if sample_real.is_file():
                shutil.copy2(sample_real, img_p)
            else:
                _make_sample_lowres_photo(img_p, (640, 360))
            out_mp4 = tdir / "parallax_subj.mp4"

            rep = render_depth_parallax_mp4(
                img_p,
                out_mp4,
                duration_sec=1.0,
                fps=24,
                canvas_size=(1280, 720),
                camera_move="push_in",
                use_subject_mask=True,
            )
            self.assertTrue(out_mp4.is_file())
            self.assertIn(rep["depth_source"], ("rembg_subject_hybrid", "synthetic_multi_cue"))
            probe = _ffprobe_json(out_mp4)
            vstreams = [s for s in probe.get("streams", []) if s.get("codec_type") == "video"]
            self.assertEqual(len(vstreams), 1)
            self.assertEqual(int(vstreams[0]["width"]), 1280)
            self.assertEqual(int(vstreams[0]["height"]), 720)

    def test_05_thumbnail_auto_upscale_cutout_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            ep_dir = tdir / "ep_current"
            other_dir = tdir / "ep_other"
            ep_dir.mkdir(parents=True, exist_ok=True)
            other_dir.mkdir(parents=True, exist_ok=True)

            low_bg = ep_dir / "low_bg.png"
            _make_sample_lowres_photo(low_bg, (480, 270))

            subj_src = ep_dir / "hero_subj.jpg"
            sample_real = ROOT_DIR / "tools" / "realesrgan" / "input.jpg"
            if sample_real.is_file():
                shutil.copy2(sample_real, subj_src)
            else:
                _make_sample_lowres_photo(subj_src, (400, 400))

            foreign_subj = other_dir / "foreign.jpg"
            shutil.copy2(subj_src, foreign_subj)

            plan = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "target_market": "vi",
                "title_options": [
                    "Cú Sốc Chuỗi Cung Ứng Toàn Cầu",
                    "Vì Sao Giá Vận Tải Biển Tăng Vọt",
                    "Bí Mật Đằng Sau Cơn Sốt Kho Bãi",
                ],
                "thumbnail": {
                    "template": "vi_vivid_impact",
                    "kicker": "CHUỖI CUNG ỨNG",
                    "highlight_metric": "+310%",
                    "headline": "ĐỨT GÃY KHO BÃI",
                    "bg_image_path": str(low_bg),
                    "cutout_source_path": str(subj_src),
                    "skip_feed_preview": True,
                },
                "scenes": [{"narration": "Chuỗi cung ứng tăng 310% chi phí vận tải."}],
            }

            out_jpg = ep_dir / "thumbnail_16x9.jpg"
            info = build_thumbnail_from_plan(plan=plan, run_dir=ep_dir, out_path=out_jpg)
            self.assertTrue(out_jpg.is_file())
            self.assertLess(out_jpg.stat().st_size, 2_000_000)
            with Image.open(out_jpg) as out_im:
                self.assertEqual(out_im.size, (1280, 720))
            self.assertEqual(info.get("engine"), "playwright_studio")

            # Verify strict project_isolation enforcement on cutout_source_path
            bad_plan = json.loads(json.dumps(plan))
            bad_plan["thumbnail"]["cutout_source_path"] = str(foreign_subj)
            with self.assertRaises(RuntimeError) as ctx:
                build_thumbnail_from_plan(plan=bad_plan, run_dir=ep_dir, out_path=ep_dir / "bad.jpg")
            self.assertIn("BLOCKED cross-project", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
