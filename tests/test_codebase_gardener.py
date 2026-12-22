#!/usr/bin/env python3
"""Unit tests for Samwise Codebase & Video Pipeline Gardener and Guard upgrades."""

from __future__ import annotations

import json
import sqlite3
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
import codebase_gardener as cg  # noqa: E402
import compliance_guard as comp  # noqa: E402


class TestCodebaseGardener(unittest.TestCase):
    def test_01_live_agents_md_budget_and_zero_broken_pointers(self) -> None:
        rep = cg.scan_agent_docs(ROOT_DIR)
        self.assertGreater(rep["agents_md_bytes"], 0)
        self.assertLessEqual(rep["agents_md_bytes"], cg.AGENTS_MD_TARGET_BYTES, rep)
        self.assertEqual(rep["broken_pointers"], [], rep)
        self.assertEqual(rep["missing_blueprint_channels"], [], rep)

    def test_02_three_strike_ledger_anti_rule_bloat(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger_p = Path(tmp) / "gardener_ledger.json"

            # 1 strike warning -> WATCHING
            r1 = cg.update_three_strike_ledger(
                [
                    {
                        "pattern_id": "code.silent_except_handler",
                        "category": "code",
                        "severity": "warning",
                        "target": "src/a.py:10",
                        "summary": "silent pass",
                        "suggested_fix": "log",
                        "recommended_layer": "1_python_guard_or_test",
                    }
                ],
                ledger_p,
                full_scan=True,
            )
            self.assertEqual(r1["watching_count"], 1)
            self.assertEqual(r1["promoted_count"], 0)

            # 2 strikes warning + 1 bug -> 1 WATCHING, 1 PROMOTE_TO_CODE_GUARD
            r2 = cg.update_three_strike_ledger(
                [
                    {
                        "pattern_id": "code.silent_except_handler",
                        "category": "code",
                        "severity": "warning",
                        "target": "src/a.py:10",
                        "summary": "silent pass",
                        "suggested_fix": "log",
                        "recommended_layer": "1_python_guard_or_test",
                    },
                    {
                        "pattern_id": "code.silent_except_handler",
                        "category": "code",
                        "severity": "warning",
                        "target": "src/b.py:20",
                        "summary": "silent pass",
                        "suggested_fix": "log",
                        "recommended_layer": "1_python_guard_or_test",
                    },
                    {
                        "pattern_id": "code.syntax_error",
                        "category": "code",
                        "severity": "bug",
                        "target": "src/broken.py",
                        "summary": "syntax error",
                        "suggested_fix": "fix",
                        "recommended_layer": "1_python_guard_or_test",
                    },
                ],
                ledger_p,
                full_scan=True,
            )
            self.assertEqual(r2["watching_count"], 1)
            self.assertEqual(r2["promoted_count"], 1)
            self.assertEqual(r2["promoted"][0]["pattern_id"], "code.syntax_error")

            # 3 strikes warning -> promoted! Bug gone -> RESOLVED!
            r3 = cg.update_three_strike_ledger(
                [
                    {
                        "pattern_id": "code.silent_except_handler",
                        "category": "code",
                        "severity": "warning",
                        "target": f"src/{fn}.py:{ln}",
                        "summary": "silent pass",
                        "suggested_fix": "log",
                        "recommended_layer": "1_python_guard_or_test",
                    }
                    for fn, ln in (("a", 10), ("b", 20), ("c", 30))
                ],
                ledger_p,
                full_scan=True,
            )
            self.assertEqual(r3["watching_count"], 0)
            self.assertEqual(r3["promoted_count"], 1)
            self.assertEqual(r3["resolved_count"], 1)
            self.assertEqual(r3["promoted"][0]["pattern_id"], "code.silent_except_handler")

    def test_03_scan_codebase_detects_slop_and_bugs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            (root / "tests").mkdir()

            (root / "src" / "sloppy.py").write_text(
                'def f():\n'
                '    path = "runs/goc_nhin_vu/20261201_sample_ep/sources/a.mp4"\n'
                '    try:\n'
                '        return path\n'
                '    except Exception:\n'
                '        pass\n',
                encoding="utf-8",
            )
            (root / "src" / "broken.py").write_text("def bad(:\n    pass\n", encoding="utf-8")

            rep = cg.scan_codebase(root)
            pids = [f["pattern_id"] for f in rep["findings"]]
            self.assertIn("code.silent_except_handler", pids)
            self.assertIn("code.hardcoded_episode_path", pids)
            self.assertIn("code.syntax_error", pids)

    def test_04_scan_and_safe_clean_preserves_unpublished_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cid = "demo_ch"
            (root / "config" / "channels").mkdir(parents=True)
            (root / "config" / "channels" / f"{cid}.json").write_text(
                json.dumps(
                    {
                        "channel_id": cid,
                        "channel_name": "Demo Channel",
                        "target_market": "vi",
                        "language": "vi",
                        "compliance_policy": {"production_archetype": "documentary_broll", "require_script_review_before_render": True},
                        "pipeline_profile": {"status": "active"},
                    }
                ),
                encoding="utf-8",
            )
            (root / "data").mkdir()
            db_p = root / "data" / f"{cid}.db"
            conn = sqlite3.connect(str(db_p))
            conn.execute(
                "CREATE TABLE productions (run_slug TEXT PRIMARY KEY, publish_status TEXT, youtube_url TEXT)"
            )
            conn.execute("INSERT INTO productions VALUES ('ep_pub', 'published', 'https://youtu.be/abc123')")
            conn.execute("INSERT INTO productions VALUES ('ep_wait', 'draft_ready', '')")
            conn.commit()
            conn.close()

            for slug in ("ep_pub", "ep_wait"):
                ep_dir = root / "runs" / cid / slug
                (ep_dir / "_cache").mkdir(parents=True)
                (ep_dir / "_cache" / "seg0.mp4").write_bytes(b"0" * 1024)
                (ep_dir / "final.mp4").write_bytes(b"1" * (6 * 1024 * 1024))
                (ep_dir / "qa_report.json").write_text('{"passed": true}', encoding="utf-8")
                (ep_dir / "post_package.md").write_text("# Meta", encoding="utf-8")
                (ep_dir / "thumbnail_16x9.jpg").write_bytes(b"img")
                (ep_dir / "script_review_report.md").write_text("Status: PASSED\n", encoding="utf-8")
            (root / "runs" / cid / "ep_pub" / "debug_tmp_01.mp4").write_bytes(b"tmp")

            scan = cg.scan_video_pipeline(root)
            self.assertEqual(len(scan["safe_published_caches"]), 1)
            self.assertEqual(scan["safe_published_caches"][0]["episode_slug"], "ep_pub")
            self.assertEqual(len(scan["active_unpublished_caches"]), 1)
            self.assertEqual(scan["active_unpublished_caches"][0]["episode_slug"], "ep_wait")

            with (
                mock.patch.object(channel_hub, "ROOT_DIR", root),
                mock.patch.object(channel_hub, "CONFIG_CHANNELS_DIR", root / "config" / "channels"),
                mock.patch.object(channel_hub, "RUNS_DIR", root / "runs"),
                mock.patch.object(channel_hub, "CHANNELS_HUB_DIR", root / "channels"),
            ):
                clean = cg.apply_safe_gardening(root_dir=root)

            self.assertEqual(clean["removed_caches_count"], 1)
            self.assertEqual(clean["removed_temps_count"], 1)
            self.assertEqual(clean["preserved_unpublished_caches_count"], 1)
            self.assertFalse((root / "runs" / cid / "ep_pub" / "_cache").exists())
            self.assertFalse((root / "runs" / cid / "ep_pub" / "debug_tmp_01.mp4").exists())
            self.assertTrue((root / "runs" / cid / "ep_wait" / "_cache").is_dir())

    def test_05_compliance_hook_and_outro_slop_guard(self) -> None:
        # Weak openers across vi / ja / pl / de
        for mkt, txt in (
            ("vi", "Trong thế giới ngày nay, mọi thứ thay đổi rất nhanh."),
            ("ja", "みなさんこんにちは。今日は経済の話です。"),
            ("pl", "Cześć wszystkim, witajcie na kanale o finansach."),
            ("de", "Hallo zusammen, in diesem Video schauen wir auf die Preise."),
        ):
            res = comp.audit_hook_and_outro_slop(
                {"scenes": [{"narration": txt}, {"narration": "Kết thúc hợp lệ."}]},
                target_market=mkt,
                video_format="long_16x9",
                archetype="editorial_commentary",
                disallow_hedging=True,
            )
            self.assertFalse(res["opener_clean"], mkt)
            self.assertTrue(len(res["hard_errors"]) >= 1, mkt)

        # Bell-begging spam detected on standard long_16x9, polite thank/comment/subscribe passes, sleep channel exempted
        spam_plan = {
            "scenes": [
                {"narration": "Con số 73% cho thấy rủi ro thực tế."},
                {"narration": "Hãy bấm like share ấn chuông thông báo và cảm ơn bạn nhé!"},
            ]
        }
        std_res = comp.audit_hook_and_outro_slop(
            spam_plan,
            target_market="vi",
            video_format="long_16x9",
            archetype="editorial_commentary",
            channel_id="goc_nhin_vu",
        )
        self.assertFalse(std_res["outro_clean"])
        self.assertEqual(len(std_res["warnings"]), 1)

        polite_plan = {
            "scenes": [
                {"narration": "Con số 73% cho thấy rủi ro thực tế."},
                {"narration": "Hãy để lại bình luận bên dưới và đăng ký kênh. Cảm ơn bạn đã theo dõi."},
            ]
        }
        polite_res = comp.audit_hook_and_outro_slop(
            polite_plan,
            target_market="vi",
            video_format="long_16x9",
            archetype="editorial_commentary",
            channel_id="goc_nhin_vu",
        )
        self.assertTrue(polite_res["outro_clean"])
        self.assertTrue(polite_res["outro_has_cta"])
        self.assertTrue(polite_res["passed"])

        missing_cta_plan = {
            "scenes": [
                {"narration": "Con số 73% cho thấy rủi ro thực tế."},
                {"narration": "Đó là toàn bộ cơ chế vận hành của thị trường này."},
            ]
        }
        missing_res = comp.audit_hook_and_outro_slop(
            missing_cta_plan,
            target_market="vi",
            video_format="long_16x9",
            archetype="editorial_commentary",
            channel_id="goc_nhin_vu",
        )
        self.assertFalse(missing_res["outro_has_cta"])
        self.assertEqual(len(missing_res["warnings"]), 1)

        sleep_res = comp.audit_hook_and_outro_slop(
            spam_plan,
            target_market="pl",
            video_format="long_16x9",
            archetype="explainer_motion_2d",
            channel_id="kosmos_nauka_pl",
        )
        self.assertTrue(sleep_res["outro_clean"])
        self.assertTrue(sleep_res["passed"])


if __name__ == "__main__":
    unittest.main()
