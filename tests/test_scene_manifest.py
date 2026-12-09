"""Tests for hub task #5623: scene -> asset/still manifest validator (M-10).

Covers: a passing manifest (sibling provenance + index provenance),
duplicate scene_id, missing asset file, missing provenance, invalid
ref_group, and empty scenes. CLI exit codes are checked end-to-end.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.scene_manifest import (  # noqa: E402
    VALID_REF_GROUPS,
    validate_scene_manifest,
)


def _manifest(*scenes: dict) -> dict:
    return {"episode_id": "test_ep", "version": "1.0.0", "scenes": list(scenes)}


def _scene(sid: int, **over: object) -> dict:
    scene = {
        "scene_id": sid,
        "beat": sid,
        "ref_group": "NV",
        "asset": f"ref_media/asset_{sid:02d}.png",
        "still": f"ref_media/still_{sid:02d}.png",
    }
    scene.update(over)
    return scene


class TestSceneManifest(unittest.TestCase):
    def _episode_dir(self, td: Path, with_index: bool = False) -> Path:
        """Create ref_media/ with 2 assets + stills + sibling provenance."""
        ref = td / "ref_media"
        ref.mkdir(parents=True)
        for sid in (1, 2):
            asset = ref / f"asset_{sid:02d}.png"
            asset.write_bytes(b"\x89PNG\r\n\x1a\nfake")
            (ref / f"still_{sid:02d}.png").write_bytes(b"\x89PNG\r\n\x1a\nfake")
            if not (with_index and sid == 2):
                (ref / f"asset_{sid:02d}.png.provenance.json").write_text(
                    json.dumps({"source_url": "https://example.invalid/x.png", "license": "CC0"}),
                    encoding="utf-8",
                )
        if with_index:
            (ref / ".provenance.json").write_text(
                json.dumps([{"file": "asset_02.png", "source_url": "https://example.invalid/y.png"}]),
                encoding="utf-8",
            )
        return td

    def test_valid_manifest_passes(self) -> None:
        """Happy case: 2 scenes, files exist, sibling provenance present."""
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            report = validate_scene_manifest(_manifest(_scene(1), _scene(2)), base_dir=base)
            self.assertTrue(report.ok, report.errors)
            self.assertEqual(report.errors, [])
            self.assertEqual(report.scenes_checked, 2)
            self.assertEqual(report.assets_checked, 4)

    def test_provenance_index_covers_asset(self) -> None:
        """An asset listed in ref_media/.provenance.json passes without a
        sibling .provenance.json file (M-10 index form)."""
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td), with_index=True)
            report = validate_scene_manifest(_manifest(_scene(2)), base_dir=base)
            self.assertTrue(report.ok, report.errors)

    def test_duplicate_scene_id_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            report = validate_scene_manifest(_manifest(_scene(1), _scene(1)), base_dir=base)
            self.assertFalse(report.ok)
            self.assertTrue(any("trùng scene_id" in e and "cảnh 1" in e for e in report.errors), report.errors)

    def test_missing_asset_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            report = validate_scene_manifest(
                _manifest(_scene(1), _scene(3, asset="ref_media/nope.png")),
                base_dir=base,
            )
            self.assertFalse(report.ok)
            self.assertTrue(any("thiếu file asset" in e and "cảnh 3" in e for e in report.errors), report.errors)

    def test_missing_provenance_fails(self) -> None:
        """Asset file exists but neither sibling nor index provenance."""
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            ref = base / "ref_media"
            ref.mkdir()
            (ref / "asset_01.png").write_bytes(b"fake")
            report = validate_scene_manifest(_manifest(_scene(1, still=None)), base_dir=base)
            self.assertFalse(report.ok)
            self.assertTrue(any("thiếu provenance" in e and "cảnh 1" in e for e in report.errors), report.errors)

    def test_invalid_ref_group_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            report = validate_scene_manifest(
                _manifest(_scene(1, ref_group="XX")), base_dir=base
            )
            self.assertFalse(report.ok)
            self.assertTrue(any("ref_group" in e for e in report.errors), report.errors)
            self.assertIn("XX", report.errors[0])

    def test_empty_scenes_fails(self) -> None:
        report = validate_scene_manifest({"episode_id": "x", "scenes": []})
        self.assertFalse(report.ok)
        self.assertTrue(any("scenes" in e for e in report.errors))

    def test_missing_group_warns_but_passes(self) -> None:
        """ref_group is a classification label: missing only warns."""
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            scene = _scene(1)
            del scene["ref_group"]
            report = validate_scene_manifest(_manifest(scene), base_dir=base)
            self.assertTrue(report.ok, report.errors)
            self.assertTrue(any("ref_group" in w for w in report.warnings))

    def test_cli_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = self._episode_dir(Path(td))
            good = base / "manifest.json"
            good.write_text(json.dumps(_manifest(_scene(1), _scene(2)), ensure_ascii=False), encoding="utf-8")
            bad = base / "bad.json"
            bad.write_text(json.dumps(_manifest(_scene(1), _scene(1)), ensure_ascii=False), encoding="utf-8")
            env = {"PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
            ok = subprocess.run(
                [sys.executable, "-m", "movie_life.scene_manifest", str(good), "--base-dir", str(base)],
                capture_output=True, text=True, env={**__import__("os").environ, **env},
            )
            self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
            self.assertIn("PASS", ok.stdout)
            fail = subprocess.run(
                [sys.executable, "-m", "movie_life.scene_manifest", str(bad), "--base-dir", str(base)],
                capture_output=True, text=True, env={**__import__("os").environ, **env},
            )
            self.assertEqual(fail.returncode, 1, fail.stdout + fail.stderr)
            self.assertIn("FAIL", fail.stdout)


if __name__ == "__main__":
    unittest.main()
