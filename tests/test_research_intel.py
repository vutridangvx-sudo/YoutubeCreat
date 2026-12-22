import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import research_intel as ri  # noqa: E402
import studio_pipeline as sp  # noqa: E402


class TestResearchIntel(unittest.TestCase):
    def test_compute_breakout_detects_sustained_vs_one_off(self):
        # Chronological uploads: 8 flat (~10K), then 1 sustained breakout (95K) followed by new ~40K baseline
        chron = [
            {"id": f"v{i:02d}", "url": f"https://youtu.be/v{i:02d}", "title": f"Flat {i}", "view_count": 10000 + i * 200, "duration_sec": 600}
            for i in range(1, 9)
        ]
        chron.append({"id": "br1", "url": "https://youtu.be/br1", "title": "The Turning Point", "view_count": 95000, "duration_sec": 720})
        for i in range(10, 16):
            chron.append({"id": f"v{i:02d}", "url": f"https://youtu.be/v{i:02d}", "title": f"Post {i}", "view_count": 38000 + i * 300, "duration_sec": 700})

        # YouTube returns newest-first -> reverse input
        newest_first = list(reversed(chron))
        res = ri.compute_breakout_timeline(newest_first, window=7, min_ratio=3.0)

        self.assertEqual(res["sample_size"], 15)
        self.assertGreaterEqual(len(res["breakouts"]), 1)
        top = res["breakouts"][0]
        self.assertEqual(top["id"], "br1")
        self.assertGreaterEqual(top["rolling_ratio"], 8.0)
        self.assertTrue(top["sustained_new_baseline"])
        self.assertGreaterEqual(top["post_baseline_lift"], 3.0)
        self.assertEqual(len(top["before_videos"]), 5)
        self.assertEqual(len(top["after_videos"]), 5)

    def test_extract_hook_window_and_multilang_signals(self):
        tr = {
            "available": True,
            "segments": [
                {"start_sec": 0.5, "text": "73% người trẻ đang bỏ qua con số này."},
                {"start_sec": 8.0, "text": "Nhưng thực tế đằng sau bảng cân đối còn đáng lo hơn nhiều?"},
                {"start_sec": 26.0, "text": "Phần này nằm ngoài 20 giây đầu."},
            ],
        }
        hook = ri.extract_hook_window_text(tr, max_sec=20.0)
        self.assertIn("73%", hook)
        self.assertNotIn("ngoài 20 giây", hook)

        sig_vi = ri.classify_hook_signals(hook, lang="vi")
        self.assertIn("number_or_stat_first", sig_vi["patterns"])
        self.assertIn("open_question", sig_vi["patterns"])
        self.assertIn("contrarian_or_paradox", sig_vi["patterns"])
        self.assertEqual(sig_vi["weak_opener_hits"], [])

        sig_weak = ri.classify_hook_signals("Xin chào các bạn, trong video hôm nay chúng ta sẽ xem...", lang="vi")
        self.assertTrue(sig_weak["weak_opener_hits"])

        sig_ja = ri.classify_hook_signals("こんにちは、今回は日本の経済について解説します。", lang="ja")
        self.assertEqual(sig_ja["unit_type"], "chars")
        self.assertTrue(sig_ja["weak_opener_hits"])

    def test_clean_media_url(self):
        self.assertEqual(
            ri._clean_media_url("https://www.instagram.com/reel/ABC123/?igsh=xyz&utm_source=ig"),
            "https://www.instagram.com/reel/ABC123/",
        )
        self.assertEqual(
            ri._clean_media_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=tracking123&t=42"),
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        )

    def test_render_breakout_chart_and_thumbs_grid(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            timeline = [
                {"chrono_index": i + 1, "view_count": 5000 if i != 6 else 45000, "rolling_prev_median": 5000 if i >= 5 else None, "rolling_ratio": 9.0 if i == 6 else 1.0, "is_breakout": i == 6, "upload_date": f"2026-01-{i+1:02d}"}
                for i in range(10)
            ]
            chart = ri.render_breakout_chart(timeline, tmp / "chart.png", channel_title="Test Channel")
            self.assertTrue(chart.is_file())
            with Image.open(chart) as im:
                self.assertEqual(im.size, (1400, 720))

            sample_img = tmp / "a.jpg"
            Image.new("RGB", (640, 360), (40, 80, 120)).save(sample_img)
            grid = ri.build_thumbs_grid(
                [{"id": "abc12345678", "title": "Sample Video", "view_count": 120000, "file": str(sample_img)}],
                tmp / "grid.jpg",
                cols=2,
            )
            self.assertIsNotNone(grid)
            self.assertTrue(grid.is_file())

    def test_studio_pipeline_cli_wires_research_commands(self):
        parser = sp.build_parser()
        args_b = parser.parse_args(["research-breakout", "@testchannel", "--max-videos", "30", "--min-ratio", "2.5"])
        self.assertEqual(args_b.command, "research-breakout")
        self.assertEqual(args_b.target_channel, "@testchannel")
        self.assertEqual(args_b.min_ratio, 2.5)

        args_h = parser.parse_args(["research-hooks", "@testchannel", "--channel", "goc_nhin_vu", "--frames"])
        self.assertEqual(args_h.command, "research-hooks")
        self.assertEqual(args_h.channel, "goc_nhin_vu")
        self.assertTrue(args_h.frames)

        args_t = parser.parse_args(["research-thumbs", "https://youtu.be/dQw4w9WgXcQ", "--max", "10"])
        self.assertEqual(args_t.command, "research-thumbs")
        self.assertEqual(args_t.max_items, 10)

        args_r = parser.parse_args(["research-reels", "https://www.instagram.com/reel/ABC/"])
        self.assertEqual(args_r.command, "research-reels")

        args_c = parser.parse_args(["research-comments", "--channel", "goc_nhin_vu", "--topic", "ngân hàng cắt giảm nhân sự"])
        self.assertEqual(args_c.command, "research-comments")
        self.assertEqual(args_c.channel, "goc_nhin_vu")
        self.assertEqual(args_c.topic, "ngân hàng cắt giảm nhân sự")

        args_w = parser.parse_args(["research-web", "https://example.com", "--raw", "--max-chars", "5000"])
        self.assertEqual(args_w.command, "research-web")
        self.assertEqual(args_w.urls, ["https://example.com"])
        self.assertTrue(args_w.raw)
        self.assertEqual(args_w.max_chars, 5000)

        ri_parser = ri.build_parser()
        ri_w1 = ri_parser.parse_args(["web-read", "https://example.com"])
        self.assertEqual(ri_w1.command, "web-read")
        ri_w2 = ri_parser.parse_args(["crawl", "https://example.com", "--json"])
        self.assertEqual(ri_w2.command, "crawl")
        self.assertTrue(ri_w2.json)

    def test_web_read_validation_truncation_and_artifacts(self):
        self.assertTrue(ri._validate_web_url("https://example.com/report")[0])
        self.assertFalse(ri._validate_web_url("file:///C:/Windows/win.ini")[0])
        self.assertFalse(ri._validate_web_url("javascript:alert(1)")[0])
        self.assertFalse(ri._validate_web_url("not-a-url")[0])

        def fake_crawler(urls, *, fit=True, timeout_sec=35, wait_for=""):
            self.assertEqual(urls, ["https://example.com/a", "https://example.com/fail"])
            return [
                {
                    "url": "https://example.com/a",
                    "requested_url": "https://example.com/a",
                    "success": True,
                    "status_code": 200,
                    "title": "Q4 Macro Report",
                    "markdown": "# Q4 Macro Report\n\n" + ("GDP grew 6.5% year-over-year. " * 20),
                    "markdown_mode": "fit" if fit else "raw",
                    "error": "",
                },
                {
                    "url": "https://example.com/fail",
                    "requested_url": "https://example.com/fail",
                    "success": False,
                    "status_code": 404,
                    "title": "",
                    "markdown": "",
                    "markdown_mode": "fit" if fit else "raw",
                    "error": "HTTP 404",
                },
            ]

        with tempfile.TemporaryDirectory() as td:
            res = ri.run_web_read(
                ["https://example.com/a", "https://example.com/a", "https://example.com/fail", "ftp://bad.example/x"],
                fit=True,
                max_chars=120,
                out_dir=Path(td),
                crawler_fn=fake_crawler,
            )
            self.assertEqual(res["total_urls"], 3)
            self.assertEqual(res["ok_count"], 1)
            self.assertEqual(res["failed_count"], 2)
            self.assertTrue(Path(res["report_md"]).is_file())
            self.assertTrue(Path(res["report_json"]).is_file())
            p0 = res["pages"][0]
            self.assertTrue(p0["truncated"])
            self.assertIn("[...truncated...]", p0["markdown"])
            self.assertTrue(Path(p0["file"]).is_file())
            self.assertEqual(res["pages"][2]["error"], "Unsupported URL scheme: ftp")

    def test_filter_clean_viewer_comments_and_lang_geo(self):
        hl_vi, gl_vi = ri._resolve_lang_geo(channel_id="goc_nhin_vu")
        self.assertEqual((hl_vi, gl_vi), ("vi", "VN"))
        hl_ja, gl_ja = ri._resolve_lang_geo(channel_id="hokai_keizai_jp")
        self.assertEqual((hl_ja, gl_ja), ("ja", "JP"))
        hl_pl, gl_pl = ri._resolve_lang_geo(channel_id="mapa_ekonomii_pl")
        self.assertEqual((hl_pl, gl_pl), ("pl", "PL"))

        raw = [
            {"author": "ad", "like_count": 999, "text": "Đăng ký ngay tại https://spam.example.com để nhận quà"},
            {"author": "short", "like_count": 50, "text": "Hay quá"},
            {"author": "u1", "like_count": 120, "text": "Con tôi đang học lớp 10 mà phân vân có nên đầu tư 500 triệu học đại học không"},
            {"author": "u2", "like_count": 350, "text": "Mình đi làm kỹ thuật điện 2 năm, chỗ làm cần tay nghề thật chứ không chỉ nhìn bằng cấp"},
            {"author": "u2_dup", "like_count": 5, "text": "Mình đi làm kỹ thuật điện 2 năm, chỗ làm cần tay nghề thật chứ không chỉ nhìn bằng cấp"},
        ]
        cleaned = ri.filter_clean_viewer_comments(raw, max_keep=5)
        self.assertEqual(len(cleaned), 2)
        self.assertEqual(cleaned[0]["likes"], 350)
        self.assertEqual(cleaned[1]["likes"], 120)


if __name__ == "__main__":
    unittest.main()
