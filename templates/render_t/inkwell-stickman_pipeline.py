#!/usr/bin/env python3
"""Render one 15-second M-13 You Decide sample from script.json."""
import argparse
import gc
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import site
import subprocess
import sys

from movie_life import render
from movie_life.tools.render_t_runner import (
    DEFAULT_BROWSERS_PATH, DEFAULT_LEMO_ROOT, mix_narration_with_sfx, render_lemo_video_bed,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DURATION = 15
VOICE = "Hải Đăng"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *map(str, args)], check=True)


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def voice_track(script, stage, cache):
    from vieneu import Vieneu

    sys.path.insert(0, str(ROOT / "benchmarks"))
    from vieneu_long_tts import run_chunked_vieneu

    engine = None

    def load_engine():
        nonlocal engine
        if engine is None:
            engine = Vieneu()
        return engine

    inputs = []
    filters = []
    reports = []
    for i, beat in enumerate(script["beats"]):
        wav = stage / f"voice-{i}.wav"
        report = run_chunked_vieneu(
            beat.get("narration_tts", beat["narration_display"]),
            wav,
            voice=VOICE,
            cache_dir=cache / "vieneu_pool",
            tts_factory=load_engine,
            voices_dir=cache.parents[1] / "voices",
        )
        source_length = render.probe_media_duration(wav)
        start, end = beat["start_sec"], beat["end_sec"]
        if not source_length:
            raise ValueError(f"Invalid voice WAV for beat {i + 1}")
        min_length = render.required_reading_seconds(beat["narration_display"]) + 0.15
        target = max(min_length, min(source_length, end - start))
        rate = source_length / target
        if target > end - start or not 0.5 <= rate <= 1.5:
            raise ValueError(f"Rewrite beat {i + 1} or give it a longer narration window")
        reports.append({"start_sec": start, "placed_duration_sec": target, "tempo": rate, "tts": report})
        inputs.extend(["-i", wav])
        filters.append(f"[{i}:a]atempo={rate:.6f},aresample=48000,adelay={round(start * 1000)}[v{i}]")
    filters.append(
        "".join(f"[v{i}]" for i in range(len(reports)))
        + f"amix=inputs={len(reports)}:normalize=0,apad=whole_dur={DURATION}[voice]"
    )
    narration = stage / "narration.wav"
    ffmpeg(*inputs, "-filter_complex", ";".join(filters), "-map", "[voice]", "-t", DURATION, narration)
    write_json(stage / "tts_report.json", {"voice": VOICE, "beats": reports})
    del engine
    gc.collect()
    return narration


def mix_audio(narration, stage):
    events = [
        {"type": "clack", "t": t, "gain": 0.43, "pan": -0.12}
        for t in (0.36, 0.96, 1.56, 2.16, 14.45)
    ]
    events.extend([
        {"type": "whoosh", "t": 3.48, "gain": 0.43, "pan": -0.30},
        {"type": "whoosh", "t": 6.19, "gain": 0.45, "pan": 0.30},
        {"type": "heartbeat", "t": 11.88, "gain": 0.52},
        {"type": "heartbeat", "t": 12.94, "gain": 0.56},
        {"type": "click", "t": 13.8, "gain": 0.57, "pan": 0.25},
    ])
    events.extend({"type": "click", "t": t, "gain": 0.68} for t in (12, 13, 14))
    random.seed(5947)
    mix = stage / "mix.wav"
    result = mix_narration_with_sfx(narration, events, DURATION, mix, sfx_gain_db=-11)
    if result["sfx_events_rendered"] != len(events):
        raise ValueError(f"Missing procedural SFX: {result}")
    stats = render._probe_loudnorm_stats(mix)
    if not stats:
        raise ValueError("Could not measure the narration and SFX mix")
    encoded = stage / "mix.m4a"
    gain = 0.0
    for _ in range(3):
        loudness = render._run_with_tp_guard(
            lambda ceiling: [
                "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(mix),
                "-af", f"{render._loudnorm_filter(stats, ceiling)},volume={gain:.3f}dB",
                "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(encoded),
            ],
            encoded,
        )
        error = -14.0 - loudness["loudness_lufs"]
        if abs(error) <= 0.12 and loudness["true_peak_dbtp"] <= -1.0:
            break
        gain += error
    else:
        raise ValueError(f"Encoded audio misses target loudness: {loudness}")
    return encoded, result


