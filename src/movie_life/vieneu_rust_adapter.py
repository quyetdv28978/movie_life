"""Local VieNeu-TTS-Rust v0.2.6 Q8 CPU adapter for movie_life.

Wraps the standalone `vieneu` Rust binary (zero Python ML dependencies) while
strictly preserving M-11 channel voice presets and commercial license guards.
Does not alter existing KorvaTTS, ZeroTTS, or Python VieNeu v3 Turbo pipelines.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from typing import Any

try:
    from .text_norm import normalize_vi_tts
except ImportError:  # pragma: no cover
    normalize_vi_tts = None  # type: ignore[assignment]


DEFAULT_VIENEU_HOMES = (
    Path("/opt/data/tools/movie-studio/vieneu"),
    Path("/opt/data/tools/vieneu-rust"),
)

# M-11 locked voice presets: only VieNeu channels map to VieNeu-TTS-Rust slugs.
VIENEU_CHANNEL_PRESETS: dict[str, str] = {
    "ky_an_chau_a": "thanh_binh",
    "moxe": "hai_dang",
    "wowfacts": "hai_dang",
}

# Non-VieNeu channels under M-11 (must not silently switch to VieNeu).
NON_VIENEU_CHANNEL_ENGINES: dict[str, tuple[str, str]] = {
    "an_xua": ("korva-tts", "huu_dat"),
    "sach_vi": ("korva-tts", "huu_dat"),
    "bong_da_vi": ("zerotts", "tiendat"),
    "que_van_phong": ("zerotts", "tiendat"),
    "dia_kinh_te": ("zerotts", "quangminh"),
    "quy_mo_vu_tru": ("zerotts", "giahuy"),
    "ho_so_di_vat": ("zerotts", "giahuy"),
    "the_origin_plate": ("kokoro-82m", "af_heart"),
    "the_nameless_dead": ("kokoro-82m", "bm_george"),
}

# Legacy v1/v2/0.3B voices carry CC BY-NC 4.0 and are banned for commercial use.
FORBIDDEN_LEGACY_VOICES = frozenset({"Binh", "Tuyen", "Vinh", "Doan", "Ly", "Ngoc"})

VOICE_DISPLAY_TO_SLUG: dict[str, str] = {
    "thanh bình": "thanh_binh",
    "thanh binh": "thanh_binh",
    "thanh_binh": "thanh_binh",
    "hải đăng": "hai_dang",
    "hai dang": "hai_dang",
    "hai_dang": "hai_dang",
    "minh quân": "hai_dang",
    "minh quan": "hai_dang",
}


def find_vieneu_binary(home: Path | str | None = None) -> tuple[Path, Path]:
    """Locate `(binary_path, home_dir)` for VieNeu-TTS-Rust v0.2.6."""
    candidates: list[Path] = []
    if home is not None:
        candidates.append(Path(home))
    env_home = os.environ.get("VIENEU_HOME", "").strip()
    if env_home:
        candidates.append(Path(env_home))
    candidates.extend(DEFAULT_VIENEU_HOMES)

    for cand_home in candidates:
        bin_path = cand_home / "vieneu"
        if bin_path.is_file():
            return bin_path, cand_home

    which_bin = shutil.which("vieneu")
    if which_bin:
        p = Path(which_bin).resolve()
        return p, p.parent

    raise FileNotFoundError(
        "VieNeu-TTS-Rust binary not found; set VIENEU_HOME or install under /opt/data/tools/movie-studio/vieneu"
    )


def is_vieneu_rust_available(home: Path | str | None = None) -> bool:
    """Return True if the VieNeu-TTS-Rust binary is present on disk."""
    try:
        find_vieneu_binary(home=home)
        return True
    except FileNotFoundError:
        return False


def resolve_vieneu_rust_voice(
    *,
    lane: str | None = None,
    voice: str | None = None,
    allow_override: bool = False,
) -> str:
    """Resolve and validate the VieNeu-TTS-Rust voice slug under M-11 locks."""
    if voice and voice.strip() in FORBIDDEN_LEGACY_VOICES:
        raise ValueError(
            f"Blocked non-commercial legacy VieNeu voice {voice!r} (CC BY-NC 4.0)."
        )

    if lane:
        lane_key = lane.strip().lower()
        if lane_key in NON_VIENEU_CHANNEL_ENGINES and not allow_override:
            eng, preset = NON_VIENEU_CHANNEL_ENGINES[lane_key]
            raise ValueError(
                f"M-11 voice lock: lane {lane_key!r} uses {eng} ({preset}), not VieNeu-TTS-Rust."
            )
        if lane_key in VIENEU_CHANNEL_PRESETS:
            locked = VIENEU_CHANNEL_PRESETS[lane_key]
            if voice:
                norm = VOICE_DISPLAY_TO_SLUG.get(voice.strip().lower(), voice.strip().lower())
                if norm != locked and not allow_override:
                    raise ValueError(
                        f"M-11 voice lock for {lane_key!r}: expected {locked!r}, got {voice!r}."
                    )
                return norm
            return locked

    if not voice or not voice.strip():
        raise ValueError("Either a VieNeu-locked `lane` or explicit `voice` slug must be provided.")

    v_clean = voice.strip()
    return VOICE_DISPLAY_TO_SLUG.get(v_clean.lower(), v_clean)


def list_voices(home: Path | str | None = None, timeout: int = 30) -> str:
    """Run `vieneu voices` and return its text output."""
    bin_path, home_dir = find_vieneu_binary(home=home)
    proc = subprocess.run(
        [str(bin_path), "voices", "--home", str(home_dir)],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=True,
    )
    return proc.stdout


def synthesize(
    text: str,
    output_wav: Path | str,
    *,
    lane: str | None = None,
    voice: str | None = None,
    speed: float = 1.0,
    model: str = "q8",
    threads: int = 0,
    normalize: bool = True,
    allow_override: bool = False,
    home: Path | str | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Synthesize Vietnamese speech to `output_wav` using VieNeu-TTS-Rust Q8 CPU."""
    if not text or not text.strip():
        raise ValueError("Cannot synthesize empty text.")
    if model not in {"q8", "base", "nano", "enhanced"}:
        raise ValueError(f"Unsupported VieNeu-TTS-Rust model {model!r}.")

    voice_slug = resolve_vieneu_rust_voice(
        lane=lane,
        voice=voice,
        allow_override=allow_override,
    )
    spoken_text = text.strip()
    if normalize and normalize_vi_tts is not None:
        spoken_text = normalize_vi_tts(spoken_text)

    out_path = Path(output_wav)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bin_path, home_dir = find_vieneu_binary(home=home)

    cmd = [
        str(bin_path),
        "speak",
        "--home",
        str(home_dir),
        "--model",
        model,
        "--cpu",
        "--voice",
        voice_slug,
        "--speed",
        f"{speed:.2f}",
        "-t",
        spoken_text,
        "-o",
        str(out_path),
    ]
    if threads > 0:
        cmd.extend(["--threads", str(threads)])

    env = os.environ.copy()
    env.setdefault("RAYON_NUM_THREADS", "3")
    env.setdefault("OMP_NUM_THREADS", "2")

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"VieNeu-TTS-Rust failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    if not out_path.is_file() or out_path.stat().st_size < 44:
        raise RuntimeError(f"VieNeu-TTS-Rust produced invalid WAV at {out_path}")

    return {
        "engine": "vieneu-tts-rust",
        "version": "0.2.6",
        "model": model,
        "device": "cpu",
        "lane": lane,
        "voice": voice_slug,
        "speed": speed,
        "output": str(out_path),
        "bytes": out_path.stat().st_size,
    }
