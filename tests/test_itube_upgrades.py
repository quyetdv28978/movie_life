import json
from pathlib import Path
import tempfile
import unittest

from movie_life.render import (
    _align_norm_tokens,
    assess_narration_coverage,
    build_youtube_chapters,
    format_youtube_chapters,
    dedupe_overlapping_highlights,
    render_b3_shorts,
    snap_highlight_window,
    write_ass_subtitles,
)
from movie_life.text_norm import apply_pronounce_dict, assert_no_raw_digits, normalize_vi_numbers, normalize_vi_tts


class TestITubeUpgrades(unittest.TestCase):
    def test_pronounce_dict_preserves_vietnamese_lowercase_words(self) -> None:
        raw = "Không ai biết AI và vip hay VIP, xét nghiệm DNA của FBI năm 2026."
        out = normalize_vi_tts(raw)
        self.assertIn("Không ai biết ây ai", out)
        self.assertIn("vip hay víp", out)
        self.assertIn("đi en ây của ép bi ai", out)
        assert_no_raw_digits(out)
        # Pure normalize_vi_numbers contract remains unchanged
        self.assertEqual(normalize_vi_numbers("B2 và COVID-19 năm 2019"), "B2 và COVID-19 năm hai nghìn không trăm mười chín")

    def test_glossary_override_and_alphanumeric_tts_safety(self) -> None:
        out = normalize_vi_tts(
            "Vụ Somerton của MI6 trong đại dịch COVID-19.",
            glossary=[{"name": "Somerton", "tts": "Xôm mơ tơn"}],
        )
        self.assertIn("Xôm mơ tơn", out)
        self.assertIn("em ai sáu", out)
        self.assertIn("cô vít mười chín", out)
        assert_no_raw_digits(out)

    def test_stt_alignment_matches_tts_while_ass_keeps_original_display(self) -> None:
        toks = _align_norm_tokens("Xét nghiệm DNA của FBI")
        self.assertEqual(toks, ["xét", "nghiệm", "đi", "en", "ây", "của", "ép", "bi", "ai"])
        with tempfile.TemporaryDirectory() as td:
            ass = Path(td) / "sub.ass"
            write_ass_subtitles([{"start_sec": 0.0, "end_sec": 2.0, "text": "Xét nghiệm DNA của FBI"}], ass)
            self.assertIn("Xét nghiệm DNA của FBI", ass.read_text(encoding="utf-8"))

    def test_youtube_chapters_from_real_script(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        sj = repo / "scripts/an_xua/an_xua_tap1_tran_quoc_chan_script.json"
        if sj.is_file():
            spec = json.loads(sj.read_text(encoding="utf-8"))
            beats = spec["beats"]
            timings = [{"start_sec": float(b["start_sec"]), "end_sec": float(b["end_sec"])} for b in beats]
        else:
            beats = [{"section": "Hook"}, {"section": "Phần 1 — Bối cảnh"}, {"section": "Phần 2 — Diễn biến"}, {"section": "Kết"}]
            timings = [{"start_sec": 0.0}, {"start_sec": 35.0}, {"start_sec": 95.0}, {"start_sec": 160.0}]
        chaps = build_youtube_chapters(beats, timings, intro_sec=4.0, min_gap_sec=25.0)
        self.assertGreaterEqual(len(chaps), 3)
        self.assertEqual(chaps[0]["time"], "00:00")
        for i in range(1, len(chaps)):
            self.assertGreaterEqual(chaps[i]["start_sec"] - chaps[i - 1]["start_sec"], 25.0)
        txt = format_youtube_chapters(chaps)
        self.assertTrue(txt.startswith("00:00 "))

    def test_assess_narration_coverage_ignores_intro_outro_and_flags_long_gap(self) -> None:
        cues = [
            {"start_sec": 4.2, "end_sec": 20.0},
            {"start_sec": 34.0, "end_sec": 58.0},  # 14s silent gap at 20.0s
        ]
        cov = assess_narration_coverage(cues, total_duration_sec=70.0, intro_sec=4.0, outro_sec=12.0)
        self.assertTrue(cov["checked"])
        self.assertEqual(cov["body_duration_sec"], 54.0)
        self.assertEqual(cov["max_silent_gap_sec"], 14.0)
        self.assertTrue(any("Long silent/unvoiced gap" in w for w in cov["warnings"]))



    def test_snap_highlight_window_aligns_mid_sentence_cuts_and_preserves_exact_boundaries(self) -> None:
        cues = [
            {"start_sec": 0.0, "end_sec": 4.0, "text": "Câu mở đầu"},
            {"start_sec": 4.2, "end_sec": 9.5, "text": "Câu thứ hai dài hơn"},
            {"start_sec": 10.0, "end_sec": 15.8, "text": "Câu chốt đoạn"},
        ]
        # Exact boundaries stay untouched
        self.assertEqual(snap_highlight_window(0.0, 9.5, cues, source_duration_sec=20.0), (0.0, 9.5))
        # Mid-cue start (5.1 inside 4.2..9.5) snaps back to 4.2; mid-cue end (14.4 inside 10.0..15.8) snaps to 15.8
        self.assertEqual(snap_highlight_window(5.1, 14.4, cues, source_duration_sec=20.0), (4.2, 15.8))
        # Clamps to source_duration_sec and respects 59.5s Shorts ceiling
        self.assertEqual(snap_highlight_window(5.1, 14.4, cues, source_duration_sec=15.2), (4.2, 15.2))

    def test_dedupe_overlapping_highlights_drops_heavy_overlap(self) -> None:
        raw = [
            {"start_sec": 10.0, "end_sec": 40.0, "hook_title": "A"},
            {"start_sec": 15.0, "end_sec": 42.0, "hook_title": "A_dup"},
            {"start_sec": 55.0, "end_sec": 85.0, "hook_title": "B"},
        ]
        kept = dedupe_overlapping_highlights(raw, max_overlap_ratio=0.5)
        self.assertEqual([k["hook_title"] for k in kept], ["A", "B"])



    def test_render_b3_shorts_snaps_mid_cue_cut(self) -> None:
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            src = td_p / "src.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=640x360:r=15:d=4",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    str(src),
                ],
                check=True,
            )
            cues = [
                {"start_sec": 0.4, "end_sec": 1.8, "text": "Câu đầu không bị cắt cụt"},
                {"start_sec": 1.9, "end_sec": 3.6, "text": "Câu sau trọn vẹn ý nghĩa"},
            ]
            out = render_b3_shorts(
                src,
                [{"start_sec": 0.9, "end_sec": 3.1, "hook_title": "HOOK TEST"}],
                td_p / "shorts",
                caption_segments=cues,
            )
            self.assertEqual(len(out), 1)
            self.assertTrue(out[0]["snapped"])
            self.assertEqual(out[0]["start_sec"], 0.4)
            self.assertEqual(out[0]["end_sec"], 3.6)


if __name__ == "__main__":
    unittest.main()
