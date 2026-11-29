"""Orchestrates parse -> filter -> segment -> fit -> assemble into a single audio track."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from pydub import AudioSegment

from .assemble import Rendered, assemble
from .filters import apply_mode
from .fit import fit_segment
from .models import Segment
from .parse import load_subtitles
from .segment import explode_cues, merge_cues
from .tts.base import TTSBackend

ProgressFn = Callable[[int, int], None]


def _synthesize_segment(
    backend: TTSBackend,
    seg,
    *,
    chunk_audio: str,
    voice: str | None,
    strategy: str,
    max_speedup: float,
    instructions: str | None,
) -> AudioSegment:
    if chunk_audio == "raw":
        return backend.synthesize(seg.text, voice=voice, instructions=instructions)
    return fit_segment(
        backend, seg,
        voice=voice, strategy=strategy, max_speedup=max_speedup, instructions=instructions,
    )


def render_segments(
    subtitles: str | Path,
    backend: TTSBackend,
    *,
    mode: str = "all",
    strategy: str = "hybrid",
    max_speedup: float = 1.15,
    merge_threshold_ms: int = 250,
    voice: str | None = None,
    instructions: str | None = None,
    chunk_by: str = "segment",
    chunk_audio: str = "fitted",
    progress: ProgressFn | None = None,
) -> Rendered:
    """Synthesize each unit of speech, returning the rendered pieces before assembly.

    `chunk_by` picks the boundary (`segment` merges cues into sentences; `cue` keeps each
    subtitle entry separate). `chunk_audio` picks `fitted` (shaped to its window) or `raw`
    (natural synthesis).
    """
    cues = apply_mode(load_subtitles(subtitles), mode)
    segments = merge_cues(cues, merge_threshold_ms=merge_threshold_ms) \
        if chunk_by == "segment" else explode_cues(cues)

    rendered: Rendered = []
    for i, seg in enumerate(segments):
        audio = _synthesize_segment(
            backend, seg,
            chunk_audio=chunk_audio, voice=voice, strategy=strategy,
            max_speedup=max_speedup, instructions=instructions,
        )
        rendered.append((seg, audio))
        if progress:
            progress(i + 1, len(segments))
    return rendered


def render_selected(
    subtitles: str | Path,
    backend: TTSBackend,
    *,
    indexes: list[int],
    mode: str = "all",
    strategy: str = "hybrid",
    max_speedup: float = 1.15,
    merge_threshold_ms: int = 250,
    voice: str | None = None,
    instructions: str | None = None,
    chunk_by: str = "segment",
    chunk_audio: str = "fitted",
    progress: ProgressFn | None = None,
) -> list[tuple[int, Segment, AudioSegment]]:
    """Re-synthesize only the given 1-based segment indexes (the numbering `export_chunks`
    writes to the manifest), for surgically replacing chunks in an existing chunks dir."""
    cues = apply_mode(load_subtitles(subtitles), mode)
    segments = merge_cues(cues, merge_threshold_ms=merge_threshold_ms) \
        if chunk_by == "segment" else explode_cues(cues)

    wanted = sorted(set(indexes))
    bad = [i for i in wanted if i < 1 or i > len(segments)]
    if bad:
        raise ValueError(f"indexes out of range (1-{len(segments)}): {bad}")

    rendered: list[tuple[int, Segment, AudioSegment]] = []
    for n, i in enumerate(wanted):
        seg = segments[i - 1]
        audio = _synthesize_segment(
            backend, seg,
            chunk_audio=chunk_audio, voice=voice, strategy=strategy,
            max_speedup=max_speedup, instructions=instructions,
        )
        rendered.append((i, seg, audio))
        if progress:
            progress(n + 1, len(wanted))
    return rendered


def generate_track(
    subtitles: str | Path,
    backend: TTSBackend,
    *,
    mode: str = "all",
    strategy: str = "hybrid",
    max_speedup: float = 1.15,
    merge_threshold_ms: int = 250,
    voice: str | None = None,
    instructions: str | None = None,
    total_ms: int | None = None,
    progress: ProgressFn | None = None,
) -> AudioSegment:
    rendered = render_segments(
        subtitles, backend,
        mode=mode, strategy=strategy, max_speedup=max_speedup,
        merge_threshold_ms=merge_threshold_ms, voice=voice,
        instructions=instructions, progress=progress,
    )
    return assemble(rendered, total_ms=total_ms, sample_rate=backend.sample_rate)
