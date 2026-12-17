#!/usr/bin/env python3
"""Prepare the locked WAV and ASS using the episode's M-20 voice plan."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("script", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--aspect", choices=("16:9", "9:16"), default="16:9")
    args = parser.parse_args()

    script_path = args.script.resolve(strict=True)
    root = script_path.parents[2]
    ep_id = script_path.stem.removesuffix("_script")
    work = root / "work" / ep_id
    raw_script = script_path.read_bytes()
    if hashlib.sha256(raw_script).hexdigest() != args.sha256:
        parser.error("CĐ0 SHA-256 mismatch")
    plan_path = work / "template_plan.json"
    pilot = script_path.parent.name == "que_van_phong"
    provider, voice = "korva-tts", "huu_dat"
    if pilot and (args.aspect != "9:16" or not plan_path.is_file()):
        parser.error("Que Văn Phòng requires a 9:16 M-20 plan")
    if args.aspect == "16:9" or plan_path.exists():
        plan = json.loads(plan_path.read_text())
        if plan["cd0Sha256"] != args.sha256 or plan["aspect"] != args.aspect:
            parser.error(f"M-20 plan must match the CĐ0 SHA and {args.aspect} format")
        expected_provider, expected_voice = ("zerotts", "tiendat") if pilot else (provider, voice)
        voice_plan = plan.get("voiceM11")
        if voice_plan != {"provider": expected_provider, "voice": expected_voice}:
            parser.error(f"M-20 plan must use {expected_provider}/{expected_voice}")
        provider, voice = voice_plan["provider"], voice_plan["voice"]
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
        _align_norm_tokens,
        align_captions_with_stt,
        align_captions_with_tts_chunks,
        compute_token_wer,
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
    if tts["voice"] != voice:
        raise ValueError(f"Expected {voice} voice per M-20 plan")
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
    loudness = normalize_cd2_wav(raw_wav, master, sample_rate_hz=48000 if pilot else 24000)
    duration = loudness["duration_sec"]
    subprocess.run([
        *modal, "--stt-only-wav", str(master), "--stt-tier", "medium", "--out-stt-json", str(stt_path),
    ], check=True)
    stt = json.loads(stt_path.read_text())
    tts["audio_duration_sec"] = duration
    words = stt["words"]
    wer = compute_token_wer(
        _align_norm_tokens(narration), _align_norm_tokens(" ".join(word["word"] for word in words)),
    )
    candidate = ass.with_name(f".{ass.stem}.candidate.ass")
    methods = [("tts_chunk_anchored", align_captions_with_tts_chunks, tts)]
    if words and wer <= 0.35:
        methods.insert(0, ("phowhisper_medium", align_captions_with_stt, words))
    for method, align, anchors in methods:
        cues, spans = align(script, anchors, max_chars_per_line=max_chars, max_lines=2, audio_dur=duration)
        write_ass_subtitles(cues, candidate, play_res=play_res, auto_split=False, safe_zone=safe_zone)
        layout = validate_ass_layout(candidate, expected_resolution=resolution)
        sync = validate_ass_audio_sync(candidate, tts_report=tts, script_spec=script, audio_dur=duration)
        print(f"{method}: WER={wer:.3f}, layout={len(layout)}, sync={sync['status']}", flush=True)
        if not layout and sync["status"] == "pass":
            break
    else:
        raise ValueError(f"CĐ3 gate failed: {layout[:3]}, {sync.get('violations', [])[:3]}")

    candidate.replace(ass)
    manifest = {
        "ep_id": ep_id, "script_sha256": args.sha256, "provider": provider, "voice": voice,
        "audio_duration_sec": duration, "master_wav": str(master.relative_to(work)), "master_wav_sha256": digest(master),
        "loudness": loudness, "ass": str(ass.relative_to(work)), "ass_sha256": digest(ass),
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
