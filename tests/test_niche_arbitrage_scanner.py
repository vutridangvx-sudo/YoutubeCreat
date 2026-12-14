#!/usr/bin/env python3
"""Unit tests for src/niche_arbitrage_scanner.py (no live network required)."""

from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import niche_arbitrage_scanner as nas  # noqa: E402


class TestNicheArbitrageScanner(unittest.TestCase):
    def test_compute_outlier_metrics_small_vs_large_channel(self) -> None:
        small = nas.compute_outlier_metrics(
            view_count=120_000,
            median_channel_views=4_000,
            subs=5_000,
            days_old=10,
            max_subs_target=150_000,
        )
        large = nas.compute_outlier_metrics(
            view_count=120_000,
            median_channel_views=200_000,
            subs=2_000_000,
            days_old=10,
            max_subs_target=150_000,
        )

        self.assertEqual(small["outlier_multiplier"], 30.0)
        self.assertEqual(small["views_to_subs_ratio"], 24.0)
        self.assertTrue(small["is_small_channel_breakout"])

        self.assertEqual(large["outlier_multiplier"], 0.6)
        self.assertFalse(large["is_small_channel_breakout"])
        self.assertGreater(small["breakout_score"], large["breakout_score"] + 30.0)

        unbaselined = nas.compute_outlier_metrics(
            view_count=5_000_000,
            median_channel_views=0,
            subs=0,
            days_old=10,
            max_subs_target=150_000,
        )
        self.assertFalse(unbaselined["baseline_available"])
        self.assertEqual(unbaselined["outlier_multiplier"], 0.0)
        self.assertLess(unbaselined["breakout_score"], 30.0)

    def test_sqlite_weekly_and_monthly_velocity_snapshots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "snapshots.db"
            conn = nas.init_db(db_path)
            try:
                t_now = dt.datetime(2026, 12, 2, 12, 0, 0, tzinfo=dt.timezone.utc)
                t_30d = t_now - dt.timedelta(days=30)
                t_7d = t_now - dt.timedelta(days=7)

                first = nas.record_and_compute_period_velocity(
                    conn,
                    video_id="vid_abc12345",
                    views=10_000,
                    channel_id="ch_1",
                    query="3d map",
                    observed_at=t_30d.isoformat(),
                )
                self.assertIsNone(first["views_gain_7d"])
                self.assertIsNone(first["views_gain_30d"])
                self.assertIsNone(first["observed_views_per_week"])
                self.assertIsNone(first["observed_views_per_month"])

                nas.record_and_compute_period_velocity(
                    conn,
                    video_id="vid_abc12345",
                    views=45_000,
                    channel_id="ch_1",
                    query="3d map",
                    observed_at=t_7d.isoformat(),
                )

                third = nas.record_and_compute_period_velocity(
                    conn,
                    video_id="vid_abc12345",
                    views=80_000,
                    channel_id="ch_1",
                    query="3d map",
                    observed_at=t_now.isoformat(),
                )
                self.assertEqual(third["snapshot_count"], 3)
                self.assertEqual(third["views_gain_7d"], 35_000)
                self.assertEqual(third["views_gain_30d"], 70_000)
                self.assertEqual(third["observed_views_per_week"], 16333.3)
                self.assertEqual(third["observed_views_per_month"], 70000.0)

                # Confirm sub-day / hourly noise is suppressed
                t_10m = t_now - dt.timedelta(minutes=10)
                nas.record_and_compute_period_velocity(
                    conn,
                    video_id="vid_short_obs",
                    views=1_000,
                    observed_at=t_10m.isoformat(),
                )
                sub_day = nas.record_and_compute_period_velocity(
                    conn,
                    video_id="vid_short_obs",
                    views=1_500,
                    observed_at=t_now.isoformat(),
                )
                self.assertIsNone(sub_day["observed_views_per_week"])
                self.assertIsNone(sub_day["views_gain_7d"])
            finally:
                conn.close()

    def test_upload_window_search_spec(self) -> None:
        week_spec, week_n = nas.build_ytdlp_search_spec("3d map", 8, "week")
        self.assertIn("sp=EgIIAw%3D%3D", week_spec)
        self.assertGreaterEqual(week_n, 16)

        month_spec, month_n = nas.build_ytdlp_search_spec("3d map", 8, "month")
        self.assertIn("sp=EgIIBA%3D%3D", month_spec)
        self.assertGreaterEqual(month_n, 16)

        all_spec, all_n = nas.build_ytdlp_search_spec("3d map", 8, "all")
        self.assertEqual(all_spec, "ytsearch8:3d map")
        self.assertEqual(all_n, 8)

    def test_reup_policy_blocks_raw_reup_and_detects_multilang_audio(self) -> None:
        video_meta = {
            "title": "How Ancient Empires Changed Borders on 3D Map",
            "description": "Animated geography documentary",
            "channel": "MapStudio",
            "categories": ["Education"],
            "license": "Creative Commons Attribution license (reuse allowed)",
            "audio_languages": ["en", "es", "ja"],
        }
        visual_info = nas.classify_visual_reproducibility(
            title=video_meta["title"],
            description=video_meta["description"],
            categories=video_meta["categories"],
            duration_sec=900,
        )
        policy = nas.evaluate_reup_vs_clone_policy(video_meta, visual_info)

        self.assertFalse(policy["raw_reup_allowed"])
        self.assertEqual(policy["raw_reup_verdict"], "BLOCKED_FOR_YPP")
        self.assertEqual(policy["recommended_strategy"], "TRANSCREATE_AND_REBUILD_ASSETS")
        self.assertTrue(policy["creative_commons_detected"])
        self.assertIn("Reused Content", policy["raw_reup_ypp_warning"])

        gap_es = nas.score_target_market_gap(
            source_peak_views=800_000,
            source_median_views=40_000,
            target_lang="es",
            target_query="mapa 3d historia",
            target_candidates=[{"id": "1", "channel": "A", "view_count": 20_000}],
            source_audio_langs=video_meta["audio_languages"],
        )
        gap_vi = nas.score_target_market_gap(
            source_peak_views=800_000,
            source_median_views=40_000,
            target_lang="vi",
            target_query="bản đồ lịch sử 3d",
            target_candidates=[{"id": "2", "channel": "B", "view_count": 12_000}],
            source_audio_langs=video_meta["audio_languages"],
        )
        self.assertTrue(gap_es["already_dubbed_by_source"])
        self.assertFalse(gap_vi["already_dubbed_by_source"])
        self.assertGreater(gap_vi["arbitrage_score"], gap_es["arbitrage_score"] + 20.0)

    def test_visual_reproducibility_and_vn_map_sovereignty(self) -> None:
        map_cls = nas.classify_visual_reproducibility(
            title="3D Geopolitics Map of Empires & Borders",
            description="Satellite terrain documentary",
            categories=["Education"],
            duration_sec=800,
        )
        self.assertEqual(map_cls["production_mode"], "code_map_3d")
        self.assertTrue(map_cls["requires_vn_map_sovereignty_gate"])
        self.assertGreaterEqual(map_cls["reproducibility_score"], 85.0)

        vlog_cls = nas.classify_visual_reproducibility(
            title="24 Hours Prank Vlog Daily Life With Friends",
            description="Comedy reaction vlog",
            categories=["Entertainment"],
            duration_sec=700,
        )
        self.assertEqual(vlog_cls["production_mode"], "personality_or_live_vlog")
        self.assertFalse(vlog_cls["requires_vn_map_sovereignty_gate"])
        self.assertLess(vlog_cls["reproducibility_score"], 45.0)

    def test_scaffold_skill_compliance_and_zip(self) -> None:
        audit_payload = {
            "generated_at": "2026-12-02T16:00:00+00:00",
            "source_query": "3d map history empire",
            "source_market": "en",
            "winning_market": "vi",
            "reference_outlier": {
                "title": "Why This Empire Collapsed on a 3D Map",
                "channel": "SmallMapLab",
                "subs": 12_000,
                "channel_median_views": 5_000,
                "view_count": 250_000,
                "outlier_multiplier": 50.0,
                "views_to_subs_ratio": 20.83,
                "duration_sec": 720,
                "audio_languages": ["en"],
                "url": "https://www.youtube.com/watch?v=demo1234567",
            },
            "source_outliers": [
                {
                    "title": "Why This Empire Collapsed on a 3D Map",
                    "channel": "SmallMapLab",
                    "subs": 12_000,
                    "channel_median_views": 5_000,
                    "view_count": 250_000,
                    "outlier_multiplier": 50.0,
                    "views_to_subs_ratio": 20.83,
                    "url": "https://www.youtube.com/watch?v=demo1234567",
                }
            ],
            "visual_reproducibility": {
                "production_mode": "code_map_3d",
                "reproducibility_score": 92.0,
                "pipeline_engine": "src/map_animator.py + src/doc_renderer.py",
                "requires_vn_map_sovereignty_gate": True,
            },
            "reup_vs_clone_policy": {
                "raw_reup_allowed": False,
                "raw_reup_verdict": "BLOCKED_FOR_YPP",
                "format_clonability_score": 92.0,
                "recommended_strategy": "TRANSCREATE_AND_REBUILD_ASSETS",
            },
            "market_gaps": [
                {
                    "target_market": "vi",
                    "market_label": "Tiếng Việt (Vietnam)",
                    "rpm_tier": "Tier-2 Local Cultural Advantage",
                    "target_query": "bản đồ lịch sử đế chế 3d",
                    "already_dubbed_by_source": False,
                    "high_view_competitors": 1,
                    "target_max_views": 18_000,
                    "arbitrage_score": 81.2,
                    "verdict": "PRIME_GAP",
                    "top_target_examples": [],
                }
            ],
        }

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            res = nas.scaffold_localized_skill(
                audit=audit_payload,
                target_market="vi",
                skill_slug="ban-do-lich-su-test",
                out_dir=out_dir,
                zip_output=True,
                install_workspace_skill=False,
            )
            skill_md_path = Path(res["skill_md"])
            ref_md_path = Path(res["reference_md"])
            zip_path = Path(res["zip_path"])

            self.assertTrue(skill_md_path.is_file())
            self.assertTrue(ref_md_path.is_file())
            self.assertTrue(zip_path.is_file())

            skill_text = skill_md_path.read_text(encoding="utf-8")
            self.assertIn("Hoàng Sa", skill_text)
            self.assertIn("Trường Sa", skill_text)
            self.assertIn("show_vn_islands: true", skill_text)

            # Ensure YouTube metadata section & sample block contain zero '<' or '>'
            meta_section = skill_text.split("## 4. Quy Chuẩn Metadata YouTube", 1)[1]
            self.assertNotIn("<", meta_section)
            self.assertNotIn(">", meta_section)

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn("ban-do-lich-su-test/SKILL.md", names)
                self.assertIn("ban-do-lich-su-test/references/market-audit-and-outliers.md", names)

    def test_id_and_ja_market_profiles_and_radar_packs(self) -> None:
        id_prof = nas.get_market_profile("id")
        self.assertEqual(id_prof["gl"], "ID")
        self.assertEqual(id_prof["hl"], "id")
        self.assertIn("SARA", " ".join(id_prof["taboo_foreign_markers"]))

        ja_prof = nas.get_market_profile("ja")
        self.assertEqual(ja_prof["gl"], "JP")
        self.assertEqual(ja_prof["hl"], "ja")

        for mkt in ("ja", "id"):
            self.assertIn(mkt, nas.MARKET_NICHE_RADAR_PACKS)
            self.assertGreaterEqual(len(nas.MARKET_NICHE_RADAR_PACKS[mkt]), 5)

        sample_radar = {
            "generated_at": "2026-12-02T16:50:00+00:00",
            "market": "id",
            "market_label": id_prof["label"],
            "rpm_tier": id_prof["rpm_tier"],
            "upload_window": "month",
            "upload_window_label": "30 ngày qua (Month)",
            "winning_pillar": "nusantara_history",
            "pillars": [
                {
                    "pillar": "nusantara_history",
                    "label": "Sejarah Nusantara & Kolonial",
                    "queries": ["sejarah nusantara misteri dokumenter"],
                    "outlier_count": 2,
                    "small_channel_breakouts": 1,
                    "max_outlier_multiplier": 12.5,
                    "median_outlier_multiplier": 6.8,
                    "avg_views_per_week": 45_000,
                    "top_audio_languages": ["id"],
                    "foreign_autodub_intrusion": False,
                    "pillar_opportunity_score": 82.4,
                    "top_outliers": [
                        {
                            "title": "Misteri Borobudur",
                            "channel": "Kamar Waktu",
                            "subs": 120_000,
                            "view_count": 322_154,
                            "channel_median_views": 25_000,
                            "outlier_multiplier": 12.89,
                            "views_per_week": 150_338,
                            "url": "https://www.youtube.com/watch?v=pWuYfloJQKU",
                        }
                    ],
                }
            ],
        }
        md = nas.render_market_radar_markdown(sample_radar)
        self.assertIn("# Market Niche Radar — ID", md)
        self.assertIn("Misteri Borobudur", md)
        self.assertIn("No (Local Moat)", md)

    def test_japan_and_indonesia_hunter_skills_and_zips(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        # Zip packs are distribution artifacts (gitignored runs/), so build them
        # in a temp dir here to prove each skill folder is self-contained & packable.
        packs_dir = Path(tempfile.mkdtemp(prefix="skill_packs_"))
        for slug, ref_name in (
            ("japan-niche-hunter", "references/jp-audience-and-seeds.md"),
            ("indonesia-niche-hunter", "references/id-audience-and-seeds.md"),
        ):
            skill_dir = repo_root / ".agents" / "skills" / slug
            skill_md = skill_dir / "SKILL.md"
            ref_md = skill_dir / ref_name
            zip_path = packs_dir / f"{slug}.zip"

            self.assertTrue(skill_md.is_file())
            self.assertTrue(ref_md.is_file())
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for f in sorted(skill_dir.rglob("*")):
                    if f.is_file():
                        zf.write(f, arcname=f"{slug}/{f.relative_to(skill_dir).as_posix()}")
            self.assertTrue(zip_path.is_file())

            text = skill_md.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"))
            self.assertIn(f"name: {slug}", text)
            self.assertIn("international", text)
            self.assertIn("show_vn_islands: false", text)

            with zipfile.ZipFile(zip_path, "r") as zf:
                names = set(zf.namelist())
                self.assertIn(f"{slug}/SKILL.md", names)
                self.assertIn(f"{slug}/{ref_name}", names)

    def test_cross_market_matchmake_seeds(self) -> None:
        for mkt in ("ja", "id", "en", "vi", "es", "ko"):
            self.assertIn(mkt, nas.CROSS_MARKET_AFFINITY_SEEDS)
            corridors = nas.CROSS_MARKET_AFFINITY_SEEDS[mkt]
            self.assertGreaterEqual(len(corridors), 4, mkt)
            for c in corridors:
                self.assertTrue(c.get("corridor"))
                self.assertTrue(c.get("source_market"))
                self.assertTrue(c.get("queries"))
                self.assertTrue(c.get("target_query"))

    def test_multigenre_radar_packs_six_markets_and_archetypes(self) -> None:
        expected_markets = ("ja", "id", "en", "vi", "es", "ko")
        for mkt in expected_markets:
            self.assertIn(mkt, nas.MARKET_NICHE_RADAR_PACKS)
            pack = nas.MARKET_NICHE_RADAR_PACKS[mkt]
            self.assertGreaterEqual(len(pack), 12, f"{mkt} should cover >=12 diverse pillars")
            genres = {str(v.get("genre") or "") for v in pack.values()}
            self.assertIn("psychology", genres, mkt)
            self.assertIn("health_medical", genres, mkt)
            self.assertIn("stories_horror", genres, mkt)
            self.assertIn("true_crime", genres, mkt)
            self.assertIn("nature_survival", genres, mkt)

        # Verify multi-genre visual reproducibility & archetype mapping
        psych = nas.classify_visual_reproducibility(
            title="Dark Psychology Habits That Quietly Control Human Behavior",
            description="Stoicism and mindset storytelling",
            duration_sec=650,
        )
        self.assertEqual(psych["production_mode"], "illustrated_storytelling")
        self.assertEqual(psych["recommended_archetype"], "illustrated_storytelling")

        health = nas.classify_visual_reproducibility(
            title="What Happens To Your Body When You Sleep 5 Hours (Science Explained)",
            description="Medical nutrition longevity breakdown",
            duration_sec=720,
        )
        self.assertEqual(health["production_mode"], "code_2d_infographic")
        self.assertEqual(health["recommended_archetype"], "explainer_motion_2d")

        sleep_audio = nas.classify_visual_reproducibility(
            title="Calm Ancient History Sleep Story With Soft Rain Narration",
            description="Bedtime audio story",
            duration_sec=2400,
        )
        self.assertEqual(sleep_audio["production_mode"], "audio_storytelling")
        self.assertEqual(sleep_audio["recommended_archetype"], "audio_first_ambient")

    def test_audience_psychology_profiles_and_false_vacuum_detection(self) -> None:
        # 1. Every built-in market profile must define audience_psychology with valid GENRE_TAXONOMY keys
        for code, prof in nas.MARKET_PROFILES.items():
            psych = prof.get("audience_psychology")
            self.assertIsInstance(psych, dict, f"{code} missing audience_psychology")
            self.assertTrue(psych.get("preferred_genres"), f"{code} missing preferred_genres")
            self.assertTrue(psych.get("psychological_drivers"), f"{code} missing psychological_drivers")
            for bucket in ("preferred_genres", "moderate_genres", "low_affinity_genres"):
                for g in psych.get(bucket) or []:
                    self.assertIn(g, nas.GENRE_TAXONOMY, f"Invalid genre '{g}' in {code}.{bucket}")

        # 2. Same genre fits differently depending on target market psychology
        ja_econ = nas.score_audience_psychology_fit(target_lang="ja", genre="economy_business")
        ja_horror = nas.score_audience_psychology_fit(target_lang="ja", genre="stories_horror")
        id_horror = nas.score_audience_psychology_fit(target_lang="id", genre="stories_horror")

        self.assertEqual(ja_econ["audience_fit_tier"], "HIGH_FIT")
        self.assertEqual(ja_horror["audience_fit_tier"], "LOW_FIT")
        self.assertEqual(id_horror["audience_fit_tier"], "HIGH_FIT")
        self.assertGreater(id_horror["audience_fit_score"], ja_horror["audience_fit_score"] + 40.0)

        # 3. False Vacuum Trap: 0 competitors + <5,000 local views + LOW_FIT must be penalized
        false_vac = nas.score_target_market_gap(
            source_peak_views=300_000,
            source_median_views=40_000,
            target_lang="ja",
            target_query="怪談 ホラー",
            target_candidates=[{"id": "x1", "channel": "Small", "view_count": 1_200}],
            source_audio_langs=["en"],
            genre="stories_horror",
        )
        true_fit = nas.score_target_market_gap(
            source_peak_views=300_000,
            source_median_views=40_000,
            target_lang="ja",
            target_query="なぜ 崩壊 経済 解説",
            target_candidates=[{"id": "x2", "channel": "LocalEcon", "view_count": 15_000}],
            source_audio_langs=["en"],
            genre="economy_business",
        )
        self.assertTrue(false_vac["false_vacuum_risk"])
        self.assertEqual(false_vac["verdict"], "FALSE_VACUUM_LOW_FIT")
        self.assertFalse(true_fit["false_vacuum_risk"])
        self.assertEqual(true_fit["audience_fit_tier"], "HIGH_FIT")
        self.assertGreater(true_fit["arbitrage_score"], false_vac["arbitrage_score"] + 30.0)

    def test_channel_baseline_recovers_missing_follower_count(self) -> None:
        """yt-dlp channel tabs intermittently omit channel_follower_count; subs=0 must not
        be cached (it silently bypasses --max-subs) and stale subs=0 rows must self-heal."""
        tab_info = {
            "title": "PaddyDenning",
            "channel_follower_count": None,
            "entries": [{"id": f"vid{i:08d}", "title": "t", "view_count": v, "duration": 600}
                        for i, v in enumerate([1000, 3800, 999, 468, 1100])],
        }

        class FakeYDL:
            calls = 0

            def __init__(self, opts):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                FakeYDL.calls += 1
                return tab_info

        deep_calls: list[str] = []

        def fake_deep(vid: str) -> dict:
            deep_calls.append(vid)
            return {"channel_follower_count": 632}

        orig_ydl, orig_deep = nas.yt_dlp.YoutubeDL, nas.inspect_video_deep
        nas.yt_dlp.YoutubeDL, nas.inspect_video_deep = FakeYDL, fake_deep
        try:
            with tempfile.TemporaryDirectory() as tmp:
                conn = nas.init_db(Path(tmp) / "b.db")
                try:
                    url = "https://www.youtube.com/channel/UCiie9CDwJqFSuI3aFWNxoNQ"
                    base = nas.fetch_channel_baseline(conn, url)
                    self.assertEqual(base["subs"], 632)
                    self.assertEqual(base["median_views"], 1000)
                    self.assertEqual(deep_calls, ["vid00000000"])

                    # Healthy row is served from cache.
                    self.assertTrue(nas.fetch_channel_baseline(conn, url).get("from_cache"))

                    # Legacy poisoned row (subs=0, real median) is refetched, not served.
                    conn.execute("UPDATE channel_baselines SET subs = 0")
                    conn.commit()
                    calls_before = FakeYDL.calls
                    healed = nas.fetch_channel_baseline(conn, url)
                    self.assertFalse(healed.get("from_cache"))
                    self.assertEqual(FakeYDL.calls, calls_before + 1)
                    self.assertEqual(healed["subs"], 632)
                finally:
                    conn.close()
        finally:
            nas.yt_dlp.YoutubeDL, nas.inspect_video_deep = orig_ydl, orig_deep


if __name__ == "__main__":
    unittest.main()
