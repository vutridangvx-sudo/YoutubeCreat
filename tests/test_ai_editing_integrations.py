#!/usr/bin/env python3
"""
End-to-End Integration Verification for the 4 AI Video Editing Pillars:
  1. smart_editor.py (PySceneDetect scene cuts, smart 9:16 reframe, auto-editor/FFmpeg trim)
  2. word_aligner.py (faster-whisper acoustic word timestamps + Vietnamese reconciliation + caching)
  3. remotion_renderer.py (Remotion TSX composition rendering + Vietnamese diacritics + timescale=30000)
  4. genai_broll.py (ComfyUI VACE JSON workflows, sovereignty prompt block, health check)
  5. video_builder.py + incremental_cache + project_isolation + compliance_guard integration
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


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


class TestAIEditingIntegrations(unittest.TestCase):
    work_dir: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.work_dir = ROOT_DIR / "runs" / "_verify_ai_tools"
        if cls.work_dir.exists():
            shutil.rmtree(cls.work_dir, ignore_errors=True)
        cls.work_dir.mkdir(parents=True, exist_ok=True)
        (cls.work_dir / "sources" / "sample_src").mkdir(parents=True, exist_ok=True)

        # Build synthetic 16:9 test video (3 visually distinct scenes + 2.0s silent gap in middle)
        # Scene A (0-2s): blue + 440Hz tone
        # Scene B (2-4s): red + silence
        # Scene C (4-6s): green + 660Hz tone
        cls.sample_video = cls.work_dir / "sources" / "sample_src" / "raw_video.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-f", "lavfi", "-i", "color=c=blue:s=1280x720:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=2",
            "-f", "lavfi", "-i", "color=c=red:s=1280x720:r=30:d=2",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=mono:sample_rate=44100:d=2",
            "-f", "lavfi", "-i", "color=c=green:s=1280x720:r=30:d=2",
            "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=44100:duration=2",
            "-filter_complex",
            "[0:v]drawbox=x=180:y=160:w=220:h=360:color=white:t=fill[v0];"
            "[2:v]drawbox=x=840:y=180:w=240:h=320:color=yellow:t=fill[v1];"
            "[4:v]drawbox=x=520:y=140:w=260:h=380:color=black:t=fill[v2];"
            "[v0][1:a][v1][3:a][v2][5:a]concat=n=3:v=1:a=1[v][a]",
            "-map", "[v]",
            "-map", "[a]",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            str(cls.sample_video),
        ]
        subprocess.run(cmd, capture_output=True, check=True)
        (cls.work_dir / "sources" / "sample_src" / "manifest.json").write_text(
            json.dumps({"source_type": "local", "title": "Synthetic 3-scene clip"}),
            encoding="utf-8",
        )

    @classmethod
    def tearDownClass(cls) -> None:
        if os.environ.get("KEEP_VERIFY_ARTIFACTS") != "1":
            shutil.rmtree(cls.work_dir, ignore_errors=True)

    def test_01_smart_editor_scenes_reframe_trim(self) -> None:
        from smart_editor import auto_trim_silence, compute_smart_reframe_crop, detect_scenes, extract_scene_aware_keyframes

        scenes = detect_scenes(self.sample_video, threshold=20.0, min_scene_len_sec=0.5)
        self.assertGreaterEqual(len(scenes), 2, f"Expected >=2 scenes, got {scenes}")

        frames, sc_list = extract_scene_aware_keyframes(
            self.sample_video, 6.0, self.work_dir / "scene_frames", max_frames=6, threshold=20.0, min_scene_len_sec=0.5
        )
        self.assertGreaterEqual(len(frames), 2)
        self.assertTrue(all(Path(f["path"]).exists() for f in frames))

        reframe = compute_smart_reframe_crop(self.sample_video, start=0.1, end=1.9, target_w=1080, target_h=1920)
        self.assertTrue(reframe["crop_expr"].startswith("crop="))
        cw, ch = reframe["crop_size"]
        self.assertEqual(ch, 720)
        self.assertGreaterEqual(cw, 400)
        self.assertLessEqual(cw, 410)

        trimmed_out = self.work_dir / "sources" / "sample_src" / "trimmed.mp4"
        trim_res = auto_trim_silence(
            self.sample_video,
            trimmed_out,
            margin="0.10sec",
            silent_threshold=0.04,
            episode_root=self.work_dir,
        )
        self.assertTrue(trimmed_out.exists())
        self.assertLess(trim_res["out_duration"], trim_res["in_duration"] - 0.5)

        # Verify isolation guard blocks cross-project target
        other_ep = ROOT_DIR / "runs" / "_forbidden_other_proj" / "leak.mp4"
        with self.assertRaises(RuntimeError):
            auto_trim_silence(self.sample_video, other_ep, episode_root=self.work_dir)

    def test_02_word_aligner_vietnamese(self) -> None:
        from word_aligner import align_audio_words, find_anchor_timestamp

        voice_dir = ROOT_DIR / "runs" / "_lab" / "voice_samples"
        if not voice_dir.exists():
            voice_dir = ROOT_DIR / "runs" / "voice_samples"
        sample_mp3 = voice_dir / "04_Quoc_Tuan_TechFast.mp3"
        sample_txt = voice_dir / "tech_sample.txt"
        self.assertTrue(sample_mp3.exists(), f"Missing sample audio: {sample_mp3}")
        ref_text = sample_txt.read_text(encoding="utf-8").strip()
        audio_mp3 = self.work_dir / "vi_sample.mp3"
        shutil.copy2(sample_mp3, audio_mp3)

        cache_dir = self.work_dir / "_cache"
        words = align_audio_words(
            audio_mp3,
            reference_text=ref_text,
            language="vi",
            model_size="tiny",
            cache_dir=cache_dir,
        )
        self.assertGreaterEqual(len(words), 15)
        self.assertTrue(all(w["start"] < w["end"] for w in words))

        t_anchor = find_anchor_timestamp("tốc độ 90 km", words, 0.0, words[-1]["end"] + 0.5)
        self.assertIsNotNone(t_anchor)

        # Second call must hit cache fast
        t0 = time.monotonic()
        words_cached = align_audio_words(
            audio_mp3,
            reference_text=ref_text,
            language="vi",
            model_size="tiny",
            cache_dir=cache_dir,
        )
        dt = time.monotonic() - t0
        self.assertEqual(words, words_cached)
        self.assertLess(dt, 0.5)

    def test_03_remotion_renderer_and_vietnamese_frame(self) -> None:
        from remotion_renderer import is_remotion_ready, render_remotion_clip

        ready, msg = is_remotion_ready()
        self.assertTrue(ready, msg)

        out_mp4 = self.work_dir / "remotion_test.mp4"
        render_remotion_clip(
            composition="KineticHeadline",
            props={
                "kicker": "GÓC NHÌN CỦA VŨ",
                "headline": "Nghịch lý tăng trưởng năm 2026",
                "subline": "Kiểm chứng dấu tiếng Việt & nhịp chuyển động",
                "highlightMetric": "73%",
            },
            duration=2.0,
            width=1080,
            height=1920,
            fps=30,
            out_path=out_mp4,
            cache_dir=self.work_dir / "_cache" / "remotion",
        )
        self.assertTrue(out_mp4.exists())
        probe = _ffprobe_json(out_mp4)
        vs = next(s for s in probe["streams"] if s["codec_type"] == "video")
        self.assertEqual(int(vs["width"]), 1080)
        self.assertEqual(int(vs["height"]), 1920)
        self.assertEqual(vs["codec_name"], "h264")
        self.assertEqual(vs["pix_fmt"], "yuv420p")
        self.assertEqual(vs.get("time_base"), "1/30000")

        # Extract frame at 1.0s for visual inspection
        frame_jpg = self.work_dir / "remotion_frame_1s.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-ss", "1.0", "-i", str(out_mp4), "-frames:v", "1", str(frame_jpg)],
            capture_output=True,
            check=True,
        )
        self.assertTrue(frame_jpg.exists())

    def test_04_genai_broll_safety_and_workflows(self) -> None:
        from genai_broll import WORKFLOWS_DIR, check_server_health, validate_genai_prompt_safety

        for wf_name in ("vace_t2v_1.3b.json", "vace_v2v_edit.json"):
            wf_path = WORKFLOWS_DIR / wf_name
            self.assertTrue(wf_path.exists(), f"Missing {wf_path}")
            data = json.loads(wf_path.read_text(encoding="utf-8"))
            self.assertIsInstance(data, dict)

        with self.assertRaises(ValueError):
            validate_genai_prompt_safety("bản đồ Việt Nam và Biển Đông")
        with self.assertRaises(ValueError):
            validate_genai_prompt_safety("animated map with nine-dash line")
        validate_genai_prompt_safety("cinematic aerial view of automated semiconductor factory cleanroom")

        health = check_server_health("http://127.0.0.1:59999", timeout=1.0)
        self.assertFalse(health["reachable"])
        self.assertTrue(bool(health["error"]))

    def test_05_video_builder_and_compliance_integration(self) -> None:
        from incremental_cache import BuildCacheManager
        from video_builder import render_clean_9x16_clips

        cache_mgr = BuildCacheManager(self.work_dir, enabled=True)
        clips = [
            {
                "source_video_path": str(self.sample_video),
                "start": 0.2,
                "end": 1.8,
                "exact_out_dur": 1.5,
                "framing": "smart_reframe",
                "speed": 1.0,
            },
            {
                "remotion": {
                    "composition": "MetricCounter",
                    "props": {
                        "label": "CHỈ SỐ KIỂM THỬ",
                        "targetValue": 73.5,
                        "decimals": 1,
                        "suffix": "%",
                        "sublabel": "Tăng trưởng thực chứng",
                    },
                },
                "exact_out_dur": 1.5,
            },
        ]
        out_vis = self.work_dir / "clean_visual_test.mp4"
        vis_path, distinct_cnt, _, _, _ = render_clean_9x16_clips(
            default_source_video=None,
            clips=clips,
            target_duration=3.0,
            mirror_default=False,
            out_visual=out_vis,
            work_dir=self.work_dir,
            enable_field_audio=False,
            aspect_mode="short_9x16",
            episode_root=self.work_dir,
            cache_mgr=cache_mgr,
        )
        self.assertTrue(vis_path.exists())
        self.assertGreaterEqual(distinct_cnt, 1)
        probe = _ffprobe_json(vis_path)
        vs = next(s for s in probe["streams"] if s["codec_type"] == "video")
        self.assertEqual(int(vs["width"]), 1080)
        self.assertEqual(int(vs["height"]), 1920)
        dur = float(probe["format"]["duration"])
        self.assertAlmostEqual(dur, 3.0, delta=0.35)

        # Rebuild immediately -> both shots must hit incremental cache
        cache_mgr2 = BuildCacheManager(self.work_dir, enabled=True)
        render_clean_9x16_clips(
            default_source_video=None,
            clips=clips,
            target_duration=3.0,
            mirror_default=False,
            out_visual=out_vis,
            work_dir=self.work_dir,
            enable_field_audio=False,
            aspect_mode="short_9x16",
            episode_root=self.work_dir,
            cache_mgr=cache_mgr2,
        )
        self.assertEqual(cache_mgr2.stats["shot_hits"], 2)
        self.assertEqual(cache_mgr2.stats["shot_misses"], 0)

    def test_06_compliance_guard_with_remotion(self) -> None:
        from compliance_guard import audit_script_plan

        # Clean remotion shot must NOT trigger "Không tìm thấy file video nguồn"
        plan_clean = {
            "channel_id": "tech_decode",
            "video_format": "short_9x16",
            "narration_text": (
                "Cơ chế hoạt động của động cơ phản lực mới dựa trên nguyên lý nén hai tầng giúp giảm 24% nhiên liệu "
                "và tăng lực đẩy so với thế hệ trước nhờ vật liệu gốm chịu nhiệt độ cao trong buồng đốt."
            ),
            "clips": [
                {
                    "remotion": {
                        "composition": "MetricCounter",
                        "props": {"label": "TIẾT KIỆM NHIÊN LIỆU", "targetValue": 24, "suffix": "%"},
                    },
                    "start": 0.0,
                    "end": 3.0,
                    "visual_verified": "Thẻ đồ họa Remotion hiển thị tỷ lệ tiết kiệm 24%",
                }
            ],
        }
        p_clean = self.work_dir / "plan_clean_remotion.json"
        p_clean.write_text(json.dumps(plan_clean, ensure_ascii=False, indent=2), encoding="utf-8")
        rep_clean = audit_script_plan(p_clean)
        self.assertFalse(
            any("Không tìm thấy file video nguồn" in v for v in rep_clean["hard_violations"]),
            f"Unexpected missing-source violation: {rep_clean['hard_violations']}",
        )

        # Remotion shot mentioning Vietnam map without verification MUST still be blocked
        plan_map = {
            "channel_id": "tech_decode",
            "video_format": "short_9x16",
            "narration_text": "Phân tích hạ tầng khu vực nhờ cơ chế kết nối đa điểm.",
            "clips": [
                {
                    "remotion": {
                        "composition": "KineticHeadline",
                        "props": {"headline": "Bản đồ Việt Nam và Biển Đông"},
                    },
                    "start": 0.0,
                    "end": 3.0,
                    "visual_verified": "Bản đồ Việt Nam",
                }
            ],
        }
        p_map = self.work_dir / "plan_map_remotion.json"
        p_map.write_text(json.dumps(plan_map, ensure_ascii=False, indent=2), encoding="utf-8")
        rep_map = audit_script_plan(p_map)
        self.assertTrue(
            any("chủ quyền" in v.lower() for v in rep_map["hard_violations"]),
            f"Expected map sovereignty violation, got: {rep_map['hard_violations']}",
        )

        # Vietnam-market channel (`tech_decode`) attempting to override target_market/map_standard MUST be blocked
        plan_override_blocked = {
            **plan_map,
            "target_market": "ja",
            "map_standard": "international",
        }
        p_override = self.work_dir / "plan_map_override_blocked.json"
        p_override.write_text(json.dumps(plan_override_blocked, ensure_ascii=False, indent=2), encoding="utf-8")
        rep_override = audit_script_plan(p_override)
        self.assertTrue(
            any("KHÓA THỊ TRƯỜNG KÊNH" in v for v in rep_override["hard_violations"]),
            f"Expected channel market lock violation, got: {rep_override['hard_violations']}",
        )

        # Legitimate foreign-market channel ('map_keizai_jp') waives VN sovereignty guard
        plan_map_ja = {
            **plan_map,
            "channel_id": "map_keizai_jp",
            "target_market": "ja",
            "map_standard": "international",
        }
        p_map_ja = self.work_dir / "plan_map_remotion_ja.json"
        p_map_ja.write_text(json.dumps(plan_map_ja, ensure_ascii=False, indent=2), encoding="utf-8")
        rep_map_ja = audit_script_plan(p_map_ja)
        self.assertFalse(
            any("chủ quyền" in v.lower() for v in rep_map_ja["hard_violations"]),
            f"Unexpected map sovereignty violation for foreign market: {rep_map_ja['hard_violations']}",
        )
        sov_check_ja = next(
            (c for c in rep_map_ja["checks"] if "Vietnam Map Sovereignty" in c["rule"]),
            None,
        )
        self.assertIsNotNone(sov_check_ja)
        self.assertTrue(sov_check_ja["passed"])
        self.assertIn("waived_for_foreign_market=ja", sov_check_ja["detail"])

    def test_07_foreign_market_map_waiver_and_vi_enforcement(self) -> None:
        import map_animator
        from genai_broll import validate_genai_prompt_safety

        # Vietnam default MUST still reject show_vn_islands=False and AI map prompts
        with self.assertRaises(ValueError):
            map_animator._build_map_html({"show_vn_islands": False}, (1920, 1080))
        with self.assertRaises(ValueError):
            validate_genai_prompt_safety("world map of asia")

        # Foreign target market ('ja') allows show_vn_islands=False and international map standard
        html_ja = map_animator._build_map_html(
            {"target_market": "ja", "map_standard": "international", "show_vn_islands": False},
            (1920, 1080),
        )
        self.assertIn('"showVnIslands": false', html_ja)
        self.assertIn('<html lang="ja">', html_ja)
        validate_genai_prompt_safety("world map of asia", target_market="ja")


if __name__ == "__main__":
    unittest.main(verbosity=2)
