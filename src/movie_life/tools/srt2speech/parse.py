"""Subtitle loading. Delegates format handling (SRT/VTT/ASS/SSA) to pysubs2."""

from __future__ import annotations

import re
from pathlib import Path

import pysubs2

from .models import Cue

# pysubs2 keeps override tags out of `plaintext`, but ASS draws and stray markup can remain.
_TAG_RE = re.compile(r"\{[^}]*\}|<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _clean(text: str) -> str:
    text = _TAG_RE.sub("", text)
    text = text.replace("\\N", " ").replace("\\n", " ")
    return _WS_RE.sub(" ", text).strip()


def load_subtitles(path: str | Path) -> list[Cue]:
    """Load a subtitle file into time-ordered cues with empty entries dropped."""
    subs = pysubs2.load(str(path))
    cues: list[Cue] = []
    for event in sorted(subs, key=lambda e: e.start):
        if event.is_comment:
            continue
        text = _clean(event.plaintext or event.text)
        if not text:
            continue
        cues.append(
            Cue(index=len(cues), start_ms=int(event.start), end_ms=int(event.end), text=text)
        )
    return cues
