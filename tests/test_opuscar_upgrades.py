from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from movie_life.render import check_ass_reading_speed, required_reading_seconds
from movie_life.tools.procedural_sfx import PRESET_BUILDERS, render_sfx_timeline_wav


class TestOpuscarUpgrades(unittest.TestCase):
    def test_procedural_sfx_presets_and_timeline_wav(self) -> None:
        for name in ("pen_scratch", "marker_stroke", "dossier_stamp", "whoosh", "click", "ding", "pop", "heartbeat"):
            arr = PRESET_BUILDERS[name]()
            self.assertGreater(len(arr), 1000, f"Preset {name} too short")
            self.assertGreater(max(abs(v) for v in arr), 0.2, f"Preset {name} silent")
        with tempfile.TemporaryDirectory() as td:
            out_wav = Path(td) / "foley.wav"
            rep = render_sfx_timeline_wav(
                events=[
                    {"t": 0.1, "type": "pen_scratch", "gain": 0.7},
                    {"t": 0.6, "type": "marker_stroke", "gain": 0.8, "pan": -0.3},
                    {"t": 1.1, "type": "dossier_stamp", "gain": 0.9, "pan": 0.2},
                    {"t": 1.5, "type": "whoosh", "duration": 0.3, "gain": 0.6},
                ],
                total_duration_sec=2.0,
                out_wav=out_wav,
            )
            self.assertEqual(rep["events_rendered"], 4)
            with wave.open(str(out_wav), "rb") as wf:
                self.assertEqual(wf.getnchannels(), 2)
                self.assertEqual(wf.getframerate(), 48000)
                self.assertAlmostEqual(wf.getnframes() / 48000.0, 2.0, places=2)

    def test_check_ass_reading_speed_flags_flashed_and_cjk_cues(self) -> None:
        self.assertGreaterEqual(required_reading_seconds("这是一行闪得太快根本来不及看清的字幕"), 4.4)
        ass_content = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,60,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,3,0,2,60,120,440,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:02.50,Default,,0,0,0,,Câu mở đầu nhịp độ vừa phải dễ đọc
Dialogue: 0,0:00:02.60,0:00:03.10,Default,,0,0,0,,Dòng này nháy chỉ nửa giây khán giả không kịp đọc hết chữ
"""
        with tempfile.TemporaryDirectory() as td:
            ass_p = Path(td) / "sub.ass"
            ass_p.write_text(ass_content, encoding="utf-8")
            res = check_ass_reading_speed(ass_p)
            self.assertEqual(res["status"], "warn")
            self.assertEqual(res["flashed_count"], 1)
            self.assertEqual(res["flashed_cues"][0]["cue"], 2)


if __name__ == "__main__":
    unittest.main()
