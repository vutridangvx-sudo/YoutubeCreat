from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import compliance_guard  # noqa: E402
import media_ingest  # noqa: E402
import shot_asset_hunter  # noqa: E402
import trend_forecaster  # noqa: E402


class TestDirectHttpVideoHunter(unittest.TestCase):
    def setUp(self) -> None:
        self._old_no_yt = os.environ.pop("SVP_NO_YOUTUBE", None)
        trend_forecaster.reset_youtube_bot_circuit()

    def tearDown(self) -> None:
        trend_forecaster.reset_youtube_bot_circuit()
        if self._old_no_yt is not None:
            os.environ["SVP_NO_YOUTUBE"] = self._old_no_yt
        else:
            os.environ.pop("SVP_NO_YOUTUBE", None)

    def test_youtube_bot_circuit_breaker_trips_and_resets(self) -> None:
        self.assertFalse(trend_forecaster.is_youtube_bot_blocked())

        logger = trend_forecaster._YtdlpCircuitLogger()
        logger.error("ERROR: [youtube] XuSxzCegmcs: Sign in to confirm you’re not a bot.")
        self.assertTrue(trend_forecaster.is_youtube_bot_blocked())
        self.assertEqual(trend_forecaster.fast_youtube_flat_probe("shinkansen train"), [])
        self.assertEqual(
            trend_forecaster.enrich_video_metadata(["https://www.youtube.com/watch?v=XuSxzCegmcs"]),
            [],
        )

        trend_forecaster.reset_youtube_bot_circuit()
        self.assertFalse(trend_forecaster.is_youtube_bot_blocked())

    def test_compact_open_video_queries_handles_noise_and_cjk_sentences(self) -> None:
        qs = shot_asset_hunter._compact_open_video_queries("Japan Shinkansen high speed train aerial 4k")
        self.assertIn("Japan Shinkansen train", qs)
        self.assertIn("Japan Shinkansen", qs)

        # Full CJK narration sentences with punctuation should not be sent raw to archive filename search
        self.assertEqual(
            shot_asset_hunter._compact_open_video_queries("日本 新幹線をつなげば便利になるのに、なぜ作らないのか。"),
            [],
        )

    def test_is_direct_http_media_url(self) -> None:
        self.assertTrue(
            media_ingest.is_direct_http_media_url(
                "https://upload.wikimedia.org/wikipedia/commons/f/f8/Shinkansen_und_Tunnelknall.webm"
            )
        )
        self.assertTrue(
            media_ingest.is_direct_http_media_url(
                "https://archive.org/download/prelinger_rail_1955/rail_1955.mp4"
            )
        )
        self.assertTrue(
            media_ingest.is_direct_http_media_url(
                "https://images-assets.nasa.gov/video/GSFC_EarthAtNight/GSFC_EarthAtNight~large.mp4"
            )
        )
        self.assertFalse(media_ingest.is_direct_http_media_url("https://www.youtube.com/watch?v=XuSxzCegmcs"))
        self.assertFalse(media_ingest.is_direct_http_media_url("D:/local/raw_video.mp4"))

    def test_open_video_providers_and_strict_license_audit(self) -> None:
        wm_payload = {
            "query": {
                "pages": {
                    "101": {
                        "title": "File:Shinkansen und Tunnelknall.webm",
                        "imageinfo": [
                            {
                                "url": "https://upload.wikimedia.org/wikipedia/commons/f/f8/Shinkansen_und_Tunnelknall.webm",
                                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Shinkansen_und_Tunnelknall.webm",
                                "width": 1920,
                                "height": 1080,
                                "size": 25_000_000,
                                "mime": "video/webm",
                                "extmetadata": {
                                    "LicenseShortName": {"value": "CC BY-SA 4.0"},
                                    "Artist": {"value": "RailAuthor"},
                                    "ImageDescription": {"value": "Shinkansen high speed train entering tunnel in Japan"},
                                },
                            }
                        ],
                    }
                }
            }
        }
        mock_resp = MagicMock()
        mock_resp.json.return_value = wm_payload
        mock_resp.raise_for_status.return_value = None

        with patch("shot_asset_hunter.httpx.get", return_value=mock_resp):
            hits = shot_asset_hunter.search_wikimedia_videos("Japan Shinkansen train tunnel")
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["provider"], "wikimedia_video")
        self.assertEqual(hits[0]["width"], 1920)
        self.assertIn("CC BY-SA 4.0", hits[0]["license"])

        nasa_clip = {
            "provider": "nasa_video",
            "asset_type": "video",
            "source_id": "src:nasa_earth_night_01",
            "url": "https://images-assets.nasa.gov/video/GSFC_EarthAtNight/GSFC_EarthAtNight~large.mp4",
            "title": "Earth at Night Over East Asia",
            "channel": "NASA GSFC",
            "duration_sec": 8.0,
            "license": "Public Domain (NASA)",
            "relevance_score": 88.0,
        }

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            plan_p = tmp_path / "script_draft.json"
            plan_p.write_text(
                json.dumps(
                    {
                        "channel_id": "map_keizai_jp",
                        "scenes": [
                            {"scene_id": "s01", "visual_intent": "Shinkansen tunnel", "broll_queries": ["Japan Shinkansen train"]},
                            {"scene_id": "s02", "visual_intent": "East Asia night space", "broll_queries": ["East Asia night space"]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            shot_rep = {
                "shots": [
                    {"scene_id": "s01", "video_candidates": hits},
                    {"scene_id": "s02", "video_candidates": [nasa_clip]},
                ]
            }
            scene_cands_p = tmp_path / "scene_broll_candidates.json"
            merged = shot_asset_hunter.build_scene_candidates_from_shot_report(shot_rep, plan_p, out_path=scene_cands_p)
            self.assertEqual(len(merged["candidates"]), 2)

            approved_p = tmp_path / "approved_sources.json"
            audited = compliance_guard.audit_source_candidates(scene_cands_p, out_json=approved_p, strict_license=True)
            self.assertEqual(audited["approved_count"], 2)


if __name__ == "__main__":
    unittest.main()
