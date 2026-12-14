import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from companion_kit import (  # noqa: E402
    audit_companion_posts,
    audit_episode_companion_kit,
    compute_x_weighted_length,
    scaffold_companion_short_draft,
    write_social_posts_package,
)
from studio_pipeline import validate_all_configs  # noqa: E402


class TestCompanionKit(unittest.TestCase):
    def test_all_channel_configs_have_valid_companion_kit(self) -> None:
        rep = validate_all_configs(check_skills=True)
        self.assertTrue(rep["passed"], msg=f"Config validation failed: {rep['errors']}")

    def test_poll_option_65_char_limit_and_angle_bracket_block(self) -> None:
        bad = {
            "youtube_community_text": "Bài test có dấu -> không hợp lệ",
            "youtube_community_poll": {
                "question": "Câu hỏi hợp lệ?",
                "options": [
                    "Lựa chọn ngắn hợp lệ",
                    "Lựa chọn này cố tình viết quá sáu mươi lăm ký tự để kiểm tra cổng chặn của YouTube Studio",
                ],
            },
        }
        res = audit_companion_posts(bad, required_platforms=["youtube_community_text", "youtube_community_poll"])
        self.assertFalse(res["passed"])
        joined = "\n".join(res["errors"])
        self.assertIn("youtube_community_text", joined)
        self.assertIn("65 ký tự", joined)

    def test_x_weighted_length_cjk_vs_latin(self) -> None:
        # 141 Japanese characters = 282 weighted > 280
        ja_too_long = "あ" * 141
        self.assertEqual(compute_x_weighted_length(ja_too_long), 282)
        res = audit_companion_posts(
            {"x_post": ja_too_long},
            required_platforms=["x_post"],
        )
        self.assertFalse(res["passed"])

        # Polish text of 220 chars = 220 weighted <= 280
        pl_ok = "Zażółć gęślą jaźń — oszczędzanie 1 500 zł rocznie. " * 4
        self.assertLessEqual(compute_x_weighted_length(pl_ok), 280)
        res_pl = audit_companion_posts({"x_post": pl_ok}, required_platforms=["x_post"])
        self.assertTrue(res_pl["passed"])

    def test_write_social_posts_and_scaffold_short_and_sleep_safe_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "ep01_demo"
            (ep / "sources" / "source_01").mkdir(parents=True)
            (ep / "sources" / "source_01" / "raw_video.mp4").write_bytes(b"00")
            (ep / "final_long_16x9.mp4").write_bytes(b"00")

            plan = {
                "project_name": "ep01_demo",
                "channel_id": "rozsadny_portfel_pl",
                "target_market": "pl",
                "language": "pl",
                "video_format": "long_16x9",
                "title_options": [
                    "Dlaczego rachunki rosną, mimo że w domu oszczędzasz?",
                    "7 cichych pożeraczy prądu w polskim mieszkaniu",
                    "Ukryte opłaty na fakturze za prąd i ogrzewanie",
                ],
                "caption": "Poznaj 7 prostych korekt, które zatrzymują od 800 do 1 500 zł rocznie w domowym budżecie.",
                "pinned_comment": "Który rachunek zaskoczył Was najbardziej w tym sezonie?",
                "hashtags": ["RozsądnyPortfel", "RachunkiZaPrąd", "Oszczędzanie"],
            }
            plan_path = ep / "script_plan.json"
            plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            # Before writing social_posts or short: required channel should flag both
            aud_before = audit_episode_companion_kit(ep, channel_id="rozsadny_portfel_pl")
            self.assertFalse(aud_before["passed"])
            self.assertEqual(len(aud_before["missing_required"]), 2)

            # Write social_posts.md
            wp_res = write_social_posts_package(plan, ep)
            self.assertTrue(wp_res["passed"])
            self.assertTrue((ep / "social_posts.md").is_file())

            # Sleep-safe channel (kosmos_nauka_pl & kosmos_wissen_de) passes with ONLY social_posts.md (no short MP4 needed)
            aud_sleep = audit_episode_companion_kit(ep, channel_id="kosmos_nauka_pl")
            self.assertTrue(aud_sleep["passed"])

            aud_de_sleep = audit_episode_companion_kit(ep, channel_id="kosmos_wissen_de")
            self.assertTrue(aud_de_sleep["passed"])

            de_plan = {
                "channel_id": "kosmos_wissen_de",
                "target_market": "de",
                "language": "de",
                "video_format": "long_16x9",
                "title_options": [
                    "Warum ein Schwarzes Loch die Zeit am Rand dehnt",
                    "Das Webb-Teleskop blickt in die Stille des Alls",
                ],
                "caption": "Eine ruhige Reise an den Rand des Ereignishorizonts mit Daten von NASA und ESA.",
                "pinned_comment": "Welchen Teil des Universums sollen wir als Nächstes erkunden?",
                "hashtags": ["WeltraumDoku", "Kosmologie", "ZumEinschlafen"],
            }
            de_ep = Path(tmp) / "de_ep01"
            de_ep.mkdir()
            de_posts = write_social_posts_package(de_plan, de_ep)
            self.assertTrue(de_posts["passed"])
            self.assertIn("Neue Folge auf dem Kanal:", (de_ep / "social_posts.md").read_text(encoding="utf-8"))

            # Scaffold companion short
            sc_res = scaffold_companion_short_draft(plan_path)
            short_draft = Path(sc_res["draft_path"])
            self.assertTrue(short_draft.is_file())
            sd = json.loads(short_draft.read_text(encoding="utf-8"))
            self.assertEqual(sd["video_format"], "short_9x16")
            self.assertIn("../sources/source_01/raw_video.mp4", sd["available_episode_sources_hint"])


if __name__ == "__main__":
    unittest.main()
