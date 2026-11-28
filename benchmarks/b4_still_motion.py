#!/usr/bin/env python3
"""B4 Visual Trial: still-motion (MIT, pure CPU + ffmpeg) Ken Burns benchmark.

Generates a clean 1080p test poster via ffmpeg, renders a 5s 1080p30 Ken Burns
clip with still-motion (ease-in-out zoom + pan), verifies stream metadata via
ffprobe, and records wall-clock render time and child peak RSS.
"""

from __future__ import annotations

import argparse
import json
import resource
import subprocess
import tempfile
import time
from pathlib import Path


def probe_video(video_path: Path) -> dict[str, object]:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,codec_name:format=duration,size",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(proc.stdout)
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return {
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": stream.get("r_frame_rate"),
        "codec": stream.get("codec_name"),
        "duration_sec": round(float(fmt["duration"]), 2) if "duration" in fmt else None,
        "bytes": int(fmt["size"]) if "size" in fmt else video_path.stat().st_size,
    }


def make_test_image(out_path: Path, width: int = 1920, height: int = 1080) -> None:
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate=1",
        "-frames:v",
        "1",
        str(out_path),
    ]
    subprocess.run(cmd, check=True)


VPS_DEFAULT_PRESET = "veryfast"
VPS_DEFAULT_TEMP_SCALE_FACTOR = 2


def run_trial(
    duration: float = 5.0,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    preset: str = VPS_DEFAULT_PRESET,
    temp_scale_factor: int = VPS_DEFAULT_TEMP_SCALE_FACTOR,
    keep_output: Path | None = None,
) -> dict[str, object]:
    try:
        from still_motion import KenBurns, RenderConfig  # type: ignore[import-not-found]
    except ImportError:
        return {
            "tool": "still-motion",
            "license": "MIT",
            "status": "missing_package",
            "instructions": "Run via: uv run --python 3.12 --with still-motion python benchmarks/b4_still_motion.py",
        }

    with tempfile.TemporaryDirectory(prefix="still_motion_trial_") as td:
        td_path = Path(td)
        src_img = td_path / "test_poster_1080p.png"
        make_test_image(src_img, width=width, height=height)

        out_mp4 = keep_output if keep_output is not None else td_path / "ken_burns_5s_1080p30.mp4"
        out_mp4.parent.mkdir(parents=True, exist_ok=True)

        clip = KenBurns(
            image=str(src_img),
            duration=duration,
            zoom_start=1.0,
            zoom_end=1.25,
            focus=(0.5, 0.5),
            focus_end=(0.7, 0.3),
            easing="ease-in-out",
        )
        config = RenderConfig(
            width=width,
            height=height,
            fps=fps,
            temp_scale_factor=temp_scale_factor,
            video_codec="libx264",
            pixel_format="yuv420p",
            crf=20,
            preset=preset,
        )

        t0 = time.monotonic()
        clip.render(str(out_mp4), config=config)
        render_sec = round(time.monotonic() - t0, 2)
        child_rss_mb = round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024.0, 1)
        meta = probe_video(out_mp4)

        return {
            "tool": "still-motion",
            "license": "MIT",
            "runtime": "Pure CPU + ffmpeg (no PyTorch/ONNX)",
            "status": "ok",
            "render_sec": render_sec,
            "author_claim_sec": 4.0,
            "meets_author_claim": render_sec < 4.0,
            "child_peak_rss_mb": child_rss_mb,
            "config": {
                "width": width,
                "height": height,
                "fps": fps,
                "duration": duration,
                "preset": preset,
                "temp_scale_factor": temp_scale_factor,
            },
            "output_meta": meta,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="B4 still-motion Ken Burns CPU benchmark")
    parser.add_argument("--preset", default=VPS_DEFAULT_PRESET)
    parser.add_argument("--temp-scale-factor", type=int, default=VPS_DEFAULT_TEMP_SCALE_FACTOR)
    parser.add_argument("--report", type=Path, default=Path("benchmarks/b4_still_motion_report.json"))
    parser.add_argument("--keep-output", type=Path, default=None)
    args = parser.parse_args()

    result = run_trial(
        preset=args.preset,
        temp_scale_factor=args.temp_scale_factor,
        keep_output=args.keep_output,
    )
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
