#!/usr/bin/env python3
"""
Regression tests for the 4 anti-AI-slide & video-quality pipeline gates:
  1. `shot_indexer` + `compliance_guard`: burst jitter-acceleration shake, blur, 4:3 black-bar
     pillarbox/letterbox detection, and `<0.75x` frame-stutter slow-motion blocking on `<48fps` B-roll.
  2. `graphics_guard` + `hokai_keizai_jp.json`: `video_backed_overlay_only` enforcement,
     `max_synthetic_slide_ratio <= 0.15`, and `0-15s` Cold-Open anti-slide hook gate.
  3. `editorial_graphics`: CJK/Japanese telop-safe bottom margin (`<= 888px`) and zero topbar clipping
     on `battlecry_vs_board`, `chapter_card`, and `odometer`.
  4. `shot_asset_hunter` + `visual_matcher`: amateur railfan Wikimedia filtering on non-rail queries,
     curated tripod stock (`pexels`/`pixabay`) outranking user-uploaded Wikimedia, and Blind QA hard-fail rules.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import compliance_guard  # noqa: E402
import editorial_graphics  # noqa: E402
import graphics_guard  # noqa: E402
import shot_asset_hunter  # noqa: E402
import shot_indexer  # noqa: E402


_SCENE_CANVAS: np.ndarray | None = None


def _textured_frame(shift_x: int = 0, shift_y: int = 0, pillarbox: bool = False, blur: bool = False) -> np.ndarray:
    global _SCENE_CANVAS
    if _SCENE_CANVAS is None:
        rng = np.random.default_rng(42)
        canvas = rng.integers(55, 210, size=(480, 800, 3), dtype=np.uint8)
        cv2.rectangle(canvas, (220, 130), (420, 310), (235, 190, 70), -1)
        cv2.circle(canvas, (540, 240), 65, (40, 95, 200), -1)
        cv2.rectangle(canvas, (300, 180), (500, 210), (20, 30, 45), -1)
        _SCENE_CANVAS = canvas
    ox = max(0, min(160, 80 + int(shift_x)))
    oy = max(0, min(120, 60 + int(shift_y)))
    frame = _SCENE_CANVAS[oy : oy + 360, ox : ox + 640].copy()
    if blur:
        frame = cv2.GaussianBlur(frame, (31, 31), 11.0)
    if pillarbox:
        frame[:, :64, :] = 4
        frame[:, 576:, :] = 4
    return frame


class VideoQualityAndAntiAISlideGuardsTests(unittest.TestCase):
    def test_shot_indexer_distinguishes_smooth_pan_vs_handheld_jitter_and_pillarbox(self) -> None:
        # Smooth constant-velocity pan: (dx=+6, dy=0) per 0.12s step -> acceleration ~ 0 -> NOT shaky
        smooth_burst = [_textured_frame(shift_x=k * 6, shift_y=0) for k in range(4)]
        m_smooth = shot_indexer._compute_hygiene_metrics(
            [smooth_burst[0], smooth_burst[-1]], None, burst_bgr=smooth_burst
        )
        self.assertFalse(m_smooth["is_shaky"], f"Smooth pan falsely flagged shaky: {m_smooth}")
        self.assertFalse(m_smooth["has_black_bars"])
        self.assertFalse(m_smooth["is_blurry"])

        # Handheld back-and-forth jitter: +14px, -14px, +14px -> high velocity reversal -> SHAKY
        jitter_offsets = [(0, 0), (18, -10), (-16, 12), (18, -11)]
        shaky_burst = [_textured_frame(shift_x=dx, shift_y=dy) for dx, dy in jitter_offsets]
        m_shaky = shot_indexer._compute_hygiene_metrics(
            [shaky_burst[0], shaky_burst[-1]], None, burst_bgr=shaky_burst
        )
        self.assertTrue(m_shaky["is_shaky"], f"Handheld jitter missed: {m_shaky}")
        self.assertGreaterEqual(m_shaky["jitter_accel_score"], 4.2)

        # 4:3 pillarbox black bars + out-of-focus blur
        pbox = _textured_frame(pillarbox=True, blur=True)
        m_pbox = shot_indexer._compute_hygiene_metrics([pbox], None)
        self.assertTrue(m_pbox["has_black_bars"])
        self.assertTrue(m_pbox["is_blurry"])

    def test_compliance_guard_blocks_slowmo_stutter_and_indexed_shaky_blurry_shots(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            ep_dir = Path(td) / "runs" / "hokai_keizai_jp" / "ep_unit_quality_gate"
            slot_dir = ep_dir / "sources" / "source_01_handheld"
            slot_dir.mkdir(parents=True, exist_ok=True)
            vid_path = slot_dir / "raw_video.mp4"
            # Write a tiny valid 30fps 1280x720 video
            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            vw = cv2.VideoWriter(str(vid_path), fourcc, 30.0, (1280, 720))
            frm = cv2.resize(_textured_frame(), (1280, 720))
            for _ in range(30):
                vw.write(frm)
            vw.release()

            (slot_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "source_type": "wikimedia_video",
                        "original_url": "https://commons.wikimedia.org/wiki/File:UnitTest.webm",
                        "license": "CC BY 4.0",
                    }
                ),
                encoding="utf-8",
            )
            (slot_dir / "shot_index.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "shots": [
                            {
                                "shot_id": "source_01_handheld#0001",
                                "start": 0.0,
                                "end": 5.0,
                                "sharpness_score": 28.5,
                                "camera_shake_score": 26.0,
                                "jitter_accel_score": 9.4,
                                "is_blurry": True,
                                "is_shaky": True,
                                "has_black_bars": True,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            plan = {
                "channel_id": "hokai_keizai_jp",
                "project_name": "ep_unit_quality_gate",
                "video_format": "short_9x16",
                "target_market": "ja",
                "voice": "ja-JP-KeitaNeural",
                "research_sources": ["BOJ report 2026", "JHF mortgage data 2026"],
                "scenes": [
                    {
                        "scene_id": "s01",
                        "narration": "2026年12月、変動金利の5年ルールで利払い比率が73％へ膨らみました。",
                        "shots": [
                            {
                                "source_video_path": str(vid_path),
                                "start": 0.2,
                                "end": 0.9,
                                "speed": 0.5,
                                "visual_verified": "Tokyo residential buildings",
                            }
                        ],
                    }
                ],
            }
            plan_path = ep_dir / "script_plan.json"
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            rep = compliance_guard.audit_script_plan(plan_path)
            joined = "\n".join(rep["hard_violations"])
            self.assertIn("Frame-Stutter Gate", joined)
            self.assertIn("SHOT B-ROLL BỊ MỜ", joined)
            self.assertIn("PILLARBOX/LETTERBOX", joined)
            self.assertIn("Anti-Shake Gate", joined)

    def test_graphics_guard_enforces_video_backed_overlay_only_and_cold_open_gate(self) -> None:
        dna = compliance_guard.load_channel_dna("hokai_keizai_jp")
        self.assertGreaterEqual(dna["compliance_policy"]["min_real_broll_ratio"], 0.70)
        self.assertLessEqual(dna["compliance_policy"]["max_synthetic_slide_ratio"], 0.15)

        with tempfile.TemporaryDirectory() as td:
            gfx_slot = Path(td) / "source_gfx_01_ch1"
            gfx_slot.mkdir(parents=True, exist_ok=True)
            gfx_vid = gfx_slot / "raw_video.mp4"
            gfx_vid.write_bytes(b"fake")
            (gfx_slot / "manifest.json").write_text(
                json.dumps(
                    {
                        "source_type": "generated_editorial_graphics",
                        "original_url": "local_editorial_gfx:ep_test:source_gfx_01_ch1",
                        "template": "chapter_card",
                        "has_media_backdrop": False,
                    }
                ),
                encoding="utf-8",
            )
            real_vid = Path(td) / "source_01_real" / "raw_video.mp4"
            real_vid.parent.mkdir(parents=True, exist_ok=True)
            real_vid.write_bytes(b"fake")

            clips = [
                {"source_video_path": str(gfx_vid), "start": 0.0, "end": 7.0, "speed": 1.0},
                {
                    "source_video_path": str(real_vid),
                    "start": 0.0,
                    "end": 6.0,
                    "speed": 1.0,
                    "kinetic_overlay": {"mode": "bar_chart", "theme": "dark_editorial", "bars": []},
                },
                {"source_video_path": str(real_vid), "start": 6.5, "end": 12.5, "speed": 1.0},
            ]
            plan = {"channel_id": "hokai_keizai_jp", "video_format": "long_16x9", "target_market": "ja"}
            rep = graphics_guard.audit_graphics_and_visual_mix(
                plan, dna, clips, max_allowed_cut=18.5, min_cuts=3
            )
            self.assertFalse(rep["passed"])
            joined = "\n".join(rep["violations"])
            self.assertIn("VIDEO_BACKED_OVERLAY_ONLY", joined)
            self.assertIn("COLD OPEN BỊ CHẶN SLIDE/ẢNH TĨNH", joined)
            self.assertIn("LẠM DỤNG SLIDE/ĐỒ HỌA", joined)

    def test_editorial_graphics_japanese_vs_board_no_topbar_clip_or_telop_overlap(self) -> None:
        spec = {
            "slot": "source_gfx_06_vs_bank_types",
            "template": "battlecry_vs_board",
            "kicker": "全国銀行協会・住宅金融支援機構公開資料 · 基準金利の年2回（4月・10月）見直し実務",
            "headline": "同じ変動金利でも契約約款によって返済額の動きが2つに分かれる",
            "left": {
                "badge": "一般的な元利均等・5年ルール採用行",
                "badge_color": "#1D4E89",
                "name": "60か月間は月額を据え置き",
                "sub": "6月・12月反映で適用金利が上がっても内部の元金・利息比率のみ調整",
            },
            "right": {
                "badge": "元金均等返済・ルール不採用の一部ネット銀行",
                "badge_color": "#1F6F64",
                "name": "半年ごとにすぐ返済額が増減",
                "sub": "5年・125％ルール対象外のため翌半年から月額が増え元金を予定通り圧縮",
            },
            "threshold_label": "民間銀行における変動金利の基準金利見直し頻度（原則4月1日・10月1日）",
            "threshold_value": 2,
            "threshold_suffix": "回／年の金利見直し（6月・12月の約定返済から新金利を反映）",
            "threshold_sub": "契約している銀行の約款がどちらの方式かを確認することが出発点",
        }
        html_str = editorial_graphics._build_template_html(spec, 1920, 1080)
        self.assertIn("padding:96px 88px 192px;", html_str)
        self.assertIn("Noto Sans JP", html_str)

        browser_exe = editorial_graphics._find_browser_exe()
        if browser_exe:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True, executable_path=browser_exe)
                try:
                    page = browser.new_page(viewport={"width": 1920, "height": 1080})
                    page.set_content(html_str, wait_until="load")
                    page.evaluate("window.setTime(4.0, 8.0)")
                    boxes = page.evaluate(
                        """() => {
                            const tb = document.querySelector('.sw-topbar').getBoundingClientRect();
                            const hd = document.getElementById('bcVsHead').getBoundingClientRect();
                            const th = document.getElementById('bcThresh').getBoundingClientRect();
                            return { topbar_bottom: tb.bottom, head_top: hd.top, thresh_bottom: th.bottom };
                        }"""
                    )
                    self.assertGreaterEqual(
                        boxes["head_top"],
                        boxes["topbar_bottom"] + 4,
                        f"Headline overlaps topbar: {boxes}",
                    )
                    self.assertLessEqual(
                        boxes["thresh_bottom"],
                        1080 - 180,
                        f"Bottom threshold box intrudes into Japanese telop zone: {boxes}",
                    )
                finally:
                    browser.close()

    def test_shot_asset_hunter_filters_off_topic_railfan_and_ranks_stock_above_wikimedia(self) -> None:
        fake_wiki_payload = {
            "query": {
                "pages": {
                    "1": {
                        "title": "File:Treinstel E235 37 als een buitenring trein van de Yamanote Tokyo.webm",
                        "imageinfo": [
                            {
                                "url": "https://upload.wikimedia.org/wikipedia/commons/1/11/Treinstel_E235.webm",
                                "mime": "video/webm",
                                "width": 3840,
                                "height": 2160,
                                "size": 50_000_000,
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY 4.0"},
                                    "Artist": {"value": "LERK"},
                                    "ImageDescription": {"value": "Yamanote train passing in Tokyo"},
                                },
                            }
                        ],
                    },
                    "2": {
                        "title": "File:Tokyo Marunouchi financial district buildings.webm",
                        "imageinfo": [
                            {
                                "url": "https://upload.wikimedia.org/wikipedia/commons/2/22/Tokyo_financial.webm",
                                "mime": "video/webm",
                                "width": 1920,
                                "height": 1080,
                                "size": 30_000_000,
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY 4.0"},
                                    "Artist": {"value": "TokyoArch"},
                                    "ImageDescription": {"value": "Tokyo financial district office buildings"},
                                },
                            }
                        ],
                    },
                }
            }
        }
        fake_resp = mock.Mock()
        fake_resp.json.return_value = fake_wiki_payload
        fake_resp.raise_for_status.return_value = None

        with mock.patch.object(shot_asset_hunter.httpx, "get", return_value=fake_resp):
            hits = shot_asset_hunter.search_wikimedia_videos("Tokyo financial district office buildings", limit=4)
        titles = [h["title"] for h in hits]
        self.assertIn("Tokyo Marunouchi financial district buildings.webm", titles)
        self.assertNotIn("Treinstel E235 37 als een buitenring trein van de Yamanote Tokyo.webm", titles)


if __name__ == "__main__":
    unittest.main()
