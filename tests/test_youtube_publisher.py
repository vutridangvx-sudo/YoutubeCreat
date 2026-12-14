import json
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
SRC_DIR = ROOT_DIR / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import language_asset_guard as lag  # noqa: E402
import comment_hub as chub  # noqa: E402
import youtube_publisher as yp  # noqa: E402


def _make_png_bytes(width: int, height: int, pad_bytes: int = 12_000) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + ihdr + (b"\x00" * pad_bytes)


class TestYouTubePublisherSafety(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.db_path = self.tmp_path / "publish_hub.db"

        self.ep_dir = self.tmp_path / "runs" / "goc_nhin_vu" / "20261207_test_ep" / "long"
        self.ep_dir.mkdir(parents=True, exist_ok=True)

        self.mp4_bytes = b"\x00\x01\x02SVP_UNIQUE_VIDEO_A" * 65_000  # > 1.1 MB
        self.mp4_path = self.ep_dir / "final_long.mp4"
        self.mp4_path.write_bytes(self.mp4_bytes)

        self.thumb_path = self.ep_dir / "thumbnail_16x9.png"
        self.thumb_path.write_bytes(_make_png_bytes(1280, 720))

        self.srt_path = self.ep_dir / "subtitles.srt"
        self.srt_path.write_text("1\n00:00:00,000 --> 00:00:03,000\nXin chào Việt Nam.\n", encoding="utf-8")

        self.plan_data = {
            "channel_id": "goc_nhin_vu",
            "video_format": "long_16x9",
            "target_market": "vi",
            "language": "vi",
            "title_options": [
                "Vì sao lãi vay mua nhà tăng mà giá đất Việt Nam chưa giảm?",
                "73% tài sản ngân hàng trói vào đất: Thế kẹt thật ở đâu?",
                "Cái bẫy tháng thứ 25 khi vay 2,5 tỷ mua căn hộ 4 tỷ đồng",
            ],
            "video_description": (
                "Phân tích thực chứng dòng tiền bất động sản và lãi suất thả nổi sau 24 tháng ân hạn.\n\n"
                "00:00 Cú nhảy lãi suất tháng thứ 25\n"
                "00:45 Sợi dây 73% tài sản đảm bảo ngân hàng\n"
                "02:10 Quy tắc 40% thu nhập an toàn cho gia đình trẻ\n\n"
                "#GocNhinCuaVu #BatDongSan #KinhTeVietNam"
            ),
            "hashtags": ["GocNhinCuaVu", "BatDongSan", "KinhTeVietNam"],
            "youtube_tags": ["Góc Nhìn Của Vũ", "bất động sản Việt Nam", "lãi suất mua nhà", "kinh tế vĩ mô", "vay mua căn hộ"],
            "pinned_comment": "Theo bạn nên giữ quy tắc 40% thu nhập hay vay sớm?",
            "video_quizzes": [
                {
                    "time": "01:15",
                    "question": "Tỷ trọng tài sản thế chấp bằng bất động sản tại hệ thống ngân hàng ước khoảng bao nhiêu?",
                    "options": ["Khoảng 30%", "Khoảng 70–73%", "Khoảng 95%"],
                    "correct_index": 1,
                    "explanation": "Khoảng 70–73% tài sản đảm bảo gắn với bất động sản nên ngân hàng và giá đất khóa chặt vào nhau.",
                }
            ],
        }
        self.plan_path = self.ep_dir / "script_plan.json"
        self.plan_path.write_text(json.dumps(self.plan_data, ensure_ascii=False, indent=2), encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_build_publish_payload_and_fingerprint(self) -> None:
        con = yp.get_publish_db(self.db_path)
        try:
            payload = yp.build_publish_payload(self.plan_path, db_con=con)
        finally:
            con.close()
        self.assertEqual(payload["channel_id"], "goc_nhin_vu")
        self.assertTrue(payload["mp4_exists"])
        self.assertTrue(payload["mp4_fingerprint"].startswith("sz:"))
        self.assertEqual(payload["metadata_audit"]["hard_errors"], [])
        self.assertTrue(payload["param_verification"]["passed"])
        self.assertEqual(payload["thumbnails"][0]["width"], 1280)
        self.assertEqual(payload["thumbnails"][0]["height"], 720)
        self.assertEqual(yp.normalize_rfc3339_publish_at("2026-12-08T19:30"), "2026-12-08T12:30:00Z")

    def test_catches_vietnamese_leak_and_copy_paste_garbage_in_foreign_channels(self) -> None:
        # 1. Valid Polish (`ó`, `ą`, `ę`, `ł`, `ż`) MUST PASS cleanly with 0 false positives!
        pl_errs = lag.audit_text_language_purity(
            "title",
            "Dlaczego rachunki za prąd i czynsz rosną zimą w polskim bloku?",
            "pl",
            require_primary_script=True,
        )
        self.assertEqual(pl_errs, [])

        # 2. Accidental Vietnamese translation leak in Japanese or Polish MUST BLOCK!
        ja_leak = lag.audit_text_language_purity(
            "title_options[1]",
            "【組織崩壊】167年の信頼が消えた — Sự thật sụp đổ nội bộ",
            "ja",
            require_primary_script=True,
        )
        self.assertTrue(any("LỌT TIẾNG VIỆT" in e for e in ja_leak))

        pl_leak = lag.audit_text_language_purity(
            "description",
            "Dlaczego rachunki rosną? Dịch Việt: Vì sao hóa đơn điện tăng?",
            "pl",
            require_primary_script=True,
        )
        self.assertTrue(any("TIẾNG VIỆT" in e for e in pl_leak))

        # 3. Copy-paste markdown bullets / double titles / length notes MUST BLOCK!
        cp_errs = lag.detect_copy_paste_artifacts(
            "title_options[1]",
            "- 【崩壊の構造】日本の投資家もゼロ *(32 ký tự)* 【なぜ潰れた】損失5.5兆円",
            is_title=True,
        )
        self.assertGreaterEqual(len(cp_errs), 2)

    def test_catches_wrong_thumbnail_aspect_ratio_and_over_2mb(self) -> None:
        # Vertical 1080x1920 image attached to a 16:9 long video MUST BLOCK!
        vert_thumb = self.ep_dir / "thumbnail_wrong_vertical.png"
        vert_thumb.write_bytes(_make_png_bytes(1080, 1920))
        res_vert = lag.inspect_thumbnail_file(vert_thumb, is_long_16x9=True, allowed_dirs=[self.ep_dir])
        self.assertTrue(any("SAI TỶ LỆ THUMBNAIL" in e for e in res_vert["errors"]))

        # Over 2 MB thumbnail MUST BLOCK!
        huge_thumb = self.ep_dir / "thumbnail_huge.png"
        huge_thumb.write_bytes(_make_png_bytes(1280, 720, pad_bytes=2_150_000))
        res_huge = lag.inspect_thumbnail_file(huge_thumb, is_long_16x9=True, allowed_dirs=[self.ep_dir])
        self.assertTrue(any("VƯỢT TRẦN 2 MB" in e for e in res_huge["errors"]))

    def test_extracts_bilingual_vietnamese_reference_safely(self) -> None:
        bfile = self.ep_dir.parent / "bilingual_review.md"
        bfile.write_text(
            "### 1.1. Phương án tiêu đề\n"
            "1. `【組織崩壊】167年の信頼が消えた`\n"
            "   - *Dịch Việt:* Sự thật sụp đổ ngân hàng 167 năm\n"
            "- **Highlight Metric:** `赤字でも賞与6兆円` *(Lỗ vẫn thưởng 6 nghìn tỷ yên)*\n"
            "| Scene | Khối | Tiếng Nhật | Dịch Việt | Hình |\n"
            "|---|---|---|---|---|\n"
            "| `s01` | `hook` | クレディ・スイス | Đêm Chủ Nhật tại Bern, ngân hàng Thụy Sĩ sụp đổ trong vài ngày. | Flycam |\n",
            encoding="utf-8",
        )
        guide = lag.extract_bilingual_vi_guide(self.ep_dir.parent, self.ep_dir, self.plan_data)
        self.assertTrue(guide["has_bilingual_file"])
        self.assertEqual(guide["title_glosses_vi"], ["Sự thật sụp đổ ngân hàng 167 năm"])
        self.assertEqual(guide["thumbnail_gloss_vi"]["highlight_metric"], "Lỗ vẫn thưởng 6 nghìn tỷ yên")
        self.assertIn("ngân hàng Thụy Sĩ sụp đổ", guide["episode_summary_vi"])

    def test_blocks_duplicate_reupload_and_duplicate_video_id(self) -> None:
        with patch.object(yp, "DEFAULT_PUBLISH_DB", self.db_path), patch.object(
            yp, "RUNS_DIR", self.tmp_path / "runs"
        ), patch.object(yp, "mark_run_published", return_value={"updated": True}):
            con = yp.get_publish_db(self.db_path)
            try:
                yp.upsert_publication_record(
                    con,
                    episode_key="goc_nhin_vu::20261207_test_ep::long",
                    channel_id="goc_nhin_vu",
                    episode_slug="20261207_test_ep",
                    stream_type="long",
                    updates={"publish_status": "published", "youtube_url": "https://youtu.be/dQw4w9WgXcQ"},
                )
                with self.assertRaises(yp.DuplicateUploadError):
                    yp.upsert_publication_record(
                        con,
                        episode_key="goc_nhin_vu::20261208_other_ep::long",
                        channel_id="goc_nhin_vu",
                        episode_slug="20261208_other_ep",
                        stream_type="long",
                        updates={"publish_status": "published", "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
                    )
            finally:
                con.close()

            with self.assertRaises(yp.DuplicateUploadError) as ctx:
                yp.execute_youtube_upload(self.plan_path, privacy_mode="private")
            self.assertIn("CHẶN ĐĂNG TRÙNG", str(ctx.exception))

    def test_blocks_identical_mp4_copied_to_another_channel(self) -> None:
        jp_dir = self.tmp_path / "runs" / "hokai_keizai_jp" / "ep99_accidental_copy" / "long"
        jp_dir.mkdir(parents=True, exist_ok=True)
        (jp_dir / "final_long.mp4").write_bytes(self.mp4_bytes)
        (jp_dir / "thumbnail_16x9.png").write_bytes(_make_png_bytes(1280, 720))
        jp_plan = dict(self.plan_data)
        jp_plan["channel_id"] = "hokai_keizai_jp"
        jp_plan["target_market"] = "ja"
        jp_plan["language"] = "ja"
        jp_plan["title_options"] = [
            "なぜ日本の不動産ローン金利が上がっても価格が下がらないのか？徹底解説",
            "銀行担保73%の構造的罠とは何か？データで読み解く不動産市場の真実",
            "25ヶ月目の返済ショック！住宅ローン変動金利の裏側を検証する",
        ]
        jp_plan["video_description"] = "日本の不動産市場を解説します。\n00:00 導入\n01:00 本論\n02:00 まとめ"
        jp_plan["youtube_tags"] = ["不動産", "住宅ローン"]
        jp_plan["hashtags"] = ["不動産"]
        jp_plan["pinned_comment"] = "あなたはどう思いますか？"
        jp_plan["video_quizzes"] = []
        jp_plan_path = jp_dir / "script_plan.json"
        jp_plan_path.write_text(json.dumps(jp_plan, ensure_ascii=False), encoding="utf-8")

        with patch.object(yp, "DEFAULT_PUBLISH_DB", self.db_path), patch.object(
            yp, "RUNS_DIR", self.tmp_path / "runs"
        ):
            with self.assertRaises(yp.DuplicateUploadError) as ctx:
                yp.execute_youtube_upload(jp_plan_path, privacy_mode="private")
            self.assertIn("TRÙNG FILE VIDEO MP4", str(ctx.exception))

    def test_blocks_wrong_channel_folder_and_uc_binding_collision(self) -> None:
        con = yp.get_publish_db(self.db_path)
        try:
            yp.upsert_channel_binding(
                con,
                "goc_nhin_vu",
                {"bound_yt_channel_id": "UC1111111111111111111111", "bound_yt_title": "Góc Nhìn Của Vũ"},
            )
            with self.assertRaises(yp.WrongChannelError):
                yp.upsert_channel_binding(
                    con,
                    "hokai_keizai_jp",
                    {"bound_yt_channel_id": "UC1111111111111111111111"},
                )
            with self.assertRaises(yp.WrongChannelError):
                yp.verify_oauth_matches_channel_binding(
                    con,
                    "goc_nhin_vu",
                    {"yt_channel_id": "UC9999999999999999999999", "yt_channel_title": "Kênh Lạ"},
                )
        finally:
            con.close()

        wrong_folder_dir = self.tmp_path / "runs" / "goc_nhin_vu" / "ep_wrong_folder" / "long"
        wrong_folder_dir.mkdir(parents=True, exist_ok=True)
        (wrong_folder_dir / "final.mp4").write_bytes(b"\x01\x02DIFF_BYTES" * 120_000)
        (wrong_folder_dir / "thumbnail_16x9.png").write_bytes(_make_png_bytes(1280, 720))
        bad_plan = dict(self.plan_data)
        bad_plan["channel_id"] = "hokai_keizai_jp"
        bad_plan_p = wrong_folder_dir / "script_plan.json"
        bad_plan_p.write_text(json.dumps(bad_plan, ensure_ascii=False), encoding="utf-8")

        with patch.object(yp, "DEFAULT_PUBLISH_DB", self.db_path), patch.object(
            yp, "RUNS_DIR", self.tmp_path / "runs"
        ):
            with self.assertRaises(yp.WrongChannelError) as ctx:
                yp.execute_youtube_upload(bad_plan_p, privacy_mode="private")
            self.assertIn("SAI KÊNH", str(ctx.exception))

    def test_bridge_server_channels_audit_and_studio_uc_interlock(self) -> None:
        with patch.object(yp, "RUNS_DIR", self.tmp_path / "runs"), patch.object(
            yp, "mark_run_published", return_value={"updated": True}
        ):
            srv = yp.create_publish_hub_server(host="127.0.0.1", port=0, db_path=self.db_path)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                with httpx.Client(timeout=10.0) as client:
                    b_res = client.post(
                        f"{base}/api/update-channel-binding",
                        json={
                            "channel_id": "goc_nhin_vu",
                            "updates": {
                                "bound_yt_channel_id": "UC_VU_OFFICIAL_1234567890",
                                "chrome_profile_label": "Profile 1 - Vu VN",
                            },
                        },
                    )
                    self.assertEqual(b_res.status_code, 200)

                    ep_key = "goc_nhin_vu::20261207_test_ep::long"
                    wrong_studio = client.post(
                        f"{base}/api/update-record",
                        json={
                            "episode_key": ep_key,
                            "updates": {
                                "publish_status": "published",
                                "youtube_url": "https://youtu.be/AbCdEf12345",
                                "uploaded_yt_channel_id": "UC_WRONG_JAPAN_CHANNEL_999",
                            },
                        },
                    )
                    self.assertEqual(wrong_studio.status_code, 409)
                    self.assertIn("SAI KÊNH STUDIO", wrong_studio.json()["error"])

                    # Test Studio Comment Ingestion, Intent Classification, Insights & Reply Language Interlock!
                    ing = client.post(
                        f"{base}/api/comments/ingest-studio",
                        json={
                            "channel_id": "hokai_keizai_jp",
                            "comments": [
                                {
                                    "comment_id": "c_jp_req_1",
                                    "author": "@tanaka_jp",
                                    "text": "すごく分かりやすいです！次は日産とホンダの統合についても解説してほしいです！",
                                    "likes": 18,
                                },
                                {
                                    "comment_id": "c_jp_crit_2",
                                    "author": "@sato_jp",
                                    "text": "内容は良いですが、少しBGMの音量が大きくて聞き取りにくい箇所がありました。",
                                    "likes": 6,
                                },
                                {
                                    "comment_id": "c_jp_q_3",
                                    "author": "@suzuki_jp",
                                    "text": "なぜFINMAはもっと早く介入しなかったのでしょうか？",
                                    "likes": 9,
                                },
                            ],
                        },
                    ).json()
                    self.assertTrue(ing["ok"])
                    self.assertEqual(ing["saved"], 3)

                    cm_res = client.get(f"{base}/api/comments", params={"channel": "hokai_keizai_jp"}).json()
                    self.assertTrue(cm_res["ok"])
                    ins = cm_res["insights"]
                    self.assertEqual(ins["total_genuine_comments"], 3)
                    self.assertEqual(ins["intent_breakdown"]["topic_request"], 1)
                    self.assertEqual(ins["intent_breakdown"]["feedback_critique"], 1)
                    self.assertEqual(ins["intent_breakdown"]["question_debate"], 1)

                    # Trying to reply in Vietnamese to a Japanese channel comment MUST BLOCK with HTTP 409!
                    bad_reply = client.post(
                        f"{base}/api/comments/reply",
                        json={
                            "comment_id": "c_jp_req_1",
                            "reply_text": "Cảm ơn bạn đã góp ý chủ đề rất hay!",
                            "mode": "mark_replied",
                        },
                    )
                    self.assertEqual(bad_reply.status_code, 409)
                    self.assertIn("TIẾNG VIỆT", bad_reply.json()["error"])

                    # Replying in clean polite Japanese (`です・ます`) MUST SUCCEED!
                    sug_reply = cm_res["comments"][0]["reply_suggestions"][0]["reply_text"]
                    ok_reply = client.post(
                        f"{base}/api/comments/reply",
                        json={
                            "comment_id": "c_jp_req_1",
                            "reply_text": sug_reply,
                            "mode": "mark_replied",
                        },
                    )
                    self.assertEqual(ok_reply.status_code, 200)
                    self.assertEqual(ok_reply.json()["reply_status"], "replied")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_polish_and_vietnamese_comment_classification(self) -> None:
        pl_req = chub.classify_viewer_comment("Świetny materiał! Zróbcie odcinek o rachunkach za gaz zimą!", likes=10)
        self.assertEqual(pl_req["intent_category"], "topic_request")
        self.assertTrue(pl_req["needs_reply"])

        spam = chub.classify_viewer_comment("Contact me on WhatsApp for 500% crypto USDT returns https://scam.io")
        self.assertEqual(spam["intent_category"], "spam_or_toxic")
        self.assertFalse(spam["needs_reply"])


if __name__ == "__main__":
    unittest.main()
