"""Modal Serverless GPU worker for movie_life CĐ2 TTS & CĐ3 PhoWhisper STT.

Deploy once:
    modal deploy infra/modal/tts_stt_app.py

Runs on NVIDIA T4 GPU (scale-to-zero when idle, persistent HF cache Volume).
Supports all M-11 commercial-safe TTS engines + PhoWhisper CTranslate2 STT:
  - korva-tts (huu_dat) via ONNX Runtime CUDA
  - vieneu-v3-turbo (Hải Đăng, Thanh Bình, Ngọc Linh, Mỹ Duyên, ...) via PyTorch CUDA
  - zerotts (tiendat) via ONNX Runtime CUDA
  - faster-whisper (qbsmlabs/PhoWhisper-{small,medium}, kiendt/PhoWhisper-large-ct2) via CUDA float16
"""

from __future__ import annotations

import io
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

import modal

APP_NAME = "movie-life-gpu"
CACHE_MOUNT = "/cache"
FORBIDDEN_LEGACY_VIENEU_VOICES = frozenset({"Binh", "Tuyen", "Vinh", "Doan", "Ly", "Ngoc"})
PHOWHISPER_MODELS = {
    "medium": "qbsmlabs/PhoWhisper-medium",
    "large": "kiendt/PhoWhisper-large-ct2",
}

app = modal.App(APP_NAME)
hf_volume = modal.Volume.from_name("movie-life-hf-cache", create_if_missing=True)

gpu_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04",
        add_python="3.12",
    )
    .apt_install("ffmpeg", "espeak-ng", "libsndfile1", "git")
    .pip_install(
        "numpy",
        "soundfile",
        "torch>=2.6",
        "korvatts==0.1.3",
        "vieneu==3.8.7",
        "zerotts==0.1.5",
        "faster-whisper==1.2.1",
        # tokenizers 1.0.0 removed get_vocab and breaks ZeroTTS (M-21, #10508).
        "tokenizers>=0.20,<0.22",
    )
    .run_commands(
        "pip uninstall -y onnxruntime || true",
        # Keep the tokenizers pin here too: this later pip install (transformers)
        # must not upgrade tokenizers back to 1.0.0.
        # onnxruntime-gpu pin (#10547): PyPI ORT >=1.27 is built for CUDA 13
        # (1.32.0 needs libcublasLt.so.13) and 1.21-1.26 need CUDA >=12.8, so
        # neither loads on this CUDA 12.4.1 image. 1.20.2 is the last line
        # (the earlier patch pin did not exist on PyPI, #10650)
        # built for CUDA 12.x (any minor) + cuDNN 9, matching this image and
        # keeping VieNeu (PyTorch) / PhoWhisper (CTranslate2, CUDA 12) as-is.
        # Do not bump ORT without also bumping the base image CUDA.
        "pip install --no-cache-dir onnxruntime-gpu==1.20.2 transformers safetensors 'tokenizers>=0.20,<0.22'",
    )
    .env(
        {
            "HF_HOME": f"{CACHE_MOUNT}/hf",
            "HUGGINGFACE_HUB_CACHE": f"{CACHE_MOUNT}/hf/hub",
            "XDG_CACHE_HOME": f"{CACHE_MOUNT}/xdg",
            "TORCH_HOME": f"{CACHE_MOUNT}/torch",
            "KORVATTS_CACHE_DIR": f"{CACHE_MOUNT}/korvatts",
        }
    )
)


def _ensure_pcm16_bytes(src_path: Path) -> tuple[bytes, int, float]:
    """Convert any audio file to mono 16-bit PCM WAV bytes; return (raw_pcm, sample_rate, duration_sec)."""
    out_wav = src_path.with_suffix(".pcm16.wav")
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(src_path),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        check=True,
    )
    with wave.open(str(out_wav), "rb") as wf:
        sr = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
        dur = wf.getnframes() / float(sr) if sr else 0.0
    return frames, sr, dur


def _stitch_pcm16_wav(chunk_pcms: list[bytes], sample_rate: int, pause_ms: int) -> bytes:
    """Stitch mono PCM16 chunks with inter-chunk silence into a single WAV byte buffer."""
    pause_frames = max(0, int(round(sample_rate * pause_ms / 1000.0)))
    silence = b"\x00\x00" * pause_frames
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        for i, pcm in enumerate(chunk_pcms):
            wf.writeframes(pcm)
            if pause_frames and i + 1 < len(chunk_pcms):
                wf.writeframes(silence)
    return buf.getvalue()


