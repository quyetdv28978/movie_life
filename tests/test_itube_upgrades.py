import json
from pathlib import Path
import tempfile
import unittest

from movie_life.render import (
    _align_norm_tokens,
    assess_narration_coverage,
    build_youtube_chapters,
    format_youtube_chapters,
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


if __name__ == "__main__":
    unittest.main()
