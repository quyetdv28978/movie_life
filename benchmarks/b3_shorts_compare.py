#!/usr/bin/env python3
"""B3 Shorts Comparison Harness: PeakCut vs MoneyPrinterTurbo (3 Shorts from 1 long video).

Generates a clean copyright-safe synthetic test video via ffmpeg if no source video is supplied,
and writes the structured comparison scorecard template for VPS host Docker runs.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def generate_synthetic_clip(out_mp4: Path, duration_sec: int = 30) -> Path:
    """Create a copyright-clean synthetic test video (no movie footage)."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size=1280x720:rate=30:duration={duration_sec}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=440:duration={duration_sec}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, capture_output=True)
    return out_mp4


def main() -> None:
    parser = argparse.ArgumentParser(description="B3 PeakCut vs MoneyPrinterTurbo helper")
    parser.add_argument("--make-test-clip", type=Path, default=None)
    parser.add_argument("--duration", type=int, default=30)
    args = parser.parse_args()

    if args.make_test_clip:
        clip = generate_synthetic_clip(args.make_test_clip, args.duration)
        print(json.dumps({"synthetic_clip": str(clip), "bytes": clip.stat().st_size}))


if __name__ == "__main__":
    main()
