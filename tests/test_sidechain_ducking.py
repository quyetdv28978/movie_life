"""Tests for hub task #5623: FFmpeg sidechain ducking of BGM under narration.

Covers: (a) the config defaults keep ducking OFF so existing callers
keep the old static ``bgm_duck_db`` behaviour; (b) the
``sidechaincompress`` filter string carries the configured parameters;
(c) a real 4s render with ducking ON vs OFF — both stay within
-14 LUFS / TP <= -1.0 dBTP, and the ducked mix measurably lets the BGM
breathe (louder in narration gaps, quieter under speech) while the
static mix holds the BGM at one fixed level; (d) the ducking flag
passes through ``render_b2_episode``.
"""

from __future__ import annotations

import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.render import (  # noqa: E402
    DEFAULT_SIDECHAIN_DUCKING,
    TARGET_INTEGRATED_LUFS,
    TARGET_TRUE_PEAK_DBTP,
    SidechainDuckingConfig,
    _measure_loudness,
    pre_normalize_audio,
    render_b2_episode,
    sidechaincompress_filter,
)

SR = 48000
SECONDS = 4.0


def _write_stereo_wav(path: Path, samples: list[float]) -> Path:
    """Write float samples (-1..1) as stereo 16-bit PCM."""
    frames = []
    for s in samples:
        v = max(-0.98, min(0.98, s))
        frames.append(struct.pack("<hh", int(v * 32767), int(v * 32767)))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(b"".join(frames))
    return path


def _make_voice_wav(path: Path) -> Path:
    """Narration-like: 440 Hz tone gated 0.5s on / 0.5s off, 20 ms ramps."""
    n = int(SECONDS * SR)
    out = []
    for i in range(n):
        t = i / SR
        phase = t % 1.0
        gate = 1.0
        if phase < 0.5:
            gate = min(1.0, phase / 0.02) if phase < 0.02 else 1.0
            if phase > 0.48:
                gate = max(0.0, (0.5 - phase) / 0.02)
        else:
            gate = 0.0
        out.append(0.5 * gate * math.sin(2 * math.pi * 440 * t))
    return _write_stereo_wav(path, out)


def _make_bgm_wav(path: Path) -> Path:
    """BGM-like: constant 220 Hz tone at a lower level."""
    n = int(SECONDS * SR)
    return _write_stereo_wav(
        path, [0.25 * math.sin(2 * math.pi * 220 * i / SR) for i in range(n)]
    )


