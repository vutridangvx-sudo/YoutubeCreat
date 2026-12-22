import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from channel_manager import load_channel_dna  # noqa: E402
from companion_kit import (  # noqa: E402
    audit_companion_posts,
    audit_episode_companion_kit,
    extract_tiktok_search_keyword,
    synthesize_default_companion_posts,
    synthesize_default_tiktok_funnel,
    write_social_posts_package,
)
from studio_pipeline import validate_all_configs  # noqa: E402
from tiktok_funnel_builder import (  # noqa: E402
    build_tiktok_funnel_video,
    extract_short_channel_name,
    probe_video_stream,
)


def _mean_abs_diff(img_a: Path, img_b: Path) -> float:
    with Image.open(img_a) as a, Image.open(img_b) as b:
        diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
        hist = diff.histogram()
        # Average across R, G, B channels
        total_px = a.width * a.height * 3
        weighted = sum((idx % 256) * count for idx, count in enumerate(hist))
        return weighted / max(1, total_px)


class TestTikTokFunnel(unittest.TestCase):
    def test_jp_channel_configs_valid_with_tiktok_funnel(self) -> None:
        rep = validate_all_configs(check_skills=True)
        self.assertTrue(rep["passed"], msg=f"Config validation failed: {rep['errors']}")

        for cid in ("hokai_keizai_jp", "map_keizai_jp", "doboku_shikumi_jp"):
            dna = load_channel_dna(cid)
            tt = dna["pipeline_profile"]["companion_kit"]["tiktok_funnel"]
            self.assertTrue(tt["enabled"], msg=f"{cid} should have tiktok_funnel.enabled=true")
            self.assertTrue(tt["youtube_channel_search_name"])
            self.assertEqual(tt["audience_region_check_pct"], 60)

        for cid in ("otonano_tomoshibi_jp", "conflict_osint_jp"):
            dna = load_channel_dna(cid)
            tt = dna["pipeline_profile"]["companion_kit"]["tiktok_funnel"]
            self.assertFalse(tt["enabled"], msg=f"{cid} should default tiktok_funnel.enabled=false")

    def test_extract_short_channel_name(self) -> None:
        self.assertEqual(extract_short_channel_name("崩壊の構造｜経済と組織のなぜ"), "崩壊の構造")
        self.assertEqual(extract_short_channel_name("大人の灯り【人情と品格の朗読】"), "大人の灯り")
        self.assertEqual(extract_short_channel_name("地図で解く世界経済"), "地図で解く世界経済")
        self.assertEqual(extract_short_channel_name("世界を変えた日本の発明｜仕組みと挑戦の記録", "日本の発明"), "日本の発明")

    def test_synthesize_default_tiktok_funnel_for_all_jp_types(self) -> None:
        cases = [
            (
                "hokai_keizai_jp",
                {
                    "channel_id": "hokai_keizai_jp",
                    "language": "ja",
                    "title_options": ["【稼働率75%でも倒産】なぜ1泊4,200円のホテルは潰れるのか？"],
                    "caption": "客室は埋まっているのに年間267件が退出する逆説。OTA手数料15%と固定費の算数を解剖します。",
                    "hashtags": ["#ビジネスホテル", "#稼働率の罠", "#経済解説"],
                },
                "崩壊の構造",
                "ビジネスホテル",
                "フル解説",
            ),
            (
                "doboku_shikumi_jp",
                {
                    "channel_id": "doboku_shikumi_jp",
                    "language": "ja",
                    "title_options": ["500系新幹線の先端15mはなぜカワセミの嘴だったのか？"],
                    "caption": "時速300kmのトンネル爆発音を破った野鳥の知恵を2D図解で紐解きます。",
                    "hashtags": ["#500系新幹線", "#日本の発明", "#日本の技術"],
                },
                "世界を変えた日本の発明",
                "500系新幹線",
                "フル解説",
            ),
            (
                "otonano_tomoshibi_jp",
                {
                    "channel_id": "otonano_tomoshibi_jp",
                    "language": "ja",
                    "content_type": "original_fiction",
                    "title_options": ["【朗読】長年守った町工場の暖簾と、静かな決別の一日"],
                    "caption": "誠実に生きてきた職人の誇りと、温かい再生を描く静かな物語です。",
                    "hashtags": ["#町工場", "#朗読", "#人情"],
                },
                "大人の灯り",
                "町工場",
                "静かな本編",
            ),
        ]
        for cid, plan, expected_ch, expected_kw, expected_tone in cases:
            dna = load_channel_dna(cid)
            tt = synthesize_default_tiktok_funnel(plan, dna=dna)
            self.assertEqual(tt["search_channel_name"], expected_ch)
            self.assertEqual(tt["search_keyword"], expected_kw)
            self.assertIn(f"「{expected_ch} {expected_kw}」", tt["search_cue"])
            self.assertIn(expected_tone, tt["caption"])
            self.assertIn("19:00-22:00 JST" if cid != "otonano_tomoshibi_jp" else "20:00-22:30 JST", tt["posting_schedule_note"])
            self.assertIn("Japan ≥ 60%", tt["audience_region_check"])
            self.assertFalse(tt["has_external_url"])
            aud = audit_companion_posts({"tiktok_funnel": tt}, required_platforms=["tiktok_funnel"], market="ja")
            self.assertTrue(aud["passed"], msg=f"{cid} failed audit: {aud['errors']}")

        # synthesize_default_companion_posts attaches tiktok_funnel automatically when enabled
        hk_dna = load_channel_dna("hokai_keizai_jp")
        hk_full = synthesize_default_companion_posts(cases[0][1], dna=hk_dna)
        self.assertIn("tiktok_funnel", hk_full)
        # Disabled sleep-safe channel omits tiktok_funnel unless requested directly
        ot_dna = load_channel_dna("otonano_tomoshibi_jp")
        ot_full = synthesize_default_companion_posts(cases[2][1], dna=ot_dna)
        self.assertNotIn("tiktok_funnel", ot_full)

    def test_audit_blocks_urls_limits_and_rival_word_on_youtube(self) -> None:
        bad_tt = {
            "youtube_community_text": "詳しくはTikTokで見てください。",
            "tiktok_funnel": {
                "caption": "続きはこちら https://youtube.com/watch?v=abc #経済",
                "pinned_comment": "こちらからもどうぞ youtu.be/xyz123",
                "cover_hook": "あ" * 16,
                "search_cue": "YouTubeで見てね",
            },
        }
        aud = audit_companion_posts(
            bad_tt,
            required_platforms=["youtube_community_text", "tiktok_funnel"],
            market="ja",
        )
        self.assertFalse(aud["passed"])
        joined = "\n".join(aud["errors"])
        self.assertIn("nền tảng đối thủ 'tiktok'", joined)
        self.assertIn("tiktok_funnel.caption", joined)
        self.assertIn("tiktok_funnel.pinned_comment", joined)
        self.assertIn("tiktok_funnel.cover_hook", joined)
        self.assertIn("tiktok_funnel.search_cue", joined)
        self.assertIn("3–5 hashtags", joined)

        # JA caption > 220 chars blocked
        over_cap = {
            "tiktok_funnel": {
                "caption": "あ" * 210 + " #経済 #倒産 #解説",
                "pinned_comment": "ありがとうございます。検索してください。",
                "cover_hook": "500系新幹線の秘密",
                "search_cue": "🔎 YouTubeで検索「崩壊の構造 ホテル」",
            }
        }
        aud2 = audit_companion_posts(over_cap, required_platforms=["tiktok_funnel"], market="ja")
        self.assertFalse(aud2["passed"])
        self.assertTrue(any("220" in e for e in aud2["errors"]))

    def test_legacy_jp_plan_upgrades_cleanly_without_mutation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "ep_legacy_jp"
            (ep / "short").mkdir(parents=True)
            (ep / "final_long_16x9.mp4").write_bytes(b"00")
            (ep / "short" / "final_short.mp4").write_bytes(b"00")
            (ep / "short" / "script_plan.json").write_text(
                json.dumps(
                    {
                        "channel_id": "hokai_keizai_jp",
                        "scenes": [{"narration": "全貌は画面下の関連動画でご覧ください。"}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            legacy_plan = {
                "channel_id": "hokai_keizai_jp",
                "target_market": "ja",
                "language": "ja",
                "video_format": "long_16x9",
                "title_options": ["【稼働率75%でも倒産】なぜ激安ホテルは潰れるのか？"],
                "caption": "客室は埋まっているのに年間267件が退出する理由を解剖。",
                "hashtags": ["#ビジネスホテル", "#経済解説", "#組織崩壊"],
                "companion_posts": {
                    "youtube_community_text": "最新動画でホテル倒産の構造を解説しました。",
                    "youtube_community_poll": {
                        "question": "宿を選ぶとき重視するのは？",
                        "options": ["安さ優先", "立地と清潔さ", "朝食や大浴場"],
                    },
                    "x_post": "稼働率75.3%でも267件が退出する理由。 #経済解説",
                },
            }
            orig_snapshot = copy.deepcopy(legacy_plan)
            res = write_social_posts_package(legacy_plan, ep)
            self.assertTrue(res["passed"])
            self.assertTrue(res["tiktok_funnel_synthesized"])
            self.assertEqual(legacy_plan, orig_snapshot)

            md = (ep / "social_posts.md").read_text(encoding="utf-8")
            self.assertIn("## 6. Gói TikTok Phễu YouTube", md)
            self.assertIn("関連動画", md)
            self.assertIn("Top Locations", md)
            self.assertNotIn("tiktok", md.split("## 6.")[0].casefold())

            # Audit stays non-blocking (recommendation only) when final_tiktok_funnel.mp4 isn't rendered yet
            aud = audit_episode_companion_kit(ep, channel_id="hokai_keizai_jp")
            self.assertTrue(aud["passed"])
            self.assertTrue(aud["tiktok_funnel_enabled"])
            self.assertFalse(aud["has_tiktok_funnel_mp4"])
            self.assertTrue(any("final_tiktok_funnel.mp4" in r for r in aud["recommendations"]))

    def test_ffmpeg_build_tiktok_funnel_video_smoke_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            src = tmp_p / "final_short.mp4"
            out = tmp_p / "final_tiktok_funnel.mp4"
            # Generate 5s vertical test video (360x640 for speed) + silent stereo AAC audio
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=#1e293b:s=360x640:d=5:r=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=r=48000:cl=stereo",
                    "-shortest",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-loglevel",
                    "error",
                    str(src),
                ],
                check=True,
            )

            with self.assertRaises(ValueError):
                build_tiktok_funnel_video(src, out_mp4=src, search_channel_name="崩壊の構造")

            res = build_tiktok_funnel_video(
                src,
                out_mp4=out,
                search_channel_name="崩壊の構造",
                search_keyword="ビジネスホテル",
                market="ja",
                cue_duration_sec=2.0,
            )
            self.assertTrue(res["passed"])
            self.assertTrue(out.is_file())
            out_meta = probe_video_stream(out)
            self.assertEqual(out_meta["width"], 360)
            self.assertEqual(out_meta["height"], 640)
            self.assertTrue(out_meta["has_audio"])
            self.assertAlmostEqual(out_meta["duration"], 5.0, delta=0.25)

            # Frame at t=0.5s should stay clean (no card); frame at t=4.5s must show overlay card
            src_early = tmp_p / "src_early.png"
            out_early = tmp_p / "out_early.png"
            src_late = tmp_p / "src_late.png"
            out_late = tmp_p / "out_late.png"
            for inp, t_s, dst in (
                (src, "0.5", src_early),
                (out, "0.5", out_early),
                (src, "4.5", src_late),
                (out, "4.5", out_late),
            ):
                subprocess.run(
                    ["ffmpeg", "-y", "-ss", t_s, "-i", str(inp), "-frames:v", "1", "-loglevel", "error", str(dst)],
                    check=True,
                )

            self.assertLess(_mean_abs_diff(src_early, out_early), 1.5)
            self.assertGreater(_mean_abs_diff(src_late, out_late), 4.0)

    def test_extract_keyword_skips_generic_tags(self) -> None:
        plan = {
            "language": "ja",
            "title_options": ["【緊急解説】なぜ日本の半導体素材は世界シェア90%を握るのか"],
            "hashtags": ["#経済解説", "#日本の技術", "#ABFフィルム"],
        }
        self.assertEqual(extract_tiktok_search_keyword(plan), "ABFフィルム")

        # Skips channel's own short name and filler tags like #実は日本発 / #shorts
        hk_dna = load_channel_dna("hokai_keizai_jp")
        self.assertEqual(
            extract_tiktok_search_keyword(
                {"language": "ja", "hashtags": ["#崩壊の構造", "#shorts", "#ampm"]},
                dna=hk_dna,
            ),
            "ampm",
        )
        dk_dna = load_channel_dna("doboku_shikumi_jp")
        self.assertEqual(
            extract_tiktok_search_keyword(
                {"language": "ja", "hashtags": ["#実は日本発", "#青色LED", "#日本の技術"]},
                dna=dk_dna,
            ),
            "青色LED",
        )


if __name__ == "__main__":
    unittest.main()
