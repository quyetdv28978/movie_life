#!/usr/bin/env python3
"""Chunked KorvaTTS runner and benchmark for long-form episodes (10-15 min).

Splits Vietnamese narration into sentence-aligned chunks (<= max_chars),
synthesizes each chunk with KorvaTTS (single model load), stitches them
with configurable inter-chunk silence, and records timing/RTF/RSS metrics.
Intended to run inside B0b Docker container (py312-job) via run-job.sh.
"""

from __future__ import annotations

import argparse
import json
import re
import resource
import sys
import tempfile
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from movie_life.text_norm import assert_no_raw_digits, normalize_vi_numbers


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


def run_chunked_korva(
    text: str,
    out_wav: Path,
    voice: str = "khanh_vy",
    max_chars: int = 350,
    pause_ms: int = 180,
    report_json: Path | None = None,
) -> dict[str, object]:
    from korvatts import TTS  # type: ignore[import-not-found]

    norm_text = normalize_vi_numbers(text)
    assert_no_raw_digits(norm_text)
    chunks = chunk_vietnamese_text(norm_text, max_chars=max_chars)
    if not chunks:
        raise ValueError("Input text produced 0 chunks")

    t_load = time.monotonic()
    tts = TTS()
    load_sec = round(time.monotonic() - t_load, 2)

    chunk_stats: list[dict[str, object]] = []
    t_total_synth = time.monotonic()
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        wav_paths: list[Path] = []
        for idx, ch in enumerate(chunks, start=1):
            t0 = time.monotonic()
            wav, _ = tts.synthesize(ch, voice=voice, lang="vi")
            chunk_wav = td_path / f"chunk_{idx:03d}.wav"
            tts.save_audio(wav, str(chunk_wav))
            synth_sec = round(time.monotonic() - t0, 2)
            with wave.open(str(chunk_wav), "rb") as wf:
                dur_sec = round(wf.getnframes() / wf.getframerate(), 2)
            wav_paths.append(chunk_wav)
            chunk_stats.append(
                {
                    "index": idx,
                    "chars": len(ch),
                    "words": len(ch.split()),
                    "synth_sec": synth_sec,
                    "audio_sec": dur_sec,
                    "rtf": round(synth_sec / dur_sec, 3) if dur_sec > 0 else None,
                }
            )
            print(
                f"[korva_long] chunk {idx}/{len(chunks)}: {len(ch)} chars -> {dur_sec}s audio in {synth_sec}s",
                flush=True,
            )

        total_dur = concat_wavs(wav_paths, out_wav, pause_ms=pause_ms)

    total_synth_sec = round(time.monotonic() - t_total_synth, 2)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    report: dict[str, object] = {
        "provider": "korva-tts",
        "voice": voice,
        "out_wav": str(out_wav),
        "bytes": out_wav.stat().st_size,
        "total_words": len(norm_text.split()),
        "num_chunks": len(chunks),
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
        report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunked KorvaTTS runner/benchmark")
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--out-wav", type=Path, required=True)
    parser.add_argument("--report-json", type=Path, default=None)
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
    )
    print(json.dumps({k: v for k, v in report.items() if k != "chunks"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
