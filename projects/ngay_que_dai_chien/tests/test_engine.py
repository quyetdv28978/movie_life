"""Unit + smoke tests for the Ngay Que Dai Chien pilot engine.

Run from the project directory:
    python3 -m unittest tests.test_engine -v

The smoke test renders a real 2s clip (640x360, synth audio) and verifies it
with ffprobe. It is the slowest test (~1-2 min on this VM) and is skipped
automatically if pycairo is unavailable.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
sys.path.insert(0, PROJECT)

from engine import audio as audio_mod
from engine import choreography as choreo
from engine import handdrawn_fx
from engine import rig
from engine import render as render_mod
from engine import scene as scene_mod

try:
    import cairo  # noqa: F401
    HAS_CAIRO = True
except ImportError:
    HAS_CAIRO = False


def load_sb():
    return choreo.load_storyboard(os.path.join(PROJECT, "storyboard_pilot.json"))


class RigTest(unittest.TestCase):
    def test_all_poses_complete(self):
        for name, pose in rig.POSES.items():
            self.assertTrue(rig.validate_pose(pose), name)

    def test_lerp_endpoints(self):
        a, b = rig.get_pose("STAND"), rig.get_pose("GUARD")
        self.assertEqual(rig.lerp_pose(a, b, 0.0, ease=False), a)
        self.assertEqual(rig.lerp_pose(a, b, 1.0, ease=False), b)

    def test_lerp_midpoint(self):
        a, b = rig.get_pose("STAND"), rig.get_pose("GUARD")
        mid = rig.lerp_pose(a, b, 0.5, ease=False)
        for j in rig.JOINTS:
            self.assertAlmostEqual(mid[j][0], (a[j][0] + b[j][0]) / 2)
            self.assertAlmostEqual(mid[j][1], (a[j][1] + b[j][1]) / 2)

    def test_smoothstep_bounds(self):
        self.assertEqual(rig.smoothstep(0.0), 0.0)
        self.assertEqual(rig.smoothstep(1.0), 1.0)
        self.assertEqual(rig.smoothstep(0.5), 0.5)
        self.assertTrue(0.0 < rig.smoothstep(0.25) < 0.5)

    def test_unknown_pose_raises(self):
        with self.assertRaises(ValueError):
            rig.get_pose("NO_SUCH_POSE")

    def test_pose_track_holds_ends(self):
        keys = [(1.0, "STAND"), (3.0, "GUARD")]
        pose, _ = rig.pose_track(keys, 0.0)
        self.assertEqual(pose, rig.get_pose("STAND"))
        pose, _ = rig.pose_track(keys, 9.0)
        self.assertEqual(pose, rig.get_pose("GUARD"))

    def test_scalar_track(self):
        keys = [(0.0, 100.0), (2.0, 200.0)]
        self.assertEqual(rig.scalar_track(keys, 0.0), 100.0)
        self.assertEqual(rig.scalar_track(keys, 2.0), 200.0)
        self.assertAlmostEqual(rig.scalar_track(keys, 1.0), 150.0)


class StoryboardTest(unittest.TestCase):
    def test_storyboard_valid(self):
        sb = load_sb()
        self.assertEqual(choreo.validate_storyboard(sb), [])

    def test_shots_cover_75s(self):
        sb = load_sb()
        self.assertEqual(sb["target_duration_sec"], 75.0)
        self.assertEqual(sb["resolution"], {"width": 1920, "height": 1080})
        self.assertEqual(sb["fps"], 30)
        ids = [s["id"] for s in sb["shots"]]
        self.assertEqual(ids, ["S01", "S02", "S03", "S04", "S05",
                               "S06", "S07"])

    def test_no_forbidden_content_markers(self):
        # The brief bans two specific moves outright; the storyboard and the
        # choreography tracks must not contain them anywhere.
        with open(os.path.join(PROJECT, "storyboard_pilot.json"),
                  encoding="utf-8") as fh:
            blob = fh.read().lower()
        self.assertNotIn("bẻ gãy kiếm", blob)
        self.assertNotIn("phân thân", blob)
        with open(os.path.join(PROJECT, "engine", "choreography.py"),
                  encoding="utf-8") as fh:
            track_src = fh.read().lower()
        self.assertNotIn("sword_break", track_src)
        self.assertNotIn("clone_army", track_src)


class ChoreographyTest(unittest.TestCase):
    def test_frame_state_at_key_moments(self):
        sb = load_sb()
        for t in (0.0, 3.0, 7.0, 15.0, 20.0, 30.0, 40.0, 50.0, 60.0,
                  70.0, 74.9):
            st = choreo.frame_state(sb, t)
            rig.validate_pose(st.yellow_pose)
            rig.validate_pose(st.red_pose)
            self.assertTrue(1.0 <= st.zoom <= 1.3, (t, st.zoom))
            self.assertTrue(0.0 <= st.flash <= 1.0)
            self.assertTrue(0.0 <= st.fissure <= 1.0)

    def test_shot_boundaries(self):
        sb = load_sb()
        self.assertEqual(choreo.shot_at(sb, 0.0), "S01")
        self.assertEqual(choreo.shot_at(sb, 13.99), "S02")
        self.assertEqual(choreo.shot_at(sb, 14.0), "S03")
        self.assertEqual(choreo.shot_at(sb, 64.0), "S07")

    def test_hit_stop_freezes_choreography(self):
        sb = load_sb()
        impacts = choreo._all_impacts(sb, 30)
        # S03 slam at 22.0s, 4 frames of hit-stop = 0.133s. The 2-frame
        # hit-stop at 17.0s already shifted the clock by 2/30.
        self.assertIn((22.0, 4 / 30), impacts)
        self.assertAlmostEqual(choreo.choreo_time(22.0, impacts),
                               22.0 - 2 / 30)
        self.assertAlmostEqual(choreo.choreo_time(22.05, impacts),
                               22.0 - 2 / 30)
        self.assertAlmostEqual(choreo.choreo_time(22.2, impacts),
                               22.2 - 6 / 30)
        # Poses identical inside the window.
        p1 = choreo.frame_state(sb, 22.02).yellow_pose
        p2 = choreo.frame_state(sb, 22.10).yellow_pose
        self.assertEqual(p1, p2)

    def test_fissure_and_pillar_progression(self):
        sb = load_sb()
        self.assertEqual(choreo.frame_state(sb, 10.0).fissure, 0.0)
        self.assertGreater(choreo.frame_state(sb, 23.0).fissure, 0.0)
        self.assertEqual(choreo.frame_state(sb, 30.0).fissure, 1.0)
        self.assertEqual(choreo.frame_state(sb, 30.0).pillar, 0)
        self.assertEqual(choreo.frame_state(sb, 34.0).pillar, 1)
        st = choreo.frame_state(sb, 40.0)
        self.assertTrue(2.0 < st.pillar < 3.0, st.pillar)
        self.assertEqual(choreo.frame_state(sb, 50.0).pillar, 3)

    def test_title_and_fade_at_end(self):
        sb = load_sb()
        self.assertEqual(choreo.frame_state(sb, 60.0).title, 0.0)
        self.assertGreater(choreo.frame_state(sb, 74.0).title, 0.0)
        self.assertEqual(choreo.frame_state(sb, 74.9).title, 1.0)
        self.assertGreater(choreo.frame_state(sb, 74.9).fade, 0.0)

    def test_shockwave_only_in_s07(self):
        sb = load_sb()
        self.assertIsNone(choreo.frame_state(sb, 60.0).shockwave)
        sw = choreo.frame_state(sb, 65.5).shockwave
        self.assertIsNotNone(sw)
        self.assertTrue(0.0 <= sw <= 1.0)

    def test_smear_ghosts_stay_on_the_ground(self):
        # Regression: ghosts once used the raw y-offset (0) instead of the
        # world hip height, drawing stray figures at the top of the frame.
        sb = load_sb()
        st = choreo.frame_state(sb, 65.5)
        self.assertGreater(len(st.ghosts), 0)
        for (_pose, _x, y, _rot, _a, _c, _ac) in st.ghosts:
            self.assertAlmostEqual(y, choreo.GROUND_Y, delta=200.0)


class AudioTest(unittest.TestCase):
    def test_audio_plan_loads_and_validates(self):
        plan = audio_mod.load_audio_plan(
            os.path.join(PROJECT, "audio_plan.json"))
        self.assertEqual(audio_mod.validate_audio_plan(plan), [])
        self.assertEqual(plan["status"], "TRACKS_LOCKED")
        self.assertEqual(len(plan["tracks"]), 2)
        self.assertEqual(len(plan["sfx"]), 5)
        for slot in plan["tracks"] + plan["sfx"]:
            self.assertNotEqual(slot.get("url"), "TBD", slot["slot"])
            self.assertNotEqual(slot.get("license_type"), "TBD", slot["slot"])
            self.assertNotEqual(slot.get("license_proof"), "TBD", slot["slot"])

    def test_missing_tracks_gate(self):
        plan = audio_mod.load_audio_plan(
            os.path.join(PROJECT, "audio_plan.json"))
        with tempfile.TemporaryDirectory() as d:
            missing = audio_mod.missing_real_tracks(plan, d)
            self.assertEqual(len(missing), 7)  # 2 bgm + 5 sfx, all TBD
        # Real-mix builder must refuse when the gate is open.
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                audio_mod.real_mix_inputs(plan, d, load_sb())

    def test_real_mix_filter_shape(self):
        plan = audio_mod.load_audio_plan(
            os.path.join(PROJECT, "audio_plan.json"))
        with tempfile.TemporaryDirectory() as d:
            for slot in plan["tracks"] + plan["sfx"]:
                open(os.path.join(d, slot["slot"] + ".wav"), "wb").close()
            files, filt, n = audio_mod.real_mix_inputs(plan, d, load_sb())
        self.assertEqual(n, 7)
        self.assertEqual(len(files), 7)
        self.assertIn("amix=inputs=7", filt)
        self.assertIn("loudnorm=I=-14:TP=-1.5:LRA=11", filt)
        self.assertIn("adelay=35000", filt)  # climax bgm starts at S05 (35s)
        self.assertNotIn("[0:a]", filt)      # input 0 is rawvideo pipe
        self.assertIn("[1:a]", filt)
        self.assertIn("[7:a]", filt)
        self.assertIn("aloop=loop=-1", filt)
        self.assertIn("afade=t=out:st=33.500:d=1.500", filt)

    def test_real_mix_short_track_uses_acrossfade(self):
        plan = audio_mod.load_audio_plan(
            os.path.join(PROJECT, "audio_plan.json"))
        sb = load_sb()
        tone_short = audio_mod.build_synth_mix(sb, 15.0, start_sec=0.0)
        with tempfile.TemporaryDirectory() as d:
            for slot in plan["tracks"] + plan["sfx"]:
                audio_mod.write_wav(
                    os.path.join(d, slot["slot"] + ".wav"), tone_short)
            _files, filt, n = audio_mod.real_mix_inputs(plan, d, sb)
        self.assertEqual(n, 7)
        # Climax slot is 40s (35..75s) with 15s input + 0.1s crossfade -> 3 copies
        self.assertEqual(len(_files), 9)  # 7 slots + 2 extra climax copies
        self.assertIn("acrossfade=d=0.100", filt)
        self.assertIn("atrim=0:40.000", filt)
        self.assertIn("afade=t=out:st=38.500:d=1.500", filt)

    def test_synth_mix_shape(self):
        sb = load_sb()
        mix = audio_mod.build_synth_mix(sb, 5.0)
        self.assertEqual(mix.shape, (5 * 48000, 2))
        self.assertTrue(abs(mix).max() > 0.01)   # not silent
        self.assertTrue(abs(mix).max() <= 1.0)   # not clipping
        # Offset segment: same length, aligned to its start.
        mix2 = audio_mod.build_synth_mix(sb, 5.0, start_sec=14.0)
        self.assertEqual(mix2.shape, (5 * 48000, 2))

    def test_synth_wav_writes(self):
        sb = load_sb()
        mix = audio_mod.build_synth_mix(sb, 2.0)
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "mix.wav")
            audio_mod.write_wav(p, mix)
            self.assertGreater(os.path.getsize(p), 10000)


@unittest.skipUnless(HAS_CAIRO, "pycairo not installed")
class SceneTest(unittest.TestCase):
    def test_single_frame_renders_and_is_deterministic(self):
        sb = load_sb()
        png1 = render_mod.render_frames_to_png(sb, 22.0, 480, 270)
        png2 = render_mod.render_frames_to_png(sb, 22.0, 480, 270)
        self.assertEqual(png1, png2)
        self.assertGreater(len(png1), 5000)

    def test_frame_has_content_not_blank(self):
        # Pixel variance across the frame must be high (sky + ground + figures).
        from PIL import Image
        import io as _io
        sb = load_sb()
        png = render_mod.render_frames_to_png(sb, 40.0, 480, 270)
        img = Image.open(_io.BytesIO(png)).convert("L")
        px = list(img.getdata())
        mean = sum(px) / len(px)
        var = sum((v - mean) ** 2 for v in px) / len(px)
        self.assertGreater(var, 500.0)


@unittest.skipUnless(HAS_CAIRO, "pycairo not installed")
class OverlayTest(unittest.TestCase):
    def test_s07_manifest_committed_matches_generator(self):
        manifest_path = os.path.join(PROJECT, "overlays", "S07", "manifest.json")
        self.assertTrue(os.path.isfile(manifest_path))
        with open(manifest_path, "r", encoding="utf-8") as fh:
            on_disk = json.load(fh)
        expected = handdrawn_fx.build_s07_manifest()
        self.assertEqual(on_disk, expected)
        self.assertEqual(on_disk["start_frame"], 1920)
        self.assertEqual(on_disk["end_frame"], 2085)
        self.assertEqual(len(on_disk["frames"]), 18)

    def test_generate_s07_overlays_deterministic(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            m1 = handdrawn_fx.generate_s07_overlays(d1, width=320, height=180, seed=2026)
            m2 = handdrawn_fx.generate_s07_overlays(d2, width=320, height=180, seed=2026)
            self.assertEqual(m1, m2)
            for meta in m1["frames"].values():
                p1 = os.path.join(d1, meta["file"])
                p2 = os.path.join(d2, meta["file"])
                self.assertTrue(os.path.isfile(p1))
                with open(p1, "rb") as f1, open(p2, "rb") as f2:
                    self.assertEqual(f1.read(), f2.read())

    def test_overlay_loader_absolute_and_relative_indexing(self):
        with tempfile.TemporaryDirectory() as root:
            s07_dir = os.path.join(root, "S07")
            handdrawn_fx.generate_s07_overlays(s07_dir, width=160, height=90, seed=7)
            loader = scene_mod.OverlayLoader(root)
            self.assertEqual(len(loader), 18)
            entry_smear = loader.get(1946)
            entry_impact = loader.get(1950)
            self.assertIsNotNone(entry_smear)
            self.assertFalse(entry_smear[1])
            self.assertIsNotNone(entry_impact)
            self.assertTrue(entry_impact[1])
            self.assertIsNone(loader.get(1930))

        # Relative indexing with start_frame + auto-discovery of PNG not listed in frames.
        with tempfile.TemporaryDirectory() as shot_dir:
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 64, 36)
            surf.write_to_png(os.path.join(shot_dir, "frame_00005.png"))
            with open(os.path.join(shot_dir, "manifest.json"), "w", encoding="utf-8") as fh:
                json.dump({
                    "shot_id": "S07",
                    "start_frame": 1920,
                    "frame_indexing": "relative",
                    "replace_flash_frames": [5],
                }, fh)
            loader = scene_mod.OverlayLoader(shot_dir)
            entry = loader.get(1925)
            self.assertIsNotNone(entry)
            self.assertTrue(entry[1])

    def test_overlay_composite_changes_pixels_and_replace_flash(self):
        from PIL import Image
        import io as _io

        sb = load_sb()
        # Frame 1950 (t=65.0s) is S07 impact where state.flash == 1.0.
        base_png = render_mod.render_frames_to_png(sb, 65.0, 320, 180)
        with tempfile.TemporaryDirectory() as d_rep, tempfile.TemporaryDirectory() as d_keep:
            for d, rep in ((d_rep, True), (d_keep, False)):
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, 320, 180)
                ctx = cairo.Context(surf)
                ctx.set_source_rgba(0.02, 0.02, 0.02, 1.0)
                ctx.rectangle(0, 0, 320, 180)
                ctx.fill()
                surf.write_to_png(os.path.join(d, "frame_01950.png"))
                with open(os.path.join(d, "manifest.json"), "w", encoding="utf-8") as fh:
                    json.dump({
                        "shot_id": "S07",
                        "frames": {"1950": {"file": "frame_01950.png", "replace_flash": rep}},
                    }, fh)

            png_rep = render_mod.render_frames_to_png(sb, 65.0, 320, 180, overlays_dir=d_rep)
            png_keep = render_mod.render_frames_to_png(sb, 65.0, 320, 180, overlays_dir=d_keep)

            self.assertNotEqual(png_rep, base_png)
            self.assertNotEqual(png_rep, png_keep)
            mean_rep = sum(Image.open(_io.BytesIO(png_rep)).convert("L").getdata()) / (320 * 180)
            mean_keep = sum(Image.open(_io.BytesIO(png_keep)).convert("L").getdata()) / (320 * 180)
            # replace_flash=True stays dark (~5); replace_flash=False is washed bright by 0.72 white flash (~185).
            self.assertLess(mean_rep, 20.0)
            self.assertGreater(mean_keep, 140.0)

    def test_overlay_fallback_identical_when_no_frame_match(self):
        sb = load_sb()
        base_png = render_mod.render_frames_to_png(sb, 64.5, 320, 180)
        with tempfile.TemporaryDirectory() as d_s07, tempfile.TemporaryDirectory() as d_empty:
            handdrawn_fx.generate_s07_overlays(d_s07, width=320, height=180)
            png_s07 = render_mod.render_frames_to_png(sb, 64.5, 320, 180, overlays_dir=d_s07)
            png_empty = render_mod.render_frames_to_png(sb, 64.5, 320, 180, overlays_dir=d_empty)
            self.assertEqual(png_s07, base_png)
            self.assertEqual(png_empty, base_png)


@unittest.skipUnless(HAS_CAIRO, "pycairo not installed")
@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),
                     "ffmpeg/ffprobe not installed")
class SmokeRenderTest(unittest.TestCase):
    def test_smoke_render_2s(self):
        sb = load_sb()
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "smoke.mp4")
            mix = audio_mod.build_synth_mix(sb, 2.0, start_sec=14.0)
            wav = os.path.join(d, "mix.wav")
            audio_mod.write_wav(wav, mix)
            result = render_mod.render_video(
                sb, out, start=14.0, end=16.0, width=640, height=360,
                fps=30, audio_wav=wav, preset="veryfast")
            self.assertEqual(result["frames"], 60)
            self.assertTrue(os.path.exists(out))
            passed, checks = render_mod.check_pilot(
                out, expect_width=640, expect_height=360, expect_fps=30,
                expect_duration=2.0, expect_audio=True, dur_tol=0.3)
            for (name, ok, detail) in checks:
                self.assertTrue(ok, f"{name}: {detail}")
            self.assertTrue(passed)

    def test_smoke_render_real_audio_dir(self):
        sb = load_sb()
        plan = audio_mod.load_audio_plan(
            os.path.join(PROJECT, "audio_plan.json"))
        tone = audio_mod.build_synth_mix(sb, 1.0, start_sec=0.0)
        with tempfile.TemporaryDirectory() as d:
            for slot in plan["tracks"] + plan["sfx"]:
                audio_mod.write_wav(
                    os.path.join(d, slot["slot"] + ".wav"), tone)
            out = os.path.join(d, "real_mix.mp4")
            result = render_mod.render_video(
                sb, out, start=0.0, end=1.0, width=320, height=180,
                fps=30, audio_dir=d, audio_plan=plan, preset="veryfast")
            self.assertEqual(result["frames"], 30)
            passed, checks = render_mod.check_pilot(
                out, expect_width=320, expect_height=180, expect_fps=30,
                expect_duration=1.0, expect_audio=True, dur_tol=0.3)
            for (name, ok, detail) in checks:
                self.assertTrue(ok, f"{name}: {detail}")
            self.assertTrue(passed)

    def test_smoke_render_s07_with_overlays(self):
        sb = load_sb()
        with tempfile.TemporaryDirectory() as d:
            ov_dir = os.path.join(d, "overlays", "S07")
            handdrawn_fx.generate_s07_overlays(ov_dir, width=480, height=270, seed=2026)
            out = os.path.join(d, "s07_smoke.mp4")
            mix = audio_mod.build_synth_mix(sb, 1.0, start_sec=64.8)
            wav = os.path.join(d, "mix.wav")
            audio_mod.write_wav(wav, mix)
            result = render_mod.render_video(
                sb, out, start=64.8, end=65.8, width=480, height=270,
                fps=30, audio_wav=wav, preset="veryfast",
                overlays_dir=os.path.join(d, "overlays"))
            self.assertEqual(result["frames"], 30)
            self.assertTrue(os.path.exists(out))
            passed, checks = render_mod.check_pilot(
                out, expect_width=480, expect_height=270, expect_fps=30,
                expect_duration=1.0, expect_audio=True, dur_tol=0.3)
            for (name, ok, detail) in checks:
                self.assertTrue(ok, f"{name}: {detail}")
            self.assertTrue(passed)


if __name__ == "__main__":
    unittest.main()
