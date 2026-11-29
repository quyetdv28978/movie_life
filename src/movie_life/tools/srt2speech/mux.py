"""Mux a generated audio track into a video with ffmpeg.

- ``replace`` : drop any existing audio and use the generated track (restore/narrate use cases).
- ``mix``     : blend the generated track over the existing audio (audio-description use case;
                requires the source to already have an audio stream).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .probe import require_tool

MODES = ("replace", "mix")


def mux(
    video: str | Path,
    audio: str | Path,
    out: str | Path,
    *,
    mode: str = "replace",
) -> None:
    if mode not in MODES:
        raise ValueError(f"unknown mux mode {mode!r}; choose from {', '.join(MODES)}")
    ffmpeg = require_tool("ffmpeg")
    video, audio, out = str(video), str(audio), str(out)

    if mode == "replace":
        cmd = [
            ffmpeg, "-y", "-i", video, "-i", audio,
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-shortest", out,
        ]
    else:
        cmd = [
            ffmpeg, "-y", "-i", video, "-i", audio,
            "-filter_complex", "[0:a][1:a]amix=inputs=2:duration=first[a]",
            "-map", "0:v:0", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", out,
        ]
    subprocess.run(cmd, check=True, capture_output=True)
