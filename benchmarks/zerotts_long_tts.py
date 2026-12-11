#!/usr/bin/env python3
"""Chunked ZeroTTS (MIT, 202M ONNX CPU, 48kHz) runner with SHA-256 chunk cache & resume.

Supports all commercial ZeroTTS preset voices (tiendat, huuduc, giahuy, quangminh,
maichi, baotrang, kimoanh, hamy), pre-TTS glossary pronunciation via normalize_vi_tts,
and SHA-256 content-addressed chunk caching (pool/<sha256>.wav).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import resource
import shutil
import sys
import time
import wave
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
for cand in (ROOT / "src", ROOT / "benchmarks", Path("/repo/src"), Path("/repo/benchmarks")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from korva_long_tts import _is_valid_wav, _write_json_atomic, chunk_vietnamese_text, concat_wavs  # noqa: E402
from movie_life.text_norm import assert_no_raw_digits, normalize_vi_tts  # noqa: E402


def chunk_content_sha256(voice: str, chunk_text: str) -> str:
    payload = f"zerotts-v1|{voice.strip()}|{chunk_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + f".{os.getpid()}.tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _save_pcm16_wav_stdlib(audio_arr: Any, out_path: Path, sample_rate: int = 48000) -> float:
    """Save 1-D float32 numpy array directly to mono PCM16 WAV via stdlib wave (no libsndfile needed)."""
    import numpy as np

    arr = np.asarray(audio_arr, dtype=np.float32).squeeze()
    if arr.ndim > 1:
        arr = arr.mean(axis=-1)
    pcm = np.clip(arr * 32767.0, -32768.0, 32767.0).astype("<i2")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".pcm16.tmp.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    dur = _is_valid_wav(tmp)
    if dur is None:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Synthesized ZeroTTS chunk {out_path} produced empty/invalid WAV")
    os.replace(tmp, out_path)
    return dur


def run_chunked_zerotts(
    text: str,
    out_wav: Path,
    voice: str = "tiendat",
    max_chars: int = 280,
    pause_ms: int = 180,
    report_json: Path | None = None,
    checkpoint_dir: Path | None = None,
    cache_dir: Path | None = None,
    glossary_path: Path | None = None,
    hf_cache_dir: Path | None = None,
    reset_checkpoint: bool = False,
    clean_checkpoint: bool = False,
    tts_factory: Callable[[], Any] | None = None,
) -> dict[str, object]:
    voice = (voice or "").strip()
    if not voice:
        raise ValueError("Voice name cannot be empty")

    norm_text = normalize_vi_tts(text, glossary_path=glossary_path) if glossary_path else normalize_vi_tts(text)
    assert_no_raw_digits(norm_text)
    chunks = chunk_vietnamese_text(norm_text, max_chars=max_chars)
    if not chunks:
        raise ValueError("Input text produced 0 chunks")

    ckpt_dir = checkpoint_dir or (out_wav.parent / f".{out_wav.stem}_ckpt")
    if reset_checkpoint and ckpt_dir.exists():
        shutil.rmtree(ckpt_dir)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    pool_dir = cache_dir if cache_dir is not None else (ckpt_dir / "pool")
    pool_dir.mkdir(parents=True, exist_ok=True)

    text_sha256 = hashlib.sha256(norm_text.encode("utf-8")).hexdigest()
    chunk_shas = [chunk_content_sha256(voice, ch) for ch in chunks]
    manifest_path = ckpt_dir / "manifest.json"
    expected_meta = {
        "provider": "zerotts",
        "voice": voice,
        "max_chars": max_chars,
        "num_chunks": len(chunks),
        "text_sha256": text_sha256,
        "chunk_shas": chunk_shas,
    }
    if manifest_path.exists():
        try:
            existing_meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            existing_meta = {}
        old_shas = existing_meta.get("chunk_shas")
        is_exact_same_plan = all(
            existing_meta.get(k) == expected_meta[k]
            for k in ("provider", "voice", "max_chars", "num_chunks", "text_sha256")
        )
        if not is_exact_same_plan:
            if isinstance(old_shas, list) and existing_meta.get("voice") == voice:
                for old_idx, old_sha in enumerate(old_shas, start=1):
                    old_wav = ckpt_dir / f"chunk_{old_idx:04d}.wav"
                    pool_wav = pool_dir / f"{old_sha}.wav"
                    if isinstance(old_sha, str) and not pool_wav.exists() and _is_valid_wav(old_wav) is not None:
                        _copy_atomic(old_wav, pool_wav)
            for stale_wav in ckpt_dir.glob("chunk_*.wav"):
                m = re.match(r"^chunk_(\d{4})\.wav$", stale_wav.name)
                if not m:
                    continue
                pos = int(m.group(1))
                prev_sha = (
                    old_shas[pos - 1]
                    if (
                        existing_meta.get("voice") == voice
                        and isinstance(old_shas, list)
                        and 1 <= pos <= len(old_shas)
                    )
                    else None
                )
                new_sha = chunk_shas[pos - 1] if 1 <= pos <= len(chunk_shas) else None
                if prev_sha is None or prev_sha != new_sha:
                    stale_wav.unlink(missing_ok=True)
            _write_json_atomic(manifest_path, expected_meta)
        elif not isinstance(old_shas, list):
            _write_json_atomic(manifest_path, expected_meta)
    else:
        _write_json_atomic(manifest_path, expected_meta)

    tts: Any = None
    voice_emb: Any = None
    sample_rate = 48000
    load_sec = 0.0
    chunk_stats: list[dict[str, object]] = []
    t_total_synth = time.monotonic()
    wav_paths: list[Path] = []
    resumed_count = 0
    cache_hit_count = 0
    synthesized_count = 0

    if tts_factory is None:
        try:
            modal_dir = str(ROOT / "infra/modal")
            if modal_dir not in sys.path:
                sys.path.insert(0, modal_dir)
            from modal_tts_bridge import prefill_missing_chunks_via_modal  # type: ignore[import-not-found]

            prefill_missing_chunks_via_modal(
                "zerotts", voice, chunks, chunk_shas, pool_dir, is_valid_wav_fn=_is_valid_wav
            )
        except Exception:
            pass

    for idx, ch in enumerate(chunks, start=1):
        c_sha = chunk_shas[idx - 1]
        chunk_wav = ckpt_dir / f"chunk_{idx:04d}.wav"
        pool_wav = pool_dir / f"{c_sha}.wav"

        existing_dur = _is_valid_wav(chunk_wav)
        if existing_dur is not None:
            if _is_valid_wav(pool_wav) is None:
                _copy_atomic(chunk_wav, pool_wav)
            wav_paths.append(chunk_wav)
            resumed_count += 1
            chunk_stats.append(
                {
                    "index": idx,
                    "chunk_sha256": c_sha,
                    "text": ch,
                    "chars": len(ch),
                    "words": len(ch.split()),
                    "synth_sec": 0.0,
                    "audio_sec": existing_dur,
                    "rtf": 0.0,
                    "resumed": True,
                    "cache_hit": False,
                }
            )
            print(f"[zerotts_long] chunk {idx}/{len(chunks)}: RESUMED ({existing_dur}s)", flush=True)
            continue

        pool_dur = _is_valid_wav(pool_wav)
        if pool_dur is not None:
            _copy_atomic(pool_wav, chunk_wav)
            wav_paths.append(chunk_wav)
            resumed_count += 1
            cache_hit_count += 1
            chunk_stats.append(
                {
                    "index": idx,
                    "chunk_sha256": c_sha,
                    "text": ch,
                    "chars": len(ch),
                    "words": len(ch.split()),
                    "synth_sec": 0.0,
                    "audio_sec": pool_dur,
                    "rtf": 0.0,
                    "resumed": True,
                    "cache_hit": True,
                }
            )
            print(
                f"[zerotts_long] chunk {idx}/{len(chunks)}: SHA-CACHE HIT ({pool_dur}s, sha={c_sha[:10]})",
                flush=True,
            )
            continue

        if tts is None:
            t_load = time.monotonic()
            if tts_factory is not None:
                tts = tts_factory()
            else:
                from zerotts import ZeroTTS  # type: ignore[import-not-found]

                cdir = str(hf_cache_dir) if hf_cache_dir else os.environ.get("HF_HUB_CACHE")
                tts = ZeroTTS.from_pretrained("zeroweight-ai/ZeroTTS", cache_dir=cdir)
            available = list(tts.list_voices()) if hasattr(tts, "list_voices") else []
            if available and voice not in available:
                raise ValueError(f"ZeroTTS voice {voice!r} not found. Available: {available}")
            voice_emb = tts.resolve_voice(voice) if hasattr(tts, "resolve_voice") else voice
            sample_rate = int(getattr(tts, "sample_rate", 48000))
            load_sec = round(time.monotonic() - t_load, 2)
            rss_now = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
            print(f"[zerotts_long] Loaded ZeroTTS (voice={voice!r}) in {load_sec}s, rss={rss_now}MB", flush=True)

        t0 = time.monotonic()
        audio = tts.synthesize(ch, voice=voice_emb)
        dur_sec = _save_pcm16_wav_stdlib(audio, chunk_wav, sample_rate=sample_rate)
        _copy_atomic(chunk_wav, pool_wav)
        synth_sec = round(time.monotonic() - t0, 2)

        wav_paths.append(chunk_wav)
        synthesized_count += 1
        chunk_stats.append(
            {
                "index": idx,
                "chunk_sha256": c_sha,
                "text": ch,
                "chars": len(ch),
                "words": len(ch.split()),
                "synth_sec": synth_sec,
                "audio_sec": dur_sec,
                "rtf": round(synth_sec / dur_sec, 3) if dur_sec > 0 else None,
                "resumed": False,
                "cache_hit": False,
            }
        )
        rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
        print(
            f"[zerotts_long] chunk {idx}/{len(chunks)}: {len(ch)} chars -> {dur_sec}s audio in {synth_sec}s (rss={rss_mb}MB)",
            flush=True,
        )

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_wav.with_suffix(".tmp.wav")
    total_dur = concat_wavs(wav_paths, tmp_out, pause_ms=pause_ms)
    os.replace(tmp_out, out_wav)

    if clean_checkpoint and ckpt_dir.exists():
        shutil.rmtree(ckpt_dir, ignore_errors=True)

    total_synth_sec = round(time.monotonic() - t_total_synth, 2)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    report: dict[str, object] = {
        "provider": "zerotts",
        "voice": voice,
        "out_wav": str(out_wav),
        "checkpoint_dir": str(ckpt_dir),
        "cache_dir": str(pool_dir),
        "bytes": out_wav.stat().st_size,
        "total_words": len(norm_text.split()),
        "num_chunks": len(chunks),
        "resumed_chunks": resumed_count,
        "cache_hit_chunks": cache_hit_count,
        "synthesized_chunks": synthesized_count,
        "max_chars": max_chars,
        "pause_ms": pause_ms,
        "load_sec": load_sec,
        "synth_sec": total_synth_sec,
        "audio_duration_sec": total_dur,
        "rtf": round(total_synth_sec / total_dur, 3) if total_dur > 0 else None,
        "peak_rss_mb": rss_mb,
        "status": "ok",
        "chunks": chunk_stats,
    }
    if report_json is not None:
        report_json.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(report_json, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunked ZeroTTS runner with SHA-256 chunk cache & resume")
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--out-wav", type=Path, required=True)
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--checkpoint-dir", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None)
    parser.add_argument("--glossary", type=Path, default=None)
    parser.add_argument("--reset-checkpoint", action="store_true")
    parser.add_argument("--clean-checkpoint", action="store_true")
    parser.add_argument("--voice", default="tiendat")
    parser.add_argument("--max-chars", type=int, default=280)
    parser.add_argument("--pause-ms", type=int, default=180)
    args = parser.parse_args()

    text = args.text_file.read_text(encoding="utf-8")
    report = run_chunked_zerotts(
        text=text,
        out_wav=args.out_wav,
        voice=args.voice,
        max_chars=args.max_chars,
        pause_ms=args.pause_ms,
        report_json=args.report_json,
        checkpoint_dir=args.checkpoint_dir,
        cache_dir=args.cache_dir,
        glossary_path=args.glossary,
        reset_checkpoint=args.reset_checkpoint,
        clean_checkpoint=args.clean_checkpoint,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "chunks"}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