def transcribe(audio, stage, cache):
    site.addsitedir(str(cache / "venv/lib/python3.12/site-packages"))
    from faster_whisper import WhisperModel

    wav = stage / "mix-for-stt.wav"
    # Exclude the silent countdown so its effects cannot trigger a second decode.
    ffmpeg("-i", audio, "-t", 12, "-af", "aresample=async=1:first_pts=0", "-ac", 1, "-ar", 16000, wav)
    snapshots = cache / "hf/hub/models--qbsmlabs--PhoWhisper-medium/snapshots"
    model_path = next(p for p in sorted(snapshots.iterdir()) if (p / "model.bin").is_file())
    model = WhisperModel(str(model_path), device="cpu", compute_type="int8", cpu_threads=2, local_files_only=True)
    segments, _ = model.transcribe(
        str(wav), language="vi", beam_size=1, temperature=0.0,
        condition_on_previous_text=False, max_new_tokens=96, word_timestamps=True,
    )
    words = [
        {"word": word.word.strip(), "start": word.start, "end": word.end, "probability": word.probability}
        for segment in segments for word in (segment.words or [])
    ]
    write_json(stage / "phowhisper_stt.json", {"model": "PhoWhisper-medium int8", "words": words})
    return words


def make_subtitles(script, words, narration, stage):
    # Whisper occasionally stretches words across the intentionally silent beat gaps.
    # Bound its timings with the measured speech edges on the isolated narration.
    result = subprocess.run([
        "ffmpeg", "-nostdin", "-hide_banner", "-i", str(narration),
        "-af", "silencedetect=noise=-42dB:d=0.24", "-f", "null", "-",
    ], check=True, capture_output=True, text=True)
    silences = re.findall(r"silence_(?:start|end): ([0-9.]+)", result.stderr)
    edges = [float(value) for value in silences[1:-1]]
    windows = list(zip(edges[::2], edges[1::2]))
    beats = script["beats"]
    if len(windows) != len(beats) or len(edges) != len(beats) * 2:
        raise ValueError(f"Expected four separate narration phrases, got {windows}")
    cuts = [(left[1] + right[0]) / 2 for left, right in zip(windows, windows[1:])]
    bounded = []
    for word in words:
        midpoint = (word["start"] + word["end"]) / 2
        i = sum(midpoint >= cut for cut in cuts)
        onset, offset = windows[i]
        start, end = max(word["start"], onset), min(word["end"], offset)
        if end > start:
            bounded.append({**word, "start": start, "end": end})
    cues, _ = render.align_captions_with_stt(script, bounded, max_chars_per_line=42, audio_dur=DURATION)
    if len(cues) != len(windows):
        raise ValueError("Each beat must fit one subtitle cue")
    evidence = []
    for cue, (onset, offset) in zip(cues, windows):
        if abs(cue["start_sec"] - onset) > 0.3 or abs(cue["end_sec"] - offset) > 0.3:
            raise ValueError(f"PhoWhisper cue did not align with narration: {cue}")
        duration = render.required_reading_seconds(cue["text"].replace("\n", " "))
        start = round(max(0, cue["start_sec"] - 0.12), 2)
        end = round(max(cue["end_sec"], start + duration + 0.02), 2)
        cue.update(start_sec=start, end_sec=end)
        delta = max(abs(start - onset), abs(end - offset))
        evidence.append({
            "text": cue["text"], "voice_start": onset, "voice_end": offset,
            "sub_start": start, "sub_end": end, "max_abs_delta_sec": round(delta, 3),
        })
        if delta > 0.3:
            raise ValueError(f"Cue drift exceeds 0.3s: {evidence[-1]}")
    write_json(stage / "cue_sync.json", {"max_abs_delta_sec": max(c["max_abs_delta_sec"] for c in evidence), "cues": evidence})
    ass = stage / "subtitles.ass"
    render.write_ass_subtitles(
        cues, ass, font_name="Be Vietnam Pro", max_chars_per_line=44,
        safe_zone="multiplatform",
    )
    # Choice cards end at y=1400. The caption occupies the space below them.
    lines = ass.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if line.startswith("Style: Default,"):
            style, _old_margin, encoding = line.rsplit(",", 2)
            lines[i] = f"{style},420,{encoding}"
            break
    ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return ass, bounded


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    args = parser.parse_args()
    stage = args.stage.resolve()
    stage.mkdir(parents=True, exist_ok=True)
    raw_script = args.script.read_bytes()
    script = json.loads(raw_script)
    if (
        script.get("duration_sec") != DURATION
        or len(script.get("beats", [])) != 4
        or len(script["choice"]["options"]) != 2
        or script["choice"]["selected"] not in ("A", "B")
    ):
        raise ValueError("Expected a 15s script with four beats and two options")
    print(f"Script SHA-256 {hashlib.sha256(raw_script).hexdigest()}", flush=True)
    fonts = ROOT / "templates/shorts/fonts"
    demo = stage / "canvas"
    demo.mkdir(exist_ok=True)
    shutil.copyfile(HERE / "inkwell-stickman.html", demo / "index.html")
    shutil.copyfile(fonts / "BeVietnamPro-Bold.ttf", demo / "BeVietnamPro-Bold.ttf")
    (demo / "script.json").write_bytes(raw_script)

    narration = voice_track(script, stage, args.cache)
    audio, sfx = mix_audio(narration, stage)
    words = transcribe(audio, stage, args.cache)
    if not words:
        raise RuntimeError("PhoWhisper returned no speech timestamps")
    ass, words = make_subtitles(script, words, narration, stage)
    print(json.dumps(render.check_ass_reading_speed(ass), ensure_ascii=False), flush=True)

    with (stage / "canvas_readcheck.log").open("w", encoding="utf-8") as log:
        subprocess.run([
            "node", DEFAULT_LEMO_ROOT / "core/render/readcheck.mjs", demo,
            "--size", "1080x1920", "--pad", "0.45", "--min", "0.75",
        ], env={**os.environ, "PLAYWRIGHT_BROWSERS_PATH": DEFAULT_BROWSERS_PATH},
            stdout=log, stderr=subprocess.STDOUT, check=True)
    bed = stage / "canvas.mp4"
    render_lemo_video_bed(demo, bed, fps=30, workers=1, size="1080x1920")
    finish(script, stage, fonts, bed, audio, ass, words, sfx)


