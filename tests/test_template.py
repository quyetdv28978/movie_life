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
    _scene_clip,
    build_captions_from_beats,
    render_scene_frame,
    split_beats_into_scenes,
    validate_scenes,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_SCENES = ROOT / "templates" / "shorts" / "parasite_sample_scenes.json"
SCRIPT = ROOT / "benchmarks" / "parasite_ep01_script.json"

# Progress-bar fill colour (#F5A623) — sampled with a small tolerance for
# antialiasing at the fill edge.
AMBER = (245, 166, 35)


def _is_amber(px: tuple[int, ...], tol: int = 16) -> bool:
    return all(abs(int(a) - int(b)) <= tol for a, b in zip(px[:3], AMBER))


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
                      "__GRADE__", "__FONT_DIR__", "__BG_DISPLAY__",
                      "__UI_DISPLAY__", "__BODY_BG__",
                      "Montserrat", "Be Vietnam Pro",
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

    def test_render_ui_overlay_transparent(self) -> None:
        """#826: UI layer is transparent outside UI elements (overlay-ready)."""
        from PIL import Image

        from movie_life.template import make_sample_image
        data = json.loads(SAMPLE_SCENES.read_text(encoding="utf-8"))
        # Scene 4 starts ~9.5s in, so the progress fill is visible (~15%).
        scene = dict(data["scenes"][3])
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            still = make_sample_image("beat1", td_path / "beat1.png")
            scene["image"] = str(still)
            png = td_path / "ui.png"
            render_scene_frame(scene, 63.2, data["hook_title"], png, layer="ui")
            img = Image.open(png).convert("RGBA")
            self.assertEqual(img.size, (1080, 1920))
            # Corner: fully transparent (background layer hidden).
            self.assertEqual(img.getpixel((10, 10))[3], 0)
            self.assertEqual(img.getpixel((1070, 1910))[3], 0)
            # Progress fill (track top 64px, height 10px; fill starts x=48):
            # amber, opaque, at the same spot in every scene.
            px = img.getpixel((100, 69))
            self.assertEqual(px[3], 255, px)
            self.assertTrue(_is_amber(px), px)
            # Scene-label chip (left 48, top 130): present, with its designed
            # translucent background rgba(0,0,0,0.55) -> alpha ~140.
            chip_alpha = img.getpixel((60, 145))[3]
            self.assertAlmostEqual(chip_alpha, 140, delta=10, msg=chip_alpha)

    def test_scene_clip_keeps_ui_static_across_zoom(self) -> None:
        """#826 regression: Ken Burns zoom must not move/crop the UI.

        QA #821: on PR #9 the progress bar vanished in 17/63 sampled frames
        because zoompan cropped the composited frame. With the UI composited
        after zoompan, the amber fill and the scene-label chip must sit at
        the exact same pixels in the first and last frames of the clip.
        """
        import subprocess

        from PIL import Image

        from movie_life.template import make_sample_image
        data = json.loads(SAMPLE_SCENES.read_text(encoding="utf-8"))
        scene = dict(data["scenes"][3])
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            still = make_sample_image("beat1", td_path / "beat1.png")
            scene["image"] = str(still)
            bg = td_path / "bg.png"
            ui = td_path / "ui.png"
            render_scene_frame(scene, 63.2, data["hook_title"], bg)
            render_scene_frame(scene, 63.2, data["hook_title"], ui, layer="ui")
            clip = td_path / "clip.mp4"
            _scene_clip(bg, 3.0, clip, zoom_in=True, ui_png=ui)
            frames = []
            for t, name in ((0.2, "f_start.png"), (2.8, "f_end.png")):
                out = td_path / name
                subprocess.run(
                    ["ffmpeg", "-y", "-v", "error", "-ss", str(t),
                     "-i", str(clip), "-frames:v", "1", str(out)],
                    check=True, capture_output=True, text=True,
                )
                frames.append(Image.open(out).convert("RGB"))
            for img in frames:
                # Amber fill present at the same position in both frames.
                self.assertTrue(_is_amber(img.getpixel((100, 69))),
                                img.getpixel((100, 69)))
                # Scene-label chip border (left edge, amber) also static.
                self.assertTrue(_is_amber(img.getpixel((52, 145))),
                                img.getpixel((52, 145)))
                # Track area beyond the fill is NOT amber in either frame
                # (bar does not drift right as the zoom grows).
                self.assertFalse(_is_amber(img.getpixel((400, 69))),
                                 img.getpixel((400, 69)))


    def test_scene_clip_cache_hits_and_invalidates_on_change(self) -> None:
        from movie_life.template import make_sample_image
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            still = make_sample_image("cache", td_path / "still.png")
            clip = td_path / "scene_01.mp4"
            self.assertTrue(_scene_clip(still, 1.0, clip, zoom_in=True, width=540, height=960, fps=15, preset="ultrafast", crf="28"))
            mtime1 = clip.stat().st_mtime_ns
            self.assertFalse(_scene_clip(still, 1.0, clip, zoom_in=True, width=540, height=960, fps=15, preset="ultrafast", crf="28"))
            self.assertEqual(clip.stat().st_mtime_ns, mtime1)
            self.assertTrue(_scene_clip(still, 1.0, clip, zoom_in=False, width=540, height=960, fps=15, preset="ultrafast", crf="28"))

    def test_render_template_video_draft_mode(self) -> None:
        import subprocess
        from unittest.mock import patch
        from PIL import Image
        from movie_life.template import make_sample_image, render_template_video

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            still = make_sample_image("draft", td_path / "still.png")
            audio = td_path / "audio.wav"
            subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5",
                 "-ar", "24000", "-ac", "1", str(audio)],
                check=True, capture_output=True, text=True,
            )
            scenes = [{"scene": 1, "start_sec": 0.0, "end_sec": 2.5, "image": str(still)}]
            out_mp4 = td_path / "draft.mp4"

            def fake_render_frame(scene, total_dur, hook_title, out_png, layer="bg", page=None):
                mode = "RGBA" if layer == "ui" else "RGB"
                color = (0, 0, 0, 0) if layer == "ui" else (40, 60, 90)
                Image.new(mode, (1080, 1920), color).save(out_png)
                return out_png

            with patch("movie_life.template.render_scene_frame", side_effect=fake_render_frame):
                res = render_template_video(scenes, audio, out_mp4, work_dir=td_path / "wd", draft=True)
            self.assertTrue(res["draft"])
            self.assertEqual(res["resolution"], "540x960")
            self.assertEqual(res["fps"], 15)
            self.assertGreater(res["bytes"], 0)


if __name__ == "__main__":
    unittest.main()
