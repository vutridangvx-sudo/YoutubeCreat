"""Unit tests for unified Market, Competitor & Audience Comment Dossier (`src/market_intel_dossier.py`)."""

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

import market_intel_dossier as mid  # noqa: E402


class MarketIntelDossierTests(unittest.TestCase):
    def test_resolve_watchlist_merges_and_deduplicates(self) -> None:
        cfg = {
            "competitor_watchlist": ["@CompA", "https://www.youtube.com/@CompB/"],
            "channel_seo": {"competitor_benchmarks": ["@compa", {"url": "@CompC"}]},
            "scan_seeds": {"reference_channels": ["https://www.youtube.com/@CompB"]},
        }
        wl = mid.resolve_channel_watchlist(cfg, extra=["@ExtraOne", "@CompC"])
        self.assertEqual(wl, ["@ExtraOne", "@CompC", "@CompA", "https://www.youtube.com/@CompB/"])

    def test_resolve_default_topic_respects_pillar_and_native_seeds(self) -> None:
        cfg_pl = {
            "language": "pl",
            "growth_review": {"topic_patterns": {"home_energy_bills_pl": "rachunki|czynsz"}},
            "content_pillars": {"home_energy_bills_pl": {"description": "Hóa đơn điện, sưởi ấm"}},
            "scan_seeds": {
                "pl_gap_queries": [
                    "pożeracze prądu w bloku",
                    "jak obniżyć rachunki za prąd w domu",
                ]
            },
        }
        self.assertEqual(
            mid.resolve_default_topic(cfg_pl, pillar="home_energy_bills_pl"),
            "jak obniżyć rachunki za prąd w domu",
        )

        cfg_ja = {
            "language": "ja",
            "content_pillars": {"neighborhood_ninjou": {"description": "Láng giềng & tình người — 近所付き合い・人情"}},
            "scan_seeds": {
                "ja_gap_queries": [
                    "スカッとする話 朗読 シニア",
                    "人情 朗読 感動 老舗 職人",
                ]
            },
        }
        self.assertEqual(
            mid.resolve_default_topic(cfg_ja, pillar="neighborhood_ninjou"),
            "人情 朗読 感動 老舗 職人",
        )

    def test_multilingual_comment_clustering(self) -> None:
        comp_comments = [
            {"author": "Jan", "likes": 45, "text": "Dlaczego opłata handlowa w Tauron jest taka wysoka?"},
            {"author": "Anna", "likes": 80, "text": "Zrób proszę kolejny odcinek o podzielnikach ciepła!"},
            {"author": "Piotr", "likes": 30, "text": "To absurd i oszustwo, rachunki znowu wzrosły o 400 zł."},
            {"author": "Sato", "likes": 65, "text": "とても心温まる物語でした。ありがとう、泣けました。"},
        ]
        own_comments = [
            {"author": "Kenji", "likes": 12, "text": "次回は町内会の人情話をリクエストします！", "translated_vi": "Lần tới xin tập chuyện tình người khu phố!"},
        ]
        res = mid.analyze_comment_themes(comp_comments, own_comments)
        self.assertEqual(res["total_analyzed"], 5)
        self.assertEqual(res["counts"]["topic_request"], 2)
        self.assertEqual(res["counts"]["question"], 1)
        self.assertEqual(res["counts"]["pain_or_skepticism"], 1)
        self.assertEqual(res["counts"]["praise_or_resonance"], 1)
        # Highest likes first inside topic_request
        self.assertEqual(res["buckets"]["topic_request"][0]["likes"], 80)

    def test_run_market_intel_dossier_writes_json_and_markdown(self) -> None:
        fake_audit = {
            "verdict": {"decision": "GO"},
            "keyword_opportunity": {"score": 82},
            "autocomplete": {"suggestions": ["rachunki za prąd 2027", "taryfa G12w czy się opłaca"]},
            "top_videos": [
                {
                    "title": "Jak obniżyć rachunki za prąd w 2026?",
                    "channel": "Finanse PL",
                    "channel_url": "https://www.youtube.com/@FinansePL",
                    "views": 120000,
                    "duration_sec": 740,
                    "url": "https://youtu.be/abc12345678",
                }
            ],
            "recommended_tags": ["rachunki za prąd", "taryfa G12w", "oszczędzanie energii"],
        }
        fake_pulse = {
            "autocomplete": ["opłata mocowa 2027"],
            "videos": [
                {
                    "title": "Jak obniżyć rachunki za prąd w 2026?",
                    "channel": "Finanse PL",
                    "views": 120000,
                    "url": "https://youtu.be/abc12345678",
                    "hook_text": "Płacisz 400 zł co miesiąc, ale połowa tego rachunku to nie sam prąd.",
                    "comments": [
                        {"author": "Marek", "likes": 95, "text": "Czy taryfa G12w opłaca się przy pracy zdalnej?"},
                        {"author": "Kasia", "likes": 40, "text": "Zrób proszę odcinek o opłacie handlowej!"},
                    ],
                }
            ],
        }
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "dossier_out"
            with (
                mock.patch("youtube_seo_intel.run_topic_taste_and_competitor_audit", return_value=fake_audit),
                mock.patch("research_intel.run_comments_pulse", return_value=fake_pulse),
                mock.patch.object(mid, "load_own_channel_comments", return_value={"available": True, "comments": [], "summary": {}}),
            ):
                dossier = mid.run_market_intel_dossier(
                    channel_id="rozsadny_portfel_pl",
                    topic="rachunki za prąd taryfa G12w",
                    pillar="home_energy_bills_pl",
                    out_dir=out_dir,
                )

            json_file = out_dir / "market_intel_dossier.json"
            md_file = out_dir / "market_intel_dossier.md"
            self.assertTrue(json_file.is_file())
            self.assertTrue(md_file.is_file())
            loaded = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(loaded["actionable_brief"]["verdict"], "GO")
            self.assertEqual(loaded["audience_comments"]["themes"]["counts"]["question"], 1)
            self.assertEqual(loaded["audience_comments"]["themes"]["counts"]["topic_request"], 1)
            md_text = md_file.read_text(encoding="utf-8")
            self.assertIn("Finanse PL", md_text)
            self.assertIn("Czy taryfa G12w opłaca się", md_text)


if __name__ == "__main__":
    unittest.main()
