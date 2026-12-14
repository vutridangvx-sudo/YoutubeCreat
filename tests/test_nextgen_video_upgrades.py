#!/usr/bin/env python3
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from compact_transcript import compact_transcript_to_file
from depth_parallax import build_local_i2v_job_spec, estimate_depth_map, render_depth_parallax_mp4
from motion_tokens import export_css_tokens, get_archetype_tokens, spring_ease
from payload_validator import get_channel_bgm_fingerprint, load_shared_catalog, validate_payload
from plan_delta import apply_plan_delta, compact_plan_summary
from timeline_ir import export_otio, parse_otio, plan_to_timeline_ir
from visual_matcher import render_plan_verification_sheets, save_blind_qa_cache
from visual_style_router import recommend_scene_visual, route_plan_visuals
from web_graphics import close_shared_browser, iter_web_chart_rgba, probe_webcodecs_support, render_web_chart_mp4_fast


def _make_sample_plan(num_scenes: int = 12) -> dict:
    scenes = []
    for i in range(1, num_scenes + 1):
        scenes.append(
            {
                "scene_id": f"scene_{i:02d}",
                "narration": f"Phân tích dữ liệu kinh tế chu kỳ số {i} với tỷ lệ tăng trưởng {i * 3.5:.1f}% trong quý này.",
                "shots": [
                    {
                        "spoken_anchor": f"Phân tích dữ liệu {i}",
                        "duration_sec": 3.0,
                        "visual_verified": f"Biểu đồ kinh tế cảnh {i}",
                        "kinetic_overlay": {
                            "mode": "bar_chart" if i % 3 == 0 else "spec_counter",
                            "title": f"CHỈ SỐ #{i}",
                            "target_value": i * 10,
                            "suffix": "%",
                        },
                    },
                    {
                        "spoken_anchor": f"tỷ lệ tăng trưởng {i}",
                        "duration_sec": 2.5,
                        "visual_verified": f"Thẻ nhấn mạnh cảnh {i}",
                        "remotion": {"composition": "MetricCounter", "props": {"value": i * 100}},
                    },
                ],
            }
        )
    return {
        "channel_id": "goc_nhin_vu",
        "video_format": "long_16x9",
        "target_market": "vi",
        "title_options": ["Tiêu đề mẫu A", "Tiêu đề mẫu B", "Tiêu đề mẫu C"],
        "scenes": scenes,
    }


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


