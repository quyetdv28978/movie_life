"""Paid TTS via ElevenLabs (/v1/text-to-speech).

ElevenLabs leads on naturalness and is purpose-built for dubbing. Its delivery is shaped by the
voice and ``voice_settings`` rather than natural-language instructions, and its ``speed`` knob is
range-limited (0.7-1.2) and quality-affecting, so we set ``supports_reliable_speed = False`` and
let the fit engine handle timing via ffmpeg time-stretch. ``--voice`` accepts a voice name (resolved
against the account's library) or a raw voice id.
"""

from __future__ import annotations

import io
import os

import httpx
from pydub import AudioSegment

from .base import CostReport, TTSBackend

API_BASE = "https://api.elevenlabs.io/v1"
MODEL = "eleven_multilingual_v2"
OUTPUT_FORMAT = "mp3_44100_128"
DEFAULT_VOICE = "21m00Tcm4TlvDq8ikWAM"  # Rachel, a stock voice present on every account.
SPEED_RANGE = (0.7, 1.2)

# ElevenLabs bills per character (1 credit/char on eleven_multilingual_v2); the dollar value of a
# credit depends on the subscription tier, so this is a rough default for a plan-dependent estimate.
USD_PER_1K_CHARS = 0.15


class ElevenLabsBackend(TTSBackend):
    name = "elevenlabs"
    supports_reliable_speed = False
    sample_rate = 44100
    billable = True

    def __init__(
        self,
        voice: str = DEFAULT_VOICE,
        model: str = MODEL,
        speed: float = 1.0,
        api_key: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        key = api_key or os.environ.get("ELEVENLABS_API_KEY")
        if not key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set")
        self.default_voice = voice
        self.model = model
        self.base_speed = speed
        self._voice_index: dict[str, str] | None = None
        self._client = httpx.Client(timeout=timeout, headers={"xi-api-key": key})

    def _synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        voice_id = self._resolve_voice(voice or self.default_voice)
        payload: dict[str, object] = {"text": text, "model_id": self.model}
        effective_speed = self.base_speed * speed
        if effective_speed != 1.0:
            lo, hi = SPEED_RANGE
            payload["voice_settings"] = {"speed": min(max(effective_speed, lo), hi)}
        resp = self._client.post(
            f"{API_BASE}/text-to-speech/{voice_id}",
            params={"output_format": OUTPUT_FORMAT},
            json=payload,
        )
        resp.raise_for_status()
        return AudioSegment.from_file(io.BytesIO(resp.content), format="mp3")

    def cost_report(self) -> CostReport:
        usage = self.usage
        return CostReport(
            backend=self.name,
            model=self.model,
            calls=usage.calls,
            characters=usage.characters,
            audio_ms=usage.audio_ms,
            estimated_usd=usage.characters / 1000 * USD_PER_1K_CHARS,
            note="Estimate only — ElevenLabs bills per character; dollar cost varies by plan.",
        )

    def list_voices(self) -> list[str]:
        return sorted(self._voice_map())

    def _resolve_voice(self, voice: str) -> str:
        return self._voice_map().get(voice, voice)

    def _voice_map(self) -> dict[str, str]:
        if self._voice_index is None:
            resp = self._client.get(f"{API_BASE}/voices")
            resp.raise_for_status()
            self._voice_index = {
                v["name"]: v["voice_id"] for v in resp.json().get("voices", [])
            }
        return self._voice_index
