import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _make_sample_mp4(out_path: Path, *, duration: float = 4.0, color_mode: str = "moving") -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if color_mode == "black":
        src = f"color=c=black:s=1280x720:r=30:d={duration}"
    elif color_mode == "freeze":
        src = f"color=c=0x224466:s=1280x720:r=30:d={duration}"
    else:
        src = f"testsrc2=size=1280x720:rate=30:d={duration}"
    subprocess.run(
        ["ffmpeg", "-y", "-f", "lavfi", "-i", src, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)],
        capture_output=True,
        check=True,
    )


class TestMultichannelGuardrails(unittest.TestCase):
    def test_01_market_lock_and_doc_renderer_sovereignty(self) -> None:
        from compliance_guard import audit_script_plan
        from doc_renderer import _enforce_doc_map_sovereignty

        with self.assertRaises(ValueError):
            _enforce_doc_map_sovereignty({"show_vn_islands": False})

        enforced = _enforce_doc_map_sovereignty({"highlight_regions": ["VNM"]})
        self.assertTrue(enforced["show_vn_islands"])

        ja_allowed = _enforce_doc_map_sovereignty(
            {"target_market": "ja", "map_standard": "international", "show_vn_islands": False}
        )
        self.assertFalse(ja_allowed["show_vn_islands"])

        # Vietnam channels (goc_nhin_vu, conflict_osint, tech_decode) MUST block plan overriding target_market/map_standard
        for cid in ("goc_nhin_vu", "conflict_osint", "tech_decode"):
            with tempfile.TemporaryDirectory() as tmp:
                p = Path(tmp) / "script_plan.json"
                p.write_text(
                    json.dumps(
                        {
                            "channel_id": cid,
                            "target_market": "ja",
                            "map_standard": "international",
                            "narration_text": "Phân tích chuỗi cung ứng khu vực Đông Nam Á với 24% tăng trưởng.",
                            "clips": [],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                rep = audit_script_plan(p)
                self.assertFalse(rep["passed"], cid)
                self.assertTrue(
                    any("KHÓA THỊ TRƯỜNG KÊNH" in v for v in rep["hard_violations"]),
                    f"{cid}: {rep['hard_violations']}",
                )

    def test_02_project_isolation_images_nested_and_forged_generated(self) -> None:
        from project_isolation import RUNS_DIR, audit_project_source_isolation, is_trusted_generated_manifest

        self.assertFalse(
            is_trusted_generated_manifest(
                {"source_type": "generated_tactical_hud", "original_url": "https://www.youtube.com/watch?v=abc123def45"}
            )[0]
        )
        self.assertFalse(is_trusted_generated_manifest({"source_type": "generated_tactical_hud"})[0])
        self.assertTrue(
            is_trusted_generated_manifest(
                {"source_type": "generated_tactical_hud", "generator_script": "tactical_graphics.py"}
            )[0]
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ep_a = root / "ep_a"
            ep_b = root / "ep_b"
            (ep_a / "sources" / "src1").mkdir(parents=True, exist_ok=True)
            (ep_b / "sources" / "src_b").mkdir(parents=True, exist_ok=True)

            img_foreign = ep_b / "sources" / "src_b" / "foreign.png"
            img_foreign.write_bytes(b"fake_png")
            vid_nested = ep_b / "sources" / "src_b" / "nested.mp4"
            vid_nested.write_bytes(b"fake_mp4")

            forged_vid = ep_a / "sources" / "src1" / "forged.mp4"
            forged_vid.write_bytes(b"fake_mp4")
            (ep_a / "sources" / "src1" / "manifest.json").write_text(
                json.dumps(
                    {
                        "source_type": "generated_tactical_hud",
                        "original_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    }
                ),
                encoding="utf-8",
            )

            plan_p = ep_a / "script_plan.json"
            plan = {
                "channel_id": "tech_decode",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "Kiểm tra ảnh ngoại lai và nguồn giả mạo.",
                        "shots": [
                            {"source_image_path": str(img_foreign), "start": 0, "end": 2, "visual_verified": "Ảnh lạ"},
                            {
                                "remotion": {"composition": "KineticHeadline", "props": {"bgVideo": str(vid_nested)}},
                                "start": 0,
                                "end": 2,
                                "visual_verified": "Remotion lồng video ngoại",
                            },
                            {"source_video_path": str(forged_vid), "start": 0, "end": 2, "visual_verified": "Video giả mạo"},
                        ],
                    }
                ],
            }
            rep = audit_project_source_isolation(plan, plan_p, check_used_db=False, check_sibling_manifests=False)
            self.assertFalse(rep["passed"])
            self.assertGreaterEqual(rep["foreign_sources_count"], 2)
            self.assertEqual(rep["forged_generated_count"], 1)
            self.assertTrue(any("GIẢ MẠO NGUỒN TỰ SINH" in v for v in rep["violations"]))
            self.assertTrue(RUNS_DIR.name == "runs")

    def test_03_graphics_guard_blocks_ai_slop_and_low_broll_mix(self) -> None:
        from channel_manager import load_channel_dna
        from graphics_guard import audit_graphics_and_visual_mix

        dna = load_channel_dna("conflict_osint")
        clips = []
        for i in range(12):
            clips.append(
                {
                    "source_type": "synthetic_card",
                    "remotion": {
                        "composition": "CustomNeonWidget",
                        "props": {
                            "headline": "Bứt phá 🚀",
                            "palette": "cyber_neon",
                            "bg": "#0d131f",
                            "borderRadius": 28,
                            "easing": "linear",
                            "idleWobble": True,
                        },
                    },
                    "visual_layer": {"type": "chart", "chart_type": "numbered_grid"},
                    "start": 0.0,
                    "end": 3.0,
                }
            )
        plan = {
            "channel_id": "conflict_osint",
            "video_format": "short_9x16",
            "thumbnail": {"headline": "Cảnh báo 🔥"},
            "clips": clips,
        }
        rep = audit_graphics_and_visual_mix(plan, dna, clips, max_allowed_cut=4.5, min_cuts=12)
        self.assertFalse(rep["passed"])
        joined = "\n".join(rep["violations"])
        self.assertIn("REMOTION NGOÀI WHITELIST", joined)
        self.assertIn("AI-SLOP EMOJI", joined)
        self.assertIn("AI-SLOP PALETTE", joined)
        self.assertIn("AI-SLOP COLOR", joined)
        self.assertIn("AI-SLOP BO GÓC LỚN", joined)
        self.assertIn("AI-SLOP EASING", joined)
        self.assertIn("AI-SLOP EFFECT", joined)
        self.assertIn("BIỂU ĐỒ NGOÀI CHUẨN", joined)
        self.assertIn("THIẾU B-ROLL THỰC TẾ", joined)

    def test_04_visual_matcher_blocks_fake_anchor_numeric_mismatch_and_watermark_bypass(self) -> None:
        from visual_matcher import audit_scenes_semantic_alignment

        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "ep_vm"
            src_dir = ep / "sources" / "src1"
            (src_dir / "shot_grid").mkdir(parents=True, exist_ok=True)
            mp4 = src_dir / "raw_video.mp4"
            _make_sample_mp4(mp4, duration=3.0)
            (src_dir / "manifest.json").write_text(
                json.dumps({"title": "Shutterstock preview drone factory", "source_type": "youtube"}),
                encoding="utf-8",
            )
            (src_dir / "shot_grid" / "grid_index.json").write_text(
                json.dumps({"frames": [{"timestamp_sec": 1.0}], "watermark_report": {"watermark_suspected": False}}),
                encoding="utf-8",
            )

            plan_p = ep / "script_plan.json"
            plan = {
                "channel_id": "tech_decode",
                "video_format": "short_9x16",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "Nhà máy sản xuất tự động giảm 25% chi phí vận hành trong năm đầu tiên.",
                        "shots": [
                            {
                                "source_video_path": str(mp4),
                                "start": 0.0,
                                "end": 2.5,
                                "visual_verified": "Dây chuyền robot tự động trong nhà máy",
                                "watermark_cleared": True,
                            },
                            {
                                "source_video_path": str(mp4),
                                "start": 0.0,
                                "end": 2.5,
                                "spoken_anchor": "câu bịa đặt hoàn toàn không tồn tại",
                                "visual_verified": "Bảng số liệu chi phí nhà máy",
                                "kinetic_overlay": {"mode": "spec_counter", "label": "CHI PHÍ", "target_value": 999},
                            },
                            {
                                "source_video_path": str(mp4),
                                "start": 0.0,
                                "end": 2.5,
                                "visual_verified": "Kỹ sư kiểm tra robot",
                            },
                        ],
                    }
                ],
            }
            rep = audit_scenes_semantic_alignment(plan, require_scenes=True, plan_path=plan_p)
            self.assertFalse(rep["passed"])
            joined = "\n".join(rep["violations"])
            self.assertIn("NGUỒN DÍNH WATERMARK/STOCK", joined)
            self.assertIn("SPOKEN_ANCHOR GIẢ", joined)
            self.assertIn("CHỈ SỐ LỆCH PHÂN CẢNH", joined)

    def test_05_video_builder_gates_skip_compliance_approval_and_verify_sheet(self) -> None:
        from commentary_studio import cmd_approve_brief
        from video_builder import _enforce_pre_build_gates, build_pipeline
        from channel_manager import load_channel_dna

        dna_vu = load_channel_dna("goc_nhin_vu")
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "20261203_test_vu"
            long_dir = ep / "long"
            long_dir.mkdir(parents=True, exist_ok=True)
            (ep / "vu_brief.json").write_text(
                json.dumps({"topic": "Test", "vu_raw_thesis": "Ý gốc", "user_approved": False}),
                encoding="utf-8",
            )
            plan_p = long_dir / "script_plan.json"
            plan = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "topic": "Lời nguyền sao Michelin",
                "scenes": [
                    {"scene_id": f"s{i}", "narration": "Tôi thấy chi phí 10%.", "shots": []}
                    for i in range(1, 4)
                ],
            }
            plan_p.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            # 1. --skip-compliance without reason MUST fail
            with self.assertRaises(RuntimeError) as ctx1:
                asyncio.run(build_pipeline(plan_p, skip_compliance=True))
            self.assertIn("--skip-compliance", str(ctx1.exception))

            # 2. Unapproved vu_brief.json MUST fail
            with self.assertRaises(RuntimeError) as ctx2:
                _enforce_pre_build_gates(
                    plan=plan,
                    plan_path=plan_p,
                    run_dir=long_dir,
                    episode_root=ep,
                    dna=dna_vu,
                    skip_compliance=False,
                    skip_post_qa=False,
                    emergency_override_reason="",
                    only_metadata=False,
                )
            self.assertIn("CHƯA ĐƯỢC NGƯỜI DÙNG PHÊ DUYỆT", str(ctx2.exception))

            # 3. Approve brief -> next gate catches missing verify_sheet_01.jpg
            cmd_approve_brief(ep, note="Đã chốt")
            with self.assertRaises(RuntimeError) as ctx3:
                _enforce_pre_build_gates(
                    plan=plan,
                    plan_path=plan_p,
                    run_dir=long_dir,
                    episode_root=ep,
                    dna=dna_vu,
                    skip_compliance=False,
                    skip_post_qa=False,
                    emergency_override_reason="",
                    only_metadata=False,
                )
            self.assertIn("CHƯA XUẤT VERIFY SHEET", str(ctx3.exception))

            # 4. Create verify_sheet_01.jpg -> next gate catches missing script_review_report.md
            (long_dir / "verify_sheets").mkdir(parents=True, exist_ok=True)
            (long_dir / "verify_sheets" / "verify_sheet_01.jpg").write_bytes(b"jpg")
            with self.assertRaises(RuntimeError) as ctx4:
                _enforce_pre_build_gates(
                    plan=plan,
                    plan_path=plan_p,
                    run_dir=long_dir,
                    episode_root=ep,
                    dna=dna_vu,
                    skip_compliance=False,
                    skip_post_qa=False,
                    emergency_override_reason="",
                    only_metadata=False,
                )
            self.assertIn("CHƯA QUA CỔNG REVIEW KỊCH BẢN ĐỘC LẬP", str(ctx4.exception))

            # 5. REVISE_REQUIRED script_review_report.md MUST still block
            (ep / "script_review_report.md").write_text(
                "# Independent Script Review Report\n"
                "- Channel: goc_nhin_vu\n"
                "- Overall Score: 72/100\n"
                "- Counts: Critical: 1 | High: 1 | Medium: 0\n"
                "## Findings\n"
                "- [Critical] Scene 2: Lệch phép tính quy đổi số liệu cần sửa trước khi duyệt.\n"
                "Status: REVISE_REQUIRED\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as ctx5:
                _enforce_pre_build_gates(
                    plan=plan,
                    plan_path=plan_p,
                    run_dir=long_dir,
                    episode_root=ep,
                    dna=dna_vu,
                    skip_compliance=False,
                    skip_post_qa=False,
                    emergency_override_reason="",
                    only_metadata=False,
                )
            self.assertIn("REVISE_REQUIRED", str(ctx5.exception))

            # 6. PASSED script_review_report.md -> all pre-build gates pass
            (ep / "script_review_report.md").write_text(
                "# Independent Script Review Report\n"
                "- Channel: goc_nhin_vu\n"
                "- Reviewer: Independent Subagent (research)\n"
                "- Overall Score: 90/100\n"
                "- Counts: Critical: 0 | High: 0 | Medium: 1\n"
                "## 5-Axis Scorecard\n"
                "1. Logic: 23/25 | 2. Fact: 23/25 | 3. Hook: 18/20 | 4. TTS: 13/15 | 5. Packaging: 13/15\n"
                "## Revisions Applied\n"
                "- Đã sửa dứt điểm lỗi phép tính quy đổi tại Scene 2 và đồng bộ số liệu với bài viết.\n"
                "Status: PASSED\n",
                encoding="utf-8",
            )
            _enforce_pre_build_gates(
                plan=plan,
                plan_path=plan_p,
                run_dir=long_dir,
                episode_root=ep,
                dna=dna_vu,
                skip_compliance=False,
                skip_post_qa=False,
                emergency_override_reason="",
                only_metadata=False,
            )

    def test_06_post_render_qa_detects_clean_vs_black_and_freeze(self) -> None:
        from post_render_qa import run_post_render_qa

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            clean_mp4 = tdir / "clean.mp4"
            black_mp4 = tdir / "black.mp4"
            freeze_mp4 = tdir / "freeze.mp4"
            _make_sample_mp4(clean_mp4, duration=3.0, color_mode="moving")
            _make_sample_mp4(black_mp4, duration=2.5, color_mode="black")
            _make_sample_mp4(freeze_mp4, duration=3.5, color_mode="freeze")

            rep_ok = run_post_render_qa(clean_mp4, None, tdir / "qa_ok", max_freeze_sec=2.0)
            self.assertTrue(rep_ok["passed"], rep_ok)
            self.assertTrue(Path(rep_ok["qa_preview_sheet"]).is_file())

            rep_blk = run_post_render_qa(black_mp4, None, tdir / "qa_blk", max_freeze_sec=2.0)
            self.assertFalse(rep_blk["passed"])
            self.assertGreater(rep_blk["black_frames_count"], 0)

            rep_frz = run_post_render_qa(freeze_mp4, None, tdir / "qa_frz", max_freeze_sec=2.0)
            self.assertFalse(rep_frz["passed"])
            self.assertGreater(rep_frz["freeze_gt_limit_count"], 0)

    def test_07_video_first_static_image_cap_and_consecutive_slide_gate(self) -> None:
        from channel_manager import load_channel_dna
        from graphics_guard import audit_graphics_and_visual_mix

        import copy

        # goc_nhin_vu now runs `explainer_motion_2d` with its own static-image overrides; pin the pure
        # Video-First archetype defaults (static <= 15%, <= 2 consecutive) so this gate test does not
        # depend on which archetype/thresholds a live channel currently uses.
        dna_vu = copy.deepcopy(load_channel_dna("goc_nhin_vu"))
        dna_vu["compliance_policy"] = {
            "production_archetype": "editorial_commentary",
            # Mixed slide/static-image chains are a per-channel knob (off by default in archetype)
            "max_consecutive_synth_shots": 2,
        }
        dna_vu["production_archetype"] = "editorial_commentary"
        dna_vu.pop("dual_video_streams", None)
        real_clip = {"source_video_path": "sources/source_01/raw_video.mp4", "start": 0.0, "end": 3.0}
        real_overlay_clip = {
            "source_video_path": "sources/source_01/raw_video.mp4",
            "start": 3.0,
            "end": 6.0,
            "kinetic_overlay": {"mode": "spec_counter", "label": "TĂNG TRƯỞNG", "target_value": 35},
        }
        static_img_clip = {"source_image_path": "sources/source_photo_01/photo.jpg", "start": 0.0, "end": 3.0}
        slide_clip = {
            "source_type": "synthetic_card",
            "kinetic_overlay": {"mode": "bar_chart", "title": "So sánh", "items": [{"label": "A", "value": 10}]},
            "start": 0.0,
            "end": 3.0,
        }

        # Case A: Too many static images (3/12 = 25% > 12%) + 3 consecutive slides/images (> 2 max)
        clips_bad = [real_clip] * 9 + [static_img_clip, slide_clip, static_img_clip]
        plan_bad = {"channel_id": "goc_nhin_vu", "video_format": "long_16x9", "clips": clips_bad}
        rep_bad = audit_graphics_and_visual_mix(plan_bad, dna_vu, clips_bad, max_allowed_cut=6.0, min_cuts=12)
        self.assertFalse(rep_bad["passed"])
        joined_bad = "\n".join(rep_bad["violations"])
        self.assertIn("LẠM DỤNG ẢNH TĨNH", joined_bad)
        self.assertIn("CHUỖI SLIDE/ẢNH TĨNH LIÊN TIẾP", joined_bad)

        # Case B: Video-First pass (real video + transparent kinetic_overlay >= 75%, static <= 8.3%, consecutive <= 1)
        clips_ok = [
            real_clip, real_overlay_clip, real_clip, slide_clip,
            real_clip, real_overlay_clip, real_clip, static_img_clip,
            real_clip, real_overlay_clip, real_clip, slide_clip,
        ]
        plan_ok = {"channel_id": "goc_nhin_vu", "video_format": "long_16x9", "clips": clips_ok}
        rep_ok = audit_graphics_and_visual_mix(plan_ok, dna_vu, clips_ok, max_allowed_cut=6.0, min_cuts=12)
        self.assertTrue(rep_ok["passed"], rep_ok["violations"])
        self.assertGreaterEqual(rep_ok["real_broll_ratio"], 0.75)
        self.assertLessEqual(rep_ok["static_image_ratio"], 0.12)
        self.assertEqual(rep_ok["max_consecutive_static_shots"], 1)

    def test_08_content_first_duration_allows_out_of_range_but_blocks_empty_scripts(self) -> None:
        from channel_manager import get_conn, get_status_payload, load_channel_dna
        from commentary_studio import _audit_single_script_draft
        from compliance_guard import audit_script_plan

        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            # Case A: Shorter than channel target_word_count (e.g. 60 words vs 195-310) -> NO hard length violation, only warning
            plan_short = {
                "channel_id": "tech_decode",
                "video_format": "short_9x16",
                "narration_text": (
                    "Nhà máy bán dẫn dùng máy quang khắc EUV tiêu thụ 1.2 megawatt điện mỗi giờ, "
                    "tức là gấp 4 lần thế hệ trước đó. Nếu nhìn vào hóa đơn năng lượng của 10 xưởng lớn nhất, "
                    "chi phí vận hành đã tăng 35% chỉ trong 3 năm, đơn giản là vì độ chính xác quang học đòi hỏi nguồn tia cực tím cực mạnh."
                ),
                "clips": [
                    {"remotion": {"composition": "KineticHeadline", "props": {"headline": "EUV 1.2 MW"}}, "start": 0.0, "end": 2.5},
                    {"remotion": {"composition": "KineticHeadline", "props": {"headline": "Chi phí tăng 35%"}}, "start": 0.0, "end": 2.5},
                    {"remotion": {"composition": "KineticHeadline", "props": {"headline": "3 năm qua"}}, "start": 0.0, "end": 2.5},
                ],
            }
            p_short = tdir / "plan_short.json"
            p_short.write_text(json.dumps(plan_short, ensure_ascii=False), encoding="utf-8")
            rep_short = audit_script_plan(p_short)
            self.assertFalse(any("Độ dài kịch bản" in v for v in rep_short["hard_violations"]), rep_short["hard_violations"])
            self.assertFalse(any("Số nhát cắt quá ít" in v for v in rep_short["hard_violations"]), rep_short["hard_violations"])
            self.assertTrue(any("Content-First Duration" in w for w in rep_short["warnings"]), rep_short["warnings"])

            # Case B: Broken / empty script (< 40 words) MUST still be hard-blocked
            plan_empty = {**plan_short, "narration_text": "Quá ngắn chỉ có vài chữ."}
            p_empty = tdir / "plan_empty.json"
            p_empty.write_text(json.dumps(plan_empty, ensure_ascii=False), encoding="utf-8")
            rep_empty = audit_script_plan(p_empty)
            self.assertTrue(any("Kịch bản quá ngắn hoặc rỗng" in v for v in rep_empty["hard_violations"]), rep_empty["hard_violations"])

            # Case C: Japanese channel (`map_keizai_jp`) natural-length script (< 4200 chars) -> warning only, no hard length violation
            ja_short = {
                "channel_id": "map_keizai_jp",
                "video_format": "long_16x9",
                "target_market": "ja",
                "map_standard": "international",
                "narration_text": "2008年のEUの名目GDPは約19兆2700億ドルでしたが、2025年はアメリカの約69%にとどまり、ガス価格は3倍から5倍へ上昇しました。" * 6,
                "clips": [
                    {"remotion": {"composition": "KineticHeadline", "props": {"headline": f"Shot {i}"}}, "start": 0.0, "end": 3.0}
                    for i in range(1, 5)
                ],
            }
            p_ja = tdir / "plan_ja_short.json"
            p_ja.write_text(json.dumps(ja_short, ensure_ascii=False), encoding="utf-8")
            rep_ja = audit_script_plan(p_ja)
            self.assertFalse(any("Độ dài kịch bản" in v for v in rep_ja["hard_violations"]), rep_ja["hard_violations"])
            self.assertTrue(any("Content-First Duration" in w for w in rep_ja["warnings"]), rep_ja["warnings"])

            # Case D: commentary_studio._audit_single_script_draft also warns instead of blocking natural-length drafts
            dna_vu = load_channel_dna("goc_nhin_vu")
            conn_vu = get_conn("goc_nhin_vu")
            try:
                status_vu = get_status_payload(conn_vu, "goc_nhin_vu")
            finally:
                conn_vu.close()
            vu_draft_p = tdir / "script_draft.json"
            vu_draft_p.write_text(
                json.dumps(
                    {
                        "channel_id": "goc_nhin_vu",
                        "video_format": "long_16x9",
                        "voice": "Thanh Bình",
                        "title_options": ["Vì sao giá điện công nghiệp tăng 25%?", "Chi phí điện công nghiệp 2026"],
                        "video_description": "Phân tích thực chứng về chi phí điện công nghiệp và tác động tới doanh nghiệp vừa và nhỏ.",
                        "thumbnail": {"kicker": "GÓC NHÌN", "highlight_metric": "25%", "headline": "Chi phí điện tăng mạnh"},
                        "narrative_archetype": status_vu["narrative_rotation"]["recommended_next_archetype"],
                        "pinned_comment": "Theo bạn doanh nghiệp nhỏ nên cắt giảm chi phí hay đầu tư tự chủ năng lượng?",
                        "scenes": [
                            {
                                "scene_id": f"s{i}",
                                "narration": (
                                    "Tôi nhìn thấy 25% chi phí nhà xưởng đang dồn vào tiền điện mỗi tháng, "
                                    "tức là cứ 4 đồng doanh thu thì 1 đồng trả cho năng lượng, đơn giản là vì giá nhiên liệu đầu vào neo cao."
                                ),
                                "visual_intent": "Cảnh dây chuyền nhà máy sản xuất thực tế",
                            }
                            for i in range(1, 5)
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            vu_warnings: list[str] = []
            vu_issues, _, _ = _audit_single_script_draft(
                vu_draft_p,
                "long_16x9",
                "goc_nhin_vu",
                dna_vu,
                status_vu,
                art_plain="",
                run_slug="test_content_first_vu",
                warnings_out=vu_warnings,
            )
            self.assertFalse(any("nằm ngoài khung chuẩn" in x or "Cần tối thiểu" in x for x in vu_issues), vu_issues)
            self.assertTrue(any("Content-First Duration" in w for w in vu_warnings), vu_warnings)

    def test_09_production_archetypes_decouple_non_editorial_channels(self) -> None:
        from graphics_guard import audit_graphics_and_visual_mix

        # 1. illustrated_storytelling: allows 100% consistent illustrations + noir_mystery palette
        dna_story = {
            "channel_id": "demo_true_crime",
            "compliance_policy": {"production_archetype": "illustrated_storytelling"},
        }
        story_clips = [
            {
                "source_image_path": f"D:/tmp/panel_{i}.png",
                "visual_layer": {"type": "quote", "palette": "noir_mystery", "text": "Manh mối lúc nửa đêm"},
                "start": 0.0,
                "end": 4.0,
            }
            for i in range(12)
        ]
        rep_story = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_story, story_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertTrue(rep_story["passed"], rep_story["violations"])
        self.assertEqual(rep_story["production_archetype"], "illustrated_storytelling")

        # 2. explainer_motion_2d: allows 100% 2D motion + health_calm palette, still blocks AI-slop
        dna_health = {
            "channel_id": "demo_health_2d",
            "compliance_policy": {"production_archetype": "explainer_motion_2d"},
        }
        health_clips = [
            {
                "remotion": {"composition": "MetricCounter", "props": {"palette": "health_calm", "headline": "Giấc ngủ sâu"}},
                "start": 0.0,
                "end": 4.0,
            }
            for _ in range(12)
        ]
        rep_health = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_health, health_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertTrue(rep_health["passed"], rep_health["violations"])

        slop_clips = [
            {
                "remotion": {"composition": "MetricCounter", "props": {"palette": "health_calm", "headline": "Ngủ ngon 🚀"}},
                "start": 0.0,
                "end": 4.0,
            }
            for _ in range(12)
        ]
        rep_slop = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_health, slop_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertFalse(rep_slop["passed"])
        self.assertTrue(any("AI-SLOP EMOJI" in v for v in rep_slop["violations"]))

        # 3. audio_first_ambient: allows long calm ambient shots without cut-length penalty
        dna_audio = {
            "channel_id": "demo_sleep_audio",
            "compliance_policy": {"production_archetype": "audio_first_ambient"},
        }
        audio_clips = [
            {"source_image_path": f"D:/tmp/rain_{i}.png", "start": 0.0, "end": 30.0}
            for i in range(10)
        ]
        rep_audio = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_audio, audio_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertTrue(rep_audio["passed"], rep_audio["violations"])
        self.assertEqual(rep_audio["production_archetype"], "audio_first_ambient")

    def test_10_blind_qa_verdict_gate_and_verify_sheet_labels(self) -> None:
        from channel_manager import load_channel_dna
        from commentary_studio import cmd_approve_brief
        from shot_asset_hunter import derive_beat_queries
        from video_builder import _enforce_pre_build_gates
        from visual_matcher import render_plan_verification_sheets

        ctx_queries = derive_beat_queries(
            "Một tấm biển màu đỏ gắn tường",
            episode_context="Lời nguyền sao Michelin tại nhà hàng",
        )
        self.assertTrue(any("michelin" in q.lower() for q in ctx_queries), ctx_queries)

        dna_vu = load_channel_dna("goc_nhin_vu")
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "20261204_test_blind_qa"
            long_dir = ep / "long"
            src1 = ep / "sources" / "src1" / "raw_video.mp4"
            src2 = ep / "sources" / "src2" / "raw_video.mp4"
            _make_sample_mp4(src1, duration=4.0)
            _make_sample_mp4(src2, duration=4.0)
            long_dir.mkdir(parents=True, exist_ok=True)
            (ep / "vu_brief.json").write_text(
                json.dumps({"topic": "Test Blind QA", "vu_raw_thesis": "Ý gốc", "user_approved": False}),
                encoding="utf-8",
            )
            cmd_approve_brief(ep, note="Đã chốt")
            (ep / "script_review_report.md").write_text(
                "# Independent Script Review Report\n"
                "- Channel: goc_nhin_vu\n"
                "- Overall Score: 92/100\n"
                "- Counts: Critical: 0 | High: 0 | Medium: 0\n"
                "## Findings\n"
                "- Không có lỗi logic, số liệu hay nhịp mở bài 0-30s; khẩu ngữ tự nhiên khớp khẩu độ TTS.\n"
                "Status: PASSED\n",
                encoding="utf-8",
            )
            plan_p = long_dir / "script_plan.json"
            plan = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "topic": "Lời nguyền sao Michelin",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "Tôi thấy chi phí 10% tăng rất nhanh.",
                        "shots": [
                            {"source_video_path": str(src1), "start": 0.2, "end": 3.0, "spoken_anchor": "Tôi thấy chi phí"}
                        ],
                    },
                    {
                        "scene_id": "s2",
                        "narration": "Trong bếp chi phí nguyên liệu tăng mạnh.",
                        "shots": [
                            {"source_video_path": str(src2), "start": 0.2, "end": 3.0, "spoken_anchor": "Trong bếp chi phí"}
                        ],
                    },
                    {
                        "scene_id": "s3",
                        "narration": "Biên lợi nhuận thu hẹp từng quý.",
                        "shots": [
                            {"source_video_path": str(src1), "start": 3.1, "end": 3.9, "spoken_anchor": "Biên lợi nhuận"}
                        ],
                    },
                ],
            }
            plan_p.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")

            verify_dir = long_dir / "verify_sheets"
            manifest = render_plan_verification_sheets(plan_p, verify_dir, blind=True)
            self.assertTrue((verify_dir / "blind_verify_sheet_01.jpg").is_file())
            self.assertTrue((verify_dir / "blind_verify_manifest.json").is_file())
            self.assertEqual(manifest.get("global_topic"), "Lời nguyền sao Michelin")
            plan_hash = manifest.get("plan_shots_hash", "")
            self.assertEqual(len(plan_hash), 16, manifest)

            # 1. Missing blind_qa_verdict.json MUST block
            with self.assertRaises(RuntimeError) as ctx_missing:
                _enforce_pre_build_gates(
                    plan=plan, plan_path=plan_p, run_dir=long_dir, episode_root=ep,
                    dna=dna_vu, skip_compliance=False, skip_post_qa=False,
                    emergency_override_reason="", only_metadata=False,
                )
            self.assertIn("CHƯA QUA CỔNG KIỂM TOÁN MÙ", str(ctx_missing.exception))

            # 2. Any FAIL shot MUST block
            verdict_p = verify_dir / "blind_qa_verdict.json"
            verdict_p.write_text(
                json.dumps({
                    "plan_shots_hash": plan_hash,
                    "reviewer": "research_subagent",
                    "shots": [
                        {"shot_num": 1, "scene_id": "s1", "verdict": "PASS", "reason": "Khớp"},
                        {"shot_num": 2, "scene_id": "s2", "verdict": "FAIL", "reason": "Sai cảnh"},
                        {"shot_num": 3, "scene_id": "s3", "verdict": "PASS", "reason": "Khớp"},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as ctx_fail:
                _enforce_pre_build_gates(
                    plan=plan, plan_path=plan_p, run_dir=long_dir, episode_root=ep,
                    dna=dna_vu, skip_compliance=False, skip_post_qa=False,
                    emergency_override_reason="", only_metadata=False,
                )
            self.assertIn("BLIND QA FAILED", str(ctx_fail.exception))

            # 3. Stale hash MUST block
            verdict_p.write_text(
                json.dumps({
                    "plan_shots_hash": "0000000000000000",
                    "reviewer": "research_subagent",
                    "shots": [
                        {"shot_num": 1, "scene_id": "s1", "verdict": "PASS", "reason": "Khớp"},
                        {"shot_num": 2, "scene_id": "s2", "verdict": "PASS", "reason": "Khớp"},
                        {"shot_num": 3, "scene_id": "s3", "verdict": "PASS", "reason": "Khớp"},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as ctx_stale:
                _enforce_pre_build_gates(
                    plan=plan, plan_path=plan_p, run_dir=long_dir, episode_root=ep,
                    dna=dna_vu, skip_compliance=False, skip_post_qa=False,
                    emergency_override_reason="", only_metadata=False,
                )
            self.assertIn("STALE", str(ctx_stale.exception))

            # 4. Matching hash + 100% PASS MUST pass cleanly
            verdict_p.write_text(
                json.dumps({
                    "plan_shots_hash": plan_hash,
                    "reviewer": "research_subagent",
                    "shots": [
                        {"shot_num": 1, "scene_id": "s1", "verdict": "PASS", "reason": "Khớp"},
                        {"shot_num": 2, "scene_id": "s2", "verdict": "PASS", "reason": "Khớp"},
                        {"shot_num": 3, "scene_id": "s3", "verdict": "PASS", "reason": "Khớp"},
                    ],
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            _enforce_pre_build_gates(
                plan=plan, plan_path=plan_p, run_dir=long_dir, episode_root=ep,
                dna=dna_vu, skip_compliance=False, skip_post_qa=False,
                emergency_override_reason="", only_metadata=False,
            )

    def test_ypp_multisource_synthesis_and_ai_disclosure(self) -> None:
        from compliance_guard import audit_script_plan
        from video_builder import write_post_package

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Single source MUST warn about 1:1 translation risk
            p1 = root / "single_src_plan.json"
            p1.write_text(
                json.dumps(
                    {
                        "channel_id": "hokai_keizai_jp",
                        "video_format": "long_16x9",
                        "narration_text": "日本の家電リサイクル法では部品保有期間が6年と定められており、廃棄費用は3000円以上かかります。",
                        "research_sources": ["US YouTube Video Reference"],
                        "clips": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep1 = audit_script_plan(p1)
            self.assertTrue(any("dịch 1:1" in w for w in rep1["warnings"]), rep1["warnings"])
            synth1 = [c for c in rep1["checks"] if "YPP Multi-Source" in c["rule"]]
            self.assertEqual(len(synth1), 1)
            self.assertFalse(synth1[0]["passed"])

            # 2. Multi-source (>=2) MUST pass the YPP Multi-Source check cleanly
            p2 = root / "multi_src_plan.json"
            p2.write_text(
                json.dumps(
                    {
                        "channel_id": "hokai_keizai_jp",
                        "video_format": "long_16x9",
                        "narration_text": "日本の家電リサイクル法では部品保有期間が6年と定められており、廃棄費用は3000円以上かかります。",
                        "research_sources": [
                            "METI 補修用性能部品の保有期間ガイドライン",
                            "経済産業省 家電リサイクル法統計 2025",
                            "日本自動車販売協会連合会 残クレ利用実態調査",
                        ],
                        "clips": [],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            rep2 = audit_script_plan(p2)
            self.assertFalse(any("dịch 1:1" in w for w in rep2["warnings"]), rep2["warnings"])
            synth2 = [c for c in rep2["checks"] if "YPP Multi-Source" in c["rule"]]
            self.assertEqual(len(synth2), 1)
            self.assertTrue(synth2[0]["passed"])

            # 3. post_package.md AI disclosure default (no realistic synthetic media)
            dummy_mp4 = root / "final.mp4"
            dummy_mp4.write_bytes(b"mp4")
            post_default = root / "post_default.md"
            write_post_package(
                plan={"project_name": "JPTest", "video_format": "long_16x9", "narration_text": "Test"},
                final_mp4=dummy_mp4,
                duration_s=120.0,
                out_md=post_default,
            )
            txt_default = post_default.read_text(encoding="utf-8")
            self.assertIn("Altered or synthetic content", txt_default)
            self.assertIn("[KHÔNG CẦN TÍCH — KHÔNG]", txt_default)

            # 4. post_package.md AI disclosure when realistic synthetic media is used
            post_real = root / "post_real.md"
            write_post_package(
                plan={
                    "project_name": "JPTestAI",
                    "video_format": "long_16x9",
                    "narration_text": "Test",
                    "ai_disclosure": {
                        "has_realistic_synthetic_media": True,
                        "reason": "Cảnh tái hiện nhà máy thập niên 1980 tạo bằng video AI photorealistic.",
                    },
                },
                final_mp4=dummy_mp4,
                duration_s=120.0,
                out_md=post_real,
            )
            txt_real = post_real.read_text(encoding="utf-8")
            self.assertIn("[CẦN TÍCH CHỌN — CÓ]", txt_real)
            self.assertIn("photorealistic", txt_real)

    def test_09_channel_routing_and_vi_to_ja_corridors(self) -> None:
        from niche_arbitrage_scanner import CROSS_MARKET_AFFINITY_SEEDS, resolve_channel_routing

        ja_corridors = {c["corridor"]: c for c in CROSS_MARKET_AFFINITY_SEEDS["ja"]}
        self.assertIn("vi_geo_econ_ja", ja_corridors)
        self.assertIn("vi_corp_collapse_ja", ja_corridors)
        self.assertEqual(ja_corridors["vi_geo_econ_ja"]["source_market"], "vi")
        self.assertEqual(ja_corridors["vi_corp_collapse_ja"]["source_market"], "vi")

        # Decouple from live operational status (channels flip active <-> standby):
        # copy the real JA channel configs into a temp dir with an explicit status per channel.
        real_ch_dir = ROOT_DIR / "config" / "channels"
        tmp_root = Path(tempfile.mkdtemp(prefix="ja_routing_"))

        def _ja_channels_dir(name: str, statuses: dict[str, str]) -> Path:
            out = tmp_root / name
            out.mkdir()
            for cid, status in statuses.items():
                cfg = json.loads((real_ch_dir / f"{cid}.json").read_text(encoding="utf-8"))
                cfg.setdefault("pipeline_profile", {})["status"] = status
                (out / f"{cid}.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
            return out

        both_active = _ja_channels_dir("both_active", {"map_keizai_jp": "active", "hokai_keizai_jp": "active"})
        map_standby = _ja_channels_dir("map_standby", {"map_keizai_jp": "standby", "hokai_keizai_jp": "active"})

        # A standby channel must never receive routed topics, even when its corridor matches
        r_geo_standby = resolve_channel_routing(
            "ja",
            ja_corridors["vi_geo_econ_ja"],
            {"title": "Tại sao quốc gia này kiểm soát eo biển thương mại và giàu lên trên bản đồ thế giới?"},
            channels_dir=map_standby,
        )
        self.assertEqual(r_geo_standby["recommended_channel"], "NEW_CHANNEL_OR_SKIP")

        r_geo = resolve_channel_routing(
            "ja",
            ja_corridors["vi_geo_econ_ja"],
            {"title": "Tại sao quốc gia này kiểm soát eo biển thương mại và giàu lên trên bản đồ thế giới?"},
            channels_dir=both_active,
        )
        self.assertEqual(r_geo["recommended_channel"], "map_keizai_jp")
        self.assertTrue(r_geo["recommended_pillar"])
        self.assertIn("map_keizai_jp", r_geo["routing_reason"])

        r_col = resolve_channel_routing(
            "ja",
            ja_corridors["vi_corp_collapse_ja"],
            {"title": "Sự sụp đổ của đế chế ngân hàng 167 năm và cú nổ bong bóng tài chính"},
            channels_dir=both_active,
        )
        self.assertEqual(r_col["recommended_channel"], "hokai_keizai_jp")
        self.assertTrue(r_col["recommended_pillar"])
        self.assertIn("hokai_keizai_jp", r_col["routing_reason"])

        # Shared KO->JA corridor must disambiguate cleanly between map_keizai_jp and hokai_keizai_jp
        r_shared_map = resolve_channel_routing(
            "ja",
            ja_corridors["ko_east_asia_paradox"],
            {"title": "미국과 맞먹던 유럽 GDP 지리 비교 | 경제 지도 다큐"},
            channels_dir=both_active,
        )
        self.assertEqual(r_shared_map["recommended_channel"], "map_keizai_jp")

        r_shared_col = resolve_channel_routing(
            "ja",
            ja_corridors["ko_east_asia_paradox"],
            {"title": "왜 망했을까? 거대 기업 파산과 조직 붕괴의 비밀"},
            channels_dir=both_active,
        )
        self.assertEqual(r_shared_col["recommended_channel"], "hokai_keizai_jp")

        # Off-topic corridor must NOT be crammed into existing active JA channels
        r_off = resolve_channel_routing("ja", ja_corridors["en_psychology_stoicism"], channels_dir=both_active)
        self.assertEqual(r_off["recommended_channel"], "NEW_CHANNEL_OR_SKIP")
        self.assertEqual(r_off["recommended_pillar"], "")
        self.assertIn("loãng", r_off["routing_reason"].lower())

    def test_10_channel_inventory_dedup_and_topic_fit_gate(self) -> None:
        import tempfile
        import channel_manager

        # 1. Duplicate reference URL & Japanese CJK title against real map_keizai_jp DB (read-only)
        r_url = channel_manager.audit_topic_for_channel(
            "map_keizai_jp",
            topic="European growth gap",
            reference_url="https://www.youtube.com/watch?v=OmT1HqAZDx4",
        )
        self.assertFalse(r_url["accepted"])
        self.assertEqual(r_url["status"], "BLOCKED_DUPLICATE")

        r_cjk = channel_manager.audit_topic_for_channel(
            "map_keizai_jp",
            topic="【地図でわかる】かつて米国を超えた欧州経済はなぜここまで差をつけられたのか",
        )
        self.assertFalse(r_cjk["accepted"])
        self.assertEqual(r_cjk["status"], "BLOCKED_DUPLICATE")

        # 2. Invalid pillar blocked
        r_pillar = channel_manager.audit_topic_for_channel(
            "map_keizai_jp",
            topic="Global semiconductor supply chain bottleneck",
            pillar="invalid_xyz",
        )
        self.assertFalse(r_pillar["accepted"])
        self.assertEqual(r_pillar["status"], "BLOCKED_INVALID_PILLAR")

        # 3. Local-only Vietnam real estate blocked on JA channels
        for cid in ("map_keizai_jp", "hokai_keizai_jp"):
            for local_topic in (
                "Nhà mình giàu lên nếu mua đất nền Hòa Lạc",
                "Khủng hoảng trái phiếu bất động sản Novaland tại Việt Nam",
            ):
                r_local = channel_manager.audit_topic_for_channel(cid, topic=local_topic)
                self.assertFalse(r_local["accepted"])
                self.assertEqual(r_local["status"], "BLOCKED_LOCAL_OR_POLICY")

        # 4. Wrong-channel topic (corporate collapse on map_keizai_jp -> suggests hokai_keizai_jp)
        r_wrong = channel_manager.audit_topic_for_channel(
            "map_keizai_jp",
            topic="Sự sụp đổ của ngân hàng Credit Suisse và phá sản tập đoàn",
        )
        self.assertFalse(r_wrong["accepted"])
        self.assertEqual(r_wrong["status"], "BLOCKED_WRONG_CHANNEL")
        self.assertEqual(r_wrong["suggested_channel"], "hokai_keizai_jp")

        # 5. Isolated temp DB test for mark_run_published & per-pillar inventory split
        orig_get_paths = channel_manager.get_active_channel_Paths
        orig_runs_dir = channel_manager.RUNS_DIR
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_db = Path(tmp_dir) / "map_keizai_jp.db"
            cfg_p, _ = orig_get_paths("map_keizai_jp")
            channel_manager.get_active_channel_Paths = lambda cid="": (cfg_p, tmp_db)
            channel_manager.RUNS_DIR = Path(tmp_dir) / "runs"
            try:
                conn = channel_manager.get_conn("map_keizai_jp")
                try:
                    conn.execute(
                        """
                        INSERT INTO productions (
                            run_slug, pillar, project_name, duration_sec,
                            publish_status, created_at, title
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            "ep99_test_strait",
                            "chokepoints_supply_chain",
                            "Test Strait",
                            600.0,
                            "draft_ready",
                            "2026-12-06T00:00:00Z",
                            "Test Strait Chokepoint",
                        ),
                    )
                    conn.commit()
                    dna = channel_manager.load_channel_dna("map_keizai_jp")
                    before_q = channel_manager.compute_recommended_pillar(conn, dna)
                    self.assertEqual(before_q["total_published"], 0)
                    self.assertEqual(before_q["total_rendered_pending"], 1)
                finally:
                    conn.close()

                pub_res = channel_manager.mark_run_published(
                    "map_keizai_jp",
                    "ep99_test_strait",
                    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                    published_at="2026-12-06T00:00:00Z",
                )
                self.assertTrue(pub_res["updated"])
                self.assertEqual(pub_res["publish_status"], "published")
                self.assertEqual(
                    pub_res["youtube_url"],
                    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                )
                self.assertEqual(pub_res["quota_plan"]["total_published"], 1)
                self.assertEqual(pub_res["quota_plan"]["total_rendered_pending"], 0)
            finally:
                channel_manager.get_active_channel_Paths = orig_get_paths
                channel_manager.RUNS_DIR = orig_runs_dir

    def test_11_youtube_seo_channel_tags_and_topic_audit(self) -> None:
        import youtube_seo_intel

        # 1. Quoted + space-separated YouTube Channel Keywords parser deduplication
        parsed = youtube_seo_intel.parse_channel_keywords('政治経済学 "逆説の経済学" 組織論 政治経済学')
        self.assertEqual(parsed, ["政治経済学", "逆説の経済学", "組織論"])

        # 2. CJK dakuten preservation & short JA brand extraction in resolve_locale_profile
        loc_hokai = youtube_seo_intel.resolve_locale_profile(channel_id="hokai_keizai_jp")
        self.assertIn("崩壊の構造｜経済と組織のなぜ", loc_hokai["own_brand_tags"])
        self.assertIn("崩壊の構造", loc_hokai["own_brand_tags"])
        self.assertNotIn("崩壊の構造｜経済と組織のなせ", loc_hokai["own_brand_tags"])

        # 3. Video tag sanitization: generic topic words inside 【...】 preserved; brand & mismatched genres rejected
        sample_videos = [
            {
                "id": "v1",
                "search_rank": 1,
                "channel": "EVネイティブ【日本一わかりやすい電気自動車チャンネル】",
                "uploader_id": "@evnative",
                "view_count": 50000,
                "tags": ["電気自動車", "EVシフト", "ゆっくり解説", "霊夢", "Paradoxa", "EVネイティブ"],
            },
            {
                "id": "v2",
                "search_rank": 2,
                "channel": "世界を解く経済学│Paradoxa",
                "uploader_id": "@Para-doxa-JP",
                "view_count": 120000,
                "tags": ["経済学", "組織論", "Paradoxa", "世界を解く経済学"],
            },
        ]
        tag_res = youtube_seo_intel.extract_and_sanitize_tags(
            sample_videos,
            target_query="組織論",
            own_brand_tags=loc_hokai["own_brand_tags"],
            lang="ja",
        )
        safe_tags = tag_res["recommended_safe_tags"]
        self.assertIn("電気自動車", safe_tags)
        self.assertIn("組織論", safe_tags)
        self.assertNotIn("ゆっくり解説", safe_tags)
        self.assertNotIn("霊夢", safe_tags)
        self.assertNotIn("Paradoxa", safe_tags)
        self.assertLessEqual(tag_res["budget_chars"], 450)

        # 4. Synthesize Channel Keywords excludes competitor brands & mismatched JA genres
        sample_profiles = [
            {
                "channel_title": "世界を解く経済学│Paradoxa",
                "vanity_handle": "@Para-doxa-JP",
                "subs": 8000,
                "median_views": 44500,
                "top_breakout_ratio": 57.3,
                "channel_keywords": ["経済学", "組織論", "ゆっくり解説", "PARADOXA", "逆説の経済学"],
            }
        ]
        ch_kw_res = youtube_seo_intel.synthesize_channel_keywords(
            sample_profiles,
            videos=sample_videos,
            own_brand_tags=loc_hokai["own_brand_tags"],
            lang="ja",
        )
        rec_ch_kws = ch_kw_res["recommended_channel_keywords"]
        self.assertIn("崩壊の構造", rec_ch_kws)
        self.assertIn("経済学", rec_ch_kws)
        self.assertIn("逆説の経済学", rec_ch_kws)
        self.assertNotIn("ゆっくり解説", rec_ch_kws)
        self.assertNotIn("PARADOXA", rec_ch_kws)
        self.assertLessEqual(ch_kw_res["budget_chars"], 450)

    def test_12_anti_ai_slop_hardening_and_synthetic_disclosure_sync(self) -> None:
        from unittest.mock import patch

        from compliance_guard import audit_script_plan
        from graphics_guard import audit_graphics_and_visual_mix
        from incremental_cache import BuildCacheManager
        from project_isolation import resolve_effective_ai_disclosure
        import video_builder
        from youtube_publisher import build_publish_payload

        # 1. Auto-detect genai_broll (`genai_vace`) & sync across post_package / compliance_guard / youtube_publisher
        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp) / "ep_genai_sync"
            long_dir = ep / "long"
            genai_dir = ep / "sources" / "genai_factory"
            ed_dir = ep / "sources" / "gfx_chart"
            long_dir.mkdir(parents=True, exist_ok=True)
            genai_dir.mkdir(parents=True, exist_ok=True)
            ed_dir.mkdir(parents=True, exist_ok=True)

            genai_vid = genai_dir / "raw_video.mp4"
            _make_sample_mp4(genai_vid, duration=3.0)
            (genai_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "source_type": "genai_vace",
                        "canonical_source_id": "genai:ep_genai_sync/factory",
                        "original_url": "genai:ep_genai_sync/factory",
                        "ai_generated": True,
                        "title": "GenAI VACE Factory",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            ed_vid = ed_dir / "chart.mp4"
            _make_sample_mp4(ed_vid, duration=3.0)
            (ed_dir / "manifest.json").write_text(
                json.dumps(
                    {
                        "source_type": "generated_editorial_graphics",
                        "generator_script": "editorial_graphics.py",
                        "original_url": "local_editorial_gfx:chart_01",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # 1a. Deterministic 2D editorial graphics alone -> NOT flagged as realistic AI media
            plan_2d = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "narration_text": "Biểu đồ số liệu phân tích GDP tăng trưởng 6,5% theo quý.",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "Biểu đồ số liệu phân tích GDP tăng trưởng 6,5% theo quý.",
                        "shots": [{"source_video_path": str(ed_vid), "start": 0.0, "end": 2.8}],
                    }
                ],
            }
            eff_2d = resolve_effective_ai_disclosure(plan_2d, long_dir / "script_plan.json")
            self.assertFalse(eff_2d["has_realistic_synthetic_media"])
            self.assertFalse(eff_2d["auto_detected"])

            # 1b. Omitting `ai_disclosure` when `genai_vace` is in timeline -> auto-detected & synced
            plan_genai = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "project_name": "GenAI Sync Test",
                "narration_text": "Nhà máy thép thập niên 1980 vận hành qua ba chu kỳ công nghiệp lớn với tỷ lệ 64% tự động hóa.",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "Nhà máy thép thập niên 1980 vận hành qua ba chu kỳ công nghiệp lớn với tỷ lệ 64% tự động hóa.",
                        "shots": [
                            {
                                "source_video_path": str(genai_vid),
                                "start": 0.0,
                                "end": 2.8,
                                "visual_verified": "Nhà máy tái hiện AI",
                            }
                        ],
                    }
                ],
            }
            plan_p = long_dir / "script_plan.json"
            plan_p.write_text(json.dumps(plan_genai, ensure_ascii=False), encoding="utf-8")

            eff_genai = resolve_effective_ai_disclosure(plan_genai, plan_p)
            self.assertTrue(eff_genai["has_realistic_synthetic_media"])
            self.assertTrue(eff_genai["auto_detected"])
            self.assertTrue(eff_genai["missing_explicit_declaration"])
            self.assertFalse(eff_genai["contradicted_by_explicit_false"])

            dummy_mp4 = long_dir / "final.mp4"
            dummy_mp4.write_bytes(b"mp4")
            post_auto = long_dir / "post_package.md"
            video_builder.write_post_package(
                plan=plan_genai,
                final_mp4=dummy_mp4,
                duration_s=120.0,
                out_md=post_auto,
            )
            self.assertIn("[CẦN TÍCH CHỌN — CÓ]", post_auto.read_text(encoding="utf-8"))

            pub_payload = build_publish_payload(plan_p)
            self.assertTrue(pub_payload["contains_synthetic_media"])

            rep_warn = audit_script_plan(plan_p)
            self.assertTrue(
                any("TỰ ĐỘNG BẬT NHÃN AI" in w for w in rep_warn["warnings"]),
                rep_warn["warnings"],
            )

            # 1c. Explicit false while `genai_vace` is present -> HARD BLOCK
            plan_hidden = dict(plan_genai)
            plan_hidden["ai_disclosure"] = {"has_realistic_synthetic_media": False}
            plan_p.write_text(json.dumps(plan_hidden, ensure_ascii=False), encoding="utf-8")
            rep_block = audit_script_plan(plan_p)
            self.assertFalse(rep_block["passed"])
            self.assertTrue(
                any("CHE GIẤU NHÃN AI TẠO SINH" in v for v in rep_block["hard_violations"]),
                rep_block["hard_violations"],
            )

            # 1d. Explicit nested `ai_disclosure` without `genai_vace` -> `youtube_publisher` still reads True
            plan_nested_only = {
                "channel_id": "goc_nhin_vu",
                "video_format": "long_16x9",
                "project_name": "Nested Disclosure Only",
                "ai_disclosure": {"has_realistic_synthetic_media": True, "reason": "Cảnh AI minh họa."},
                "clips": [],
            }
            plan_nested_p = long_dir / "script_plan_nested.json"
            plan_nested_p.write_text(json.dumps(plan_nested_only, ensure_ascii=False), encoding="utf-8")
            pub_nested = build_publish_payload(plan_nested_p, pub_record={"contains_synthetic_media": 0})
            self.assertTrue(pub_nested["contains_synthetic_media"])

        # 2. Frozen & Repetitive Template Slideshow Gate
        dna_story = {
            "channel_id": "demo_true_crime",
            "compliance_policy": {"production_archetype": "illustrated_storytelling"},
        }
        frozen_clips = [
            {
                "source_image_path": f"D:/tmp/panel_{i}.png",
                "camera_motion": "none",
                "start": 0.0,
                "end": 4.0,
            }
            for i in range(10)
        ]
        rep_frozen = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_story, frozen_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertFalse(rep_frozen["passed"])
        self.assertTrue(
            any("SLIDESHOW ẢNH ĐÓNG BĂNG" in v for v in rep_frozen["violations"]),
            rep_frozen["violations"],
        )

        blurred_clips = [
            {
                "source_image_path": f"D:/tmp/doc_{i}.png",
                "framing": "blurred_frame",
                "start": 0.0,
                "end": 4.0,
            }
            for i in range(10)
        ]
        rep_blurred = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_story, blurred_clips, max_allowed_cut=5.5, min_cuts=10
        )
        self.assertFalse(rep_blurred["passed"])
        self.assertTrue(any("SLIDESHOW ẢNH ĐÓNG BĂNG" in v for v in rep_blurred["violations"]))

        repetitive_clips = [
            {
                "source_image_path": f"D:/tmp/rep_{i}.png",
                "camera_motion": "zoom_in",
                "start": 0.0,
                "end": 4.0,
            }
            for i in range(6)
        ]
        rep_repeat = audit_graphics_and_visual_mix(
            {"video_format": "long_16x9"}, dna_story, repetitive_clips, max_allowed_cut=5.5, min_cuts=6
        )
        self.assertFalse(rep_repeat["passed"])
        self.assertTrue(
            any("TEMPLATE SLIDESHOW LẶP MÁY MÓC" in v for v in rep_repeat["violations"]),
            rep_repeat["violations"],
        )

        # 3. Per-scene Edge-TTS 48kHz Stitching + Warm Broadcast EQ (`voice_firmness=True`)
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "edge_per_scene_ep"
            run_dir.mkdir(parents=True, exist_ok=True)
            cache_mgr = BuildCacheManager(run_dir, enabled=True)
            voice_out = run_dir / "voiceover.mp3"
            scenes_cfg = [
                {"scene_id": "s1", "narration": "最初のシーンです。", "pause_after_s": 0.5},
                {"scene_id": "s2", "narration": "二番目のシーンです。"},
            ]

            synth_calls: list[str] = []

            async def _fake_synth(
                text: str,
                audio_out: Path,
                voice: str = "ja-JP-KeitaNeural",
                rate: str = "+3%",
                max_words_per_cue: int = 6,
                aspect_mode: str = "long_16x9",
                voice_firmness: bool = False,
            ) -> list[dict]:
                synth_calls.append(text)
                subprocess.run(
                    [
                        "ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.8",
                        "-ar", "24000", "-ac", "1", "-c:a", "libmp3lame", str(audio_out),
                    ],
                    capture_output=True,
                    check=True,
                )
                return [{"start": 0.05, "end": 0.75, "text": text}]

            with patch.object(video_builder, "synthesize_voice_and_cues", side_effect=_fake_synth):
                cues1, spans1 = asyncio.run(
                    video_builder.synthesize_edge_per_scene_cached(
                        scenes_cfg,
                        voice_out,
                        cache_mgr,
                        voice="ja-JP-KeitaNeural",
                        rate="+3%",
                        voice_firmness=True,
                        aspect_mode="long_16x9",
                        default_inter_scene_pause_sec=0.40,
                    )
                )
                self.assertEqual(len(synth_calls), 2)
                self.assertTrue(voice_out.exists() and voice_out.stat().st_size > 1000)
                self.assertEqual(len(spans1), 2)
                self.assertAlmostEqual(spans1[0]["pause_after"], 0.5, places=2)
                self.assertGreaterEqual(spans1[1]["audio_start"] - spans1[0]["audio_end"], 0.48)
                self.assertEqual([c["text"] for c in cues1], ["最初のシーンです。", "二番目のシーンです。"])

                probe_sr = subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "stream=sample_rate", "-of", "default=nw=1:nk=1", str(voice_out)],
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertEqual(probe_sr.stdout.strip(), "48000")

                # Second call MUST hit per-scene cache (0 new synth calls)
                cues2, spans2 = asyncio.run(
                    video_builder.synthesize_edge_per_scene_cached(
                        scenes_cfg,
                        voice_out,
                        cache_mgr,
                        voice="ja-JP-KeitaNeural",
                        rate="+3%",
                        voice_firmness=True,
                        aspect_mode="long_16x9",
                        default_inter_scene_pause_sec=0.40,
                    )
                )
                self.assertEqual(len(synth_calls), 2)
                self.assertEqual(spans2, spans1)
                self.assertEqual(cues2, cues1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
