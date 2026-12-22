import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


class TestJaChannelPipeline(unittest.TestCase):
    def test_01_channel_dna_db_and_skills_installed(self) -> None:
        from channel_manager import get_active_channel_Paths, get_conn, load_channel_dna

        cfg_p, db_p = get_active_channel_Paths("map_keizai_jp")
        self.assertTrue(cfg_p.is_file(), f"Missing config: {cfg_p}")
        dna = load_channel_dna("map_keizai_jp")
        self.assertEqual(dna["channel_id"], "map_keizai_jp")
        self.assertEqual(dna["target_market"], "ja")
        self.assertEqual(dna["map_standard"], "international")
        self.assertEqual(dna["voice_and_style"]["voice"], "ja-JP-KeitaNeural")

        conn = get_conn("map_keizai_jp")
        conn.close()
        self.assertTrue(db_p.is_file(), f"Missing DB: {db_p}")

        sk = ROOT_DIR / ".agents" / "skills" / "kenh-map-keizai-jp" / "SKILL.md"
        self.assertTrue(sk.is_file(), f"Missing workspace skill: {sk}")
        txt = sk.read_text(encoding="utf-8")
        self.assertIn("international", txt)

    def test_02_compliance_guard_passes_japanese_long_plan(self) -> None:
        import subprocess
        from compliance_guard import audit_script_plan

        ja_para = (
            "なぜ資源の乏しい小国が、わずか数十年で世界トップクラスの豊かな国へと成長したのでしょうか。"
            "地図と経済データで比較すると、貿易ルートや税制、港湾インフラの仕組みが明確に見えてきます。"
            "例えば一人当たりGDPは10倍以上に拡大し、2025年の投資流入額も周辺国を大きく上回りました。"
            "しかし表面的な数字だけでは本質は分かりません。つまり地理的な chokepoint を活かした戦略こそが理由です。"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            broll_paths: list[Path] = []
            for s_idx in range(1, 5):
                src_dir = tmp_dir / "sources" / f"source_{s_idx}"
                sg_dir = src_dir / "shot_grid"
                sg_dir.mkdir(parents=True, exist_ok=True)
                broll_mp4 = src_dir / "raw_video.mp4"
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x22334{s_idx}:s=1920x1080:r=2:d=420",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(broll_mp4),
                    ],
                    capture_output=True,
                    check=True,
                )
                (src_dir / "manifest.json").write_text(
                    json.dumps(
                        {
                            "source_type": "wikimedia_commons",
                            "license": "CC-BY 4.0",
                            "original_url": f"https://commons.wikimedia.org/wiki/File:Port_sample_{s_idx}.webm",
                            "title": f"Modern container seaport terminal aerial #{s_idx}",
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                (sg_dir / "grid_index.json").write_text(
                    json.dumps(
                        {
                            "frames": [{"timestamp_sec": float(t)} for t in range(2, 420, 5)],
                            "watermark_report": {"watermark_suspected": False},
                        }
                    ),
                    encoding="utf-8",
                )
                broll_paths.append(broll_mp4)

            # 24 scenes x ~200 chars (~4,800 chars total, ~37s/scene with 8 shots/scene -> 75% real B-roll + 25% map_zoom)
            seq_anchors = [
                "なぜ資源の乏しい小国が",
                "わずか数十年で世界トップ",
                "地図と経済データで比較",
                "貿易ルートや税制、港湾インフラ",
                "例えば一人当たりGDPは10倍",
                "2025年の投資流入額も",
                "しかし表面的な数字だけでは",
                "つまり地理的な chokepoint",
            ]
            scenes = []
            shots_per_scene = 8
            broll_seq = 0
            for i in range(24):
                narr = f"第{i+1}章。" + ja_para
                shots = []
                for j in range(shots_per_scene):
                    if j % 4 == 0:
                        shots.append(
                            {
                                "source_type": "synthetic_card",
                                "visual_verified": f"国際基準の世界地図アニメーション第{i+1}章ショット{j+1}",
                                "kinetic_overlay": {
                                    "mode": "map_zoom",
                                    "center_start": [103.8 + i * 0.2, 1.3],
                                    "center_end": [104.2 + i * 0.2, 1.5],
                                    "zoom_start": 4.0,
                                    "zoom_end": 5.5,
                                    "target_market": "ja",
                                    "map_standard": "international",
                                    "show_vn_islands": False,
                                },
                                "start": 0.0,
                                "end": 5.0,
                                "spoken_anchor": seq_anchors[j],
                            }
                        )
                    else:
                        chosen_broll = broll_paths[broll_seq % len(broll_paths)]
                        # Unique, non-overlapping slice per shot (144 B-roll shots / 4 sources = 36 x 11s stride < 420s)
                        slice_start = float((broll_seq // len(broll_paths)) * 11)
                        broll_seq += 1
                        shots.append(
                            {
                                "source_video_path": str(chosen_broll),
                                "visual_verified": f"世界の貿易港とコンテナ船の実際の様子第{i+1}章ショット{j+1}",
                                "start": slice_start,
                                "end": slice_start + 5.0,
                                "spoken_anchor": seq_anchors[j],
                            }
                        )
                scenes.append({"scene_id": f"s{i+1:02d}", "narration": narr, "shots": shots})

            plan = {
                "channel_id": "map_keizai_jp",
                "video_format": "long_16x9",
                "target_market": "ja",
                "map_standard": "international",
                "tts_engine": "edge",
                "voice": "ja-JP-KeitaNeural",
                "title_options": [
                    "【地図でわかる】なぜ資源のない小国が日本より豊かになったのか？",
                    "世界最貧国から富裕国へ？地図が示す経済逆転の本当の理由",
                    "なぜこの小国は10倍成長できたのか【世界経済解説】",
                ],
                "video_description": (
                    "なぜ資源の少ない小国がこれほど豊かになったのか？地図とデータで世界経済の仕組みを解説します。\n\n"
                    "00:00 なぜ小国が豊かになったのか\n"
                    "03:00 地理的優位性と貿易ルート\n"
                    "08:00 データで見る10倍成長のメカニズム\n"
                    "13:00 今後の世界経済への影響\n"
                    "17:00 まとめ：地図が教える成長の条件\n\n"
                    "#地図でわかる #世界経済 #地政学"
                ),
                "youtube_tags": ["地図でわかる", "世界経済", "地政学", "経済解説", "豊かな国"],
                "source_credits": ["Wikimedia Commons: Port_sample (CC-BY 4.0)"],
                "thumbnail": {
                    "kicker": "地図でわかる",
                    "highlight_metric": "10倍",
                    "headline": "なぜ小国は豊かになったのか",
                    "subline": "世界経済の逆説",
                },
                "scenes": scenes,
            }

            from unittest.mock import patch
            p = tmp_dir / "script_plan.json"
            p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
            with patch(
                "channel_manager.audit_plan_topic_duplication",
                return_value={"status": "OK", "reasons": [], "warnings": [], "duplicate_matches": []},
            ):
                rep = audit_script_plan(p)

            by_rule = {c["rule"]: c for c in rep["checks"]}
            self.assertTrue(by_rule["Human Storytelling Cadence & Anti-AI-Slop Gate"]["passed"], rep["hard_violations"])
            self.assertTrue(by_rule["Vietnam Map Sovereignty Guard (Hoàng Sa & Trường Sa)"]["passed"], rep["hard_violations"])
            self.assertIn("waived_for_foreign_market=ja", by_rule["Vietnam Map Sovereignty Guard (Hoàng Sa & Trường Sa)"]["detail"])
            self.assertTrue(by_rule["Broadcast Motion & Visual Mix Guard"]["passed"], rep["hard_violations"])
            self.assertTrue(by_rule["Channel DNA Voice Identity"]["passed"], rep["hard_violations"])
            self.assertEqual(rep["hard_violations"], [])

            # Pure 100% synthetic slide plan MUST be blocked by Visual Mix Gate
            slide_only_scenes = []
            for i in range(24):
                narr = f"第{i+1}章。" + ja_para
                slide_shots = [
                    {
                        "source_type": "synthetic_card",
                        "visual_verified": f"地図スライドのみ第{i+1}章ショット{j+1}",
                        "kinetic_overlay": {
                            "mode": "map_zoom",
                            "center_start": [103.8, 1.3],
                            "center_end": [104.2, 1.5],
                            "zoom_start": 4.0,
                            "zoom_end": 5.5,
                            "target_market": "ja",
                            "map_standard": "international",
                            "show_vn_islands": False,
                        },
                        "start": 0.0,
                        "end": 5.0,
                        "spoken_anchor": "地図と経済データで比較",
                    }
                    for j in range(shots_per_scene)
                ]
                slide_only_scenes.append({"scene_id": f"s{i+1:02d}", "narration": narr, "shots": slide_shots})
            plan_slide_only = {**plan, "scenes": slide_only_scenes}
            p_slide = tmp_dir / "script_plan_slide_only.json"
            p_slide.write_text(json.dumps(plan_slide_only, ensure_ascii=False, indent=2), encoding="utf-8")
            rep_slide = audit_script_plan(p_slide)
            self.assertFalse(rep_slide["passed"])
            self.assertTrue(any("THIẾU B-ROLL THỰC TẾ" in v for v in rep_slide["hard_violations"]))

    def test_03_write_ass_and_live_edge_tts_japanese(self) -> None:
        from video_builder import synthesize_voice_and_cues, write_ass

        sample_ja = "なぜ資源のない小国が、これほど豊かになったのでしょうか？地図で確認しましょう。"
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            mp3_p = tmp_dir / "ja_sample.mp3"
            ass_p = tmp_dir / "ja_sample.ass"

            cues = asyncio.run(
                synthesize_voice_and_cues(
                    sample_ja,
                    mp3_p,
                    voice="ja-JP-KeitaNeural",
                    rate="+4%",
                )
            )
            self.assertTrue(mp3_p.is_file() and mp3_p.stat().st_size > 5000)
            self.assertGreaterEqual(len(cues), 1)
            joined = "".join(c["text"] for c in cues)
            self.assertIn("資源", joined)
            # Ensure Japanese cues are not split with spaces between every token
            self.assertNotIn("資 源", joined)
            # Ensure Japanese punctuation is preserved and two sentences are NEVER merged into one cue
            self.assertTrue("？" in joined or "。" in joined, f"Missing Japanese punctuation in cues: {cues}")
            for c in cues:
                self.assertFalse(
                    "でしょうか" in c["text"] and "地図" in c["text"],
                    f"Sentence boundary merged into one cue: {c['text']}",
                )

            ev_cnt = write_ass(
                cues,
                hook_banner="",
                total_dur=8.0,
                ass_path=ass_p,
                brand_tag="@ChizuKeizaiJP",
                aspect_mode="long_16x9",
                burn_subtitles=True,
                target_market="ja",
                subtitle_font="Yu Gothic",
            )
            self.assertGreaterEqual(ev_cnt, 1)
            ass_txt = ass_p.read_text(encoding="utf-8-sig")
            self.assertIn("Style: SubStyle,Yu Gothic,", ass_txt)

    def test_04_render_japanese_thumbnail_smoke(self) -> None:
        from channel_manager import load_channel_dna
        from thumbnail_builder import build_thumbnail_from_plan

        dna = load_channel_dna("map_keizai_jp")
        smoke_dir = ROOT_DIR / "runs" / "map_keizai_jp" / "_smoke_test"
        smoke_dir.mkdir(parents=True, exist_ok=True)
        bg_path = smoke_dir / "bg_dark_map.png"
        # Clean dark editorial slate canvas for visual QA of Japanese typography
        Image.new("RGB", (1280, 720), (16, 24, 40)).save(bg_path)

        plan = {
            "channel_id": "map_keizai_jp",
            "video_format": "long_16x9",
            "target_market": "ja",
            "map_standard": "international",
            "title": "【地図でわかる】なぜ資源のない小国が日本より豊かになったのか？",
            "thumbnail": {
                "kicker": "地図でわかる",
                "highlight_metric": "10倍",
                "headline": "なぜ小国は豊かになったのか",
                "subline": "世界経済の逆説",
            },
        }
        res = build_thumbnail_from_plan(
            plan=plan,
            run_dir=smoke_dir,
            override_bg_image=bg_path,
            dna=dna,
        )
        out_jpg = Path(res["thumbnail_path"])
        self.assertTrue(out_jpg.is_file())
        self.assertLess(out_jpg.stat().st_size, 2_000_000)
        with Image.open(out_jpg) as im:
            self.assertEqual(im.size, (1280, 720))

    def test_05_historical_era_gate_blocks_modern_and_passes_archival(self) -> None:
        from visual_matcher import audit_scenes_semantic_alignment

        bad_plan = {
            "scenes": [
                {
                    "scene_id": "s_hist",
                    "narration": "1965年の独立当時、シンガポールの一人当たりGDPはわずか516ドルでした。",
                    "visual_intent": "1965年のシンガポール",
                    "shots": [
                        {
                            "source_video_path": str(ROOT_DIR / "runs" / "map_keizai_jp" / "ep00_sample_singapore_gdp" / "sources" / "source_2" / "raw_video.mp4"),
                            "start": 9.0,
                            "end": 13.0,
                            "spoken_anchor": "1965年の独立当時",
                            "visual_verified": "海を進む大型貨物船の4Kドローン空撮",
                        }
                    ],
                }
            ]
        }
        rep_bad = audit_scenes_semantic_alignment(bad_plan, require_scenes=True)
        self.assertFalse(rep_bad["passed"])
        self.assertTrue(any("LỆCH THỜI ĐẠI" in v for v in rep_bad["violations"]))

        good_plan = {
            "scenes": [
                {
                    "scene_id": "s_hist",
                    "narration": "1965年の独立当時、シンガポールの一人当たりGDPはわずか516ドルでした。",
                    "visual_intent": "1965年シンガポール歴史写真",
                    "shots": [
                        {
                            "source_image_path": str(ROOT_DIR / "runs" / "map_keizai_jp" / "ep00_sample_singapore_gdp" / "sources" / "archival_1965" / "singapore_1965_a.jpg"),
                            "start": 0.0,
                            "end": 4.0,
                            "era_verified": "archival",
                            "spoken_anchor": "1965年の独立当時",
                            "visual_verified": "1960年代シンガポール川の木造船を写した歴史写真（Public Domain）",
                        }
                    ],
                }
            ]
        }
        rep_good = audit_scenes_semantic_alignment(good_plan, require_scenes=True)
        self.assertFalse(any("LỆCH THỜI ĐẠI" in v for v in rep_good["violations"]))

    def test_06_strict_license_gate_rejects_standard_youtube_and_approves_cc_pd(self) -> None:
        from compliance_guard import audit_source_candidates

        with tempfile.TemporaryDirectory() as td:
            cand_p = Path(td) / "candidates.json"
            out_p = Path(td) / "approved.json"
            cand_p.write_text(
                json.dumps(
                    {
                        "candidates": [
                            {
                                "source_id": "yt:std_drone_1",
                                "url": "https://www.youtube.com/watch?v=std12345678",
                                "title": "Singapore Skyline 4K Drone",
                                "channel": "Random Creator",
                                "duration_sec": 90.0,
                                "license": "",
                            },
                            {
                                "source_id": "yt:cc_river_2",
                                "url": "https://www.youtube.com/watch?v=cc123456789",
                                "title": "Singapore Historic Footage",
                                "channel": "Archive Channel",
                                "duration_sec": 60.0,
                                "license": "Creative Commons Attribution license (reuse allowed)",
                            },
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = audit_source_candidates(cand_p, out_p, strict_license=True)
            verdicts = {x["source_id"]: x["compliance_verdict"] for x in res["all_audited"]}
            self.assertEqual(verdicts["yt:std_drone_1"], "REJECTED")
            self.assertEqual(verdicts["yt:cc_river_2"], "APPROVED")

    def test_07_write_post_package_renders_ja_source_credits(self) -> None:
        from video_builder import write_post_package

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            out_md = td_p / "post_package.md"
            fake_mp4 = td_p / "final_long_16x9.mp4"
            fake_mp4.write_bytes(b"")
            plan = {
                "project_name": "test_ja_credits",
                "target_market": "ja",
                "video_format": "long_16x9",
                "title_options": ["【地図でわかる】テスト動画", "テスト2", "テスト3"],
                "video_description": "世界経済の仕組みを解説します。",
                "source_credits": [
                    "Photo: Singapore-River-mid1960s.jpg (Wikimedia Commons, Public Domain) <ok>"
                ],
                "hashtags": ["#地図でわかる", "#世界経済"],
            }
            thumb_stub = {
                "thumbnail_path": str(td_p / "thumbnail_16x9.jpg"),
                "width": 1280,
                "height": 720,
                "size_kb": 120.0,
                "bg_source": "image:bg.png",
                "kicker": "地図でわかる",
                "highlight_metric": "175倍",
                "headline": "テスト",
            }
            write_post_package(plan, fake_mp4, 77.0, out_md, thumb_info=thumb_stub)
            txt = out_md.read_text(encoding="utf-8")
            self.assertIn("出典・素材クレジット:", txt)
            self.assertIn("Wikimedia Commons, Public Domain", txt)
            self.assertNotIn("<", txt)
            self.assertNotIn(">", txt.replace("> ", ""))

    def test_08_ja_editorial_audience_and_packaging_guards(self) -> None:
        from ja_editorial import audit_japanese_editorial_quality

        # 1) Broken bracket, hashtag in title, #クレディスイス bleed, #組織論 cohort mismatch, promo-only pinned_comment
        bad_short_plan = {
            "channel_id": "hokai_keizai_jp",
            "video_format": "short_9x16",
            "title": "組織崩壊】30万円の最新洗濯機より5万円の単機能モデルが選ばれる理由 #組織論 #クレディスイス",
            "title_options": [
                "組織崩壊】30万円の最新洗濯機より5万円の単機能モデルが選ばれる理由 #組織論 #クレディスイス"
            ],
            "hashtags": ["#最新家電", "#組織論", "#クレディスイス"],
            "pinned_comment": "完全版は下の関連動画からぜひご覧ください！",
            "scenes": [
                {"scene_id": f"s0{i}", "narration": "最新の洗濯機が壊れやすい話題です。", "shots": []}
                for i in range(1, 6)
            ],
        }
        bad_rep = audit_japanese_editorial_quality(bad_short_plan, channel_id="hokai_keizai_jp")
        self.assertFalse(bad_rep["passed"])
        joined_err = "\n".join(bad_rep["errors"])
        self.assertIn("[JA-BRACKET-BROKEN]", joined_err)
        self.assertIn("[JA-TITLE-HASHTAG]", joined_err)
        self.assertIn("[JA-EPISODE-TAG-BLEED]", joined_err)
        self.assertIn("[JA-COHORT-MISMATCH]", joined_err)
        self.assertIn("[JA-NORM-VS-TRAP]", joined_err)
        self.assertIn("[JA-DEBATE-HOOK]", joined_err)

        # 2) Clean domestic household Short with JEMA/内閣府 benchmark + warranty clause + yardstick debate hook
        good_short_plan = {
            "channel_id": "hokai_keizai_jp",
            "video_format": "short_9x16",
            "title": "【買い替えの罠】なぜ30万円の最新洗濯機ほど保証明けに詰むのか？",
            "title_options": [
                "【買い替えの罠】なぜ30万円の最新洗濯機ほど保証明けに詰むのか？",
                "本体保証1年と部品保有6年の壁｜「単機能モデル」へ戻る構造的理由",
            ],
            "hashtags": ["#最新家電", "#家計防衛", "#経済解説"],
            "pinned_comment": "内閣府の調査では洗濯機の世帯平均は約10.1年ですが、皆さんのご自宅の洗濯機は何年目ですか？",
            "scenes": [
                {"scene_id": "s01", "narration": "30万円のドラム式洗濯機がわずか6年で修理不能になる理由をご存じでしょうか。", "shots": []},
                {"scene_id": "s02", "narration": "メーカー本体保証は1年、JEMAの標準使用期間は7年、内閣府調査の平均は10.1年です。", "shots": []},
                {"scene_id": "s03", "narration": "しかし製造終了から6年で補修用部品の保有期間が切れ、基板交換5万円の壁に直面します。", "shots": []},
                {"scene_id": "s04", "narration": "だからこそWi-Fiを省いた5万円の単機能モデルへ戻る世帯が増えています。", "shots": []},
                {"scene_id": "s05", "narration": "ご自宅の洗濯機は何年目ですか？新車の残クレの罠は関連動画で解説しています。", "shots": []},
            ],
        }
        good_rep = audit_japanese_editorial_quality(good_short_plan, channel_id="hokai_keizai_jp")
        self.assertTrue(good_rep["passed"], good_rep["errors"])
        self.assertEqual(good_rep["errors"], [])

    def test_09_japanese_short_kinsoku_telop_and_unit_highlight(self) -> None:
        from video_builder import parse_srt_and_split_short_cues, write_ass

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            srt_p = td_p / "sample_ja.srt"
            ass_p = td_p / "sample_ja.ass"
            srt_p.write_text(
                "1\n00:00:00,100 --> 00:00:03,200\n30万円で買った最新のドラム 式洗濯機が、\n\n"
                "2\n00:00:03,250 --> 00:00:06,400\n、わずか 6年目で「修理不能」になります。\n",
                encoding="utf-8",
            )
            cues = parse_srt_and_split_short_cues(srt_p, aspect_mode="short_9x16")
            self.assertGreaterEqual(len(cues), 2)
            for c in cues:
                txt = c["text"]
                self.assertNotIn("ドラム 式", txt)
                self.assertFalse(txt.startswith(("、", "。", "」")), f"Kinsoku start violation: {txt}")
                self.assertFalse(txt.endswith(("「", "『", "（")), f"Kinsoku end violation: {txt}")

            write_ass(
                cues,
                hook_banner="",
                total_dur=6.5,
                ass_path=ass_p,
                brand_tag="@HokaiKozoJP",
                aspect_mode="short_9x16",
                burn_subtitles=True,
                target_market="ja",
                subtitle_font="Yu Gothic",
            )
            ass_txt = ass_p.read_text(encoding="utf-8-sig")
            # Bold 76px telop + 136px right margin clearing Shorts UI action rail, 475px above bottom UI
            self.assertIn("Style: SubStyle,Yu Gothic,76,", ass_txt)
            self.assertIn(",52,136,475,1", ass_txt)
            # Full number+counter `30万円` highlighted together as one gold span
            self.assertIn("{\\c&H003BD4FF&}30万円{\\c&H00FAF8F5&}", ass_txt)

    def test_10_anti_red_overuse_guard_75_20_5(self) -> None:
        from channel_manager import load_channel_dna
        from graphics_guard import audit_graphics_and_visual_mix

        dna = load_channel_dna("hokai_keizai_jp")
        # 5 graphic overlays where 3/5 (60% > 25%) spam red + 3 consecutive red + 1 garish #E60012
        red_heavy_clips = [
            {
                "synthetic_card": True,
                "duration_sec": 3.5,
                "kinetic_overlay": {
                    "mode": "spec_counter",
                    "theme": "tactile_doc_dark",
                    "label": f"指標{i}",
                    "target_value": 15,
                    "accent_rgb": [230, 0, 18] if i == 1 else ([200, 75, 49] if i <= 3 else [240, 189, 79]),
                },
            }
            for i in range(1, 6)
        ]
        rep_bad = audit_graphics_and_visual_mix(
            {"channel_id": "hokai_keizai_jp", "video_format": "short_9x16"},
            dna,
            red_heavy_clips,
            max_allowed_cut=5.5,
            min_cuts=20,
        )
        joined_v = "\n".join(rep_bad["violations"])
        self.assertIn("MÀU ĐỎ CHÓI BỊ CẤM", joined_v)
        self.assertIn("LẠM DỤNG MÀU ĐỎ TRONG ĐỒ HỌA", joined_v)
        self.assertIn("LẶP MÀU ĐỎ LIÊN TIẾP", joined_v)

        # Clean 75/20/5 mix: 4 Gold/Steel-Blue + 1 muted editorial terracotta (#C84B31 = 20% <= 25%)
        restrained_clips = [
            {
                "synthetic_card": True,
                "duration_sec": 3.5,
                "kinetic_overlay": {
                    "mode": "spec_counter",
                    "theme": "tactile_doc_dark",
                    "label": f"指標{i}",
                    "target_value": 15,
                    "accent_rgb": [200, 75, 49] if i == 4 else ([56, 130, 186] if i % 2 == 0 else [240, 189, 79]),
                },
            }
            for i in range(1, 6)
        ]
        rep_ok = audit_graphics_and_visual_mix(
            {"channel_id": "hokai_keizai_jp", "video_format": "short_9x16"},
            dna,
            restrained_clips,
            max_allowed_cut=5.5,
            min_cuts=20,
        )
        self.assertEqual(rep_ok["violations"], [])

    def test_11_restore_ja_word_events_to_display_spaced_and_glued_tokens(self) -> None:
        from ja_editorial import prepare_ja_tts_text, restore_ja_word_events_to_display

        # Case 1: Hiragana reading glued onto surrounding tokens ("ないせんきゅう" / "ごじゅうごねんな")
        s1 = "AIもセンサーもない1955年、なぜこの日本の電気釜は「ご飯が炊けた瞬間」を知っていたのか？"
        notes1 = {"1955年": "せんきゅうひゃくごじゅうごねん", "AI": "エーアイ", "電気釜": "でんきがま"}
        _, map1, _ = prepare_ja_tts_text(s1, extra_entries=notes1)
        evs1 = [
            {"start": 0.0, "end": 0.4, "text": "エーアイ"},
            {"start": 0.4, "end": 0.9, "text": "もセンサーも"},
            {"start": 0.9, "end": 1.5, "text": "ないせんきゅう"},
            {"start": 1.5, "end": 1.8, "text": "ひゃく"},
            {"start": 1.8, "end": 2.6, "text": "ごじゅうごねんな"},
            {"start": 2.6, "end": 3.4, "text": "ぜこの日本の"},
            {"start": 3.4, "end": 4.0, "text": "でんきがま"},
            {"start": 4.0, "end": 4.2, "text": "は"},
            {"start": 4.2, "end": 5.3, "text": "ご飯が炊けた瞬間"},
            {"start": 5.3, "end": 6.4, "text": "を知っていたのか"},
        ]
        restored1 = restore_ja_word_events_to_display(s1, map1, evs1)
        self.assertEqual("".join(x["text"] for x in restored1), s1)
        self.assertNotIn("せんきゅう", "".join(x["text"] for x in restored1))

        # Case 2: Spaced readings ("とうしば イーアールよん", "やまだ しょうご") + middle dot ("東京・大田区") + adjacent quotes
        s2 = "東京・大田区の山田正吾氏が挑んだ自動式電気釜、「東芝 ER-4」の記録です。"
        notes2 = {
            "山田正吾": "やまだ しょうご",
            "自動式電気釜": "じどうしきでんきがま",
            "東芝 ER-4": "とうしば イーアールよん",
            "ER-4": "イーアールよん",
        }
        _, map2, _ = prepare_ja_tts_text(s2, extra_entries=notes2)
        evs2 = [
            {"start": 0.0, "end": 0.5, "text": "東京"},
            {"start": 0.5, "end": 1.1, "text": "大田区の"},
            {"start": 1.1, "end": 1.5, "text": "やまだ"},
            {"start": 1.5, "end": 1.9, "text": "しょうご"},
            {"start": 1.9, "end": 2.5, "text": "氏が挑んだ"},
            {"start": 2.5, "end": 3.4, "text": "じどうしきでんきがま"},
            {"start": 3.5, "end": 4.0, "text": "とうしば"},
            {"start": 4.0, "end": 4.7, "text": "イーアールよん"},
            {"start": 4.7, "end": 5.5, "text": "の記録です"},
        ]
        restored2 = restore_ja_word_events_to_display(s2, map2, evs2)
        self.assertEqual("".join(x["text"] for x in restored2), s2)
        self.assertIn("「東芝 ER-4」", [x["text"] for x in restored2])


if __name__ == "__main__":
    unittest.main(verbosity=2)
