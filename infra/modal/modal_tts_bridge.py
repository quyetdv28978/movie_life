"""Bridge from local M-11 TTS runners to Modal T4 GPU chunk-pool pre-fill.

Populates uncached `pool/<sha>.wav` files via Modal T4 GPU (with $25/mo hard
free-tier cap), then lets the existing local runner hit SHA-256 cache cleanly.
Falls back silently to local CPU on cap reached, missing modal CLI, or any error.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODAL_PY = Path("/opt/agy-runtime/.local/share/uv/tools/modal/bin/python")


def _find_modal_python() -> Path | None:
    env_py = os.environ.get("MODAL_PYTHON", "").strip()
    if env_py and Path(env_py).is_file():
        return Path(env_py)
    if DEFAULT_MODAL_PY.is_file():
        return DEFAULT_MODAL_PY
    return None


def prefill_missing_chunks_via_modal(
    provider: str,
    voice: str,
    chunks: list[str],
    chunk_shas: list[str],
    pool_dir: Path,
    *,
    is_valid_wav_fn,
) -> bool:
    """Synthesize only uncached chunks on Modal T4 into `pool_dir/<sha>.wav`.

    Returns True if Modal filled missing chunks (or nothing was missing),
    False if skipped/failed so caller proceeds with local CPU loop.
    """
    if os.environ.get("MODAL_TTS_ENABLED", "1").strip() in ("0", "false", "False", "no"):
        return False

    seen: set[str] = set()
    missing: list[dict[str, str]] = []
    for ch, sha in zip(chunks, chunk_shas):
        if sha in seen:
            continue
        seen.add(sha)
        if is_valid_wav_fn(pool_dir / f"{sha}.wav") is None:
            missing.append({"sha": sha, "text": ch})

    if not missing:
        return True

    modal_py = _find_modal_python()
    runner = ROOT / "infra/modal/run_modal_audio.py"
    if modal_py is None or not runner.is_file():
        return False

    pool_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(
            {
                "provider": provider,
                "voice": voice,
                "pool_dir": str(pool_dir),
                "items": missing,
            },
            tf,
            ensure_ascii=False,
        )
        req_path = Path(tf.name)

    try:
        proc = subprocess.run(
            [str(modal_py), str(runner), "--batch-pool-json", str(req_path)],
            check=False,
            timeout=660,
        )
        return proc.returncode == 0
    except Exception as exc:  # noqa: BLE001
        print(f"[modal_bridge] fallback to local CPU ({type(exc).__name__}: {exc})", flush=True)
        return False
    finally:
        req_path.unlink(missing_ok=True)
