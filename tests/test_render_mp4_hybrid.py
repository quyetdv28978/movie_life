"""Tests for hub task #3040: [MOVIE] CĐ4 render.py takes Flow .mp4 clips via motion_plan.json.

Covers: (a) load_motion_plan schema + validation, (b) a beat with a 720p Flow
clip renders Lanczos-upscaled to 1920x1080@30fps trimmed/looped to the beat's
TTS duration and concats smoothly with still beats, (c) the clip's native
audio lands in an SFX bed (silence on still beats) for B2 mixing at -18 dB
under the -14 LUFS narration, (d) no motion_plan leaves the old still-only
behaviour untouched, (e) Shorts 1080x1920 dimensions.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.render import (
    HYBRID_SFX_DUCK_DB,
    build_b4_visual_bed,
    load_motion_plan,
    probe_media_duration,
    probe_media_streams,
    render_b2_episode,
)


def _make_flow_clip(path: Path, seconds: float = 2.0) -> Path:
    """720p Flow-style clip: testsrc video + 440 Hz sine audio."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc=size=1280x720:rate=30:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
            "-t", str(seconds),
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2", str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _make_still(path: Path, color: str = "red") -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s=640x360:d=0.1",
            "-frames:v", "1", str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _make_narration_wav(path: Path, seconds: float = 7.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=220:duration={seconds}",
            "-t", str(seconds), "-c:a", "pcm_s16le", str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


def _max_volume_db(path: Path) -> float | None:
    res = subprocess.run(
        ["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    for line in res.stderr.splitlines():
        if "max_volume" in line:
            return float(line.split("max_volume:")[1].split("dB")[0].strip())
    return None


class TestMotionPlan(unittest.TestCase):
    def test_load_motion_plan(self) -> None:
        """(a) Relative clip paths resolve against the plan file; beats are 1-based."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            clip = _make_flow_clip(td_path / "clips" / "beat02_flow.mp4")
            plan_path = td_path / "motion_plan.json"
            plan_path.write_text(json.dumps(
                {"version": 1, "clips": [{"beat": 2, "clip": "clips/beat02_flow.mp4"}]},
            ), encoding="utf-8")
            plan = load_motion_plan(plan_path)
            self.assertEqual(plan, {2: clip})

    def test_load_motion_plan_missing_clip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plan_path = Path(td) / "motion_plan.json"
            plan_path.write_text(json.dumps(
                {"version": 1, "clips": [{"beat": 1, "clip": "nope.mp4"}]},
            ), encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                load_motion_plan(plan_path)

    def test_load_motion_plan_bad_beat(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            plan_path = Path(td) / "motion_plan.json"
            plan_path.write_text(json.dumps(
                {"version": 1, "clips": [{"beat": 0, "clip": "x.mp4"}]},
            ), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_motion_plan(plan_path)


class TestHybridBed(unittest.TestCase):
    def _fixtures(self, td_path: Path):
        imgs = [_make_still(td_path / f"beat{i}.png", c)
                for i, c in enumerate(("red", "green", "blue"), start=1)]
        clip = _make_flow_clip(td_path / "flow720.mp4", seconds=2.0)
        plan_path = td_path / "motion_plan.json"
        plan_path.write_text(json.dumps(
            {"version": 1, "clips": [{"beat": 2, "clip": "flow720.mp4"}]},
        ), encoding="utf-8")
        return imgs, clip, load_motion_plan(plan_path)

    def test_hybrid_beat_upscale_and_sfx_bed(self) -> None:
        """(b)+(c) Beat 2 renders the 720p clip upscaled to 1920x1080@30fps,
        trimmed to its 3 s TTS window; the SFX bed spans all beats with the
        clip's audio only in the beat-2 window."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            imgs, _clip, plan = self._fixtures(td_path)
            out = td_path / "bed.mp4"
            res = build_b4_visual_bed(
                imgs, [2.0, 3.0, 2.0], out, motion_plan=plan,
            )
            self.assertEqual(res["beat_count"], 3)
            self.assertEqual(res["hybrid_clips"], 1)
            self.assertEqual(res["resolution"], "1920x1080")
            self.assertIsNotNone(res["sfx_bed"])
            self.assertAlmostEqual(res["duration_sec"] or 0, 7.0, delta=0.3)
            streams = probe_media_streams(out)
            self.assertEqual(streams["video"]["width"], 1920)
            self.assertEqual(streams["video"]["height"], 1080)
            self.assertEqual(streams["fps"], 30)
            sfx = Path(res["sfx_bed"])
            self.assertAlmostEqual(probe_media_duration(sfx) or 0, 7.0, delta=0.3)
            # Clip audio is present in the bed (sine at full scale, not silence).
            max_db = _max_volume_db(sfx)
            self.assertIsNotNone(max_db)
            assert max_db is not None
            self.assertGreater(max_db, -40.0)

    def test_b2_mixes_sfx_bed_under_narration(self) -> None:
        """(c) The SFX bed mixes under narration via the existing bgm duck
        path at -18 dB; the B2 master stays -14 LUFS / TP <= -1.0 dBTP."""
        self.assertEqual(HYBRID_SFX_DUCK_DB, -18.0)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            imgs, _clip, plan = self._fixtures(td_path)
            bed = build_b4_visual_bed(imgs, [2.0, 3.0, 2.0], td_path / "bed.mp4",
                                      motion_plan=plan)
            nar = _make_narration_wav(td_path / "nar.wav", seconds=7.0)
            out = td_path / "ep.mp4"
            res = render_b2_episode(
                Path(bed["bed_mp4"]), nar, out,
                bgm_path=Path(bed["sfx_bed"]),
                bgm_duck_db=HYBRID_SFX_DUCK_DB,
            )
            self.assertTrue(res["bgm_mixed"])
            self.assertEqual(res["bgm_duck_db"], -18.0)
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertAlmostEqual(res["duration_sec"] or 0, 7.0, delta=0.5)

    def test_no_motion_plan_unchanged(self) -> None:
        """(d) Without motion_plan the bed is still-only: no SFX file, same shape."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            imgs = [_make_still(td_path / f"beat{i}.png", c)
                    for i, c in enumerate(("red", "green"), start=1)]
            out = td_path / "bed.mp4"
            res = build_b4_visual_bed(imgs, [2.0, 2.0], out)
            self.assertEqual(res["hybrid_clips"], 0)
            self.assertIsNone(res["sfx_bed"])
            self.assertFalse((td_path / "bed_sfx.m4a").exists())
            self.assertAlmostEqual(res["duration_sec"] or 0, 4.0, delta=0.3)

    def test_hybrid_vertical_shorts_dims(self) -> None:
        """(e) Shorts A3: clip upscales to 1080x1920 instead of 1920x1080."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            imgs, _clip, plan = self._fixtures(td_path)
            out = td_path / "bed_v.mp4"
            res = build_b4_visual_bed(imgs, [2.0, 3.0, 2.0], out,
                                      width=1080, height=1920, motion_plan=plan)
            self.assertEqual(res["resolution"], "1080x1920")
            streams = probe_media_streams(out)
            self.assertEqual(streams["video"]["width"], 1080)
            self.assertEqual(streams["video"]["height"], 1920)


if __name__ == "__main__":
    unittest.main()
