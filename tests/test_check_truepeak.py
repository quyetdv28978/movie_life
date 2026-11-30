"""Tests for hub task #627: vendored ffmpeg-skill check.py + true-peak fix.

Covers: (a) loudnorm params after the fix force TP <= -1.0 dBTP,
(b) end-to-end render of a loud clip stays within -1.0 dBTP, measured both
by render._measure_loudness and by the vendored check.py (youtube),
(c) the check_delivery wrapper returns a structured PASS/FAIL report in
fast mode, and the TP-guard retry loop lowers the ceiling on overshoot.
"""

from __future__ import annotations

import math
import random
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life import render as render_mod
from movie_life.render import (
    INITIAL_TP_CEILING_DBTP,
    MAX_TP_ROUNDS,
    TARGET_INTEGRATED_LUFS,
    TARGET_TRUE_PEAK_DBTP,
    _loudnorm_args,
    _loudnorm_filter,
    _measure_loudness,
    _run_with_tp_guard,
    render_b2_episode,
)
from movie_life.tools.ffmpeg_skill import check_delivery


def _make_loud_wav(path: Path, seconds: float = 6.0, sr: int = 48000) -> Path:
    """Hot, transient-heavy clip: tone + noise + full-scale-ish clicks.

    High crest factor like loud TTS onsets — the material class where the
    AAC encoder overshoots loudnorm's ceiling (trial #625: -0.7 dBTP out
    of a TP=-1.5 render).
    """
    random.seed(7)
    n = int(seconds * sr)
    samples = []
    last_noise = 0.0
    for i in range(n):
        t = i / sr
        w = random.uniform(-1, 1)
        last_noise = 0.98 * last_noise + 0.02 * w
        noise = last_noise * 3.0
        tone = 0.35 * math.sin(2 * math.pi * 440 * t)
        click = 0.9 if i % int(0.4 * sr) < 24 else 0.0
        s = max(-0.98, min(0.98, tone + noise * 0.5 + click))
        samples.append(int(s * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return path


def _make_bg_mp4(path: Path, seconds: float = 6.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", f"color=c=navy:s=320x180:r=15:d={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True,
        capture_output=True,
    )
    return path


class TestTruePeakFix(unittest.TestCase):
    def test_loudnorm_params_force_tp_ceiling(self) -> None:
        """(a) After the fix the loudnorm filter targets -14 LUFS with a
        -2.0 dBTP ceiling (headroom for the AAC overshoot seen in #625)."""
        self.assertEqual(TARGET_INTEGRATED_LUFS, -14.0)
        self.assertEqual(TARGET_TRUE_PEAK_DBTP, -1.0)
        self.assertEqual(INITIAL_TP_CEILING_DBTP, -2.0)
        with tempfile.TemporaryDirectory() as td:
            wav = _make_loud_wav(Path(td) / "loud.wav")
            args = _loudnorm_args(wav)
            self.assertEqual(len(args), 2)
            self.assertEqual(args[0], "-af")
            af = args[1]
            self.assertIn("loudnorm=I=-14:TP=-2:LRA=11", af)
            self.assertIn("linear=true", af)
            self.assertIn("measured_I=", af)
            self.assertIn("aresample=44100", af)
            # Fallback (unmeasurable input) still carries the ceiling.
            self.assertIn(
                "TP=-2",
                _loudnorm_filter(None, INITIAL_TP_CEILING_DBTP),
            )

    def test_render_loud_clip_true_peak_within_target(self) -> None:
        """(b) End-to-end B2 render of a loud clip: TP <= -1.0 dBTP and
        -14 LUFS (+/-2), measured independently by _measure_loudness and
        by vendored check.py --platform youtube."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            vid = _make_bg_mp4(td_path / "bg.mp4")
            wav = _make_loud_wav(td_path / "loud.wav")
            out = td_path / "ep.mp4"
            res = render_b2_episode(vid, wav, out)
            self.assertGreater(res["bytes"], 1000)
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertLessEqual(res["tp_rounds"], MAX_TP_ROUNDS)
            # Independent measurement (ffmpeg loudnorm pass, same as check.py).
            m = _measure_loudness(out)
            self.assertIn("tp", m)
            self.assertLessEqual(m["tp"], -1.0)
            self.assertAlmostEqual(m["lufs"], -14.0, delta=2.0)
            self.assertLessEqual(res["true_peak_dbtp"], -1.0)
            self.assertAlmostEqual(res["loudness_lufs"], -14.0, delta=2.0)
            # Vendored check.py, youtube platform, fast mode.
            report = check_delivery(out, platform="youtube")
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["failed"], [])
            rows = {c["check"]: c for c in report["checks"]}
            self.assertEqual(rows["true peak"]["status"], "PASS")
            self.assertEqual(rows["loudness"]["status"], "PASS")
            self.assertIn("dBTP", report["true_peak"])
            self.assertIn("LUFS", report["loudness"])

    def test_wrapper_fast_mode_structured_fail(self) -> None:
        """(c) Wrapper fast mode returns a structured FAIL report (not an
        exception) when a row fails — here a reels check on a 16:9 file,
        whose aspect row must FAIL."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            vid = _make_bg_mp4(td_path / "bg.mp4")
            wav = _make_loud_wav(td_path / "loud.wav")
            out = td_path / "ep.mp4"
            render_b2_episode(vid, wav, out)
            report = check_delivery(out, platform="reels")
            self.assertEqual(report["status"], "fail")
            self.assertTrue(report["failed"])
            self.assertTrue(all("check" in c and "status" in c for c in report["failed"]))
            self.assertEqual(report["platform"], "reels")
            self.assertFalse(report["content"])

    def test_tp_guard_retries_with_lowered_ceiling(self) -> None:
        """Guard loop: overshoot lowers the ceiling by excess + 0.2 dB
        and re-renders until the measured TP is within target."""
        ceilings: list[float] = []

        def build_cmd(ceiling: float) -> list[str]:
            ceilings.append(ceiling)
            return ["true"]

        out = Path("/tmp/tp_guard_probe.mp4")
        with mock.patch.object(
            render_mod, "_measure_loudness", side_effect=[{"tp": -0.5}, {"tp": -0.8}, {"tp": -1.2}]
        ):
            res = _run_with_tp_guard(build_cmd, out, loudnorm_applied=True)
        self.assertEqual(ceilings, [-2.0, -2.7, -3.1])
        self.assertEqual(res["tp_rounds"], 2)
        self.assertEqual(res["true_peak_status"], "pass")
        self.assertEqual(res["true_peak_dbtp"], -1.2)

    def test_tp_guard_gives_up_after_max_rounds(self) -> None:
        """Guard loop: persistent overshoot stops after MAX_TP_ROUNDS
        and reports fail (the check.py gate then FAILs the delivery)."""
        ceilings: list[float] = []

        def build_cmd(ceiling: float) -> list[str]:
            ceilings.append(ceiling)
            return ["true"]

        out = Path("/tmp/tp_guard_probe.mp4")
        with mock.patch.object(render_mod, "_measure_loudness", return_value={"tp": -0.5}):
            res = _run_with_tp_guard(build_cmd, out, loudnorm_applied=True)
        self.assertEqual(len(ceilings), MAX_TP_ROUNDS + 1)
        self.assertEqual(res["tp_rounds"], MAX_TP_ROUNDS)
        self.assertEqual(res["true_peak_status"], "fail")

    def test_tp_guard_skips_measurement_when_silent(self) -> None:
        """Silent input (no loudnorm): single render, no measurement."""
        calls: list[float] = []

        def build_cmd(ceiling: float) -> list[str]:
            calls.append(ceiling)
            return ["true"]

        with mock.patch.object(render_mod, "_measure_loudness") as meas:
            res = _run_with_tp_guard(build_cmd, Path("/tmp/x.mp4"), loudnorm_applied=False)
        meas.assert_not_called()
        self.assertEqual(calls, [INITIAL_TP_CEILING_DBTP])
        self.assertEqual(res["true_peak_status"], "pass")
        self.assertIsNone(res["true_peak_dbtp"])

    def test_render_b2_with_bgm_ducking_passes_check_py(self) -> None:
        """BGM amix + ducking (-26 dB) keeps voiceover -14 LUFS and TP <= -1.0 dBTP."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            vid = _make_bg_mp4(td_path / "bg.mp4")
            vo = _make_loud_wav(td_path / "vo.wav")
            bgm = _make_loud_wav(td_path / "bgm.wav", seconds=2.5)
            out = td_path / "ep_bgm.mp4"
            res = render_b2_episode(vid, vo, out, bgm_path=bgm, bgm_duck_db=-26.0)
            self.assertTrue(res["bgm_mixed"])
            self.assertEqual(res["bgm_duck_db"], -26.0)
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertLessEqual(res["true_peak_dbtp"], -1.0)
            report = check_delivery(out, platform="youtube")
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["failed"], [])


if __name__ == "__main__":
    unittest.main()