class TestNextGenVideoUpgrades(unittest.TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        close_shared_browser()

    def test_01_plan_delta_and_incremental_blind_qa_cache(self) -> None:
        plan = _make_sample_plan(num_scenes=12)
        summary = compact_plan_summary(plan)
        self.assertEqual(summary["scene_count"], 12)
        self.assertEqual(summary["total_shots"], 24)
        self.assertGreater(summary["compression_stats"]["estimated_token_reduction_pct"], 50.0)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            plan_p = td_p / "script_plan.json"
            verify_dir = td_p / "verify_sheets"
            plan_p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

            # Pass 1: Full blind verify sheet (24 shots)
            m1 = render_plan_verification_sheets(plan_p, verify_dir, per_page=6, blind=True, incremental=False)
            self.assertEqual(m1["total_shots"], 24)
            self.assertEqual(m1["sheets_count"], 4)
            self.assertEqual(len(m1["shot_hashes"]), 24)

            # Persist verified hashes into blind_qa_cache.json
            save_blind_qa_cache(
                verify_dir,
                {h: {"shot_key": k, "source": "test_pass"} for k, h in m1["shot_hashes"].items()},
            )

            # Surgical delta patch: modify ONLY shot #1 of scene_05
            patch = {
                "scene_patches": [
                    {
                        "scene_id": "scene_05",
                        "op": "patch",
                        "shot_patches": [
                            {
                                "shot_index": 1,
                                "op": "patch",
                                "fields": {"duration_sec": 4.2, "spoken_anchor": "Cập nhật dữ liệu mới"},
                            }
                        ],
                    }
                ]
            }
            updated_plan, diff = apply_plan_delta(plan, patch)
            self.assertEqual(diff["changed_scene_ids"], ["scene_05"])
            self.assertEqual(len(diff["unchanged_scene_ids"]), 11)
            plan_p.write_text(json.dumps(updated_plan, ensure_ascii=False, indent=2), encoding="utf-8")

            # Pass 2: Incremental blind verify sheet -> MUST skip 23/24 shots!
            m2 = render_plan_verification_sheets(plan_p, verify_dir, per_page=6, blind=True, incremental=True)
            self.assertEqual(m2["total_plan_shots"], 24)
            self.assertEqual(m2["skipped_cached_shots"], 23)
            self.assertEqual(m2["total_shots"], 1)
            self.assertEqual(m2["sheets_count"], 1)
            self.assertGreaterEqual(m2["estimated_vlm_token_saving_pct"], 95.0)
            print(
                f"\n[PROOF: TOKEN] Compact summary saved {summary['compression_stats']['estimated_token_reduction_pct']}% chars | "
                f"Incremental Blind QA skipped {m2['skipped_cached_shots']}/{m2['total_plan_shots']} shots "
                f"({m2['estimated_vlm_token_saving_pct']}% VLM token savings)"
            )

    def test_02_timeline_ir_and_otio_roundtrip(self) -> None:
        plan = _make_sample_plan(num_scenes=4)
        plan["scenes"][0]["shots"][0]["depth_parallax"] = {"camera_move": "orbit_subtle", "parallax_strength": 0.03}
        ir = plan_to_timeline_ir(plan, fps=30)
        self.assertEqual(ir["resolution"], {"width": 1920, "height": 1080})
        self.assertEqual(len(ir["tracks"]["video"]), 8)
        self.assertGreaterEqual(len(ir["template_payloads"]), 4)

        with tempfile.TemporaryDirectory() as td:
            out_otio = Path(td) / "timeline.otio"
            exp = export_otio(plan, out_otio, fps=30, write_payloads_json=True)
            self.assertTrue(Path(exp["otio_path"]).is_file())
            self.assertTrue(Path(exp["payloads_path"]).is_file())

            parsed = parse_otio(out_otio)
            self.assertTrue(parsed["valid"])
            self.assertEqual(parsed["tracks"][0]["clips"], 8)
            self.assertEqual(parsed["tracks"][0]["markers"], 4)
            self.assertAlmostEqual(parsed["total_duration_sec"], ir["total_duration_sec"], places=2)
            print(
                f"\n[PROOF: OTIO] Exported {exp['video_clips_count']} clips + "
                f"{exp['template_payloads_count']} template props ({parsed['total_duration_sec']}s) -> valid Timeline.1"
            )

    def test_03_web_graphics_browser_pool_and_webcodecs_probe(self) -> None:
        probe = probe_webcodecs_support()
        self.assertIn("webcodecs_available", probe)

        chart_spec = {
            "mode": "bar_chart",
            "theme": "dark_editorial",
            "title": "BENCHMARK RENDER TỐC ĐỘ",
            "subtitle": "2026 WebGraphics Fast Path",
            "items": [
                {"label": "A", "value": 42},
                {"label": "B", "value": 88, "highlight": True},
                {"label": "C", "value": 64},
            ],
        }

        # Benchmark 1: Legacy path (cold browser per call + lossless PNG capture)
        t0 = time.perf_counter()
        legacy_frames = sum(
            1
            for _ in iter_web_chart_rgba(
                chart_spec, 1.2, fps=15, canvas_size=(1280, 720), use_browser_pool=False, capture_mode="png"
            )
        )
        t_legacy = time.perf_counter() - t0

        # Benchmark 2: Upgraded path (warm pooled browser + fast CDP JPEG q=96)
        t1 = time.perf_counter()
        fast_frames = sum(
            1
            for _ in iter_web_chart_rgba(
                chart_spec, 1.2, fps=15, canvas_size=(1280, 720), use_browser_pool=True, capture_mode="auto"
            )
        )
        t_fast = time.perf_counter() - t1

        self.assertEqual(legacy_frames, fast_frames)
        self.assertLess(t_fast, t_legacy)

        with tempfile.TemporaryDirectory() as td:
            mp4_out = Path(td) / "chart_fast.mp4"
            render_web_chart_mp4_fast(chart_spec, mp4_out, duration_sec=1.2, fps=30, canvas_size=(1280, 720))
            meta = _ffprobe_json(mp4_out)
            v_stream = [s for s in meta["streams"] if s.get("codec_type") == "video"][0]
            self.assertEqual(int(v_stream["width"]), 1280)
            self.assertEqual(int(v_stream["height"]), 720)
            speedup = t_legacy / max(0.01, t_fast)
            print(
                f"\n[PROOF: WEB_GRAPHICS] Legacy={t_legacy:.2f}s vs Pooled+CDP-Fast={t_fast:.2f}s "
                f"({speedup:.2f}x faster) | WebCodecs={probe}"
            )

    def test_04_motion_tokens_and_25d_depth_parallax(self) -> None:
        tk = get_archetype_tokens("editorial_commentary")
        self.assertEqual(tk["bg"], "#F3EEE4")
        css = export_css_tokens("map_motion_doc")
        self.assertIn("--svp-accent:", css)
        self.assertAlmostEqual(spring_ease(0.0), 0.0, places=4)
        self.assertGreater(spring_ease(0.5), 0.5)

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            img_p = td_p / "scene_still.png"
            out_mp4 = td_p / "parallax_25d.mp4"

            # Create synthetic layered scene (sky gradient + horizon + crisp foreground building)
            im = Image.new("RGB", (1280, 720), (14, 24, 42))
            dr = ImageDraw.Draw(im)
            dr.rectangle([0, 420, 1280, 720], fill=(35, 45, 58))
            dr.rectangle([480, 180, 800, 660], fill=(220, 175, 85), outline=(255, 240, 190), width=6)
            for y in range(210, 620, 50):
                dr.rectangle([520, y, 760, y + 26], fill=(20, 30, 48))
            im.save(img_p)

            dm = estimate_depth_map(im)
            self.assertEqual(dm.shape, (720, 1280))
            self.assertGreater(float(dm.max()), 0.8)

            t0 = time.perf_counter()
            rep = render_depth_parallax_mp4(
                img_p,
                out_mp4,
                duration_sec=1.5,
                fps=30,
                canvas_size=(1280, 720),
                camera_move="orbit_subtle",
            )
            elapsed = time.perf_counter() - t0
            self.assertTrue(out_mp4.is_file())
            meta = _ffprobe_json(out_mp4)
            v_stream = [s for s in meta["streams"] if s.get("codec_type") == "video"][0]
            self.assertEqual(int(v_stream["width"]), 1280)
            self.assertEqual(int(v_stream["height"]), 720)

            i2v_spec = build_local_i2v_job_spec(img_p, "Slow cinematic push-in across illuminated tower", model="wan2.2_q4_gguf")
            self.assertEqual(i2v_spec["min_vram_gb"], 8)
            self.assertEqual(i2v_spec["quantization"], "Q4_K_M_GGUF")
            print(
                f"\n[PROOF: 2.5D PARALLAX] Rendered {rep['frames']} frames (1280x720) in {elapsed:.2f}s | "
                f"Local I2V spec ready ({i2v_spec['model']}, {i2v_spec['min_vram_gb']}GB VRAM)"
            )

    def test_05_visual_style_router_filter_rules(self) -> None:
        # 1. Hook 0-15s must NOT use full graphic even when trend keywords appear
        r_hook = recommend_scene_visual(
            "Thị phần rơi từ 50% năm 1988 xuống 9% năm 2024.",
            channel_id="goc_nhin_vu",
            scene_position="hook_0_15s",
            has_real_broll=True,
        )
        self.assertEqual(r_hook["treatment"], "real_broll_with_overlay")
        self.assertTrue(r_hook["clutter_guard_triggered"])

        # 2. Trend sentence in body -> editorial_motion_story (Editorial Paper)
        r_trend = recommend_scene_visual(
            "Từ năm 1988 đến năm 2024, thị phần bán dẫn Nhật Bản rơi từ 50,3% xuống 9,1%.",
            channel_id="goc_nhin_vu",
            scene_position="body",
        )
        self.assertEqual(r_trend["treatment"], "full_graphic")
        self.assertEqual(r_trend["template"], "editorial_motion_story")
        self.assertEqual(r_trend["palette"], "editorial_paper")

        # 3. Anti-fatigue cooldown blocks back-to-back full graphics
        r_cool = recommend_scene_visual(
            "So với đối thủ Hàn Quốc 62%, Nhật Bản chỉ còn 9%.",
            channel_id="goc_nhin_vu",
            scene_position="body",
            consecutive_full_graphics=1,
            has_real_broll=True,
        )
        self.assertNotEqual(r_cool["treatment"], "full_graphic")
        self.assertTrue(r_cool["clutter_guard_triggered"])

        # 4. Sleep cosmos channel NEVER gets bright editorial_paper
        r_cosmos = recommend_scene_visual(
            "Từ năm 1990 đến 2024, kính viễn vọng ghi nhận 5000 ngoại hành tinh.",
            channel_id="kosmos_nauka_pl",
            scene_position="body",
        )
        self.assertEqual(r_cosmos["palette"], "cosmos_night")
        self.assertEqual(r_cosmos["template"], "cosmos_deep_card")

        # 5. Plain story narration -> pure real B-roll (no unnecessary graphics)
        r_story = recommend_scene_visual(
            "Bên trong hành lang yên ắng của nhà máy cũ, ánh đèn hành lang bật sáng.",
            channel_id="goc_nhin_vu",
            scene_position="body",
        )
        self.assertEqual(r_story["treatment"], "real_broll")
        self.assertEqual(r_story["template"], "")

    def test_06_compact_transcript_shared_catalog_and_payload_validator(self) -> None:
        # 1. Verify EVERY path in assets/shared_catalog.json really exists on disk (zero hallucinated paths)
        cat = load_shared_catalog()
        self.assertGreaterEqual(len(cat.get("sfx") or []), 9)
        self.assertGreaterEqual(len(cat.get("icons") or []), 16)
        self.assertGreaterEqual(len(cat.get("templates") or []), 7)
        for group in ("sfx", "icons", "vectors"):
            for item in cat.get(group) or []:
                rel = item.get("path")
                self.assertTrue((ROOT_DIR / rel).is_file(), f"Missing catalog file on disk: {rel}")

        # 2. Compact a verbose Whisper JSON -> Zero-Gap segments_compact.txt
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            whisper_p = td_p / "transcript.json"
            whisper_data = {
                "segments": [
                    {
                        "id": i,
                        "start": i * 3.5 + 0.2,
                        "end": i * 3.5 + 3.1,
                        "text": f"Phân tích chu kỳ kinh tế câu số {i + 1}.",
                        "words": [{"word": f"w{k}", "start": i * 3.5 + k * 0.2, "end": i * 3.5 + k * 0.2 + 0.15, "probability": 0.99} for k in range(12)],
                    }
                    for i in range(20)
                ]
            }
            whisper_p.write_text(json.dumps(whisper_data, ensure_ascii=False, indent=2), encoding="utf-8")
            compact_p = td_p / "segments_compact.txt"
            rep_c = compact_transcript_to_file(whisper_p, compact_p)
            self.assertEqual(rep_c["segments_count"], 20)
            self.assertGreater(rep_c["reduction_pct"], 85.0)
            lines = compact_p.read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines[1].startswith("[000.00 -> 003.70]"))

        # 3. Validate Zero-Gap + Localized Anti-Overflow (JA <= 26 chars) + VN Map Sovereignty
        bad_ja_payload = {
            "channel_id": "hokai_keizai_jp",
            "scenes": [
                {"startSec": 0.0, "endSec": 5.0, "title": "これは二十六文字を大きく超えてしまう非常に長い日本語タイトルの例です", "template": "editorial_motion_story", "sfxId": "line_draw"},
                {"startSec": 5.5, "endSec": 10.0, "title": "短いタイトル", "template": "living_dossier_card"},
            ],
        }
        res_bad = validate_payload(bad_ja_payload, audio_duration_sec=10.0, catalog=cat)
        self.assertFalse(res_bad["passed"])
        self.assertTrue(any("tràn chữ title" in e for e in res_bad["errors"]))
        self.assertTrue(any("Hở/chồng lấp thời gian" in e for e in res_bad["errors"]))

        bad_vn_map = {
            "channel_id": "goc_nhin_vu",
            "scenes": [{"startSec": 0.0, "endSec": 4.0, "title": "Bản đồ", "template": "intl_corridor_map"}],
        }
        res_vn = validate_payload(bad_vn_map, audio_duration_sec=4.0, catalog=cat)
        self.assertFalse(res_vn["passed"])
        self.assertTrue(any("bị cấm cho thị trường 'vi'" in e for e in res_vn["errors"]))

        good_payload = {
            "channel_id": "goc_nhin_vu",
            "scenes": [
                {"startSec": 0.0, "endSec": 5.0, "title": "Cú Rơi Thị Phần Bán Dẫn Nhật", "template": "editorial_motion_story", "sfxId": "line_draw"},
                {"startSec": 5.0, "endSec": 10.0, "title": "Hồ Sơ Nhà Máy 1988", "template": "living_dossier_card", "sfxId": "paper_slide"},
            ],
        }
        res_ok = validate_payload(good_payload, audio_duration_sec=10.0, catalog=cat)
        self.assertTrue(res_ok["passed"], f"Expected PASS, got {res_ok['errors']}")

        # 4. Per-channel audio BGM fingerprint differentiation
        fp_vn = get_channel_bgm_fingerprint("goc_nhin_vu")
        fp_jp = get_channel_bgm_fingerprint("hokai_keizai_jp")
        self.assertNotEqual(fp_vn["rate_factor"], fp_jp["rate_factor"])
        self.assertIn("sidechaincompress", fp_vn["sidechain_duck_filter"])
        print(
            f"\n[PROOF: SCHEMA+CATALOG] Whisper compact reduced {rep_c['reduction_pct']}% | "
            f"Catalog verified ({len(cat['sfx'])} SFX, {len(cat['icons'])} icons, {len(cat['templates'])} templates) | "
            f"BGM fingerprints VN={fp_vn['rate_factor']} vs JP={fp_jp['rate_factor']}"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
