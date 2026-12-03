#!/usr/bin/env python3
"""Chunked Kokoro-82M v1.0 ONNX CPU runner for English episodes (CĐ2).

Splits English narration into sentence-aligned chunks (<= 400 chars, without
Vietnamese number normalization), synthesizes each chunk with per-chunk disk
checkpoint/resume, outputs 24 kHz mono PCM16 WAV, and optionally runs CĐ2
pre-normalization (acompressor + 2-pass loudnorm targeting -14 LUFS / TP <= -1.0 dBTP).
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
import struct
import subprocess
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL_DIR = ROOT / "models" / "kokoro"
MODEL_BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
DEFAULT_VOICE = "bm_george"
DEFAULT_SPEED = 0.95
DEFAULT_MAX_CHARS = 400
DEFAULT_PAUSE_MS = 180
DEFAULT_SAMPLE_RATE = 24000
EN_COMPRESSOR_FILTER = "acompressor=threshold=-18dB:ratio=3:attack=5:release=50:makeup=2"


def infer_lang(voice: str, lang: str | None = None) -> str:
    """Return explicit lang or infer Kokoro English locale from voice prefix."""
    if lang:
        return lang
    if voice.startswith(("bm_", "bf_")):
        return "en-gb"
    return "en-us"


def chunk_english_text(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> list[str]:
    """Split English text into sentence-aligned chunks <= max_chars (no Vi normalization)."""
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


def _download_if_missing(url: str, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 1000:
        return
    print(f"[kokoro_en] downloading {url} -> {dst}", flush=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    urllib.request.urlretrieve(url, tmp)
    os.replace(tmp, dst)


def ensure_kokoro_models(model_dir: Path = DEFAULT_MODEL_DIR) -> tuple[Path, Path]:
    """Return (model_onnx_path, voices_bin_path), downloading if missing."""
    model_path = model_dir / "kokoro-v1.0.onnx"
    voices_path = model_dir / "voices-v1.0.bin"
    _download_if_missing(f"{MODEL_BASE_URL}/kokoro-v1.0.onnx", model_path)
    _download_if_missing(f"{MODEL_BASE_URL}/voices-v1.0.bin", voices_path)
    return model_path, voices_path


def _write_pcm16_wav(samples: Any, sample_rate: int, out_path: Path) -> None:
    """Write float [-1, 1] or int16 mono samples to a PCM16 WAV file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if hasattr(samples, "dtype") and hasattr(samples, "tobytes"):
        import numpy as np  # type: ignore[import-not-found]

        arr = np.asarray(samples)
        if arr.ndim > 1:
            arr = arr.reshape(-1)
        if np.issubdtype(arr.dtype, np.floating):
            pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2")
        else:
            pcm = arr.astype("<i2")
        raw_bytes = pcm.tobytes()
    else:
        ints = [
            int(max(-1.0, min(1.0, float(s))) * 32767.0)
            if isinstance(s, float)
            else max(-32768, min(32767, int(s)))
            for s in samples
        ]
        raw_bytes = struct.pack(f"<{len(ints)}h", *ints)

    with wave.open(str(out_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(raw_bytes)


def concat_wavs(wav_paths: list[Path], out_wav: Path, pause_ms: int = DEFAULT_PAUSE_MS) -> float:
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
                wout.writeframes(win.readframes(win.getnframes()))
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
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _measure_loudness(path: Path, tp: float = -1.5, pre_filter: str | None = None) -> dict[str, Any]:
    ln = f"loudnorm=I=-14:TP={tp:g}:LRA=11:print_format=json"
    af = f"{pre_filter},{ln}" if pre_filter else ln
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-af", af, "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    )
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", p.stderr, flags=re.S)
    if not matches:
        raise RuntimeError(f"Could not parse loudnorm JSON from ffmpeg stderr:\n{p.stderr[-800:]}")
    return json.loads(matches[-1])


def pre_normalize_en_wav(
    raw_wav: Path,
    out_wav: Path,
    report_json: Path | None = None,
    compressor_filter: str = EN_COMPRESSOR_FILTER,
    tp_targets: tuple[float, ...] = (-1.5, -1.8, -2.0),
) -> dict[str, Any]:
    """CĐ2 English pre-normalize: acompressor before 2-pass loudnorm (-14 ± 1 LUFS, TP <= -1.0 dBTP)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    rep: dict[str, Any] = {}
    for tp_target in tp_targets:
        m1 = _measure_loudness(raw_wav, tp=tp_target, pre_filter=compressor_filter)
        ln2 = (
            f"loudnorm=I=-14:TP={tp_target:g}:LRA=11:"
            f"measured_I={m1['input_i']}:measured_TP={m1['input_tp']}:"
            f"measured_LRA={m1['input_lra']}:measured_thresh={m1['input_thresh']}:"
            f"offset={m1['target_offset']}:linear=true"
        )
        af = f"{compressor_filter},{ln2}" if compressor_filter else ln2
        tmp_wav = out_wav.with_suffix(".tmp.wav")
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-nostdin", "-v", "error",
                "-i", str(raw_wav), "-af", af,
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", str(tmp_wav),
            ],
            check=True,
        )
        os.replace(tmp_wav, out_wav)

        m2 = _measure_loudness(out_wav, tp=-1.0)
        lufs = float(m2["input_i"])
        tp = float(m2["input_tp"])
        passed = (-15.0 <= lufs <= -13.0) and (tp <= -1.0)
        with wave.open(str(out_wav), "rb") as wf:
            dur = round(wf.getnframes() / wf.getframerate(), 2)
            sr = wf.getframerate()
            ch = wf.getnchannels()
        rep = {
            "out_wav": str(out_wav),
            "compressor_filter": compressor_filter,
            "tp_target": tp_target,
            "pass1_compressed": m1,
            "verified_final": m2,
            "lufs": lufs,
            "true_peak_dbtp": tp,
            "duration_sec": dur,
            "sample_rate": sr,
            "channels": ch,
            "size_bytes": out_wav.stat().st_size,
            "pass": passed,
        }
        if passed:
            break

    if report_json is not None:
        report_json.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(report_json, rep)
    if not rep.get("pass"):
        raise RuntimeError(
            f"English CĐ2 loudness verification FAILED: LUFS={rep.get('lufs')}, TP={rep.get('true_peak_dbtp')}"
        )
    return rep


def run_chunked_kokoro(
    text: str,
    out_wav: Path,
    voice: str = DEFAULT_VOICE,
    lang: str | None = None,
    speed: float = DEFAULT_SPEED,
    max_chars: int = DEFAULT_MAX_CHARS,
    pause_ms: int = DEFAULT_PAUSE_MS,
    model_dir: Path = DEFAULT_MODEL_DIR,
    report_json: Path | None = None,
    checkpoint_dir: Path | None = None,
    reset_checkpoint: bool = False,
    clean_checkpoint: bool = False,
    norm_wav: Path | None = None,
    loudness_report: Path | None = None,
    tts_factory: Callable[[], Any] | None = None,
) -> dict[str, object]:
    resolved_lang = infer_lang(voice, lang)
    clean_text = re.sub(r"\s+", " ", text.strip())
    chunks = chunk_english_text(clean_text, max_chars=max_chars)
    if not chunks:
        raise ValueError("Input text produced 0 chunks")

    ckpt_dir = checkpoint_dir or (out_wav.parent / f".{out_wav.stem}_ckpt")
    if reset_checkpoint and ckpt_dir.exists():
        shutil.rmtree(ckpt_dir)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    text_sha256 = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
    manifest_path = ckpt_dir / "manifest.json"
    expected_meta = {
        "provider": "kokoro-onnx",
        "voice": voice,
        "lang": resolved_lang,
        "speed": speed,
        "max_chars": max_chars,
        "num_chunks": len(chunks),
        "text_sha256": text_sha256,
    }
    if manifest_path.exists():
        existing_meta = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key, val in expected_meta.items():
            if existing_meta.get(key) != val:
                raise ValueError(
                    f"Checkpoint mismatch on '{key}' in {ckpt_dir} "
                    f"(expected {val!r}, found {existing_meta.get(key)!r}). "
                    "Pass --reset-checkpoint or use a different --checkpoint-dir."
                )
    else:
        _write_json_atomic(manifest_path, expected_meta)

    kokoro: Any = None
    load_sec = 0.0
    chunk_stats: list[dict[str, object]] = []
    t_total_synth = time.monotonic()
    wav_paths: list[Path] = []
    resumed_count = 0
    synthesized_count = 0

    for idx, ch in enumerate(chunks, start=1):
        chunk_wav = ckpt_dir / f"chunk_{idx:04d}.wav"
        existing_dur = _is_valid_wav(chunk_wav)
        if existing_dur is not None:
            wav_paths.append(chunk_wav)
            resumed_count += 1
            chunk_stats.append(
                {
                    "index": idx,
                    "chars": len(ch),
                    "words": len(ch.split()),
                    "synth_sec": 0.0,
                    "audio_sec": existing_dur,
                    "rtf": 0.0,
                    "resumed": True,
                }
            )
            print(
                f"[kokoro_en] chunk {idx}/{len(chunks)}: RESUMED from checkpoint ({existing_dur}s)",
                flush=True,
            )
            continue

        if kokoro is None:
            t_load = time.monotonic()
            if tts_factory is not None:
                kokoro = tts_factory()
            else:
                from kokoro_onnx import Kokoro  # type: ignore[import-not-found]

                model_path, voices_path = ensure_kokoro_models(model_dir)
                kokoro = Kokoro(str(model_path), str(voices_path))
            load_sec = round(time.monotonic() - t_load, 2)

        t0 = time.monotonic()
        samples, sr = kokoro.create(ch, voice=voice, speed=speed, lang=resolved_lang)
        if int(sr) != DEFAULT_SAMPLE_RATE:
            raise RuntimeError(f"Expected {DEFAULT_SAMPLE_RATE} Hz from Kokoro, got {sr} Hz")
        tmp_wav = ckpt_dir / f"chunk_{idx:04d}.tmp.wav"
        _write_pcm16_wav(samples, int(sr), tmp_wav)
        os.replace(tmp_wav, chunk_wav)
        synth_sec = round(time.monotonic() - t0, 2)
        dur_sec = _is_valid_wav(chunk_wav)
        if dur_sec is None:
            raise RuntimeError(f"Synthesized chunk {chunk_wav} is empty or invalid WAV")
        wav_paths.append(chunk_wav)
        synthesized_count += 1
        chunk_stats.append(
            {
                "index": idx,
                "chars": len(ch),
                "words": len(ch.split()),
                "synth_sec": synth_sec,
                "audio_sec": dur_sec,
                "rtf": round(synth_sec / dur_sec, 3) if dur_sec > 0 else None,
                "resumed": False,
            }
        )
        print(
            f"[kokoro_en] chunk {idx}/{len(chunks)}: {len(ch)} chars -> {dur_sec}s audio in {synth_sec}s",
            flush=True,
        )

    tmp_out = out_wav.with_suffix(".tmp.wav")
    total_dur = concat_wavs(wav_paths, tmp_out, pause_ms=pause_ms)
    os.replace(tmp_out, out_wav)

    if clean_checkpoint and ckpt_dir.exists():
        shutil.rmtree(ckpt_dir, ignore_errors=True)

    with wave.open(str(out_wav), "rb") as wf:
        out_sr = wf.getframerate()

    loudness_info: dict[str, Any] | None = None
    if norm_wav is not None:
        loudness_info = pre_normalize_en_wav(out_wav, norm_wav, report_json=loudness_report)

    total_synth_sec = round(time.monotonic() - t_total_synth, 2)
    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    report: dict[str, object] = {
        "provider": "kokoro-onnx",
        "voice": voice,
        "lang": resolved_lang,
        "speed": speed,
        "out_wav": str(out_wav),
        "sample_rate": out_sr,
        "checkpoint_dir": str(ckpt_dir),
        "bytes": out_wav.stat().st_size,
        "total_words": len(clean_text.split()),
        "num_chunks": len(chunks),
        "resumed_chunks": resumed_count,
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
    if loudness_info is not None:
        report["loudness"] = loudness_info
    if report_json is not None:
        report_json.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomic(report_json, report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Chunked Kokoro-82M v1.0 ONNX English TTS runner with checkpoint/resume and CĐ2 pre-normalize"
    )
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--out-wav", type=Path, required=True)
    parser.add_argument("--norm-wav", type=Path, default=None, help="Optional CĐ2 pre-normalized WAV output")
    parser.add_argument("--loudness-report", type=Path, default=None)
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--checkpoint-dir", type=Path, default=None)
    parser.add_argument("--reset-checkpoint", action="store_true")
    parser.add_argument("--clean-checkpoint", action="store_true")
    parser.add_argument("--voice", default=DEFAULT_VOICE)
    parser.add_argument("--lang", default=None)
    parser.add_argument("--speed", type=float, default=DEFAULT_SPEED)
    parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    parser.add_argument("--pause-ms", type=int, default=DEFAULT_PAUSE_MS)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()

    text = args.text_file.read_text(encoding="utf-8")
    report = run_chunked_kokoro(
        text=text,
        out_wav=args.out_wav,
        voice=args.voice,
        lang=args.lang,
        speed=args.speed,
        max_chars=args.max_chars,
        pause_ms=args.pause_ms,
        model_dir=args.model_dir,
        report_json=args.report_json,
        checkpoint_dir=args.checkpoint_dir,
        reset_checkpoint=args.reset_checkpoint,
        clean_checkpoint=args.clean_checkpoint,
        norm_wav=args.norm_wav,
        loudness_report=args.loudness_report,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "chunks"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
