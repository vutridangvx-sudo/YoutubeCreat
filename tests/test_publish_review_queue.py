from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import publish_review_queue as prq
import youtube_publisher

REQUIRED_CFG = {"channel_id": "hokai_keizai_jp", "target_market": "ja", "publish_policy": {"require_human_approval": True}}


def _fake_payload(**over) -> dict:
    p = {
        "episode_key": "hokai_keizai_jp::ep_a::long",
        "channel_id": "hokai_keizai_jp",
        "episode_slug": "ep_a",
        "stream_type": "long",
        "plan_path": "x/script_plan.json",
        "stream_dir": "x",
        "mp4_exists": True,
        "mp4_fingerprint": "sz:10:h:abc",
        "title_options": ["タイトルA", "タイトルB"],
        "selected_title_index": 0,
        "selected_title": "タイトルA",
        "description": "説明文",
        "youtube_tags": ["経済", "企業"],
        "selected_thumb_name": "thumbnail_16x9.jpg",
        "category_id": "27",
        "made_for_kids": False,
        "contains_synthetic_media": False,
        "publication": {"publish_status": "ready", "scheduled_publish_at": ""},
        "safety_guard": {"already_uploaded": False, "block_reasons": [], "can_publish_fresh": True},
        "param_verification": {"errors": [], "warnings": []},
        "metadata_audit": {"hard_errors": [], "warnings": []},
    }
    p.update(over)
    return p


def _mem_db() -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    youtube_publisher.ensure_publish_schema(con)
    prq.ensure_review_schema(con)
    return con


class TestReviewState(unittest.TestCase):
    def test_policy_precedence(self) -> None:
        self.assertFalse(prq.channel_requires_approval({}, global_default=False))
        self.assertTrue(prq.channel_requires_approval({}, global_default=True))
        self.assertTrue(prq.channel_requires_approval(REQUIRED_CFG, global_default=False))
        explicit_off = {"publish_policy": {"require_human_approval": False}}
        self.assertFalse(prq.channel_requires_approval(explicit_off, global_default=True))

    def test_state_transitions(self) -> None:
        con = _mem_db()
        payload = _fake_payload()

        st = prq.get_review_state(con, payload, REQUIRED_CFG)
        self.assertEqual(st["state"], "pending")
        self.assertFalse(st["upload_allowed"])

        prq.record_review_decision(con, payload, decision="approved", reviewer="dang")
        st = prq.get_review_state(con, payload, REQUIRED_CFG)
        self.assertEqual(st["state"], "approved")
        self.assertTrue(st["upload_allowed"])

        # Re-rendered MP4 -> stale
        st = prq.get_review_state(con, _fake_payload(mp4_fingerprint="sz:11:h:zzz"), REQUIRED_CFG)
        self.assertEqual(st["state"], "stale")
        self.assertFalse(st["upload_allowed"])

        # Edited description -> stale
        st = prq.get_review_state(con, _fake_payload(description="別の説明"), REQUIRED_CFG)
        self.assertEqual(st["state"], "stale")

        # Uploading with a different title than approved -> stale
        st = prq.get_review_state(con, payload, REQUIRED_CFG, title_index=1)
        self.assertEqual(st["state"], "stale")

        # Not required -> allowed even without approval, but an explicit rejection still blocks
        other = _fake_payload(episode_key="hokai_keizai_jp::ep_b::long")
        self.assertTrue(prq.get_review_state(con, other, {})["upload_allowed"])
        with self.assertRaises(ValueError):
            prq.record_review_decision(con, other, decision="rejected")  # note required
        prq.record_review_decision(con, other, decision="rejected", note="thumbnail mờ")
        st = prq.get_review_state(con, other, {})
        self.assertEqual(st["state"], "rejected")
        self.assertFalse(st["upload_allowed"])

    def test_global_setting_and_no_mp4(self) -> None:
        con = _mem_db()
        self.assertFalse(prq.get_global_approval_setting(con))
        prq.set_global_approval_setting(con, True)
        self.assertTrue(prq.get_global_approval_setting(con))
        self.assertEqual(prq.get_review_state(con, _fake_payload(), {})["state"], "pending")
        with self.assertRaises(FileNotFoundError):
            prq.record_review_decision(con, _fake_payload(mp4_exists=False), decision="approved")

    def test_review_queue_and_sheet(self) -> None:
        con = _mem_db()
        uploaded = _fake_payload(episode_key="k::up::long", safety_guard={"already_uploaded": True, "block_reasons": []})
        no_mp4 = _fake_payload(episode_key="k::nomp4::long", mp4_exists=False)
        queue = prq.build_review_queue(con, [_fake_payload(), uploaded, no_mp4], {"hokai_keizai_jp": REQUIRED_CFG})
        self.assertEqual([q["episode_key"] for q in queue], ["hokai_keizai_jp::ep_a::long"])
        self.assertEqual(queue[0]["review"]["state"], "pending")

        sheet = prq.render_review_sheet(_fake_payload(), queue[0]["review"], suggested_slot="2026-12-20T17:30")
        self.assertIn("タイトルA", sheet)
        self.assertIn("← đang chọn", sheet)
        self.assertIn("2026-12-20T17:30", sheet)
        self.assertIn("pending", sheet)


