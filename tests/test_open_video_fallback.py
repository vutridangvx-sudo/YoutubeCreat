import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import open_video_fallback as fallback
from compliance_guard import _is_cleared_license


class TestFallback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.items = [dict(url=f"https://upload.wikimedia.org/{i}.webm", title="Train tunnel",
                           license="CC BY-SA 4.0", compliance_verdict="APPROVED", for_scenes=["s1"])
                      for i in range(2)]
        self.shot = dict(shot_id="a", scene_id="s1", queries=["train tunnel"],
                         recommended_asset_type="video_broll", video_candidates=self.items)

    def run_case(self, download=False):
        (self.root / "approved_sources.json").write_text(json.dumps(dict(approved_candidates=self.items)))
        (self.root / "shot_candidates.json").write_text(json.dumps(dict(shots=[self.shot])))
        return fallback.collect(self.root, download)

    def test_license_precedes_domain(self):
        for license_name in ("CC BY-ND", "https://creativecommons.org/licenses/by-nc/3.0/", "CC BY-NC-SA"):
            self.assertFalse(_is_cleared_license(license_name, self.items[0]["url"]))
            self.assertFalse(fallback.eligible(dict(self.items[0], license=license_name)))

    def test_filter(self):
        for change in [dict(url="https://youtube.com/a.mp4"), dict(channel="Sora/OpenAI"),
                       dict(compliance_verdict="REJECTED"), dict(license="")]:
            self.assertFalse(fallback.eligible(dict(self.items[0], **change)))
        self.items[0]["title"] = "Train"
        self.items[1]["for_scenes"] = ["s2"]
        self.assertEqual(self.run_case()["shots"][0]["status"], "missing")

    @patch.object(fallback, "ingest_video")
    def test_retry(self, ingest):
        ingest.side_effect = [TimeoutError(), dict(media=dict(duration_sec=10, width=1920))]
        row = self.run_case(True)["shots"][0]
        self.assertEqual(row["url"], self.items[1]["url"])
        self.assertEqual(row["status"], "needs_review")
        self.assertEqual(ingest.call_count, 2)

    @patch.object(fallback, "ingest_video")
    @patch.object(fallback, "probe_media", return_value=dict(duration_sec=10, width=1920))
    def test_resume(self, probe, ingest):
        slot = self.root / "sources" / "existing"
        slot.mkdir(parents=True)
        (slot / "manifest.json").write_text(json.dumps(dict(original_url=self.items[0]["url"])))
        (slot / "raw_video.mp4").touch()
        self.assertEqual(self.run_case(True)["shots"][0]["slot"], "existing")
        ingest.assert_not_called()

    def test_local_media_roundtrip(self):
        import shutil
        import subprocess
        import httpx
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg and ffprobe required")
        clip = self.root / "fixture.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:duration=3", "-c:v", "libx264", str(clip)], check=True)
        self.items[0]["url"] = "https://upload.wikimedia.org/fixture.mp4"
        with patch("media_ingest.httpx.stream") as stream:
            stream.return_value.__enter__.return_value = httpx.Response(
                200, content=clip.read_bytes(), request=httpx.Request("GET", self.items[0]["url"]))
            first = self.run_case(True)
            self.assertFalse(first["failed"], first)
            slot = first["shots"][0]["slot"]
            video = self.root / "sources" / slot / "raw_video.mp4"
            self.assertEqual(fallback.probe_media(video)["width"], 320)
            self.assertEqual(self.run_case(True)["shots"][0]["slot"], slot)
            stream.assert_called_once()
