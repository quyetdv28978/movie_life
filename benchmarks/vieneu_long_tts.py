#!/usr/bin/env python3
"""Chunked VieNeu-TTS v3 Turbo (Apache-2.0) runner with SHA-256 chunk cache & resume.

Supports all approved commercial VieNeu v3 Turbo voices (Xuân Vĩnh, Hải Đăng,
Ngọc Linh, Mỹ Duyên, etc.), pre-TTS glossary pronunciation via normalize_vi_tts,
and SHA-256 content-addressed chunk caching (pool/<sha256>.wav) so script edits
reuse unchanged chunks without re-synthesizing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import resource
import shutil
import subprocess
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
for cand in (ROOT / "src", ROOT / "benchmarks", Path("/repo/src"), Path("/repo/benchmarks")):
    if cand.is_dir() and str(cand) not in sys.path:
        sys.path.insert(0, str(cand))

from korva_long_tts import _is_valid_wav, _write_json_atomic, chunk_vietnamese_text, concat_wavs  # noqa: E402
from movie_life.text_norm import assert_no_raw_digits, normalize_vi_tts  # noqa: E402

APPROVED_CHANNEL_VOICES: dict[str, tuple[str, str]] = {
    "an_xua": ("korva-tts", "huu_dat"),
    "sach_vi": ("korva-tts", "huu_dat"),
    "ky_an_chau_a": ("vieneu-v3-turbo", "Thanh Bình"),
    "bong_da_vi": ("zerotts", "tiendat"),
    "moxe": ("vieneu-v3-turbo", "Hải Đăng"),
    "wowfacts": ("vieneu-v3-turbo", "Hải Đăng"),
    "que_van_phong": ("zerotts", "tiendat"),
    "dia_kinh_te": ("zerotts", "quangminh"),
    "quy_mo_vu_tru": ("zerotts", "giahuy"),
    "ho_so_di_vat": ("zerotts", "giahuy"),
}

VIENEU_V3_TURBO_BACKBONE_REPO = "pnnbao-ump/VieNeu-TTS-v3-Turbo"
ALLOWED_COMMERCIAL_BACKBONE_REPOS = frozenset({VIENEU_V3_TURBO_BACKBONE_REPO})
FORBIDDEN_NONCOMMERCIAL_MODEL_MARKERS = ("0.3b", "0.3-b", "v2", "v4", "proprietary")
# Legacy voices.json (v1/v2/0.3B) carries CC BY-NC 4.0 — strictly banned for commercial monetization.
FORBIDDEN_LEGACY_CC_BY_NC_VOICES = frozenset({"Binh", "Tuyen", "Vinh", "Doan", "Ly", "Ngoc"})
VIENEU_V3_TURBO_ATTRIBUTION = "Giọng đọc: VieNeu-TTS v3 Turbo (Apache-2.0) — github.com/pnnbao97/VieNeu-TTS"


def assert_commercial_vieneu_guard(
    voice: str,
    *,
    tts: Any | None = None,
    backbone_repo: str | None = None,
) -> str:
    """Fail-closed commercial license guard: allow ONLY VieNeu-TTS v3 Turbo (Apache-2.0).

    Explicitly blocks 0.3B / v1 / v2 (CC BY-NC 4.0), legacy voices.json preset IDs,
    and v4 proprietary models from entering the commercial pipeline.
    """
    v_clean = (voice or "").strip()
    if v_clean in FORBIDDEN_LEGACY_CC_BY_NC_VOICES:
        raise ValueError(
            f"Blocked non-commercial legacy VieNeu voice {v_clean!r} (voices.json CC BY-NC 4.0). "
            "Use official VieNeu-TTS v3 Turbo (Apache-2.0) presets from voices_v3_turbo.json only."
        )
    repo = (backbone_repo or (getattr(tts, "backbone_repo", None) if tts is not None else None) or "").strip()
    if repo:
        repo_low = repo.lower()
        if any(m in repo_low for m in FORBIDDEN_NONCOMMERCIAL_MODEL_MARKERS) or repo not in ALLOWED_COMMERCIAL_BACKBONE_REPOS:
            raise ValueError(
                f"Blocked non-commercial/unsupported VieNeu backbone {repo!r}. "
                f"Commercial pipeline strictly allows ONLY {sorted(ALLOWED_COMMERCIAL_BACKBONE_REPOS)} "
                "(0.3B/v2 CC BY-NC and v4 proprietary are forbidden)."
            )
    return repo or VIENEU_V3_TURBO_BACKBONE_REPO


def _safe_voice_slug(voice_id: str) -> str:
    norm = unicodedata.normalize("NFKD", str(voice_id or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", norm).strip("_") or "voice"


def chunk_content_sha256(voice: str, chunk_text: str) -> str:
    """Content-addressed key for a single normalized VieNeu v3 Turbo chunk."""
    payload = f"vieneu-v3-turbo-v1|{voice.strip()}|{chunk_text}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _copy_atomic(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + f".{os.getpid()}.tmp")
    shutil.copy2(src, tmp)
    os.replace(tmp, dst)


def _ensure_pcm16_wav(src_wav: Path, dst_wav: Path) -> float:
    """Ensure saved chunk WAV is standard PCM16 readable by Python's wave module."""
    dur = _is_valid_wav(src_wav)
    if dur is not None:
        os.replace(src_wav, dst_wav)
        return dur
    conv_tmp = src_wav.with_suffix(".pcm16.wav")
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(src_wav),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(conv_tmp),
        ],
        check=True,
    )
    src_wav.unlink(missing_ok=True)
    dur2 = _is_valid_wav(conv_tmp)
    if dur2 is None:
        raise RuntimeError(f"Synthesized chunk {dst_wav} is empty or invalid WAV after PCM16 conversion")
    os.replace(conv_tmp, dst_wav)
    return dur2


