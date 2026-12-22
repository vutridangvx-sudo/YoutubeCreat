from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import fiction_guard
import hokai_household_sim
import packaging_guard
import publish_review_queue as prq
import rust_render_bridge


class TestP1SpecAndGuards(unittest.TestCase):
    def test_schedule_prefers_publish_policy_and_falls_back_to_growth_review_weekly(self) -> None:
        legacy_cfg = {
            "target_market": "ja",
            "growth_review": {"weekly": {"long": [1, 3, 5]}},
        }
        sc = prq.get_stream_schedule(legacy_cfg, "long")
        self.assertIsNotNone(sc)
        assert sc is not None
        self.assertEqual(sc["source"], "growth_review.weekly")
        self.assertEqual(sc["weekdays"], {1, 3, 5})
        self.assertEqual(sc["times"], [(19, 30)])

        canon_cfg = {
            "target_market": "ja",
            "publish_policy": {
                "schedule": {
                    "utc_offset": "+09:00",
                    "long": {"times": ["20:00"], "weekdays": ["tue", "fri"]},
                }
            },
            "growth_review": {"weekly": {"long": [0]}},
        }
        sc2 = prq.get_stream_schedule(canon_cfg, "long")
        assert sc2 is not None
        self.assertEqual(sc2["source"], "publish_policy.schedule")
        self.assertEqual(sc2["weekdays"], {1, 4})
        self.assertEqual(sc2["times"], [(20, 0)])

    def test_packaging_guard_strict_exit_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = Path(tmp) / "script_plan.json"
            plan_p.write_text(
                json.dumps({"channel_id": "goc_nhin_vu", "video_format": "long_16x9", "title_options": ["Test"]}),
                encoding="utf-8",
            )
            res = subprocess.run(
                [sys.executable, str(SRC / "packaging_guard.py"), "--plan", str(plan_p), "--strict-exit", "--min-score", "80"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
            )
            self.assertEqual(res.returncode, 1)

    def test_fiction_guard_punctuation_negation_and_relative_paths(self) -> None:
        hits = fiction_guard.find_banned_image_terms(
            "warm wooden interior, no text, letters, logos, or watermarks.",
            ("text", "letters", "logos", "watermarks"),
        )
        self.assertEqual(hits, [])

        hits_aff = fiction_guard.find_banned_image_terms(
            "warm wooden interior with clear text on signboard",
            ("text",),
        )
        self.assertEqual(hits_aff, ["text"])

    def test_household_sim_multi_market_profiles(self) -> None:
        jp = hokai_household_sim.load_household_profile("hokai_keizai_jp")
        de = hokai_household_sim.load_household_profile("klartext_kasse_de")
        pl = hokai_household_sim.load_household_profile("rozsadny_portfel_pl")
        self.assertEqual(jp["currency"], "JPY")
        self.assertEqual(de["currency"], "EUR")
        self.assertEqual(pl["currency"], "PLN")
        self.assertIn("klartext_kasse_de_household_sim.db", de["db_path"])

    def test_rust_bridge_binary_lookup_uses_lru_cache_and_has_timeout(self) -> None:
        self.assertTrue(hasattr(rust_render_bridge._find_rust_binary_cached, "cache_info"))
        self.assertTrue(hasattr(rust_render_bridge._is_rust_ready_cached, "cache_info"))
        self.assertGreater(rust_render_bridge._DEFAULT_TIMEOUT_SEC, 0.0)


if __name__ == "__main__":
    unittest.main()
