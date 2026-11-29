"""Lay rendered segments onto a silent timeline at their exact start offsets.

Overlapping audio (from overflow that exceeds even the gap) is mixed rather than ducked or pushed;
collision handling is a deliberate v2 refinement. The hybrid strategy keeps such overlaps rare.
"""

from __future__ import annotations

from pydub import AudioSegment

from .models import Segment

Rendered = list[tuple[Segment, AudioSegment]]


def assemble(
    rendered: Rendered,
    *,
    total_ms: int | None = None,
    sample_rate: int = 24000,
    channels: int = 1,
) -> AudioSegment:
    """Mix rendered segments onto a silent base sized to `total_ms` (or the content extent)."""
    content_end = max((seg.start_ms + len(audio) for seg, audio in rendered), default=0)
    length = max(total_ms or 0, content_end)

    base = AudioSegment.silent(duration=length, frame_rate=sample_rate).set_channels(channels)
    for seg, audio in rendered:
        audio = audio.set_frame_rate(sample_rate).set_channels(channels)
        base = base.overlay(audio, position=max(0, seg.start_ms))
    return base
