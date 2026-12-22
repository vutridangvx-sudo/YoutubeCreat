import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from visual_matcher import audit_scenes_semantic_alignment, audit_short_visual_anti_repetition


def _make_gen_source(
    base_dir: Path,
    name: str,
    *,
    template: str = "",
    image_path: str = "",
    light_paper: bool = False,
    stripe_seed: int = 0,
) -> Path:
    d = base_dir / name
    d.mkdir(parents=True, exist_ok=True)
    vid = d / "raw_video.mp4"
    vid.write_bytes(b"fake_mp4")
    mf = {
        "source_id": f"local_editorial_gfx:{name}",
        "source_type": "generated_editorial_gfx",
        "generator_script": "hyperframes_renderer.py",
        "license": "Original Studio Graphic",
    }
    (d / "manifest.json").write_text(json.dumps(mf), encoding="utf-8")
    if template or image_path:
        pr = {"template": template, "props": {"image_path": image_path} if image_path else {}}
        (d / "props.json").write_text(json.dumps(pr), encoding="utf-8")

    sg = d / "shot_grid"
    sg.mkdir(exist_ok=True)
    bg = (247, 245, 240) if light_paper else (24, 28, 36)
    im = Image.new("RGB", (360, 640), bg)
    draw = ImageDraw.Draw(im)
    if not light_paper and stripe_seed > 0:
        for x in range(20, 340, 18):
            val = ((x * stripe_seed * 37) // 13) % 180 + 45
            draw.rectangle([x, 30, x + 9, 280], fill=(val, (val * 2) % 200 + 30, 120))
    im.save(sg / "ts_0002s.jpg", quality=90)
    return vid


class TestShortAntiRepetitionGuard(unittest.TestCase):
    def test_blocks_multi_sliced_generated_clip_in_short(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            g1 = _make_gen_source(root, "short_gfx_01", stripe_seed=3)
            plan = {
                "video_format": "short_9x16",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "テスト文その一です。",
                        "shots": [
                            {"source_video_path": str(g1), "start": 0.1, "end": 3.5, "visual_verified": "2D schematic first half"},
                            {"source_video_path": str(g1), "start": 3.6, "end": 7.0, "visual_verified": "2D schematic second half"},
                        ],
                    }
                ],
            }
            rep = audit_short_visual_anti_repetition(plan)
            self.assertFalse(rep["passed"])
            self.assertTrue(any("SHORT_GEN_CLIP_REUSE" in v for v in rep["violations"]))

    def test_blocks_underlying_still_image_reuse_in_short(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            g1 = _make_gen_source(root, "card_a", template="hatsumei_short_punch", image_path="D:/photos/shibuya_station.jpg", stripe_seed=2)
            g2 = _make_gen_source(root, "card_b", template="hatsumei_archival_story", image_path="D:/photos/shibuya_station.jpg", stripe_seed=9)
            plan = {
                "video_format": "short_9x16",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "渋谷駅の切替工事の記録です。",
                        "shots": [
                            {"source_video_path": str(g1), "start": 0.1, "end": 3.5, "visual_verified": "Card A over Shibuya photo"},
                            {"source_video_path": str(g2), "start": 0.1, "end": 3.5, "visual_verified": "Card B over same Shibuya photo"},
                        ],
                    }
                ],
            }
            rep = audit_short_visual_anti_repetition(plan)
            self.assertFalse(rep["passed"])
            self.assertTrue(any("SHORT_STILL_IMAGE_REUSE" in v for v in rep["violations"]))

    def test_blocks_material_cutaway_and_consecutive_light_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shots = []
            for idx in range(1, 9):
                is_cut = idx in (1, 2)
                vid = _make_gen_source(
                    root,
                    f"shot_{idx:02d}",
                    template="material_cutaway" if is_cut else "",
                    light_paper=is_cut,
                    stripe_seed=idx * 7,
                )
                shots.append(
                    {
                        "source_video_path": str(vid),
                        "start": 0.1,
                        "end": 3.2,
                        "visual_verified": f"Distinct visual #{idx} verified clean frame",
                    }
                )
            plan = {
                "video_format": "short_9x16",
                "scenes": [{"scene_id": "s1", "narration": "八つのカットの検証です。", "shots": shots}],
            }
            rep = audit_short_visual_anti_repetition(plan)
            self.assertFalse(rep["passed"])
            joined = "\n".join(rep["violations"])
            self.assertIn("SHORT_TEMPLATE_MONOTONY", joined)
            self.assertIn("SHORT_CONSECUTIVE_LIGHT_CARDS", joined)

    def test_blocks_perceptual_duplicate_background_without_props(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Same stripe_seed=11 simulates identical background photo baked into two separate HTML videos
            g1 = _make_gen_source(root, "baked_card_1", stripe_seed=11)
            g2 = _make_gen_source(root, "baked_card_2", stripe_seed=11)
            plan = {
                "video_format": "short_9x16",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "narration": "背景画像の重複を視覚ハッシュで検知します。",
                        "shots": [
                            {"source_video_path": str(g1), "start": 0.1, "end": 3.5, "visual_verified": "Card 1 with baked background"},
                            {"source_video_path": str(g2), "start": 0.1, "end": 3.5, "visual_verified": "Card 2 with identical baked background"},
                        ],
                    }
                ],
            }
            rep = audit_short_visual_anti_repetition(plan)
            self.assertFalse(rep["passed"])
            self.assertTrue(any("SHORT_PERCEPTUAL_BG_REUSE" in v for v in rep["violations"]))

    def test_diverse_zero_repetition_short_passes_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shots = []
            # Mix distinct dark/photo textures and well-separated single light schematics
            for idx in range(1, 11):
                is_light = idx in (3, 7)
                tpl = "material_cutaway" if idx == 3 else ("flow_2d" if idx == 7 else "hatsumei_short_punch" if idx <= 2 else "")
                vid = _make_gen_source(
                    root,
                    f"unique_shot_{idx:02d}",
                    template=tpl,
                    image_path=f"D:/photos/unique_{idx:02d}.jpg" if not is_light else "",
                    light_paper=is_light,
                    stripe_seed=idx * 19 + 5,
                )
                # Ensure unique texture pattern per non-light card
                if not is_light:
                    im = Image.open(vid.parent / "shot_grid" / "ts_0002s.jpg")
                    dr = ImageDraw.Draw(im)
                    for k in range(8):
                        x0 = (idx * 29 + k * 41) % 300 + 10
                        y0 = (idx * 17 + k * 31) % 210 + 30
                        dr.ellipse([x0, y0, x0 + 28, y0 + 28], fill=(220, (idx * 40) % 255, (k * 60) % 255))
                    im.save(vid.parent / "shot_grid" / "ts_0002s.jpg", quality=92)
                shots.append(
                    {
                        "source_video_path": str(vid),
                        "start": 0.1,
                        "end": 3.4,
                        "visual_verified": f"Unique engineering visual #{idx} verified",
                    }
                )
            plan = {
                "video_format": "short_9x16",
                "target_market": "ja",
                "scenes": [{"scene_id": "s1", "narration": "十個の完全に異なる映像カットで構成されたショート動画です。" * 3, "shots": shots}],
            }
            rep = audit_short_visual_anti_repetition(plan)
            self.assertTrue(rep["passed"], msg=f"Unexpected violations: {rep['violations']}")
            full = audit_scenes_semantic_alignment(plan, video_format="short_9x16", require_spoken_anchor_match=False)
            self.assertEqual(full["short_repetition_report"]["violations"], [])


if __name__ == "__main__":
    unittest.main()
