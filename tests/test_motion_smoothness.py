"""Tests for motion_check false-positive on smooth sinusoidal bounce (#12567).

The two R2 renders of Que Van Phong (Cuoc hop / Deadline) failed only
motion_check: a sin bounce with period ~0.838s drives frame MAD toward zero
at each turning point, so the next frame reads as a >=3x jump. Measured
window (Cuoc hop, 22.03s): median_mad=12.207, max_mad=17.098, p90/p50
1.36-1.90, exact_dup 0-1, jumps 5.0-5.1%. The synthetic series below
reproduces those numbers almost exactly, and must PASS, while real
stair-stepping (held/duplicated frames then a jump to a peak) must still
FAIL and steady motion must PASS.
"""

from __future__ import annotations

import math
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from movie_life.render import _analyze_motion_window  # noqa: E402


def _sin_bounce_mads() -> list[float]:
    # |cos| MAD of a sin bounce: period 0.838s at 30fps, amplitude 17.1,
    # 4s window. Reproduces the brief: median ~12.22, max ~17.10,
    # raw >=3x jumps 6/118 = 5.1% (old logic flagged this as jitter).
    return [
        round(17.1 * abs(math.cos(2 * math.pi * (i / 30) / 0.838 + 0.13)), 4)
        for i in range(119)
    ]


class MotionSmoothnessWindowTest(unittest.TestCase):
    def test_sin_bounce_passes(self) -> None:
        win = _analyze_motion_window(_sin_bounce_mads(), 22.03)
        # Fixture really matches the measured false-positive window.
        self.assertAlmostEqual(win["median_mad"], 12.207, delta=0.1)
        self.assertAlmostEqual(win["max_mad"], 17.098, delta=0.1)
        self.assertGreaterEqual(win["jump_3x_count"], 5)
        self.assertGreaterEqual(win["jump_3x_ratio"], 0.05)
        self.assertLessEqual(win["exact_dup_frames"], 1)
        # ...but every jump is a smooth turning point, so no jitter.
        self.assertTrue(win["smooth_oscillation"])
        self.assertEqual(win["jump_3x_exempt_count"], win["jump_3x_count"])
        self.assertEqual(win["jump_3x_effective_count"], 0)
        self.assertFalse(win["jitter_detected"], win)
        self.assertEqual(win["reasons"], [])

    def test_stair_stepping_still_fails(self) -> None:
        # Held/duplicated frames, then one jump to a peak: classic zoompan
        # stair-stepping. Jump lands on the peak and drops back, so the
        # turning-point exemption must not apply.
        for mads in (
            [0.0, 0.0, 0.0, 8.0] * 30,
            [0.1, 0.1, 0.1, 3.0] * 30,
            [0.3] * 5 + [2.8],
        ):
            series = mads * 20 if len(mads) < 30 else mads
            win = _analyze_motion_window(series, 0.0)
            self.assertTrue(win["jitter_detected"], win)
            self.assertEqual(win["jump_3x_exempt_count"], 0, win)
            self.assertGreaterEqual(win["jump_3x_effective_count"], 5, win)

    def test_uniform_motion_passes(self) -> None:
        mads = [round(3.0 + 0.2 * math.sin(i), 4) for i in range(119)]
        win = _analyze_motion_window(mads, 0.0)
        self.assertFalse(win["jitter_detected"], win)
        self.assertEqual(win["jump_3x_count"], 0)

    def test_alternating_judder_still_fails(self) -> None:
        # Low/high alternation (halved frame rate) has tight window stats
        # like a bounce, but jumps land on peaks: must not be exempted.
        win = _analyze_motion_window([0.1, 5.0] * 60, 0.0)
        self.assertTrue(win["jitter_detected"], win)
        self.assertEqual(win["jump_3x_exempt_count"], 0, win)

    def test_dip_plateau_still_fails(self) -> None:
        # Periodic sudden dip then a flat plateau is judder, not a bounce:
        # the jump frame does not keep rising, so no exemption.
        win = _analyze_motion_window([0.8, 2.6, 2.6, 2.6] * 30, 0.0)
        self.assertTrue(win["jitter_detected"], win)
        self.assertEqual(win["jump_3x_exempt_count"], 0, win)


if __name__ == "__main__":
    unittest.main()
