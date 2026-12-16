"""Ordering shared by the VPS render worker and its clock-based tests."""

from collections.abc import Iterable, Mapping
from typing import Any


LONG_ANTI_STARVATION_MINUTES = 60


def ranked_jobs(
    jobs: Iterable[Mapping[str, Any]], now: float,
) -> list[Mapping[str, Any]]:
    """Order queued jobs by promoted FIFO, Short duration, then long FIFO."""
    def priority(job: Mapping[str, Any]) -> tuple:
        queued_at = job["queued_at"]
        if not job["short"] and now - queued_at >= LONG_ANTI_STARVATION_MINUTES * 60:
            return 0, queued_at, job["task_id"]
        if job["short"]:
            return 1, job["duration_sec"], queued_at, job["task_id"]
        return 2, queued_at, job["task_id"]

    return sorted((job for job in jobs if job["status"] == "queued"), key=priority)


def next_job(
    jobs: Iterable[Mapping[str, Any]], now: float, *, lock_free: bool,
) -> Mapping[str, Any] | None:
    jobs = list(jobs)
    ordered = ranked_jobs(jobs, now)
    if not lock_free or any(job["status"] == "running" for job in jobs):
        return None
    return next(iter(ordered), None)