def _pcm_to_wav_bytes(pcm: bytes, sample_rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return buf.getvalue()


def _collect_session_providers(obj: Any, _depth: int = 0, _seen: set[int] | None = None) -> list[list[str]]:
    """Best-effort: providers of every ORT session reachable from a TTS object."""
    if _seen is None:
        _seen = set()
    if _depth > 4 or id(obj) in _seen:
        return []
    _seen.add(id(obj))
    get_providers = getattr(obj, "get_providers", None)
    if callable(get_providers):
        try:
            return [[str(p) for p in get_providers()]]
        except Exception:
            return []
    found: list[list[str]] = []
    if isinstance(obj, dict):
        children: Any = obj.values()
    elif isinstance(obj, (list, tuple, set)):
        children = obj
    else:
        children = vars(obj).values() if hasattr(obj, "__dict__") else []
    for child in children:
        found.extend(_collect_session_providers(child, _depth + 1, _seen))
    return found


def _ort_provider_report(tts: Any, engine: str) -> dict[str, Any]:
    """Report the provider ORT actually loaded; fail loud instead of silent CPU.

    A CUDA request that quietly falls back to CPU must never be reported as
    GPU (#10547): raise when CUDA is unavailable or no session runs on it.
    """
    import onnxruntime as ort

    available = [str(p) for p in ort.get_available_providers()]
    session_providers = _collect_session_providers(tts)
    # KorvaTTS exposes the resolved provider directly instead of raw sessions.
    active = getattr(getattr(tts, "sessions", None), "active_provider", None)
    if active and not session_providers:
        session_providers = [[str(active)]]
    report: dict[str, Any] = {
        "onnxruntime_version": str(getattr(ort, "__version__", "unknown")),
        "available_providers": available,
        "session_providers": session_providers,
        "actual_provider": session_providers[0][0] if session_providers and session_providers[0] else None,
    }
    print(f"[tts_stt_app] {engine} ORT provider report: {report}", flush=True)
    if "CUDAExecutionProvider" not in available:
        raise RuntimeError(
            f"{engine}: CUDAExecutionProvider not available in onnxruntime "
            f"{report['onnxruntime_version']} (available={available}); "
            "refusing silent CPU fallback on a GPU worker"
        )
    if not any("CUDAExecutionProvider" in providers for providers in session_providers):
        raise RuntimeError(
            f"{engine}: no ONNX session is running on CUDAExecutionProvider "
            f"(session_providers={session_providers}, available={available}); "
            "refusing to report GPU while running on CPU"
        )
    if engine == "zerotts" and not all(
        providers and providers[0] == "CUDAExecutionProvider" for providers in session_providers
    ):
        raise RuntimeError(f"{engine}: every ONNX session must prefer CUDA (session_providers={session_providers})")
    return report


@app.function(
    image=gpu_image,
    gpu="T4",
    volumes={CACHE_MOUNT: hf_volume},
    timeout=600,
    retries=0,
    # A prior VieNeu/PyTorch call can leave its cuDNN loaded in the process,
    # preventing ORT from loading the matching system cuDNN for ZeroTTS (#10901).
    single_use_containers=True,
)
def synthesize_chunks(
    provider: str,
    voice: str,
    chunks: list[str],
    pause_ms: int = 220,
    return_per_chunk_wavs: bool = False,
) -> dict[str, Any]:
    """Synthesize normalized Vietnamese text chunks on T4 GPU and return WAV bytes + report."""
    if not chunks:
        raise ValueError("chunks must be non-empty")

    prov = provider.strip().lower()
    voice_clean = voice.strip()
    t_total = time.monotonic()
    chunk_pcms: list[bytes] = []
    chunk_stats: list[dict[str, Any]] = []
    sample_rate = 0
    device_used = "cuda"
    ort_report: dict[str, Any] | None = None

    with tempfile.TemporaryDirectory(prefix="modal_tts_") as td:
        tmp_dir = Path(td)

        if prov == "korva-tts":
            import onnxruntime as ort
            from korvatts import TTS  # type: ignore[import-not-found]
            import soundfile as sf

            if hasattr(ort, "preload_dlls"):
                ort.preload_dlls(cuda=True, cudnn=True)
            t_load = time.monotonic()
            tts = TTS(device="gpu")
            load_sec = round(time.monotonic() - t_load, 2)
            ort_report = _ort_provider_report(tts, "korva-tts")
            device_used = str(ort_report["actual_provider"])

            for idx, ch in enumerate(chunks, start=1):
                t0 = time.monotonic()
                wav_arr, _ = tts.synthesize(ch, voice=voice_clean, lang="vi")
                tmp_wav = tmp_dir / f"c_{idx:04d}.wav"
                sf.write(str(tmp_wav), wav_arr, int(getattr(tts, "sample_rate", 44100)), subtype="PCM_16")
                pcm, pcm_sr, dur = _ensure_pcm16_bytes(tmp_wav)
                synth_sec = round(time.monotonic() - t0, 3)
                sample_rate = sample_rate or pcm_sr
                chunk_pcms.append(pcm)
                chunk_stats.append(
                    {
                        "index": idx,
                        "text": ch,
                        "chars": len(ch),
                        "words": len(ch.split()),
                        "synth_sec": synth_sec,
                        "audio_sec": round(dur, 3),
                        "rtf": round(synth_sec / dur, 3) if dur > 0 else None,
                    }
                )

        elif prov == "vieneu-v3-turbo":
            if voice_clean in FORBIDDEN_LEGACY_VIENEU_VOICES:
                raise ValueError(f"Blocked non-commercial legacy VieNeu voice: {voice_clean!r}")
            from vieneu import Vieneu  # type: ignore[import-not-found]

            t_load = time.monotonic()
            tts = Vieneu(device="cuda", backend="pytorch")
            voice_obj = tts.get_preset_voice(voice_clean)
            if voice_obj is None:
                raise ValueError(f"VieNeu v3 Turbo voice not found: {voice_clean!r}")
            load_sec = round(time.monotonic() - t_load, 2)
            device_used = f"pytorch:{getattr(tts, 'backend', 'cuda')}"

            for idx, ch in enumerate(chunks, start=1):
                t0 = time.monotonic()
                audio = tts.infer(ch, voice=voice_obj)
                tmp_wav = tmp_dir / f"c_{idx:04d}.wav"
                tts.save(audio, str(tmp_wav))
                pcm, pcm_sr, dur = _ensure_pcm16_bytes(tmp_wav)
                synth_sec = round(time.monotonic() - t0, 3)
                sample_rate = sample_rate or pcm_sr
                chunk_pcms.append(pcm)
                chunk_stats.append(
                    {
                        "index": idx,
                        "text": ch,
                        "chars": len(ch),
                        "words": len(ch.split()),
                        "synth_sec": synth_sec,
                        "audio_sec": round(dur, 3),
                        "rtf": round(synth_sec / dur, 3) if dur > 0 else None,
                    }
                )

        elif prov == "zerotts":
            import numpy as np
            from huggingface_hub import snapshot_download
            from zerotts import ZeroTTS  # type: ignore[import-not-found]

            t_load = time.monotonic()
            # Flat local_dir avoids HF blob symlinks that fail ORT external-data path validation.
            flat_dir = Path(f"{CACHE_MOUNT}/zerotts_flat")
            if not (flat_dir / "config.json").is_file():
                snapshot_download("zeroweight-ai/ZeroTTS", local_dir=str(flat_dir))
            tts = ZeroTTS(
                str(flat_dir),
                providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
            )
            load_sec = round(time.monotonic() - t_load, 2)
            ort_report = _ort_provider_report(tts, "zerotts")
            device_used = str(ort_report["actual_provider"])

            for idx, ch in enumerate(chunks, start=1):
                t0 = time.monotonic()
                audio_arr = tts.synthesize(ch, voice=voice_clean)
                arr = np.asarray(audio_arr, dtype=np.float32).squeeze()
                if arr.ndim > 1:
                    arr = arr.mean(axis=-1)
                pcm = np.clip(arr * 32767.0, -32768.0, 32767.0).astype("<i2").tobytes()
                pcm_sr = int(getattr(tts, "sample_rate", 48000))
                dur = len(pcm) / (2.0 * pcm_sr)
                synth_sec = round(time.monotonic() - t0, 3)
                sample_rate = sample_rate or pcm_sr
                chunk_pcms.append(pcm)
                chunk_stats.append(
                    {
                        "index": idx,
                        "text": ch,
                        "chars": len(ch),
                        "words": len(ch.split()),
                        "synth_sec": synth_sec,
                        "audio_sec": round(dur, 3),
                        "rtf": round(synth_sec / dur, 3) if dur > 0 else None,
                    }
                )
        else:
            raise ValueError(f"Unsupported provider: {provider!r} (expected korva-tts, vieneu-v3-turbo, zerotts)")

    wav_bytes = _stitch_pcm16_wav(chunk_pcms, sample_rate, pause_ms=pause_ms)
    total_audio_sec = round(
        sum(c["audio_sec"] for c in chunk_stats) + max(0, len(chunk_stats) - 1) * pause_ms / 1000.0,
        3,
    )
    total_synth_sec = round(time.monotonic() - t_total, 2)
    hf_volume.commit()

    result: dict[str, Any] = {
        "wav_bytes": wav_bytes,
        "report": {
            "provider": prov,
            "voice": voice_clean,
            "runner": "modal-t4-gpu",
            "device": str(device_used),
            "ort": ort_report,
            "sample_rate": sample_rate,
            "pause_ms": pause_ms,
            "num_chunks": len(chunks),
            "load_sec": load_sec,
            "total_duration_sec": total_audio_sec,
            "total_synth_sec": total_synth_sec,
            "overall_rtf": round(total_synth_sec / total_audio_sec, 3) if total_audio_sec > 0 else None,
            "chunks": chunk_stats,
        },
    }
    if return_per_chunk_wavs:
        result["chunk_wavs"] = [_pcm_to_wav_bytes(pcm, sample_rate) for pcm in chunk_pcms]
    return result


def _filter_stt_words(
    words: list[dict[str, Any]], audio_duration: float,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    tail_start = len(words)
    while tail_start and words[tail_start - 1]["start"] >= audio_duration:
        tail_start -= 1

    # Inspect the original timestamps before discarding zero-duration words.
    # A run of four words inside 120 ms at the tail can include a fake word
    # with positive duration after several words on the same timestamp.
    for i in range(tail_start - 4, -1, -1):
        start = words[i]["start"]
        if start < audio_duration - 0.5 or i + 4 < tail_start:
            break
        if max(word["end"] for word in words[i:i + 4]) - start <= 0.12:
            tail_start = i

    kept = [word for word in words[:tail_start] if not word["end"] <= word["start"]]
    return kept, {
        "removed_tail_word_count": len(words) - tail_start,
        "removed_nonpositive_duration_word_count": sum(
            word["end"] <= word["start"] for word in words
        ),
    }


@app.function(
    image=gpu_image,
    gpu="T4",
    volumes={CACHE_MOUNT: hf_volume},
    timeout=600,
    retries=0,
    scaledown_window=60,
)
def transcribe_phowhisper(
    wav_bytes: bytes,
    tier: str = "medium",
    language: str = "vi",
    beam_size: int = 5,
) -> dict[str, Any]:
    """Run PhoWhisper CTranslate2 word-timestamp STT on T4 GPU (float16)."""
    if tier not in PHOWHISPER_MODELS:
        raise ValueError(f"Unknown tier {tier!r}; expected one of {sorted(PHOWHISPER_MODELS)}")

    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    model_id = PHOWHISPER_MODELS[tier]
    t0 = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="modal_stt_") as td:
        import numpy as np

        wav_path = Path(td) / "input.wav"
        wav_path.write_bytes(wav_bytes)
        # Decode to 16kHz mono float32 via ffmpeg to avoid PyAV version incompatibilities in faster-whisper.
        pcm16k = subprocess.check_output(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(wav_path),
                "-af",
                "areverse,silenceremove=start_periods=1:start_duration=0.02:"
                "start_threshold=-42dB:start_silence=0.03,areverse",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "f32le",
                "-",
            ]
        )
        audio_np = np.frombuffer(pcm16k, dtype=np.float32)

        model = WhisperModel(
            model_id,
            device="cuda",
            compute_type="float16",
            download_root=f"{CACHE_MOUNT}/hf",
        )
        stt_options = {
            "vad_filter": True,
            "condition_on_previous_text": False,
            "no_speech_threshold": 0.6,
        }
        segments, info = model.transcribe(
            audio_np,
            language=language,
            beam_size=beam_size,
            word_timestamps=True,
            vad_parameters={"min_silence_duration_ms": 350, "threshold": 0.45},
            **stt_options,
        )
        words: list[dict[str, Any]] = []
        for seg in segments:
            if float(getattr(seg, "no_speech_prob", 0.0) or 0.0) > 0.65:
                continue
            for w in getattr(seg, "words", None) or []:
                token = (w.word or "").strip()
                if token:
                    words.append(
                        {
                            "word": token,
                            "start": round(float(w.start), 3),
                            "end": round(float(w.end), 3),
                        }
                    )

    words, tail_filter = _filter_stt_words(words, len(audio_np) / 16000)
    elapsed = round(time.monotonic() - t0, 2)
    audio_dur = round(float(getattr(info, "duration", 0.0)), 3)
    hf_volume.commit()

    return {
        "stage": "cd3_phowhisper_stt",
        "runner": "modal-t4-gpu",
        "tier": tier,
        "model_id": model_id,
        "compute_type": "float16",
        "timeline_reconciled": False,
        "stt_options": stt_options,
        "tail_silence_trimmed": True,
        "tail_filter": tail_filter,
        "status": "ok",
        "audio_duration_sec": audio_dur,
        "elapsed_sec": elapsed,
        "rtf": round(elapsed / audio_dur, 3) if audio_dur > 0 else None,
        "word_count": len(words),
        "transcript": " ".join(word["word"] for word in words),
        "words": words,
    }
