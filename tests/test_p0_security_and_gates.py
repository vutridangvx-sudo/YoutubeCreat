from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import httpx

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import compliance_guard
import ctr_title_refresher
import engagement_copilot
import episode_autorun
import open_video_fallback
import publish_review_queue as prq
import studio_cdp_uploader
import youtube_publisher as yp


class TestP0MapSovereigntyAndEval(unittest.TestCase):
    def test_shot_level_map_override_blocked_on_vi_channel(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = Path(tmp) / "script_plan.json"
            plan = {
                "channel_id": "goc_nhin_vu",
                "target_market": "vi",
                "video_format": "long_16x9",
                "title_options": ["Phân tích chuỗi cung ứng cảng biển Việt Nam"],
                "narration": "Phân tích cảng biển và vận tải khu vực.",
                "clips": [
                    {
                        "duration_sec": 6.0,
                        "kinetic_overlay": {
                            "mode": "map_zoom",
                            "map_standard": "international",
                            "lang": "en",
                        },
                    }
                ],
                "research_sources": ["https://a.example", "https://b.example"],
            }
            plan_p.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            with mock.patch("channel_manager.audit_plan_topic_duplication", return_value={"status": "OK"}):
                rep = compliance_guard.audit_script_plan(plan_p)
            joined = " ".join(rep.get("hard_violations") or [])
            self.assertFalse(rep["passed"])
            self.assertIn("map_standard='international'", joined)

    def test_topic_duplication_guard_fails_closed_on_db_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = Path(tmp) / "script_plan.json"
            plan = {
                "channel_id": "goc_nhin_vu",
                "target_market": "vi",
                "video_format": "long_16x9",
                "title_options": ["Tiêu đề kiểm tra fail closed"],
                "narration": "Nội dung kiểm tra fail closed.",
                "clips": [{"duration_sec": 5.0}],
                "research_sources": ["https://a.example", "https://b.example"],
            }
            plan_p.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
            with mock.patch(
                "channel_manager.audit_plan_topic_duplication",
                side_effect=sqlite3.OperationalError("database is locked"),
            ):
                rep = compliance_guard.audit_script_plan(plan_p)
            joined = " ".join(rep.get("hard_violations") or [])
            self.assertFalse(rep["passed"])
            self.assertIn("Fail-closed", joined)

    def test_open_video_fallback_relative_episode_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "runs" / "goc_nhin_vu" / "ep_rel"
            ep.mkdir(parents=True)
            approved = {
                "approved_candidates": [
                    {
                        "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/sample_port.webm",
                        "compliance_verdict": "APPROVED",
                        "reject_reasons": [],
                        "license": "CC BY 4.0",
                        "title": "Sample port freight ship footage",
                        "for_scenes": ["s1"],
                    }
                ]
            }
            cands = {
                "shots": [
                    {
                        "shot_id": "sh1",
                        "scene_id": "s1",
                        "recommended_asset_type": "video_broll",
                        "queries": ["port freight ship"],
                        "video_candidates": [{"url": approved["approved_candidates"][0]["url"]}],
                    }
                ]
            }
            (ep / "approved_sources.json").write_text(json.dumps(approved), encoding="utf-8")
            (ep / "shot_candidates.json").write_text(json.dumps(cands), encoding="utf-8")

            import os

            old_cwd = os.getcwd()
            os.chdir(tmp)
            try:
                rel_ep = Path("runs/goc_nhin_vu/ep_rel")
                with mock.patch.object(open_video_fallback, "ingest_video", side_effect=RuntimeError("boom")):
                    rep = open_video_fallback.collect(rel_ep, download=True)
            finally:
                os.chdir(old_cwd)
            self.assertEqual(rep["shots"][0]["status"], "missing")
            # No leaked mkdtemp folder inside sources/
            sources_dir = ep / "sources"
            self.assertEqual(list(sources_dir.iterdir()), [])


class TestP0PublishHubSecurityAndReviewDigest(unittest.TestCase):
    def test_hub_xss_escape_cors_and_csrf_guards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_p = Path(tmp) / "publish_hub.db"
            srv = yp.create_publish_hub_server(host="127.0.0.1", port=0, db_path=db_p)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with httpx.Client(timeout=10.0) as client:
                    # XSS payload must be escaped in HTML & JSON-encoded in JS
                    xss = 'x"><script>alert(1)</script>'
                    r_prog = client.get(f"{base}/batch-progress", params={"channel": xss})
                    self.assertEqual(r_prog.status_code, 200)
                    self.assertNotIn("<script>alert(1)</script>", r_prog.text)
                    self.assertNotIn("vutridangvx@gmail.com", r_prog.text)
                    self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", r_prog.text)

                    # Arbitrary chrome-extension origin blocked
                    r_ext = client.post(
                        f"{base}/api/set-active",
                        headers={"Origin": "chrome-extension://maliciousrandomid"},
                        json={"episode_key": "a::b::long"},
                    )
                    self.assertEqual(r_ext.status_code, 403)
                    self.assertNotIn("Access-Control-Allow-Private-Network", r_ext.headers)

                    # Cross-site fetch blocked
                    r_xs = client.post(
                        f"{base}/api/set-active",
                        headers={"Sec-Fetch-Site": "cross-site"},
                        json={"episode_key": "a::b::long"},
                    )
                    self.assertEqual(r_xs.status_code, 403)

                    # Same-origin POST missing CSRF token blocked
                    r_no_tok = client.post(
                        f"{base}/api/set-active",
                        headers={"Origin": base, "Sec-Fetch-Site": "same-origin"},
                        json={"episode_key": "a::b::long"},
                    )
                    self.assertEqual(r_no_tok.status_code, 403)

                    # Fetch dashboard token and verify valid same-origin POST succeeds
                    dash = client.get(f"{base}/")
                    m = re.search(r'<meta name="svp-hub-token" content="([^"]+)"', dash.text)
                    self.assertIsNotNone(m)
                    tok = m.group(1)  # type: ignore[union-attr]
                    r_ok = client.post(
                        f"{base}/api/set-active",
                        headers={"Origin": base, "Sec-Fetch-Site": "same-origin", "X-SVP-Hub-Token": tok},
                        json={"episode_key": "a::b::long"},
                    )
                    self.assertEqual(r_ok.status_code, 200)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_metadata_digest_hashes_thumbnail_bytes_and_blocks_post_approval_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            thumb_p = Path(tmp) / "thumbnail_16x9.jpg"
            thumb_p.write_bytes(b"THUMB_VERSION_1")
            payload = {
                "episode_key": "hokai_keizai_jp::ep1::long",
                "channel_id": "hokai_keizai_jp",
                "mp4_exists": True,
                "mp4_fingerprint": "sz:1:h:a",
                "title_options": ["テスト動画タイトル"],
                "selected_title_index": 0,
                "selected_title": "テスト動画タイトル",
                "description": "説明",
                "youtube_tags": ["経済"],
                "selected_thumb_name": "thumbnail_16x9.jpg",
                "thumbnails": [{"name": "thumbnail_16x9.jpg", "path": str(thumb_p)}],
                "category_id": "27",
                "made_for_kids": False,
                "contains_synthetic_media": False,
            }
            d1 = prq.compute_metadata_digest(payload)
            thumb_p.write_bytes(b"THUMB_VERSION_2")
            d2 = prq.compute_metadata_digest(payload)
            self.assertNotEqual(d1, d2)

            # Post-approval contains_synthetic_media override must be stale
            con = sqlite3.connect(":memory:")
            con.row_factory = sqlite3.Row
            yp.ensure_publish_schema(con)
            prq.ensure_review_schema(con)
            try:
                cfg = {"publish_policy": {"require_human_approval": True}}
                prq.record_review_decision(con, payload, decision="approved", reviewer="tester")
                payload_over = dict(payload, contains_synthetic_media=True)
                with self.assertRaises(prq.ApprovalRequiredError):
                    prq.assert_upload_approved(con, payload_over, cfg)
            finally:
                con.close()


class TestP0AutopilotCdpAndFailClosed(unittest.TestCase):
    def test_ctr_refresher_overlap_035_and_velocity_recovery_no_blind_rotate(self) -> None:
        # Overlap 0.40 is now rejected under strict 0.35 cap
        res = ctr_title_refresher.validate_and_score_candidate_title(
            "abc def ghi jkl mno",
            expected_lang="vi",
            thumb_core_text="abc def pqr",
            existing_other_titles_norm=set(),
        )
        # token overlap check directly via default param
        import inspect

        sig = inspect.signature(ctr_title_refresher.validate_and_score_candidate_title)
        self.assertEqual(sig.parameters["max_thumb_overlap"].default, 0.35)
        self.assertIsNotNone(res)

        now_utc = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)
        active_exp = {
            "id": 1,
            "outcome_status": "active_experiment",
            "rotated_at": (now_utc - dt.timedelta(hours=90)).isoformat(),
            "new_title_index": 1,
            "previous_title_index": 0,
            "previous_title": "Title A",
            "baseline_ctr_pct": None,
            "baseline_impressions": None,
        }
        next_var = {"index": 2, "title": "Title C", "score": 85.0, "overlap": 0.0}
        dec_recovered = ctr_title_refresher.evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu::ep1::long",
            channel_id="goc_nhin_vu",
            video_id="dQw4w9WgXcQ",
            age_hours=120.0,
            live_title="Title B",
            current_title_index=1,
            impressions=None,
            ctr_pct=None,
            avg_view_pct=45.0,
            views=500,
            channel_median_views=1000.0,
            channel_cohort_size=5,
            history=[active_exp],
            next_variant=next_var,
            now_utc=now_utc,
        )
        self.assertEqual(dec_recovered["action"], "mark_improved")

        dec_unknown = ctr_title_refresher.evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu::ep1::long",
            channel_id="goc_nhin_vu",
            video_id="dQw4w9WgXcQ",
            age_hours=120.0,
            live_title="Title B",
            current_title_index=1,
            impressions=None,
            ctr_pct=None,
            avg_view_pct=45.0,
            views=100,
            channel_median_views=None,
            channel_cohort_size=1,
            history=[active_exp],
            next_variant=next_var,
            now_utc=now_utc,
        )
        self.assertEqual(dec_unknown["action"], "cooldown_wait")

    def test_quota_and_qa_and_blind_qa_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            # Corrupt quota file must raise RuntimeError instead of resetting to 0
            q_p = tmp_p / "quota.json"
            q_p.write_text("{corrupt", encoding="utf-8")
            with mock.patch.object(engagement_copilot, "AUTOPILOT_QUOTA_PATH", q_p):
                with self.assertRaises(RuntimeError):
                    engagement_copilot._load_quota_state("2026-12-22")

            # Corrupt qa_report.json must block auto_publish_episode
            plan_p = tmp_p / "script_plan.json"
            plan_p.write_text(json.dumps({"channel_id": "goc_nhin_vu", "video_format": "long_16x9"}), encoding="utf-8")
            (tmp_p / "qa_report.json").write_text("{broken", encoding="utf-8")
            with self.assertRaises(RuntimeError) as ctx:
                yp.auto_publish_episode(plan_p)
            self.assertIn("fail-closed", str(ctx.exception))

            # Blind QA exception must fail closed even if verdict file exists
            verdict = tmp_p / "verify_sheets" / "blind_qa_verdict.json"
            verdict.parent.mkdir()
            verdict.write_text(json.dumps({"verdict": "FAIL"}), encoding="utf-8")
            with mock.patch("visual_matcher.validate_blind_qa_verdict", side_effect=RuntimeError("boom")):
                ok, errs = episode_autorun._blind_qa_ok(plan_p)
            self.assertFalse(ok)
            self.assertTrue(any("fail-closed" in e for e in errs))

    def test_cdp_login_gate_fails_closed_on_eval_error(self) -> None:
        class _BrokenPage:
            def evaluate(self, _js: str) -> str:
                raise RuntimeError("navigation detached")

        gate = studio_cdp_uploader._detect_login_or_challenge_gate("https://studio.youtube.com/channel/UC123", _BrokenPage())
        self.assertTrue(gate["gated"])
        self.assertIn("dom_eval_error", gate["reason"])

    def test_apply_review_decision_blocks_param_and_metadata_errors(self) -> None:
        import argparse

        with tempfile.TemporaryDirectory() as tmp:
            plan_p = Path(tmp) / "script_plan.json"
            plan_p.write_text("{}", encoding="utf-8")
            fake_payload = {
                "channel_id": "hokai_keizai_jp",
                "stream_type": "long",
                "safety_guard": {"block_reasons": []},
                "param_verification": {"errors": ["bad language"]},
                "metadata_audit": {"hard_errors": []},
                "title_options": ["t"],
                "thumbnails": [],
            }
            args = argparse.Namespace(
                plan=str(plan_p),
                title_index=None,
                thumb_name="",
                publish_at="",
                auto_slot=False,
                reviewer="tester",
                note="",
            )
            with mock.patch.object(yp, "get_publish_db", return_value=sqlite3.connect(":memory:")), mock.patch.object(
                yp, "find_episode_payload", return_value=fake_payload
            ):
                with self.assertRaises(ValueError) as ctx:
                    yp._apply_review_decision(args, "approved")
            self.assertIn("bad language", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
