#!/usr/bin/env python3
"""Deterministic tests for the in-house launch_video skill."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_module(name):
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


inspect_project = load_module("inspect_project")
render_launch = load_module("render_launch")
verify_frames = load_module("verify_frames")


def valid_plan(**changes):
    plan = {
        "product": "Dummy Desk",
        "hook": "Dummy Desk turns launch notes into one clear plan",
        "highlights": [
            "See every scene before you render",
            "Keep private project details out of frame",
            "Export one clean video for review",
        ],
        "closing": "Dummy Desk. Plan it. Render it. Review it.",
        "format": "landscape",
        "duration": 20,
        "tone": "clear",
        "fictional": True,
    }
    plan.update(changes)
    return plan


class InspectorTests(unittest.TestCase):
    def test_secrets_hidden_files_and_symlinks_are_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "README.md").write_text(
                "Contact owner@example.com. API_KEY=abc123. "
                "Internal http://localhost:3000/admin",
                encoding="utf-8",
            )
            (root / "package.json").write_text(
                json.dumps({"name": "dummy", "description": "safe", "version": "1"}),
                encoding="utf-8",
            )
            (root / ".env").write_text("TOKEN=hidden", encoding="utf-8")
            (root / "api_token.txt").write_text("hidden", encoding="utf-8")
            (root / ".hidden.txt").write_text("hidden", encoding="utf-8")
            (root / "src").mkdir()
            (root / "src" / "app.py").write_text("print('safe')", encoding="utf-8")
            (root / "src" / "README.md").write_text("nested secret text", encoding="utf-8")
            outside = root / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            os.symlink(outside, root / "linked.txt")

            result = inspect_project.inspect(str(root))

            self.assertEqual(result["project"], root.name)
            self.assertIn("src/app.py", result["files"])
            self.assertNotIn(".env", result["files"])
            self.assertNotIn("api_token.txt", result["files"])
            self.assertNotIn(".hidden.txt", result["files"])
            self.assertNotIn("linked.txt", result["files"])
            self.assertNotIn("owner@example.com", result["readme_head"])
            self.assertNotIn("abc123", result["readme_head"])
            self.assertNotIn("localhost", result["readme_head"])
            self.assertNotIn("nested secret text", result["readme_head"])
            self.assertEqual(result["package"]["name"], "dummy")

    def test_redaction_covers_bearer_and_known_secret_shapes(self):
        text = "Authorization: Bearer abcdefghijklmnop and sk-abcdefghijklmnop"
        redacted = inspect_project.redact(text)
        self.assertNotIn("abcdefghijklmnop", redacted)
        self.assertIn("[redacted]", redacted)


class PlanTests(unittest.TestCase):
    def test_valid_plan_normalises(self):
        plan = render_launch.validate_plan(valid_plan())
        self.assertEqual(plan["duration"], 20)
        self.assertEqual(len(render_launch.build_scenes(plan)), 5)
        self.assertIn("Dummy Desk", plan["share_copy"])

    def test_comma_rule_blocks_copy(self):
        with self.assertRaisesRegex(ValueError, "comma rule"):
            render_launch.validate_plan(valid_plan(hook="Fast, and clear"))

    def test_sensitive_copy_blocks_render(self):
        for hook in (
            "Email owner@example.com for access",
            "Open http://localhost:3000/admin now",
            "Use token=abcdefghijklmnop today",
        ):
            with self.subTest(hook=hook):
                with self.assertRaisesRegex(ValueError, "sensitive copy"):
                    render_launch.validate_plan(valid_plan(hook=hook))

    def test_format_duration_and_highlights_are_bounded(self):
        with self.assertRaises(ValueError):
            render_launch.validate_plan(valid_plan(format="wide"))
        with self.assertRaises(ValueError):
            render_launch.validate_plan(valid_plan(duration=14))
        with self.assertRaises(ValueError):
            render_launch.validate_plan(valid_plan(duration=20.5))
        with self.assertRaises(ValueError):
            render_launch.validate_plan(valid_plan(highlights=["a", "b", "c", "d"]))

    def test_long_copy_is_rejected_before_render(self):
        with self.assertRaisesRegex(ValueError, "limit is 90"):
            render_launch.validate_plan(valid_plan(hook="x" * 91))

    def test_wrap_keeps_scene_to_three_lines(self):
        text = "A clear launch story with enough detail to wrap safely inside the frame"
        for width, height in render_launch.FORMATS.values():
            wrapped, size = render_launch.wrap_scene(text, width, height)
            self.assertLessEqual(len(wrapped.splitlines()), 3)
            self.assertGreaterEqual(size, 34)

    def test_scene_frames_sum_to_exact_duration(self):
        counts = render_launch.scene_frame_counts(20, 5)
        self.assertEqual(sum(counts), 600)
        self.assertEqual(counts, [120, 120, 120, 120, 120])
        self.assertEqual(sum(render_launch.scene_frame_counts(17, 5)), 510)


class RenderCommandTests(unittest.TestCase):
    def test_render_uses_cinematic_motion_generated_score_and_textfiles(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "approved.png"
            image.write_bytes(b"not decoded because ffmpeg is mocked")
            commands = []

            def fake_run(command):
                commands.append(command)
                output = Path(command[-1])
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"media")

            with mock.patch.object(render_launch.shutil, "which", return_value="/usr/bin/ffmpeg"):
                with mock.patch.object(render_launch, "run_ffmpeg", side_effect=fake_run):
                    output = render_launch.render(valid_plan(), [str(image)], str(root / "out"))

            self.assertTrue(Path(output).is_file())
            joined = " ".join(commands[0])
            self.assertIn("textfile=", joined)
            self.assertIn("force_original_aspect_ratio=increase", joined)
            self.assertIn("zoompan", joined)
            self.assertIn("xfade=transition=fade", joined)
            self.assertIn("generated-score.wav", joined)
            self.assertNotIn("anullsrc", joined)
            self.assertNotIn("{index}", joined)
            self.assertNotIn("http://", joined)
            self.assertNotIn("https://", joined)

    def test_music_requires_licence_note(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "approved.png"
            music = root / "track.mp3"
            image.write_bytes(b"image")
            music.write_bytes(b"audio")
            with self.assertRaisesRegex(ValueError, "music_licence"):
                render_launch.render(
                    valid_plan(), [str(image)], str(root / "out"), music=str(music)
                )


class VerifyTests(unittest.TestCase):
    def test_frame_times_centre_each_scene(self):
        self.assertEqual(verify_frames.frame_times(20, 5), [2.0, 6.0, 10.0, 14.0, 18.0])

    def test_parse_probe_extracts_facts(self):
        facts = verify_frames.parse_probe({
            "streams": [
                {
                    "codec_type": "video",
                    "codec_name": "h264",
                    "width": 1920,
                    "height": 1080,
                    "avg_frame_rate": "30/1",
                },
                {"codec_type": "audio", "codec_name": "aac"},
            ],
            "format": {"duration": "20.000"},
        })
        self.assertEqual(facts["width"], 1920)
        self.assertEqual(facts["audio_codec"], "aac")
        self.assertEqual(facts["duration"], 20.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)


class ScoreTests(unittest.TestCase):
    def test_generated_score_is_stereo_wav(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "score.wav"
            render_launch.write_generated_score(str(path), 2)
            self.assertGreater(path.stat().st_size, 300000)
            self.assertEqual(path.read_bytes()[:4], b"RIFF")

    def test_voiceover_requires_licence_note(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            image = root / "approved.png"
            voice = root / "voice.mp3"
            image.write_bytes(b"image")
            voice.write_bytes(b"audio")
            with self.assertRaisesRegex(ValueError, "voice_licence"):
                render_launch.render(
                    valid_plan(), [str(image)], str(root / "out"), voiceover=str(voice)
                )
