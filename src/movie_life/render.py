"""Thin ffmpeg rendering layer for B2 (60s episode) and B3 (3x 9:16 Shorts) — Zero-Gemini MVP."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

DEFAULT_FONT = "DejaVu Sans"


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc."""
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def write_ass_subtitles(
    segments: list[dict[str, Any]],
    out_ass: Path,
    play_res: tuple[int, int] = (1080, 1920),
    font_name: str = DEFAULT_FONT,
) -> Path:
    """Write a clean V4+ ASS subtitle file from [{start_sec, end_sec, text, style?}] segments."""
    out_ass.parent.mkdir(parents=True, exist_ok=True)
    w, h = play_res
    base_size = 64 if w < h else 54
    hook_size = 76 if w < h else 64
    margin_v = 340 if w < h else 80
    header = (
        "[Script Info]\n"
        "Title: movie_life Subtitles\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font_name},{base_size},&H00FFFFFF,&H000000FF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,4,2,2,70,70,{margin_v},1\n"
        f"Style: HookBold,{font_name},{hook_size},&H0018C5F5,&H000000FF,&H00000000,&H90000000,"
        f"-1,0,0,0,100,100,0,0,1,5,3,5,70,70,{margin_v + 60},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = [header]
    for seg in segments:
        start = format_ass_time(float(seg["start_sec"]))
        end = format_ass_time(float(seg["end_sec"]))
        style = str(seg.get("style", "Default"))
        text = _escape_ass_text(str(seg["text"]).strip())
        if not text:
            continue
        lines.append(f"Dialogue: 0,{start},{end},{style},,0,0,0,,{text}\n")
    out_ass.write_text("".join(lines), encoding="utf-8")
    return out_ass


def probe_media_duration(path: Path) -> float | None:
    """Return media duration in seconds via ffprobe, or None if unavailable."""
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return round(float(res.stdout.strip()), 2)
    except Exception:  # noqa: BLE001
        return None


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def render_b2_episode(
    video_in: Path,
    audio_in: Path,
    out_mp4: Path,
    ass_path: Path | None = None,
    vertical: bool = False,
) -> dict[str, Any]:
    """B2 thin-layer render: loop visual bed to match TTS audio length + burn optional ASS."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    target_w, target_h = (1080, 1920) if vertical else (1920, 1080)
    vf_parts = [
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase",
        f"crop={target_w}:{target_h}",
        "fps=30",
    ]
    if ass_path is not None:
        vf_parts.append(f"ass='{_escape_ffmpeg_filter_path(ass_path)}'")

    cmd = [
        "ffmpeg",
        "-y",
        "-stream_loop",
        "-1",
        "-i",
        str(video_in),
        "-i",
        str(audio_in),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-vf",
        ",".join(vf_parts),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    t0 = time.monotonic()
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "stage": "b2_render",
        "out_mp4": str(out_mp4),
        "bytes": out_mp4.stat().st_size,
        "duration_sec": probe_media_duration(out_mp4),
        "resolution": f"{target_w}x{target_h}",
        "elapsed_sec": elapsed,
    }


def render_b3_shorts(
    source_mp4: Path,
    highlights: list[dict[str, Any]],
    out_dir: Path,
    caption_segments: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """B3 thin-layer render: cut vertical 9:16 Shorts from Muse highlight windows + burn ASS."""
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(highlights, start=1):
        start_sec = float(item["start_sec"])
        end_sec = float(item["end_sec"])
        if start_sec < 0 or end_sec <= start_sec:
            raise ValueError(f"Invalid highlight window #{idx}: {start_sec}..{end_sec}")
        duration = round(end_sec - start_sec, 3)
        hook_title = str(item.get("hook_title", "")).strip()

        # Build shifted ASS subtitles for this highlight window
        short_segs: list[dict[str, Any]] = []
        if hook_title:
            short_segs.append(
                {
                    "start_sec": 0.0,
                    "end_sec": min(3.0, duration),
                    "text": hook_title,
                    "style": "HookBold",
                }
            )
        for seg in caption_segments or []:
            s0 = max(float(seg["start_sec"]), start_sec)
            s1 = min(float(seg["end_sec"]), end_sec)
            if s1 > s0:
                short_segs.append(
                    {
                        "start_sec": round(s0 - start_sec, 2),
                        "end_sec": round(s1 - start_sec, 2),
                        "text": seg["text"],
                        "style": "Default",
                    }
                )

        ass_file = out_dir / f"short_{idx:02d}.ass"
        vf_parts = [
            "scale=1080:1920:force_original_aspect_ratio=increase",
            "crop=1080:1920",
            "fps=30",
        ]
        if short_segs:
            write_ass_subtitles(short_segs, ass_file, play_res=(1080, 1920))
            vf_parts.append(f"ass='{_escape_ffmpeg_filter_path(ass_file)}'")

        out_mp4 = out_dir / f"short_{idx:02d}.mp4"
        cmd = [
            "ffmpeg",
            "-y",
            "-ss",
            str(start_sec),
            "-t",
            str(duration),
            "-i",
            str(source_mp4),
            "-vf",
            ",".join(vf_parts),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
        t0 = time.monotonic()
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        results.append(
            {
                "index": idx,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "hook_title": hook_title,
                "reason": item.get("reason", ""),
                "out_mp4": str(out_mp4),
                "bytes": out_mp4.stat().st_size,
                "duration_sec": probe_media_duration(out_mp4),
                "resolution": "1080x1920",
                "elapsed_sec": round(time.monotonic() - t0, 2),
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="movie_life thin ffmpeg B2/B3 renderer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b2 = sub.add_parser("b2", help="Render B2 episode MP4 from visual + TTS audio + optional ASS")
    p_b2.add_argument("--video", type=Path, required=True)
    p_b2.add_argument("--audio", type=Path, required=True)
    p_b2.add_argument("--out", type=Path, required=True)
    p_b2.add_argument("--ass", type=Path, default=None)
    p_b2.add_argument("--vertical", action="store_true")

    p_b3 = sub.add_parser("b3", help="Cut 9:16 Shorts from source MP4 + highlights JSON")
    p_b3.add_argument("--source", type=Path, required=True)
    p_b3.add_argument("--highlights", type=Path, required=True)
    p_b3.add_argument("--out-dir", type=Path, required=True)
    p_b3.add_argument("--captions", type=Path, default=None)

    args = parser.parse_args()
    if args.cmd == "b2":
        res = render_b2_episode(args.video, args.audio, args.out, args.ass, args.vertical)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        highlights = json.loads(args.highlights.read_text(encoding="utf-8"))
        captions = json.loads(args.captions.read_text(encoding="utf-8")) if args.captions else None
        res = render_b3_shorts(args.source, highlights, args.out_dir, captions)
        print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
