"""Tests for hub task #5623: character glossary validator (extends M-09).

Covers: a passing table, duplicate canonical names, alias collisions,
missing required fields, unknown M-11 voice (warning only), cross-episode
address/voice consistency, M-09 coverage, and wrong_forms in narration
(errors name the beat and the character).
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.character_glossary import (  # noqa: E402
    check_script_character_usage,
    validate_character_glossary,
    validate_glossary_across_episodes,
)


def _char(name: str, **over: object) -> dict:
    entry = {
        "name": name,
        "address": "chàng",
        "voice": "huu_dat",
        "aliases": [],
        "wrong_forms": [],
        "type": "nhân vật",
    }
    entry.update(over)
    return entry


def _script(**over: object) -> dict:
    script = {
        "ep_id": "an_xua_tap1",
        "proper_names_for_pronunciation_glossary": [
            {"name": "Trần Quốc Chẩn", "type": "nhân vật", "tts": "Trần Quốc Chẩn"},
            {"name": "Trần Nhân Tông", "type": "nhân vật", "tts": "Trần Nhân Tông"},
        ],
        "beats": [
            {
                "beat": 1,
                "narration_display": "Trần Quốc Chẩn lặng nhìn vua cha Trần Nhân Tông.",
                "narration_tts": "Trần Quốc Chẩn lặng nhìn vua cha Trần Nhân Tông.",
            },
            {
                "beat": 2,
                "narration_display": "Quốc Chẩn bước vào chùa.",
                "narration_tts": "Quốc Chẩn bước vào chùa.",
            },
        ],
    }
    script.update(over)
    return script


class TestCharacterGlossary(unittest.TestCase):
    def test_valid_table_passes(self) -> None:
        report = validate_character_glossary(
            [_char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"]), _char("Trần Nhân Tông", address="vua cha")]
        )
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(report.characters_checked, 2)

    def test_duplicate_canonical_name_fails(self) -> None:
        report = validate_character_glossary([_char("Trần Quốc Chẩn"), _char("trần quốc chẩn")])
        self.assertFalse(report.ok)
        self.assertTrue(any("trùng tên chuẩn" in e for e in report.errors), report.errors)

    def test_alias_collides_with_canonical_name_fails(self) -> None:
        report = validate_character_glossary(
            [_char("Trần Quốc Chẩn", aliases=["Trần Nhân Tông"]), _char("Trần Nhân Tông")]
        )
        self.assertFalse(report.ok)
        self.assertTrue(
            any("Trần Nhân Tông" in e and "Trần Quốc Chẩn" in e for e in report.errors),
            report.errors,
        )

    def test_alias_shared_by_two_characters_fails(self) -> None:
        report = validate_character_glossary(
            [_char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"]), _char("Trần Nhân Tông", aliases=["Quốc Chẩn"])]
        )
        self.assertFalse(report.ok)
        self.assertTrue(any("chỉ thuộc về một nhân vật" in e for e in report.errors), report.errors)

    def test_missing_required_field_fails(self) -> None:
        entry = _char("Trần Quốc Chẩn")
        del entry["address"]
        report = validate_character_glossary([entry])
        self.assertFalse(report.ok)
        self.assertTrue(any("thiếu trường bắt buộc 'address'" in e for e in report.errors), report.errors)

    def test_unknown_voice_warns_but_passes(self) -> None:
        """A voice outside the M-11 matrix only warns — new voices are a
        TechLead decision, not a validator error."""
        report = validate_character_glossary([_char("Trần Quốc Chẩn", voice="giong_moi")])
        self.assertTrue(report.ok, report.errors)
        self.assertTrue(any("M-11" in w for w in report.warnings), report.warnings)

    def test_cross_episode_voice_mismatch_fails(self) -> None:
        report = validate_glossary_across_episodes(
            {
                "tap1": [_char("Trần Quốc Chẩn", voice="huu_dat")],
                "tap2": [_char("Trần Quốc Chẩn", voice="Thanh Bình")],
            }
        )
        self.assertFalse(report.ok)
        self.assertTrue(
            any("giọng lệch xuyên tập" in e and "Trần Quốc Chẩn" in e for e in report.errors),
            report.errors,
        )

    def test_cross_episode_address_mismatch_fails(self) -> None:
        report = validate_glossary_across_episodes(
            {
                "tap1": [_char("Trần Quốc Chẩn", address="chàng")],
                "tap2": [_char("Trần Quốc Chẩn", address="ông")],
            }
        )
        self.assertFalse(report.ok)
        self.assertTrue(any("xưng hô lệch xuyên tập" in e for e in report.errors), report.errors)

    def test_cross_episode_consistent_passes(self) -> None:
        report = validate_glossary_across_episodes(
            {
                "tap1": [_char("Trần Quốc Chẩn")],
                "tap2": [_char("Trần Quốc Chẩn"), _char("Trần Nhân Tông", address="vua cha")],
            }
        )
        self.assertTrue(report.ok, report.errors)

    def test_script_usage_passes(self) -> None:
        entries = [
            _char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"]),
            _char("Trần Nhân Tông", address="vua cha"),
        ]
        report = check_script_character_usage(entries, _script())
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(sorted(report.characters_mentioned), ["Trần Nhân Tông", "Trần Quốc Chẩn"])

    def test_m09_character_missing_from_table_fails(self) -> None:
        entries = [_char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"])]
        report = check_script_character_usage(entries, _script())
        self.assertFalse(report.ok)
        self.assertTrue(
            any("Trần Nhân Tông" in e and "thiếu trong bảng nhân vật" in e for e in report.errors),
            report.errors,
        )

    def test_wrong_form_in_narration_fails_with_beat(self) -> None:
        entries = [
            _char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"], wrong_forms=["Quốc Chấn"]),
            _char("Trần Nhân Tông", address="vua cha"),
        ]
        script = _script(
            beats=[
                {
                    "beat": 3,
                    "narration_display": "Quốc Chấn quỳ xuống.",
                    "narration_tts": "Quốc Chấn quỳ xuống.",
                }
            ]
        )
        report = check_script_character_usage(entries, script)
        self.assertFalse(report.ok)
        self.assertTrue(
            any("beat 3" in e and "Quốc Chấn" in e and "Trần Quốc Chẩn" in e for e in report.errors),
            report.errors,
        )

    def test_unused_character_warns(self) -> None:
        entries = [
            _char("Trần Quốc Chẩn", aliases=["Quốc Chẩn"]),
            _char("Trần Nhân Tông", address="vua cha"),
            _char("Lê Văn Duyệt", address="ông"),
        ]
        script = _script(
            proper_names_for_pronunciation_glossary=[
                {"name": "Trần Quốc Chẩn", "type": "nhân vật"},
                {"name": "Trần Nhân Tông", "type": "nhân vật"},
                {"name": "Lê Văn Duyệt", "type": "nhân vật"},
            ]
        )
        report = check_script_character_usage(entries, script)
        self.assertTrue(report.ok, report.errors)
        self.assertTrue(any("Lê Văn Duyệt" in w and "không được nhắc tới" in w for w in report.warnings))

    def test_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            good = Path(td) / "good.json"
            good.write_text(
                json.dumps({"episode_id": "tap1", "characters": [_char("Trần Quốc Chẩn")]}, ensure_ascii=False),
                encoding="utf-8",
            )
            bad = Path(td) / "bad.json"
            bad.write_text(
                json.dumps(
                    {"episode_id": "tap1", "characters": [_char("Trần Quốc Chẩn"), _char("Trần Quốc Chẩn")]},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
            full_env = {**__import__("os").environ, **env}
            ok = subprocess.run(
                [sys.executable, "-m", "movie_life.character_glossary", str(good)],
                capture_output=True, text=True, env=full_env,
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("PASS", ok.stdout)
            fail = subprocess.run(
                [sys.executable, "-m", "movie_life.character_glossary", str(bad)],
                capture_output=True, text=True, env=full_env,
            )
            self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
            self.assertIn("FAIL", fail.stdout)


if __name__ == "__main__":
    unittest.main()
