from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from movie_life.render import (
    check_ass_reading_speed,
    check_ass_safe_zone,
    self_review_render,
    validate_ass_audio_sync,
)


def _load_make_viral_2w_ass():
    mod_path = Path(__file__).resolve().parents[1] / "templates" / "v331_production" / "make_viral_2w_ass.py"
    spec = importlib.util.spec_from_file_location("make_viral_2w_ass", mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SAMPLE_CD3_ASS = """[Script Info]
Title: movie_life Subtitles
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,DejaVu Sans,54,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,120,120,520,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:01.30,Default,,0,0,0,,Sáng, lương về
Dialogue: 0,0:00:01.34,0:00:04.19,Default,,0,0,0,,Nhân vật nhìn số dư, cười\\Ntoe, ví phồng căng.
Dialogue: 0,0:00:04.23,0:00:06.07,Default,,0,0,0,,Trưa: trà sữa, món ngon,
"""


class TestViral2wAss(unittest.TestCase):
    def test_make_viral_2w_ass_zero_fast_flashing_and_sync_passes_directly(self) -> None:
        mod = _load_make_viral_2w_ass()
        with tempfile.TemporaryDirectory() as td:
            out_ass = Path(td) / "cd4" / "captions_2w.ass"
            out_ass.parent.mkdir(parents=True, exist_ok=True)
            out_ass.write_text(mod.convert_ass(SAMPLE_CD3_ASS), encoding="utf-8")

            text = out_ass.read_text(encoding="utf-8")
            self.assertIn("WrapStyle: 0", text)
            self.assertIn("Style: ViralSub,DejaVu Sans,80,", text)
            self.assertIn(",80,80,330,1", text)

            rs = check_ass_reading_speed(out_ass)
            self.assertEqual(rs["flashed_count"], 0)
            self.assertEqual(rs["status"], "pass")

            sz = check_ass_safe_zone(out_ass, expected_resolution="1080x1920")
            self.assertEqual(sz["status"], "pass")
            self.assertEqual(sz["violations"], [])

            tts_report = {
                "lang": "vi",
                "chunks": [
                    {
                        "chunk": 1,
                        "text": "Sáng, lương về Nhân vật nhìn số dư, cười toe, ví phồng căng. Trưa: trà sữa, món ngon,",
                        "audio_sec": 6.07,
                        "pause_ms": 0,
                    }
                ],
            }
            sync = validate_ass_audio_sync(out_ass, tts_report=tts_report, max_drift_sec=1.0)
            self.assertEqual(sync["status"], "pass")
            self.assertEqual(sync["chunks_checked"], 1)
            self.assertLessEqual(sync["max_abs_delta_sec"], 1.0)

    def test_redistributes_dense_sentence_without_four_word_fallback(self) -> None:
        mod = _load_make_viral_2w_ass()
        source = "\n".join((
            "Dialogue: 0,0:00:24.76,0:00:28.04,Default,,0,0,0,,Hạn xa không đáng sợ, đáng",
            "Dialogue: 0,0:00:28.04,0:00:29.00,Default,,0,0,0,,sợ là dồn hết vào một đêm.",
        ))
        with tempfile.TemporaryDirectory() as td:
            ass_path = Path(td) / "captions.ass"
            result = mod.convert_ass(source)
            ass_path.write_text(result, encoding="utf-8")
            cues = [line.split(",", 9) for line in result.splitlines() if line.startswith("Dialogue:")]
            self.assertEqual(cues[0][1], "0:00:24.76")
            self.assertEqual(cues[-1][2], "0:00:29.00")
            self.assertTrue(all(2 <= len(cue[-1].split()) <= 3 for cue in cues))
            self.assertTrue(all(not cue[-1].endswith(" một") for cue in cues))
            self.assertEqual(check_ass_reading_speed(ass_path)["flashed_count"], 0)
            self.assertEqual(
                " ".join(cue[-1] for cue in cues),
                "Hạn xa không đáng sợ, đáng sợ là dồn hết vào một đêm.",
            )

    def test_plan_json_updates_relative_captions_path(self) -> None:
        mod = _load_make_viral_2w_ass()
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            in_ass = tmp_path / "audio" / "in.ass"
            out_ass = tmp_path / "cd4_v331" / "captions_2w.ass"
            plan_p = tmp_path / "template_plan.json"
            in_ass.parent.mkdir(parents=True, exist_ok=True)
            in_ass.write_text(SAMPLE_CD3_ASS, encoding="utf-8")
            plan_p.write_text(
                json.dumps({"captionsAss": "old.ass", "cd2Cd3Summary": {"assSha256": "oldsha"}}),
                encoding="utf-8",
            )
            with mock.patch.object(
                sys,
                "argv",
                ["make_viral_2w_ass.py", "--in-ass", str(in_ass), "--out-ass", str(out_ass), "--plan-json", str(plan_p)],
            ):
                mod.main()
            updated = json.loads(plan_p.read_text(encoding="utf-8"))
            self.assertEqual(updated["captionsAss"], "cd4_v331/captions_2w.ass")
            self.assertNotEqual(updated["cd2Cd3Summary"]["assSha256"], "oldsha")

    def test_self_review_accepts_viralsub_without_disabling_default_guards(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("requires ffmpeg")
        mod = _load_make_viral_2w_ass()
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            mp4 = tmp_path / "clip.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-nostdin",
                    "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=6.2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6.2",
                    "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(mp4),
                ],
                check=True,
            )
            viral_ass = tmp_path / "viral.ass"
            viral_ass.write_text(mod.convert_ass(SAMPLE_CD3_ASS), encoding="utf-8")
            tts_report = {
                "lang": "vi",
                "chunks": [
                    {
                        "chunk": 1,
                        "text": "Sáng, lương về Nhân vật nhìn số dư, cười toe, ví phồng căng. Trưa: trà sữa, món ngon,",
                        "audio_sec": 6.07,
                        "pause_ms": 0,
                    }
                ],
            }
            rev_ok = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=viral_ass,
                tts_report=tts_report,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev_ok["status"], "pass", rev_ok["errors"])
            self.assertEqual(rev_ok["subtitle_check"]["reading_speed_check"]["flashed_count"], 0)
            self.assertEqual(rev_ok["sync_check"]["status"], "pass")

            short_viral = tmp_path / "short_viral.ass"
            first_cue = next(line for line in viral_ass.read_text().splitlines() if line.startswith("Dialogue:"))
            short_viral.write_text(viral_ass.read_text().replace(
                first_cue, "Dialogue: 0,0:00:00.00,0:00:00.20,ViralSub,,0,0,0,,Sáng lương",
            ), encoding="utf-8")
            rev_short = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=short_viral,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev_short["status"], "fail")
            self.assertTrue(any("fast-flashing" in error for error in rev_short["errors"]))

            bad_default = tmp_path / "bad_default.ass"
            bad_default.write_text(
                SAMPLE_CD3_ASS.replace("Sáng, lương về", "Ôi"),
                encoding="utf-8",
            )
            rev_bad = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=bad_default,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev_bad["status"], "fail")
            self.assertTrue(any("orphan cue" in e for e in rev_bad["errors"]))


if __name__ == "__main__":
    unittest.main()
