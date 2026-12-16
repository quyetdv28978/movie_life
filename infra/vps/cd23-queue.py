#!/usr/bin/env python3
"""Persistent M-04 receipts and detached dispatch for Modal CĐ2+CĐ3."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "src"))
from movie_life.render_queue import ranked_jobs

MIN_FREE = 14 * 1024**3
CONTAINER = "movie-life-m04-cd23"
MODAL_RUNTIME = "/opt/agy-runtime"
MODAL_PY = f"{MODAL_RUNTIME}/.local/share/uv/tools/modal/bin/python"
STAGE = "CĐ2+CĐ3"


def connect(state):
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    db = sqlite3.connect(state / "receipts.sqlite3", timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            task_id INTEGER PRIMARY KEY, ep_id TEXT NOT NULL, sha256 TEXT NOT NULL,
            stage TEXT NOT NULL, script TEXT NOT NULL, command TEXT NOT NULL,
            short INTEGER NOT NULL, duration_sec REAL NOT NULL,
            ready REAL NOT NULL, queued_at REAL NOT NULL, recorded_at REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'queued', start REAL, end REAL,
            pid INTEGER, container TEXT, log TEXT, exit_code INTEGER, error TEXT,
            UNIQUE (ep_id, sha256, stage)
        )
    """)
    return db


def sha_check(path, expected):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"CĐ0 SHA-256 mismatch: {path}")


