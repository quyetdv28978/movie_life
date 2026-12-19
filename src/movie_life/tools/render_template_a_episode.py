"""Render a verified Template A Highlight episode after a representative motion sample passes."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
import time
from pathlib import Path
from typing import Any

from movie_life.motion_templates import render_evidence_beat
from movie_life.render import (
    align_captions_with_stt,
    align_captions_with_tts_chunks,
    build_youtube_chapters,
    check_ass_reading_speed,
    extend_caption_reading_time,
    format_youtube_chapters,
    probe_media_duration,
    self_review_render,
    validate_ass_audio_sync,
    validate_ass_layout,
    write_ass_subtitles,
)

FPS = 30

DUYET_HIGHLIGHTS = {
    30: "Ta không chốt cứng một năm.",
    31: "cho nhổ bia tám chữ",
    32: "năm một nghìn tám trăm sáu mươi tám",
    33: "Ba mươi ba năm, từ bản án đến phục nguyên.",
}


def _sha256(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _write_json(path: Path, value: dict[str, Any]) -> None:
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    pending.replace(path)


def _sample_range(frame_edges: list[int]) -> tuple[int, int]:
    lengths = [end - start for start, end in zip(frame_edges, frame_edges[1:])]
    ranked = sorted(range(len(lengths)), key=lengths.__getitem__, reverse=True)
    longest = ranked[0]
    for other in ranked[1:]:
        first, last = sorted((longest, other))
        ranges = [
            (lo, hi)
            for lo in range(first + 1)
            for hi in range(last + 1, len(frame_edges))
            if 60 * FPS <= frame_edges[hi] - frame_edges[lo] <= 90 * FPS
        ]
        if ranges:
            return min(ranges, key=lambda span: abs((frame_edges[span[1]] - frame_edges[span[0]]) - 70 * FPS))
    single = [
        (lo, hi)
        for lo in range(longest + 1)
        for hi in range(longest + 1, len(frame_edges))
        if 60 * FPS <= frame_edges[hi] - frame_edges[lo] <= 90 * FPS
    ]
    if single:
        return min(single, key=lambda span: abs((frame_edges[span[1]] - frame_edges[span[0]]) - 70 * FPS))
    raise ValueError("No contiguous 60–90 s sample contains the longest beat")


def _highlight(text: str) -> str:
    sentences = re.split(r"(?<=[.!?…])\s+", " ".join(text.split()))
    for sentence in sentences:
        if 28 <= len(sentence) <= 92:
            return sentence
    first = sentences[0]
    return first if len(first) <= 92 else first[:92].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def _highlight_window(
    phrase: str, cues: list[dict[str, Any]], beat_start: float, beat_duration: float,
) -> tuple[float, float]:
    tokens = []
    times = []
    for cue in cues:
        words = re.findall(r"\w+", cue["text"].casefold())
        if not words:
            continue
        start, end = cue["start_sec"], cue["end_sec"]
        total = sum(map(len, words))
        offset = 0
        for word in words:
            word_start = start + (end - start) * offset / total
            offset += len(word)
            word_end = start + (end - start) * offset / total
            tokens.append(word)
            times.append((word_start, word_end))

    target = re.findall(r"\w+", phrase.casefold())
    for index in range(len(tokens) - len(target) + 1):
        if tokens[index:index + len(target)] == target:
            start = max(0.0, times[index][0] - beat_start)
            end = min(beat_duration, times[index + len(target) - 1][1] - beat_start)
            if end - start >= 1 / FPS:
                return start, end
    raise ValueError(f"Cannot anchor highlighted phrase to aligned narration: {phrase!r}")


def _check_freeze(video: Path) -> list[float]:
    # The cropped desk excludes the changing narration subtitles.
    process = subprocess.run(
        ["ffmpeg", "-v", "info", "-threads", "2", "-filter_threads", "2", "-i", str(video),
         "-an", "-vf", "crop=iw:trunc(ih*0.70/2)*2:0:0,freezedetect=n=0.0001:d=3", "-f", "null", "-"],
        check=True, capture_output=True, text=True,
    )
    return [float(value) for value in re.findall(r"freeze_start: ([\d.]+)", process.stderr)]


def _motion_pass(review: dict[str, Any]) -> bool:
    motion = review["motion_check"]
    return (review["status"] == "pass" and bool(motion.get("windows"))
            and motion["slideshow_risk"] in {"low", "medium"}
            and motion["mean_exact_dup_ratio"] < 0.20 and not review["freeze_starts_sec"])


def render(args: argparse.Namespace) -> None:
    args.output.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    script_sha = _sha256(args.script)
    if script_sha != args.script_sha or script_sha != manifest["script_sha256"]:
        raise ValueError("CĐ0 SHA-256 mismatch")
    if _sha256(args.audio) != args.audio_sha:
        raise ValueError("Source audio file SHA-256 mismatch")
    script = json.loads(args.script.read_text(encoding="utf-8"))
    beats = script["beats"]
    items = sorted(manifest["items"], key=lambda item: int(item["beat"]))
    if [int(item["beat"]) for item in items] != [int(beat["beat"]) for beat in beats]:
        raise ValueError("Locked CĐ1 manifest does not match script beat IDs")
    images = []
    for item in items:
        image = args.images / Path(item["file"]).name
        if _sha256(image) != item["sha256"]:
            raise ValueError(f"CĐ1 SHA-256 mismatch: {image}")
        images.append(image)
    print(f"Verified CĐ0 {script_sha} and {len(images)} locked CĐ1 PNGs", flush=True)

    tts = json.loads(args.tts_report.read_text(encoding="utf-8"))
    audio_duration = float(tts["audio_duration_sec"])
    file_duration = probe_media_duration(args.audio)
    if file_duration is None or abs(audio_duration - file_duration) > 0.12:
        raise ValueError("Locked audio duration disagrees with TTS report")
    stt = json.loads(args.stt_words.read_text(encoding="utf-8"))["words"] if args.stt_words else None
    if stt:
        cues, spans = align_captions_with_stt(
            script_spec=script, stt_words=stt, max_chars_per_line=42, max_lines=2, audio_dur=audio_duration,
        )
    else:
        cues, spans = align_captions_with_tts_chunks(
            script_spec=script, tts_report=tts, max_chars_per_line=42, max_lines=2, audio_dur=audio_duration,
        )
    frame_edges = [0] + [round(end * FPS) for _, end in spans[:-1]] + [math.ceil(file_duration * FPS)]
    if len(frame_edges) != len(beats) + 1 or any(b <= a for a, b in zip(frame_edges, frame_edges[1:])):
        raise ValueError("Invalid TTS-aligned beat timeline")

    ass = args.output / "template_a.ass"
    original_ass = args.output / "before_readcheck.ass"
    write_ass_subtitles(cues, original_ass, play_res=(1920, 1080), auto_split=False)
    aligned_cues = cues
    if args.locked_ass is None:
        cues = extend_caption_reading_time(cues)
        write_ass_subtitles(cues, ass, play_res=(1920, 1080), auto_split=False)
    else:
        ass_bytes = args.locked_ass.read_bytes()
        if hashlib.sha256(ass_bytes).hexdigest() != args.locked_ass_sha:
            raise ValueError("Locked ASS SHA-256 mismatch")
        ass.write_bytes(ass_bytes)
    sync = validate_ass_audio_sync(ass, tts_report=tts, stt_words=stt, script_spec=script, audio_dur=audio_duration)
    if sync["status"] != "pass":
        raise ValueError(f"Subtitle gate failed: {sync['violations']}")
    readchecks = {}
    for pad in (0.45, 0.35):
        readchecks[str(pad)] = {
            "before": check_ass_reading_speed(original_ass, pad_sec=pad, max_reported_cues=None),
            "after": check_ass_reading_speed(ass, pad_sec=pad, max_reported_cues=None),
        }
    reading = readchecks["0.45"]["after"]
    _write_json(args.output / "subtitles_report.json", {
        "ass_sha256": _sha256(ass), "sync": sync, "readcheck": readchecks,
    })
    if args.locked_ass is not None:
        if reading["total_cues"] != args.locked_ass_cues or reading["flashed_count"]:
            raise ValueError(
                f"Locked ASS needs 0/{args.locked_ass_cues} flashed cues at 0.45 s. "
                f"Found {reading['flashed_count']}/{reading['total_cues']}"
            )
        if violations := validate_ass_layout(ass, expected_resolution="1920x1080"):
            raise ValueError(f"Locked ASS layout gate failed: {violations}")
    elif any("over_max_cps" in cue["reasons"] for cue in reading["flashed_cues"]):
        raise ValueError("Subtitle reading speed exceeds 21 CPS")
    elif any(len(cue["text"].splitlines()) > 2 or any(len(line) > 42 for line in cue["text"].splitlines())
             for cue in cues):
        raise ValueError("Subtitle exceeds 42 characters per line or two lines per cue")
    print(f"Subtitle sync max delta {sync['max_abs_delta_sec']} s. "
          f"Readcheck (0.45 s): {reading['flashed_count']} / {reading['total_cues']}", flush=True)

    dependencies = [args.script, args.manifest, args.tts_report, ass, Path(__file__),
                    Path(__file__).parents[1] / "motion_templates.py"]
    if args.stt_words:
        dependencies.append(args.stt_words)
    fingerprint = hashlib.sha256(
        ("".join(map(_sha256, dependencies)) + args.audio_sha).encode("ascii")
    ).hexdigest()
    lo, hi = _sample_range(frame_edges)
    sample_report = args.output / "sample_report.json"
    if args.mode == "full":
        approved = json.loads(sample_report.read_text(encoding="utf-8"))
        if (approved["fingerprint"] != fingerprint or not _motion_pass(approved)
                or _sha256(args.output / "template_a_sample.mp4") != approved["sha256"]):
            raise ValueError("Matching Template A motion sample has not passed")
        lo, hi = 0, len(beats)

    started = time.monotonic()
    clips = args.output / "clips" / fingerprint
    clips.mkdir(parents=True, exist_ok=True)
    paths = []
    highlights = []
    for index in range(lo, hi):
        beat, image = beats[index], images[index]
        path = clips / f"beat_{index + 1:03}.mp4"
        text = str(beat.get("narration_display") or beat["narration_tts"])
        phrase = DUYET_HIGHLIGHTS.get(int(beat["beat"])) if script.get("ep_id") == "an_xua_tap6_le_van_duyet" else None
        phrase = phrase or _highlight(text)
        beat_start = frame_edges[index] / FPS
        beat_duration = (frame_edges[index + 1] - frame_edges[index]) / FPS
        window = _highlight_window(
            phrase, [cue for cue in aligned_cues if cue["beat_idx"] == index], beat_start, beat_duration,
        )
        highlights.append({"beat": beat["beat"], "text": phrase, "start_sec": beat_start + window[0],
                           "end_sec": beat_start + window[1]})
        if not path.is_file():
            pending = path.with_suffix(".tmp.mp4")
            title = f"HỒ SƠ LỊCH SỬ · {beat.get('section') or beat['beat']}"
            title = title if len(title) <= 46 else title[:45].rstrip() + "…"
            render_evidence_beat(
                {"motion": "highlight", "doc_image": str(image), "doc_title": title,
                 "highlight_text": phrase, "excerpt_text": text},
                pending, beat_text=text, beat_start_sec=beat_start, duration_sec=beat_duration,
                continuous_highlight=True, ass_path=ass, highlight_window=window,
            )
            pending.replace(path)
        paths.append(path)
        print(f"Beat {index + 1}/{len(beats)} ready in {time.monotonic() - started:.1f} s", flush=True)

    concat = clips / f"{args.mode}.txt"
    concat.write_text("".join(f"file '{path.name}'\n" for path in paths), encoding="utf-8")
    length = (frame_edges[hi] - frame_edges[lo]) / FPS
    audio_start = frame_edges[lo] / FPS
    video = args.output / f"template_a_{args.mode}.mp4"
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "1", "-i", str(concat),
    ]
    if args.mode == "sample":
        cmd += ["-ss", str(audio_start)]
    cmd += ["-i", str(args.audio), "-map", "0:v:0", "-map", "1:a:0", "-t", f"{length:.9f}", "-c:v", "copy"]
    cmd += ["-c:a", "copy"] if args.mode == "full" else ["-c:a", "aac", "-b:a", "192k"]
    subprocess.run([*cmd, "-movflags", "+faststart", str(video)], check=True)
    rendering_seconds = round(time.monotonic() - started, 1)
    review = self_review_render(
        video, expected_resolution="1920x1080", expected_duration_sec=length,
        ass_path=ass if args.mode == "full" else None, max_chars_per_line=42,
        tts_report=tts if args.mode == "full" else None,
        script_spec=script if args.mode == "full" else None,
        narration_duration_sec=audio_duration if args.mode == "full" else None,
        fail_on_error=False, fail_on_slideshow_risk=True,
    )
    review.update(
        freeze_starts_sec=_check_freeze(video), fingerprint=fingerprint, sha256=_sha256(video),
        duration_sec=round(length, 3), selected_beats=[lo + 1, hi], render_wall_sec=rendering_seconds,
        projected_full_render_sec=round(rendering_seconds * frame_edges[-1] / (frame_edges[hi] - frame_edges[lo])),
        script_sha256=script_sha, source_audio_sha256=args.audio_sha, readcheck=readchecks, subtitle_sync=sync, highlights=highlights,
    )
    _write_json(args.output / f"{args.mode}_report.json", review)
    if not _motion_pass(review):
        raise RuntimeError(f"Template A {args.mode} motion/self-review gate failed")
    if args.mode == "full":
        chapters = build_youtube_chapters(
            beats, [{"start_sec": edge / FPS} for edge in frame_edges[:-1]],
        )
        (args.output / "chapters.txt").write_text(format_youtube_chapters(chapters) + "\n", encoding="utf-8")
    print(f"Template A {args.mode} PASS: {video} SHA-256 {review['sha256']}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("sample", "full"))
    for name in ("script", "manifest", "images", "audio", "tts-report", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--script-sha", required=True)
    parser.add_argument("--audio-sha", required=True)
    parser.add_argument("--stt-words", type=Path)
    parser.add_argument("--locked-ass", type=Path)
    parser.add_argument("--locked-ass-sha")
    parser.add_argument("--locked-ass-cues", type=int)
    args = parser.parse_args()
    if args.locked_ass is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", args.locked_ass_sha or "") or not (args.locked_ass_cues or 0) > 0:
            parser.error("--locked-ass requires --locked-ass-sha and a positive --locked-ass-cues")
    elif args.locked_ass_sha is not None or args.locked_ass_cues is not None:
        parser.error("--locked-ass-sha and --locked-ass-cues require --locked-ass")
    render(args)


if __name__ == "__main__":
    main()