def _find_preview_ref_wav(voice_name: str, voices_dir: Path | None = None) -> Path | None:
    slug = _safe_voice_slug(voice_name)
    roots = [d for d in (voices_dir, ROOT / "voices", Path("/repo/voices")) if d is not None]
    for base in roots:
        pdir = base / "previews" / "vieneu-v3-turbo"
        for stem in (voice_name, slug):
            cand = pdir / f"{stem}.wav"
            if cand.is_file() and cand.stat().st_size > 44:
                return cand
    return None


def _resolve_vieneu_voice(tts: Any, voice_name: str, voices_dir: Path | None = None) -> Any:
    """Resolve preset voice strictly; auto-enroll from verified preview WAV if missing from assets."""
    wanted = (voice_name or "").strip()
    if not wanted:
        raise ValueError("Voice name cannot be empty")

    if hasattr(tts, "get_preset_voice"):
        try:
            return tts.get_preset_voice(wanted)
        except Exception:
            pass

    if hasattr(tts, "list_preset_voices"):
        for item in tts.list_preset_voices():
            if isinstance(item, (list, tuple)) and len(item) >= 2:
                label, vid = str(item[0]), str(item[1])
            else:
                label = vid = str(item)
            clean_head = label.split("—")[0].replace("⭐", "").strip()
            if wanted in (vid.strip(), label.strip(), clean_head):
                return tts.get_preset_voice(vid)

    ref_wav = _find_preview_ref_wav(wanted, voices_dir=voices_dir)
    if ref_wav is not None:
        if hasattr(tts, "add_voice"):
            try:
                tts.add_voice(wanted, ref_audio=str(ref_wav), denoise=False, save=True)
            except OSError:
                tts.add_voice(wanted, ref_audio=str(ref_wav), denoise=False, save=False)
            return tts.get_preset_voice(wanted)
        return {"ref_audio": str(ref_wav)}

    raise ValueError(f"VieNeu v3 Turbo voice {wanted!r} not found in presets or preview reference WAVs")


