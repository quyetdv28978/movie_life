#!/usr/bin/env python3
"""B1 TTS Shootout: Edge-TTS (baseline) vs KorvaTTS vs VieNeu v3 Turbo on CPU.

Renders the exact same ~60s Vietnamese movie review script (including English movie/character
names and long sentences) into voices/ and records synthesis latency, duration, RTF, and license.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import time
from pathlib import Path

SAMPLE_SCRIPT_VI = (
    "Nếu bạn chỉ có một giấc mơ kéo dài năm phút, nhưng bên trong đó lại trôi qua cả chục năm, "
    "bạn có dám bước vào không? "
    "Inception của đạo diễn Christopher Nolan không chỉ là một bộ phim hành động khoa học viễn tưởng, "
    "mà là một bài toán tâm lý cực kỳ tàn nhẫn. "
    "Nhân vật chính Dom Cobb, do Leonardo DiCaprio thủ vai, không đi trộm tài sản mà đi gieo một ý tưởng "
    "sâu vào tiềm thức của mục tiêu thông qua nhiều tầng giấc mơ lồng vào nhau. "
    "Điều khiến bộ phim này vẫn giữ nguyên sức hút sau hơn một thập kỷ nằm ở hai chi tiết đắt giá: "
    "thứ nhất là bản nhạc nền của Hans Zimmer được làm chậm trực tiếp từ một ca khúc cổ điển Pháp để đồng bộ "
    "với độ giãn thời gian ở từng tầng mơ; thứ hai là con quay totem ở cảnh cuối cùng không quan trọng chuyện nó "
    "ngã hay đứng, mà quan trọng là Cobb đã không còn nhìn lại nó nữa. "
    "Khi con người chấp nhận buông bỏ nỗi ám ảnh quá khứ để bước về phía gia đình, ranh giới giữa thực và mơ "
    "bỗng trở nên vô nghĩa. "
    "Theo bạn, cảnh cuối phim Inception là hiện thực hay Dom Cobb vẫn đang mắc kẹt trong Limbo? "
    "Hãy để lại bình luận bên dưới nhé."
)

LICENSE_NOTES = {
    "edge-tts": {
        "license": "Unofficial MS Edge endpoint (NOT cleared for commercial YouTube monetization)",
        "role": "baseline_only",
    },
    "korva-tts": {
        "license": "Apache-2.0 (commercial/monetized OK)",
        "repo": "dogenthq/KorvaTTS",
        "runtime": "ONNX Runtime CPU (~99M params)",
    },
    "vieneu-v3-turbo": {
        "license": "Apache-2.0 (v3 Turbo open; commercial/monetized OK; note v4 is proprietary)",
        "repo": "pnnbao-ump/VieNeu-TTS-v3-Turbo",
        "runtime": "ONNX Runtime CPU (48kHz, torch-free)",
    },
}


def probe_duration_sec(audio_path: Path) -> float | None:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        return None
    try:
        return round(float(proc.stdout.strip()), 2)
    except ValueError:
        return None


async def render_edge_tts(out_dir: Path, voice: str, filename: str) -> dict[str, object]:
    import edge_tts  # type: ignore[import-not-found]

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / filename
    t0 = time.monotonic()
    communicate = edge_tts.Communicate(SAMPLE_SCRIPT_VI, voice=voice)
    await communicate.save(str(out_path))
    synth_sec = round(time.monotonic() - t0, 2)
    dur_sec = probe_duration_sec(out_path)
    rtf = round(synth_sec / dur_sec, 3) if dur_sec else None
    return {
        "provider": "edge-tts",
        "voice": voice,
        "file": str(out_path),
        "bytes": out_path.stat().st_size,
        "synth_sec": synth_sec,
        "audio_duration_sec": dur_sec,
        "rtf": rtf,
        "status": "ok",
        **LICENSE_NOTES["edge-tts"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="B1 TTS Shootout benchmark")
    parser.add_argument(
        "--provider",
        choices=["edge", "korva", "vieneu"],
        default="edge",
        help="TTS engine to render (korva/vieneu must run inside B0b Docker container)",
    )
    parser.add_argument("--voices-dir", type=Path, default=Path("voices"))
    args = parser.parse_args()

    args.voices_dir.mkdir(parents=True, exist_ok=True)
    (args.voices_dir / "sample_script_60s.txt").write_text(SAMPLE_SCRIPT_VI + "\n", encoding="utf-8")

    results: list[dict[str, object]] = []
    if args.provider == "edge":
        edge_dir = args.voices_dir / "edge-tts"
        results.append(asyncio.run(render_edge_tts(edge_dir, "vi-VN-HoaiMyNeural", "sample_60s_hoaimy.mp3")))
        results.append(asyncio.run(render_edge_tts(edge_dir, "vi-VN-NamMinhNeural", "sample_60s_namminh.mp3")))
    else:
        # KorvaTTS / VieNeu v3 Turbo run via ONNX inside B0b Docker container (py312-job).
        key = "korva-tts" if args.provider == "korva" else "vieneu-v3-turbo"
        results.append(
            {
                "provider": key,
                "status": "requires_docker_onnx_container",
                "instructions": (
                    f"Run inside B0b Docker container on VPS host (./infra/vps/run-job.sh b1_tts py312-job ...) "
                    f"with {LICENSE_NOTES[key]['repo']} installed via ONNX Runtime."
                ),
                **LICENSE_NOTES[key],
            }
        )

    report_path = args.voices_dir / f"shootout_{args.provider}.json"
    report_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
