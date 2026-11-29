"""Paid TTS via OpenAI's /v1/audio/speech (gpt-4o-mini-tts).

gpt-4o-mini-tts steers delivery through the natural-language ``instructions`` parameter rather than
a numeric rate; its ``speed`` parameter is reported as unreliable/quality-degrading. We therefore
set ``supports_reliable_speed = False`` so the fit engine handles timing via ffmpeg time-stretch
instead of trusting backend re-pacing. Input is capped around 2000 tokens, which sentence-sized
segments stay well under.
"""

from __future__ import annotations

import io
import os

import httpx
from pydub import AudioSegment

from .base import CostReport, TTSBackend

API_URL = "https://api.openai.com/v1/audio/speech"
MODEL = "gpt-4o-mini-tts"
VOICES = [
    "alloy", "ash", "ballad", "coral", "echo",
    "fable", "nova", "onyx", "sage", "shimmer",
]
DEFAULT_VOICE = "coral"

# OpenAI advertises an estimated per-minute cost for its speech models; the /v1/audio/speech
# response carries no billed usage, so we estimate from generated audio duration.
PRICE_PER_MINUTE = {"gpt-4o-mini-tts": 0.015}


class OpenAIBackend(TTSBackend):
    name = "openai"
    supports_reliable_speed = False
    sample_rate = 24000
    billable = True

    def __init__(
        self,
        voice: str = DEFAULT_VOICE,
        model: str = MODEL,
        speed: float = 1.0,
        api_key: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        self.default_voice = voice
        self.model = model
        self.base_speed = speed
        self._client = httpx.Client(
            timeout=timeout,
            headers={"Authorization": f"Bearer {key}"},
        )

    def _synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        payload: dict[str, object] = {
            "model": self.model,
            "input": text,
            "voice": voice or self.default_voice,
            "response_format": "wav",
        }
        if instructions:
            payload["instructions"] = instructions
        effective_speed = self.base_speed * speed
        if effective_speed != 1.0:
            payload["speed"] = effective_speed
        resp = self._client.post(API_URL, json=payload)
        resp.raise_for_status()
        return AudioSegment.from_file(io.BytesIO(resp.content), format="wav")

    def cost_report(self) -> CostReport:
        usage = self.usage
        rate = PRICE_PER_MINUTE.get(self.model)
        estimated_usd = usage.audio_ms / 60_000 * rate if rate is not None else None
        return CostReport(
            backend=self.name,
            model=self.model,
            calls=usage.calls,
            characters=usage.characters,
            audio_ms=usage.audio_ms,
            estimated_usd=estimated_usd,
            note="Estimate only — OpenAI's speech API returns no billed usage.",
        )

    def list_voices(self) -> list[str]:
        return list(VOICES)
