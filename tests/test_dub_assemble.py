from __future__ import annotations

import json
import struct
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

from movie_life.tools.dub_assemble import (
    assemble_shifted_track,
    compute_shifted_schedule,
    mux_with_bed,
)


def _write_tone_wav(path: Path, duration_ms: int, amplitude: int = 8000, rate: int = 22050) -> None:
    n_frames = int(round(duration_ms * rate / 1000))
    # Alternating +/- amplitude square-ish pulse so RMS is non-zero and loudnorm works cleanly.
    samples = [amplitude if (i // 20) % 2 == 0 else -amplitude for i in range(n_frames)]
    pcm = struct.pack(f"<{n_frames}h", *samples)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(pcm)


class DubAssembleTests(unittest.TestCase):
    def test_compute_shifted_schedule_eliminates_all_overlaps(self) -> None:
        chunks = [
            {"index": 1, "start_ms": 0, "end_ms": 3000, "audio_ms": 3547},
            {"index": 2, "start_ms": 3000, "end_ms": 20000, "audio_ms": 16212},
            {"index": 3, "start_ms": 20000, "end_ms": 26000, "audio_ms": 6411},
            {"index": 4, "start_ms": 26000, "end_ms": 36000, "audio_ms": 10557},
            {"index": 5, "start_ms": 36000, "end_ms": 42000, "audio_ms": 5862},
            {"index": 6, "start_ms": 42000, "end_ms": 57000, "audio_ms": 14964},
            {"index": 7, "start_ms": 57000, "end_ms": 60000, "audio_ms": 3271},
        ]
        shifted, summary = compute_shifted_schedule(chunks)
        self.assertEqual(len(shifted), 7)
        self.assertEqual(shifted[0]["shift_ms"], 0)
        self.assertEqual(shifted[1]["shift_ms"], 547)
        self.assertEqual(shifted[2]["shift_ms"], 0)
        self.assertEqual(shifted[3]["shift_ms"], 411)
        self.assertEqual(shifted[4]["shift_ms"], 968)
        self.assertEqual(summary["max_shift_ms"], 968)

        for prev, nxt in zip(shifted, shifted[1:]):
            self.assertGreaterEqual(
                nxt["shifted_start_ms"],
                prev["shifted_start_ms"] + prev["audio_ms"],
            )

    def test_assemble_shifted_track_no_mix_and_writes_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            chunks_dir = tmp_path / "chunks"
            chunks_dir.mkdir()
            _write_tone_wav(chunks_dir / "0001.wav", 1500, amplitude=6000)
            _write_tone_wav(chunks_dir / "0002.wav", 1000, amplitude=6000)
            manifest = {
                "backend": "piper",
                "voice": "khanh_vy",
                "chunks": [
                    {"file": "0001.wav", "index": 1, "start_ms": 0, "end_ms": 1000, "duration_ms": 1000, "audio_ms": 1500, "text": "a"},
                    {"file": "0002.wav", "index": 2, "start_ms": 1000, "end_ms": 2000, "duration_ms": 1000, "audio_ms": 1000, "text": "b"},
                ],
            }
            (chunks_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            out_wav = tmp_path / "track.wav"
            out_m = assemble_shifted_track(chunks_dir, out_wav, normalize=False)
            self.assertEqual(out_m["overflow_strategy"], "time_shift")
            self.assertEqual(out_m["chunks"][1]["shifted_start_ms"], 1500)
            self.assertEqual(out_m["chunks"][1]["shift_ms"], 500)
            self.assertGreaterEqual(out_m["track_ms"], 2500)

    def test_mux_with_bed_extends_short_video_and_meets_tp_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            vid = tmp_path / "bed.mp4"
            aud = tmp_path / "track.wav"
            out = tmp_path / "dubbed.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:r=30:d=1.0",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
                ],
                check=True,
                capture_output=True,
            )
            _write_tone_wav(aud, 2200, amplitude=10000)
            res = mux_with_bed(vid, aud, out)
            self.assertGreater(res["bed_extended_sec"], 1.0)
            self.assertGreaterEqual(res["out_mp4_ms"], 2100)
            self.assertEqual(res["true_peak_status"], "pass")


if __name__ == "__main__":
    unittest.main()
