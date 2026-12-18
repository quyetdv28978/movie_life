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
    viral_sub_four_word_allowance,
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

    def test_normal_episode_forbids_four_word_cue_in_generator_and_self_review(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("requires ffmpeg")
        mod = _load_make_viral_2w_ass()
        converted = mod.convert_ass(SAMPLE_CD3_ASS)
        cues = [line.split(",", 9) for line in converted.splitlines() if line.startswith("Dialogue:")]
        self.assertTrue(all(2 <= len(cue[-1].split()) <= 3 for cue in cues))
        words = [w for cue in cues for w in cue[-1].split()]
        self.assertEqual(viral_sub_four_word_allowance(words, span_sec=6.07), 0)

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
            bad_4w = tmp_path / "normal_with_4w.ass"
            # Inject an explicit 4-word cue in place of the first cue.
            first_line = next(line for line in converted.splitlines() if line.startswith("Dialogue:"))
            parts = first_line.split(",", 9)
            parts[9] = "Sáng, lương về ngay"
            bad_4w.write_text(converted.replace(first_line, ",".join(parts)), encoding="utf-8")

            rev = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=bad_4w,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev["status"], "fail")
            self.assertTrue(any("ViralSub requires 2–3 words" in e for e in rev["errors"]), rev["errors"])

    def test_dense_episode_uses_minimum_four_word_cues_and_passes_self_review(self) -> None:
        if not shutil.which("ffmpeg"):
            self.skipTest("requires ffmpeg")
        mod = _load_make_viral_2w_ass()
        dense_source = "\n".join((
            "Dialogue: 0,0:00:00.00,0:00:01.13,Default,,0,0,0,,Sáng nay lương về.",
            "Dialogue: 0,0:00:01.13,0:00:03.80,Default,,0,0,0,,Nhân vật nhìn số dư, cười\\Ntoe, ví phồng căng.",
            "Dialogue: 0,0:00:03.80,0:00:05.66,Default,,0,0,0,,Buổi trưa là trà sữa, món\\Nngon,",
            "Dialogue: 0,0:00:05.66,0:00:07.52,Default,,0,0,0,,rồi đôi giày đã ngắm cả\\Ntháng.",
            "Dialogue: 0,0:00:07.52,0:00:08.98,Default,,0,0,0,,Ví xẹp dần sau từng món.",
            "Dialogue: 0,0:00:08.98,0:00:11.41,Default,,0,0,0,,Buổi chiều, hóa đơn tiền\\Nnhà, tiền điện,",
            "Dialogue: 0,0:00:11.41,0:00:14.40,Default,,0,0,0,,tiền mạng lần lượt gõ cửa,\\Ngiơ xấp giấy chờ trả.",
            "Dialogue: 0,0:00:14.40,0:00:15.94,Default,,0,0,0,,Lương không tự biến mất.",
            "Dialogue: 0,0:00:15.94,0:00:17.64,Default,,0,0,0,,Nó chỉ trả cho những khoản\\Nđã",
            "Dialogue: 0,0:00:17.64,0:00:19.20,Default,,0,0,0,,hứa từ trước ngày lương về.",
            "Dialogue: 0,0:00:19.20,0:00:20.53,Default,,0,0,0,,Tháng sau, lương vừa về,",
            "Dialogue: 0,0:00:20.53,0:00:23.26,Default,,0,0,0,,nhân vật cất ngay một phần\\Nvào phong bì để dành,",
            "Dialogue: 0,0:00:23.26,0:00:24.30,Default,,0,0,0,,rồi mới mở ví tiêu.",
            "Dialogue: 0,0:00:24.30,0:00:27.18,Default,,0,0,0,,Cất trước một phần, ví mới\\Nsống nổi tới cuối tháng.",
        ))
        tts_report = {
            "lang": "vi",
            "chunks": [
                {
                    "index": 1,
                    "text": (
                        "Sáng nay lương về. Nhân vật nhìn số dư, cười toe, ví phồng căng. "
                        "Buổi trưa là trà sữa, món ngon, rồi đôi giày đã ngắm cả tháng. "
                        "Ví xẹp dần sau từng món. Buổi chiều, hóa đơn tiền nhà, tiền điện, "
                        "tiền mạng lần lượt gõ cửa, giơ xấp giấy chờ trả."
                    ),
                    "audio_sec": 14.32,
                    "pause_ms": 220,
                },
                {
                    "index": 2,
                    "text": (
                        "Lương không tự biến mất. Nó chỉ trả cho những khoản đã hứa từ trước ngày lương về. "
                        "Tháng sau, lương vừa về, nhân vật cất ngay một phần vào phong bì để dành, "
                        "rồi mới mở ví tiêu. Cất trước một phần, ví mới sống nổi tới cuối tháng."
                    ),
                    "audio_sec": 12.64,
                    "pause_ms": 220,
                },
            ],
        }
        converted = mod.convert_ass(dense_source)
        cues = [line.split(",", 9) for line in converted.splitlines() if line.startswith("Dialogue:")]
        all_words = [w for cue in cues for w in cue[-1].split()]
        self.assertEqual(len(all_words), 103)
        self.assertEqual(viral_sub_four_word_allowance(all_words, span_sec=27.18), 2)
        four_word_cues = [cue[-1] for cue in cues if len(cue[-1].split()) == 4]
        self.assertEqual(len(four_word_cues), 2, four_word_cues)
        self.assertTrue(all(len(text) <= 22 for text in four_word_cues), four_word_cues)
        self.assertTrue(all(2 <= len(cue[-1].split()) <= 4 for cue in cues))

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            mp4 = tmp_path / "dense.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-nostdin",
                    "-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=27.2",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=27.2",
                    "-c:v", "libx264", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", str(mp4),
                ],
                check=True,
            )
            ass_path = tmp_path / "dense_viral.ass"
            ass_path.write_text(converted, encoding="utf-8")
            rev = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=ass_path,
                tts_report=tts_report,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev["status"], "pass", rev["errors"])
            self.assertEqual(rev["errors"], [])
            self.assertEqual(rev["subtitle_check"]["reading_speed_check"]["flashed_count"], 0)
            self.assertEqual(rev["sync_check"]["status"], "pass")

            # Reject excess (>2) 4-word cues
            excess_ass = tmp_path / "excess_4w.ass"
            lines = converted.splitlines()
            first_3w_idx = next(
                i for i, ln in enumerate(lines)
                if ln.startswith("Dialogue:") and len(ln.split(",", 9)[9].split()) == 3
            )
            parts = lines[first_3w_idx].split(",", 9)
            parts[9] = parts[9] + " thêm"
            lines[first_3w_idx] = ",".join(parts)
            excess_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
            rev_excess = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=excess_ass,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev_excess["status"], "fail")
            self.assertTrue(any("4-word cues > minimum allowed" in e for e in rev_excess["errors"]), rev_excess["errors"])

            # Reject >22-char 4-word cue
            long_ass = tmp_path / "long_4w.ass"
            lines2 = converted.splitlines()
            first_4w_idx = next(
                i for i, ln in enumerate(lines2)
                if ln.startswith("Dialogue:") and len(ln.split(",", 9)[9].split()) == 4
            )
            parts2 = lines2[first_4w_idx].split(",", 9)
            parts2[9] = "Chuyển khoản lương tháng"
            lines2[first_4w_idx] = ",".join(parts2)
            long_ass.write_text("\n".join(lines2) + "\n", encoding="utf-8")
            rev_long = self_review_render(
                mp4,
                expected_resolution="1080x1920",
                ass_path=long_ass,
                check_motion=False,
                fail_on_error=False,
            )
            self.assertEqual(rev_long["status"], "fail")
            self.assertTrue(any("4-word exception cue exceeds 22 chars" in e for e in rev_long["errors"]), rev_long["errors"])


if __name__ == "__main__":
    unittest.main()
