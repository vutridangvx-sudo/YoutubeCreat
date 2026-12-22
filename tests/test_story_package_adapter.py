import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from ja_editorial import normalize_reading_notes, prepare_ja_tts_text, split_ja_for_pauses  # noqa: E402
from story_package_adapter import SHOT_MAX_CHARS, build_script_plan, kanji_number, run_adapter, split_shot_segments  # noqa: E402

PROFILE = {
    "after_comma": [0.3, 0.4],
    "after_period": [0.85, 1.1],
    "around_dialogue_quote": 0.7,
    "scene_or_chapter_break": [2.0, 2.5],
}


def _package() -> dict:
    return {
        "story_id": "ja_story_test_ep01",
        "content_type": "original_fiction",
        "structure_mode": "single_arc",
        "title_ja": "【スカッとする話】「古い金型なんて要らない」と言われた職人。三日後に届いた一通の手紙【朗読】",
        "title_options": ["【朗読】七十歳の職人が守った約束", "【人情】先代の手帳に残された一行"],
        "tts_reading_notes": [{"surface": "金型", "reading_hiragana": "かながた"}],
        "chapters": [{"chapter_number": 1, "title_ja": "古い工場"}, {"chapter_number": 2, "title_ja": "亡き先代との誓い"}],
        "characters": [{"id": "char_yoshio", "visual_anchor_en": "a dignified 68-year-old craftsman with silver-gray hair"}],
        "scenes": [
            {
                "scene_id": "ch1_sc1",
                "chapter_number": 1,
                "characters_present": ["char_yoshio"],
                "image_prompt_en": "an old metal workshop at dusk",
                "narration_ja": "工場の朝は静かだった。＊　＊　＊その日、若社長が来た。",
            },
            {
                "scene_id": "ch2_sc1",
                "chapter_number": 2,
                "characters_present": ["char_yoshio"],
                "image_prompt_en": "an old notebook on a wooden desk",
                "narration_ja": "義男は手帳を開いた。",
            },
        ],
        "thumbnail": {
            "background_prompt_en": "two men facing each other in a small office",
            "overlay_text_lines": ["古い金型なんて要らない", "三日後の手紙"],
        },
        "originality_declaration": {
            "content_type": "original_fiction",
            "unique_details": ["金型の刻印", "先代の手帳", "雨の日の約束"],
            "real_entity_check": "verified_fictional",
        },
    }


def _illustrations(jobs: list[dict]) -> list[dict]:
    return [j for j in jobs if j.get("image_role") not in ("thumbnail_bg", "character_ref")]


