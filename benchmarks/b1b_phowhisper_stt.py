#!/usr/bin/env python3
"""B1b STT Benchmark: PhoWhisper (small -> medium -> large int8) via faster-whisper on CPU.

MUST run inside B0b Docker container (--cpus=2.5 --memory=4g), never directly on VPS host.
Logs WER (when reference transcript provided), RTF, elapsed time, and peak RSS RAM (MB).
"""

from __future__ import annotations

import argparse
import gc
import json
import resource
import time
from pathlib import Path

from movie_life.render import prepare_stt_timeline_wav

# faster-whisper only loads CTranslate2 models (with model.bin), not raw vinai/PhoWhisper-*.
# Verified CT2 repos: qbsmlabs/PhoWhisper-{small,medium,large} (BSD-3-Clause),
# kiendt/PhoWhisper-large-ct2 (MIT), backup qnaug/phowhisper-large-ctranslate2 (Apache-2.0).
MODELS = [
    ("small", "qbsmlabs/PhoWhisper-small"),
    ("medium", "qbsmlabs/PhoWhisper-medium"),
    ("large", "kiendt/PhoWhisper-large-ct2"),
]


def peak_rss_mb() -> float:
    # ru_maxrss is in KB on Linux
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)


def word_error_rate(ref: str, hyp: str) -> float:
    r = ref.lower().split()
    h = hyp.lower().split()
    if not r:
        return 0.0
    dp = [[0] * (len(h) + 1) for _ in range(len(r) + 1)]
    for i in range(len(r) + 1):
        dp[i][0] = i
    for j in range(len(h) + 1):
        dp[0][j] = j
    for i in range(1, len(r) + 1):
        for j in range(1, len(h) + 1):
            cost = 0 if r[i - 1] == h[j - 1] else 1
            dp[i][j] = min(dp[i - 1][j] + 1, dp[i][j - 1] + 1, dp[i - 1][j - 1] + cost)
    return round(dp[len(r)][len(h)] / len(r), 4)


def run_benchmark(
    audio_path: Path,
    ref_text: str | None,
    out_json: Path,
    tiers: set[str] | None = None,
) -> None:
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    out_json.parent.mkdir(parents=True, exist_ok=True)
    rows: list[dict[str, object]] = []
    for label, model_id in MODELS:
        if tiers is not None and label not in tiers:
            continue
        # large int8 uses ~3 GB RAM; only run after small and medium succeed
        if label == "large" and any(r.get("status") != "ok" for r in rows):
            rows.append({"tier": label, "model_id": model_id, "status": "skipped", "reason": "prior tier failed"})
            out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
            continue
        t0 = time.monotonic()
        stt_wav, reconciled = prepare_stt_timeline_wav(audio_path)
        try:
            model = WhisperModel(model_id, device="cpu", compute_type="int8")
            segments, info = model.transcribe(str(stt_wav), language="vi", beam_size=5, word_timestamps=True)
            text = " ".join(seg.text.strip() for seg in segments).strip()
            elapsed = round(time.monotonic() - t0, 2)
            audio_dur = round(float(getattr(info, "duration", 0.0)), 2)
            rtf = round(elapsed / audio_dur, 3) if audio_dur else None
            wer = word_error_rate(ref_text, text) if ref_text else None
            rows.append(
                {
                    "tier": label,
                    "model_id": model_id,
                    "compute_type": "int8",
                    "status": "ok",
                    "audio_duration_sec": audio_dur,
                    "elapsed_sec": elapsed,
                    "rtf": rtf,
                    "wer": wer,
                    "peak_rss_mb": peak_rss_mb(),
                    "transcript_preview": text[:240],
                }
            )
            del model
            gc.collect()
        except Exception as exc:  # noqa: BLE001
            rows.append(
                {
                    "tier": label,
                    "model_id": model_id,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                    "peak_rss_mb": peak_rss_mb(),
                }
            )
        finally:
            if reconciled and stt_wav != audio_path:
                stt_wav.unlink(missing_ok=True)
        # Flush after each tier so OOM on large preserves small/medium results
        out_json.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)

    print(json.dumps(rows, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="B1b PhoWhisper int8 CPU benchmark")
    parser.add_argument("--audio", type=Path, required=True, help="Path to ~2 min Vietnamese audio")
    parser.add_argument("--ref", type=Path, default=None, help="Optional reference transcript .txt")
    parser.add_argument("--out", type=Path, default=Path("benchmarks/b1b_phowhisper_report.json"))
    parser.add_argument("--tiers", default="small,medium,large", help="Comma-separated tiers to run")
    args = parser.parse_args()
    ref_text = args.ref.read_text(encoding="utf-8").strip() if args.ref and args.ref.exists() else None
    tiers = {t.strip() for t in args.tiers.split(",") if t.strip()}
    run_benchmark(args.audio, ref_text, args.out, tiers=tiers)


if __name__ == "__main__":
    main()