def _decode_mono(path: Path) -> tuple[list[float], int]:
    """Decode any audio file to mono float samples via ffmpeg."""
    raw = subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-i", str(path),
            "-vn", "-ac", "1", "-ar", "44100", "-f", "s16le", "-",
        ],
        check=True, capture_output=True,
    ).stdout
    samples = [v / 32768.0 for v in struct.unpack("<" + "h" * (len(raw) // 2), raw)]
    return samples, 44100


def _rms_db(samples: list[float], sr: int, t0: float, t1: float) -> float:
    seg = samples[int(t0 * sr):int(t1 * sr)]
    if not seg:
        return -120.0
    mean_sq = sum(s * s for s in seg) / len(seg)
    return 10 * math.log10(mean_sq) if mean_sq > 0 else -120.0


def _gap_minus_speech_db(path: Path) -> float:
    """Mean (gap RMS − speech RMS) in dB: positive when the BGM is
    louder in the narration gaps than under speech."""
    samples, sr = _decode_mono(path)
    speech = [_rms_db(samples, sr, base + 0.1, base + 0.4) for base in range(4)]
    gaps = [_rms_db(samples, sr, base + 0.6, base + 0.9) for base in range(4)]
    return sum(gaps) / len(gaps) - sum(speech) / len(speech)


def _make_bg_mp4(path: Path, seconds: float = 4.0) -> Path:
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
            "-i", f"color=c=navy:s=320x180:r=15:d={seconds}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True, capture_output=True,
    )
    return path


class TestSidechainDucking(unittest.TestCase):
    def test_defaults_keep_old_behaviour(self) -> None:
        """Ducking is OFF by default: existing callers keep the static cut."""
        self.assertFalse(DEFAULT_SIDECHAIN_DUCKING.enabled)
        self.assertEqual(DEFAULT_SIDECHAIN_DUCKING.threshold_db, -30.0)
        self.assertEqual(DEFAULT_SIDECHAIN_DUCKING.ratio, 8.0)
        self.assertEqual(DEFAULT_SIDECHAIN_DUCKING.attack_ms, 20.0)
        self.assertEqual(DEFAULT_SIDECHAIN_DUCKING.release_ms, 250.0)

    def test_filter_string_carries_params(self) -> None:
        filt = sidechaincompress_filter(
            SidechainDuckingConfig(
                enabled=True, threshold_db=-24.0, ratio=6.0,
                attack_ms=10.0, release_ms=300.0, makeup_db=2.0,
            )
        )
        self.assertTrue(filt.startswith("sidechaincompress="))
        # Threshold is converted from dB to linear for ffmpeg; makeup too.
        self.assertIn(f"threshold={10 ** (-24.0 / 20):g}", filt)
        self.assertIn(f"makeup={10 ** (2.0 / 20):g}", filt)
        for frag in ("ratio=6", "attack=10", "release=300"):
            self.assertIn(frag, filt)

    def test_ducking_off_keeps_static_cut(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            voice = _make_voice_wav(td_path / "voice.wav")
            bgm = _make_bgm_wav(td_path / "bgm.wav")
            out = td_path / "off.m4a"
            res = pre_normalize_audio(voice, out, bgm_path=bgm, bgm_duck_db=-26.0)
            self.assertFalse(res["ducking_enabled"])
            self.assertIsNone(res["ducking"])
            self.assertEqual(res["bgm_duck_db"], -26.0)
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertLessEqual(res["true_peak_dbtp"], TARGET_TRUE_PEAK_DBTP)
            self.assertAlmostEqual(res["loudness_lufs"], TARGET_INTEGRATED_LUFS, delta=1.5)

    def test_ducking_on_vs_off_real_render(self) -> None:
        """Acceptance render (#5623): 1 segment with ducking ON and 1
        with it OFF. Both must hold -14 LUFS / TP <= -1.0 dBTP, and the
        ducked mix must measurably breathe (BGM louder in gaps)."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            voice = _make_voice_wav(td_path / "voice.wav")
            bgm = _make_bgm_wav(td_path / "bgm.wav")
            off = td_path / "off.m4a"
            on = td_path / "on.m4a"
            res_off = pre_normalize_audio(voice, off, bgm_path=bgm, bgm_duck_db=-26.0)
            res_on = pre_normalize_audio(
                voice, on, bgm_path=bgm,
                ducking=SidechainDuckingConfig(enabled=True),
            )
            self.assertTrue(res_on["ducking_enabled"])
            self.assertEqual(res_on["ducking"]["threshold_db"], -30.0)
            self.assertEqual(res_on["ducking"]["ratio"], 8.0)
            self.assertIsNone(res_on["bgm_duck_db"])  # static cut not applied
            for res in (res_off, res_on):
                self.assertEqual(res["true_peak_status"], "pass", res)
                self.assertLessEqual(res["true_peak_dbtp"], TARGET_TRUE_PEAK_DBTP, res)
                self.assertAlmostEqual(res["loudness_lufs"], TARGET_INTEGRATED_LUFS, delta=1.5, msg=str(res))
            # Independent measurement (same loudnorm pass check.py uses).
            for path in (off, on):
                m = _measure_loudness(path)
                self.assertLessEqual(m["tp"], TARGET_TRUE_PEAK_DBTP)
                self.assertAlmostEqual(m["lufs"], TARGET_INTEGRATED_LUFS, delta=1.5)
            # The ducked mix breathes: BGM relatively louder in gaps.
            diff_off = _gap_minus_speech_db(off)
            diff_on = _gap_minus_speech_db(on)
            self.assertGreater(
                diff_on - diff_off, 3.0,
                f"ducking should lift BGM in gaps vs static cut "
                f"(off gap-speech={diff_off:.1f} dB, on={diff_on:.1f} dB)",
            )

    def test_render_b2_episode_passes_ducking_through(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            vid = _make_bg_mp4(td_path / "bg.mp4")
            voice = _make_voice_wav(td_path / "voice.wav")
            bgm = _make_bgm_wav(td_path / "bgm.wav")
            out = td_path / "ep.mp4"
            res = render_b2_episode(
                vid, voice, out, bgm_path=bgm,
                ducking=SidechainDuckingConfig(enabled=True),
            )
            self.assertTrue(res["ducking_enabled"])
            self.assertTrue(res["bgm_mixed"])
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertLessEqual(res["true_peak_dbtp"], TARGET_TRUE_PEAK_DBTP)
            self.assertAlmostEqual(res["loudness_lufs"], TARGET_INTEGRATED_LUFS, delta=2.0)


if __name__ == "__main__":
    unittest.main()