class TestJaPauses(unittest.TestCase):
    def test_sentence_and_quote_boundaries(self):
        segs = split_ja_for_pauses("義男は言った。「待ちなさい。」若社長は黙った。", PROFILE)
        self.assertEqual([s for s, _ in segs], ["義男は言った。", "「待ちなさい。」", "若社長は黙った。"])
        self.assertAlmostEqual(segs[0][1], 0.975)  # period wins over quote (0.7)
        self.assertAlmostEqual(segs[1][1], 0.975)
        self.assertEqual(segs[-1][1], 0.0)

    def test_quote_mid_sentence(self):
        segs = split_ja_for_pauses("彼は「ありがとう」と頭を下げた。", PROFILE)
        self.assertEqual([s for s, _ in segs], ["彼は", "「ありがとう」", "と頭を下げた。"])
        self.assertEqual([p for _, p in segs][:2], [0.7, 0.7])

    def test_comma_split_only_when_enabled(self):
        self.assertEqual(len(split_ja_for_pauses("雨が降り、風が吹いた。", PROFILE)), 1)
        segs = split_ja_for_pauses("雨が降り、風が吹いた。", {**PROFILE, "split_on_comma": True})
        self.assertEqual(len(segs), 2)
        self.assertAlmostEqual(segs[0][1], 0.35)

    def test_episode_reading_notes_override_tts_only(self):
        notes = normalize_reading_notes([{"surface": "金型", "reading_hiragana": "かながた"}])
        tts, restore, fp_ep = prepare_ja_tts_text("金型を磨く。", extra_entries=notes)
        self.assertIn("かながた", tts)
        self.assertIn(("金型", "かながた"), restore)
        _, _, fp_base = prepare_ja_tts_text("金型を磨く。")
        self.assertNotEqual(fp_ep, fp_base)

    def test_trim_wav_edges(self):
        from video_builder import _trim_pcm_wav_edges

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.wav"
            sr = 48000
            frames = b"\x00\x00" * sr + (b"\x10\x27" * (sr // 2)) + b"\x00\x00" * sr
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(frames)
            cut = _trim_pcm_wav_edges(p, keep_sec=0.04)
            self.assertAlmostEqual(cut, 0.96, places=2)
            with wave.open(str(p), "rb") as w:
                self.assertAlmostEqual(w.getnframes() / sr, 0.58, places=2)


class TestStoryPackageAdapter(unittest.TestCase):
    def _dna(self):
        return json.loads((ROOT_DIR / "config" / "channels" / "otonano_tomoshibi_jp.json").read_text(encoding="utf-8"))

    def test_kanji_number(self):
        self.assertEqual([kanji_number(n) for n in (1, 2, 10, 12, 20, 35)], ["一", "二", "十", "十二", "二十", "三十五"])

    def test_plan_structure(self):
        with tempfile.TemporaryDirectory() as td:
            plan, jobs, errs = build_script_plan(_package(), self._dna(), episode_dir=Path(td))
        self.assertEqual(errs, [])
        ids = [s["scene_id"] for s in plan["scenes"]]
        self.assertEqual(ids, ["ch1_sc1_p1", "ch1_sc1_p2", "ch2_sc1"])
        self.assertAlmostEqual(plan["scenes"][0]["pause_after_s"], 2.25)
        self.assertNotIn("pause_after_s", plan["scenes"][1])
        self.assertEqual(plan["scenes"][0]["chapter_title"], "第一章　古い工場")
        self.assertEqual(plan["scenes"][2]["chapter_title"], "第二章　亡き先代との誓い")
        # both parts share one illustration
        self.assertEqual(plan["scenes"][0]["shots"][0]["source_image_path"], plan["scenes"][1]["shots"][0]["source_image_path"])
        self.assertEqual(len(jobs), 4)  # 1 character sheet + 2 scenes + thumbnail background
        scene_job = jobs[1]
        self.assertEqual(scene_job["scene_id"], "ch1_sc1")
        self.assertIn("silver-gray hair", scene_job["prompt"])
        self.assertTrue(scene_job["prompt"].startswith("2D anime-style illustration"))
        self.assertIn("not 3D render", scene_job["prompt"])
        self.assertEqual(plan["title_options"][0], _package()["title_ja"])
        self.assertEqual(plan["tts_reading_notes"][0]["surface"], "金型")
        self.assertIn("after_period", plan["ja_pause_profile"])

    def test_run_adapter_writes_files_and_passes_guard(self):
        with tempfile.TemporaryDirectory() as td:
            pkg_p = Path(td) / "story_package.json"
            pkg_p.write_text(json.dumps(_package(), ensure_ascii=False), encoding="utf-8")
            res = run_adapter(pkg_p)
            self.assertTrue(Path(res["plan_path"]).exists())
            self.assertTrue(Path(res["image_jobs_path"]).exists())
            self.assertEqual(res["guard_errors"], [])
            self.assertTrue(res["passed"])
            self.assertEqual(res["missing_images"], 4)
            self.assertEqual(res["character_refs"], 1)
            self.assertEqual(res["illustrations"], 2)
            brief = Path(res["image_brief_path"]).read_text(encoding="utf-8")
            self.assertIn("charref_char_yoshio", brief)
            self.assertIn("sources/character_refs/char_yoshio.jpg", brief)

    def test_guard_catches_bad_package(self):
        pkg = _package()
        pkg["scenes"][0]["image_prompt_en"] = "a shop sign with kanji text"
        pkg["originality_declaration"]["unique_details"] = ["一つだけ"]
        with tempfile.TemporaryDirectory() as td:
            pkg_p = Path(td) / "story_package.json"
            pkg_p.write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
            res = run_adapter(pkg_p)
        self.assertFalse(res["passed"])
        joined = " ".join(res["guard_errors"])
        self.assertIn("FICTION-IMAGE-TEXT", joined)
        self.assertIn("unique_details", joined)

    def _long_package(self) -> dict:
        """3 chapters x 3 scenes, each scene ~125s (600 chars / 4.8 cps)."""
        pkg = _package()
        pkg["chapters"] = [
            {"chapter_number": 1, "title_ja": "一"},
            {"chapter_number": 2, "title_ja": "二", "image_prompt_en": "CHAPTER TWO KEY ART, rainy alley"},
            {"chapter_number": 3, "title_ja": "三"},
        ]
        scenes = []
        for ch in (1, 2, 3):
            for k in (1, 2, 3):
                scenes.append(
                    {
                        "scene_id": f"ch{ch}_sc{k}",
                        "chapter_number": ch,
                        "characters_present": ["char_yoshio"],
                        "image_prompt_en": f"scene {ch}-{k} prompt",
                        "key_visual": ch == 3 and k == 2,
                        "narration_ja": "あ" * 600,
                    }
                )
        pkg["scenes"] = scenes
        return pkg

    def test_pacing_from_package_and_audio(self):
        from fiction_guard import audit_story_pacing

        dna = self._dna()
        pkg = self._long_package()
        for i, sc in enumerate(pkg["scenes"]):
            sc["narration_ja"] = "あ" * (28 if i < 4 else 100)
            sc["beat_type"] = "tension"
        pkg["scenes"][0]["story_event"] = "conflict"
        pkg["scenes"][-1]["story_event"] = "consequence"
        with tempfile.TemporaryDirectory() as td:
            plan, jobs, errors = build_script_plan(pkg, dna, episode_dir=Path(td))
        self.assertFalse(errors)
        self.assertEqual(len(_illustrations(jobs)), 9)
        draft = audit_story_pacing(plan, dna)
        self.assertFalse(draft["errors"])
        self.assertTrue(any("đến muộn" in w for w in draft["warnings"]))
        timeline = [{"scene_id": sc["scene_id"], "shots": [
            {"source": "same.jpg", "shot_start_s": i * 8, "shot_end_s": i * 8 + 8}
        ]} for i, sc in enumerate(plan["scenes"])]
        actual = audit_story_pacing(plan, dna, timeline)
        self.assertEqual(actual["stats"]["opening_images"], 1)
        self.assertTrue(any("72.0s > 30s" in e for e in actual["errors"]))
        del plan["_adapter"]["story_pacing"]
        self.assertFalse(audit_story_pacing(plan, dna, timeline)["errors"])

    def test_ja_punctuation_preserves_text_and_audio_range(self):
        from ja_editorial import repair_ja_cue_boundaries

        raw = [dict(start=i, end=i+1, text=t) for i, t in enumerate(["「はい", "。」", "次", "、終わり。"])]
        fixed = repair_ja_cue_boundaries(raw)
        self.assertEqual([c["text"] for c in fixed], ["「はい。」", "次、", "終わり。"])
        self.assertEqual(fixed[0]["end"], 2)
        self.assertEqual(raw[0]["text"], "「はい")

    def _chapter_dna(self):
        dna = self._dna()
        dna["story_production_profile"]["visual"].update(image_mode="per_chapter", opening_per_scene_sec=180)
        return dna

    def test_per_chapter_groups_images(self):
        with tempfile.TemporaryDirectory() as td:
            plan, jobs, errs = build_script_plan(self._long_package(), self._chapter_dna(), episode_dir=Path(td))
        self.assertEqual(errs, [])
        ill = _illustrations(jobs)
        # opening 180s: ch1_sc1 (0s) + ch1_sc2 (125s) keep own images; then ch1 rest, ch2, ch3 = 1 image each
        self.assertEqual([j["scene_id"] for j in ill], ["ch1_sc1", "ch1_sc2", "ch01_img1", "ch02_img1", "ch03_img1"])
        self.assertEqual(ill[3]["covers_scene_ids"], ["ch2_sc1", "ch2_sc2", "ch2_sc3"])
        self.assertIn("CHAPTER TWO KEY ART", ill[3]["prompt"])  # chapter-level prompt wins
        self.assertIn("scene 3-2 prompt", ill[4]["prompt"])  # key_visual scene wins inside chapter 3
        self.assertIn("silver-gray hair", ill[4]["prompt"])
        self.assertEqual(len(plan["scenes"]), 9)
        # scenes sharing one image ping-pong the zoom so frames stay continuous
        ch2 = [s["shots"][0] for s in plan["scenes"] if s["source_scene_id"].startswith("ch2_")]
        self.assertEqual([s["camera_motion"] for s in ch2], ["story_hold_in", "story_hold_out", "story_hold_in"])
        self.assertEqual({s["source_image_path"] for s in ch2}, {ill[3]["out_path"]})
        self.assertAlmostEqual(ch2[0]["kb_zoom_to"], 1.06)
        # solo-image opening scenes keep the classic camera cycle
        self.assertNotIn(plan["scenes"][0]["shots"][0]["camera_motion"], ("story_hold_in", "story_hold_out"))

    def test_images_per_chapter_two(self):
        dna = self._chapter_dna()
        dna["story_production_profile"]["visual"]["images_per_chapter"] = 2
        dna["story_production_profile"]["visual"]["opening_per_scene_sec"] = 0
        with tempfile.TemporaryDirectory() as td:
            _, jobs, _ = build_script_plan(self._long_package(), dna, episode_dir=Path(td))
        ill = _illustrations(jobs)
        self.assertEqual(len(ill), 6)
        covered = [sid for j in ill for sid in j["covers_scene_ids"]]
        self.assertEqual(covered, [f"ch{c}_sc{k}" for c in (1, 2, 3) for k in (1, 2, 3)])

    def test_per_scene_mode_kept(self):
        dna = self._dna()
        dna["story_production_profile"]["visual"]["image_mode"] = "per_scene"
        with tempfile.TemporaryDirectory() as td:
            _, jobs, _ = build_script_plan(self._long_package(), dna, episode_dir=Path(td))
        self.assertEqual(len(_illustrations(jobs)), 9)

    def test_character_sheets_and_reference_images(self):
        pkg = self._long_package()
        pkg["characters"].append({"id": "char_ken", "visual_anchor_en": "a smug 40-year-old man in a grey suit"})
        pkg["scenes"][7]["characters_present"] = ["char_yoshio", "char_ken"]  # ch3_sc2 = key_visual of chapter 3
        with tempfile.TemporaryDirectory() as td:
            _, jobs, errs = build_script_plan(pkg, self._dna(), episode_dir=Path(td))
        self.assertEqual(errs, [])
        self.assertEqual([j["generation_order"] for j in jobs], list(range(1, len(jobs) + 1)))
        anchor, ken = jobs[0], jobs[1]
        self.assertEqual(anchor["image_role"], "character_ref")
        self.assertTrue(anchor["is_style_anchor"])
        self.assertEqual(anchor["reference_images"], [])
        self.assertIn("character reference sheet", anchor["prompt"])
        self.assertTrue(anchor["out_path"].replace("\\", "/").endswith("sources/character_refs/char_yoshio.jpg"))
        self.assertEqual(ken["reference_images"], [anchor["out_path"]])
        # every illustration references the sheets of the characters it shows + the style anchor
        last = _illustrations(jobs)[7]
        self.assertEqual(last["reference_images"], [anchor["out_path"], ken["out_path"]])
        self.assertIn("Use the attached reference images", last["prompt"])
        thumb = jobs[-1]
        self.assertEqual(thumb["scene_id"], "thumbnail_bg")
        self.assertEqual(len(thumb["reference_images"]), 2)

    def test_style_drift_terms_blocked(self):
        pkg = self._long_package()
        pkg["scenes"][3]["image_prompt_en"] = "photorealistic 3D render of a diner"
        pkg["scenes"][4]["image_prompt_en"] = "a small framed photograph on the wall, not 3d"  # object + negation: allowed
        pkg["chapters"][2]["image_prompt_en"] = "soft watercolor street at dusk"
        with tempfile.TemporaryDirectory() as td:
            pkg_p = Path(td) / "story_package.json"
            pkg_p.write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
            res = run_adapter(pkg_p)
        self.assertFalse(res["passed"])
        style_errs = [e for e in res["guard_errors"] + res["structural_errors"] if "FICTION-IMAGE-STYLE" in e]
        self.assertEqual(len(style_errs), 2, style_errs)
        self.assertIn("ch2_sc1", style_errs[0])
        self.assertIn("chapters[3]", style_errs[1])

    def test_split_contiguous(self):
        from story_package_adapter import _split_contiguous

        self.assertEqual(_split_contiguous([1, 1, 1, 1], 2), [[0, 1], [2, 3]])
        self.assertEqual(_split_contiguous([10, 1, 1, 1], 2), [[0], [1, 2, 3]])
        self.assertEqual(_split_contiguous([1, 1, 10], 3), [[0], [1], [2]])
        self.assertEqual(_split_contiguous([5], 3), [[0]])
        self.assertEqual(_split_contiguous([], 2), [])
        for durs in ([1] * 7, [3, 1, 4, 1, 5, 9, 2, 6], [100, 1, 1, 1, 1]):
            for k in (1, 2, 3, 4):
                g = _split_contiguous(durs, k)
                self.assertEqual([i for grp in g for i in grp], list(range(len(durs))))
                self.assertTrue(all(g))
                self.assertEqual(len(g), min(k, len(durs)))

    def test_missing_narration_reported(self):
        pkg = _package()
        pkg["scenes"][1]["narration_ja"] = ""
        with tempfile.TemporaryDirectory() as td:
            _, _, errs = build_script_plan(pkg, self._dna(), episode_dir=Path(td))
        self.assertTrue(any("ch2_sc1" in e for e in errs))

    def test_image_break_starts_new_chapter_illustration(self):
        from story_package_adapter import assign_illustrations

        def sc(sid, **kw):
            return {"_sid": sid, "_narration": "あ" * 480, "chapter_number": 2, "image_prompt_en": f"prompt {sid}", **kw}

        scenes = [sc("a"), sc("b"), sc("c", image_break=True), sc("d", key_visual=True), sc("e", image_break=True)]
        visual = {"image_mode": "per_chapter", "opening_per_scene_sec": 0, "images_per_chapter": 1}
        mapping, specs = assign_illustrations(scenes, {"chapters": []}, visual, 2.0)
        self.assertEqual([s["covers"] for s in specs], [["a", "b"], ["c", "d"], ["e"]])
        self.assertEqual(mapping["c"], mapping["d"])
        self.assertEqual(specs[1]["prompt_scene"]["_sid"], "d")  # key_visual wins inside its group
        self.assertEqual(specs[2]["prompt_scene"]["_sid"], "e")

    def test_long_scene_split_into_shots_on_same_image(self):
        sentence = "私は静かに頷き、作業台の砥石をそっと手に取りました。"  # 26 chars
        long_text = "「森下さん、今日でクビだ」\n\n" + sentence * 30  # ~800 chars ≈ 150s
        segs = split_shot_segments(long_text)
        self.assertEqual("".join(segs), long_text)
        self.assertGreaterEqual(len(segs), 4)
        self.assertTrue(all(len(s.strip()) <= SHOT_MAX_CHARS for s in segs))
        self.assertEqual(split_shot_segments("短い一文です。"), ["短い一文です。"])

        pkg = _package()
        pkg["scenes"][0]["narration_ja"] = long_text
        with tempfile.TemporaryDirectory() as td:
            plan, _, errs = build_script_plan(pkg, self._dna(), episode_dir=Path(td))
        self.assertEqual(errs, [])
        first = plan["scenes"][0]
        shots = first["shots"]
        self.assertGreaterEqual(len(shots), 4)
        self.assertEqual(len({sh["source_image_path"] for sh in shots}), 1)
        self.assertTrue(all(first["narration"].find(sh["spoken_anchor"]) >= 0 for sh in shots))
        self.assertTrue(all(sh["camera_motion"] in ("story_hold_in", "story_hold_out") for sh in shots))

    def test_role_cast_turns_and_dialogue_speakers(self):
        from fiction_guard import audit_original_fiction
        from ja_editorial import split_ja_turns_for_pauses

        pkg = _package()
        pkg["characters"].append(
            {
                "id": "char_boss",
                "visual_anchor_en": "an arrogant 40-year-old executive in a navy suit",
                "voice": {"speaker": "TANAKA", "style": "ノーマル", "speed_scale": 0.96},
            }
        )
        pkg["voice_cast"] = {"narrator": {"speaker": "阿井田 茂", "style": "Calm", "speed_scale": 0.92}}
        pkg["scenes"][0] = {
            "scene_id": "ch1_sc1",
            "chapter_number": 1,
            "characters_present": ["char_yoshio", "char_boss"],
            "image_prompt_en": "an old metal workshop at dusk",
            "turns": [
                {"speaker": "narrator", "text": "工場の朝は静かだった。"},
                {"speaker": "char_boss", "style": "Anger", "text": "「古い金型なんて要らない。今日で終わりだ。」"},
                {"speaker": "narrator", "text": "＊　＊　＊"},
                {"speaker": "char_yoshio", "text": "「承知いたしました。」"},
            ],
        }
        pkg["scenes"][1]["narration_ja"] = "義男は言った。「待ちなさい。」若社長は黙った。"
        pkg["scenes"][1]["dialogue_speakers"] = ["char_yoshio"]

        with tempfile.TemporaryDirectory() as td:
            plan, _, errs = build_script_plan(pkg, self._dna(), episode_dir=Path(td))
        self.assertEqual(errs, [])
        self.assertIn("voice_cast", plan)
        self.assertEqual(plan["voice_cast"]["char_boss"]["speaker"], "TANAKA")
        self.assertEqual(plan["voice_cast"]["narrator"]["speaker"], "阿井田 茂")
        p1, p2, s2 = plan["scenes"]
        self.assertEqual(len(p1["dialogue_turns"]), 2)
        self.assertEqual(p1["dialogue_turns"][1]["speaker"], "char_boss")
        self.assertEqual(p1["dialogue_turns"][1]["style"], "Anger")
        self.assertEqual(p2["dialogue_turns"][0]["speaker"], "char_yoshio")
        self.assertEqual([t["speaker"] for t in s2["dialogue_turns"]], ["narrator", "char_yoshio", "narrator"])

        # Pause equivalence check against plain split_ja_for_pauses
        plain_segs = split_ja_for_pauses(s2["narration"], PROFILE)
        turn_segs = split_ja_turns_for_pauses(s2["dialogue_turns"], PROFILE)
        self.assertEqual([(x["text"], x["pause"]) for x in turn_segs], plain_segs)
        self.assertEqual([x["speaker"] for x in turn_segs], ["narrator", "char_yoshio", "narrator"])

        guard = audit_original_fiction(plan, self._dna())
        self.assertTrue(guard["passed"], guard["errors"])

        # Unknown speaker in dialogue_turns must fail fiction_guard
        s2["dialogue_turns"][1]["speaker"] = "char_ghost"
        bad_guard = audit_original_fiction(plan, self._dna())
        self.assertFalse(bad_guard["passed"])
        self.assertTrue(any("[FICTION-VOICE-CAST]" in e for e in bad_guard["errors"]))


if __name__ == "__main__":
    unittest.main()
