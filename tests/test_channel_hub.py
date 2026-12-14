from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import channel_hub  # noqa: E402


class TestChannelHub(unittest.TestCase):
    def test_export_filters_intermediates_and_prunes_stale(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            cfg_dir = tmp_root / "config" / "channels"
            runs_dir = tmp_root / "runs"
            hub_dir = tmp_root / "channels"
            cfg_dir.mkdir(parents=True)

            (cfg_dir / "demo_ch.json").write_text(
                json.dumps(
                    {
                        "channel_name": "Demo Channel",
                        "pipeline_profile": {"status": "active", "market": "vi"},
                    }
                ),
                encoding="utf-8",
            )

            ep_long = runs_dir / "demo_ch" / "ep01_demo" / "long"
            ep_short = runs_dir / "demo_ch" / "ep01_demo" / "short"
            ep_long.mkdir(parents=True)
            ep_short.mkdir(parents=True)

            # Deliverables (should export)
            (ep_long / "final_long_16x9.mp4").write_bytes(b"0" * 1_200_000)
            (ep_long / "thumbnail_16x9.jpg").write_bytes(b"jpg")
            (ep_long / "post_package.md").write_text("# Post", encoding="utf-8")
            (ep_long / "subtitles.srt").write_text("1\n", encoding="utf-8")
            (ep_short / "final_short.mp4").write_bytes(b"0" * 1_100_000)

            # Intermediates (should NOT export)
            (ep_long / "clean_visual_16x9.mp4").write_bytes(b"0" * 1_200_000)
            (ep_long / "thumb_bg_16x9.jpg").write_bytes(b"bg")
            (ep_long / "thumbnail_16x9_feed_preview.jpg").write_bytes(b"prev")
            (ep_long / "voiceover.srt").write_text("raw\n", encoding="utf-8")

            # Stale file already in hub (should be pruned)
            stale_file = hub_dir / "demo_ch" / "ep01_demo" / "old_stale.mp4"
            stale_file.parent.mkdir(parents=True)
            stale_file.write_bytes(b"stale")

            with (
                mock.patch.object(channel_hub, "ROOT_DIR", tmp_root),
                mock.patch.object(channel_hub, "CONFIG_CHANNELS_DIR", cfg_dir),
                mock.patch.object(channel_hub, "RUNS_DIR", runs_dir),
                mock.patch.object(channel_hub, "CHANNELS_HUB_DIR", hub_dir),
            ):
                res = channel_hub.export_channel_deliverables("demo_ch")

            self.assertEqual(res["status"], "active")
            self.assertEqual(res["episodes_count"], 1)
            self.assertEqual(res["exported_files"], 5)

            ep_out = hub_dir / "demo_ch" / "ep01_demo"
            self.assertTrue((ep_out / "final_long_16x9.mp4").is_file())
            self.assertTrue((ep_out / "thumbnail_16x9.jpg").is_file())
            self.assertTrue((ep_out / "short" / "final_short.mp4").is_file())
            self.assertFalse((ep_out / "clean_visual_16x9.mp4").exists())
            self.assertFalse((ep_out / "thumb_bg_16x9.jpg").exists())
            self.assertFalse((ep_out / "voiceover.srt").exists())
            self.assertFalse(stale_file.exists())

    def test_clean_cache_only_when_final_mp4_present(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            runs_dir = tmp_root / "runs"

            done_dir = runs_dir / "demo_ch" / "ep_done"
            (done_dir / "_cache").mkdir(parents=True)
            (done_dir / "_cache" / "seg.mp4").write_bytes(b"x" * 1024)
            (done_dir / "final.mp4").write_bytes(b"m" * (6 * 1024 * 1024))

            wip_dir = runs_dir / "demo_ch" / "ep_wip"
            (wip_dir / "_cache").mkdir(parents=True)
            (wip_dir / "_cache" / "seg.mp4").write_bytes(b"x" * 1024)

            with (
                mock.patch.object(channel_hub, "ROOT_DIR", tmp_root),
                mock.patch.object(channel_hub, "RUNS_DIR", runs_dir),
            ):
                res = channel_hub.clean_completed_caches("demo_ch", dry_run=False)

            self.assertEqual(res["cleaned_count"], 1)
            self.assertEqual(res["skipped_count"], 1)
            self.assertFalse((done_dir / "_cache").exists())
            self.assertTrue((wip_dir / "_cache").exists())


if __name__ == "__main__":
    unittest.main()