class TestChannelSchedule(unittest.TestCase):
    def test_parse_schedule(self) -> None:
        cfg = {"publish_policy": {"schedule": {"utc_offset": "+09:00", "long": {"times": ["19:30"], "weekdays": ["tue", "Friday"]}}}}
        sch = prq.get_stream_schedule(cfg, "long")
        self.assertEqual(sch["times"], [(19, 30)])
        self.assertEqual(sch["weekdays"], {1, 4})
        self.assertEqual(sch["offset"], dt.timedelta(hours=9))
        self.assertIsNone(prq.get_stream_schedule(cfg, "short"))
        with self.assertRaises(ValueError):
            prq.get_stream_schedule({"publish_policy": {"schedule": {"long": {"times": ["25:00"]}}}}, "long")
        with self.assertRaises(ValueError):
            prq.parse_utc_offset("nine")

    def test_compute_slot_uses_channel_schedule(self) -> None:
        cfg = {
            "hokai_keizai_jp": {
                "target_market": "ja",
                "publish_policy": {"schedule": {"utc_offset": "+09:00", "long": {"times": ["19:30"], "weekdays": ["tue", "fri"]}}},
            },
            "mapa_ekonomii_pl": {
                "target_market": "pl",
                "publish_policy": {"schedule": {"utc_offset": "+01:00", "long": {"times": ["18:00"], "weekdays": ["mon"]}}},
            },
        }
        now = dt.datetime(2026, 12, 8, 14, 0)  # Tuesday, VN time
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(youtube_publisher, "load_all_channel_configs", return_value=cfg):
            db_p = Path(tmp) / "hub.db"
            kw = dict(stream_type="long", min_buffer_hours=2, min_gap_hours=24, now=now, db_path=db_p)
            # Tue 19:30 JST == Tue 17:30 VN
            self.assertEqual(youtube_publisher.compute_next_golden_schedule_slot("hokai_keizai_jp", **kw), "2026-12-08T17:30")

            con = youtube_publisher.get_publish_db(db_p)
            con.execute(
                "INSERT INTO episode_publications (episode_key, channel_id, episode_slug, stream_type, publish_status, scheduled_publish_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                ("hokai_keizai_jp::e1::long", "hokai_keizai_jp", "e1", "long", "scheduled", "2026-12-08T17:30", now.isoformat()),
            )
            con.commit()
            con.close()
            # Tuesday taken -> Friday 11 Dec
            self.assertEqual(youtube_publisher.compute_next_golden_schedule_slot("hokai_keizai_jp", **kw), "2026-12-11T17:30")

            # Mon 18:00 CET == Tue 00:00 VN (day boundary); next Monday after Tue 8 Dec is 14 Dec
            self.assertEqual(youtube_publisher.compute_next_golden_schedule_slot("mapa_ekonomii_pl", **kw), "2026-12-15T00:00")


