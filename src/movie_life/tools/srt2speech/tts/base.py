"""The backend contract. The fit engine depends only on this interface."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from pydub import AudioSegment


@dataclass
class Usage:
    """Synthesis volume accumulated over a run, used to estimate cost."""

    calls: int = 0
    characters: int = 0
    audio_ms: int = 0


@dataclass
class CostReport:
    """An estimated-cost summary for a paid backend's run.

    `estimated_usd` is None when the model isn't priced. `note` carries the caveat that the
    figure is an estimate (the TTS APIs return no billed usage).
    """

    backend: str
    model: str
    calls: int
    characters: int
    audio_ms: int
    estimated_usd: float | None
    note: str


class TTSBackend(ABC):
    """A text-to-speech engine.

    `supports_reliable_speed` tells the fit engine whether asking the backend to re-synthesize at
    a given `speed` is trustworthy. When True, the fit engine prefers a second-pass re-synthesis to
    hit a target duration (higher quality); when False, it falls back to deterministic ffmpeg
    time-stretching of the natural audio.

    `billable` marks backends that incur API charges; such backends override `cost_report` to
    summarize the run's estimated cost. Usage is recorded centrally in `synthesize`, which wraps
    each backend's `_synthesize`.
    """

    name: str = "base"
    supports_reliable_speed: bool = False
    sample_rate: int = 24000
    billable: bool = False

    @abstractmethod
    def _synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        """Synthesize `text` to a pydub AudioSegment (without usage accounting)."""

    def synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        """Synthesize `text`, recording usage for cost estimation."""
        audio = self._synthesize(text, voice=voice, speed=speed, instructions=instructions)
        usage = self.usage
        usage.calls += 1
        usage.characters += len(text)
        usage.audio_ms += len(audio)
        return audio

    @property
    def usage(self) -> Usage:
        u = getattr(self, "_usage", None)
        if u is None:
            u = Usage()
            self._usage = u
        return u

    def cost_report(self) -> CostReport | None:
        """An estimated-cost summary, or None for free backends."""
        return None

    def list_voices(self) -> list[str]:
        return []
