"""Thin episode orchestrator, SQLite job queue, structured log, and per-stage artifacts."""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class StageResult:
    stage: str
    status: str  # ok | skipped | failed
    duration_sec: float
    artifact_path: str | None = None
    summary: dict[str, Any] | None = None
    error: str | None = None


class JobQueue:
    """Minimal SQLite FIFO queue for concurrency=1 episode runs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    episode_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    error TEXT
                )
                """
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def enqueue(self, episode_id: str, payload: dict[str, Any]) -> int:
        now = _utc_now()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO jobs (episode_id, payload_json, status, created_at, updated_at) "
                "VALUES (?, ?, 'pending', ?, ?)",
                (episode_id, json.dumps(payload, ensure_ascii=False), now, now),
            )
            return int(cur.lastrowid)

    def claim_next(self) -> dict[str, Any] | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status = 'pending' ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "UPDATE jobs SET status = 'running', updated_at = ? WHERE id = ?",
                (_utc_now(), row["id"]),
            )
            return {
                "id": row["id"],
                "episode_id": row["episode_id"],
                "payload": json.loads(row["payload_json"]),
            }

    def finish(self, job_id: int, status: str, error: str | None = None) -> None:
        with self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ?, error = ? WHERE id = ?",
                (status, _utc_now(), error, job_id),
            )

    def list_jobs(self) -> list[dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM jobs ORDER BY id ASC").fetchall()
            return [dict(r) for r in rows]


class EpisodeOrchestrator:
    """Runs ordered pipeline stages and persists JSON artifacts + JSONL logs per episode."""

    def __init__(self, artifacts_root: Path) -> None:
        self.artifacts_root = Path(artifacts_root)
        self.artifacts_root.mkdir(parents=True, exist_ok=True)
        self.logger = logging.getLogger("movie_life.orchestrator")

    def run_episode(
        self,
        episode_id: str,
        stages: list[tuple[str, Callable[[Path, dict[str, Any]], dict[str, Any]]]],
        context: dict[str, Any] | None = None,
    ) -> list[StageResult]:
        ep_dir = self.artifacts_root / episode_id
        ep_dir.mkdir(parents=True, exist_ok=True)
        log_file = ep_dir / "pipeline.jsonl"
        ctx: dict[str, Any] = dict(context or {})
        results: list[StageResult] = []

        for stage_name, fn in stages:
            stage_dir = ep_dir / stage_name
            stage_dir.mkdir(parents=True, exist_ok=True)
            t0 = time.monotonic()
            try:
                summary = fn(stage_dir, ctx) or {}
                dur = round(time.monotonic() - t0, 3)
                artifact_file = stage_dir / "result.json"
                artifact_file.write_text(
                    json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                ctx[stage_name] = summary
                res = StageResult(
                    stage=stage_name,
                    status="ok",
                    duration_sec=dur,
                    artifact_path=str(artifact_file),
                    summary=summary,
                )
            except Exception as exc:  # noqa: BLE001 - record stage failure cleanly
                dur = round(time.monotonic() - t0, 3)
                res = StageResult(
                    stage=stage_name,
                    status="failed",
                    duration_sec=dur,
                    error=f"{type(exc).__name__}: {exc}",
                )
                self._append_log(log_file, episode_id, res)
                results.append(res)
                break

            self._append_log(log_file, episode_id, res)
            results.append(res)

        manifest = {
            "episode_id": episode_id,
            "finished_at": _utc_now(),
            "stages": [res.__dict__ for res in results],
        }
        (ep_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return results

    @staticmethod
    def _append_log(log_file: Path, episode_id: str, res: StageResult) -> None:
        entry = {
            "ts": _utc_now(),
            "episode_id": episode_id,
            "stage": res.stage,
            "status": res.status,
            "duration_sec": res.duration_sec,
            "artifact_path": res.artifact_path,
            "error": res.error,
        }
        with log_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
