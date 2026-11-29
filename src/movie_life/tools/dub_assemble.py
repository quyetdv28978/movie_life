"""Time-shift assembler for srt2speech chunks + EBU R128 loudnorm + bed mux.

Keeps vendored ``src/movie_life/tools/srt2speech/`` untouched. Instead of
overlaying overflowing cues onto the next cue (which mixes words together),
``compute_shifted_schedule`` pushes subsequent cues forward when the previous
cue's audio extends past their ``start_ms``, records per-cue shifts in
``manifest.json``, normalizes to -14 LUFS / <= -1.0 dBTP, and extends the
video bed if the shifted audio exceeds video duration.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

from movie_life.render import (
    _loudnorm_filter,
    _measure_loudness,
    _probe_loudnorm_stats,
    _run_with_tp_guard,
)


def _probe_duration_ms(media_path: Path) -> int:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return int(round(float(res.stdout.strip()) * 1000))


def _read_wav_pcm(wav_path: Path) -> tuple[int, int, int, bytes]:
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        rate = wf.getframerate()
        frames = wf.readframes(wf.getnframes())
    return rate, channels, sampwidth, frames


def compute_shifted_schedule(
    chunks: list[dict[str, Any]],
    *,
    min_gap_ms: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Return shifted chunk entries and summary metrics without overlapping audio."""
    if not chunks:
        raise ValueError("manifest has no chunks")

    shifted: list[dict[str, Any]] = []
    cursor_ms = 0
    max_shift_ms = 0
    shifted_count = 0

    for i, c in enumerate(chunks):
        orig_start = int(c["start_ms"])
        orig_end = int(c["end_ms"])
        audio_ms = int(c["audio_ms"])

        target_start = orig_start if i == 0 else max(orig_start, cursor_ms + min_gap_ms)
        shift_ms = target_start - orig_start
        if shift_ms > 0:
            shifted_count += 1
        max_shift_ms = max(max_shift_ms, shift_ms)
        shifted_end = max(orig_end + shift_ms, target_start + audio_ms)
        cursor_ms = target_start + audio_ms

        entry = dict(c)
        entry.update(
            {
                "orig_start_ms": orig_start,
                "orig_end_ms": orig_end,
                "shifted_start_ms": target_start,
                "shifted_end_ms": shifted_end,
                "shift_ms": shift_ms,
                "start_ms": target_start,
                "end_ms": shifted_end,
            }
        )
        shifted.append(entry)

    summary = {
        "content_end_ms": cursor_ms,
        "max_shift_ms": max_shift_ms,
        "shifted_cues": shifted_count,
    }
    return shifted, summary


