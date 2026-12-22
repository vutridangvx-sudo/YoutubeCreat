#!/usr/bin/env python3
"""Empirical unit & integration tests for `rust_render_core` & `rust_render_bridge.py`."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from post_render_qa import run_post_render_qa  # noqa: E402
from remotion_renderer import is_remotion_ready, render_remotion_clip  # noqa: E402
from rust_render_bridge import (  # noqa: E402
    RUST_NATIVE_COMPOSITIONS,
    compute_rust_audio_drift_plan,
    is_rust_render_ready,
    render_rust_composition,
    render_rust_still,
    run_rust_perceptual_audit,
)


def _ffprobe_stream(media_path: Path) -> dict:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(res.stdout)
    return next(s for s in payload["streams"] if s["codec_type"] == "video")


class TestRustRenderCore(unittest.TestCase):
    def test_01_rust_binary_and_local_fonts_ready(self) -> None:
        ok, detail = is_rust_render_ready(auto_build=False)
        self.assertTrue(ok, detail)
        self.assertIn("READY", detail)
        rem_ok, rem_detail = is_remotion_ready()
        self.assertTrue(rem_ok, rem_detail)

    def test_02_still_cold_start_and_closed_loop_self_heal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_png = Path(tmp) / "healed_headline.png"
            # Intentionally pass banned neon red `#FF0000` and very long Vietnamese text
            rep = render_rust_still(
                "KineticHeadline",
                {
                    "kicker": "KIỂM ĐỊNH TỰ VÁ LỖI WCAG",
                    "headline": (
                        "Nghịch lý chuỗi cung ứng bán dẫn toàn cầu: "
                        "Đổ gần 500 tỷ đồng đầu tư nhưng thiếu nhân lực thiết kế lõi"
                    ),
                    "subline": "Kiểm chứng dấu chồng tiếng Việt, tự động khử đỏ neon #FF0000 sang Đỏ Đất chuẩn phát sóng",
                    "highlightMetric": "73,8%",
                    "accentColor": "#FF0000",
                    "theme": "editorial_print",
                },
                frame=28,
                width=1920,
                height=1080,
                out_path=out_png,
                self_heal=True,
            )
            self.assertTrue(rep["ok"])
            self.assertTrue(out_png.is_file())
            self.assertGreater(out_png.stat().st_size, 15_000)
            patches = rep["self_heal"]["applied_patches"]
            self.assertTrue(
                any("neon red" in p.lower() for p in patches),
                f"Expected neon-red self-heal patch, got: {patches}",
            )

    def test_03_all_five_compositions_multilingual_and_timescale_30000(self) -> None:
        cases = [
            (
                "KineticHeadline",
                {
                    "kicker": "GÓC NHÌN CỦA VŨ",
                    "headline": "Đổ gần 13 đồng, thu chưa đầy 1 đồng",
                    "subline": "Kiểm chứng dấu tiếng Việt & Motion Blur 180°",
                    "highlightMetric": "38,5 TỶ",
                    "theme": "tactile_doc_dark",
                },
                (1080, 1920),
            ),
            (
                "MetricCounter",
                {
                    "label": "崩壊の構造｜半導体投資",
                    "targetValue": 500,
                    "suffix": " 億円",
                    "sublabel": "日本の黒子技術と世界シェアの推移",
                    "sourceNote": "出典: 経済産業省 2026",
                    "theme": "editorial_print",
                    "bars": [
                        {"label": "設備投資総額", "value": 500, "displayValue": "500 億円", "highlight": True},
                        {"label": "回収実績", "value": 125, "displayValue": "125 億円"},
                    ],
                },
                (1920, 1080),
            ),
            (
                "EditorialVersus",
                {
                    "kicker": "PORÓWNANIE KOSZTÓW · DACH & PL",
                    "title": "Rozsądny Portfel vs Klartext Kasse",
                    "leftTag": "TARYFA DYNAMICZNA",
                    "leftValue": "0,68 zł/kWh",
                    "leftSub": "Oszczędność przy pompie ciepła",
                    "rightTag": "STANDARDTARIF DE",
                    "rightValue": "€0,41/kWh",
                    "rightSub": "Versteckte Grundgebühr im Winter",
                    "takeaway": "Różnica wynika ze struktury opłat stałych",
                    "theme": "archival_dossier",
                },
                (1920, 1080),
            ),
            (
                "QuoteCard",
                {
                    "quote": "Dữ liệu thực tế luôn lên tiếng rõ ràng hơn mọi lời hứa.",
                    "author": "Phân tích độc lập",
                    "role": "Hồ sơ kiểm toán 2026",
                    "theme": "tactile_doc_dark",
                },
                (640, 360),
            ),
            (
                "TimelineMilestone",
                {
                    "heading": "Vòng xoay 20 năm quản lý vốn",
                    "theme": "editorial_print",
                    "milestones": [
                        {"year": "2006", "title": "Mô hình tập đoàn", "detail": "Thử nghiệm quy mô lớn"},
                        {"year": "2018", "title": "Tách đại diện vốn", "detail": "Cơ chế giám sát độc lập"},
                        {"year": "2025", "title": "Tái cơ cấu toàn diện", "detail": "Chuẩn hóa hiệu quả", "highlight": True},
                    ],
                },
                (1280, 720),
            ),
        ]
        self.assertEqual({c[0] for c in cases}, set(RUST_NATIVE_COMPOSITIONS))

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            for comp, props, (w, h) in cases:
                out_mp4 = tdir / f"{comp}.mp4"
                render_remotion_clip(
                    composition=comp,
                    props=props,
                    duration=1.2,
                    width=w,
                    height=h,
                    fps=30,
                    out_path=out_mp4,
                    cache_dir=tdir / "_cache",
                    backend="rust",
                    shutter_angle_deg=180.0,
                    shutter_samples=2,
                )
                self.assertTrue(out_mp4.is_file(), comp)
                vs = _ffprobe_stream(out_mp4)
                self.assertEqual(int(vs["width"]), w)
                self.assertEqual(int(vs["height"]), h)
                self.assertEqual(vs["codec_name"], "h264")
                self.assertEqual(vs["pix_fmt"], "yuv420p")
                self.assertEqual(vs.get("time_base"), "1/30000")

    def test_04_transparent_vp9_alpha_overlay_and_perceptual_qa(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            webm_out = tdir / "overlay.webm"
            res = render_rust_composition(
                "MetricCounter",
                {
                    "label": "THỊ PHẦN BÁN DẪN",
                    "targetValue": 68,
                    "suffix": "%",
                    "sublabel": "Lớp đồ họa RGBA đè trực tiếp trên B-roll thật",
                },
                duration=1.0,
                width=640,
                height=360,
                fps=30,
                out_path=webm_out,
                shutter_angle_deg=0.0,
                transparent=True,
            )
            self.assertTrue(webm_out.is_file())
            self.assertEqual(res["encoder_used"], "libvpx-vp9")
            vs = _ffprobe_stream(webm_out)
            self.assertEqual(vs["codec_name"], "vp9")

            mp4_out = tdir / "qa_target.mp4"
            render_remotion_clip(
                composition="KineticHeadline",
                props={"headline": "Kiểm toán phát sóng tự động", "theme": "tactile_doc_dark"},
                duration=1.5,
                width=640,
                height=360,
                fps=30,
                out_path=mp4_out,
                cache_dir=tdir / "_cache",
                backend="rust",
            )
            qa_rep = run_post_render_qa(mp4_out, None, tdir / "qa_out")
            self.assertTrue(qa_rep["passed"], qa_rep)
            self.assertGreaterEqual(qa_rep["broadcast_score"], 85.0)
            self.assertIn("perceptual_audit", qa_rep)
            self.assertGreater(qa_rep["perceptual_audit"].get("sampled_frames", 0), 0)

            direct_audit = run_rust_perceptual_audit(mp4_out)
            self.assertIsNotNone(direct_audit)
            assert direct_audit is not None
            self.assertTrue(direct_audit["passed"])

    def test_05_rational_zero_drift_audio_boundary_60_minutes(self) -> None:
        # 1,200 clips of 90 frames at 29.97 fps (30000/1001) = 60 minutes @ 48 kHz
        rep = compute_rust_audio_drift_plan([90] * 1200, sample_rate=48000, fps=29.97)
        self.assertTrue(rep["zero_drift_verified"])
        self.assertEqual(rep["allocated_total_samples"], rep["exact_total_samples"])
        self.assertLessEqual(rep["max_rational_boundary_error_samples"], 0.500001)
        self.assertGreater(abs(rep["naive_cumulative_drift_samples"]), 60_000)

    def test_06_international_25d_map_pacific_wrap_blocs_and_vi_guard(self) -> None:
        from map_animator import iter_map_zoom_rgba, render_map_preview_png, render_map_zoom_mp4

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # 1. Vietnam default MUST still reject show_vn_islands=False
            with self.assertRaises(ValueError):
                render_map_preview_png({"show_vn_islands": False}, tdir / "bad.png")

            # 2. International Trans-Pacific Semiconductor Route (Tokyo -> San Francisco across ±180° Date Line)
            spec_pacific = {
                "target_market": "ja",
                "map_standard": "international",
                "theme": "tactile_doc_dark",
                "date_badge": "2026 SUPPLY CHAIN",
                "kicker": "太平洋半導体回廊",
                "title": "日本・米国 先端チップ供給網",
                "center_start": [155.0, 34.0],
                "center_end": [178.0, 36.0],
                "zoom_start": 1.9,
                "zoom_end": 2.4,
                "pitch_start": 14.0,
                "pitch_end": 24.0,
                "highlights": [
                    {"iso_a3": "JPN", "color": "#D8A23A", "label": "日本", "stat": "素材シェア 52%"},
                    {"iso_a3": "USA", "color": "#5B8DBE", "label": "米国", "stat": "設計シェア 68%"},
                ],
                "routes": [
                    {
                        "from": [139.69, 35.68],
                        "to": [-122.42, 37.77],
                        "color": "#C84B31",
                        "style": "solid",
                        "label": "太平洋直行ルート",
                    }
                ],
            }
            preview_png = tdir / "pacific_ja.png"
            render_map_preview_png(spec_pacific, preview_png, progress=0.95, canvas_size=(1280, 720))
            self.assertTrue(preview_png.is_file())
            self.assertGreater(preview_png.stat().st_size, 20_000)

            # Raw RGBA frame iterator compatibility with tactical_graphics / video_builder
            frames = list(iter_map_zoom_rgba(spec_pacific, duration_sec=0.5, fps=10, canvas_size=(640, 360)))
            self.assertGreaterEqual(len(frames), 5)
            self.assertEqual(len(frames[0]), 640 * 360 * 4)

            # Direct H.264 MP4 output (`timescale=30000`) for European DACH/EU27 geopolitics
            spec_eu = {
                "target_market": "pl",
                "map_standard": "international",
                "theme": "editorial_parchment",
                "kicker": "MAPA EKONOMII · ENERGIA",
                "title": "Koszty energii w Unii Europejskiej",
                "center_start": [13.5, 50.5],
                "center_end": [15.5, 51.2],
                "zoom_start": 3.5,
                "zoom_end": 4.3,
                "pitch_start": 10.0,
                "pitch_end": 22.0,
                "highlights": [
                    {"iso_a3": "EU27", "color": "#C5C0B4", "show_label": False},
                    {"iso_a3": "POL", "color": "#C84B31", "label": "POLSKA", "stat": "0,68 zł/kWh"},
                    {"iso_a3": "DEU", "color": "#1D4E89", "label": "NIEMCY", "stat": "€0,41/kWh"},
                    {"iso_a3": "CZE", "color": "#1B665B", "label": "CZECHY", "stat": "€0,34/kWh"},
                ],
            }
            eu_mp4 = tdir / "eu_map.mp4"
            rep_mp4 = render_map_zoom_mp4(spec_eu, eu_mp4, duration_sec=1.2, fps=30, canvas_size=(1280, 720))
            self.assertTrue(rep_mp4["ok"])
            self.assertFalse(rep_mp4["show_vn_islands"])
            vs = _ffprobe_stream(eu_mp4)
            self.assertEqual(int(vs["width"]), 1280)
            self.assertEqual(int(vs["height"]), 720)
            self.assertEqual(vs.get("time_base"), "1/30000")

    def test_07_subpixel_bilinear_25d_parallax_with_motion_blur(self) -> None:
        from PIL import Image, ImageDraw
        from depth_parallax import render_depth_parallax_mp4

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            src_png = tdir / "archival_still.png"
            im = Image.new("RGB", (1280, 720), (22, 28, 38))
            dr = ImageDraw.Draw(im)
            dr.rectangle([120, 140, 1160, 620], fill=(235, 228, 212), outline=(200, 75, 49), width=6)
            im.save(src_png)

            out_mp4 = tdir / "parallax_out.mp4"
            rep = render_depth_parallax_mp4(
                src_png,
                out_mp4,
                duration_sec=1.2,
                fps=30,
                canvas_size=(1280, 720),
                camera_move="push_in",
            )
            self.assertEqual(rep.get("engine"), "rust_render_core_bilinear_180deg")
            self.assertTrue(out_mp4.is_file())
            vs = _ffprobe_stream(out_mp4)
            self.assertEqual(int(vs["width"]), 1280)
            self.assertEqual(int(vs["height"]), 720)
            self.assertEqual(vs.get("time_base"), "1/30000")

    def test_08_strict_chart_grammar_all_four_modes_zero_browser(self) -> None:
        from web_graphics import iter_web_chart_rgba, render_web_chart_mp4_fast, render_web_chart_preview_png

        chart_cases = [
            {
                "mode": "bar_chart",
                "theme": "dark_editorial",
                "target_market": "de",
                "kicker": "KLARTEXT KASSE · PREISCHECK",
                "title": "Lebensmittelinflation im DACH-Raum",
                "hero_stat": "+28,4%",
                "hero_label": "KUMULIERT",
                "suffix": "%",
                "items": [
                    {"label": "2023", "value": 11.2},
                    {"label": "2024", "value": 18.6},
                    {"label": "2026", "value": 28.4, "highlight": True},
                ],
                "source": "Statistisches Bundesamt",
            },
            {
                "mode": "line_chart",
                "theme": "parchment",
                "target_market": "ja",
                "kicker": "崩壊の構造｜実質賃金",
                "title": "半導体投資と設備稼働率の推移",
                "suffix": "%",
                "x_labels": ["2022", "2023", "2024", "2025", "2026"],
                "series": [
                    {"name": "日本", "values": [42.0, 48.5, 55.0, 63.2, 71.4], "color": "#C84B31"},
                    {"name": "EU平均", "values": [38.0, 39.2, 41.0, 43.5, 46.0], "color": "#1D4E89"},
                ],
                "milestones": [{"x": "2024", "label": "補助金第2弾"}],
                "source": "経済産業省",
            },
            {
                "mode": "donut_breakdown",
                "theme": "transparent_overlay",
                "target_market": "pl",
                "kicker": "ROZSĄDNY PORTFEL",
                "title": "Struktura rachunku za prąd",
                "suffix": "%",
                "center_value": "100%",
                "center_label": "RACHUNEK",
                "items": [
                    {"label": "Energia czynna", "value": 46.0},
                    {"label": "Dystrybucja", "value": 34.0},
                    {"label": "Opłaty stałe i VAT", "value": 20.0},
                ],
            },
            {
                "mode": "sankey_flow",
                "theme": "dark_editorial",
                "target_market": "en",
                "kicker": "CAPITAL ALLOCATION",
                "title": "AI Data Center Capex Flow",
                "prefix": "$",
                "suffix": "B",
                "nodes": [
                    {"name": "Hyperscale Capex"},
                    {"name": "GPU Compute"},
                    {"name": "Power & Cooling"},
                    {"name": "TSMC CoWoS"},
                    {"name": "Grid Upgrades"},
                ],
                "links": [
                    {"source": "Hyperscale Capex", "target": "GPU Compute", "value": 72.0},
                    {"source": "Hyperscale Capex", "target": "Power & Cooling", "value": 28.0},
                    {"source": "GPU Compute", "target": "TSMC CoWoS", "value": 54.0},
                    {"source": "Power & Cooling", "target": "Grid Upgrades", "value": 22.0},
                ],
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            for idx, spec in enumerate(chart_cases):
                out_png = tdir / f"chart_{idx}_{spec['mode']}.png"
                render_web_chart_preview_png(spec, out_png, progress=0.95, canvas_size=(1280, 720), backend="rust")
                self.assertTrue(out_png.is_file(), spec["mode"])
                self.assertGreater(out_png.stat().st_size, 10_000)

                frames = list(iter_web_chart_rgba(spec, duration_sec=0.5, fps=10, canvas_size=(640, 360), backend="rust"))
                self.assertGreaterEqual(len(frames), 5)
                self.assertEqual(len(frames[0]), 640 * 360 * 4)

            mp4_out = tdir / "line_ja.mp4"
            render_web_chart_mp4_fast(chart_cases[1], mp4_out, duration_sec=1.2, fps=30, canvas_size=(1280, 720), backend="rust")
            vs = _ffprobe_stream(mp4_out)
            self.assertEqual(int(vs["width"]), 1280)
            self.assertEqual(vs.get("time_base"), "1/30000")

    def test_09_tactical_rgba_overlays_transparent_alpha(self) -> None:
        from PIL import Image
        from tactical_graphics import iter_kinetic_overlay_rgba, render_preview_png

        overlay_cases = [
            {
                "mode": "spec_counter",
                "target_market": "ja",
                "label": "黒子技術の世界シェア",
                "target_value": 92.4,
                "suffix": "%",
                "sublabel": "極薄銅箔・半導体パッケージ基板",
            },
            {
                "mode": "versus_split",
                "target_market": "de",
                "kicker": "PREISVERGLEICH",
                "title": "Markenprodukt vs Eigenmarke",
                "left_tag": "MARKENPREIS",
                "left_val": 4.89,
                "left_prefix": "€",
                "left_decimals": 2,
                "right_tag": "DISCOUNTER",
                "right_val": 1.95,
                "right_prefix": "€",
                "right_decimals": 2,
            },
            {
                "mode": "reticle_stat",
                "target_market": "pl",
                "label": "KOSZT OGRZEWANIA",
                "display_text": "-340 zł/mies.",
                "sublabel": "Po termomodernizacji budynku",
            },
            {
                "mode": "dossier_highlight",
                "target_market": "en",
                "kicker": "AUDIT FILING · SEC 10-K",
                "stamp": "VERIFIED",
                "line1": "Operating cash flow remained positive while",
                "highlight_line": "capital expenditure jumped 240% year-over-year",
                "line3": "across three hyperscale compute regions.",
            },
        ]

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            for idx, spec in enumerate(overlay_cases):
                out_png = tdir / f"ov_{idx}_{spec['mode']}.png"
                render_preview_png(spec, 1.4, out_png, canvas_size=(1280, 720))
                self.assertTrue(out_png.is_file(), spec["mode"])
                with Image.open(out_png) as im:
                    self.assertEqual(im.mode, "RGBA")
                    # Verify transparent corner pixel (`0` alpha so live B-roll shows through!)
                    corner_a = im.getpixel((1275, 715))[3]
                    self.assertEqual(corner_a, 0, f"Expected transparent corner for {spec['mode']}, got alpha={corner_a}")

                frames = list(iter_kinetic_overlay_rgba(spec, duration_sec=0.5, fps=10, canvas_size=(640, 360)))
                self.assertGreaterEqual(len(frames), 5)
                self.assertEqual(len(frames[0]), 640 * 360 * 4)


if __name__ == "__main__":
    unittest.main()
