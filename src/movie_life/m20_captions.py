"""Project the locked CĐ3 ASS onto M-20 scenes and burn it after concat."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import Any

from movie_life.render import _parse_ass_dialogues, check_ass_reading_speed


def build_sidecar(ass_path: Path, plan: dict[str, Any]) -> dict[str, Any]:
    """Project ASS cues onto half-open segment windows using their ASS order as IDs."""
    ass_sha = hashlib.sha256(ass_path.read_bytes()).hexdigest()
    expected_sha = (plan.get("cd2Cd3Summary") or {}).get("assSha256")
    if expected_sha and expected_sha != ass_sha:
        raise ValueError(f"Locked CĐ3 ASS SHA-256 mismatch: {ass_path}")
    _, dialogues, _ = _parse_ass_dialogues(ass_path)
    if not dialogues:
        raise ValueError(f"No dialogue in locked CĐ3 ASS: {ass_path}")

    cps_limit = float((plan.get("subtitleConstraints") or {}).get("maxCps", 21.0))
    reading_speed = check_ass_reading_speed(
        ass_path, max_cps=cps_limit, max_reported_cues=None
    )
    over_limit = [
        cue["cue"] for cue in reading_speed["flashed_cues"]
        if "over_max_cps" in cue["reasons"]
    ]
    beats = [beat for seg in plan["segments"] for beat in seg.get("beatMap", ())]
    cues = []
    for cue_id, dialogue in enumerate(dialogues, start=1):
        start, end = dialogue["start_sec"], dialogue["end_sec"]
        duration = round(end - start, 3)
        if duration <= 0:
            raise ValueError(f"Locked CĐ3 ASS cue {cue_id} has nonpositive duration")
        lines = dialogue["text"].split(r"\N")
        text = " ".join(lines).strip()
        cue = {
            "cue_id": cue_id, "start": start, "end": end,
            "text": text, "lines": lines, "cps": round(len(text) / duration, 3),
        }
        beat = next(
            (row["beat"] for row in beats if row["globalStartSec"] <= start < row["globalEndSec"]),
            None,
        )
        if beat is not None:
            cue["beat"] = beat
        cues.append(cue)

    segments = {}
    for segment in plan["segments"]:
        segment_id = segment["id"]
        start, end = segment["timelineStartSec"], segment["timelineEndSec"]
        if start >= end or segment_id in segments:
            raise ValueError(f"Invalid M-20 segment window: {segment_id}")
        duration = round(end - start, 3)
        local_cues, global_cues = [], []
        for cue in cues:
            cue_start, cue_end = cue["start"], cue["end"]
            if cue_end <= start or cue_start >= end:
                continue
            local_start, local_end = round(cue_start - start, 3), round(cue_end - start, 3)
            crosses = cue_start < start or cue_end > end
            local_cues.append({
                **cue, "start": local_start, "end": local_end,
                "displayStart": max(0.0, local_start), "displayEnd": min(duration, local_end),
                "globalStart": cue_start, "globalEnd": cue_end,
                "crossesSegmentBoundary": crosses,
            })
            global_cues.append({**cue, "segmentId": segment_id, "crossesSegmentBoundary": crosses})
        segments[segment_id] = {
            "timelineStartSec": start, "timelineEndSec": end, "durationSec": duration,
            "localCues": local_cues, "globalCues": global_cues,
        }

    if hashlib.sha256(ass_path.read_bytes()).hexdigest() != ass_sha:
        raise ValueError(f"Locked CĐ3 ASS changed while generating sidecar: {ass_path}")
    return {
        "assSha256": ass_sha,
        "maxCpsLimit": cps_limit,
        "maxObservedCps": reading_speed["max_cps"],
        "overLimitCueIds": over_limit,
        "localCueTimingMode": "unclipped_segment_relative_with_clipped_display",
        "segments": segments,
    }


def require_cps(sidecar: dict[str, Any]) -> None:
    if sidecar["overLimitCueIds"]:
        raise ValueError(
            f"Locked CĐ3 ASS exceeds {sidecar['maxCpsLimit']:g} CPS "
            f"(peak {sidecar['maxObservedCps']:.3f}, cue IDs {sidecar['overLimitCueIds']})"
        )


def burn_locked_ass(
    concat: Path, audio: Path, ass: Path, output: Path, *,
    ass_sha256: str, fps: int, duration: float,
) -> None:
    """Mux the continuous master and render ASS once on the stitched frame timeline."""
    ass_bytes = ass.read_bytes()
    if hashlib.sha256(ass_bytes).hexdigest() != ass_sha256:
        raise ValueError(f"Locked CĐ3 ASS SHA-256 changed before final burn: {ass}")
    with TemporaryDirectory(prefix="m20-ass-") as temp_dir:
        (Path(temp_dir) / "captions.ass").write_bytes(ass_bytes)
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-y", "-i", str(concat.resolve()), "-i", str(audio.resolve()),
                "-map", "0:v:0", "-map", "1:a:0", "-filter_threads", "2",
                "-vf", f"setpts=N/({fps}*TB),ass=filename=captions.ass",
                "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
                "-af", "apad=pad_dur=0.15", "-t", f"{duration:.3f}",
                "-movflags", "+faststart", "-f", "mp4", str(output.resolve()),
            ],
            cwd=temp_dir, check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--output", type=Path, help="Defaults to captionsJson beside the plan")
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    ass_path = args.plan.parent / plan["captionsAss"]
    output = args.output or args.plan.parent / plan.get("captionsJson", "audio/captions.json")
    if output.resolve() == ass_path.resolve():
        parser.error("The sidecar output must differ from the locked ASS")
    sidecar = build_sidecar(ass_path, plan)
    require_cps(sidecar)
    report = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {}
    output.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as temp:
        temp_path = Path(temp.name)
        try:
            temp.write(json.dumps({**report, **sidecar}, ensure_ascii=False, indent=2) + "\n")
            temp.close()
            temp_path.replace(output)
        finally:
            temp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
