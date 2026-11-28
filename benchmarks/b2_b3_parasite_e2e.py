#!/usr/bin/env python3
"""Live end-to-end B2 + B3 + B4 + Self-Review runner for the verified #429 Parasite 60s episode.

Fixes #461/#470/#473/#483:
- Subtitles: always taken from script narration_display (never STT text), WrapStyle 0,
  <=2 lines/cue via split_captions(), clean master (no subs) fed into B3 Shorts.
- TTS numbers: pre-TTS guard verifies narration_tts has zero raw digits.
- Visual bed: 6 B4 images (FastSD DreamShaper) + still-motion Ken Burns (no testsrc2 color bars).
- Self-review: fail-closed ffprobe + audio volume + ASS + mid-cue keyframes on B2 and all 3 Shorts.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from movie_life.orchestrator import EpisodeOrchestrator
from movie_life.render import (
    build_b4_visual_bed,
    probe_media_duration,
    render_b2_episode,
    render_b3_shorts,
    self_review_render,
    write_ass_subtitles,
)
from movie_life.text_norm import assert_no_raw_digits, normalize_vi_numbers


def build_captions(script_spec: dict, audio_dur: float | None) -> tuple[list[dict], str]:
    """Always build captions from script narration_display + CTA (ground truth), scaled to actual TTS duration."""
    beats = script_spec["beats"]
    nominal_end = max(float(b["t_end"]) for b in beats) or 60.0
    scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    captions = [
        {
            "start_sec": round(float(b["t_start"]) * scale, 2),
            "end_sec": round(float(b["t_end"]) * scale, 2),
            "style": "HookBold" if idx == 0 else "Default",
            "text": str(b.get("narration_display") or b["narration"]).strip(),
        }
        for idx, b in enumerate(beats)
    ]
    cta = str(script_spec.get("cta") or "").strip()
    if cta and captions and cta not in captions[-1]["text"]:
        # Reserve tail of final beat proportionally by word count so CTA is never omitted in .ass
        last = captions[-1]
        last_w = max(1, len(last["text"].split()))
        cta_w = max(1, len(cta.split()))
        span = max(0.5, last["end_sec"] - last["start_sec"])
        cta_dur = max(1.5, round(span * (cta_w / (last_w + cta_w)), 2))
        split_at = round(max(last["start_sec"] + 0.5, last["end_sec"] - cta_dur), 2)
        end_at = last["end_sec"]
        last["end_sec"] = split_at
        captions.append({"start_sec": split_at, "end_sec": end_at, "style": "Default", "text": cta})
    return captions, "script_narration_display_scaled"


def scale_highlights(script_spec: dict, audio_dur: float | None) -> list[dict]:
    """Scale B3 highlight windows proportionally to audio_dur/nominal_end (Rule 59c)."""
    beats = script_spec["beats"]
    nominal_end = max(float(b["t_end"]) for b in beats) or 60.0
    scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    scaled = []
    for item in script_spec["highlights"]:
        s0 = round(float(item["start_sec"]) * scale, 2)
        s1 = round(float(item["end_sec"]) * scale, 2)
        if audio_dur and s1 > audio_dur:
            s1 = audio_dur
        if s1 <= s0:
            raise ValueError(f"Highlight {item} invalid after scaling for audio {audio_dur}s")
        scaled.append({**item, "start_sec": s0, "end_sec": s1})
    return scaled


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run live Parasite B2 + B3 + B4 + Self-Review pipeline")
    parser.add_argument("--episode-id", default="ep_parasite_60s")
    parser.add_argument("--script", type=Path, default=ROOT / "benchmarks/parasite_ep01_script.json")
    parser.add_argument("--audio", type=Path, default=ROOT / "voices/korva-tts/parasite_60s_khanh_vy.wav")
    parser.add_argument("--b4-images-dir", type=Path, default=ROOT / "infra/vps/out/ep_parasite_60s/b4_images")
    parser.add_argument("--tts-report", type=Path, default=ROOT / "benchmarks/b1_parasite_tts_report.json")
    parser.add_argument("--out-root", type=Path, default=ROOT / "infra/vps/out")
    parser.add_argument("--report", type=Path, default=ROOT / "benchmarks/b2_b3_parasite_report.json")
    args = parser.parse_args()

    script_spec = json.loads(args.script.read_text(encoding="utf-8"))
    tts_report = json.loads(args.tts_report.read_text(encoding="utf-8")) if args.tts_report.exists() else None

    # Validate pre-TTS normalized narration has zero raw digits
    tts_text = script_spec.get("full_script_tts") or normalize_vi_numbers(script_spec["full_script"])
    assert_no_raw_digits(tts_text)

    audio_dur = probe_media_duration(args.audio)
    captions, caption_source = build_captions(script_spec, audio_dur)
    highlights = scale_highlights(script_spec, audio_dur)

    beats = script_spec["beats"]
    beat_images = [args.b4_images_dir / f"beat_{idx:02d}.png" for idx in range(1, len(beats) + 1)]
    missing_imgs = [str(p) for p in beat_images if not p.exists()]
    if missing_imgs:
        raise FileNotFoundError(f"Missing B4 beat images (run FastSD DreamShaper first): {missing_imgs}")

    # Match each beat clip duration to the scaled beat timing (+0.5s tail buffer on last beat, covering CTA)
    nominal_end = max(float(b["t_end"]) for b in beats) or 60.0
    beat_scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    beat_durations = [max(1.0, round((float(b["t_end"]) - float(b["t_start"])) * beat_scale, 2)) for b in beats]
    beat_durations[-1] = round(beat_durations[-1] + 0.5, 2)

    ep_out = args.out_root / args.episode_id
    orch = EpisodeOrchestrator(args.out_root)

    def stage_b4_visual_bed(stage_dir: Path, ctx: dict) -> dict:
        return build_b4_visual_bed(
            image_paths=beat_images,
            beat_durations=beat_durations,
            out_mp4=stage_dir / "bed_b4_kenburns.mp4",
            width=1920,
            height=1080,
            fps=30,
            preset="veryfast",
            temp_scale_factor=2,
        )

    def stage_b2_master_clean(stage_dir: Path, ctx: dict) -> dict:
        # Clean 16:9 master WITHOUT subtitles so B3 Shorts never get double-burned captions
        return render_b2_episode(
            video_in=Path(ctx["b4_visual_bed"]["bed_mp4"]),
            audio_in=args.audio,
            out_mp4=ep_out / "b2_master_clean.mp4",
            ass_path=None,
            vertical=False,
        )

    def stage_b2_render(stage_dir: Path, ctx: dict) -> dict:
        ass_path = write_ass_subtitles(captions, stage_dir / "episode.ass", play_res=(1920, 1080))
        res = render_b2_episode(
            video_in=Path(ctx["b4_visual_bed"]["bed_mp4"]),
            audio_in=args.audio,
            out_mp4=ep_out / "b2_episode_60s.mp4",
            ass_path=ass_path,
            vertical=False,
        )
        res["ass_file"] = str(ass_path)
        res["sha256"] = _sha256(ep_out / "b2_episode_60s.mp4")
        return res

    def stage_b3_shorts(stage_dir: Path, ctx: dict) -> dict:
        shorts = render_b3_shorts(
            source_mp4=Path(ctx["b2_master_clean"]["out_mp4"]),
            highlights=highlights,
            out_dir=ep_out / "b3_shorts",
            caption_segments=captions,
        )
        for s in shorts:
            s["sha256"] = _sha256(Path(s["out_mp4"]))
        return {"count": len(shorts), "shorts": shorts}

    def stage_self_review(stage_dir: Path, ctx: dict) -> dict:
        frames_dir = ep_out / "review_frames"
        b2_rev = self_review_render(
            mp4_path=Path(ctx["b2_render"]["out_mp4"]),
            expected_resolution="1920x1080",
            expected_duration_sec=audio_dur,
            ass_path=Path(ctx["b2_render"]["ass_file"]),
            review_frames_dir=frames_dir / "b2_16x9",
            fail_on_error=True,
        )
        shorts_rev = []
        for s in ctx["b3_shorts"]["shorts"]:
            s_dur = round(float(s["end_sec"]) - float(s["start_sec"]), 2)
            rev = self_review_render(
                mp4_path=Path(s["out_mp4"]),
                expected_resolution="1080x1920",
                expected_duration_sec=s_dur,
                ass_path=Path(s["ass_file"]) if s.get("ass_file") else None,
                review_frames_dir=frames_dir / f"short_{s['index']:02d}_9x16",
                fail_on_error=True,
            )
            shorts_rev.append(rev)
        return {"status": "pass", "b2_review": b2_rev, "shorts_reviews": shorts_rev}

    results = orch.run_episode(
        args.episode_id,
        [
            ("b4_visual_bed", stage_b4_visual_bed),
            ("b2_master_clean", stage_b2_master_clean),
            ("b2_render", stage_b2_render),
            ("b3_shorts", stage_b3_shorts),
            ("self_review", stage_self_review),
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
