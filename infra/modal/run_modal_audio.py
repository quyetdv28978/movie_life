#!/usr/bin/env python3
"""Local CLI client for Modal Serverless GPU CĐ2 TTS + CĐ3 PhoWhisper STT.

Features:
- Normalizes Vietnamese narration locally using movie_life's M-09 normalize_vi_tts
  and chunk_vietnamese_text before dispatching to Modal T4 GPU (`movie-life-gpu`).
- Hard monthly free-tier budget guard (default $25.00/month safety cap under Modal's
  $30/month free Starter credit, tracked per YYYY-MM in modal_usage_ledger.json).
- Automatic 2-layer fallback to local VPS CPU runners when budget cap is reached
  OR when Modal returns any billing/quota/network error.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from modal_budget import BudgetError, ModalBudget, RECONCILIATION_SOURCES

ROOT = Path(__file__).resolve().parents[2]
for cand in (ROOT / "src", ROOT / "benchmarks"):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from korva_long_tts import chunk_vietnamese_text  # noqa: E402
from movie_life.text_norm import assert_no_raw_digits, normalize_vi_tts  # noqa: E402

APP_NAME = "movie-life-gpu"
DEFAULT_LEDGER_PATH = Path(
    os.environ.get(
        "MODAL_USAGE_LEDGER",
        str(ROOT / "work/_shared_cd34_cache/modal_usage_ledger.json"),
    )
)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _call_modal(function: str, **kwargs: Any) -> dict[str, Any]:
    import modal

    return modal.Function.from_name(APP_NAME, function).remote(**kwargs)


def _extract_narration_from_script(script_path: Path) -> str:
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    if isinstance(spec.get("narration"), str) and spec["narration"].strip():
        return spec["narration"].strip()
    beats = spec.get("beats") or []
    parts = [str(b.get("narration") or b.get("text") or "").strip() for b in beats]
    text = " ".join(p for p in parts if p)
    if not text:
        raise ValueError(f"No narration text found in {script_path}")
    return text


def _run_local_cpu_tts(
    provider: str,
    voice: str,
    norm_text: str,
    out_wav: Path,
    out_report: Path | None,
    max_chars: int,
    pause_ms: int,
) -> None:
    """Fallback to the existing local VPS CPU TTS runners."""
    cache = ROOT / "work/_shared_cd34_cache"
    tmp_txt = out_wav.with_suffix(".fallback_input.txt")
    _write_atomic(tmp_txt, norm_text.encode("utf-8"))
    try:
        if provider == "korva-tts":
            py = cache / "korva_venv/bin/python"
            script = ROOT / "benchmarks/korva_long_tts.py"
        elif provider == "vieneu-v3-turbo":
            py = cache / "vieneu_venv/bin/python"
            script = ROOT / "benchmarks/vieneu_long_tts.py"
        elif provider == "zerotts":
            py = cache / "zerotts_venv/bin/python"
            script = ROOT / "benchmarks/zerotts_long_tts.py"
        else:
            raise ValueError(f"Unsupported fallback provider: {provider}")

        py_exec = str(py) if py.is_file() else sys.executable
        cmd = [
            py_exec,
            str(script),
            "--text-file",
            str(tmp_txt),
            "--voice",
            voice,
            "--out-wav",
            str(out_wav),
            "--max-chars",
            str(max_chars),
            "--pause-ms",
            str(pause_ms),
        ]
        if out_report:
            cmd.extend(["--report-json", str(out_report)])
        print(f"[modal_guard] Running local CPU fallback: {' '.join(cmd)}", flush=True)
        subprocess.run(cmd, check=True, env={**os.environ, "MODAL_TTS_ENABLED": "0"})
    finally:
        tmp_txt.unlink(missing_ok=True)


def _run_local_cpu_stt(wav_path: Path, tier: str, out_stt_json: Path | None) -> None:
    """Fallback to local CPU PhoWhisper benchmark/runner."""
    cache_py = ROOT / "work/_shared_cd34_cache/venv/bin/python"
    py_exec = str(cache_py) if cache_py.is_file() else sys.executable
    out_target = out_stt_json or wav_path.with_suffix(".phowhisper.json")
    cmd = [
        py_exec,
        str(ROOT / "benchmarks/b1b_phowhisper_stt.py"),
        "--audio",
        str(wav_path),
        "--tiers",
        tier,
        "--out",
        str(out_target),
    ]
    print(f"[modal_guard] Running local CPU STT fallback: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run CĐ2 TTS + CĐ3 PhoWhisper STT on Modal T4 GPU with $25/mo free-tier cap & CPU fallback"
    )
    parser.add_argument("--provider", choices=("korva-tts", "vieneu-v3-turbo", "zerotts"), help="TTS provider (M-11)")
    parser.add_argument("--voice", help="M-11 voice name (e.g. huu_dat, 'Hải Đăng', 'Thanh Bình', tiendat)")
    src_group = parser.add_mutually_exclusive_group()
    src_group.add_argument("--text-file", type=Path, help="Plain UTF-8 narration text file")
    src_group.add_argument("--script-json", type=Path, help="movie_life CĐ0 script JSON")
    src_group.add_argument("--text", type=str, help="Inline narration text (smoke tests)")
    src_group.add_argument("--stt-only-wav", type=Path, help="Skip TTS and run PhoWhisper STT on existing WAV")
    src_group.add_argument("--batch-pool-json", type=Path, help="Batch-fill missing pool/<sha>.wav items via Modal T4")
    parser.add_argument("--max-chars", type=int, default=260, help="Max chars per TTS chunk (default 260)")
    parser.add_argument("--pause-ms", type=int, default=220, help="Silence between chunks in ms")
    parser.add_argument("--out-wav", type=Path, help="Output PCM16 WAV path")
    parser.add_argument("--out-tts-report", type=Path, help="Output tts_report.json path")
    parser.add_argument("--run-stt", action="store_true", help="Also run PhoWhisper STT on GPU")
    parser.add_argument("--stt-tier", default="medium", choices=("medium", "large"))
    parser.add_argument("--out-stt-json", type=Path, help="Output phowhisper_stt.json path")
    parser.add_argument("--cap-usd", default=os.environ.get("MODAL_MONTHLY_CAP_USD", "25.00"),
                        help="Monthly cap in USD (default and maximum: 25.00)")
    parser.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER_PATH, help="Monthly spend ledger JSON path")
    parser.add_argument(
        "--no-fallback-cpu",
        action="store_true",
        help="Fail instead of falling back to local CPU if Modal is unavailable or over cap",
    )
    parser.add_argument("--reconcile-spent-usd", help="Verified current UTC month spend including resolved holds")
    parser.add_argument("--reconcile-source", choices=RECONCILIATION_SOURCES)
    parser.add_argument("--reconcile-evidence", help="Reference to usage/billing or verified AGY record")
    parser.add_argument("--reconciled-by", help="Operator who verified all usage, including outstanding holds")
    args = parser.parse_args()
    try:
        budget = ModalBudget(args.ledger, args.cap_usd)
        if args.reconcile_spent_usd is not None:
            if not all((args.reconcile_source, args.reconcile_evidence, args.reconciled_by)):
                parser.error("Reconciliation requires source, evidence and operator")
            if args.provider or any(getattr(args, attr) is not None for attr in (
                "text_file", "script_json", "text", "stt_only_wav", "batch_pool_json",
            )):
                parser.error("Run reconciliation separately from TTS/STT")
            budget.reconcile(args.reconcile_spent_usd, args.reconcile_source,
                             args.reconcile_evidence, args.reconciled_by)
            print("[modal_guard] Verified usage reconciled for the current UTC month.", flush=True)
            return
    except BudgetError as exc:
        parser.error(str(exc))

    t0 = time.monotonic()
    wav_bytes: bytes | None = None
    wav_path_for_stt: Path | None = args.stt_only_wav or args.out_wav

    if args.batch_pool_json:
        req = json.loads(args.batch_pool_json.read_text(encoding="utf-8"))
        provider = str(req["provider"])
        voice = str(req["voice"])
        pool_dir = Path(req["pool_dir"])
        items = list(req.get("items") or [])
        if not items:
            return
        texts = [str(it["text"]) for it in items]
        shas = [str(it["sha"]) for it in items]
        try:
            res, call_usd, month_usd = budget.call(
                f"batch_tts:{provider}",
                lambda: _call_modal(
                    "synthesize_chunks", provider=provider, voice=voice, chunks=texts,
                    pause_ms=0, return_per_chunk_wavs=True,
                ),
                lambda result: result["report"]["total_synth_sec"],
            )
        except BudgetError as exc:
            print(f"[modal_guard] {exc}; falling back to CPU.", flush=True)
            raise SystemExit(2) from exc
        chunk_wavs = res.get("chunk_wavs") or []
        if len(chunk_wavs) != len(shas):
            raise RuntimeError(f"Expected {len(shas)} chunk WAVs from Modal, got {len(chunk_wavs)}")
        pool_dir.mkdir(parents=True, exist_ok=True)
        for sha, wav_b in zip(shas, chunk_wavs):
            _write_atomic(pool_dir / f"{sha}.wav", wav_b)
        report = res["report"]
        print(
            f"[modal_tts] Filled {len(shas)} pool chunks ({report['total_duration_sec']}s audio) in "
            f"{report['total_synth_sec']}s GPU (RTF={report['overall_rtf']}x, device={report['device']}, "
            f"est=${call_usd:.4f}, month=${month_usd:.4f}/${budget.cap / 1_000_000:.2f})",
            flush=True,
        )
        return

    if args.stt_only_wav:
        wav_bytes = args.stt_only_wav.read_bytes()
    else:
        if not args.provider or not args.voice or not args.out_wav:
            parser.error("--provider, --voice, and --out-wav are required unless --stt-only-wav is set")
        if args.script_json:
            raw_text = _extract_narration_from_script(args.script_json)
        elif args.text_file:
            raw_text = args.text_file.read_text(encoding="utf-8")
        elif args.text:
            raw_text = args.text
        else:
            parser.error("Provide one of --script-json, --text-file, --text, or --stt-only-wav")

        norm_text = normalize_vi_tts(raw_text)
        assert_no_raw_digits(norm_text)
        chunks = chunk_vietnamese_text(norm_text, max_chars=args.max_chars)
        if not chunks:
            raise ValueError("Input text produced 0 chunks")

        try:
            res, call_usd, month_usd = budget.call(
                f"tts:{args.provider}",
                lambda: _call_modal(
                    "synthesize_chunks", provider=args.provider, voice=args.voice,
                    chunks=chunks, pause_ms=args.pause_ms,
                ),
                lambda result: result["report"]["total_synth_sec"],
            )
            wav_bytes = res["wav_bytes"]
            report = res["report"]
            report.update(out_wav=str(args.out_wav), wall_sec=round(time.monotonic() - t0, 2),
                          est_cost_usd=call_usd, month_est_usd=month_usd)
            _write_atomic(args.out_wav, wav_bytes)
            if args.out_tts_report:
                _write_atomic(
                    args.out_tts_report,
                    (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
            print(
                f"[modal_tts] Done: {report['total_duration_sec']}s audio in {report['total_synth_sec']}s GPU "
                f"(wall {report['wall_sec']}s, RTF={report['overall_rtf']}x, device={report['device']}, "
                f"est=${call_usd:.4f}, month=${month_usd:.4f}).",
                flush=True,
            )
        except Exception as exc:
            if args.no_fallback_cpu:
                if isinstance(exc, BudgetError):
                    print(f"[modal_guard] {exc}", file=sys.stderr)
                    raise SystemExit(2) from exc
                raise
            print(f"[modal_guard] {type(exc).__name__}: {exc}; falling back to CPU TTS.", flush=True)
            _run_local_cpu_tts(
                args.provider, args.voice, norm_text, args.out_wav, args.out_tts_report, args.max_chars, args.pause_ms
            )
            wav_bytes = args.out_wav.read_bytes()

    if args.run_stt or args.stt_only_wav:
        if wav_bytes is None:
            raise RuntimeError("No WAV audio available for STT")
        try:
            t_stt = time.monotonic()
            stt_res, call_usd, month_usd = budget.call(
                f"stt:{args.stt_tier}",
                lambda: _call_modal("transcribe_phowhisper", wav_bytes=wav_bytes, tier=args.stt_tier),
                lambda result: result["elapsed_sec"],
            )
            stt_res["wall_sec"] = round(time.monotonic() - t_stt, 2)
            stt_res["est_cost_usd"] = call_usd
            stt_res["month_est_usd"] = month_usd
            if args.out_stt_json:
                _write_atomic(
                    args.out_stt_json,
                    (json.dumps(stt_res, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
            print(
                f"[modal_stt] Done: {stt_res['audio_duration_sec']}s -> {stt_res['word_count']} words in "
                f"{stt_res['elapsed_sec']}s GPU (wall {stt_res['wall_sec']}s, RTF={stt_res['rtf']}x, "
                f"est=${call_usd:.4f}, month=${month_usd:.4f}/${budget.cap / 1_000_000:.2f})",
                flush=True,
            )
        except Exception as exc:
            if args.no_fallback_cpu:
                if isinstance(exc, BudgetError):
                    print(f"[modal_guard] {exc}", file=sys.stderr)
                    raise SystemExit(2) from exc
                raise
            print(f"[modal_guard] Modal STT error ({type(exc).__name__}: {exc}) — falling back to CPU.", flush=True)
            assert wav_path_for_stt is not None
            _run_local_cpu_stt(wav_path_for_stt, args.stt_tier, args.out_stt_json)


if __name__ == "__main__":
    main()
