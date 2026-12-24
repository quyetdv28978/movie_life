"""Smoke tests for the lean movie-studio upgrade (PR #16167)."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from movie_life import fact_ledger, title_linter, vieneu_rust_adapter


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestVieNeuRustAdapter(unittest.TestCase):
    def test_m11_channel_presets_preserved(self) -> None:
        self.assertEqual(vieneu_rust_adapter.resolve_vieneu_rust_voice(lane="ky_an_chau_a"), "thanh_binh")
        self.assertEqual(vieneu_rust_adapter.resolve_vieneu_rust_voice(lane="moxe"), "hai_dang")
        self.assertEqual(vieneu_rust_adapter.resolve_vieneu_rust_voice(lane="wowfacts"), "hai_dang")

    def test_m11_blocks_non_vieneu_lanes_and_legacy_voices(self) -> None:
        with self.assertRaises(ValueError):
            vieneu_rust_adapter.resolve_vieneu_rust_voice(lane="an_xua")
        with self.assertRaises(ValueError):
            vieneu_rust_adapter.resolve_vieneu_rust_voice(lane="dia_kinh_te")
        with self.assertRaises(ValueError):
            vieneu_rust_adapter.resolve_vieneu_rust_voice(voice="Binh")

    def test_synthesize_smoke_real_or_mocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_wav = Path(tmpdir) / "smoke.wav"
            if vieneu_rust_adapter.is_vieneu_rust_available():
                res = vieneu_rust_adapter.synthesize(
                    "Kính nứt toác, sao điện thoại vẫn nhận cú vuốt?",
                    out_wav,
                    lane="moxe",
                    speed=1.04,
                )
                self.assertEqual(res["voice"], "hai_dang")
                self.assertTrue(out_wav.is_file())
                self.assertEqual(out_wav.read_bytes()[:4], b"RIFF")
                self.assertGreater(res["bytes"], 1000)
            else:
                def fake_run(cmd, **_kwargs):
                    out_idx = cmd.index("-o") + 1
                    Path(cmd[out_idx]).write_bytes(b"RIFF" + b"\x00" * 100)
                    return mock.Mock(returncode=0, stdout="", stderr="")

                with (
                    mock.patch.object(
                        vieneu_rust_adapter,
                        "find_vieneu_binary",
                        return_value=(Path("/bin/vieneu"), Path("/opt/vieneu")),
                    ),
                    mock.patch("subprocess.run", side_effect=fake_run),
                ):
                    res = vieneu_rust_adapter.synthesize("Xin chào.", out_wav, lane="moxe")
                    self.assertEqual(res["voice"], "hai_dang")
                    self.assertTrue(out_wav.is_file())


class TestFactLedger(unittest.TestCase):
    def test_valid_and_invalid_ledger(self) -> None:
        sources = [
            {
                "id": "s-0001",
                "title": "NASA Space Place",
                "url": "https://spaceplace.nasa.gov/blue-sky/en/",
                "publisher": "NASA",
                "accessed": "2026-12-24",
            }
        ]
        facts = [
            {
                "id": "f-0001",
                "claim": "Blue light scatters more than red light",
                "status": "verified",
                "sources": ["s-0001"],
                "checkedAt": "2026-12-24",
            },
            {
                "id": "f-0002",
                "claim": "Unchecked claim",
                "status": "unverified",
                "sources": [],
                "checkedAt": "2026-12-24",
            },
        ]
        ok_res = fact_ledger.validate_ledger(facts, sources, cited_fact_ids=["f-0001"])
        self.assertTrue(ok_res["ok"], ok_res["errors"])

        bad_res = fact_ledger.validate_ledger(facts, sources, cited_fact_ids=["f-0002"])
        self.assertFalse(bad_res["ok"])
        self.assertTrue(any("unverified" in err for err in bad_res["errors"]))


class TestHooksAndTitleLinter(unittest.TestCase):
    def test_21_hooks_loaded_and_vi_question_classified(self) -> None:
        hooks = title_linter.load_hooks()
        self.assertEqual(len(hooks), 21)

        scored = title_linter.score_hook("Kính nứt toác, sao điện thoại vẫn nhận cú vuốt?", hooks=hooks)
        self.assertEqual(scored["formula"], "The Question")
        self.assertGreater(scored["verdict"], 40)

    def test_title_linter_detects_thumbnail_duplicate(self) -> None:
        clean = title_linter.check_title("Vì sao kính nứt vẫn nhận 100% cú vuốt?", thumb="HỎNG LỚP NÀO?")
        self.assertFalse(any(k == "duplicate" for k, _ in clean["issues"]))

        dup = title_linter.check_title("Vì sao kính nứt vẫn nhận cú vuốt?", thumb="KÍNH NỨT")
        self.assertTrue(any(k == "duplicate" for k, _ in dup["issues"]))


class TestShortsKitDocsAndFlows(unittest.TestCase):
    def test_20_flows_and_soul_present(self) -> None:
        flows_dir = REPO_ROOT / "docs" / "flows"
        flow_files = sorted(p.name for p in flows_dir.glob("[A-T]-*.md"))
        self.assertEqual(len(flow_files), 20)
        self.assertTrue((REPO_ROOT / "docs" / "shorts_kit" / "SOUL.md").is_file())
        self.assertTrue((REPO_ROOT / "docs" / "facts" / "README.md").is_file())


if __name__ == "__main__":
    unittest.main()
