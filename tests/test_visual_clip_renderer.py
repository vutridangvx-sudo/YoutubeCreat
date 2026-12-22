from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import doc_builder
import visual_clip_renderer as vcr


class TestVisualClipRenderer(unittest.TestCase):
    def test_video_builder_has_zero_imports_from_doc_builder(self) -> None:
        """AST proof that the `video_builder <-> doc_builder` circular import is broken."""
        vb_src = (SRC / "video_builder.py").read_text(encoding="utf-8")
        tree = ast.parse(vb_src)
        doc_imports: list[int] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "doc_builder" or alias.name.startswith("doc_builder."):
                        doc_imports.append(node.lineno)
            elif isinstance(node, ast.ImportFrom) and node.module == "doc_builder":
                doc_imports.append(node.lineno)
        self.assertEqual(doc_imports, [], f"video_builder.py still imports doc_builder at lines {doc_imports}")

    def test_select_adapter_routes_all_six_engine_modes(self) -> None:
        renderer = vcr.VisualClipRenderer()

        cases = [
            (
                vcr.VisualRenderSpec(clip_mode="hyperframes", duration=3.0, width=1920, height=1080, spec={"template": "t1"}),
                "hyperframes",
            ),
            (
                vcr.VisualRenderSpec(clip_mode="remotion", duration=3.0, width=1920, height=1080, spec={"composition": "KineticHeadline"}),
                "remotion",
            ),
            (
                vcr.VisualRenderSpec(clip_mode="doc_layer", duration=4.0, width=1920, height=1080, spec={"type": "chart"}),
                "doc_layer",
            ),
            (
                vcr.VisualRenderSpec(clip_mode="synthetic_card", duration=3.0, width=1920, height=1080, spec={"mode": "spec_counter"}),
                "tactical_rgba",
            ),
            (
                vcr.VisualRenderSpec(
                    clip_mode="video",
                    duration=3.0,
                    width=1920,
                    height=1080,
                    spec={"engine": "hyperframes", "template": "editorial_overlay_card"},
                ),
                "hyperframes",
            ),
            (
                vcr.VisualRenderSpec(
                    clip_mode="video",
                    duration=3.0,
                    width=1920,
                    height=1080,
                    spec={"mode": "reticle_stat", "value": "70%"},
                ),
                "tactical_rgba",
            ),
            (
                vcr.VisualRenderSpec(clip_mode="video", duration=3.0, width=1920, height=1080),
                "ffmpeg_media",
            ),
            (
                vcr.VisualRenderSpec(clip_mode="still_image", duration=3.0, width=1920, height=1080),
                "ffmpeg_media",
            ),
        ]
        for spec, expected_adapter in cases:
            selected = renderer.select_adapter(spec)
            self.assertEqual(selected.name, expected_adapter, f"Wrong adapter for {spec.clip_mode} / {spec.spec}")

    def test_fake_adapter_injection_and_unknown_mode_raises(self) -> None:
        fake = vcr.FakeClipAdapter(supported_modes={"remotion"})
        renderer = vcr.VisualClipRenderer(adapters=[fake])
        with tempfile.TemporaryDirectory() as tmp:
            out_p = Path(tmp) / "out.mp4"
            res = renderer.render_clip(
                vcr.VisualRenderSpec(clip_mode="remotion", duration=2.5, width=1280, height=720),
                out_p,
            )
            self.assertEqual(res.engine, "fake")
            self.assertEqual(res.duration_sec, 2.5)
            self.assertTrue(out_p.is_file())
            self.assertEqual(len(fake.calls), 1)

            with self.assertRaises(ValueError):
                renderer.render_clip(
                    vcr.VisualRenderSpec(clip_mode="unknown_mode", duration=1.0, width=1280, height=720),
                    out_p,
                )

    def test_hyperframes_adapter_blocks_cross_project_html(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ep_root = Path(tmp) / "runs" / "hokai_keizai_jp" / "ep01"
            other_ep = Path(tmp) / "runs" / "hokai_keizai_jp" / "ep99"
            ep_root.mkdir(parents=True, exist_ok=True)
            other_ep.mkdir(parents=True, exist_ok=True)
            foreign_html = other_ep / "custom.html"
            foreign_html.write_text("<html></html>", encoding="utf-8")

            spec = vcr.VisualRenderSpec(
                clip_mode="hyperframes",
                duration=2.0,
                width=1920,
                height=1080,
                episode_root=ep_root,
                spec={"composition_path": str(foreign_html)},
            )
            with self.assertRaises(RuntimeError) as ctx:
                vcr.VisualClipRenderer().render_clip(spec, ep_root / "out.mp4")
            self.assertIn("BLOCKED cross-project", str(ctx.exception))

    def test_doc_builder_archival_alias_and_probe_backends(self) -> None:
        self.assertIs(doc_builder._render_archival_clean_clip, vcr.render_archival_clean_clip)
        self.assertIs(doc_builder._make_archival_frame_overlay_png, vcr.make_archival_frame_overlay_png)
        status = vcr.VisualClipRenderer.probe_backends()
        self.assertIn("rust_ready", status)
        self.assertIn("active_encoder", status)


if __name__ == "__main__":
    unittest.main()
