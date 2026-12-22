import copy
import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from fiction_guard import (  # noqa: E402
    DEFAULT_FICTION_DISCLAIMER_JA,
    audit_original_fiction,
    find_banned_image_terms,
    is_original_fiction,
)

FICTION_DNA = {"channel_id": "story_test", "story_production_profile": {"content_type": "original_fiction"}}
FACT_DNA = {"channel_id": "fact_test"}

STYLE_PREFIX = (
    "Warm semi-realistic Japanese TV drama illustration, soft cinematic lighting, "
    "absolutely no text, no letters, no kanji, no speech bubbles, no watermark"
)


def _good_plan() -> dict:
    return {
        "channel_id": "story_test",
        "content_type": "original_fiction",
        "characters": [
            {"id": "char_yoshio", "visual_anchor_en": "a dignified 68-year-old craftsman with silver-gray hair"},
        ],
        "scenes": [
            {
                "scene_id": "ch1_sc1",
                "characters_present": ["char_yoshio"],
                "image_prompt_en": STYLE_PREFIX + ", an old metal workshop at dusk with a worn texture",
            }
        ],
        "thumbnail": {"background_prompt_en": "two men facing each other in a small office, no text"},
        "originality_declaration": {
            "content_type": "original_fiction",
            "unique_details": ["金型の刻印", "先代の手帳", "雨の日の約束"],
            "real_entity_check": "verified_fictional",
        },
        "source_disclaimer": DEFAULT_FICTION_DISCLAIMER_JA,
        "ai_disclosure": {"has_realistic_synthetic_media": True},
    }


class TestFictionGuard(unittest.TestCase):
    def test_good_plan_passes(self):
        res = audit_original_fiction(_good_plan(), FICTION_DNA)
        self.assertTrue(res["applies"])
        self.assertEqual(res["errors"], [])

    def test_fact_channel_ignores_plan_without_claim(self):
        res = audit_original_fiction({"channel_id": "fact_test"}, FACT_DNA)
        self.assertFalse(res["applies"])
        self.assertTrue(res["passed"])

    def test_fact_channel_cannot_claim_fiction(self):
        res = audit_original_fiction(_good_plan(), FACT_DNA)
        self.assertFalse(res["applies"])
        self.assertTrue(any("FICTION-CHANNEL-MISMATCH" in e for e in res["errors"]))

    def test_declaration_needs_three_distinct_details(self):
        plan = _good_plan()
        plan["originality_declaration"]["unique_details"] = ["金型の刻印", "金型の刻印", ""]
        res = audit_original_fiction(plan, FICTION_DNA)
        self.assertTrue(any("unique_details" in e for e in res["errors"]))

    def test_real_entity_check_required(self):
        plan = _good_plan()
        plan["originality_declaration"]["real_entity_check"] = ""
        res = audit_original_fiction(plan, FICTION_DNA)
        self.assertTrue(any("real_entity_check" in e for e in res["errors"]))

    def test_affirmative_text_in_image_prompt_blocked(self):
        plan = _good_plan()
        plan["scenes"][0]["image_prompt_en"] = "a shop sign with large kanji letters above the door"
        res = audit_original_fiction(plan, FICTION_DNA)
        self.assertTrue(any("FICTION-IMAGE-TEXT" in e for e in res["errors"]))

    def test_negated_terms_and_lookalike_words_allowed(self):
        self.assertEqual(find_banned_image_terms(STYLE_PREFIX, ("text", "letters", "kanji")), [])
        self.assertEqual(find_banned_image_terms("rough texture in a quiet context", ("text",)), [])

    def test_unknown_character_and_missing_anchor(self):
        plan = _good_plan()
        plan["scenes"][0]["characters_present"] = ["char_yoshio", "char_ghost"]
        plan["characters"][0]["visual_anchor_en"] = ""
        res = audit_original_fiction(plan, FICTION_DNA)
        errs = " ".join(res["errors"])
        self.assertIn("char_ghost", errs)
        self.assertIn("visual_anchor_en", errs)

    def test_disclaimer_required_and_accepted_in_description(self):
        plan = _good_plan()
        plan.pop("source_disclaimer")
        res = audit_original_fiction(plan, FICTION_DNA)
        self.assertTrue(any("FICTION-DISCLAIMER" in e for e in res["errors"]))
        plan["video_description"] = "あらすじ……\n\n" + DEFAULT_FICTION_DISCLAIMER_JA
        self.assertEqual(audit_original_fiction(plan, FICTION_DNA)["errors"], [])

    def test_ai_disclosure_required(self):
        plan = _good_plan()
        plan["ai_disclosure"] = {"has_realistic_synthetic_media": False}
        res = audit_original_fiction(plan, FICTION_DNA)
        self.assertTrue(any("FICTION-AI-DISCLOSURE" in e for e in res["errors"]))

    def test_channel_config_drives_detection(self):
        self.assertTrue(is_original_fiction({"channel_id": "otonano_tomoshibi_jp"}))
        self.assertFalse(is_original_fiction({"channel_id": "hokai_keizai_jp", "content_type": "original_fiction"}))
        self.assertFalse(is_original_fiction({}))

    def test_long_fiction_title_not_warned(self):
        from youtube_metadata import audit_youtube_metadata

        title = "【スカッとする話】「老いぼれの出る幕じゃない」と笑った若社長。翌朝、取引先の会長が頭を下げに来た理由とは…【朗読】" + "ー" * 20
        self.assertGreater(len(title), 70)
        self.assertLessEqual(len(title), 100)
        base = {"title_options": [title, title + "。"], "video_description": "x" * 200}
        fic = audit_youtube_metadata(dict(base, channel_id="otonano_tomoshibi_jp"))
        fact = audit_youtube_metadata(dict(base, channel_id="hokai_keizai_jp"))
        long_warn = lambda r: [w for w in r["warnings"] if "dễ bị cắt cụt" in w]  # noqa: E731
        self.assertEqual(long_warn(fic), [])
        self.assertTrue(long_warn(fact))


