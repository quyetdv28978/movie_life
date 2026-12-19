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
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from movie_life.render import (  # noqa: E402
    _analyze_motion_window,
    normalize_beat_boundaries,
    self_review_render,
)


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


class KnownBeatBoundaryExemptionTest(unittest.TestCase):
    def _steady(self, n: int = 119, base: float = 5.0) -> list[float]:
        return [base] * n

    def test_hard_cut_at_boundary_exempts_exactly_one_jump(self) -> None:
        # (a) Boundary b=1.0s at 30fps: frame 29 spans [0.9667, 1.0000), mid=0.9833 (-0.5f)
        #     and frame 30 spans [1.0000, 1.0333), mid=1.0167 (+0.5f).
        for cut_idx in (29, 30):
            with self.subTest(cut_idx=cut_idx):
                mads = self._steady()
                mads[cut_idx] = 45.0
                win = _analyze_motion_window(mads, 0.0, fps=30.0, beat_boundaries=[1.0])
                self.assertEqual(win["jump_3x_count"], 1, win)
                self.assertEqual(win["jump_3x_exempt_count"], 1, win)
                self.assertEqual(win["boundary_jump_exempt_count"], 1, win)
                self.assertEqual(win["hard_cut_excluded_count"], 1, win)
                self.assertEqual(win["jump_3x_effective_count"], 0, win)
                self.assertEqual(win["jump_3x_details"][0]["exempt_reason"], "known_hard_cut")
                self.assertFalse(win["jitter_detected"], win)

        # Two >=3x jumps within ±1 frame of the SAME boundary: at most 1 exempted.
        two_near = self._steady()
        two_near[29] = 30.0  # ratio 6x vs 5.0
        two_near[30] = 120.0  # ratio 4x vs 30.0
        win2 = _analyze_motion_window(two_near, 0.0, fps=30.0, beat_boundaries=[1.0])
        self.assertEqual(win2["jump_3x_count"], 2, win2)
        self.assertEqual(win2["jump_3x_exempt_count"], 1, win2)
        self.assertEqual(win2["boundary_jump_exempt_count"], 1, win2)
        self.assertEqual(win2["hard_cut_excluded_count"], 1, win2)
        self.assertEqual(win2["jump_3x_effective_count"], 1, win2)
        reasons = sorted(str(d["exempt_reason"]) for d in win2["jump_3x_details"])
        self.assertEqual(reasons, ["None", "known_hard_cut"])

    def test_spike_shifted_beyond_one_frame_still_counts(self) -> None:
        # (b) Boundary b=1.0s (30/30): i=28 (-1.5f), i=31 (+1.5f), i=32 (+2.5f) are >1 frame away.
        for spike_idx in (28, 31, 32):
            with self.subTest(spike_idx=spike_idx):
                mads = self._steady()
                mads[spike_idx] = 50.0
                win = _analyze_motion_window(mads, 0.0, fps=30.0, beat_boundaries=[1.0])
                self.assertEqual(win["jump_3x_count"], 1, win)
                self.assertEqual(win["jump_3x_exempt_count"], 0, win)
                self.assertEqual(win["boundary_jump_exempt_count"], 0, win)
                self.assertEqual(win["hard_cut_excluded_count"], 0, win)
                self.assertEqual(win["jump_3x_effective_count"], 1, win)
                self.assertIsNotNone(win["jump_3x_details"][0]["distance_to_nearest_boundary_sec"])

        # Half-frame boundary b=30.5/30 (1.016667s): i=29 (-1.0f) and i=31 (+1.0f) qualify;
        # i=28 (-2.0f) and i=32 (+2.0f) do NOT.
        b_half = 30.5 / 30.0
        for spike_idx, expected_exempt in ((28, 0), (29, 1), (31, 1), (32, 0)):
            with self.subTest(b_half=b_half, spike_idx=spike_idx):
                mads = self._steady()
                mads[spike_idx] = 50.0
                win = _analyze_motion_window(mads, 0.0, fps=30.0, beat_boundaries=[b_half])
                self.assertEqual(win["boundary_jump_exempt_count"], expected_exempt, win)
                self.assertEqual(win["jump_3x_effective_count"], 1 - expected_exempt, win)

        # Empty beat_boundaries=[] must NOT infer a boundary from an isolated spike.
        mads_empty = self._steady()
        mads_empty[60] = 80.0
        win_empty = _analyze_motion_window(mads_empty, 0.0, fps=30.0, beat_boundaries=[])
        self.assertEqual(win_empty["hard_cut_excluded_count"], 0, win_empty)
        self.assertEqual(win_empty["jump_3x_exempt_count"], 0, win_empty)
        self.assertEqual(win_empty["jump_3x_effective_count"], 1, win_empty)

    def test_flicker_abab_outside_boundary_still_fails(self) -> None:
        # (c) A-B-A-B flicker with one declared boundary still fails with at most 1 jump exempted.
        win = _analyze_motion_window([0.1, 5.0] * 60, 0.0, fps=30.0, beat_boundaries=[1.0])
        self.assertTrue(win["jitter_detected"], win)
        self.assertLessEqual(win["jump_3x_exempt_count"], 1, win)
        self.assertGreaterEqual(win["jump_3x_effective_ratio"], 0.05, win)

    def test_declared_crossfade_exempts_duration_plus_one_frame_only(self) -> None:
        # Declared crossfade at b=1.0s with duration=0.2s (30fps):
        # allowed midpoint range is [1.0 - 0.5/30, 1.2 + 0.5/30] = [0.9833, 1.2167].
        # i=29 mid=0.9833 (IN), i=32 mid=1.0833 (IN), i=35 mid=1.1833 (IN), i=36 mid=1.2167 (IN);
        # i=28 mid=0.9500 (OUT), i=38 mid=1.2833 (OUT).
        mads = self._steady()
        for idx in (28, 30, 33, 35, 38):
            mads[idx] = 25.0
        boundary = [{"time_sec": 1.0, "transition": "crossfade", "transition_duration_sec": 0.2}]
        win = _analyze_motion_window(mads, 0.0, fps=30.0, beat_boundaries=boundary)
        by_idx = {d["frame_index"]: d for d in win["jump_3x_details"]}
        self.assertEqual(set(by_idx.keys()), {28, 30, 33, 35, 38})
        for idx in (30, 33, 35):
            self.assertTrue(by_idx[idx]["exempt"], by_idx[idx])
            self.assertEqual(by_idx[idx]["exempt_reason"], "known_crossfade")
        for idx in (28, 38):
            self.assertFalse(by_idx[idx]["exempt"], by_idx[idx])
            self.assertIsNone(by_idx[idx]["exempt_reason"])
        self.assertEqual(win["boundary_jump_exempt_count"], 3, win)
        self.assertEqual(win["jump_3x_effective_count"], 2, win)

    def test_normalize_beat_boundaries_from_template_plan(self) -> None:
        plan = {
            "segments": [
                {"id": "b1", "timelineStartSec": 0.0, "duration": 3.0},
                {"id": "b2", "timelineStartSec": 3.0, "duration": 2.5},
                {
                    "id": "b3",
                    "timelineStartSec": 5.5,
                    "duration": 2.0,
                    "transition": {"type": "dissolve", "duration_sec": 0.4},
                },
                {
                    "id": "b4",
                    "timelineStartSec": 7.5,
                    "duration": 2.0,
                    "transition": "cut",
                    "transitionDurationSec": 0.5,
                },
                {
                    "id": "b5",
                    "timelineStartSec": 9.5,
                    "duration": 2.0,
                    "transitionType": "crossfade",
                    "transitionDurationSec": 0.25,
                },
            ]
        }
        got = normalize_beat_boundaries(template_plan=plan)
        self.assertEqual(
            got,
            [
                {"time_sec": 3.0, "transition": "hard_cut", "transition_duration_sec": 0.0},
                {"time_sec": 5.5, "transition": "dissolve", "transition_duration_sec": 0.4},
                {"time_sec": 7.5, "transition": "hard_cut", "transition_duration_sec": 0.0},
                {"time_sec": 9.5, "transition": "crossfade", "transition_duration_sec": 0.25},
            ],
        )

    def test_video_track_duration_quantization_under_one_frame_warns_not_errors(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            dummy_mp4 = Path(td) / "dummy.mp4"
            dummy_mp4.write_bytes(b"0" * 2048)

            def _run(nb_frames: str, track_dur: str, exp_frames: int, exp_dur: float) -> dict[str, object]:
                probe = {
                    "duration_sec": exp_dur,
                    "bytes": 2048,
                    "fps": 30,
                    "video": {
                        "codec_name": "h264",
                        "codec_type": "video",
                        "width": 1080,
                        "height": 1920,
                        "fps": 30,
                        "duration": track_dur,
                        "nb_frames": nb_frames,
                    },
                    "audio": {
                        "codec_name": "aac",
                        "codec_type": "audio",
                        "sample_rate": "48000",
                        "channels": 1,
                        "duration": f"{exp_dur:.6f}",
                    },
                }
                with (
                    mock.patch("movie_life.render.probe_media_streams", return_value=probe),
                    mock.patch(
                        "movie_life.render._probe_audio_volume",
                        return_value={"mean_volume_db": -14.0, "max_volume_db": -1.5},
                    ),
                    mock.patch(
                        "movie_life.render.assess_waveform_silence",
                        return_value={"checked": True, "max_silent_gap_sec": 0.0},
                    ),
                    mock.patch(
                        "movie_life.render.check_motion_smoothness",
                        return_value={"checked": True, "status": "pass", "windows": [], "slideshow_risk": "low"},
                    ),
                ):
                    return self_review_render(
                        dummy_mp4,
                        expected_resolution="1080x1920",
                        expected_duration_sec=exp_dur,
                        expected_video_frames=exp_frames,
                        fail_on_error=False,
                    )

            # <1 frame quantization: 647 / 30 = 21.566667 vs 21.58 (diff 0.0133s < 0.0333s) -> PASS with warning
            ok = _run("647", "21.566667", 647, 21.58)
            self.assertEqual(ok["status"], "pass", ok)
            self.assertEqual(ok["errors"], [], ok)
            self.assertTrue(
                any("quantization (<1 frame)" in w for w in ok["warnings"]),
                ok["warnings"],
            )

            # >=1 frame mismatch -> FAIL
            bad_dur = _run("647", "21.500000", 647, 21.58)
            self.assertEqual(bad_dur["status"], "fail", bad_dur)
            self.assertTrue(any("Video track duration:" in e for e in bad_dur["errors"]), bad_dur["errors"])

            # Wrong frame count -> FAIL
            bad_cnt = _run("646", "21.533333", 647, 21.58)
            self.assertEqual(bad_cnt["status"], "fail", bad_cnt)
            self.assertTrue(any("Video track frame count:" in e for e in bad_cnt["errors"]), bad_cnt["errors"])


if __name__ == "__main__":
    unittest.main()
