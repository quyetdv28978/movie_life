"""Thin CLI/Docker wrapper for zcbacxc/movie-narrator (AGPL-3.0).

IMPORTANT: Never fork or copy movie-narrator source code into movie_life.
Always invoke it as an external tool via CLI/subprocess or isolated Docker container.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
DEFAULT_GEMINI_MODEL = "gemini-2.0-flash"


@dataclass
class MovieNarratorConfig:
    video_path: Path
    output_dir: Path
    duration_sec: int = 60
    language: str = "vi"
    llm_base_url: str = GEMINI_OPENAI_BASE_URL
    llm_model: str = DEFAULT_GEMINI_MODEL
    tts_provider: str = "edge"  # B2a default; B2b tests "openai" -> local KorvaTTS/VieNeu shim
    tts_base_url: str | None = None
    tts_voice: str = "vi-VN-HoaiMyNeural"
    binary: str = "movie-narrator"


def build_env(cfg: MovieNarratorConfig, base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Build environment variables for movie-narrator (Gemini OpenAI-compatible + MN_TTS_PROVIDER)."""
    env = dict(base_env if base_env is not None else os.environ)
    gemini_key = env.get("GEMINI_API_KEY", "").strip()
    if gemini_key:
        env.setdefault("OPENAI_API_KEY", gemini_key)
    env["OPENAI_BASE_URL"] = cfg.llm_base_url
    env["OPENAI_MODEL"] = cfg.llm_model
    env["MN_TTS_PROVIDER"] = cfg.tts_provider
    env["MN_TTS_VOICE"] = cfg.tts_voice
    if cfg.tts_base_url:
        # B2b: plug KorvaTTS / VieNeu via local OpenAI-compatible /v1/audio/speech shim
        env["MN_TTS_BASE_URL"] = cfg.tts_base_url
    return env


def build_command(cfg: MovieNarratorConfig) -> list[str]:
    return [
        cfg.binary,
        "--input",
        str(cfg.video_path),
        "--output",
        str(cfg.output_dir),
        "--duration",
        str(cfg.duration_sec),
        "--language",
        cfg.language,
    ]


def run_movie_narrator(cfg: MovieNarratorConfig, dry_run: bool = False) -> dict[str, object]:
    cmd = build_command(cfg)
    env = build_env(cfg)
    if dry_run:
        return {
            "dry_run": True,
            "cmd": cmd,
            "tts_provider": env["MN_TTS_PROVIDER"],
            "llm_model": env["OPENAI_MODEL"],
            "has_api_key": bool(env.get("OPENAI_API_KEY")),
        }

    if not env.get("OPENAI_API_KEY"):
        raise RuntimeError(
            "Missing GEMINI_API_KEY / OPENAI_API_KEY. Set GEMINI_API_KEY before running B2a."
        )

    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
    return {
        "returncode": proc.returncode,
        "cmd": cmd,
        "stdout_tail": proc.stdout[-2000:],
        "stderr_tail": proc.stderr[-2000:],
    }
