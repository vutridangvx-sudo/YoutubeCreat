"""Overlay text/number fidelity, stale verify-sheet text, and single-pass QA detection."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import broadcast_overlays as bo  # noqa: E402
import post_render_qa as qa  # noqa: E402
import tactical_graphics as tg  # noqa: E402
import visual_matcher as vm  # noqa: E402
from motion_tokens import is_calendar_year  # noqa: E402


class CalendarYearTests(unittest.TestCase):
    def test_years_and_quantities_are_told_apart(self):
        for suffix in ("年", "年4月", "年問題"):
            self.assertTrue(is_calendar_year(2004, 0, "", suffix), suffix)
        for suffix in ("年間", "年前", "年以上", "円", "店舗", "億円", ""):
            self.assertFalse(is_calendar_year(2000, 0, "", suffix), suffix)
        self.assertTrue(is_calendar_year(2004, 0, "Năm ", ""))
        self.assertFalse(is_calendar_year(2004.5, 1, "", "年"))
        self.assertFalse(is_calendar_year(None, 0, "", "年"))

    def test_both_renderers_format_alike(self):
        for fmt, key in ((tg._fmt_vn_num, "target_market"), (bo._fmt_num, "market")):
            self.assertEqual(fmt(2004, 0, "", "年4月", **{key: "ja"}), "2004年4月")
            self.assertEqual(fmt(2000, 0, "", "年間", **{key: "ja"}), "2,000年間")
            self.assertEqual(fmt(1138, 0, "", "店舗", **{key: "ja"}), "1,138店舗")
            self.assertEqual(fmt(1138, 0, "", " tỷ", **{key: "vi"}), "1.138 tỷ")

    def test_year_does_not_roll_up_in_html(self):
        spec = {"label": "開通", "target_value": 1997, "decimals": 0, "suffix": "年", "target_market": "ja"}
        self.assertIn("PRE + TARGET + SUF", bo._build_spec_counter_html(spec, 1920, 1080)[0])
        spec["suffix"] = "億円"
        self.assertIn("fmtNum(TARGET * pv", bo._build_spec_counter_html(spec, 1920, 1080)[0])

    def test_thousands_group_is_not_a_decimal_in_japanese(self):
        spec = {"mode": "spec_counter", "label": "x", "target_value": "1,800億円", "target_market": "ja"}
        n = tg.normalize_kinetic_overlay_spec(spec)
        self.assertEqual((n["target_value"], n["suffix"], n["decimals"]), (1800.0, "億円", 0))
        n = tg.normalize_kinetic_overlay_spec({**spec, "target_value": "1,8 tỷ", "target_market": "vi"})
        self.assertEqual(n["target_value"], 1.8)


class DroppedTextTests(unittest.TestCase):
    def test_alias_keys_reach_the_drawn_fields(self):
        n = tg.normalize_kinetic_overlay_spec(
            {"mode": "dossier_highlight", "tag": "T", "headline": "H", "highlight_line": "L", "body": "B"}
        )
        self.assertEqual((n["kicker"], n["line1"], n["highlight_line"], n["line3"]), ("T", "H", "L", "B"))
        n = tg.normalize_kinetic_overlay_spec({"mode": "versus_split", "left_unit": "億円", "right_unit": "%"})
        self.assertEqual((n["left_suffix"], n["right_suffix"]), ("億円", "%"))
        n = tg.normalize_kinetic_overlay_spec({"mode": "donut_breakdown", "center_stat": "80%"})
        self.assertEqual(n["center_value"], "80%")

    def test_canonical_keys_win_and_normalising_twice_is_stable(self):
        spec = {"mode": "dossier_highlight", "title": "T", "highlight_line": "L", "line3": "C", "body": "B"}
        once = tg.normalize_kinetic_overlay_spec(spec)
        self.assertEqual((once["kicker"], once["line3"], once.get("line1")), ("T", "C", None))
        self.assertEqual(tg.normalize_kinetic_overlay_spec(once), once)

    def test_undrawable_text_is_reported_as_warning(self):
        ko = {"mode": "spec_counter", "label": "費用", "target_value": 50, "suffix": "万円", "body": "消える文"}
        errs, warns = vm._audit_kinetic_overlay_shot(ko, "s1", 1, "年間50万円です。", "", 1)
        self.assertEqual(errs, [])
        self.assertTrue(any("body" in w for w in warns))


class CjkWrapTests(unittest.TestCase):
    def setUp(self):
        self.draw = ImageDraw.Draw(Image.new("RGBA", (10, 10)))

    def _wrap(self, text, width, lines=3, size=40):
        font = tg._load_font("sans", size, text=text)
        out = tg._wrap_lines_pil(self.draw, text, font, width, max_lines=lines)
        for ln in out:
            bb = self.draw.textbbox((0, 0), ln, font=font)
            self.assertLessEqual(bb[2] - bb[0], width, ln)
        return out

    def test_long_japanese_wraps_inside_width_without_losing_text(self):
        text = "管理費と修繕積立金は、部屋を使わなくても毎月かかり続ける。"
        for width in range(320, 900, 40):
            out = self._wrap(text, width, lines=8)
            self.assertEqual("".join(out), text)
            self.assertGreater(len(out[-1]), 1)
            for ln in out:
                self.assertNotIn(ln[0], tg._KINSOKU_NO_START)

    def test_numbers_keep_their_unit(self):
        for width in range(300, 700, 20):
            joined = "\n".join(self._wrap("総事業費は約1兆4,400億円に達した", width, lines=6))
            self.assertIn("4,400億円", joined)

    def test_overflow_is_marked(self):
        self.assertTrue(self._wrap("越後湯沢のリゾートマンションの価格" * 4, 400, lines=2)[-1].endswith("…"))

    def test_latin_text_keeps_word_wrap(self):
        self.assertEqual(" ".join(self._wrap("Chi phí bảo trì tòa nhà", 260, lines=6)), "Chi phí bảo trì tòa nhà")


class SyncedTimelineTests(unittest.TestCase):
    def _load(self, narration, shots=2):
        tl = [{"scene_id": "s1", "shots": [
            {"spoken_text_at_shot": "価格は十万円です。", "shot_start_s": 0.0, "shot_end_s": 2.0},
            {"spoken_text_at_shot": "理由は維持費です。", "shot_start_s": 2.0, "shot_end_s": 4.0},
        ]}]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "scene_sync_timeline.json"
            p.write_text(json.dumps(tl, ensure_ascii=False), encoding="utf-8")
            return vm._load_synced_timeline(p, [{"scene_id": "s1", "narration": narration, "shots": [{}] * shots}])

    def test_unchanged_narration_uses_synced_text(self):
        spoken, times = self._load("価格は十万円です。理由は維持費です。")
        self.assertEqual(spoken[("s1", 2)], "理由は維持費です。")
        self.assertEqual(times[("s1", 2)], (2.0, 4.0))

    def test_small_edit_keeps_times_but_not_old_words(self):
        spoken, times = self._load("価格は五万円です。理由は維持費です。")
        self.assertEqual(spoken, {})
        self.assertEqual(len(times), 2)

    def test_rewritten_or_recut_scene_is_ignored(self):
        self.assertEqual(self._load("まったく別の説明に書き直した場面。"), ({}, {}))
        self.assertEqual(self._load("価格は十万円です。理由は維持費です。", shots=3), ({}, {}))


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
class SinglePassDetectTests(unittest.TestCase):
    def test_black_and_freeze_found_in_one_decode(self):
        with tempfile.TemporaryDirectory() as td:
            mp4 = Path(td) / "t.mp4"
            subprocess.run(
                ["ffmpeg", "-y", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=s=320x180:r=10:d=2",
                 "-f", "lavfi", "-i", "color=black:s=320x180:r=10:d=1",
                 "-f", "lavfi", "-i", "color=gray:s=320x180:r=10:d=3",
                 "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0", "-pix_fmt", "yuv420p", str(mp4)],
                check=True,
            )
            rep = qa.run_post_render_qa(
                mp4, None, Path(td) / "o", max_freeze_sec=2.0, render_sheet=False, enable_perceptual_audit=False
            )
        self.assertEqual(rep["black_frames_count"], 1)
        self.assertAlmostEqual(rep["black_events"][0]["start"], 2.0, delta=0.15)
        self.assertEqual(rep["freeze_gt_limit_count"], 1)
        self.assertAlmostEqual(rep["freeze_events"][0]["start"], 3.0, delta=0.15)


if __name__ == "__main__":
    unittest.main()