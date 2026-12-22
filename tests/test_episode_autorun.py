"""Unit tests cho state machine sản xuất tự động (`src/episode_autorun.py`)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import episode_autorun as ea  # noqa: E402

CFG = {
    "compliance_policy": {"require_script_review_before_render": True},
    "pipeline_profile": {"status": "active", "channel_skill": "kenh-test", "companion_kit": {"companion_short_policy": "optional"}},
}


class EpisodeAutorunTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.runs = root / "runs"
        self.data = root / "data"
        self.cfgs = root / "config" / "channels"
        for d in (self.runs, self.data, self.cfgs):
            d.mkdir(parents=True)
        (self.cfgs / "test_ch.json").write_text(json.dumps(CFG), encoding="utf-8")
        self.patches = [
            mock.patch.object(ea, "ROOT_DIR", root),
            mock.patch.object(ea, "RUNS_DIR", self.runs),
            mock.patch.object(ea, "DATA_DIR", self.data),
            mock.patch.object(ea, "CHANNELS_DIR", self.cfgs),
            mock.patch.object(ea, "STATE_PATH", self.data / "autorun_state.json"),
            mock.patch.object(ea, "PAUSE_FLAG", self.data / "AUTORUN_PAUSED"),
            mock.patch.object(ea, "PRODUCTION_QUEUE_PATH", self.data / "q.json"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _ep(self, slug: str) -> Path:
        d = self.runs / "test_ch" / slug
        d.mkdir(parents=True)
        return d

    def _stage(self, ep: Path) -> str:
        return ea.detect_stream_stage("test_ch", ep, ep, "long", {}, CFG)["stage"]

    def test_stage_progression_from_disk_artifacts(self) -> None:
        ep = self._ep("ep01_demo")
        self.assertEqual(self._stage(ep), "write_script")
        (ep / "script_draft.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self._stage(ep), "script_review")
        (ep / "script_review_report.md").write_text(
            "# Independent Script Review Report — ep01_demo\n\n- Channel: test_ch\n"
            "- Reviewer: Independent Subagent (`research`)\n- Overall Score: 90/100\n"
            "- Counts: Critical: 0 | High: 0 | Medium: 1\n\n## Axes\nHook, facts, structure, voice, compliance reviewed.\n"
            "- Status: PASSED\n",
            encoding="utf-8",
        )
        self.assertEqual(self._stage(ep), "hunt")
        (ep / "shot_sheet.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self._stage(ep), "compose_plan")
        (ep / "script_plan.json").write_text(json.dumps({"scenes": [{"shots": [{}]}]}), encoding="utf-8")
        self.assertEqual(self._stage(ep), "gate_plan")

    def test_rendered_episode_flows_to_companion_then_publish_sync(self) -> None:
        ep = self._ep("ep02_done")
        (ep / "script_plan.json").write_text("{}", encoding="utf-8")
        with open(ep / "final_long_16x9.mp4", "wb") as fh:
            fh.truncate(6 * 1024 * 1024)
        self.assertEqual(self._stage(ep), "fix_qa")  # thiếu qa_report.json
        (ep / "qa_report.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
        self.assertEqual(self._stage(ep), "companion")
        (ep / "social_posts.md").write_text("x", encoding="utf-8")
        self.assertEqual(self._stage(ep), "publish_sync")
        row = ea.detect_stream_stage("test_ch", ep, ep, "long", {"ep02_done_long": {"publish_status": "ready", "youtube_url": ""}}, CFG)
        self.assertEqual(row["stage"], "await_upload")

    def test_repeated_failure_moves_item_to_needs_human(self) -> None:
        self._ep("ep03_stuck")
        key = "test_ch/ep03_stuck/long"
        ea.record_attempt(key, "write_script", "fail", "lỗi 1")
        plan = ea.build_plan(limit=0)
        self.assertIn(key, [a["key"] for a in plan["actions"]])
        ea.record_attempt(key, "write_script", "fail", "lỗi 2")
        plan = ea.build_plan(limit=0)
        self.assertNotIn(key, [a["key"] for a in plan["actions"]])
        self.assertIn(key, [b["key"] for b in plan["blocked"]])

    def test_new_episode_when_no_wip_and_pause_flag(self) -> None:
        plan = ea.build_plan(limit=0)
        self.assertEqual([a["stage"] for a in plan["actions"]], ["new_episode"])
        (self.data / "AUTORUN_PAUSED").write_text("", encoding="utf-8")
        self.assertTrue(ea.build_plan()["paused"])

    def test_channel_opt_out(self) -> None:
        cfg = json.loads(json.dumps(CFG))
        cfg["pipeline_profile"]["autorun"] = False
        (self.cfgs / "test_ch.json").write_text(json.dumps(cfg), encoding="utf-8")
        self.assertEqual(ea.build_plan(limit=0)["actions"], [])


if __name__ == "__main__":
    unittest.main()
