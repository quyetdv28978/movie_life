"""Thin wrapper around vendored ffmpeg-skill check.py (v4.26.1).

Call after :func:`movie_life.render.self_review_render` as the delivery
gate: fast mode by default (no ``--content``, ~1-2 s); pass ``content=True``
for the final pre-release check (adds black/frozen/silence/dropout/flash
rows from extra decode passes).

Usage — CLI kept exactly as upstream::

    check.py <mp4> --platform youtube|reels [--content]

Usage — from Python::

    from movie_life.tools.ffmpeg_skill import check_delivery
    report = check_delivery(mp4_path)                      # fast, youtube
    report = check_delivery(mp4_path, platform="reels", content=True)  # final

``report["status"]`` is ``"pass"`` when check.py reports zero FAIL rows
(WARN rows, e.g. the missing subtitle-track note for burned-in ASS, do not
fail a delivery), ``"fail"`` otherwise, ``"error"`` when check.py itself
could not run or its JSON could not be parsed. The full upstream JSON
document is kept under ``report["check"]``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
CHECK_PY = _HERE / "check.py"

# Platforms movie_life delivers to; check.py accepts more, but keep the
# wrapper's surface to what the pipeline actually uses.
PLATFORMS = ("youtube", "reels")


def check_delivery(
    mp4_path: Path | str,
    platform: str = "youtube",
    content: bool = False,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """Run vendored check.py on *mp4_path* and return a structured report."""
    mp4_path = Path(mp4_path)
    cmd = [sys.executable, str(CHECK_PY), str(mp4_path), "--platform", platform, "--json"]
    if content:
        cmd.append("--content")
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(_HERE),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "status": "error",
            "mp4": str(mp4_path),
            "platform": platform,
            "content": content,
            "error": f"{type(exc).__name__}: {exc}",
        }
    try:
        doc = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {
            "status": "error",
            "mp4": str(mp4_path),
            "platform": platform,
            "content": content,
            "returncode": proc.returncode,
            "stdout": proc.stdout,
            "stderr": proc.stderr[-2000:],
        }
    checks = doc.get("checks", []) or []
    failed = [c for c in checks if c.get("status") == "FAIL"]
    by_name = {c.get("check"): c for c in checks}
    return {
        "status": "pass" if not failed else "fail",
        "mp4": str(mp4_path),
        "platform": platform,
        "content": content,
        "returncode": proc.returncode,
        "failed": failed,
        "warnings": [c for c in checks if c.get("status") == "WARN"],
        "loudness": (by_name.get("loudness") or {}).get("value"),
        "true_peak": (by_name.get("true peak") or {}).get("value"),
        "checks": checks,
        "check": doc,
    }


def review_with_check(
    mp4_path: Path | str,
    expected_resolution: str,
    platform: str = "youtube",
    content: bool = False,
    **review_kwargs: Any,
) -> dict[str, Any]:
    """Run :func:`movie_life.render.self_review_render`, then the check.py gate.

    Returns ``{"self_review": ..., "delivery_check": ...}``; raises exactly
    like ``self_review_render`` does when the self-review fails (unless the
    caller passes ``fail_on_error=False`` through).
    """
    from movie_life.render import self_review_render

    review = self_review_render(mp4_path, expected_resolution, **review_kwargs)
    return {
        "self_review": review,
        "delivery_check": check_delivery(mp4_path, platform=platform, content=content),
    }