def jobs(db):
    rows = [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY task_id")]
    ranks = ranked_jobs(rows, time.time())
    for position, row in enumerate(ranks, 1):
        row["position"] = position
    for row in rows:
        row["job_id"] = f"cd23-{row.pop('task_id'):06d}"
        row["short"] = bool(row["short"])
        row.setdefault("position", None)
        for field in ("ready", "queued_at", "recorded_at", "start", "end"):
            if row[field] is not None:
                row[field] = datetime.fromtimestamp(row[field], timezone.utc).isoformat()
    return rows


def start_worker(root, state):
    with (state / "dispatcher.lock").open("a") as lease:
        try:
            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return None
        with (state / "dispatcher.log").open("ab") as log:
            proc = subprocess.Popen(
                [sys.executable, __file__, "--root", str(root), "worker", str(lease.fileno())],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                start_new_session=True, pass_fds=(lease.fileno(),),
            )
        return proc.pid


def docker_command(root, command):
    # The client is inside Hermes, while Docker resolves bind sources on the VPS.
    current = json.loads(subprocess.check_output(
        ["docker", "inspect", os.environ["HOSTNAME"]], text=True, timeout=10,
    ))[0]
    mounts = {m["Destination"]: Path(m["Source"]) for m in current["Mounts"]}
    source_root = mounts["/opt/data"] / root.relative_to("/opt/data")
    runtime = mounts[MODAL_RUNTIME]
    tool = Path(".local/share/uv/tools/modal")
    return [
        "docker", "run", "--rm", "--name", CONTAINER, "--cpus", "2.5",
        "--memory", "4g", "--memory-swap", "5g", "--user", f"{os.getuid()}:{os.getgid()}",
        "--env", f"MODAL_CONFIG_PATH={MODAL_RUNTIME}/.modal.toml",
        "--env", "PYTHONUNBUFFERED=1", "--workdir", str(root),
        "--mount", f"type=bind,src={source_root},dst={root}",
        "--mount", f"type=bind,src={runtime / tool},dst={MODAL_RUNTIME}/{tool},readonly",
        "--mount", f"type=bind,src={runtime / '.modal.toml'},dst={MODAL_RUNTIME}/.modal.toml,readonly",
        "--entrypoint", MODAL_PY, current["Image"], *command,
    ]


def dispatch(root, state, db):
    # FD 9 is provided by run-job.sh. Keep the lock in the Docker client as
    # well, so killing the dispatcher does not let another job start early.
    fcntl.flock(9, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if shutil.disk_usage(root / "work").free <= MIN_FREE:
        return 75
    db.execute("BEGIN IMMEDIATE")
    rows = [dict(row) for row in db.execute("SELECT * FROM jobs WHERE status IN ('queued','running')")]
    active = [row for row in rows if row["status"] == "running"]
    if active:
        containers = subprocess.check_output(
            ["docker", "ps", "-aq", "--filter", f"name=^/{CONTAINER}$"], text=True, timeout=10,
        )
        if containers.strip():
            db.rollback()
            return 75
        db.execute("UPDATE jobs SET status='interrupted', end=?, error=? WHERE status='running'",
                   (time.time(), "Dispatcher stopped before recording exit. Check job log and Modal."))
    ordered = ranked_jobs(rows, time.time())
    if not ordered:
        db.commit()
        return 0
    job = ordered[0]
    job_id = job["task_id"]
    db.execute("UPDATE jobs SET status='running', start=?, container=? WHERE task_id=?",
               (time.time(), CONTAINER, job_id))
    db.commit()
    result, error = 1, None
    try:
        sha_check(Path(job["script"]), job["sha256"])
        command = docker_command(root, json.loads(job["command"]))
        with Path(job["log"]).open("ab") as log:
            if shutil.disk_usage(root / "work").free <= MIN_FREE:
                with db:
                    db.execute("UPDATE jobs SET status='queued', start=NULL, container=NULL WHERE task_id=?", (job_id,))
                return 75
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=log, stderr=log, pass_fds=(9,))
            with db:
                db.execute("UPDATE jobs SET pid=? WHERE task_id=?", (proc.pid, job_id))
            result = proc.wait()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        error = str(exc)
        print(f"cd23-{job_id:06d}: {exc}", flush=True)
    with db:
        db.execute("UPDATE jobs SET status=?, end=?, exit_code=?, error=? WHERE task_id=?",
                   ("failed" if result else "succeeded", time.time(), result, error, job_id))
    return 0


def enqueue(args, root, state, db):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", args.ep_id):
        raise ValueError("Invalid episode ID")
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256):
        raise ValueError("Expected lower-case raw SHA-256")
    if not math.isfinite(args.duration) or args.duration <= 0:
        raise ValueError("Expected a positive duration in seconds")
    now = time.time()
    ready = now
    if args.ready_at:
        timestamp = datetime.fromisoformat(args.ready_at)
        if timestamp.tzinfo is None:
            raise ValueError("--ready-at must include a timezone")
        ready = timestamp.timestamp()
        if ready > now:
            raise ValueError("--ready-at must be in the past")
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT task_id FROM jobs WHERE ep_id=? AND sha256=? AND stage=?",
                              (args.ep_id, args.sha256, STAGE)).fetchone()
        if existing:
            return f"cd23-{existing['task_id']:06d}"
        if shutil.disk_usage(root / "work").free <= MIN_FREE:
            raise ValueError("M-04 disk guard: need >14 GiB available before enqueue")
        script = args.script.resolve(strict=True)
        if not script.is_relative_to(root / "scripts") or script.name != f"{args.ep_id}_script.json":
            raise ValueError("Pass the canonical episode script under scripts/")
        sha_check(script, args.sha256)
        runner = args.runner.resolve(strict=True)
        if not runner.is_relative_to(root) or runner.suffix != ".py":
            raise ValueError("Pass a Python CĐ2/CĐ3 runner under the movie_life workspace")
        task_id = db.execute(
            """INSERT INTO jobs (ep_id,sha256,stage,script,command,short,duration_sec,ready,queued_at,recorded_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (args.ep_id, args.sha256, STAGE, str(script), json.dumps([str(runner), *args.runner_arg]),
             args.kind == "short", args.duration, ready, ready, now),
        ).lastrowid
        job_id = f"cd23-{task_id:06d}"
        db.execute("UPDATE jobs SET log=? WHERE task_id=?", (str(state / f"{job_id}.log"), task_id))
    return job_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO, help="VPS movie_life workspace")
    commands = parser.add_subparsers(dest="action", required=True)
    submit = commands.add_parser("enqueue")
    submit.add_argument("ep_id")
    submit.add_argument("sha256")
    submit.add_argument("--script", required=True, type=Path)
    submit.add_argument("--kind", choices=("short", "long"), required=True)
    submit.add_argument("--duration", required=True, type=float)
    submit.add_argument("--ready-at")
    submit.add_argument("--runner", required=True, type=Path)
    submit.add_argument("--runner-arg", action="append", default=[])
    commands.add_parser("status").add_argument("job_id", nargs="?")
    commands.add_parser("start")
    commands.add_parser("worker").add_argument("lease_fd", type=int)
    commands.add_parser("dispatch")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    state = root / "work" / "_m04_cd23"
    try:
        with connect(state) as db:
            if args.action == "dispatch":
                return dispatch(root, state, db)
            if args.action == "worker":
                os.fstat(args.lease_fd)
                while True:
                    if db.execute("SELECT 1 FROM jobs WHERE status IN ('queued','running') LIMIT 1").fetchone():
                        rc = subprocess.run(["bash", str(HERE / "run-job.sh"), "--dispatch-cd23",
                                             "--root", str(root)]).returncode
                        time.sleep(5 if rc in (0, 75) else 30)
                    else:
                        time.sleep(5)
            if args.action == "start":
                print(json.dumps({"started_pid": start_worker(root, state)}))
                return 0
            selected = args.job_id if args.action == "status" else enqueue(args, root, state, db)
            if args.action == "enqueue":
                start_worker(root, state)
            rows = [row for row in jobs(db) if not selected or row["job_id"] == selected]
            if selected and not rows:
                parser.error(f"Unknown job ID: {selected}")
            print(json.dumps(rows[0] if selected else rows, ensure_ascii=False, indent=2))
            return 0
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as exc:
        parser.exit(1, f"M-04: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
