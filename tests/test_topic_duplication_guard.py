"""Unit tests for multi-stage Topic Duplication Guard (check-topic, gate-draft, compliance_guard)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import channel_manager  # noqa: E402
import compliance_guard  # noqa: E402


class TestTopicDuplicationGuard(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self._tmp.name)
        self.orig_get_paths = channel_manager.get_active_channel_Paths
        self.orig_runs_dir = channel_manager.RUNS_DIR
        self.orig_data_dir = channel_manager.DATA_DIR

        self.tmp_data = self.tmp_path / "data"
        self.tmp_runs = self.tmp_path / "runs"
        self.tmp_data.mkdir(parents=True, exist_ok=True)
        self.tmp_runs.mkdir(parents=True, exist_ok=True)

        channel_manager.RUNS_DIR = self.tmp_runs
        channel_manager.DATA_DIR = self.tmp_data

        def _fake_paths(cid: str = "") -> tuple[Path, Path]:
            eff = cid or "goc_nhin_vu"
            cfg_p, _ = self.orig_get_paths(eff)
            return cfg_p, self.tmp_data / f"{eff}.db"

        channel_manager.get_active_channel_Paths = _fake_paths

        conn = channel_manager.get_conn("goc_nhin_vu")
        try:
            conn.execute(
                """
                INSERT INTO productions (
                    run_slug, pillar, project_name, duration_sec,
                    publish_status, created_at, title, hook_banner
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ep01_kodak_digital_camera",
                    "kinh_te_co_che",
                    "Kodak Digital Camera Collapse",
                    620.0,
                    "published",
                    "2026-12-01T00:00:00Z",
                    "Tại sao Kodak tự tay khai tử máy ảnh số và sụp đổ",
                    "Kẻ phát minh ra máy ảnh số lại chết vì chính nó",
                ),
            )
            conn.execute(
                """
                INSERT INTO productions (
                    run_slug, pillar, project_name, duration_sec,
                    publish_status, created_at, title, hook_banner
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ep02_hormuz_oil_chokepoint",
                    "kinh_te_co_che",
                    "Hormuz Oil Chokepoint",
                    580.0,
                    "draft_ready",
                    "2026-12-05T00:00:00Z",
                    "Eo biển Hormuz và điểm nghẽn dầu mỏ toàn cầu",
                    "20% lượng dầu thế giới đi qua một hành lang hẹp",
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self) -> None:
        channel_manager.get_active_channel_Paths = self.orig_get_paths
        channel_manager.RUNS_DIR = self.orig_runs_dir
        channel_manager.DATA_DIR = self.orig_data_dir
        self._tmp.cleanup()

    def test_blocks_paraphrased_duplicate_topic(self) -> None:
        res = channel_manager.audit_topic_for_channel(
            "goc_nhin_vu",
            topic="Vì sao Kodak phát minh máy ảnh số nhưng vẫn phá sản",
            candidate_slug="ep03_kodak_bankruptcy",
        )
        self.assertFalse(res["accepted"])
        self.assertEqual(res["status"], "BLOCKED_DUPLICATE")
        self.assertTrue(res["duplicate_matches"])

    def test_blocks_slug_collision_even_with_reworded_title(self) -> None:
        res = channel_manager.audit_topic_for_channel(
            "goc_nhin_vu",
            topic="Bí ẩn phía sau hành lang năng lượng Trung Đông",
            candidate_slug="ep09_hormuz_oil_route",
        )
        self.assertFalse(res["accepted"])
        self.assertEqual(res["status"], "BLOCKED_DUPLICATE")

    def test_blocks_specific_entity_collision_unless_distinct_angle_declared(self) -> None:
        blocked = channel_manager.audit_topic_for_channel(
            "goc_nhin_vu",
            topic="Kodak mất toàn bộ thị phần phim ảnh như thế nào",
            thesis="Phân tích sai lầm máy ảnh và phim của Kodak",
            candidate_slug="ep04_kodak_film_loss",
        )
        self.assertFalse(blocked["accepted"])
        self.assertEqual(blocked["status"], "BLOCKED_DUPLICATE")

        allowed = channel_manager.audit_topic_for_channel(
            "goc_nhin_vu",
            topic="Kodak chuyển mình sang ngành hóa chất dược phẩm năm 2026",
            thesis="Mô hình kinh doanh mới của Kodak trong lĩnh vực dược phẩm chuyên dụng",
            candidate_slug="ep04_kodak_pharma_pivot",
            distinct_angle_justification="Tập mới phân tích mô hình chuyển đổi sang hóa chất dược phẩm năm 2026, không lặp lại lịch sử phá sản phim ảnh.",
        )
        self.assertTrue(allowed["accepted"], msg=f"Unexpected block: {allowed}")

    def test_excludes_self_slug_and_blocks_other_uncommitted_draft(self) -> None:
        draft_dir = self.tmp_runs / "goc_nhin_vu" / "ep05_tsmc_water_crisis" / "long"
        draft_dir.mkdir(parents=True, exist_ok=True)
        draft_plan = {
            "channel_id": "goc_nhin_vu",
            "title": "Nghịch lý nước siêu tinh khiết của TSMC tại Đài Loan",
            "title_options": ["Tại sao TSMC tốn hàng triệu lít nước siêu tinh khiết mỗi ngày"],
            "episode_slug": "ep05_tsmc_water_crisis",
        }
        (draft_dir / "script_draft.json").write_text(json.dumps(draft_plan, ensure_ascii=False), encoding="utf-8")

        # Auditing the same episode must NOT self-collide
        self_res = channel_manager.audit_plan_topic_duplication(
            "goc_nhin_vu", draft_plan, run_slug="ep05_tsmc_water_crisis"
        )
        self.assertTrue(self_res["accepted"], msg=f"Self-collision should not happen: {self_res}")

        # Another episode targeting the same topic MUST be blocked
        other_plan = {
            "channel_id": "goc_nhin_vu",
            "title": "Vì sao TSMC cần lượng nước siêu tinh khiết khổng lồ ở Đài Loan",
            "episode_slug": "ep06_tsmc_water_shortage",
        }
        other_res = channel_manager.audit_plan_topic_duplication(
            "goc_nhin_vu", other_plan, run_slug="ep06_tsmc_water_shortage"
        )
        self.assertFalse(other_res["accepted"])
        self.assertEqual(other_res["status"], "BLOCKED_DUPLICATE")

    def test_allows_distinct_topic_sharing_only_broad_macro_terms(self) -> None:
        res = channel_manager.audit_topic_for_channel(
            "goc_nhin_vu",
            topic="Cơ chế định giá tàu container toàn cầu sau năm 2025",
            thesis="Phân tích cước vận tải biển và hợp đồng dài hạn giữa các hãng tàu",
            candidate_slug="ep07_container_shipping_rates",
        )
        self.assertTrue(res["accepted"], msg=f"False positive on distinct topic: {res}")

    def test_compliance_guard_blocks_duplicate_script_plan(self) -> None:
        ep_dir = self.tmp_runs / "goc_nhin_vu" / "ep08_kodak_repeat"
        ep_dir.mkdir(parents=True, exist_ok=True)
        plan_path = ep_dir / "script_plan.json"
        plan = {
            "channel_id": "goc_nhin_vu",
            "target_market": "vi",
            "video_format": "long_16x9",
            "episode_slug": "ep08_kodak_repeat",
            "title": "Tại sao Kodak phát minh máy ảnh số rồi vẫn sụp đổ",
            "title_options": [
                "Tại sao Kodak phát minh máy ảnh số rồi vẫn sụp đổ",
                "Cú sụp đổ của Kodak từ chiếc máy ảnh số đầu tiên",
                "Kodak tự khai tử đế chế phim ảnh như thế nào",
            ],
            "narration_text": "Năm 1975 kỹ sư của Kodak tạo ra máy ảnh số nhưng ban lãnh đạo đã cất nó vào tủ.",
            "scenes": [],
        }
        plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

        rep = compliance_guard.audit_script_plan(plan_path)
        dup_checks = [c for c in rep["checks"] if "Topic Duplication Guard" in c["rule"]]
        self.assertEqual(len(dup_checks), 1)
        self.assertFalse(dup_checks[0]["passed"])
        self.assertTrue(any("Topic Duplication Guard" in v for v in rep["hard_violations"]))

    def test_companion_short_does_not_self_collide_with_long_or_short_record(self) -> None:
        conn = channel_manager.get_conn("goc_nhin_vu")
        try:
            conn.execute(
                """
                INSERT INTO productions (
                    run_slug, pillar, project_name, duration_sec,
                    publish_status, created_at, title, hook_banner
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ep01_kodak_digital_camera__short",
                    "kinh_te_co_che",
                    "ep01_kodak_digital_camera__short",
                    52.0,
                    "draft_ready",
                    "2026-12-02T00:00:00Z",
                    "Tại sao Kodak tự tay khai tử máy ảnh số trong 60 giây",
                    "Kẻ phát minh ra máy ảnh số lại chết vì chính nó",
                ),
            )
            conn.execute(
                """
                INSERT INTO productions (
                    run_slug, pillar, project_name, duration_sec,
                    publish_status, created_at, title, hook_banner
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ep01_kodak_digital_camera__short_01_quiz",
                    "kinh_te_co_che",
                    "ep01_kodak_digital_camera_short_01_quiz",
                    44.0,
                    "draft_ready",
                    "2026-12-02T01:00:00Z",
                    "Kodak phát minh máy ảnh số năm 1975 nhưng lại giấu đi?",
                    "Cú tự sát chiến lược của Kodak",
                ),
            )
            conn.commit()
        finally:
            conn.close()

        short_plan = {
            "channel_id": "goc_nhin_vu",
            "video_format": "short_9x16",
            "episode_id": "ep01_kodak_digital_camera_short_02_kisoku",
            "companion_of_episode": "ep01_kodak_digital_camera",
            "title": "Tại sao Kodak tự tay khai tử máy ảnh số trong 60 giây",
        }
        res = channel_manager.audit_plan_topic_duplication(
            "goc_nhin_vu", short_plan, run_slug="ep01_kodak_digital_camera"
        )
        self.assertTrue(res["accepted"], msg=f"Companion short should not collide with its own episode: {res}")


if __name__ == "__main__":
    unittest.main()
