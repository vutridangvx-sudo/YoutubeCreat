import asyncio
import io
import json
import math
import struct
import sys
import tempfile
import threading
import unittest
import urllib.parse
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from aivis_tts import AivisSpeechClient, AivisSpeechError, proportional_cues  # noqa: E402

SPEAKERS = [
    {"name": "テスト朗読", "speaker_uuid": "x", "styles": [{"name": "ノーマル", "id": 888}, {"name": "落ち着き", "id": 889}]},
    {"name": "敵役ボイス", "speaker_uuid": "y", "styles": [{"name": "ノーマル", "id": 990}, {"name": "からかい", "id": 991}]},
]


def _tone_wav(seconds: float, sr: int = 44100, lead_silence: float = 0.3) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        frames = bytearray(b"\x00\x00" * int(lead_silence * sr))
        for i in range(int(seconds * sr)):
            frames += struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / sr)))
        frames += b"\x00\x00" * int(lead_silence * sr)
        w.writeframes(bytes(frames))
    return buf.getvalue()


_FAKE_SYSTEM_READINGS = {"市場": "イチバ", "一日": "イチニチ", "証拠金": "ショーコキン", "手": "テ", "取": "ト"}


def _fake_reading(text: str, user_dict: dict) -> str:
    """Tiny stand-in for OpenJTalk: user dict first (longest), then a few system readings, kana kept."""
    from aivis_tts import hira_to_kata

    t = text
    for w in sorted(user_dict.values(), key=lambda w: -len(w["surface"])):
        t = t.replace(w["surface"], w["pronunciation"])
    for k, v in _FAKE_SYSTEM_READINGS.items():
        t = t.replace(k, v)
    return "".join(c for c in hira_to_kata(t) if "ァ" <= c <= "ヺ" or c == "ー")


