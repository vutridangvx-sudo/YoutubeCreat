import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import hw_accel  # noqa: E402


def _arg(args: list[str], flag: str) -> str | None:
    return args[args.index(flag) + 1] if flag in args else None


class EncodeProfileTest(unittest.TestCase):
    def setUp(self) -> None:
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("SVP_ENCODE_PROFILE", None)
        os.environ.pop("SVP_NVENC_CQ", None)

    def tearDown(self) -> None:
        self._env.stop()

    def test_archetype_mapping(self) -> None:
        self.assertEqual(hw_accel.encode_profile_for_archetype("illustrated_storytelling"), "still")
        self.assertEqual(hw_accel.encode_profile_for_archetype("audio_first_ambient"), "still")
        self.assertEqual(hw_accel.encode_profile_for_archetype("editorial_commentary"), "standard")
        self.assertEqual(hw_accel.encode_profile_for_archetype(""), "standard")
        self.assertEqual(hw_accel.encode_profile_for_archetype("illustrated_storytelling", "standard"), "standard")
        self.assertEqual(hw_accel.encode_profile_for_archetype("documentary_broll", "still"), "still")
        self.assertEqual(hw_accel.encode_profile_for_archetype("documentary_broll", "bogus"), "standard")

    def test_standard_profile_unchanged_cpu(self) -> None:
        hw_accel.set_encode_profile("standard")
        with mock.patch.object(hw_accel, "get_active_encoder", return_value="libx264"):
            args = hw_accel.video_encode_args(crf=15, gop=30)
        self.assertEqual(_arg(args, "-crf"), "15")
        self.assertEqual(_arg(args, "-g"), "30")

    def test_still_profile_cpu_raises_crf_and_gop(self) -> None:
        hw_accel.set_encode_profile("still")
        with mock.patch.object(hw_accel, "get_active_encoder", return_value="libx264"):
            seg = hw_accel.video_encode_args(crf=15, gop=30)
            concat = hw_accel.video_encode_args(crf=16, faststart=True)
        self.assertEqual(_arg(seg, "-crf"), "20")
        self.assertEqual(_arg(seg, "-g"), "180")
        self.assertEqual(_arg(concat, "-crf"), "21")
        self.assertEqual(_arg(concat, "-g"), "180")

    def test_still_profile_nvenc_cq(self) -> None:
        hw_accel.set_encode_profile("still")
        with mock.patch.object(hw_accel, "get_active_encoder", return_value="h264_nvenc"):
            args = hw_accel.video_encode_args(crf=17, gop=30)
        self.assertEqual(_arg(args, "-cq"), "24")
        self.assertEqual(_arg(args, "-g"), "180")

    def test_cache_tag_changes_with_profile(self) -> None:
        with mock.patch.object(hw_accel, "get_active_encoder", return_value="h264_nvenc"):
            hw_accel.set_encode_profile("standard")
            std = hw_accel.encoder_cache_tag()
            hw_accel.set_encode_profile("still")
            still = hw_accel.encoder_cache_tag()
        self.assertEqual(std, "h264_nvenc")
        self.assertEqual(still, "h264_nvenc@still")


if __name__ == "__main__":
    unittest.main()
