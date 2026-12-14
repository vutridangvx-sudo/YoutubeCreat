#!/usr/bin/env python3
"""Sync & Architecture Verification Tests for Unified Studio Pipeline."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import studio_pipeline as sp  # noqa: E402


class TestStudioPipelineSync(unittest.TestCase):
    def test_01_all_configs_and_skills_synced(self) -> None:
        expected_ids = sorted(p.stem for p in (ROOT_DIR / "config" / "channels").glob("*.json"))
        self.assertGreaterEqual(len(expected_ids), 11)

        rep = sp.validate_all_configs(check_skills=True)
        self.assertEqual(rep["channels_count"], len(expected_ids), rep)
        self.assertTrue(rep["passed"], f"Config/Skill sync errors: {rep['errors']}")
        self.assertEqual(rep["errors"], [])

        by_id = {c["channel_id"]: c for c in rep["channels"]}
        self.assertEqual(sorted(by_id.keys()), expected_ids)
        for cid, row in by_id.items():
            if row["market"] == "ja":
                self.assertEqual(row["burn_subs"], "True/True", cid)
            else:
                self.assertTrue(
                    str(row["burn_subs"]).startswith("False/"),
                    f"{cid} non-JA long stream must keep Clean Frame (burn_subtitles_long=False), got {row['burn_subs']}",
                )

    def test_02_describe_all_channels(self) -> None:
        expected_ids = sorted(p.stem for p in (ROOT_DIR / "config" / "channels").glob("*.json"))
        cids = sp.list_channel_ids()
        self.assertEqual(cids, expected_ids)
        for cid in cids:
            info = sp.describe_channel(cid)
            self.assertEqual(info["channel_id"], cid)
            self.assertIn("youtube-packaging-director", info["shared_core"]["specialist_skills"])
            self.assertIn("script-review-director", info["shared_core"]["specialist_skills"])
            self.assertIn("shot-visual-director", info["shared_core"]["specialist_skills"])
            self.assertIn("broadcast-motion-director", info["shared_core"]["specialist_skills"])
            self.assertEqual(len(info["stage_commands"]), 7)
            self.assertIn(info["channel_specific"]["production_archetype"], sp.PRODUCTION_ARCHETYPE_DEFAULTS)

    def test_03_archived_skills_and_legacy_scripts_isolated(self) -> None:
        archived = (
            "hokai-keizai-jp",
            "kichban-map-keizai-ranking",
            "tieu-de-thumb-map-keizai-ranking",
            "kichban-paradoxa-kinh-te-nghich-ly",
            "tieu-de-thumb-paradoxa-kinh-te-nghich-ly",
        )
        for sk in archived:
            self.assertFalse((ROOT_DIR / ".agents" / "skills" / sk).exists(), f"Still active: {sk}")
            self.assertTrue((ROOT_DIR / ".agents" / "_archived_skills" / sk / "SKILL.md").is_file(), f"Not archived: {sk}")

        legacy_scripts = (
            "fetch_vinaxuki_assets.py",
            "vinaxuki_pipeline.py",
            "vinaxuki_scenes.py",
            "prepare_cinema_short.py",
            "trend_radar.py",
            "qa_verify.py",
            "align_srt.py",
            "config_loader.py",
        )
        for fname in legacy_scripts:
            self.assertFalse((SRC_DIR / fname).exists(), f"Still in src/: {fname}")
            self.assertTrue((SRC_DIR / "legacy" / fname).is_file(), f"Missing in src/legacy/: {fname}")

    def test_04_agents_md_budget_and_pointers_clean(self) -> None:
        agents_path = ROOT_DIR / "AGENTS.md"
        self.assertTrue(agents_path.is_file())
        byte_size = len(agents_path.read_bytes())
        self.assertLessEqual(
            byte_size,
            18_500,
            f"AGENTS.md exceeds 18,500 byte Rule Bloat budget ({byte_size} bytes)",
        )
        rep = sp.validate_all_configs(check_skills=True)
        self.assertTrue(rep["passed"], rep["errors"])


if __name__ == "__main__":
    unittest.main()