def finish(script, stage, fonts, bed, audio, ass, words, sfx):
    output = stage / f"{script['ep_id']}.mp4"
    ffmpeg(
        "-i", bed, "-i", audio, "-map", "0:v:0", "-map", "1:a:0",
        "-filter_threads", 2, "-vf", f"ass={ass}:fontsdir={fonts}",
        "-c:v", "libx264", "-threads", 2, "-preset", "fast", "-crf", 17,
        "-pix_fmt", "yuv420p", "-g", 60, "-frames:v", 450,
        "-c:a", "copy", "-movflags", "+faststart", output,
    )
    review_video(script, stage, output, ass, words, sfx)


def review_video(script, stage, output, ass, words, sfx):
    review = render.self_review_render(
        output, "1080x1920", expected_duration_sec=DURATION, expected_video_frames=450,
        ass_path=ass, max_chars_per_line=44, stt_words=words, script_spec=script,
        max_sync_drift_sec=0.3, fail_on_slideshow_risk=True, fail_on_error=False,
        review_frames_dir=stage / "review_frames",
    )
    readcheck = render.check_ass_reading_speed(ass)
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-show_streams", "-show_format",
        "-of", "json", output,
    ]))
    write_json(stage / "ffprobe.json", probe)
    video = next(stream for stream in probe["streams"] if stream["codec_type"] == "video")
    measured_output = render._measure_loudness(output)
    review.update({
        "readcheck": readcheck, "encoded_loudness": measured_output, "sfx": sfx,
        "cue_sync": json.loads((stage / "cue_sync.json").read_text()),
    })
    write_json(stage / "render_report.json", review)
    if (
        review["status"] != "pass" or review["slideshow_risk"] != "low"
        or review["sync_check"]["status"] != "pass"
        or review["safe_zone_check"]["status"] != "pass" or readcheck["status"] != "pass"
        or video["r_frame_rate"] != "30/1" or video["nb_read_frames"] != "450"
        or float(video["duration"]) != DURATION or float(probe["format"]["duration"]) != DURATION
        or measured_output["tp"] > -1.0 or abs(measured_output["lufs"] + 14) > 0.2
    ):
        raise RuntimeError(f"Quality check failed. See {stage / 'render_report.json'}")
    print(json.dumps({"output": str(output), "loudness": measured_output, "sync": review["sync_check"]}), flush=True)


if __name__ == "__main__":
    main()
