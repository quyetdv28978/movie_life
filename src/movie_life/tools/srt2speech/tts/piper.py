"""Local TTS via a gopipertts server (https://github.com/nbr23/gopipertts).

gopiper exposes ``GET/POST /api/tts`` with ``text``, ``voice``, ``speed`` (a reliable rate
multiplier) and ``outputFormat``, plus ``GET /api/voices``. Its ``speed`` is a genuine re-pacing,
so this backend advertises reliable speed control.
"""

from __future__ import annotations

import io
import os

import httpx
from pydub import AudioSegment

from .base import TTSBackend

DEFAULT_URL = "http://localhost:8080"
DEFAULT_VOICE = "en_US-ryan-high"
# Piper at 1.0 is slow and flat; a small baseline lift makes narration livelier.
DEFAULT_SPEED = 1.2


class PiperBackend(TTSBackend):
    name = "piper"
    supports_reliable_speed = True
    sample_rate = 22050

    def __init__(
        self,
        base_url: str | None = None,
        voice: str = DEFAULT_VOICE,
        speed: float = DEFAULT_SPEED,
        timeout: float = 120.0,
    ) -> None:
        url = base_url or os.environ.get("SRT2SPEECH_PIPER_URL", DEFAULT_URL)
        self.base_url = url.rstrip("/")
        self.default_voice = voice
        self.base_speed = speed
        self._client = httpx.Client(timeout=timeout)

    def _synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        params = {
            "text": text,
            "voice": voice or self.default_voice,
            "speed": self.base_speed * speed,
            "outputFormat": "wav",
        }
        resp = self._client.get(f"{self.base_url}/api/tts", params=params)
        resp.raise_for_status()
        return AudioSegment.from_file(io.BytesIO(resp.content), format="wav")

    def list_voices(self) -> list[str]:
        resp = self._client.get(f"{self.base_url}/api/voices")
        resp.raise_for_status()
        data = resp.json()
        voices: list[str] = []
        for item in data:
            if isinstance(item, str):
                voices.append(item)
            elif isinstance(item, dict):
                voices.append(str(item.get("key") or item.get("name") or item.get("id") or item))
        return voices
