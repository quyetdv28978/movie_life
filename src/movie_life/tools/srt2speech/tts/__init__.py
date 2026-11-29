"""Backend registry. Add a backend by subclassing TTSBackend and registering it here."""

from __future__ import annotations

from .base import TTSBackend
from .elevenlabs import ElevenLabsBackend
from .gemini import GeminiBackend
from .openai import OpenAIBackend
from .piper import PiperBackend

BACKENDS: dict[str, type[TTSBackend]] = {
    "piper": PiperBackend,
    "openai": OpenAIBackend,
    "elevenlabs": ElevenLabsBackend,
    "gemini": GeminiBackend,
}


def get_backend(name: str, *, voice: str | None = None, **extra: object) -> TTSBackend:
    cls = BACKENDS.get(name)
    if cls is None:
        available = ", ".join(sorted(BACKENDS))
        raise ValueError(f"unknown backend {name!r}; available: {available}")
    kwargs = dict(extra)
    if voice is not None:
        kwargs["voice"] = voice
    return cls(**kwargs)


__all__ = ["TTSBackend", "BACKENDS", "get_backend"]