class TestIllustrationReuse(unittest.TestCase):
    """Cross-episode reuse guard: >= N own images per episode, none a near-copy of another episode's."""

    DNA = {
        "channel_id": "story_test",
        "story_production_profile": {
            "content_type": "original_fiction",
            "visual": {"min_unique_images_per_episode": 3, "illustration_reuse_max_hamming": 6},
        },
    }

    @staticmethod
    def _img(path: Path, seed: int, size=(320, 180)) -> Path:
        import random

        from PIL import Image

        rnd = random.Random(seed)
        im = Image.new("RGB", (16, 9))
        im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(16 * 9)])
        path.parent.mkdir(parents=True, exist_ok=True)
        im.resize(size, Image.BICUBIC).save(path, quality=90)
        return path

    @staticmethod
    def _plan(paths: list[Path]) -> dict:
        return {"scenes": [{"scene_id": f"s{i}", "shots": [{"source_image_path": str(p)}]} for i, p in enumerate(paths)]}

    def _setup(self, td: Path) -> tuple[Path, Path]:
        old = td / "ep01_old"
        for i in range(3):
            self._img(old / "sources" / "illustrations" / f"img{i}.jpg", seed=i)
        self._img(old / "sources" / "thumbnail_bg.jpg", seed=99)
        new = td / "ep02_new"
        return old, new

    def test_fresh_images_pass(self):
        import tempfile

        from fiction_guard import audit_illustration_reuse

        with tempfile.TemporaryDirectory() as t:
            _, new = self._setup(Path(t))
            paths = [self._img(new / "sources" / "illustrations" / f"n{i}.jpg", seed=100 + i) for i in range(3)]
            res = audit_illustration_reuse(self._plan(paths), self.DNA, new)
            self.assertTrue(res["applies"])
            self.assertEqual(res["errors"], [], res)
            self.assertEqual(res["stats"]["compared_against"], 4)
            self.assertTrue((Path(t) / "_cache" / "illustration_dhash.json").is_file())

    def test_resized_copy_from_other_episode_blocked(self):
        import tempfile

        from fiction_guard import audit_illustration_reuse

        with tempfile.TemporaryDirectory() as t:
            _, new = self._setup(Path(t))
            paths = [self._img(new / "sources" / "illustrations" / f"n{i}.jpg", seed=100 + i) for i in range(2)]
            # same picture as ep01 thumbnail background, re-rendered at another size
            paths.append(self._img(new / "sources" / "illustrations" / "copied.jpg", seed=99, size=(1280, 720)))
            res = audit_illustration_reuse(self._plan(paths), self.DNA, new)
            self.assertFalse(res["passed"])
            self.assertEqual(res["stats"]["reused"], 1)
            self.assertIn("FICTION-IMAGE-REUSE", res["errors"][0])
            self.assertIn("ep01_old", res["errors"][0])

    def test_too_few_images_blocked(self):
        import tempfile

        from fiction_guard import audit_illustration_reuse

        with tempfile.TemporaryDirectory() as t:
            _, new = self._setup(Path(t))
            p = self._img(new / "sources" / "illustrations" / "only.jpg", seed=500)
            res = audit_illustration_reuse(self._plan([p, p]), self.DNA, new)
            self.assertTrue(any("FICTION-IMAGE-COUNT" in e for e in res["errors"]))

    def test_missing_files_warn_only_and_fact_channel_skipped(self):
        import tempfile

        from fiction_guard import audit_illustration_reuse

        with tempfile.TemporaryDirectory() as t:
            _, new = self._setup(Path(t))
            paths = [new / "sources" / "illustrations" / f"todo{i}.jpg" for i in range(3)]
            res = audit_illustration_reuse(self._plan(paths), self.DNA, new)
            self.assertEqual(res["errors"], [])
            self.assertTrue(res["warnings"])
            self.assertFalse(audit_illustration_reuse(self._plan(paths), FACT_DNA, new)["applies"])


if __name__ == "__main__":
    unittest.main()
