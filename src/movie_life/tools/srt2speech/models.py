"""Core data structures: subtitle cues and the synthesis segments derived from them."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Cue:
    """A single subtitle entry with millisecond timing."""

    index: int
    start_ms: int
    end_ms: int
    text: str

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass
class Segment:
    """A unit of speech to synthesize, spanning one or more merged cues.

    `start_ms`/`end_ms` define the target window the synthesized audio should fit into.
    `gap_after_ms` is the silence until the next segment starts, usable for overflow.
    """

    text: str
    start_ms: int
    end_ms: int
    cues: list[Cue] = field(default_factory=list)
    gap_after_ms: int = 0

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms
