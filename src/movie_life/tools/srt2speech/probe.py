"""Thin ffprobe wrapper for media duration."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path


def require_tool(tool: str) -> str:
    path = shutil.which(tool)
    if path is None:
        raise RuntimeError(f"{tool} not found on PATH; install ffmpeg")
    return path


def media_duration_ms(path: str | Path) -> int:
    """Return the container duration in milliseconds via ffprobe."""
    ffprobe = require_tool("ffprobe")
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    )
    duration = json.loads(out.stdout)["format"]["duration"]
    return int(float(duration) * 1000)