class TestPublisherIntegration(unittest.TestCase):
    def test_prepare_context_blocks_until_approved(self) -> None:
        sys.path.insert(0, str(ROOT / "tests"))
        from test_smart_autopilot_cdp import _make_minimal_episode_fixture

        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "publish_hub.db"
            plan_p = _make_minimal_episode_fixture(tmp_p / "runs", channel_id="hokai_keizai_jp", slug="ep_rv_01")
            plan_p.write_text(
                json.dumps(
                    {
                        "channel_id": "hokai_keizai_jp",
                        "video_format": "long_16x9",
                        "title_options": ["なぜ日本の大手チェーンが黒字倒産に陥ったのか"],
                        "video_description": "日本の企業構造と資金繰りを解説。\n\n00:00 導入\n01:00 構造問題\n03:00 まとめ",
                        "youtube_tags": ["経済解説", "黒字倒産"],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            payload = youtube_publisher.build_publish_payload(plan_p, channel_cfg=REQUIRED_CFG)
            payload["folder_channel_mismatch"] = False
            payload["param_verification"] = {"errors": [], "warnings": []}
            payload["metadata_audit"] = {"hard_errors": [], "warnings": []}
            payload["safety_guard"] = {
                "can_publish_fresh": True,
                "already_uploaded": False,
                "duplicate_mp4_of": [],
                "duplicate_title_of": [],
                "channel_mismatch_reasons": [],
                "block_reasons": [],
            }
            kw = dict(privacy_mode="scheduled", publish_at_raw="2026-12-20T17:30", db_path=db_p)
            with mock.patch.object(youtube_publisher, "scan_all_episodes", return_value=[payload]), mock.patch.object(
                youtube_publisher, "load_all_channel_configs", return_value={"hokai_keizai_jp": REQUIRED_CFG}
            ):
                with self.assertRaises(prq.ApprovalRequiredError):
                    youtube_publisher.prepare_validated_upload_context(plan_p, **kw)

                # auto-publish (even dry-run) reports awaiting_approval instead of uploading
                res = youtube_publisher.auto_publish_episode(plan_p, privacy_mode="scheduled", dry_run=True, db_path=db_p)
                self.assertEqual(res["status"], "awaiting_approval")

                # batch-upload skips it and never calls the uploader
                with mock.patch.object(youtube_publisher, "execute_youtube_upload") as up:
                    summary = youtube_publisher.run_batch_scheduled_uploads_sync("hokai_keizai_jp", db_path=db_p)
                    up.assert_not_called()
                self.assertEqual(len(summary["awaiting_review"]), 1)

                con = youtube_publisher.get_publish_db(db_p)
                prq.record_review_decision(con, payload, decision="approved", reviewer="test")
                con.close()
                ctx = youtube_publisher.prepare_validated_upload_context(plan_p, **kw)
                self.assertEqual(ctx["channel_id"], "hokai_keizai_jp")

                # Editing the description after approval invalidates it
                payload["description"] = payload["description"] + " 追記"
                with self.assertRaises(prq.ApprovalRequiredError):
                    youtube_publisher.prepare_validated_upload_context(plan_p, **kw)

    def test_cli_has_review_commands(self) -> None:
        parser = youtube_publisher.build_parser()
        args = parser.parse_args(["approve", "--plan", "p.json", "--auto-slot", "--title-index", "1"])
        self.assertTrue(args.auto_slot)
        self.assertEqual(args.title_index, 1)
        self.assertEqual(parser.parse_args(["review-policy", "--set-global", "on"]).set_global, "on")
        self.assertTrue(parser.parse_args(["review-queue", "--write-sheets"]).write_sheets)
        self.assertIsNone(parser.parse_args(["upload", "--plan", "p.json"]).title_index)

    def test_batch_schedule_multi_daily_shorts_and_trend_priority(self) -> None:
        import engagement_copilot

        def _ep(slug: str, is_long: bool, score: float, fast: bool) -> dict:
            return {
                "episode_key": f"map_keizai_jp::{slug}::{'long' if is_long else 'short'}",
                "episode_slug": slug,
                "stream_type": "long" if is_long else "short",
                "is_long_16x9": is_long,
                "selected_title": slug,
                "mp4_path": f"{slug}.mp4",
                "selected_thumb_path": f"{slug}.jpg",
                "srt_path": f"{slug}.srt",
                "plan_path": "",
                "publication": {
                    "checklist": {
                        "priority_fast_track": fast,
                        "priority_score": score,
                        "fast_track_reason": f"score={score}",
                    }
                    if fast
                    else {}
                },
            }

        now = dt.datetime(2026, 12, 22, 21, 30)
        longs = [
            _ep("ep02_tunnel", True, 80.0, False),
            _ep("ep05_elec", True, 99.0, True),
            _ep("ep04_suez", True, 94.0, True),
        ]
        shorts = [
            _ep("ep02_tunnel", False, 80.0, False),
            _ep("ep05_elec", False, 99.0, True),
            _ep("ep05_elec__short_b", False, 98.5, True),
            _ep("ep04_suez", False, 94.0, True),
            _ep("ep04_suez__short_b", False, 93.5, True),
        ]
        slots = engagement_copilot.compute_batch_schedule_queue(
            channel_id="map_keizai_jp",
            market="ja",
            ready_longs=longs,
            ready_shorts=shorts,
            existing_scheduled_eps=[],
            now_dt=now,
            max_items=10,
        )
        by_key = {s["episode_key"]: s["scheduled_vn_str"] for s in slots}
        # Hot trend #1 (ep05) Long takes Dec 23 17:30 VN (19:30 JST), and its 2 shorts wait >=12h onto Dec 24 10:30 & 19:30 VN
        self.assertEqual(by_key["map_keizai_jp::ep05_elec::long"], "2026-12-23 17:30")
        self.assertEqual(by_key["map_keizai_jp::ep05_elec::short"], "2026-12-24 10:30")
        self.assertEqual(by_key["map_keizai_jp::ep05_elec__short_b::short"], "2026-12-24 19:30")
        # Hot trend #2 (ep04) Long takes Dec 24 17:30 VN, and its 2 shorts take Dec 25 10:30 & 19:30 VN
        self.assertEqual(by_key["map_keizai_jp::ep04_suez::long"], "2026-12-24 17:30")
        self.assertEqual(by_key["map_keizai_jp::ep04_suez::short"], "2026-12-25 10:30")
        self.assertEqual(by_key["map_keizai_jp::ep04_suez__short_b::short"], "2026-12-25 19:30")
        # Evergreen (ep02) follows on Dec 25 17:30 VN + Dec 26 10:30 VN
        self.assertEqual(by_key["map_keizai_jp::ep02_tunnel::long"], "2026-12-25 17:30")
        self.assertEqual(by_key["map_keizai_jp::ep02_tunnel::short"], "2026-12-26 10:30")


if __name__ == "__main__":
    unittest.main()
