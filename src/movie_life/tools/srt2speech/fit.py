"""The fit engine: make synthesized speech land inside a subtitle's time window.

This is the heart of the tool. Each strategy is a different answer to "the speech is longer than
the cue window":

- ``overflow``  : never speed up; let speech run past the window into following silence. Best
                  voice quality, timing can drift on dense subtitles.
- ``hybrid``    : (default) allow natural overflow into the window plus the silent gap before the
                  next segment; only when still too long, speed up, capped at ``max_speedup``.
- ``precise``   : fit to the exact cue window (ignores the gap), speeding up to ``max_speedup``.

Speed-up is achieved by re-synthesizing at a faster rate when the backend reports reliable speed
control, otherwise by deterministic ffmpeg ``atempo`` time-stretching of the natural audio.
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from pydub import AudioSegment

from .models import Segment
from .probe import require_tool
from .tts.base import TTSBackend

STRATEGIES = ("hybrid", "overflow", "precise")


def _atempo_chain(factor: float) -> str:
    """Build an atempo filter chain; a single atempo only accepts 0.5-2.0."""
    parts: list[str] = []
    f = factor
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    parts.append(f"atempo={f:.6f}")
    return ",".join(parts)


def time_stretch(audio: AudioSegment, factor: float) -> AudioSegment:
    """Change tempo by `factor` (>1 faster) without altering pitch, via ffmpeg."""
    if abs(factor - 1.0) < 1e-3:
        return audio
    ffmpeg = require_tool("ffmpeg")
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "in.wav"
        dst = Path(tmp) / "out.wav"
        audio.export(src, format="wav")
        subprocess.run(
            [ffmpeg, "-y", "-i", str(src), "-filter:a", _atempo_chain(factor), str(dst)],
            check=True, capture_output=True,
        )
        return AudioSegment.from_file(dst, format="wav")


def _compress_to(
    backend: TTSBackend,
    segment: Segment,
    natural: AudioSegment,
    target_ms: int,
    *,
    voice: str | None,
    instructions: str | None,
    max_speedup: float,
) -> AudioSegment:
    target_ms = max(1, target_ms)
    if len(natural) <= target_ms:
        return natural
    factor = min(len(natural) / target_ms, max_speedup)
    if factor <= 1.0:
        return natural
    if backend.supports_reliable_speed:
        return backend.synthesize(
            segment.text, voice=voice, speed=factor, instructions=instructions
        )
    return time_stretch(natural, factor)


def fit_segment(
    backend: TTSBackend,
    segment: Segment,
    *,
    voice: str | None = None,
    strategy: str = "hybrid",
    max_speedup: float = 1.15,
    instructions: str | None = None,
) -> AudioSegment:
    """Synthesize `segment` and shape it to its window per `strategy`."""
    if strategy not in STRATEGIES:
        raise ValueError(f"unknown strategy {strategy!r}; choose from {', '.join(STRATEGIES)}")

    natural = backend.synthesize(segment.text, voice=voice, instructions=instructions)
    if strategy == "overflow":
        return natural

    window = segment.duration_ms
    target = window if strategy == "precise" else window + segment.gap_after_ms
    return _compress_to(
        backend, segment, natural, target,
        voice=voice, instructions=instructions, max_speedup=max_speedup,
    )
