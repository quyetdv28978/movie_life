"""Tests for motion_check false-positive on smooth sinusoidal bounce (#12567).

The two R2 renders of Que Van Phong (Cuoc hop / Deadline) failed only
motion_check: a sin bounce with period ~0.838s drives frame MAD toward zero
at each turning point, so the next frame reads as a >=3x jump. Measured
window (Cuoc hop, 22.03s): median_mad=12.207, max_mad=17.098, p90/p50
1.36-1.90, exact_dup 0-1, jumps 5.0-5.1%. The synthetic series below
reproduces those numbers almost exactly, and must PASS, while real
stair-stepping (held/duplicated frames then a jump to a peak) must still
FAIL and steady motion must PASS.

Follow-up (#12627, evidence #12622): windows that contain one beat-cut
hard cut still failed, because the single cut frame (MAD 71.7-77.9 while
p98 stayed at most 1.93x the median) broke the max condition for
smooth_oscillation and left every turning point unexempted. The fixtures
below reproduce the three measured FAIL windows plus deadline 23.57s
(median/p90/p98/max and the turning-point/seek/cut jump split) and must
PASS with the cut and seek jumps still counted as effective, while
repeated, clustered, modest or numerous spikes and A-B-A-B flicker must
still FAIL.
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


# One bounce cycle as a height profile: peak, descending slope, dip at
# index 11, the >=3x turning-point jump right after it, then a rising
# slope back toward the next peak. Exactly one turning point per cycle.
_BOUNCE_PROFILE = [
    1.0, 0.99, 0.98, 0.85, 0.75, 0.65, 0.55, 0.45, 0.35, 0.25, 0.15,
    0.05, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90, 0.95,
]
_DIP_INDEX = 11


def _filler_profile(count: int) -> list[float]:
    # Gentle down/up slope with no dip, used to pad a window to its
    # measured length without adding turning points or jumps.
    if count <= 0:
        return []
    half = (count + 1) // 2
    down = [
        0.94 - 0.22 * (i / max(1, half - 1)) if half > 1 else 0.94
        for i in range(half)
    ]
    up = [0.72 + 0.22 * ((i + 1) / max(1, count - half)) for i in range(count - half)]
    return down + up


def _beat_cut_window(
    *,
    n: int,
    median: float,
    p90: float,
    p98: float,
    cut: float,
    cycles: int,
    seek_boundary: bool,
) -> list[float]:
    """Synthetic window matching a measured median/p90/p98/max (#12622).

    A quantile ladder anchored at the measured median/p90/p98 is
    rank-assigned onto the bounce profile, so the window statistics match
    the measurement while each cycle keeps one V-shaped turning point.
    One peak frame is replaced by the hard-cut MAD. With
    ``seek_boundary`` the series starts at a dip turned into the measured
    seek artifact (mads[0]=0.0 exact-dup, mads[1]=median jump at index 1),
    which consumes that cycle's turning point.
    """
    profile = _BOUNCE_PROFILE * cycles
    profile += _filler_profile(n - len(profile))
    assert len(profile) == n
    if seek_boundary:
        profile = profile[_DIP_INDEX:] + profile[:_DIP_INDEX]

    anchors = [
        (0, 0.15),
        (int(0.12 * (n - 1)), max(3.6, 0.34 * median)),
        (n // 2, median),
        (int(0.90 * (n - 1)), p90),
        (int(0.98 * (n - 1)), p98),
        (n - 1, p98 * 1.01),
    ]
    ladder: list[float] = []
    for i in range(n):
        for (x0, y0), (x1, y1) in zip(anchors, anchors[1:]):
            if x0 <= i <= x1:
                ladder.append(y0 + (y1 - y0) * (i - x0) / max(1, x1 - x0))
                break

    mads = [0.0] * n
    for rank, idx in enumerate(sorted(range(n), key=lambda i: profile[i])):
        mads[idx] = round(ladder[rank], 4)

    peaks = sorted(i for i, height in enumerate(profile) if height == 1.0)
    mads[peaks[len(peaks) // 2]] = cut
    if seek_boundary:
        mads[0] = 0.0
        mads[1] = median
    return mads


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

    def test_beat_cut_windows_pass(self) -> None:
        # The three measured FAIL windows from #12622. Each holds exactly
        # one beat-cut frame; the cut (and the seek-boundary jump where
        # present) must stay effective, only the V-shaped turning points
        # are exempt, and the effective ratio drops below the 5% gate.
        cases = [
            # (label, fixture kwargs, raw, exempt, effective)
            (
                "cuoc_hop t=1.0s",
                dict(n=119, median=10.105, p90=10.105 * 1.90, p98=19.456,
                     cut=72.835, cycles=5, seek_boundary=False),
                6, 5, 1,
            ),
            (
                "cuoc_hop t=11.27s",
                dict(n=120, median=11.341, p90=11.341 * 1.45, p98=16.765,
                     cut=76.775, cycles=5, seek_boundary=True),
                6, 4, 2,
            ),
            (
                "deadline t=12.04s",
                dict(n=120, median=8.715, p90=8.715 * 1.41, p98=12.941,
                     cut=71.665, cycles=5, seek_boundary=True),
                6, 4, 2,
            ),
        ]
        for label, kwargs, raw, exempt, effective in cases:
            with self.subTest(label=label):
                win = _analyze_motion_window(_beat_cut_window(**kwargs), 0.0)
                # Fixture really matches the measured window statistics.
                self.assertAlmostEqual(win["median_mad"], kwargs["median"], delta=0.01)
                self.assertAlmostEqual(win["p98_mad"], kwargs["p98"], delta=0.01)
                self.assertAlmostEqual(win["max_mad"], kwargs["cut"], delta=0.01)
                self.assertEqual(win["jump_3x_count"], raw, win)
                self.assertGreaterEqual(win["jump_3x_ratio"], 0.05, win)
                # Exactly one frame excluded from the smooth max, and the
                # remaining max is back under the pre-existing bound.
                self.assertEqual(win["hard_cut_excluded_count"], 1, win)
                self.assertLess(
                    win["max_mad_excluding_hard_cut"], 2.5 * win["median_mad"], win
                )
                self.assertTrue(win["smooth_oscillation"], win)
                self.assertEqual(win["jump_3x_exempt_count"], exempt, win)
                self.assertEqual(win["jump_3x_effective_count"], effective, win)
                self.assertLess(win["jump_3x_effective_ratio"], 0.05, win)
                self.assertFalse(win["jitter_detected"], win)
                self.assertEqual(win["reasons"], [])

    def test_beat_cut_deadline_23_57_smooth_oscillation(self) -> None:
        # deadline t=23.57s already passed at 3.36% raw jumps, but
        # smooth_oscillation was still disabled by its one beat cut.
        # Only the 3.36% ratio and the single cut are measured for this
        # window, so this analogue reuses the deadline t=12.04s
        # statistics with two turning points smoothed away to reach
        # exactly 4/119 = 3.36% raw jumps (3 turning points + 1 cut).
        mads = _beat_cut_window(
            n=120, median=8.715, p90=8.715 * 1.41, p98=12.941,
            cut=71.665, cycles=5, seek_boundary=False,
        )
        turning = [
            i for i in range(1, len(mads))
            if mads[i] >= 2.0 and mads[i] >= 3.0 * max(mads[i - 1], 0.1)
            and mads[i] < 20.0  # not the cut frame
        ]
        self.assertEqual(len(turning), 5)
        for i in turning[:2]:
            mads[i - 1] = 4.0  # raise the dip: no longer a >=3x jump
        win = _analyze_motion_window(mads, 23.57)
        self.assertEqual(win["jump_3x_count"], 4, win)
        self.assertAlmostEqual(win["jump_3x_ratio"], 0.0336, delta=0.0001)
        self.assertEqual(win["hard_cut_excluded_count"], 1, win)
        self.assertTrue(win["smooth_oscillation"], win)
        self.assertEqual(win["jump_3x_exempt_count"], 3, win)
        self.assertEqual(win["jump_3x_effective_count"], 1, win)
        self.assertFalse(win["jitter_detected"], win)

    def test_beat_cut_exclusion_does_not_open_jitter_gate(self) -> None:
        # Negative controls: anything that is not exactly one isolated
        # hard cut must keep the gate closed and still FAIL.
        def cuoc_hop(**overrides: object) -> list[float]:
            kwargs = dict(
                n=119, median=10.105, p90=10.105 * 1.90, p98=19.456,
                cut=72.835, cycles=5, seek_boundary=False,
            )
            kwargs.update(overrides)
            return _beat_cut_window(**kwargs)  # type: ignore[arg-type]

        repeated = cuoc_hop()
        repeated[0] = 70.0  # a second extreme frame elsewhere
        clustered = cuoc_hop()
        clustered[clustered.index(max(clustered)) + 1] = 60.0  # cut neighbour
        many_extreme = cuoc_hop()
        for i in [i for i, v in enumerate(many_extreme) if v > 18.0][:4]:
            many_extreme[i] = 40.0  # p98 itself becomes extreme
        modest = cuoc_hop(cut=30.0)  # 2.5-4x median spike, not a scene cut
        modest[107] = 0.15  # one more genuine dip-jump to reach the gate
        flicker = [0.1, 5.0] * 60  # A-B-A-B with one real cut frame
        flicker[59] = 80.0

        cases = [
            ("repeated spike", repeated, 0),
            ("clustered spike", clustered, 0),
            ("many extreme frames / high p98", many_extreme, 0),
            ("modest 2.5-4x spike", modest, 0),
            # Cut excluded, but p90/median still breaks the old condition.
            ("high p90/median", cuoc_hop(p90=21.0, p98=22.0), 1),
            # Cut excluded and smooth, but flicker jumps are not V-shaped.
            ("A-B-A-B flicker with cut", flicker, 1),
        ]
        for label, mads, excluded in cases:
            with self.subTest(label=label):
                win = _analyze_motion_window(mads, 0.0)
                self.assertEqual(win["hard_cut_excluded_count"], excluded, win)
                self.assertEqual(win["jump_3x_exempt_count"], 0, win)
                self.assertEqual(
                    win["jump_3x_effective_count"], win["jump_3x_count"], win
                )
                self.assertGreaterEqual(win["jump_3x_effective_ratio"], 0.05, win)
                self.assertTrue(win["jitter_detected"], win)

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
