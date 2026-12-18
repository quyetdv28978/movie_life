#!/usr/bin/env python3
"""Prepare the locked WAV and ASS using the episode's M-20 voice plan."""
from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

STT_WER_LIMIT = 0.15
_TONE_MARKS = "\u0300\u0301\u0303\u0309\u0323"
_OPEN_VOWEL_PAIR = re.compile(rf"([ou])([{_TONE_MARKS}])([aey])$")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize_tone_position(token: str) -> str:
    # Treat tòa/toà, hòe/hoè and thúy/thuý as spelling variants.
    decomposed = unicodedata.normalize("NFD", token)
    match = _OPEN_VOWEL_PAIR.search(decomposed)
    if match and match[1] + match[3] in {"oa", "oe", "uy"}:
        decomposed = decomposed[:match.start()] + match[1] + match[3] + match[2]
    return unicodedata.normalize("NFC", decomposed)


def reconcile_stt(stt: dict, narration: str, audio_duration: float) -> dict:
    """Compare heard words with the locked narration without replacing STT output."""
    from movie_life.render import _align_norm_tokens, compute_token_wer

    reference = [_normalize_tone_position(token) for token in _align_norm_tokens(narration)]
    words = stt["words"]
    heard_text = " ".join(word["word"] for word in words)
    heard = [_normalize_tone_position(token) for token in _align_norm_tokens(heard_text)]
    wer = compute_token_wer(reference, heard)
    # A suffix insertion remains a failure even when it fits the WER budget.
    edits = SequenceMatcher(None, reference, heard, autojunk=False).get_opcodes()
    tail_junk_word_count = 0
    if edits:
        _, ref_start, ref_end, heard_start, heard_end = edits[-1]
        tail_junk_word_count = max(0, (heard_end - heard_start) - (ref_end - ref_start))

    previous_start = 0.0
    timestamps_valid = True
    zero_duration_word_count = 0
    for word in words:
        start, end = float(word["start"]), float(word["end"])
        zero_duration_word_count += start == end
        if not (math.isfinite(start) and math.isfinite(end)
                and previous_start <= start < end <= audio_duration + 0.02):
            timestamps_valid = False
        previous_start = start
    return {
        **stt,
        "timeline_reconciled": bool(
            reference and heard and timestamps_valid
            and tail_junk_word_count == 0 and zero_duration_word_count == 0
            and wer <= STT_WER_LIMIT
        ),
        "reconciliation": {
            "reference_word_count": len(reference),
            "heard_word_count": len(heard),
            "wer": wer,
            "wer_limit": STT_WER_LIMIT,
            "timestamps_valid": timestamps_valid,
            "tail_junk_word_count": tail_junk_word_count,
            "zero_duration_word_count": zero_duration_word_count,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--aspect", choices=("16:9", "9:16"), default="16:9")
    parser.add_argument("--audio-tempo", type=float, default=1.0,
                        help="Pitch-preserving narration tempo before STT (0.5–1.0)")
    args = parser.parse_args()

    if not 0.5 <= args.audio_tempo <= 1.0:
        parser.error("--audio-tempo must be between 0.5 and 1.0")

    script_path = args.script.resolve(strict=True)
    root = script_path.parents[2]
    ep_id = script_path.stem.removesuffix("_script")
    work = root / "work" / ep_id
    raw_script = script_path.read_bytes()
    if hashlib.sha256(raw_script).hexdigest() != args.sha256:
        parser.error("CĐ0 SHA-256 mismatch")
    plan_path = work / "template_plan.json"
    channel = script_path.parent.name
    pilot = channel == "que_van_phong"
    is_m20 = plan_path.is_file()
    provider, voice = {
        "que_van_phong": ("zerotts", "tiendat"),
        "dia_kinh_te": ("zerotts", "quangminh"),
        "quy_mo_vu_tru": ("zerotts", "giahuy"),
        "ho_so_di_vat": ("zerotts", "giahuy"),
        "ky_an_chau_a": ("vieneu-v3-turbo", "Thanh Bình"),
        "moxe": ("vieneu-v3-turbo", "Hải Đăng"),
    }.get(channel, ("korva-tts", "huu_dat"))
    if pilot and (args.aspect != "9:16" or not is_m20):
        parser.error("Que Văn Phòng requires a 9:16 M-20 plan")
    if args.aspect == "16:9" or is_m20:
        plan = json.loads(plan_path.read_text())
        if plan["cd0Sha256"] != args.sha256 or plan["aspect"] != args.aspect:
            parser.error(f"M-20 plan must match the CĐ0 SHA and {args.aspect} format")
        voice_plan = plan.get("voiceM11") or {}
        if (voice_plan.get("provider"), voice_plan.get("voice")) != (provider, voice):
            parser.error(f"M-20 plan must use {provider}/{voice}")
        master = work / plan["masterAudioWav"]
        ass = work / plan["captionsAss"]
        tts_path = work / plan["ttsReportJson"]
    else:
        master = work / f"{ep_id}_{voice}.wav"
        ass = work / f"{ep_id}.ass"
        tts_path = work / "tts_report.json"

    play_res, max_chars = ((1080, 1920), 28) if args.aspect == "9:16" else ((1920, 1080), 44)
    resolution = f"{play_res[0]}x{play_res[1]}"
    safe_zone = "multiplatform" if args.aspect == "9:16" else "standard"

    sys.path[:0] = [str(root / "src"), str(work.parent / "_shared_cd34_cache")]
    from cd2_loudnorm_gate import normalize_cd2_wav
    from movie_life.render import (
        align_captions_with_stt,
        align_captions_with_tts_chunks,
        check_ass_reading_speed,
        extend_caption_reading_time,
        validate_ass_audio_sync,
        validate_ass_layout,
        write_ass_subtitles,
    )

    script = json.loads(raw_script)
    narration = "\n".join(beat["narration_tts"] for beat in script["beats"])
    for path in (master, ass, tts_path):
        if not path.resolve().is_relative_to(work):
            parser.error("M-20 audio and caption paths must stay in the episode directory")
        path.parent.mkdir(parents=True, exist_ok=True)
    narration_path = work / "narration_tts.txt"
    narration_path.write_text(narration + "\n", encoding="utf-8")
    raw_wav = master.with_name("raw_episode.wav")
    stt_path = master.with_name("phowhisper_stt.json")
    modal = [sys.executable, str(root / "infra/modal/run_modal_audio.py"), "--no-fallback-cpu"]
    subprocess.run([
        *modal, "--provider", provider, "--voice", voice, "--text-file", str(narration_path),
        "--out-wav", str(raw_wav), "--out-tts-report", str(tts_path),
    ], check=True)
    tts = json.loads(tts_path.read_text())
    if (tts.get("provider"), tts.get("voice")) != (provider, voice):
        raise ValueError(f"Expected {provider}/{voice} per M-20 plan")
    if pilot:
        ort = tts.get("ort") or {}
        if (
            tts.get("provider") != provider
            or tts.get("runner") != "modal-t4-gpu"
            or tts.get("sample_rate") != 48000
            or ort.get("onnxruntime_version") != "1.20.2"
            or ort.get("actual_provider") != "CUDAExecutionProvider"
        ):
            raise ValueError("ZeroTTS requires a Modal T4 report with 48 kHz and ORT 1.20.2 on CUDA")
    normalization_input = raw_wav
    if args.audio_tempo != 1.0:
        normalization_input = raw_wav.with_name("paced_episode.wav")
        subprocess.run([
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(raw_wav), "-af", f"atempo={args.audio_tempo}", str(normalization_input),
        ], check=True)
        for chunk in tts["chunks"]:
            chunk["audio_sec"] /= args.audio_tempo
        tts["pause_ms"] = round(tts.get("pause_ms", 0) / args.audio_tempo)
        tts["audio_tempo"] = args.audio_tempo
    sample_rate = 48000 if provider in {"zerotts", "vieneu-v3-turbo"} else 24000
    loudness = normalize_cd2_wav(normalization_input, master, sample_rate_hz=sample_rate)
    duration = loudness["duration_sec"]
    subprocess.run([
        *modal, "--stt-only-wav", str(master), "--stt-tier", "medium", "--out-stt-json", str(stt_path),
    ], check=True)
    stt = reconcile_stt(json.loads(stt_path.read_text()), narration, duration)
    stt_tmp = stt_path.with_suffix(f".{os.getpid()}.tmp")
    stt_tmp.write_text(json.dumps(stt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stt_tmp.replace(stt_path)
    print(
        f"CĐ3 STT timeline_reconciled={stt['timeline_reconciled']} "
        f"{stt['reconciliation']} tail_filter={stt.get('tail_filter')}",
        flush=True,
    )
    stt_options = stt.get("stt_options") or {}
    if is_m20 and (
        stt_options.get("vad_filter") is not True
        or stt_options.get("condition_on_previous_text") is not False
        or stt_options.get("no_speech_threshold") != 0.6
        or not stt.get("tail_silence_trimmed")
    ):
        raise ValueError("CĐ3 M-20 requires deployed PhoWhisper with tail trim and VAD settings")
    if is_m20 and not stt["timeline_reconciled"]:
        raise ValueError(f"CĐ3 M-20 STT gate failed: {stt['reconciliation']}")

    tts["audio_duration_sec"] = duration
    words = stt["words"]
    wer = stt["reconciliation"]["wer"]
    candidate = ass.with_name(f".{ass.stem}.candidate.ass")
    methods = [("tts_chunk_anchored", align_captions_with_tts_chunks, tts)]
    if words and wer <= 0.35:
        methods.insert(0, ("phowhisper_medium", align_captions_with_stt, words))
    for method, align, anchors in methods:
        cues, spans = align(script, anchors, max_chars_per_line=max_chars, max_lines=2, audio_dur=duration)
        if is_m20:
            cues = extend_caption_reading_time(cues, max_line_chars=max_chars)
        write_ass_subtitles(cues, candidate, play_res=play_res, auto_split=False, safe_zone=safe_zone)
        layout = validate_ass_layout(candidate, expected_resolution=resolution)
        sync = validate_ass_audio_sync(
            candidate, tts_report=tts, script_spec=script, audio_dur=duration,
        )
        print(f"{method}: WER={wer:.3f}, layout={len(layout)}, sync={sync['status']}", flush=True)
        reading = check_ass_reading_speed(candidate)
        if not layout and sync["status"] == "pass" and (not is_m20 or not reading["flashed_count"]):
            break
    else:
        raise ValueError(f"CĐ3 gate failed: {layout[:3]}, {sync.get('violations', [])[:3]}, {reading['flashed_cues'][:3]}")

    candidate.replace(ass)
    tts["total_duration_sec"] = duration
    tts_tmp = tts_path.with_suffix(f".{os.getpid()}.tmp")
    tts_tmp.write_text(json.dumps(tts, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tts_tmp.replace(tts_path)
    manifest = {
        "ep_id": ep_id, "script_sha256": args.sha256, "provider": provider, "voice": voice,
        "audio_duration_sec": duration, "master_wav": str(master.relative_to(work)), "master_wav_sha256": digest(master),
        "loudness": loudness, "ass": str(ass.relative_to(work)), "ass_sha256": digest(ass),
        "ass_reading_speed": reading, "timeline_reconciled": stt["timeline_reconciled"],
        "stt_json": str(stt_path.relative_to(work)), "stt_sha256": digest(stt_path),
        "ass_layout_violations": layout, "ass_sync": sync, "stt_wer": wer, "alignment": method,
        "beat_windows": spans, "tts_gpu_sec": tts.get("total_synth_sec"),
        "stt_gpu_sec": stt.get("elapsed_sec"), "stt_compute_type": stt.get("compute_type"),
    }
    receipt = work / "cd23_manifest.json"
    tmp = receipt.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(receipt)


if __name__ == "__main__":
    main()