class _FakeAivis(BaseHTTPRequestHandler):
    log: list = []
    user_dict: dict = {}

    def log_message(self, *a):  # silence
        pass

    def _send(self, code, body: bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/speakers":
            self._send(200, json.dumps(SPEAKERS, ensure_ascii=False).encode("utf-8"))
        elif self.path == "/version":
            self._send(200, b'"1.0.0"')
        elif self.path == "/user_dict":
            self._send(200, json.dumps(_FakeAivis.user_dict, ensure_ascii=False).encode("utf-8"))
        else:
            self._send(404, b"{}")

    def do_PUT(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        uuid = u.path.rsplit("/", 1)[-1]
        _FakeAivis.log.append(("dict_put", q["surface"][0], q["pronunciation"][0]))
        _FakeAivis.user_dict[uuid] = {"surface": q["surface"][0], "pronunciation": q["pronunciation"][0]}
        self._send(204, b"")

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        if u.path == "/user_dict_word":
            surface = q["surface"][0]
            if "&" in surface:
                self._send(422, b'{"detail":"bad surface"}')
                return
            if q.get("word_type", ["PROPER_NOUN"])[0] not in ("PROPER_NOUN", "COMMON_NOUN"):
                self._send(422, b'{"detail":"word_type enum"}')
                return
            uuid = f"u{len(_FakeAivis.user_dict) + 1}"
            _FakeAivis.log.append(("dict_post", surface, q["pronunciation"][0], q["accent_type"][0]))
            _FakeAivis.user_dict[uuid] = {"surface": surface, "pronunciation": q["pronunciation"][0]}
            self._send(200, json.dumps(uuid).encode("utf-8"))
        elif u.path == "/audio_query":
            text = q["text"][0]
            _FakeAivis.log.append(("query", text, q["speaker"][0]))
            moras = [{"text": c} for c in _fake_reading(text, _FakeAivis.user_dict)]
            aps = [{"moras": moras, "accent": 1}] if moras else []
            self._send(200, json.dumps({"accent_phrases": aps, "speedScale": 1.0, "kana": text}).encode("utf-8"))
        elif u.path == "/synthesis":
            query = json.loads(body.decode("utf-8"))
            _FakeAivis.log.append(("synth", query, q["speaker"][0]))
            self._send(200, _tone_wav(0.2 * max(1, len(query.get("kana", ""))) / 5), "audio/wav")
        else:
            self._send(404, b"{}")


class TestAivisTTS(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeAivis)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        _FakeAivis.log.clear()
        _FakeAivis.user_dict = {}

    def _client(self, **kw):
        cfg = {"base_url": self.base, "speaker": "テスト朗読", "speed_scale": 0.92, **kw}
        return AivisSpeechClient.from_config(cfg)

    def test_resolve_style_by_name_default_and_explicit(self):
        self.assertEqual(self._client().resolve_style_id(), 888)
        self.assertEqual(self._client(style="落ち着き").resolve_style_id(), 889)
        self.assertEqual(self._client(speaker="1234").resolve_style_id(), 1234)

    def test_unknown_voice_lists_available(self):
        with self.assertRaises(AivisSpeechError) as ctx:
            self._client(speaker="存在しない").resolve_style_id()
        self.assertIn("テスト朗読", str(ctx.exception))

    def test_engine_not_running_message(self):
        c = AivisSpeechClient.from_config({"base_url": "http://127.0.0.1:9", "speaker": "x", "timeout_sec": 2})
        with self.assertRaises(AivisSpeechError) as ctx:
            c.resolve_style_id()
        self.assertIn("AivisSpeech", str(ctx.exception))

    def test_synthesize_sets_scales(self):
        wav = self._client(intonation_scale=1.2).synthesize_wav("こんにちは。")
        self.assertTrue(wav.startswith(b"RIFF"))
        synth = [x for x in _FakeAivis.log if x[0] == "synth"][0]
        self.assertEqual(synth[1]["speedScale"], 0.92)
        self.assertEqual(synth[1]["intonationScale"], 1.2)
        self.assertEqual(synth[2], "888")

    def test_proportional_cues(self):
        cues = proportional_cues("雨が降り、工場は静かだった。義男は窓の外を長いあいだ見ていた。", 6.0, max_chars=14)
        self.assertGreaterEqual(len(cues), 2)
        self.assertAlmostEqual(cues[-1]["end"], 6.0, places=2)
        self.assertTrue(all(len(c["text"]) <= 14 for c in cues))
        self.assertEqual("".join(c["text"] for c in cues), "雨が降り、工場は静かだった。義男は窓の外を長いあいだ見ていた。")

    def test_per_scene_pipeline_with_pauses_and_readings(self):
        from incremental_cache import BuildCacheManager
        from video_builder import synthesize_edge_per_scene_cached

        scenes = [
            {"scene_id": "s1", "narration": "義男は金型を手に取った。「待て。」", "pause_after_s": 2.0},
            {"scene_id": "s2", "narration": "雨が降った。"},
        ]
        with tempfile.TemporaryDirectory() as td:
            cm = BuildCacheManager(Path(td), enabled=True)
            cm.voice_dir.mkdir(parents=True, exist_ok=True)
            out = Path(td) / "voiceover.mp3"
            cues, spans = asyncio.run(
                synthesize_edge_per_scene_cached(
                    scenes, out, cm, voice="ja-aivis", rate="+0%", engine_tag="t",
                    pause_profile={"after_period": 1.0, "around_dialogue_quote": 0.7},
                    ja_extra_readings={"金型": "かながた"}, aivis_client=self._client(),
                )
            )
            self.assertTrue(out.exists())
            self.assertEqual(len(spans), 2)
            self.assertAlmostEqual(spans[1]["audio_start"] - spans[0]["audio_end"], 2.0, places=1)
            texts = [x[1] for x in _FakeAivis.log if x[0] == "query"]
            self.assertIn("義男はかながたを手に取った。", texts)  # reading applied to TTS text
            self.assertTrue(any("金型" in c["text"] for c in cues))  # subtitles keep kanji
            # second run is fully cached: no new HTTP calls
            _FakeAivis.log.clear()
            asyncio.run(
                synthesize_edge_per_scene_cached(
                    scenes, out, cm, voice="ja-aivis", rate="+0%", engine_tag="t",
                    pause_profile={"after_period": 1.0, "around_dialogue_quote": 0.7},
                    ja_extra_readings={"金型": "かながた"}, aivis_client=self._client(),
                )
            )
            self.assertEqual([x for x in _FakeAivis.log if x[0] == "synth"], [])

    # -- User dictionary & reading audit --------------------------------------
    def test_sync_user_dict_adds_updates_and_skips_phrases(self):
        _FakeAivis.user_dict = {
            "keep": {"surface": "頭取", "pronunciation": "トウドリ"},
            "fix": {"surface": "老舗", "pronunciation": "ロウホ"},
        }
        c = self._client()
        rep = c.sync_user_dict({
            "頭取": "とうどり", "老舗": "しにせ", "証拠金": "しょうこきん",
            "M&A": "エムアンドエー", "20代・30代": "にじゅうだいさんじゅうだい", "35年・金利2%": "x2",
        })
        self.assertEqual(rep["eligible"], 4)  # phrase entries stay as kana replacements
        self.assertEqual(rep["kept"], 1)
        self.assertEqual(rep["updated"], ["老舗"])
        self.assertEqual(rep["added"], ["証拠金"])
        self.assertEqual(len(rep["errors"]), 1)  # M&A rejected -> not in dict_surfaces
        self.assertEqual(c.dict_surfaces, frozenset({"頭取", "老舗", "証拠金"}))
        self.assertEqual(_FakeAivis.user_dict["fix"]["pronunciation"], "シニセ")
        post = [x for x in _FakeAivis.log if x[0] == "dict_post"][0]
        self.assertEqual(post[2], "ショウコキン")  # hiragana -> katakana
        self.assertTrue(c.signature()["user_dict"])

    def test_sync_latin_surface_matched_by_pronunciation(self):
        # the real engine stores "BIS" as surface "ビス" -> must not be re-added every build
        _FakeAivis.user_dict = {"x": {"surface": "ビス", "pronunciation": "ビーアイエス"}}
        rep = self._client().sync_user_dict({"BIS": "ビーアイエス"})
        self.assertEqual((rep["added"], rep["kept"]), ([], 1))

    def test_dict_words_keep_kanji_in_tts_text(self):
        from ja_editorial import prepare_ja_tts_text

        text = "証拠金が足りない。"
        self.assertNotIn("証拠金", prepare_ja_tts_text(text)[0])
        kept, restore, _ = prepare_ja_tts_text(text, skip_surfaces={"証拠金"})
        self.assertEqual(kept, text)
        self.assertEqual(restore, [])

    def test_normalize_mora_kana(self):
        from ja_reading_audit import normalize_mora_kana

        self.assertEqual(normalize_mora_kana("ジョウズ"), normalize_mora_kana("ジョオズ"))
        self.assertEqual(normalize_mora_kana("じゅうぶん"), normalize_mora_kana("ジューブン"))
        self.assertEqual(normalize_mora_kana("ケイエイ"), normalize_mora_kana("ケーエー"))
        self.assertEqual(normalize_mora_kana("キョオワ/カレ,"), "キョオワカレ")

    def test_reading_audit_flags_unresolved_polyphones(self):
        from ja_reading_audit import audit_plan_readings, render_report_md

        watch = [
            {"surface": "市場", "readings": {"シジョウ": "thị trường", "イチバ": "chợ"}},
            {"surface": "一日", "readings": {"イチニチ": "một ngày", "ツイタチ": "mùng 1"}},
        ]
        plan = {
            "scenes": [
                {"scene_id": "s1", "narration": "市場は静かだった。"},
                {"scene_id": "s2", "narration": "一日に店を開けた。"},
            ],
            "tts_reading_notes": [{"surface": "一日", "reading_hiragana": "ついたち"}],
        }
        rep = audit_plan_readings(plan, self._client(), watchlist=watch, sync_dict=False)
        self.assertEqual(rep["status"], "NEEDS_REVIEW")
        self.assertEqual([h["surface"] for h in rep["unresolved"]], ["市場"])
        self.assertEqual(rep["unresolved"][0]["heard"], ["イチバ"])
        ichi = [h for h in rep["hits"] if h["surface"] == "一日"][0]
        self.assertTrue(ichi["resolved"])
        self.assertEqual(ichi["heard"], ["ツイタチ"])
        self.assertIn("⚠ chưa xử lý", render_report_md(rep, Path("p.json")))

        plan["tts_reading_confirmed"] = ["市場"]
        rep2 = audit_plan_readings(plan, self._client(), watchlist=watch, sync_dict=False)
        self.assertEqual(rep2["status"], "PASSED")

    def test_multi_role_voice_cast_routes_each_turn_and_caches_per_speaker(self):
        from aivis_tts import AivisVoiceCast
        from incremental_cache import BuildCacheManager
        from video_builder import synthesize_edge_per_scene_cached

        plan = {
            "characters": [
                {"id": "char_hero", "voice": {"speaker": "テスト朗読", "style": "落ち着き", "speed_scale": 0.90}},
                {"id": "char_villain", "voice": {"speaker": "敵役ボイス", "style": "ノーマル", "speed_scale": 0.96}},
            ],
            "voice_cast": {
                "narrator": {"speaker": "テスト朗読", "style": "ノーマル", "speed_scale": 0.92},
            },
        }
        base_cfg = {"base_url": self.base, "speaker": "テスト朗読", "speed_scale": 0.92}
        cast = AivisVoiceCast.from_plan(base_cfg, plan)
        self.assertIsNotNone(cast)
        cast.resolve_all()
        cast.narrator_client.sync_user_dict({"老舗": "しにせ"})
        cast.propagate_user_dict()

        scenes = [
            {
                "scene_id": "s1",
                "narration": "老舗の暖簾が揺れた。\n「もう出て行ってくれ。この店は俺のものだ。」\n主人は静かに頷いた。\n「分かりました。」",
                "dialogue_turns": [
                    {"speaker": "narrator", "text": "老舗の暖簾が揺れた。"},
                    {"speaker": "char_villain", "style": "からかい", "text": "「もう出て行ってくれ。この店は俺のものだ。」"},
                    {"speaker": "narrator", "text": "主人は静かに頷いた。"},
                    {"speaker": "char_hero", "text": "「分かりました。」"},
                ],
            }
        ]
        with tempfile.TemporaryDirectory() as td:
            cm = BuildCacheManager(Path(td), enabled=True)
            cm.voice_dir.mkdir(parents=True, exist_ok=True)
            out = Path(td) / "voiceover.mp3"
            _FakeAivis.log.clear()
            cues, spans = asyncio.run(
                synthesize_edge_per_scene_cached(
                    scenes,
                    out,
                    cm,
                    voice="ja-aivis",
                    rate="+0%",
                    engine_tag="cast_t",
                    pause_profile={"after_period": 1.0, "around_dialogue_quote": 0.7},
                    aivis_client=cast.narrator_client,
                    aivis_cast=cast,
                )
            )
            self.assertTrue(out.exists())
            self.assertEqual(len(spans), 1)
            synths = [x for x in _FakeAivis.log if x[0] == "synth"]
            # 1 narrator + 2 sentences inside villain quote + 1 narrator + 1 hero = 5 segments
            self.assertEqual([x[2] for x in synths], ["888", "991", "991", "888", "889"])
            self.assertTrue(any("老舗" in c["text"] for c in cues))

    def test_hybrid_aivis_plus_edge_voice_cast_resolution(self):
        from aivis_tts import AivisVoiceCast, is_edge_voice_spec, normalize_voice_spec

        spec = normalize_voice_spec({"engine": "edge", "voice": "ja-JP-NanamiNeural", "rate": "-6%", "pitch": "-4Hz"})
        self.assertTrue(is_edge_voice_spec(spec))
        self.assertTrue(is_edge_voice_spec(normalize_voice_spec("ja-JP-NanamiNeural")))

        plan = {
            "characters": [
                {"id": "char_hero", "voice": {"speaker": "テスト朗読", "style": "落ち着き", "speed_scale": 0.90}},
                {"id": "char_rina", "voice": {"engine": "edge", "voice": "ja-JP-NanamiNeural", "rate": "-6%", "pitch": "-4Hz"}},
            ],
            "voice_cast": {
                "narrator": {"speaker": "テスト朗読", "style": "ノーマル", "speed_scale": 0.90, "intonation_scale": 1.28, "tempo_dynamics_scale": 1.55},
            },
        }
        cast = AivisVoiceCast.from_plan({"base_url": self.base, "speaker": "テスト朗読"}, plan)
        self.assertIsNotNone(cast)
        cast.resolve_all()
        self.assertTrue(cast.is_edge_role("char_rina"))
        self.assertIsNone(cast.client_for("char_rina"))
        self.assertEqual(cast.edge_spec_for("char_rina")["voice"], "ja-JP-NanamiNeural")
        self.assertEqual(cast.edge_spec_for("char_rina")["pitch"], "-4Hz")
        self.assertIn("edge:ja-JP-NanamiNeural", cast.summary_labels()["char_rina"])
        self.assertEqual(cast.signature()["char_rina"]["engine"], "edge_v1")


if __name__ == "__main__":
    unittest.main()
