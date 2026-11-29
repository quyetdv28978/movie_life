"""Paid TTS via the Gemini API's Interactions endpoint (gemini-3.8-flash-tts).

Gemini 3.8 TTS treats input text strictly as a verbatim transcript: a delivery hint embedded in the
text ("Say cheerfully: ...") gets spoken aloud. The ``instructions`` hint is therefore sent as the
``style`` of a ``speech_metadata`` annotation on the text block instead. There is no numeric rate
parameter (pace is steered through ``style``), so ``supports_reliable_speed = False`` and the fit
engine handles timing via ffmpeg time-stretch.
"""

from __future__ import annotations

import base64
import io
import os

import httpx
from pydub import AudioSegment

from .base import CostReport, TTSBackend

API_URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
MODEL = "gemini-3.8-flash-tts"
VOICES = [
    "Achernar", "Achird", "Algenib", "Algieba", "Alnilam", "Aoede", "Autonoe", "Callirrhoe",
    "Charon", "Despina", "Enceladus", "Erinome", "Fenrir", "Gacrux", "Iapetus", "Kore",
    "Laomedeia", "Leda", "Orus", "Puck", "Pulcherrima", "Rasalgethi", "Sadachbia", "Sadaltager",
    "Schedar", "Sulafat", "Umbriel", "Vindemiatrix", "Zephyr", "Zubenelgenubi",
]
DEFAULT_VOICE = "Kore"
SAMPLE_RATE = 24000

# USD per million tokens as (text input, audio output). Unlike the other paid backends, the
# response reports the tokens it bills, so the cost is priced from those rather than estimated.
PRICE_PER_MTOK = {
    "gemini-3.8-flash-tts": (0.50, 9.00),
    "gemini-3.8-flash-lite-tts": (0.50, 6.00),
}


class GeminiBackend(TTSBackend):
    name = "gemini"
    supports_reliable_speed = False
    sample_rate = SAMPLE_RATE
    billable = True

    def __init__(
        self,
        voice: str = DEFAULT_VOICE,
        model: str = MODEL,
        speed: float = 1.0,
        api_key: str | None = None,
        timeout: float = 120.0,
    ) -> None:
        if speed != 1.0:
            raise RuntimeError("gemini has no speed parameter; steer pace via --instructions")
        key = api_key or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        self.default_voice = voice
        self.model = model
        self._client = httpx.Client(timeout=timeout, headers={"x-goog-api-key": key})
        self.input_tokens = 0
        self.output_tokens = 0

    def _synthesize(
        self,
        text: str,
        *,
        voice: str | None = None,
        speed: float = 1.0,
        instructions: str | None = None,
    ) -> AudioSegment:
        block: dict[str, object] = {"type": "text", "text": text}
        if instructions:
            block["annotations"] = [{"type": "speech_metadata", "style": instructions}]
        payload = {
            "model": self.model,
            "input": [{"type": "user_input", "content": [block]}],
            "response_format": {
                "type": "audio", "mime_type": "audio/wav", "sample_rate": self.sample_rate,
            },
            "generation_config": {"speech_config": [{"voice": voice or self.default_voice}]},
        }
        resp = self._client.post(API_URL, json=payload)
        resp.raise_for_status()
        body = resp.json()
        tokens = body.get("usage", {})
        self.input_tokens += tokens.get("total_input_tokens", 0)
        self.output_tokens += tokens.get("total_output_tokens", 0)
        return AudioSegment.from_file(io.BytesIO(_audio_bytes(body)), format="wav")

    def cost_report(self) -> CostReport:
        usage = self.usage
        price = PRICE_PER_MTOK.get(self.model)
        estimated_usd = (
            (self.input_tokens * price[0] + self.output_tokens * price[1]) / 1_000_000
            if price is not None
            else None
        )
        return CostReport(
            backend=self.name,
            model=self.model,
            calls=usage.calls,
            characters=usage.characters,
            audio_ms=usage.audio_ms,
            estimated_usd=estimated_usd,
            note=f"Priced from the {self.input_tokens:,} input + {self.output_tokens:,} output "
            "tokens the API reported, at list price.",
        )

    def list_voices(self) -> list[str]:
        return list(VOICES)


def _audio_bytes(body: dict) -> bytes:
    audio = [
        part
        for step in body.get("steps", [])
        if step.get("type") == "model_output"
        for part in step.get("content", [])
        if part.get("type") == "audio"
    ]
    if not audio:
        raise RuntimeError(f"gemini response carried no audio (status {body.get('status')!r})")
    return base64.b64decode(audio[-1]["data"])
