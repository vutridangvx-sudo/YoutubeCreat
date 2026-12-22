from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import publish_coordinator as pc
import story_package_adapter as spa


class TestPublishCoordinatorSeam(unittest.TestCase):
    def _make_plan(self, root: Path, qa_text: str | None = None) -> Path:
        plan_p = root / "script_plan.json"
        plan_p.write_text(json.dumps({"channel_id": "goc_nhin_vu", "video_format": "long_16x9"}), encoding="utf-8")
        if qa_text is not None:
            (root / "qa_report.json").write_text(qa_text, encoding="utf-8")
        return plan_p

    def test_qa_corrupt_and_failed_blocked_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_bad_json = self._make_plan(Path(tmp), "{corrupt")
            coord = pc.PublishCoordinator(primary=pc.FakeUploadAdapter("youtube_api"))
            with self.assertRaises(RuntimeError):
                coord.publish_episode(plan_bad_json, channel_id="goc_nhin_vu", stream_type="long")

            plan_fail = self._make_plan(Path(tmp), json.dumps({"passed": False}))
            with self.assertRaises(RuntimeError):
                coord.publish_episode(plan_fail, channel_id="goc_nhin_vu", stream_type="long")

    def test_approval_gate_short_circuits_before_transport(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = self._make_plan(Path(tmp), json.dumps({"passed": True}))
            primary = pc.FakeUploadAdapter("youtube_api")
            coord = pc.PublishCoordinator(
                primary=primary,
                approval_checker=lambda _p, _d: {"upload_allowed": False, "state": "pending", "reasons": ["awaiting"]},
            )
            res = coord.publish_episode(plan_p, channel_id="hokai_keizai_jp", stream_type="long")
            self.assertEqual(res["status"], "awaiting_approval")
            self.assertEqual(primary.calls, [])

    def test_quota_exceeded_falls_back_to_cdp_adapter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = self._make_plan(Path(tmp), json.dumps({"passed": True}))
            primary = pc.FakeUploadAdapter("youtube_api", ready=True, error=RuntimeError("quotaExceeded: daily limit"))
            fallback = pc.FakeUploadAdapter("playwright_cdp", ready=True, response={"status": "uploaded", "youtube_url": "https://youtu.be/CDP99999999"})
            coord = pc.PublishCoordinator(primary=primary, fallback=fallback)
            res = coord.publish_episode(plan_p, channel_id="hokai_keizai_jp", stream_type="long")
            self.assertTrue(res["ok"])
            self.assertEqual(res["upload_method"], "playwright_cdp")
            self.assertEqual(res["fallback_reason"], "api_quota_exceeded")
            self.assertEqual(len(primary.calls), 1)
            self.assertEqual(len(fallback.calls), 1)

    def test_non_quota_error_does_not_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            plan_p = self._make_plan(Path(tmp), json.dumps({"passed": True}))
            primary = pc.FakeUploadAdapter("youtube_api", ready=True, error=RuntimeError("WrongChannelError"))
            fallback = pc.FakeUploadAdapter("playwright_cdp", ready=True)
            coord = pc.PublishCoordinator(primary=primary, fallback=fallback)
            with self.assertRaises(RuntimeError):
                coord.publish_episode(plan_p, channel_id="hokai_keizai_jp", stream_type="long")
            self.assertEqual(fallback.calls, [])

    def test_story_package_adapter_auto_converts_chapters(self) -> None:
        pkg = {
            "story_id": "s_auto",
            "content_type": "original_fiction",
            "originality_declaration": {"real_entity_check": "verified_fictional"},
            "youtube_metadata": {"title_options": [{"title_ja": "自動変換テスト"}], "description_ja": "説明"},
            "chapters": [
                {
                    "chapter_number": 1,
                    "chapter_title_ja": "第一章",
                    "narration_ja": "一段目。\n\n二段目。",
                    "illustration_prompts": [{"scene_id": "ch1_sc1", "prompt_en": "warm wooden room"}],
                }
            ],
        }
        out, warns = spa.convert_package(pkg)
        self.assertEqual(len(out["scenes"]), 1)
        self.assertEqual(out["title_options"], ["自動変換テスト"])
        self.assertEqual(warns, [])


if __name__ == "__main__":
    unittest.main()
