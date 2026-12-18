import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from movie_life.render import check_ass_reading_speed, check_ass_safe_zone, validate_ass_audio_sync


FIXTURES = Path(__file__).parent / "fixtures"
GENERATOR = Path(__file__).resolve().parents[1] / "templates/v331_production/make_viral_2w_ass.py"


class TestViralAssLeVanThinh(unittest.TestCase):
    def test_cd3_fixture_passes_viral_ass_gates(self) -> None:
        # Keep the CĐ3 #11920 cue boundaries and the original CĐ2 TTS anchors.
        source_ass = FIXTURES / "le_van_thinh_cd3.ass"
        tts = json.loads((FIXTURES / "le_van_thinh_tts_anchors.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            output_ass = Path(tmp) / "captions_2w.ass"
            subprocess.run(
                [sys.executable, str(GENERATOR), "--in-ass", str(source_ass), "--out-ass", str(output_ass)],
                check=True,
            )
            with self.subTest(gate="reading speed"):
                reading = check_ass_reading_speed(output_ass)
                self.assertEqual(reading["flashed_count"], 0, reading["flashed_cues"])
                self.assertEqual(reading["status"], "pass")
            with self.subTest(gate="sync"):
                sync = validate_ass_audio_sync(
                    output_ass, tts_report=tts, audio_dur=tts["audio_duration_sec"], max_drift_sec=1.0
                )
                self.assertEqual(sync["status"], "pass", sync)
                self.assertEqual(sync["chunks_checked"], len(tts["chunks"]))
                self.assertLessEqual(sync["max_abs_delta_sec"], 1.0)
            with self.subTest(gate="production style"):
                styles = [
                    line.split(",") for line in output_ass.read_text(encoding="utf-8").splitlines()
                    if line.startswith("Style: ViralSub,")
                ]
                self.assertEqual(len(styles), 1)
                style = styles[0]
                self.assertEqual((style[1], style[2], style[7], style[21]), ("DejaVu Sans", "80", "-1", "330"))
            with self.subTest(gate="safe zone"):
                safe_zone = check_ass_safe_zone(output_ass, expected_resolution="1080x1920")
                self.assertEqual(safe_zone["status"], "pass", safe_zone["violations"])
