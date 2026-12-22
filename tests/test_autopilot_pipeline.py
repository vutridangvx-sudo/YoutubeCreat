from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import commentary_studio
import youtube_publisher


class TestAutopilotPipeline(unittest.TestCase):
    def test_golden_schedule_respects_buffer_and_avoids_conflicts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "publish_hub.db"
            now = dt.datetime(2026, 12, 8, 14, 0)  # VN time

            # 1) No conflicts: min_buffer_hours=36 -> earliest = 2026-12-10 02:00
            # hokai_keizai_jp (ja long) golden hour = 17:30 -> 2026-12-10T17:30
            slot1 = youtube_publisher.compute_next_golden_schedule_slot(
                "hokai_keizai_jp",
                stream_type="long",
                min_buffer_hours=36,
                min_gap_hours=24,
                now=now,
                db_path=db_p,
            )
            self.assertEqual(slot1, "2026-12-10T17:30")

            # 2) Insert an existing scheduled episode on 2026-12-10T17:30 (Thu).
            # hokai_keizai_jp long schedule is [tue, thu, sat, sun] -> skips Fri 12-11 to Sat 2026-12-12T17:30.
            con = youtube_publisher.get_publish_db(db_p)
            try:
                con.execute(
                    """
                    INSERT INTO episode_publications (
                        episode_key, channel_id, episode_slug, stream_type,
                        publish_status, scheduled_publish_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "hokai_keizai_jp::ep1::long",
                        "hokai_keizai_jp",
                        "ep1",
                        "long",
                        "scheduled",
                        "2026-12-10T17:30",
                        now.isoformat(),
                    ),
                )
                con.commit()
            finally:
                con.close()

            slot2 = youtube_publisher.compute_next_golden_schedule_slot(
                "hokai_keizai_jp",
                stream_type="long",
                min_buffer_hours=36,
                min_gap_hours=24,
                now=now,
                db_path=db_p,
            )
            self.assertEqual(slot2, "2026-12-12T17:30")

            # 3) kosmos_nauka_pl (pl sleep long) -> 03:30 VN
            slot_sleep = youtube_publisher.compute_next_golden_schedule_slot(
                "kosmos_nauka_pl",
                stream_type="long",
                min_buffer_hours=36,
                min_gap_hours=24,
                now=now,
                db_path=db_p,
            )
            self.assertEqual(slot_sleep, "2026-12-10T03:30")

            # 4) kosmos_wissen_de (de sleep long) -> 03:30 VN
            slot_de_sleep = youtube_publisher.compute_next_golden_schedule_slot(
                "kosmos_wissen_de",
                stream_type="long",
                min_buffer_hours=36,
                min_gap_hours=24,
                now=now,
                db_path=db_p,
            )
            self.assertEqual(slot_de_sleep, "2026-12-10T03:30")

    def test_auto_publish_blocks_failed_qa_report(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "ep_bad"
            run_dir.mkdir()
            plan_p = run_dir / "script_plan.json"
            plan_p.write_text(json.dumps({"channel_id": "hokai_keizai_jp", "video_format": "long_16x9"}), encoding="utf-8")
            (run_dir / "qa_report.json").write_text(
                json.dumps({"passed": False, "black_frames_count": 3, "freeze_gt_limit_count": 1}),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as ctx:
                youtube_publisher.auto_publish_episode(plan_p, dry_run=True, db_path=Path(tmp) / "pub.db")
            self.assertIn("qa_report.json báo FAILED", str(ctx.exception))

    def test_auto_publish_oauth_fallback_and_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "ep_ok"
            run_dir.mkdir()
            plan_p = run_dir / "script_plan.json"
            plan_p.write_text(
                json.dumps(
                    {
                        "channel_id": "hokai_keizai_jp",
                        "video_format": "long_16x9",
                        "title_options": ["Test Title"],
                    }
                ),
                encoding="utf-8",
            )
            (run_dir / "qa_report.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
            db_p = Path(tmp) / "pub.db"
            now = dt.datetime(2026, 12, 8, 14, 0)

            # Default privacy_mode is now `private` (safe against accidental public release)
            with mock.patch.object(
                youtube_publisher,
                "get_oauth_channel_status",
                return_value={"authorized": True, "yt_channel_id": "UC_TEST", "yt_channel_title": "Test JP"},
            ):
                res_default_priv = youtube_publisher.auto_publish_episode(plan_p, dry_run=True, db_path=db_p, now=now)
                self.assertEqual(res_default_priv["status"], "dry_run_ready")
                self.assertEqual(res_default_priv["privacy_mode"], "private")
                self.assertEqual(res_default_priv["scheduled_publish_at"], "")

            # Missing OAuth + explicit scheduled -> clean fallback without crash
            fake_bundle = run_dir / "publish_bundle.json"
            with (
                mock.patch.object(youtube_publisher, "get_oauth_channel_status", return_value={"authorized": False}),
                mock.patch.object(youtube_publisher, "export_publish_bundle", return_value=fake_bundle),
            ):
                res_no_auth = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", dry_run=False, db_path=db_p, now=now
                )
                self.assertEqual(res_no_auth["status"], "oauth_required")
                self.assertEqual(res_no_auth["scheduled_publish_at"], "2026-12-10T17:30")
                self.assertIn("oauth-login --channel hokai_keizai_jp", res_no_auth["oauth_login_cmd"])

            # Authorized + explicit scheduled + dry_run -> dry_run_ready
            with mock.patch.object(
                youtube_publisher,
                "get_oauth_channel_status",
                return_value={"authorized": True, "yt_channel_id": "UC_TEST", "yt_channel_title": "Test JP"},
            ):
                res_dry = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", dry_run=True, db_path=db_p, now=now
                )
                self.assertEqual(res_dry["status"], "dry_run_ready")
                self.assertEqual(res_dry["scheduled_publish_at"], "2026-12-10T17:30")
                self.assertEqual(res_dry["yt_channel_id"], "UC_TEST")

    def test_autopilot_approve_brief_requires_gates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "ep_vu"
            run_dir.mkdir()
            brief_p = run_dir / "vu_brief.json"
            brief_p.write_text(json.dumps({"topic": "Test", "user_approved": False}), encoding="utf-8")

            # Blocked when audit-draft fails
            with mock.patch.object(commentary_studio, "audit_stage1_draft", return_value={"passed": False, "issues": ["missing"]}):
                with self.assertRaises(RuntimeError):
                    commentary_studio.cmd_approve_brief(run_dir, autopilot=True, channel_id="goc_nhin_vu")

            # Unlocks when both audit-draft and script_review_report pass
            import compliance_guard

            with (
                mock.patch.object(commentary_studio, "audit_stage1_draft", return_value={"passed": True}),
                mock.patch.object(
                    compliance_guard,
                    "validate_script_review_report",
                    return_value={"passed": True, "path": str(run_dir / "script_review_report.md")},
                ),
            ):
                res = commentary_studio.cmd_approve_brief(run_dir, autopilot=True, channel_id="goc_nhin_vu")
                self.assertTrue(res["user_approved"])
                self.assertEqual(res["approved_by"], "autopilot_ai_gate")
                self.assertEqual(res["workflow_stage"], "stage_2_approved")


if __name__ == "__main__":
    unittest.main()
