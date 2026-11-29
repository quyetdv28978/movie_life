"""Merge cues into sentence-sized synthesis segments.

SRT often splits one sentence across several cues. Synthesizing each cue independently produces
choppy prosody, so we merge consecutive cues into a single segment unless they are separated by a
real pause or the earlier cue ends a sentence. The merged segment's window spans the union of its
cues; per-cue timing is intentionally collapsed into one target window.
"""

from __future__ import annotations

import re

from .models import Cue, Segment

_SENTENCE_END_RE = re.compile(r"[.!?…][\"')\]]?\s*$")


def _make_segment(buf: list[Cue]) -> Segment:
    return Segment(
        text=" ".join(c.text for c in buf),
        start_ms=buf[0].start_ms,
        end_ms=buf[-1].end_ms,
        cues=list(buf),
    )


def _assign_gaps(segments: list[Segment]) -> list[Segment]:
    for i, seg in enumerate(segments):
        nxt = segments[i + 1] if i + 1 < len(segments) else None
        seg.gap_after_ms = max(0, nxt.start_ms - seg.end_ms) if nxt else 0
    return segments


def merge_cues(cues: list[Cue], merge_threshold_ms: int = 250) -> list[Segment]:
    """Group cues into segments, splitting on pauses or sentence boundaries."""
    segments: list[Segment] = []
    buf: list[Cue] = []
    for cue in cues:
        if buf:
            prev = buf[-1]
            gap = cue.start_ms - prev.end_ms
            if gap > merge_threshold_ms or _SENTENCE_END_RE.search(prev.text):
                segments.append(_make_segment(buf))
                buf = []
        buf.append(cue)
    if buf:
        segments.append(_make_segment(buf))

    return _assign_gaps(segments)


def explode_cues(cues: list[Cue]) -> list[Segment]:
    """One segment per cue, with gap_after_ms computed as in `merge_cues`."""
    return _assign_gaps([_make_segment([cue]) for cue in cues])
