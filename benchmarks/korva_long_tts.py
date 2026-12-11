#!/usr/bin/env python3
"""Chunked KorvaTTS runner and benchmark for long-form episodes (10-15 min).

Splits Vietnamese narration into sentence-aligned chunks (<= max_chars),
synthesizes each chunk with KorvaTTS (single model load), stitches them
with configurable inter-chunk silence, and records timing/RTF/RSS metrics.
Intended to run inside B0b Docker container (py312-job) via run-job.sh.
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
sys.path.insert(0, str(ROOT / "src"))

from movie_life.text_norm import assert_no_raw_digits, normalize_vi_numbers, normalize_vi_tts


def chunk_vietnamese_text(text: str, max_chars: int = 350) -> list[str]:
    """Split text into sentence-aligned chunks <= max_chars."""
    clean = re.sub(r"\s+", " ", text.strip())
    if not clean:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", clean) if s.strip()]
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        if len(sent) > max_chars:
            if cur:
                chunks.append(cur)
                cur = ""
            clauses = [c.strip() for c in re.split(r"(?<=[,;:])\s+", sent) if c.strip()]
            for cl in clauses:
                if len(cl) > max_chars:
                    words = cl.split()
                    part = ""
                    for w in words:
                        cand = f"{part} {w}".strip()
                        if len(cand) <= max_chars:
                            part = cand
                        else:
                            if part:
                                chunks.append(part)
                            part = w
                    if part:
                        chunks.append(part)
                elif cur and len(f"{cur} {cl}") <= max_chars:
                    cur = f"{cur} {cl}"
                else:
                    if cur:
                        chunks.append(cur)
                    cur = cl
            continue

        cand = f"{cur} {sent}".strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = sent
    if cur:
        chunks.append(cur)
    return chunks


def concat_wavs(wav_paths: list[Path], out_wav: Path, pause_ms: int = 180) -> float:
    """Concatenate mono/stereo PCM16 WAVs with silence padding; returns duration_sec."""
    if not wav_paths:
        raise ValueError("No WAV chunks to concatenate")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    total_frames = 0
    with wave.open(str(wav_paths[0]), "rb") as w0:
        nchannels = w0.getnchannels()
        sampwidth = w0.getsampwidth()
        framerate = w0.getframerate()

    silence_frames = int(framerate * max(0, pause_ms) / 1000.0)
    silence_bytes = b"\x00" * (silence_frames * nchannels * sampwidth)

    with wave.open(str(out_wav), "wb") as wout:
        wout.setnchannels(nchannels)
        wout.setsampwidth(sampwidth)
        wout.setframerate(framerate)
        for idx, p in enumerate(wav_paths):
            with wave.open(str(p), "rb") as win:
                if (win.getnchannels(), win.getsampwidth(), win.getframerate()) != (
                    nchannels,
                    sampwidth,
                    framerate,
                ):
                    raise ValueError(f"WAV format mismatch in {p}")
                frames = win.readframes(win.getnframes())
                wout.writeframes(frames)
                total_frames += win.getnframes()
            if idx < len(wav_paths) - 1 and silence_bytes:
                wout.writeframes(silence_bytes)
                total_frames += silence_frames

    return round(total_frames / framerate, 3)


def _is_valid_wav(path: Path) -> float | None:
    """Return duration in seconds if path is a non-empty valid WAV file, else None."""
    if not path.exists() or path.stat().st_size <= 44:
        return None
    try:
        with wave.open(str(path), "rb") as wf:
            nframes = wf.getnframes()
            framerate = wf.getframerate()
            if nframes <= 0 or framerate <= 0:
                return None
            return round(nframes / framerate, 2)
    except (wave.Error, OSError):
        return None


def _write_json_atomic(path: Path, data: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def chunk_content_sha256(voice: str, chunk_text: str) -> str:
    """Content-addressed key for a single normalized Vietnamese TTS chunk."""
    payload = f"korva-v1|{voice}|{chunk_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + f".{os.getpid()}.tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def run_chunked_korva(
    text: str,
    out_wav: Path,
    voice: str = "khanh_vy",
    max_chars: int = 350,
    pause_ms: int = 180,
    report_json: Path | None = None,
    checkpoint_dir: Path | None = None,
    cache_dir: Path | None = None,
    reset_checkpoint: bool = False,
    clean_checkpoint: bool = False,
    tts_factory: Callable[[], Any] | None = None,
) -> dict[str, object]:
    norm_text = normalize_vi_tts(text)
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
            existing_meta.get(k) == expected_meta[k] for k in ("voice", "max_chars", "num_chunks", "text_sha256")
        )
        if not is_exact_same_plan:
            if isinstance(old_shas, list):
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
                prev_sha = old_shas[pos - 1] if (isinstance(old_shas, list) and 1 <= pos <= len(old_shas)) else None
                new_sha = chunk_shas[pos - 1] if 1 <= pos <= len(chunk_shas) else None
                if prev_sha is None or prev_sha != new_sha:
                    stale_wav.unlink(missing_ok=True)
            _write_json_atomic(manifest_path, expected_meta)
        elif not isinstance(old_shas, list):
            _write_json_atomic(manifest_path, expected_meta)
    else:
        _write_json_atomic(manifest_path, expected_meta)

    tts: Any = None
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
                "korva-tts", voice, chunks, chunk_shas, pool_dir, is_valid_wav_fn=_is_valid_wav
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
                    "chars": len(ch),
                    "words": len(ch.split()),
                    "synth_sec": 0.0,
                    "audio_sec": existing_dur,
                    "rtf": 0.0,
                    "resumed": True,
                    "cache_hit": False,
                }
            )
            print(
                f"[korva_long] chunk {idx}/{len(chunks)}: RESUMED from checkpoint ({existing_dur}s)",
                flush=True,
            )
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
                f"[korva_long] chunk {idx}/{len(chunks)}: RESUMED from checkpoint/sha-cache ({pool_dur}s, sha={c_sha[:10]})",
                flush=True,
            )
            continue

        if tts is None:
            t_load = time.monotonic()
            if tts_factory is not None:
                tts = tts_factory()
            else:
                from korvatts import TTS  # type: ignore[import-not-found]

                tts = TTS()
            load_sec = round(time.monotonic() - t_load, 2)

        t0 = time.monotonic()
        wav, _ = tts.synthesize(ch, voice=voice, lang="vi")
        tmp_wav = ckpt_dir / f"chunk_{idx:04d}.tmp.wav"
        tts.save_audio(wav, str(tmp_wav))
        os.replace(tmp_wav, chunk_wav)
        synth_sec = round(time.monotonic() - t0, 2)
        dur_sec = _is_valid_wav(chunk_wav)
        if dur_sec is None:
            raise RuntimeError(f"Synthesized chunk {chunk_wav} is empty or invalid WAV")
        _copy_atomic(chunk_wav, pool_wav)
        wav_paths.append(chunk_wav)
        synthesized_count += 1
        chunk_stats.append(
            {
                "index": idx,
                "chunk_sha256": c_sha,
                "chars": len(ch),
                "words": len(ch.split()),
                "synth_sec": synth_sec,
                "audio_sec": dur_sec,
                "rtf": round(synth_sec / dur_sec, 3) if dur_sec > 0 else None,
                "resumed": False,
                "cache_hit": False,
            }
        )
        print(
            f"[korva_long] chunk {idx}/{len(chunks)}: {len(ch)} chars -> {dur_sec}s audio in {synth_sec}s",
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
        "provider": "korva-tts",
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
    parser = argparse.ArgumentParser(description="Chunked KorvaTTS runner/benchmark with SHA-256 chunk cache & resume")
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--out-wav", type=Path, required=True)
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--checkpoint-dir", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None, help="Shared SHA-256 chunk WAV cache directory")
    parser.add_argument("--reset-checkpoint", action="store_true")
    parser.add_argument("--clean-checkpoint", action="store_true")
    parser.add_argument("--voice", default="khanh_vy")
    parser.add_argument("--max-chars", type=int, default=350)
    parser.add_argument("--pause-ms", type=int, default=180)
    args = parser.parse_args()

    text = args.text_file.read_text(encoding="utf-8")
    report = run_chunked_korva(
        text=text,
        out_wav=args.out_wav,
        voice=args.voice,
        max_chars=args.max_chars,
        pause_ms=args.pause_ms,
        report_json=args.report_json,
        checkpoint_dir=args.checkpoint_dir,
        cache_dir=args.cache_dir,
        reset_checkpoint=args.reset_checkpoint,
        clean_checkpoint=args.clean_checkpoint,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "chunks"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
