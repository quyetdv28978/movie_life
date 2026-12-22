from __future__ import annotations

import unittest

from movie_life.render import _build_tts_chunk_windows


class TtsChunkWindowsTest(unittest.TestCase):
    def test_start_end_without_audio_sec_uses_absolute_windows(self) -> None:
        """#15803: start_s/end_s chunks must not clamp to 0.01s or gain pause_ms."""
        report = {
            "pause_ms": 180,
            "chunks": [
                {"index": 1, "text": "Một câu đầu.", "start_s": 0.0, "end_s": 12.5},
                {"index": 2, "text": "Câu thứ hai.", "start_s": 12.68, "end_s": 30.0},
                {"index": 3, "text": "Câu cuối.", "start_s": 30.18, "end_s": 41.0},
            ],
        }
        windows = _build_tts_chunk_windows(report)
        self.assertEqual(
            [(w["start_sec"], w["end_sec"], w["audio_sec"]) for w in windows],
            [(0.0, 12.5, 12.5), (12.68, 30.0, 17.32), (30.18, 41.0, 10.82)],
        )

    def test_duration_sec_without_audio_sec(self) -> None:
        report = {
            "pause_ms": 180,
            "chunks": [
                {"text": "Một.", "duration_sec": 2.0},
                {"text": "Hai.", "audio_sec": 0, "duration_sec": 3.0},
            ],
        }
        windows = _build_tts_chunk_windows(report)
        self.assertEqual(windows[0]["end_sec"], 2.0)
        self.assertAlmostEqual(windows[1]["start_sec"], 2.18)
        self.assertAlmostEqual(windows[1]["end_sec"], 5.18)
        self.assertEqual(windows[1]["audio_sec"], 3.0)

    def test_audio_sec_path_unchanged(self) -> None:
        report = {
            "pause_ms": 180,
            "chunks": [
                {"text": "Một.", "audio_sec": 2.0},
                {"text": "Hai.", "audio_sec": 3.0},
            ],
        }
        windows = _build_tts_chunk_windows(report)
        self.assertEqual(windows[0]["start_sec"], 0.0)
        self.assertEqual(windows[0]["end_sec"], 2.0)
        self.assertAlmostEqual(windows[1]["start_sec"], 2.18)
        self.assertAlmostEqual(windows[1]["end_sec"], 5.18)


if __name__ == "__main__":
    unittest.main()