def run_chunked_vieneu(
    text: str,
    out_wav: Path,
    voice: str = "Đức Trí",
    max_chars: int = 300,
    pause_ms: int = 180,
    report_json: Path | None = None,
    checkpoint_dir: Path | None = None,
    cache_dir: Path | None = None,
    glossary_path: Path | None = None,
    voices_dir: Path | None = None,
    reset_checkpoint: bool = False,
    clean_checkpoint: bool = False,
    tts_factory: Callable[[], Any] | None = None,
) -> dict[str, object]:
    voice = voice.strip()
    if not voice:
        raise ValueError("Voice name cannot be empty")
    assert_commercial_vieneu_guard(voice)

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
        "provider": "vieneu-v3-turbo",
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
    voice_obj: Any = None
    load_sec = 0.0
    chunk_stats: list[dict[str, object]] = []
    t_total_synth = time.monotonic()
    wav_paths: list[Path] = []
    resumed_count = 0
    cache_hit_count = 0
    synthesized_count = 0

    if tts_factory is None:
        try:
            assert_commercial_vieneu_guard(voice)
            modal_dir = str(ROOT / "infra/modal")
            if modal_dir not in sys.path:
                sys.path.insert(0, modal_dir)
            from modal_tts_bridge import prefill_missing_chunks_via_modal  # type: ignore[import-not-found]

            prefill_missing_chunks_via_modal(
                "vieneu-v3-turbo", voice, chunks, chunk_shas, pool_dir, is_valid_wav_fn=_is_valid_wav
            )
        except ValueError:
            raise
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
            print(f"[vieneu_long] chunk {idx}/{len(chunks)}: RESUMED ({existing_dur}s)", flush=True)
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
                f"[vieneu_long] chunk {idx}/{len(chunks)}: SHA-CACHE HIT ({pool_dur}s, sha={c_sha[:10]})",
                flush=True,
            )
            continue

        if tts is None:
            t_load = time.monotonic()
            if tts_factory is not None:
                tts = tts_factory()
            else:
                from vieneu import Vieneu  # type: ignore[import-not-found]

                tts = Vieneu()
            assert_commercial_vieneu_guard(voice, tts=tts)
            voice_obj = _resolve_vieneu_voice(tts, voice, voices_dir=voices_dir)
            load_sec = round(time.monotonic() - t_load, 2)
            rss_now = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
            print(f"[vieneu_long] Loaded VieNeu v3 Turbo (voice={voice!r}) in {load_sec}s, rss={rss_now}MB", flush=True)

        t0 = time.monotonic()
        if isinstance(voice_obj, dict) and set(voice_obj.keys()) == {"ref_audio"}:
            audio = tts.infer(ch, ref_audio=voice_obj["ref_audio"])
        else:
            audio = tts.infer(ch, voice=voice_obj)
        tmp_wav = ckpt_dir / f"chunk_{idx:04d}.tmp.wav"
        tts.save(audio, str(tmp_wav))
        dur_sec = _ensure_pcm16_wav(tmp_wav, chunk_wav)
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
            f"[vieneu_long] chunk {idx}/{len(chunks)}: {len(ch)} chars -> {dur_sec}s audio in {synth_sec}s (rss={rss_mb}MB)",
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
        "provider": "vieneu-v3-turbo",
        "backbone_repo": VIENEU_V3_TURBO_BACKBONE_REPO,
        "license": "Apache-2.0",
        "description_attribution": VIENEU_V3_TURBO_ATTRIBUTION,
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
    parser = argparse.ArgumentParser(description="Chunked VieNeu-TTS v3 Turbo runner with SHA-256 chunk cache & resume")
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--out-wav", type=Path, required=True)
    parser.add_argument("--report-json", type=Path, default=None)
    parser.add_argument("--checkpoint-dir", type=Path, default=None)
    parser.add_argument("--cache-dir", type=Path, default=None, help="Shared SHA-256 chunk WAV cache directory")
    parser.add_argument("--glossary", type=Path, default=None)
    parser.add_argument("--reset-checkpoint", action="store_true")
    parser.add_argument("--clean-checkpoint", action="store_true")
    parser.add_argument("--voice", default="Đức Trí")
    parser.add_argument("--max-chars", type=int, default=300)
    parser.add_argument("--pause-ms", type=int, default=180)
    args = parser.parse_args()

    text = args.text_file.read_text(encoding="utf-8")
    report = run_chunked_vieneu(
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
