from contextlib import redirect_stderr, redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from movie_life import pipeline


EP_ID = "an_xua_test"
FIXTURE = Path(__file__).parent / "fixtures" / "cd1_manifest.json"


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runner = Mock(side_effect=self.write_mp4)
        for attribute, value in (("REPO_ROOT", self.root), ("RUNNERS", {"an_xua": self.runner})):
            patcher = patch.object(pipeline, attribute, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.episode = self.root / "work" / EP_ID
        self.incoming = self.episode / "incoming"
        self.incoming.mkdir(parents=True)
        self.script = self.episode / f"{EP_ID}_script.json"
        self.manifest = self.incoming / "manifest_cd1.json"
        self.output = self.root / "infra" / "vps" / "out" / EP_ID / f"{EP_ID}.mp4"

    @staticmethod
    def write_mp4(script, manifest, output):
        output.write_bytes(b"mock MP4")

    def write_inputs(self):
        script = {
            "ep_id": EP_ID,
            "lane": "an_xua",
            "voice": {"engine": "KorvaTTS", "voice_id": "huu_dat"},
            "beats": [{"beat": 1}, {"id": 42}],
        }
        self.script.write_text(json.dumps(script) + "\n", encoding="utf-8")
        manifest = json.loads(FIXTURE.read_text(encoding="utf-8"))
        manifest["script_sha256"] = hashlib.sha256(self.script.read_bytes()).hexdigest()
        for item, name, data in [
            (manifest["items"][0], "beat01.json", b'{"template": "visual-investigation"}'),
            (manifest["items"][1], "beat02.mp4", b"mock motion clip"),
        ]:
            (self.incoming / name).write_bytes(data)
            item["sha256"] = hashlib.sha256(data).hexdigest()
        self.write_manifest(manifest)
        return manifest

    def write_manifest(self, manifest):
        self.manifest.write_text(json.dumps(manifest), encoding="utf-8")

    def assert_blocked(self, reason):
        with redirect_stderr(StringIO()) as stderr:
            self.assertNotEqual(pipeline.main(["--ep-id", EP_ID]), 0)
        self.assertIn(reason, stderr.getvalue())
        self.runner.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_cli_requires_safe_ep_id(self):
        for args in ([], ["--ep-id", "../outside"]):
            with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as error:
                pipeline.main(args)
            self.assertEqual(error.exception.code, 2)

    def test_missing_script(self):
        self.assert_blocked("Missing script.json")

    def test_script_identity_beats_lane_and_voice(self):
        self.write_inputs()
        original = json.loads(self.script.read_text())
        cases = [
            ({"ep_id": "another_episode"}, "ep_id must match"),
            ({"beats": []}, "non-empty beats"),
            ({"lane": "wowfacts"}, "lane must match"),
            ({"tts_voice": "VieNeu Thanh Bình"}, "does not match the M-11 voice"),
        ]
        for changes, reason in cases:
            with self.subTest(changes=changes):
                self.script.write_text(json.dumps(original | changes))
                self.assert_blocked(reason)

    def test_missing_canonical_manifest_even_with_batch(self):
        self.write_inputs()
        self.manifest.rename(self.incoming / "manifest_cd1_batch_01.json")
        self.assert_blocked("cd1 manifest missing")

    def test_invalid_approval(self):
        for field, value in [
            ("status", "final"),
            ("approved_by", "writer"),
            ("approved_at", "2026-12-10T17:00:00"),
            ("approval_task_id", None),
            ("approval_task_id", True),
        ]:
            with self.subTest(field=field, value=value):
                manifest = self.write_inputs()
                if value is None:
                    manifest.pop(field)
                else:
                    manifest[field] = value
                self.write_manifest(manifest)
                self.assert_blocked(field)

    def test_script_sha256_includes_raw_trailing_newline(self):
        self.write_inputs()
        self.script.write_bytes(self.script.read_bytes().rstrip(b"\n"))
        self.assert_blocked("script SHA-256 mismatch")

    def test_static_asset_rejected_even_with_approved_motion_format(self):
        manifest = self.write_inputs()
        manifest["items"][0] = {"beat_index": 0, "file": "reference.png"}
        (self.incoming / "reference.png").write_bytes(b"mock still image")
        self.write_manifest(manifest)
        self.assert_blocked("still images are blocked")

    def test_motion_file_missing_or_changed(self):
        for name in ("beat01.json", "beat02.mp4"):
            with self.subTest(name=name):
                self.write_inputs()
                asset = self.incoming / name
                asset.unlink()
                self.assert_blocked("missing or empty asset")
                asset.write_bytes(b"changed")
                self.assert_blocked("asset SHA-256 mismatch")

    def test_motion_sidecar_requires_template(self):
        manifest = self.write_inputs()
        payload = b'{"template": " "}'
        (self.incoming / "beat01.json").write_bytes(payload)
        manifest["items"][0]["sha256"] = hashlib.sha256(payload).hexdigest()
        self.write_manifest(manifest)
        self.assert_blocked("requires a non-empty template")

    def test_beat_coverage_missing_and_duplicate(self):
        manifest = self.write_inputs()
        manifest["items"].pop()
        self.write_manifest(manifest)
        self.assert_blocked("missing 1 beat")
        manifest["items"].append(manifest["items"][0])
        self.write_manifest(manifest)
        self.assert_blocked("unexpected or duplicate")

    def test_asset_cannot_escape_incoming(self):
        outside = self.episode / "outside.mp4"
        outside.write_bytes(b"outside")
        shortcut = self.incoming / "shortcut.mp4"
        shortcut.symlink_to(outside)
        for path in ("../outside.mp4", str(outside), shortcut.name):
            with self.subTest(path=path):
                manifest = self.write_inputs()
                manifest["items"][1]["clip"] = path
                self.write_manifest(manifest)
                self.assert_blocked("asset path must stay inside incoming/")

    def test_valid_manifest_with_empty_registry(self):
        self.write_inputs()
        with patch.object(pipeline, "RUNNERS", {}):
            self.assert_blocked("unsupported lane / runner missing: an_xua")

    def test_mock_runner_publishes_mp4_on_success(self):
        self.write_inputs()
        with redirect_stdout(StringIO()) as stdout:
            self.assertEqual(pipeline.main(["--ep-id", EP_ID]), 0)
        self.runner.assert_called_once()
        script, manifest, staging = self.runner.call_args.args
        self.assertEqual((script, manifest), (self.script, self.manifest))
        self.assertNotEqual(staging, self.output)
        self.assertEqual(self.output.read_bytes(), b"mock MP4")
        self.assertEqual(stdout.getvalue().strip(), str(self.output))

    def test_runner_failure_does_not_publish_partial_mp4(self):
        def fail_after_writing(script, manifest, output):
            self.write_mp4(script, manifest, output)
            raise RuntimeError("mock runner failure")

        self.write_inputs()
        self.runner.side_effect = fail_after_writing
        with redirect_stderr(StringIO()) as stderr:
            self.assertEqual(pipeline.main(["--ep-id", EP_ID]), 1)
        self.assertIn("mock runner failure", stderr.getvalue())
        self.assertEqual(list(self.output.parent.iterdir()), [])
