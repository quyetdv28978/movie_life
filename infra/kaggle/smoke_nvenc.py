"""Smoke test on Kaggle GPU: verify NVIDIA T4 + ffmpeg h264_nvenc speed."""
import subprocess
import time
from pathlib import Path

print("=== GPU Check ===")
subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv"], check=False)

out = Path("smoke_nvenc_1080p.mp4")
t0 = time.monotonic()
r = subprocess.run(
    [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=10",
        "-c:v", "h264_nvenc", "-preset", "p4", "-cq", "21", "-pix_fmt", "yuv420p",
        str(out),
    ],
    capture_output=True, text=True, check=False,
)
if r.returncode != 0:
    print("NVENC unavailable, falling back to libx264 veryfast:", r.stderr.strip())
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=10",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            str(out),
        ],
        check=True,
    )
dt = round(time.monotonic() - t0, 2)
print(f"SMOKE_OK file={out} bytes={out.stat().st_size} elapsed={dt}s")
