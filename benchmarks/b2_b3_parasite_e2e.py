#!/usr/bin/env python3
"""Live end-to-end B2 + B3 runner for the verified #429 Parasite 60s episode.

Consumes real outputs from:
- benchmarks/parasite_ep01_script.json (fact-checked #429 script + 3 highlights)
- voices/korva-tts/parasite_60s_khanh_vy.wav (B1 KorvaTTS audio)
- benchmarks/b1b_parasite_phowhisper.json (B1b PhoWhisper int8 timestamps)

Produces:
- B2: 1920x1080 60s episode MP4 (synthetic copyright-clean bed + KorvaTTS audio + Vietnamese ASS)
- B3: 3x vertical 1080x1920 (9:16) Shorts from #429 highlight windows (0-8s, 33-47s, 47-60s)
- Report: benchmarks/b2_b3_parasite_report.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

from b3_shorts_compare import generate_synthetic_clip  # type: ignore[import-not-found]
from movie_life.orchestrator import EpisodeOrchestrator
from movie_life.render import probe_media_duration, render_b2_episode, render_b3_shorts, write_ass_subtitles


def build_captions(script_spec: dict, stt_report: dict | None, audio_dur: float | None) -> tuple[list[dict], str]:
    """Use B1b PhoWhisper segments when WER <= 0.35; otherwise fall back to audio-scaled script beats."""
    if stt_report and stt_report.get("segments") and (stt_report.get("wer") is None or float(stt_report["wer"]) <= 0.35):
        caps = []
        for idx, seg in enumerate(stt_report["segments"]):
            text = str(seg.get("text", "")).strip()
            if not text:
                continue
            caps.append(
                {
                    "start_sec": float(seg["start_sec"]),
                    "end_sec": float(seg["end_sec"]),
                    "style": "HookBold" if idx == 0 else "Default",
                    "text": text,
                }
            )
        if caps:
            return caps, "b1b_phowhisper"

    # Scale 60s script beat timings to actual TTS duration when PhoWhisper-small hallucinates (WER > 0.35)
    beats = script_spec["beats"]
    nominal_end = max(float(b["t_end"]) for b in beats) or 60.0
    scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    return (
        [
            {
                "start_sec": round(float(b["t_start"]) * scale, 2),
                "end_sec": round(float(b["t_end"]) * scale, 2),
                "style": "HookBold" if idx == 0 else "Default",
                "text": b["narration"],
            }
            for idx, b in enumerate(beats)
        ],
        "script_beats_scaled_wer_fallback" if stt_report else "script_beats",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run live Parasite B2 + B3 end-to-end pipeline")
    parser.add_argument("--episode-id", default="ep_parasite_60s")
    parser.add_argument("--script", type=Path, default=ROOT / "benchmarks/parasite_ep01_script.json")
    parser.add_argument("--audio", type=Path, default=ROOT / "voices/korva-tts/parasite_60s_khanh_vy.wav")
    parser.add_argument("--stt-report", type=Path, default=ROOT / "benchmarks/b1b_parasite_phowhisper.json")
    parser.add_argument("--tts-report", type=Path, default=ROOT / "benchmarks/b1_parasite_tts_report.json")
    parser.add_argument("--out-root", type=Path, default=ROOT / "infra/vps/out")
    parser.add_argument("--report", type=Path, default=ROOT / "benchmarks/b2_b3_parasite_report.json")
    args = parser.parse_args()

    script_spec = json.loads(args.script.read_text(encoding="utf-8"))
    stt_report = json.loads(args.stt_report.read_text(encoding="utf-8")) if args.stt_report.exists() else None
    tts_report = json.loads(args.tts_report.read_text(encoding="utf-8")) if args.tts_report.exists() else None
    audio_dur = probe_media_duration(args.audio)
    captions, caption_source = build_captions(script_spec, stt_report, audio_dur)

    # Preserve #429 highlight windows; only clamp end_sec if audio is shorter than window end.
    highlights = []
    for item in script_spec["highlights"]:
        s0 = float(item["start_sec"])
        s1 = float(item["end_sec"])
        if audio_dur and s1 > audio_dur:
            s1 = audio_dur
        if s1 <= s0:
            raise ValueError(f"Highlight {item} exceeds audio duration {audio_dur}s")
        highlights.append({**item, "start_sec": s0, "end_sec": s1})

    ep_out = args.out_root / args.episode_id
    orch = EpisodeOrchestrator(args.out_root)

    def stage_visual_bed(stage_dir: Path, ctx: dict) -> dict:
        bed = generate_synthetic_clip(stage_dir / "bed_10s.mp4", duration_sec=10)
        return {"bed_mp4": str(bed), "bytes": bed.stat().st_size}

    def stage_b2_render(stage_dir: Path, ctx: dict) -> dict:
        ass_path = write_ass_subtitles(captions, stage_dir / "episode.ass", play_res=(1920, 1080))
        return render_b2_episode(
            video_in=Path(ctx["visual_bed"]["bed_mp4"]),
            audio_in=args.audio,
            out_mp4=ep_out / "b2_episode_60s.mp4",
            ass_path=ass_path,
            vertical=False,
        )

    def stage_b3_shorts(stage_dir: Path, ctx: dict) -> dict:
        shorts = render_b3_shorts(
            source_mp4=Path(ctx["b2_render"]["out_mp4"]),
            highlights=highlights,
            out_dir=ep_out / "b3_shorts",
            caption_segments=captions,
        )
        return {"count": len(shorts), "shorts": shorts}

    results = orch.run_episode(
        args.episode_id,
        [
            ("visual_bed", stage_visual_bed),
            ("b2_render", stage_b2_render),
            ("b3_shorts", stage_b3_shorts),
        ],
    )
    report = {
        "episode_id": args.episode_id,
        "episode": script_spec["episode"],
        "source_task": script_spec["source_task"],
        "factcheck_status": script_spec["factcheck_verification"]["status"],
        "audio_source": str(args.audio.relative_to(ROOT)) if args.audio.is_relative_to(ROOT) else str(args.audio),
        "audio_duration_sec": audio_dur,
        "caption_source": caption_source,
        "caption_count": len(captions),
        "b1_tts": tts_report,
        "b1b_stt": {k: v for k, v in stt_report.items() if k != "segments"} if stt_report else None,
        "status": "ok" if all(r.status == "ok" for r in results) else "failed",
        "stages": [r.__dict__ for r in results],
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["status"] != "ok":
        sys.exit(1)


if __name__ == "__main__":
    main()
