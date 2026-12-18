"""Tests for hub task #1414: Gate 1 validate_script_json() + CLI.

Covers both schema variants in the repo:
  * 12m style (eleceed_12m): beats with id 1..N, beats_count,
    total_duration_sec, cta_cue_display/cta_cue_tts, tts_rules.
  * 60s style (benchmarks/parasite_ep01_script.json): beats without id,
    cta_cue dict, word_count_script / word_count_with_cta.

The real eleceed_12m_script.json lives on the VPS (AGY verified it
50/50 beats, SHA-256 bddcefae1059ec39a3d957ef6562b6d1852cd2b1241feb40210c9378de6a76f7,
2.033 narration_tts words, 0s -> 720s); it is re-checked on the VPS with
the CLI + --expect-sha256 after merge. Locally the PASS fixtures are the
parasite script and a synthetic eleceed-style script built to the same
shape, plus a generated 50-beat / 720s script at eleceed scale.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.validate_script_json import (  # noqa: E402
    count_words,
    main,
    sha256_file,
    validate_script_file,
    validate_script_json,
)


def _beat(i, start, end, display, tts):
    return {
        "id": i,
        "t_start": start,
        "t_end": end,
        "narration": display,
        "narration_display": display,
        "narration_tts": tts,
        "visual_cue": f"Cảnh {i}",
        "visual_prompt": f"Cinematic shot for beat {i}, no text",
    }


def _five_beat_short():
    beats = [
        _beat(i, (i - 1) * 4, i * 4, "Chi phí vận chuyển tăng.", "Chi phí vận chuyển tăng.")
        for i in range(1, 6)
    ]
    beats[0]["narration_display"] = "Vì sao chi phí tăng?"
    beats[0]["narration_tts"] = "Vì sao chi phí tăng?"
    return {"ep_id": "dia_kinh_te_test_short_01", "beats_count": 5, "duration_sec": 20, "beats": beats}


def _eleceed_style_script(n_beats=3, beat_secs=12):
    """Valid eleceed-style script: ids 1..N, beats_count, total duration,
    top-level cta_cue_display/cta_cue_tts, tts_rules."""
    beats = []
    words_display = []
    words_tts = []
    for i in range(1, n_beats + 1):
        # 10 words, no raw digits (narration_tts must be digit-free).
        display = "Câu chuyện ở beat này kể về nhân vật chính."
        tts = "Câu chuyện ở beat này kể về nhân vật chính."
        beats.append(_beat(i, (i - 1) * beat_secs, i * beat_secs, display, tts))
        words_display.append(display)
        words_tts.append(tts)
    cta_display = "Xem thêm câu chuyện của nhân vật trong tập tiếp theo."
    cta_tts = cta_display
    total = n_beats * beat_secs + 3
    return {
        "episode_id": "eleceed_12m_test",
        "beats_count": n_beats,
        "total_duration_sec": total,
        "beats": beats,
        "full_script": " ".join(words_display),
        "full_script_tts": " ".join(words_tts),
        "word_count_script": sum(count_words(w) for w in words_display),
        "word_count_tts": sum(count_words(w) for w in words_tts),
        "word_count_with_cta": sum(count_words(w) for w in words_display)
        + count_words(cta_display),
        "cta": cta_display,
        "cta_tts": cta_tts,
        "cta_cue_display": cta_display,
        "cta_cue_tts": cta_tts,
        "tts_rules": {"no_raw_digits": True, "voice": "khanh_vy"},
    }


def _real_eleceed_shape_script(n_beats=50):
    """Synthetic script in the REAL eleceed_12m file shape (hub #1513/#1514):
    beats use key 'beat' (not 'id'), cta_cue is a dict with display/TTS
    text but NO timing, word_count is the TTS count with a separate
    word_count_display, and the script text lives in 'full_script_display'.
    Display and TTS word counts deliberately differ (13 vs 10 words/beat)
    so a validator that mixes the two fields must fail."""
    beats = []
    words_display = []
    words_tts = []
    for i in range(1, n_beats + 1):
        display = "Câu chuyện ở beat này kể về nhân vật chính và bạn bè."
        tts = "Câu chuyện ở beat này kể về nhân vật chính."
        start = (i - 1) * 14.4
        end = 720.0 if i == n_beats else i * 14.4
        beats.append({
            "beat": i,
            "t_start": start,
            "t_end": end,
            "narration_display": display,
            "narration_tts": tts,
            "visual_prompt": f"Cinematic shot for beat {i}, no text",
        })
        words_display.append(display)
        words_tts.append(tts)
    cta_display = "Bạn thích nhân vật nào nhất? Bình luận bên dưới nhé."
    cta_tts = "Bạn thích nhân vật nào nhất? Bình luận bên dưới nhé."
    return {
        "episode_id": "eleceed_12m_real_shape",
        "beats_count": n_beats,
        "total_duration_sec": 720,
        "beats": beats,
        "full_script_display": " ".join(words_display),
        "full_script_tts": " ".join(words_tts),
        "word_count": sum(count_words(w) for w in words_tts),
        "word_count_display": sum(count_words(w) for w in words_display),
        "word_count_tts": sum(count_words(w) for w in words_tts),
        "cta_cue": {"cta_cue_display": cta_display, "cta_cue_tts": cta_tts},
        "tts_rules": {"no_raw_digits": True, "voice": "khanh_vy"},
    }


class TestValidateScriptJson(unittest.TestCase):
    def test_valid_real_eleceed_shape(self):
        """Regression for hub #1513/#1514: the real eleceed_12m shape
        (key 'beat', untimed cta_cue dict, word_count=TTS +
        word_count_display, full_script_display) must Gate 1 PASS."""
        data = _real_eleceed_shape_script()
        report = validate_script_json(data, expect_beats=50, expect_duration=720)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.stats["beats"], 50)
        self.assertEqual(report.stats["total_duration_sec"], 720)
        self.assertTrue(report.stats["beat_ids_sequential"])
        self.assertEqual(report.stats["word_count_display"], 650)
        self.assertEqual(report.stats["word_count_tts"], 500)

    def test_real_eleceed_shape_mismatches_still_fail(self):
        """The aliases must not weaken the gate: each wrong field still FAILs."""
        data = _real_eleceed_shape_script()
        data["word_count"] = 650  # display count in the TTS field
        self.assertFalse(validate_script_json(data).valid)

        data = _real_eleceed_shape_script()
        data["word_count_display"] = 999
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("word_count_display" in e for e in report.errors))

        data = _real_eleceed_shape_script()
        data["beats"][1]["beat"] = 3  # ID gap via the 'beat' alias
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("ID beat" in e for e in report.errors))

        data = _real_eleceed_shape_script()
        data["full_script_display"] = "chỉ vài từ"
        self.assertFalse(validate_script_json(data).valid)

        data = _real_eleceed_shape_script()
        data["cta_cue"]["t_start"] = 720.0  # half-timed CTA dict
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("t_start/t_end" in e for e in report.errors))

    def test_word_count_legacy_without_display_field(self):
        """Without word_count_display, plain word_count keeps comparing
        against the display sum (parasite-era behaviour)."""
        data = _real_eleceed_shape_script()
        del data["word_count_display"]
        data["word_count"] = 650  # display sum: legacy PASS
        self.assertTrue(validate_script_json(data).valid, data)
        data["word_count"] = 500  # TTS sum: legacy FAIL
        self.assertFalse(validate_script_json(data).valid)

    def test_valid_eleceed_style(self):
        data = _eleceed_style_script()
        report = validate_script_json(data)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.errors, [])
        self.assertEqual(report.stats["beats"], 3)
        self.assertEqual(report.stats["total_duration_sec"], 39)
        self.assertEqual(report.stats["word_count_tts"], 30)

    def test_valid_parasite_fixture(self):
        """The real 60s parasite script in the repo must pass Gate 1."""
        path = Path(__file__).resolve().parents[1] / "benchmarks" / "parasite_ep01_script.json"
        report = validate_script_file(path)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.stats["beats"], 6)
        self.assertEqual(report.stats["total_duration_sec"], 60)
        self.assertEqual(report.stats["word_count_display"], 199)
        self.assertEqual(report.stats["word_count_tts"], 205)
        self.assertEqual(report.stats["word_count_with_cta"], 210)
        self.assertEqual(report.sha256, sha256_file(path))
        self.assertEqual(report.sha256, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_valid_50_beats_720s_at_eleceed_scale(self):
        """Same shape as eleceed_12m (50 beats, 0s -> 720s) must pass:
        49 beats x 14s + last beat 686s -> 717s, CTA window 3s -> 720s."""
        data = _eleceed_style_script(n_beats=50, beat_secs=14)
        data["beats"][-1]["t_end"] = 717
        data["total_duration_sec"] = 720
        report = validate_script_json(data)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.stats["beats"], 50)
        self.assertEqual(report.stats["total_duration_sec"], 720)
        self.assertEqual(report.stats["cta_duration_sec"], 3)

    def test_broken_json_reports_char_position(self):
        """Like the local 30/11 file that failed at char 24,818."""
        raw = json.dumps(_eleceed_style_script(), ensure_ascii=False)
        truncated = raw[:248].rstrip()  # cut mid-string: invalid JSON
        report = validate_script_json(raw_bytes=truncated, script_name="bad.json")
        self.assertFalse(report.valid)
        self.assertTrue(any("JSON không hợp lệ" in e for e in report.errors))
        self.assertTrue(any("vị trí char" in e for e in report.errors))
        self.assertEqual(
            report.sha256, hashlib.sha256(truncated.encode()).hexdigest()
        )

    def test_beats_count_mismatch(self):
        data = _eleceed_style_script()
        data["beats_count"] = 4
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("beats_count=4" in e for e in report.errors))

    def test_beat_id_gap(self):
        data = _eleceed_style_script()
        data["beats"][1]["id"] = 3
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("ID beat" in e for e in report.errors))

    def test_timing_gap_and_overlap(self):
        gap = _eleceed_style_script()
        gap["beats"][1]["t_start"] = 13  # 1s gap after beat 1 (ends 12)
        gap["beats"][1]["t_end"] = 25
        gap["beats"][2]["t_start"] = 25
        self.assertFalse(validate_script_json(gap).valid)

        overlap = _eleceed_style_script()
        overlap["beats"][1]["t_start"] = 11  # overlaps beat 1 (ends 12)
        self.assertFalse(validate_script_json(overlap).valid)

    def test_first_beat_must_start_at_zero(self):
        data = _eleceed_style_script()
        data["beats"][0]["t_start"] = 2
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("0s" in e for e in report.errors))

    def test_total_duration_mismatch(self):
        data = _eleceed_style_script()
        data["total_duration_sec"] = 30  # beats alone end at 36s
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("Tổng thời lượng" in e for e in report.errors))

        data = _eleceed_style_script()
        data["total_duration_sec"] = 400  # CTA window would be 364s: absurd
        self.assertFalse(validate_script_json(data).valid)

    def test_missing_beat_fields(self):
        for missing in ("narration_display", "narration_tts", "visual_prompt"):
            data = _eleceed_style_script()
            del data["beats"][0][missing]
            report = validate_script_json(data)
            self.assertFalse(report.valid, missing)
            self.assertTrue(
                any(missing in e for e in report.errors), report.errors
            )

    def test_word_count_mismatches(self):
        data = _eleceed_style_script()
        data["word_count_script"] = 999
        self.assertFalse(validate_script_json(data).valid)

        data = _eleceed_style_script()
        data["full_script_tts"] = "chỉ vài từ"
        self.assertFalse(validate_script_json(data).valid)

        data = _eleceed_style_script()
        data["word_count_with_cta"] = 999
        self.assertFalse(validate_script_json(data).valid)

    def test_cta_cue_missing_tts(self):
        data = _eleceed_style_script()
        del data["cta_cue_tts"]
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("cta_cue_tts" in e for e in report.errors))

    def test_cta_cue_dict_missing_fields(self):
        data = _eleceed_style_script()
        data["cta_cue"] = {"t_start": 36, "t_end": 39, "narration_display": "x"}
        del data["cta_cue_display"]
        del data["cta_cue_tts"]
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("cta_cue" in e for e in report.errors))

    def test_tts_rules_empty_value_and_digits(self):
        data = _eleceed_style_script()
        data["tts_rules"] = {"no_raw_digits": True, "voice": ""}
        self.assertFalse(validate_script_json(data).valid)

        data = _eleceed_style_script()
        data["beats"][0]["narration_tts"] = "Năm 2019 có chuyện lạ."
        report = validate_script_json(data)
        self.assertFalse(report.valid)
        self.assertTrue(any("chữ số thô" in e for e in report.errors))

    def test_expect_sha256_mismatch(self):
        path = Path(__file__).resolve().parents[1] / "benchmarks" / "parasite_ep01_script.json"
        report = validate_script_file(path, expect_sha256="0" * 64)
        self.assertFalse(report.valid)
        self.assertTrue(any("SHA-256" in e for e in report.errors))
        good = validate_script_file(path, expect_sha256=sha256_file(path))
        self.assertTrue(good.valid, good.errors)

    def test_expect_beats_and_duration(self):
        path = Path(__file__).resolve().parents[1] / "benchmarks" / "parasite_ep01_script.json"
        self.assertTrue(
            validate_script_file(path, expect_beats=6, expect_duration=60).valid
        )
        self.assertFalse(
            validate_script_file(path, expect_beats=50, expect_duration=720).valid
        )

    def test_short_five_beats_without_cta(self):
        data = _five_beat_short()
        report = validate_script_json(data, expect_beats=5, expect_duration=20)
        self.assertTrue(report.valid, report.errors)
        self.assertFalse(report.stats["cta_present"])
        self.assertEqual(report.warnings, [])

        data["shorts_candidates"] = []
        report = validate_script_json(data)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.warnings, [])

    def test_short_sixth_beat_with_question_fails(self):
        data = _five_beat_short()
        data.update(beats_count=6, duration_sec=24)
        data["beats"].append(_beat(
            6, 20, 24, "Đi đường vòng đắt hơn, hay đào kênh mới rẻ hơn?",
            "Đi đường vòng đắt hơn, hay đào kênh mới rẻ hơn.",
        ))
        report = validate_script_json(data, expect_beats=6, expect_duration=24)
        self.assertFalse(report.valid)
        self.assertTrue(any("beat 6.narration_display: M-22" in e for e in report.errors))

    def test_declared_duration_identifies_short_without_metadata(self):
        for duration, is_short in ((20, True), (60, True), (61, False)):
            for field in ("narration_display", "narration_tts"):
                with self.subTest(duration=duration, field=field):
                    data = {
                        "ep_id": "test_01",
                        "total_duration_sec": duration,
                        "beats": [_beat(1, 0, duration, "Chi phí tăng.", "Chi phí tăng.")],
                    }
                    report = validate_script_json(data)
                    self.assertTrue(report.valid, report.errors)

                    data["beats"][-1][field] = "Bạn chọn bên nào?"
                    report = validate_script_json(data)
                    self.assertEqual(report.valid, not is_short, report.errors)
                    if is_short:
                        self.assertTrue(any(f"beat 1.{field}: M-22" in e for e in report.errors))

    def test_short_cta_questions_fail_in_supported_fields(self):
        question = "Bạn nghĩ sao."
        for fields, error_field in (
            ({"cta": question}, "cta:"),
            ({"cta_text": question}, "cta_text:"),
            ({"cta_tts": question}, "cta_tts:"),
            ({"cta_cue_display": "Xem tập dài.", "cta_cue_tts": question}, "cta_cue_tts:"),
            ({"cta_cue": {"cta_cue_display": question, "cta_cue_tts": "Xem tập dài."}},
             "cta_cue.cta_cue_display:"),
        ):
            with self.subTest(field=error_field):
                data = _five_beat_short()
                data.update(fields)
                report = validate_script_json(data)
                self.assertTrue(any(f"{error_field} M-22" in e for e in report.errors), report.errors)

    def test_short_and_regular_script_allow_non_question_cta(self):
        short = _five_beat_short()
        regular = _eleceed_style_script(n_beats=50)
        for data in (short, regular):
            with self.subTest(ep_id=data.get("ep_id", data.get("episode_id"))):
                text = "Xem tập dài ở liên kết ghim."
                data.update(cta=text, cta_tts=text, cta_cue_display=text, cta_cue_tts=text)
                if "word_count_with_cta" in data:
                    data["word_count_with_cta"] = data["word_count_script"] + count_words(text)
                report = validate_script_json(data)
                self.assertTrue(report.valid, report.errors)
                self.assertTrue(report.stats["cta_present"])

    def test_shorts_candidates_valid_and_optional(self):
        data = _eleceed_style_script()
        # Optional: absent still passes
        self.assertTrue(validate_script_json(data).valid)

        # Valid 2 candidates (beats 1..3 = 36s, beats 1..2 = 24s -> warning on 24s)
        data["shorts_candidates"] = [
            {
                "start_beat": 1,
                "end_beat": 3,
                "hook_title": "SỰ THẬT CHẤN ĐỘNG",
                "cta_text": "Xem trọn tập dài tại link ghim dưới bình luận",
            },
            {
                "start_beat": 1,
                "end_beat": 2,
                "hook_title": "CÚ LẬT KÈO KHÔNG NGỜ",
                "cta_text": "Bấm link tập dài để xem cái kết",
            },
        ]
        report = validate_script_json(data)
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.stats["shorts_candidates_count"], 2)
        self.assertTrue(any("24.0s" in w for w in report.warnings), report.warnings)

    def test_candidate_cta_is_optional_but_cannot_ask_a_question(self):
        data = _eleceed_style_script(n_beats=50)
        candidate = {"start_beat": 1, "end_beat": 3, "hook_title": "Vì sao chi phí tăng?"}
        data["shorts_candidates"] = [candidate]
        self.assertTrue(validate_script_json(data).valid)
        for text in (None, "", "  "):
            candidate["cta_text"] = text
            report = validate_script_json(data)
            self.assertTrue(report.valid, report.errors)
        candidate["cta_text"] = "Bạn chọn đường vòng hay đường tắt？"
        report = validate_script_json(data)
        self.assertIn(
            "shorts_candidates[1].cta_text: M-22 v3.25 cấm câu hỏi ở cuối Short", report.errors,
        )

    def test_shorts_candidates_invalid_cases(self):
        data = _eleceed_style_script()
        data["shorts_candidates"] = "not-a-list"
        self.assertFalse(validate_script_json(data).valid)

        data = _eleceed_style_script()
        data["shorts_candidates"] = [
            {
                "start_beat": 3,
                "end_beat": 1,
                "hook_title": "Hook",
                "cta_text": "CTA",
            }
        ]
        rep = validate_script_json(data)
        self.assertFalse(rep.valid)
        self.assertTrue(any("end_beat" in e for e in rep.errors), rep.errors)

        data = _eleceed_style_script()
        data["shorts_candidates"] = [
            {
                "start_beat": 1,
                "end_beat": 99,
                "hook_title": "",
                "cta_text": 123,
            }
        ]
        rep = validate_script_json(data)
        self.assertFalse(rep.valid)
        self.assertTrue(any("ngoài phạm vi" in e for e in rep.errors), rep.errors)
        self.assertTrue(any("hook_title" in e for e in rep.errors), rep.errors)
        self.assertTrue(any("cta_text" in e for e in rep.errors), rep.errors)


class TestValidateScriptCli(unittest.TestCase):
    def _write(self, td, name, data):
        path = Path(td) / name
        if isinstance(data, str):
            path.write_text(data, encoding="utf-8")
        else:
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_cli_pass_real_eleceed_shape(self):
        """CLI on the real eleceed_12m shape (hub #1513/#1514) exits 0."""
        with tempfile.TemporaryDirectory() as td:
            script = self._write(td, "eleceed.json", _real_eleceed_shape_script())
            report_path = Path(td) / "gate1_report.json"
            rc = main([str(script), "--report", str(report_path),
                       "--expect-beats", "50", "--expect-duration", "720"])
            self.assertEqual(rc, 0)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(report["valid"])
            self.assertTrue(report["stats"]["beat_ids_sequential"])

    def test_cli_pass_writes_gate1_report(self):
        with tempfile.TemporaryDirectory() as td:
            script = self._write(td, "ok.json", _eleceed_style_script())
            report_path = Path(td) / "gate1_report.json"
            rc = main([str(script), "--report", str(report_path)])
            self.assertEqual(rc, 0)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertTrue(report["valid"])
            self.assertEqual(report["sha256"], sha256_file(script))
            self.assertEqual(report["stats"]["beats"], 3)

    def test_cli_five_beat_short_checks_sha_of_raw_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            script = self._write(td, "short.json", json.dumps(_five_beat_short()) + "\n")
            report_path = Path(td) / "gate1_report.json"
            raw = script.read_bytes()
            sha256 = hashlib.sha256(raw).hexdigest()
            args = [str(script), "--report", str(report_path), "--expect-beats", "5",
                    "--expect-duration", "20", "--expect-sha256", sha256]
            self.assertEqual(main(args), 0)
            report = json.loads(report_path.read_text())
            self.assertEqual(report["version"], "1.2.0")
            self.assertEqual(report["sha256"], sha256)

            script.write_bytes(raw[:-1])
            self.assertEqual(main(args), 1)
            report = json.loads(report_path.read_text())
            self.assertEqual(report["sha256"], hashlib.sha256(raw[:-1]).hexdigest())
            self.assertTrue(any("SHA-256 không khớp" in e for e in report["errors"]))

    def test_cli_fail_exit_code_nonzero(self):
        with tempfile.TemporaryDirectory() as td:
            bad = copy.deepcopy(_eleceed_style_script())
            bad["beats_count"] = 99
            script = self._write(td, "bad.json", bad)
            rc = main([str(script), "--report", str(Path(td) / "gate1_report.json")])
            self.assertEqual(rc, 1)
            report = json.loads((Path(td) / "gate1_report.json").read_text())
            self.assertFalse(report["valid"])

    def test_cli_missing_file_exit_code_2(self):
        self.assertEqual(main(["/nonexistent/script.json"]), 2)

    def test_cli_subprocess_on_parasite_fixture(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as td:
            out = subprocess.run(
                [sys.executable, "-m", "movie_life.validate_script_json",
                 str(repo / "benchmarks" / "parasite_ep01_script.json"),
                 "--report", str(Path(td) / "gate1_report.json")],
                cwd=repo,
                env={"PYTHONPATH": str(repo / "src"), "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True,
            )
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
            self.assertIn("Gate 1 PASS", out.stdout)


if __name__ == "__main__":
    unittest.main()
