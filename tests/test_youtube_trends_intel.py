#!/usr/bin/env python3
"""Unit tests for src/youtube_trends_intel.py (Tube Atlas-style bulk YouTube/Google Trends scanner)."""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import youtube_trends_intel as yti  # noqa: E402


class FakeTrendsClient:
    """Deterministic in-memory stub mimicking GoogleTrendsClient.fetch_multiline_batch."""

    def __init__(self, series_db: dict[str, list[dict[str, object]]]) -> None:
        self.series_db = series_db
        self.batches_seen: list[list[str]] = []

    def fetch_multiline_batch(
        self,
        keywords: list[str],
        *,
        geo: str = "",
        time_period: str = "today 12-m",
        category: int = 0,
        gprop: str = "youtube",
        include_related: bool = False,
    ) -> dict[str, object]:
        self.batches_seen.append(list(keywords))
        out_series = {kw: self.series_db.get(kw, []) for kw in keywords}
        out_related = {}
        if include_related and len(keywords) == 1:
            out_related[keywords[0]] = {
                "top": [{"query": f"{keywords[0]} tutorial", "value": 100}],
                "rising": [{"query": f"{keywords[0]} 2026", "value": "Breakout"}],
            }
        return {"series": out_series, "related": out_related}


class TestYoutubeTrendsIntel(unittest.TestCase):
    def test_normalizers(self) -> None:
        self.assertEqual(yti.normalize_country("Worldwide"), "")
        self.assertEqual(yti.normalize_country("vn"), "VN")
        with self.assertRaises(ValueError):
            yti.normalize_country("VIETNAM")

        self.assertEqual(yti.normalize_time_period("7d"), "now 7-d")
        self.assertEqual(yti.normalize_time_period("12m"), "today 12-m")
        self.assertEqual(yti.normalize_time_period("2025-01-01 2025-12-31"), "2025-01-01 2025-12-31")

        self.assertEqual(yti.normalize_property("youtube"), "youtube")
        self.assertEqual(yti.normalize_property("web"), "")
        self.assertEqual(yti.normalize_property("shopping"), "froogle")
        with self.assertRaises(ValueError):
            yti.normalize_property("tiktok")

        self.assertEqual(yti.normalize_category("0"), 0)
        self.assertEqual(yti.normalize_category("finance"), 7)
        self.assertEqual(yti.normalize_category(174), 174)
        with self.assertRaises(ValueError):
            yti.normalize_category("nonexistent_cat")

    def test_parse_trends_xssi_prefix(self) -> None:
        self.assertEqual(yti._parse_trends_json(")]}',\n{\"ok\": true}"), {"ok": True})
        self.assertEqual(yti._parse_trends_json(")]}'\n{\"widgets\": []}"), {"widgets": []})

    def test_load_keywords_txt_and_csv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p_txt = Path(td) / "kws.txt"
            p_txt.write_text("# comment\nAI Agents\n  ai agents \nNvidia\n", encoding="utf-8")
            self.assertEqual(yti.load_keywords_from_file(p_txt), ["AI Agents", "Nvidia"])

            p_csv = Path(td) / "kws.csv"
            p_csv.write_text("Rank,Keyword,Notes\n1,Semiconductors,hot\n2,semiconductors,dup\n3,Tariffs,ok\n", encoding="utf-8")
            self.assertEqual(yti.load_keywords_from_file(p_csv), ["Semiconductors", "Tariffs"])

    def test_sparkline_and_timeseries_directions(self) -> None:
        self.assertEqual(yti.render_sparkline([]), "-")
        rising_pts = [{"date": f"W{i}", "value": v} for i, v in enumerate([10, 12, 15, 18, 20, 22, 65, 95], 1)]
        rec = yti.analyze_timeseries("breakout kw", rising_pts)
        self.assertEqual(rec["direction"], "BREAKOUT")
        self.assertEqual(rec["peak_score"], 95.0)
        self.assertEqual(rec["peak_date"], "W8")
        self.assertGreater(rec["momentum_pct"], 50.0)
        self.assertEqual(len(rec["sparkline"]), 8)

        declining_pts = [{"date": f"W{i}", "value": v} for i, v in enumerate([90, 85, 80, 75, 70, 65, 25, 15], 1)]
        rec_dec = yti.analyze_timeseries("declining kw", declining_pts)
        self.assertEqual(rec_dec["direction"], "DECLINING")
        self.assertLess(rec_dec["momentum_pct"], -15.0)

        empty_rec = yti.analyze_timeseries("zero kw", [{"date": "W1", "value": 0}, {"date": "W2", "value": 0}])
        self.assertEqual(empty_rec["direction"], "NO_DATA")

    def test_bulk_scan_anchor_batching_and_exports(self) -> None:
        # 6 keywords -> triggers anchor batching (4 targets + 1 anchor = 2 batches)
        def mk(vals: list[int]) -> list[dict[str, object]]:
            return [{"date": f"W{i}", "value": v} for i, v in enumerate(vals, 1)]

        db = {
            "anchor": mk([50, 50, 50, 50, 50, 50, 50, 50]),
            "kw_breakout": mk([10, 12, 14, 15, 18, 20, 75, 100]),
            "kw_rising": mk([30, 32, 34, 35, 36, 38, 52, 60]),
            "kw_stable": mk([40, 42, 39, 41, 40, 42, 41, 40]),
            "kw_declining": mk([80, 75, 70, 65, 60, 55, 25, 15]),
            "kw_huge": mk([95, 96, 98, 97, 99, 100, 98, 99]),
        }
        fake = FakeTrendsClient(db)
        report = yti.run_bulk_trends_scan(
            list(db.keys()),
            country="US",
            time_period="12m",
            category="tech",
            prop="youtube",
            with_related=True,
            enrich_top_n=2,
            client=fake,
        )
        # 2 multiline batches + 2 related queries calls
        self.assertEqual(report["filters"]["batches_queried"], 2)
        self.assertEqual(report["filters"]["anchor_keyword"], "anchor")
        self.assertEqual(len(fake.batches_seen[0]), 5)
        self.assertEqual(fake.batches_seen[0][0], "anchor")
        self.assertEqual(fake.batches_seen[1][0], "anchor")
        self.assertEqual(report["summary"]["returned_keywords"], 6)
        self.assertEqual(len(report["related_queries"]), 2)

        by_kw = {r["keyword"]: r for r in report["results"]}
        self.assertEqual(by_kw["kw_huge"]["relative_volume_index"], 100.0)
        self.assertGreater(by_kw["kw_huge"]["relative_volume_index"], by_kw["kw_stable"]["relative_volume_index"])

        with tempfile.TemporaryDirectory() as td:
            jp, mp, cp = yti.write_trends_outputs(report, Path(td))
            self.assertTrue(jp.exists() and mp.exists() and cp.exists())
            parsed = json.loads(jp.read_text(encoding="utf-8"))
            self.assertEqual(parsed["summary"]["returned_keywords"], 6)
            md_text = mp.read_text(encoding="utf-8")
            self.assertIn("Trends Ranking Table", md_text)
            self.assertIn("Related Rising & Top Queries", md_text)
            with cp.open("r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 6)
            self.assertEqual(rows[0]["property"], "youtube")


if __name__ == "__main__":
    unittest.main()
