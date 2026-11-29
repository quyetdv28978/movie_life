"""Unit tests for the HTML/Playwright + ffmpeg Shorts template (#808)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.render import split_captions, write_ass_subtitles  # noqa: E402
from movie_life.template import (  # noqa: E402
    MAX_SCENE_SEC,
    MIN_SCENE_SEC,
    TEMPLATE_DIR,
    build_captions_from_beats,
    render_scene_frame,
    split_beats_into_scenes,
    validate_scenes,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_SCENES = ROOT / "templates" / "shorts" / "parasite_sample_scenes.json"
SCRIPT = Path("/home/hatch/workspace/repos/movie_life/benchmarks/parasite_ep01_script.json")


class TestTemplate(unittest.TestCase):
    def test_sample_scene_list_valid_pace(self) -> None:
        data = json.loads(SAMPLE_SCENES.read_text(encoding="utf-8"))
        scenes = validate_scenes(data["scenes"])
        self.assertGreaterEqual(len(scenes), 10)
        for s in scenes:
            dur = float(s["end_sec"]) - float(s["start_sec"])
            self.assertGreaterEqual(dur, MIN_SCENE_SEC - 0.05)
            self.assertLessEqual(dur, MAX_SCENE_SEC + 0.05)
        self.assertAlmostEqual(float(scenes[-1]["end_sec"]), data["audio_dur_sec"], places=1)

    def test_validate_rejects_gap_and_bad_pace(self) -> None:
        with self.assertRaises(ValueError):
            validate_scenes([
                {"start_sec": 0, "end_sec": 3.0, "image": "sample:beat1"},
                {"start_sec": 3.5, "end_sec": 6.5, "image": "sample:beat2"},
            ])
        with self.assertRaises(ValueError):
            validate_scenes([{"start_sec": 0, "end_sec": 6.0, "image": "sample:beat1"}])
        with self.assertRaises(ValueError):
            validate_scenes([{"start_sec": 0, "end_sec": 2.0, "image": "sample:beat1"}])

    def test_split_beats_into_scenes_pace(self) -> None:
        beats = [
            {"t_start": 0, "t_end": 3, "label": "a", "image_key": "beat1"},
            {"t_start": 3, "t_end": 20, "label": "b", "image_key": "beat2"},
        ]
        scenes = split_beats_into_scenes(beats, scale=1.0)
        validate_scenes(scenes)
        self.assertEqual(scenes[0]["start_sec"], 0.0)
        self.assertEqual(scenes[-1]["end_sec"], 20.0)

    def test_captions_from_beats_use_narration_display(self) -> None:
        spec = json.loads(SCRIPT.read_text(encoding="utf-8"))
        caps = build_captions_from_beats(spec, 63.2)
        self.assertTrue(caps)
        self.assertEqual(caps[0]["text"], spec["beats"][0]["narration_display"])
        self.assertEqual(caps[-1]["text"], spec["cta"])
        self.assertAlmostEqual(caps[-1]["end_sec"], 63.2, places=1)
        # Every beat covered, no overlaps
        for a, b in zip(caps, caps[1:]):
            self.assertLessEqual(a["end_sec"], b["start_sec"] + 0.01)

    def test_ass_captions_no_overflow_vertical(self) -> None:
        spec = json.loads(SCRIPT.read_text(encoding="utf-8"))
        caps = build_captions_from_beats(spec, 63.2)
        with tempfile.TemporaryDirectory() as td:
            ass = Path(td) / "caps.ass"
            write_ass_subtitles(caps, ass, play_res=(1080, 1920), font_name="Be Vietnam Pro")
            text = ass.read_text(encoding="utf-8")
            self.assertIn("PlayResX: 1080", text)
            self.assertIn("PlayResY: 1920", text)
            self.assertIn("WrapStyle: 0", text)
            # Split view: no cue exceeds 2 lines / 26 chars per line
            split = split_captions(caps, max_chars_per_line=26, max_lines=2)
            for cue in split:
                lines = cue["text"].split("\n")
                self.assertLessEqual(len(lines), 2, cue)
                for ln in lines:
                    self.assertLessEqual(len(ln), 26, cue)

    def test_scene_html_has_required_tokens(self) -> None:
        html_text = (TEMPLATE_DIR / "scene.html").read_text(encoding="utf-8")
        for token in ("__IMAGE_URL__", "__HOOK_TITLE__", "__SHOW_HOOK__",
                      "__PROGRESS_PCT__", "__SCENE_LABEL__", "__TIME_LABEL__",
                      "__GRADE__", "__FONT_DIR__", "Montserrat", "Be Vietnam Pro",
                      "vignette", "progress-fill"):
            self.assertIn(token, html_text)

    def test_render_one_frame_1080x1920(self) -> None:
        data = json.loads(SAMPLE_SCENES.read_text(encoding="utf-8"))
        scene = dict(data["scenes"][0])
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            from movie_life.template import make_sample_image
            still = make_sample_image("beat1", td_path / "beat1.png")
            scene["image"] = str(still)
            png = td_path / "frame.png"
            render_scene_frame(scene, 63.2, data["hook_title"], png)
            self.assertTrue(png.exists())
            self.assertGreater(png.stat().st_size, 10000)
            # Verify exact dimensions via ffprobe
            import subprocess
            res = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "csv=p=0", str(png)],
                check=True, capture_output=True, text=True,
            )
            self.assertEqual(res.stdout.strip(), "1080,1920")


if __name__ == "__main__":
    unittest.main()
