from __future__ import annotations

import datetime as dt
import io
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

import comment_hub
import engagement_copilot
import studio_cdp_uploader
import youtube_publisher


def _make_minimal_episode_fixture(root_dir: Path, channel_id: str = "rozsadny_portfel_pl", slug: str = "ep_test_01") -> Path:
    ep_dir = root_dir / channel_id / slug / "long"
    ep_dir.mkdir(parents=True, exist_ok=True)
    mp4_path = ep_dir / "final_video.mp4"
    mp4_path.write_bytes(b"FAKE_MP4_HEADER_" + b"0" * 1_050_000)
    thumb_path = ep_dir / "thumbnail_16x9.jpg"
    thumb_path.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 128 + b"\xff\xd9")
    srt_path = ep_dir / "subtitles.srt"
    srt_path.write_text("1\n00:00:00,000 --> 00:00:02,000\nTest line.\n", encoding="utf-8")

    plan_path = ep_dir / "script_plan.json"
    plan_data = {
        "channel_id": channel_id,
        "video_format": "long_16x9",
        "title_options": [
            "Dlaczego rachunki za prąd rosną w Polsce w 2026 roku",
            "Koszty ogrzewania w Polsce: 3 ukryte pułapki taryfowe",
            "Ile naprawdę płacisz za prąd i czynsz w tym roku",
        ],
        "video_description": (
            "Analiza kosztów energii elektrycznej i ogrzewania w Polsce w 2026 roku.\n\n"
            "00:00 Wprowadzenie\n01:20 Taryfy i opłaty stałe\n03:10 Jak obniżyć rachunki\n\n"
            "#finanse #polska #oszczędzanie"
        ),
        "youtube_tags": ["rachunki za prąd", "koszty życia polska", "oszczędzanie pieniędzy"],
        "selected_thumb_name": "thumbnail_16x9.jpg",
        "made_for_kids": False,
        "scenes": [{"duration_sec": 12.0, "narration": "Test naracji po polsku."}],
    }
    plan_path.write_text(json.dumps(plan_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (ep_dir / "qa_report.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
    return plan_path


class TestSmartAutopilotCdp(unittest.TestCase):
    def test_prepare_context_custom_db_and_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "publish_hub.db"
            plan_p = _make_minimal_episode_fixture(tmp_p / "runs", channel_id="hokai_keizai_jp", slug="ep_ctx_01")
            # Override with valid Japanese title/description so language guard passes cleanly
            plan_obj = {
                "channel_id": "hokai_keizai_jp",
                "video_format": "long_16x9",
                "title_options": ["なぜ日本の大手チェーンが黒字倒産に陥ったのか"],
                "video_description": "日本の企業構造と資金繰りを解説。\n\n00:00 導入\n01:00 構造問題\n03:00 まとめ",
                "youtube_tags": ["経済解説", "黒字倒産", "日本企業"],
                "selected_thumb_name": "thumbnail_16x9.jpg",
                "made_for_kids": False,
            }
            plan_p.write_text(json.dumps(plan_obj, ensure_ascii=False, indent=2), encoding="utf-8")

            fake_payload = youtube_publisher.build_publish_payload(plan_p)
            fake_payload["folder_channel_mismatch"] = False
            fake_payload["param_verification"] = {"errors": [], "warnings": []}
            fake_payload["metadata_audit"] = {"hard_errors": [], "warnings": []}
            fake_payload["safety_guard"] = {
                "can_publish_fresh": True,
                "already_uploaded": False,
                "duplicate_mp4_of": [],
                "duplicate_title_of": [],
                "channel_mismatch_reasons": [],
                "block_reasons": [],
            }

            with mock.patch.object(youtube_publisher, "scan_all_episodes", return_value=[fake_payload]):
                ctx = youtube_publisher.prepare_validated_upload_context(
                    plan_p,
                    privacy_mode="scheduled",
                    publish_at_raw="2026-12-15T17:30",
                    db_path=db_p,
                )
                self.assertEqual(ctx["channel_id"], "hokai_keizai_jp")
                self.assertTrue(ctx["mp4_file"].is_file())

                # Duplicate MP4 guard triggers DuplicateUploadError
                fake_payload["safety_guard"]["duplicate_mp4_of"] = ["hokai_keizai_jp::other::long (published)"]
                with self.assertRaises(youtube_publisher.DuplicateUploadError):
                    youtube_publisher.prepare_validated_upload_context(
                        plan_p,
                        privacy_mode="scheduled",
                        publish_at_raw="2026-12-15T17:30",
                        db_path=db_p,
                    )

                # Wrong channel guard triggers WrongChannelError
                fake_payload["safety_guard"]["duplicate_mp4_of"] = []
                fake_payload["safety_guard"]["channel_mismatch_reasons"] = ["Lệch thư mục kênh"]
                with self.assertRaises(youtube_publisher.WrongChannelError):
                    youtube_publisher.prepare_validated_upload_context(
                        plan_p,
                        privacy_mode="scheduled",
                        publish_at_raw="2026-12-15T17:30",
                        db_path=db_p,
                    )

                # execute_youtube_upload accepts db_path cleanly
                fake_payload["safety_guard"]["channel_mismatch_reasons"] = []
                with mock.patch.object(
                    youtube_publisher,
                    "get_valid_upload_token",
                    side_effect=FileNotFoundError("no_token"),
                ):
                    with self.assertRaises(FileNotFoundError):
                        youtube_publisher.execute_youtube_upload(plan_p, db_path=db_p)

    def test_auto_publish_cdp_fallback_and_quota_failover(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "pub.db"
            run_dir = tmp_p / "ep_pl"
            run_dir.mkdir()
            plan_p = run_dir / "script_plan.json"
            plan_p.write_text(
                json.dumps({"channel_id": "rozsadny_portfel_pl", "video_format": "long_16x9", "title_options": ["Test PL"]}),
                encoding="utf-8",
            )
            (run_dir / "qa_report.json").write_text(json.dumps({"passed": True}), encoding="utf-8")
            now = dt.datetime(2026, 12, 11, 10, 0)

            # 1) fallback_cdp=False preserves legacy `oauth_required`
            with (
                mock.patch.object(youtube_publisher, "get_oauth_channel_status", return_value={"authorized": False}),
                mock.patch.object(youtube_publisher, "export_publish_bundle", return_value=run_dir / "publish_bundle.json"),
            ):
                res_legacy = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", fallback_cdp=False, dry_run=False, db_path=db_p, now=now
                )
                self.assertEqual(res_legacy["status"], "oauth_required")

            # 2) fallback_cdp=True + missing OAuth -> calls studio_cdp_uploader.execute_cdp_studio_upload
            with (
                mock.patch.object(youtube_publisher, "get_oauth_channel_status", return_value={"authorized": False}),
                mock.patch.object(
                    studio_cdp_uploader,
                    "execute_cdp_studio_upload",
                    return_value={
                        "ok": True,
                        "status": "uploaded",
                        "upload_method": "playwright_cdp",
                        "youtube_url": "https://youtu.be/AbCdEf12345",
                        "studio_url": "https://studio.youtube.com/video/AbCdEf12345/edit",
                        "publish_status": "scheduled",
                        "yt_channel_title": "Rozsądny Portfel",
                    },
                ) as m_cdp,
            ):
                res_cdp = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", fallback_cdp=True, dry_run=False, db_path=db_p, now=now
                )
                self.assertEqual(res_cdp["status"], "uploaded")
                self.assertEqual(res_cdp["upload_method"], "playwright_cdp")
                self.assertEqual(res_cdp["youtube_url"], "https://youtu.be/AbCdEf12345")
                self.assertTrue(m_cdp.called)

            # 3) browser_login_required handled cleanly without crash
            with (
                mock.patch.object(youtube_publisher, "get_oauth_channel_status", return_value={"authorized": False}),
                mock.patch.object(
                    studio_cdp_uploader,
                    "execute_cdp_studio_upload",
                    return_value={
                        "ok": False,
                        "status": "browser_login_required",
                        "login_cmd": "login-profile --channel rozsadny_portfel_pl",
                        "message": "Need login once",
                    },
                ),
            ):
                res_login = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", fallback_cdp=True, dry_run=False, db_path=db_p, now=now
                )
                self.assertFalse(res_login["ok"])
                self.assertEqual(res_login["status"], "browser_login_required")
                self.assertIn("login-profile", res_login["login_cmd"])

            # 4) OAuth quotaExceeded -> automatic failover to CDP!
            with (
                mock.patch.object(
                    youtube_publisher,
                    "get_oauth_channel_status",
                    return_value={"authorized": True, "yt_channel_id": "UC1234567890123456789012", "yt_channel_title": "PL"},
                ),
                mock.patch.object(
                    youtube_publisher,
                    "execute_youtube_upload",
                    side_effect=RuntimeError("HTTP 403 quotaExceeded"),
                ),
                mock.patch.object(
                    studio_cdp_uploader,
                    "execute_cdp_studio_upload",
                    return_value={
                        "ok": True,
                        "status": "uploaded",
                        "upload_method": "playwright_cdp",
                        "youtube_url": "https://youtu.be/QuotaFallback",
                        "studio_url": "https://studio.youtube.com/video/QuotaFallback/edit",
                        "publish_status": "scheduled",
                        "yt_channel_title": "PL",
                    },
                ),
            ):
                res_q = youtube_publisher.auto_publish_episode(
                    plan_p, privacy_mode="scheduled", fallback_cdp=True, dry_run=False, db_path=db_p, now=now
                )
                self.assertEqual(res_q["status"], "uploaded")
                self.assertEqual(res_q["upload_method"], "playwright_cdp")
                self.assertEqual(res_q["fallback_reason"], "api_quota_exceeded")

    def test_cdp_login_gate_detection_and_channel_lock(self) -> None:
        self.assertTrue(studio_cdp_uploader._detect_login_or_challenge_gate("https://accounts.google.com/v3/signin")["gated"])
        self.assertTrue(studio_cdp_uploader._detect_login_or_challenge_gate("https://accounts.google.com/ServiceLogin?continue=...")["gated"])
        self.assertTrue(studio_cdp_uploader._detect_login_or_challenge_gate("https://accounts.google.com/challenge/pwd")["gated"])
        self.assertFalse(studio_cdp_uploader._detect_login_or_challenge_gate("https://studio.youtube.com/channel/UC1234567890123456789012")["gated"])

        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "pub.db"
            con = youtube_publisher.get_publish_db(db_p)
            try:
                youtube_publisher.upsert_channel_binding(
                    con,
                    "rozsadny_portfel_pl",
                    {"bound_yt_channel_id": "UC1yrRjq1HX4R7UXyrEIt8EA", "bound_yt_title": "Rozsądny Portfel"},
                )
                # Wrong UC must raise WrongChannelError
                with self.assertRaises(youtube_publisher.WrongChannelError):
                    studio_cdp_uploader.verify_and_bind_live_studio_channel(
                        con,
                        "rozsadny_portfel_pl",
                        {"studio_uc_id": "UC_WRONG_CHANNEL_9999999999", "studio_channel_title": "Other"},
                    )
                # Unbound channel auto-locks valid UC...
                bound = studio_cdp_uploader.verify_and_bind_live_studio_channel(
                    con,
                    "kosmos_nauka_pl",
                    {"studio_uc_id": "UCKOSMOSNEWCHANNEL123456", "studio_channel_title": "Cisza Kosmosu"},
                )
                self.assertEqual(bound["yt_channel_id"], "UCKOSMOSNEWCHANNEL123456")
                rec = youtube_publisher.get_channel_binding(con, "kosmos_nauka_pl")
                self.assertEqual(rec["bound_yt_channel_id"], "UCKOSMOSNEWCHANNEL123456")
            finally:
                con.close()

    def test_session_start_hook_zero_touch_autopilot_banner(self) -> None:
        fake_snap = {
            "ready_videos": 4,
            "scheduled_videos": 11,
            "published_videos": 12,
            "needs_reply_comments": 2,
            "channel_runway": ["`rozsadny_portfel_pl` (hẹn chờ: 0, sẵn MP4: 4)"],
            "has_digest_md": True,
        }
        buf = io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO("{}")),
            mock.patch.object(sys, "stdout", buf),
            mock.patch.object(engagement_copilot, "quick_counts_for_hook", return_value=fake_snap),
            mock.patch.object(engagement_copilot, "_load_reminder_state", return_value={}),
            mock.patch.object(engagement_copilot, "_save_reminder_state"),
        ):
            rc = engagement_copilot.run_hook_session_start(cooldown_hours=4.0, force=True)
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("[STUDIO_ZERO_TOUCH_AUTOPILOT]", out)
        self.assertNotIn("PHÂN VAI CỐ ĐỊNH", out)
        self.assertNotIn("Ctrl+V", out)

    def test_session_start_hook_skips_unrelated_workspace(self) -> None:
        other_payload = json.dumps({"workspacePaths": [r"d:\IAgent"], "cwd": r"d:\IAgent"})
        buf_skip = io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO(other_payload)),
            mock.patch.object(sys, "stdout", buf_skip),
            mock.patch.object(engagement_copilot, "quick_counts_for_hook") as m_counts,
            mock.patch.object(engagement_copilot, "_save_reminder_state") as m_save,
        ):
            rc = engagement_copilot.run_hook_session_start(cooldown_hours=4.0, force=True)
        self.assertEqual(rc, 0)
        self.assertEqual(buf_skip.getvalue().strip(), "{}")
        m_counts.assert_not_called()
        m_save.assert_not_called()

        pipeline_payload = json.dumps(
            {
                "workspacePaths": [str(engagement_copilot.ROOT_DIR)],
                "cwd": str(engagement_copilot.ROOT_DIR),
            }
        )
        fake_snap = {
            "ready_videos": 2,
            "scheduled_videos": 5,
            "published_videos": 8,
            "needs_reply_comments": 0,
            "channel_runway": ["`otonano_tomoshibi_jp` (hẹn chờ: 1, sẵn MP4: 2)"],
            "has_digest_md": True,
        }
        buf_ok = io.StringIO()
        with (
            mock.patch.object(sys, "stdin", io.StringIO(pipeline_payload)),
            mock.patch.object(sys, "stdout", buf_ok),
            mock.patch.object(engagement_copilot, "quick_counts_for_hook", return_value=fake_snap),
            mock.patch.object(engagement_copilot, "_load_reminder_state", return_value={}),
            mock.patch.object(engagement_copilot, "_save_reminder_state"),
        ):
            rc2 = engagement_copilot.run_hook_session_start(cooldown_hours=4.0, force=True)
        self.assertEqual(rc2, 0)
        self.assertIn("[STUDIO_ZERO_TOUCH_AUTOPILOT]", buf_ok.getvalue())

    def test_full_autopilot_non_oauth_ytdlp_promote_and_cdp_upload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_p = tmp_p / "pub.db"
            plan_p = _make_minimal_episode_fixture(tmp_p / "runs", channel_id="rozsadny_portfel_pl", slug="ep_auto_01")

            con = youtube_publisher.get_publish_db(db_p)
            try:
                comment_hub.ensure_comment_schema(con)
                youtube_publisher.upsert_publication_record(
                    con,
                    episode_key="rozsadny_portfel_pl::ep_old::long",
                    channel_id="rozsadny_portfel_pl",
                    episode_slug="ep_old",
                    stream_type="long",
                    updates={
                        "publish_status": "published",
                        "youtube_video_id": "OLDVID12345",
                        "youtube_url": "https://youtu.be/OLDVID12345",
                    },
                )
                con.execute(
                    """
                    INSERT INTO viewer_comments (
                        comment_id, channel_id, episode_key, youtube_video_id, author,
                        text_original, text_vi_translated, likes, reply_count,
                        intent_category, sentiment, priority_score, reply_status,
                        promoted_idea_id, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "cm_req_1",
                        "rozsadny_portfel_pl",
                        "rozsadny_portfel_pl::ep_old::long",
                        "OLDVID12345",
                        "JanKowalski",
                        "Zróbcie odcinek o opłatach za wodę i ścieki w 2027!",
                        "Hãy làm tập về phí nước và nước thải năm 2027!",
                        6,
                        0,
                        "topic_request",
                        "positive",
                        8.5,
                        "needs_reply",
                        0,
                        "2026-12-11T10:00:00",
                    ),
                )
                con.commit()
            finally:
                con.close()

            fake_ep = youtube_publisher.build_publish_payload(plan_p)
            fake_ep["folder_channel_mismatch"] = False
            fake_ep["param_verification"] = {"errors": [], "warnings": []}
            fake_ep["metadata_audit"] = {"hard_errors": [], "warnings": []}
            fake_ep["safety_guard"] = {
                "can_publish_fresh": True,
                "already_uploaded": False,
                "duplicate_mp4_of": [],
                "duplicate_title_of": [],
                "channel_mismatch_reasons": [],
                "block_reasons": [],
            }
            fake_overview = [
                {
                    "channel_id": "rozsadny_portfel_pl",
                    "channel_name": "Rozsądny Portfel",
                    "target_market": "pl",
                    "binding": {"operational_status": "active", "bound_yt_channel_id": "UC1yrRjq1HX4R7UXyrEIt8EA"},
                    "oauth": {"authorized": False},
                    "oauth_mismatch": False,
                }
            ]

            with (
                mock.patch.object(youtube_publisher, "build_channels_overview", return_value=fake_overview),
                mock.patch.object(youtube_publisher, "scan_all_episodes", return_value=[fake_ep]),
                mock.patch.object(youtube_publisher, "get_oauth_channel_status", return_value={"authorized": False}),
                mock.patch.object(
                    studio_cdp_uploader,
                    "get_channel_browser_auth_status",
                    return_value={"ready_for_cdp_autopilot": True, "cdp_live": False, "has_profile_session": True},
                ),
                mock.patch.object(
                    studio_cdp_uploader,
                    "execute_cdp_studio_upload",
                    return_value={
                        "ok": True,
                        "status": "uploaded",
                        "upload_method": "playwright_cdp",
                        "youtube_url": "https://youtu.be/NewCdpVideo1",
                    },
                ) as m_cdp_up,
                mock.patch.object(
                    comment_hub,
                    "sync_video_comments_ytdlp",
                    return_value={"ok": True, "fetched": 1, "saved": 0, "video_id": "OLDVID12345"},
                ) as m_ytdlp_sync,
                mock.patch.object(
                    comment_hub,
                    "promote_comment_to_channel_idea",
                    return_value={"ok": True, "channel_id": "rozsadny_portfel_pl", "idea_id": 99},
                ) as m_promote,
                mock.patch.object(
                    studio_cdp_uploader,
                    "reply_studio_comments_cdp",
                    return_value={"ok": True, "replied_count": 1, "replied": [{"comment_id": "cm_req_1", "method": "playwright_cdp"}]},
                ) as m_cdp_rep,
            ):
                res = engagement_copilot.run_full_api_autopilot(
                    channel_filter="rozsadny_portfel_pl",
                    enable_cdp_fallback=True,
                    db_path=db_p,
                )

            self.assertTrue(res["ok"])
            self.assertTrue(res["autopilot_active"])
            self.assertEqual(res["cdp_ready_channels"], ["rozsadny_portfel_pl"])
            self.assertEqual(len(res["uploaded_scheduled_videos"]), 1)
            self.assertEqual(res["uploaded_scheduled_videos"][0]["upload_method"], "playwright_cdp")
            self.assertEqual(len(res["promoted_comment_ideas"]), 1)
            self.assertEqual(len(res["auto_replied_comments"]), 1)
            self.assertTrue(m_cdp_up.called)
            self.assertTrue(m_ytdlp_sync.called)
            self.assertTrue(m_promote.called)
            self.assertTrue(m_cdp_rep.called)


if __name__ == "__main__":
    unittest.main()
