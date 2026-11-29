"""Cue filtering for accessibility modes.

SDH (subtitles for the deaf and hard-of-hearing) mark non-dialogue sound information as
bracketed/parenthesized cues (``[door creaks]``, ``(ominous music)``) or all-caps sound effects
(``THUNDER RUMBLES``). Keeping only those yields an audio-description-style track; dropping them
yields a clean dialogue dub.

The heuristics are whole-cue and intentionally simple; partial cues ("He runs. [gunshot]") are
treated by their dominant form. Tune the regexes here if a corpus needs it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from .models import Cue

_WRAPPED_RE = re.compile(r"^\s*[\[(].*[\])]\s*$", re.DOTALL)


def is_descriptive(text: str) -> bool:
    """True for bracketed/parenthesized cues or all-caps sound effects."""
    stripped = text.strip()
    if not stripped:
        return False
    if _WRAPPED_RE.match(stripped):
        return True
    letters = [c for c in stripped if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


def keep_descriptive(cues: Iterable[Cue]) -> list[Cue]:
    return [c for c in cues if is_descriptive(c.text)]


def keep_dialogue(cues: Iterable[Cue]) -> list[Cue]:
    return [c for c in cues if not is_descriptive(c.text)]


def apply_mode(cues: Iterable[Cue], mode: str) -> list[Cue]:
    """Select cues for a CLI ``--mode``: ``all`` | ``descriptive`` | ``dialogue``."""
    cues = list(cues)
    if mode == "all":
        return cues
    if mode == "descriptive":
        return keep_descriptive(cues)
    if mode == "dialogue":
        return keep_dialogue(cues)
    raise ValueError(f"unknown mode: {mode!r}")
