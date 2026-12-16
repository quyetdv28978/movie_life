import argparse
import hashlib
import importlib.util
import os
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "infra/vps/cd23-queue.py"
SPEC = importlib.util.spec_from_file_location("cd23_queue", SCRIPT)
QUEUE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(QUEUE)


class CD23QueueTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = self.root / "work/_m04_cd23"
        self.db = QUEUE.connect(self.state)
        self.addCleanup(self.db.close)
        self.runner = self.root / "runner.py"
        self.runner.write_text("pass\n")

    def args(self, name, *, short=False, duration=600, ready=None):
        script = self.root / "scripts" / f"{name}_script.json"
        script.parent.mkdir(exist_ok=True)
        script.write_bytes(b"{}\n")
        return argparse.Namespace(
            ep_id=name, sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
            script=script, kind="short" if short else "long", duration=duration,
            ready_at=ready, runner=self.runner, runner_arg=[],
        )

    @patch.object(QUEUE, "MIN_FREE", 0)
    def test_durable_idempotency_and_positions(self):
        later = self.args("later", ready="2020-01-01T00:01:00+00:00")
        earlier = self.args("earlier", ready="2020-01-01T00:00:00+00:00")
        small = self.args("small", short=True, duration=30)
        large = self.args("large", short=True, duration=60)
        for args in (later, earlier, large, small):
            QUEUE.enqueue(args, self.root, self.state, self.db)
        with sqlite3.connect(self.state / "receipts.sqlite3") as persisted:
            persisted.row_factory = sqlite3.Row
            rows = sorted(QUEUE.jobs(persisted), key=lambda row: row["position"])
        self.assertEqual([r["ep_id"] for r in rows], ["earlier", "later", "small", "large"])
        self.assertEqual(rows[0]["queued_at"], "2020-01-01T00:00:00+00:00")
        self.assertEqual(QUEUE.enqueue(earlier, self.root, self.state, self.db), rows[0]["job_id"])
        self.assertEqual(len(QUEUE.jobs(self.db)), 4)

    def test_disk_gate_rejects_new_production_receipt(self):
        with patch.object(QUEUE, "MIN_FREE", 10**18):
            with self.assertRaisesRegex(ValueError, "disk guard"):
                QUEUE.enqueue(self.args("low_disk"), self.root, self.state, self.db)
        self.assertEqual(QUEUE.jobs(self.db), [])

    @patch.object(QUEUE, "MIN_FREE", 0)
    def test_dispatch_records_child_exit_and_refuses_sha_drift(self):
        args = self.args("good")
        QUEUE.enqueue(args, self.root, self.state, self.db)
        stale = self.args("stale")
        QUEUE.enqueue(stale, self.root, self.state, self.db)
        stale.script.write_bytes(b"{}")
        original_popen = subprocess.Popen

        def smoke_popen(*args, **kwargs):
            kwargs.pop("pass_fds")
            return original_popen(*args, **kwargs)

        with patch.object(QUEUE.fcntl, "flock"), patch.object(
            QUEUE, "docker_command", return_value=["/bin/sh", "-c", "echo smoke; exit 7"]
        ) as command, patch.object(QUEUE.subprocess, "Popen", side_effect=smoke_popen):
            self.assertEqual(QUEUE.dispatch(self.root, self.state, self.db), 0)
            self.assertEqual(QUEUE.dispatch(self.root, self.state, self.db), 0)
            command.assert_called_once()
        good, bad = QUEUE.jobs(self.db)
        self.assertEqual((good["status"], good["exit_code"]), ("failed", 7))
        self.assertIsNotNone(good["pid"])
        self.assertIsNotNone(good["start"])
        self.assertIsNotNone(good["end"])
        self.assertIn("smoke", Path(good["log"]).read_text())
        self.assertIn("SHA-256 mismatch", bad["error"])
        self.assertIsNone(bad["pid"])

    def test_shell_route_reuses_the_heavy_lock(self):
        lock = self.root / "heavy.lock"
        env = {**os.environ, "MOVIE_LIFE_LOCK": str(lock)}
        with lock.open("a") as handle:
            QUEUE.fcntl.flock(handle, QUEUE.fcntl.LOCK_EX)
            result = subprocess.run(
                ["bash", str(SCRIPT.with_name("run-job.sh")), "--dispatch-cd23", "--root", str(self.root)],
                env=env, timeout=5,
            )
        self.assertEqual(result.returncode, 75)


if __name__ == "__main__":
    unittest.main()