def assemble_shifted_track(
    chunks_dir: Path,
    out_wav: Path,
    *,
    total_ms: int | None = None,
    min_gap_ms: int = 0,
    normalize: bool = True,
    manifest_out: Path | None = None,
) -> dict[str, Any]:
    """Assemble chunk WAVs with ripple time-shift, optional loudnorm, and updated manifest."""
    manifest_path = chunks_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_chunks = manifest.get("chunks") or []
    if not raw_chunks:
        raise ValueError(f"no chunks in {manifest_path}")

    loaded: list[tuple[dict[str, Any], int, int, int, bytes]] = []
    base_fmt: tuple[int, int, int] | None = None
    for c in raw_chunks:
        rate, ch, sw, pcm = _read_wav_pcm(chunks_dir / c["file"])
        if base_fmt is None:
            base_fmt = (rate, ch, sw)
        elif (rate, ch, sw) != base_fmt:
            raise ValueError(f"chunk {c['file']} format {(rate, ch, sw)} != {base_fmt}")
        frame_bytes = ch * sw
        actual_ms = int(round((len(pcm) / frame_bytes) / rate * 1000))
        c_copy = dict(c)
        c_copy["audio_ms"] = actual_ms
        loaded.append((c_copy, rate, ch, sw, pcm))

    assert base_fmt is not None
    rate, ch, sw = base_fmt
    frame_bytes = ch * sw

    shifted_chunks, summary = compute_shifted_schedule(
        [item[0] for item in loaded],
        min_gap_ms=min_gap_ms,
    )
    track_ms = max(total_ms or 0, summary["content_end_ms"])
    total_frames = int(round(track_ms * rate / 1000))
    buf = bytearray(total_frames * frame_bytes)

    for entry, (_, _, _, _, pcm) in zip(shifted_chunks, loaded):
        offset_frames = int(round(entry["shifted_start_ms"] * rate / 1000))
        byte_pos = offset_frames * frame_bytes
        end_pos = byte_pos + len(pcm)
        if end_pos > len(buf):
            buf.extend(b"\x00" * (end_pos - len(buf)))
        buf[byte_pos:end_pos] = pcm

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if normalize:
        with tempfile.TemporaryDirectory() as tmp:
            raw_wav = Path(tmp) / "raw_shifted.wav"
            with wave.open(str(raw_wav), "wb") as wf:
                wf.setnchannels(ch)
                wf.setsampwidth(sw)
                wf.setframerate(rate)
                wf.writeframes(bytes(buf))
            stats = _probe_loudnorm_stats(raw_wav)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    str(raw_wav),
                    "-af",
                    _loudnorm_filter(stats, -2.0),
                    "-c:a",
                    "pcm_s16le",
                    str(out_wav),
                ],
                check=True,
                capture_output=True,
            )
    else:
        with wave.open(str(out_wav), "wb") as wf:
            wf.setnchannels(ch)
            wf.setsampwidth(sw)
            wf.setframerate(rate)
            wf.writeframes(bytes(buf))

    loudness = _measure_loudness(out_wav)
    out_manifest = dict(manifest)
    out_manifest["overflow_strategy"] = "time_shift"
    out_manifest["min_gap_ms"] = min_gap_ms
    out_manifest["track_ms"] = _probe_duration_ms(out_wav)
    out_manifest["shift_summary"] = summary
    out_manifest["loudness"] = loudness
    out_manifest["chunks"] = shifted_chunks

    m_path = manifest_out or out_wav.with_name("manifest.json")
    m_path.write_text(json.dumps(out_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_manifest


def mux_with_bed(
    video_in: Path,
    audio_in: Path,
    out_mp4: Path,
) -> dict[str, Any]:
    """Mux shifted audio onto video bed, extending bed if audio is longer, with TP guard."""
    video_ms = _probe_duration_ms(video_in)
    audio_ms = _probe_duration_ms(audio_in)
    pad_sec = max(0.0, (audio_ms - video_ms) / 1000.0)

    stats = _probe_loudnorm_stats(audio_in)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    def build_cmd(tp_ceiling: float) -> list[str]:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(video_in),
            "-i",
            str(audio_in),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
        ]
        if pad_sec > 0.05:
            cmd += [
                "-vf",
                f"tpad=stop_mode=clone:stop_duration={pad_sec:.3f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                "-crf",
                "18",
            ]
        else:
            cmd += ["-c:v", "copy"]
        cmd += [
            "-af",
            _loudnorm_filter(stats, tp_ceiling),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            str(out_mp4),
        ]
        return cmd

    tp_info = _run_with_tp_guard(build_cmd, out_mp4, loudnorm_applied=True)
    return {
        "video_in_ms": video_ms,
        "audio_in_ms": audio_ms,
        "bed_extended_sec": round(pad_sec, 3) if pad_sec > 0.05 else 0.0,
        "out_mp4_ms": _probe_duration_ms(out_mp4),
        **tp_info,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Assemble shifted srt2speech chunks and mux onto video bed.")
    ap.add_argument("--chunks-dir", type=Path, required=True)
    ap.add_argument("--out-wav", type=Path, required=True)
    ap.add_argument("--video-in", type=Path, default=None)
    ap.add_argument("--out-mp4", type=Path, default=None)
    ap.add_argument("--total-ms", type=int, default=None)
    ap.add_argument("--min-gap-ms", type=int, default=0)
    ap.add_argument("--no-normalize", action="store_true")
    args = ap.parse_args(argv)

    total_ms = args.total_ms
    if total_ms is None and args.video_in is not None:
        total_ms = _probe_duration_ms(args.video_in)

    manifest = assemble_shifted_track(
        args.chunks_dir,
        args.out_wav,
        total_ms=total_ms,
        min_gap_ms=args.min_gap_ms,
        normalize=not args.no_normalize,
    )
    result: dict[str, Any] = {
        "track_ms": manifest["track_ms"],
        "shift_summary": manifest["shift_summary"],
        "track_loudness": manifest["loudness"],
    }
    if args.video_in is not None and args.out_mp4 is not None:
        result["mux"] = mux_with_bed(args.video_in, args.out_wav, args.out_mp4)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
