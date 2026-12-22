from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ctr_title_refresher import (  # noqa: E402
    ensure_ctr_refresh_schema,
    evaluate_video_ctr_decision,
    get_episode_experiment_history,
    run_ctr_title_refresh_cycle,
    select_best_untried_title_variant,
    validate_and_score_candidate_title,
)
from youtube_analytics_ro import get_db as get_analytics_db, upsert_video_analytics  # noqa: E402
from youtube_publisher import get_publish_db, upsert_channel_binding, upsert_publication_record  # noqa: E402


class CtrTitleRefresherTests(unittest.TestCase):
    def setUp(self) -> None:
        self.now_utc = dt.datetime(2026, 12, 19, 4, 0, 0, tzinfo=dt.timezone.utc)

    def test_validate_candidate_title_blocks_policy_and_language_leaks(self) -> None:
        # 1. Blocks Vietnamese leak on Japanese channel
        bad_ja = validate_and_score_candidate_title(
            "なぜ日本の企業は sụp đổ なのか？",
            expected_lang="ja",
            thumb_core_text="73% 大赤字",
            existing_other_titles_norm=set(),
        )
        self.assertFalse(bad_ja["valid"])
        self.assertTrue(any("lang_purity" in r for r in bad_ja["reasons"]))

        # 2. Blocks NĐ 147/2024 press impersonation on Vietnamese channel
        bad_nd147 = validate_and_score_candidate_title(
            "Bản tin thời sự nóng: Cái bẫy nợ ẩn khiến chuỗi bán lẻ sụp đổ",
            expected_lang="vi",
            thumb_core_text="73% MẤT TRẮNG",
            existing_other_titles_norm=set(),
        )
        self.assertFalse(bad_nd147["valid"])
        self.assertIn("contains_nd147_press_impersonation_term", bad_nd147["reasons"])

        # 3. Blocks high thumbnail overlap (>= 0.45)
        bad_overlap = validate_and_score_candidate_title(
            "73% mất trắng tài sản ngầm",
            expected_lang="vi",
            thumb_core_text="73% mất trắng tài sản",
            existing_other_titles_norm=set(),
        )
        self.assertFalse(bad_overlap["valid"])
        self.assertTrue(any("high_thumbnail_overlap" in r for r in bad_overlap["reasons"]))

        # 4. Accepts clean, complementary high-CTR title
        good_vi = validate_and_score_candidate_title(
            "Vì sao 4 chuỗi bán lẻ lớn đồng loạt gãy dòng tiền dù doanh thu kỷ lục?",
            expected_lang="vi",
            thumb_core_text="73% LỖ NGẦM",
            existing_other_titles_norm=set(),
        )
        self.assertTrue(good_vi["valid"])
        self.assertLess(good_vi["overlap"], 0.35)
        self.assertGreaterEqual(good_vi["score"], 75.0)

    def test_select_best_untried_variant_skips_tried_and_ranks_best(self) -> None:
        payload = {
            "selected_title_index": 0,
            "selected_title": "Chuỗi bán lẻ mở rộng ồ ạt và bài toán chi phí mặt bằng",
            "language": "vi",
            "title_options": [
                "Chuỗi bán lẻ mở rộng ồ ạt và bài toán chi phí mặt bằng",
                "Tổng quan về mô hình thuê mặt bằng góc phố của các chuỗi F&B Việt Nam",
                "Vì sao mở 200 cửa hàng lại chính là cái bẫy đốt sạch dòng tiền nhanh nhất?",
            ],
        }
        plan_data = {"thumbnail": {"highlight_metric": "73%", "headline": "LỖ NGẦM"}}
        picked = select_best_untried_title_variant(
            payload,
            live_title=payload["selected_title"],
            history=[],
            existing_other_titles_norm=set(),
            plan_data=plan_data,
        )
        self.assertIsNotNone(picked)
        assert picked is not None
        # Option #2 (index 2) beats boring opener option #1 (index 1)
        self.assertEqual(picked["index"], 2)
        self.assertIn("cái bẫy", picked["title"].lower())

    def test_decision_engine_guards_age_impressions_retention_cooldown_and_revert(self) -> None:
        next_var = {
            "index": 1,
            "title": "Vì sao doanh thu tăng gấp 3 nhưng két tiền mặt vẫn bốc hơi sạch?",
            "score": 88.0,
            "overlap": 0.0,
        }

        # 1. Too young (< 48h) -> skip
        d_young = evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu/ep01/long",
            channel_id="goc_nhin_vu",
            video_id="vid11111111",
            age_hours=24.0,
            live_title="Title A",
            current_title_index=0,
            impressions=800,
            ctr_pct=2.1,
            avg_view_pct=44.0,
            views=50,
            channel_median_views=500.0,
            channel_cohort_size=5,
            history=[],
            next_variant=next_var,
            now_utc=self.now_utc,
        )
        self.assertEqual(d_young["action"], "skip")

        # 2. Poor retention (< 28%) -> skip (content problem, don't churn packaging)
        d_low_ret = evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu/ep01/long",
            channel_id="goc_nhin_vu",
            video_id="vid11111111",
            age_hours=60.0,
            live_title="Title A",
            current_title_index=0,
            impressions=900,
            ctr_pct=2.2,
            avg_view_pct=19.5,
            views=40,
            channel_median_views=500.0,
            channel_cohort_size=5,
            history=[],
            next_variant=next_var,
            now_utc=self.now_utc,
        )
        self.assertEqual(d_low_ret["action"], "skip")

        # 3. Healthy retention (45%) + >= 250 impressions + low CTR (2.4%) at 56h -> ROTATE!
        d_rot = evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu/ep01/long",
            channel_id="goc_nhin_vu",
            video_id="vid11111111",
            age_hours=56.0,
            live_title="Title A",
            current_title_index=0,
            impressions=950,
            ctr_pct=2.4,
            avg_view_pct=45.0,
            views=42,
            channel_median_views=500.0,
            channel_cohort_size=5,
            history=[],
            next_variant=next_var,
            now_utc=self.now_utc,
        )
        self.assertEqual(d_rot["action"], "rotate")
        self.assertEqual(d_rot["target_index"], 1)

        # 4. Active experiment inside 72h cooldown -> cooldown_wait
        active_hist = [
            {
                "id": 7,
                "previous_title_index": 0,
                "new_title_index": 1,
                "previous_title": "Title A",
                "new_title": next_var["title"],
                "baseline_impressions": 950,
                "baseline_ctr_pct": 2.4,
                "outcome_status": "active_experiment",
                "rotated_at": (self.now_utc - dt.timedelta(hours=30)).isoformat(),
            }
        ]
        d_cool = evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu/ep01/long",
            channel_id="goc_nhin_vu",
            video_id="vid11111111",
            age_hours=86.0,
            live_title=next_var["title"],
            current_title_index=1,
            impressions=1400,
            ctr_pct=2.5,
            avg_view_pct=45.0,
            views=60,
            channel_median_views=500.0,
            channel_cohort_size=5,
            history=active_hist,
            next_variant=None,
            now_utc=self.now_utc,
        )
        self.assertEqual(d_cool["action"], "cooldown_wait")

        # 5. After 75h cooldown, no more variants left, CTR dropped from 3.1% -> 1.9% -> auto REVERT
        worse_hist = [
            {
                "id": 8,
                "previous_title_index": 0,
                "new_title_index": 1,
                "previous_title": "Title A Original Better",
                "new_title": "Title B Worse",
                "baseline_impressions": 600,
                "baseline_ctr_pct": 3.1,
                "outcome_status": "active_experiment",
                "rotated_at": (self.now_utc - dt.timedelta(hours=78)).isoformat(),
            }
        ]
        d_rev = evaluate_video_ctr_decision(
            episode_key="goc_nhin_vu/ep01/long",
            channel_id="goc_nhin_vu",
            video_id="vid11111111",
            age_hours=134.0,
            live_title="Title B Worse",
            current_title_index=1,
            impressions=1100,
            ctr_pct=1.9,
            avg_view_pct=43.0,
            views=55,
            channel_median_views=500.0,
            channel_cohort_size=5,
            history=worse_hist,
            next_variant=None,
            now_utc=self.now_utc,
            max_rotations_per_video=1,
        )
        self.assertEqual(d_rev["action"], "revert")
        self.assertEqual(d_rev["target_index"], 0)
        self.assertEqual(d_rev["target_title"], "Title A Original Better")

    def test_end_to_end_cycle_rotates_via_oauth_and_persists_experiment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            pub_db = tdir / "publish_hub.db"
            metrics_db = tdir / "view_metrics.db"
            ep_dir = tdir / "runs" / "goc_nhin_vu" / "ep_test_ctr" / "long"
            ep_dir.mkdir(parents=True, exist_ok=True)
            plan_path = ep_dir / "script_plan.json"
            plan_data = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "language": "vi",
                "title": "Chuỗi bán lẻ mở rộng ồ ạt và áp lực chi phí mặt bằng đắt đỏ",
                "title_options": [
                    "Chuỗi bán lẻ mở rộng ồ ạt và áp lực chi phí mặt bằng đắt đỏ",
                    "Vì sao mở 200 cửa hàng lại là cái bẫy đốt sạch dòng tiền nhanh nhất?",
                    "Nghịch lý chuỗi F&B: Doanh thu trăm tỷ nhưng két tiền mặt vẫn cạn đáy",
                ],
                "thumbnail": {
                    "kicker": "F&B VIỆT NAM",
                    "highlight_metric": "73%",
                    "headline": "LỖ NGẦM",
                    "subline": "",
                },
                "video_description": "00:00 Mở đầu\n01:00 Cơ chế\n03:00 Kết luận",
                "youtube_tags": ["kinh te", "chuoi ban le", "dong tien"],
            }
            plan_path.write_text(json.dumps(plan_data, ensure_ascii=False), encoding="utf-8")

            ep_key = "goc_nhin_vu/ep_test_ctr/long"
            vid = "AbCdEf12345"
            pub_at_iso = (self.now_utc - dt.timedelta(hours=60)).isoformat()

            uc_id = "UC_TEST_GOCNHINVU_012345"
            con = get_publish_db(pub_db)
            try:
                ensure_ctr_refresh_schema(con)
                upsert_channel_binding(
                    con,
                    "goc_nhin_vu",
                    {
                        "operational_status": "active",
                        "bound_yt_channel_id": uc_id,
                    },
                )
                upsert_publication_record(
                    con,
                    episode_key=ep_key,
                    channel_id="goc_nhin_vu",
                    episode_slug="ep_test_ctr",
                    stream_type="long",
                    updates={
                        "publish_status": "published",
                        "selected_title_index": 0,
                        "privacy_mode": "public",
                        "youtube_video_id": vid,
                        "youtube_url": f"https://youtu.be/{vid}",
                        "uploaded_yt_channel_id": uc_id,
                        "uploaded_at": pub_at_iso,
                    },
                )
            finally:
                con.close()

            acon = get_analytics_db(metrics_db)
            try:
                upsert_video_analytics(
                    acon,
                    video_key=f"yt:{vid}",
                    channel_id="goc_nhin_vu",
                    impressions=1200,
                    ctr_pct=2.3,
                    avg_view_pct=46.5,
                    source="csv",
                )
                acon.commit()
            finally:
                acon.close()

            fake_overview = [
                {
                    "channel_id": "goc_nhin_vu",
                    "binding": {"operational_status": "active", "bound_yt_channel_id": uc_id},
                    "oauth": {"authorized": True},
                }
            ]
            fake_ep_payload = {
                "episode_key": ep_key,
                "channel_id": "goc_nhin_vu",
                "episode_slug": "ep_test_ctr",
                "stream_type": "long",
                "plan_path": str(plan_path),
                "language": "vi",
                "selected_title_index": 0,
                "selected_title": plan_data["title_options"][0],
                "title_options": plan_data["title_options"],
                "publication": {"publish_status": "published", "youtube_video_id": vid},
            }
            fake_live_batch = {
                vid: {
                    "video_id": vid,
                    "yt_channel_id": uc_id,
                    "live_title": plan_data["title_options"][0],
                    "published_at": pub_at_iso,
                    "privacy_status": "public",
                    "views": 65,
                }
            }

            with (
                patch("ctr_title_refresher.build_channels_overview", return_value=fake_overview),
                patch("ctr_title_refresher.scan_all_episodes", return_value=[fake_ep_payload]),
                patch("ctr_title_refresher._fetch_live_videos_batch_oauth", return_value=fake_live_batch),
                patch(
                    "ctr_title_refresher.update_youtube_video_title_oauth",
                    return_value={
                        "ok": True,
                        "method": "youtube_api",
                        "channel_id": "goc_nhin_vu",
                        "youtube_video_id": vid,
                        "previous_title": plan_data["title_options"][0],
                        "new_title": plan_data["title_options"][1],
                    },
                ) as mock_upd,
            ):
                rep = run_ctr_title_refresh_cycle(
                    channel_filter="goc_nhin_vu",
                    db_path=pub_db,
                    view_metrics_db=metrics_db,
                    growth_dir=tdir / "empty_growth",
                    now_utc=self.now_utc,
                )
                self.assertTrue(rep["ok"])
                self.assertEqual(rep["rotated_count"], 1)
                mock_upd.assert_called_once()

                # Verify DB recorded experiment & updated selected_title_index
                con = get_publish_db(pub_db)
                try:
                    hist = get_episode_experiment_history(con, ep_key)
                    self.assertEqual(len(hist), 1)
                    self.assertEqual(hist[0]["outcome_status"], "active_experiment")
                    self.assertIn(hist[0]["new_title_index"], (1, 2))
                    row = con.execute(
                        "SELECT selected_title_index FROM episode_publications WHERE episode_key = ?",
                        (ep_key,),
                    ).fetchone()
                    self.assertEqual(int(row["selected_title_index"]), hist[0]["new_title_index"])
                finally:
                    con.close()

                # Immediate second run 2 hours later MUST wait in 72h cooldown (0 rotations)
                rep_second = run_ctr_title_refresh_cycle(
                    channel_filter="goc_nhin_vu",
                    db_path=pub_db,
                    view_metrics_db=metrics_db,
                    growth_dir=tdir / "empty_growth",
                    now_utc=self.now_utc + dt.timedelta(hours=2),
                )
                self.assertEqual(rep_second["rotated_count"], 0)
                self.assertEqual(rep_second["items"][0]["decision"]["action"], "cooldown_wait")


if __name__ == "__main__":
    unittest.main()
