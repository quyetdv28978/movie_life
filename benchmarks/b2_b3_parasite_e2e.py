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
    align_captions_with_stt,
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
    cta_cue = script_spec.get("cta_cue")
    nominal_end = max([float(b["t_end"]) for b in beats] + ([float(cta_cue["t_end"])] if cta_cue else [])) or 60.0
    scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    captions = [
        {
            "start_sec": round(float(b["t_start"]) * scale, 2),
            "end_sec": round(float(b["t_end"]) * scale, 2),
            "style": "Default",
            "text": str(b.get("narration_display") or b["narration"]).strip(),
        }
        for b in beats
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


def scale_highlights(
    script_spec: dict,
    audio_dur: float | None,
    aligned_cues: list[dict] | None = None,
    beat_windows: list[tuple[float, float]] | None = None,
) -> list[dict]:
    """Map B3 highlight windows to real word-aligned cue boundaries (fallback: proportional scaling, Rule 59c)."""
    beats = script_spec["beats"]
    cta_cue = script_spec.get("cta_cue")
    nominal_end = max([float(b["t_end"]) for b in beats] + ([float(cta_cue["t_end"])] if cta_cue else [])) or 60.0
    scale = (audio_dur / nominal_end) if (audio_dur and nominal_end) else 1.0
    scaled = []
    for idx, item in enumerate(script_spec["highlights"]):
        s0 = round(float(item["start_sec"]) * scale, 2)
        s1 = round(float(item["end_sec"]) * scale, 2)
        if aligned_cues:
            # Snap start/end to nearest sentence-boundary cues (fallback: any cue) so no Short cuts mid-sentence
            sent_starts = [
                aligned_cues[i]["start_sec"]
                for i in range(len(aligned_cues))
                if i == 0 or aligned_cues[i - 1]["text"].rstrip()[-1:] in ".!?…"
            ]
            sent_ends = [
                c["end_sec"]
                for c in aligned_cues
                if c["text"].rstrip()[-1:] in ".!?…"
            ]
            starts = sent_starts or [c["start_sec"] for c in aligned_cues]
            ends = sent_ends or [c["end_sec"] for c in aligned_cues]
            if float(item["start_sec"]) <= 0.0:
                s0 = 0.0
            else:
                s0 = min(starts, key=lambda t: abs(t - s0))
            if float(item["end_sec"]) >= nominal_end - 0.5:
                s1 = round(audio_dur or ends[-1], 2)
            else:
                s1 = min(ends, key=lambda t: abs(t - s1))
        elif beat_windows and idx == len(script_spec["highlights"]) - 1:
            s0 = beat_windows[-1][0]
            s1 = round(audio_dur or beat_windows[-1][1], 2)
        if audio_dur and s1 > audio_dur:
            s1 = audio_dur
        if s1 <= s0:
            raise ValueError(f"Highlight {item} invalid after alignment for audio {audio_dur}s")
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
    parser.add_argument("--stt-report", type=Path, default=ROOT / "benchmarks/b1b_parasite_phowhisper.json")
    parser.add_argument("--out-root", type=Path, default=ROOT / "infra/vps/out")
    parser.add_argument("--report", type=Path, default=ROOT / "benchmarks/b2_b3_parasite_report.json")
    args = parser.parse_args()

    script_spec = json.loads(args.script.read_text(encoding="utf-8"))
    tts_report = json.loads(args.tts_report.read_text(encoding="utf-8")) if args.tts_report.exists() else None
    stt_report = json.loads(args.stt_report.read_text(encoding="utf-8")) if args.stt_report.exists() else None

    # Validate pre-TTS normalized narration has zero raw digits
    tts_text = script_spec.get("full_script_tts") or normalize_vi_numbers(script_spec["full_script"])
    assert_no_raw_digits(tts_text)

    audio_dur = probe_media_duration(args.audio)
    is_vertical = "9:16" in str(script_spec.get("aspect", ""))
    target_w, target_h = (1080, 1920) if is_vertical else (1920, 1080)
    target_res = f"{target_w}x{target_h}"
    caption_max_chars = 26 if is_vertical else 42

    stt_words = (stt_report or {}).get("words") or []
    beat_windows: list[tuple[float, float]] | None = None
    if stt_words:
        captions, beat_windows = align_captions_with_stt(
            script_spec, stt_words, max_chars_per_line=caption_max_chars, max_lines=2, audio_dur=audio_dur
        )
        caption_source = f"phowhisper_{stt_report.get('tier', 'medium')}_word_aligned"
        captions_pre_split = True
    else:
        captions, caption_source = build_captions(script_spec, audio_dur)
        captions_pre_split = False
    highlights = scale_highlights(
        script_spec, audio_dur, aligned_cues=captions if captions_pre_split else None, beat_windows=beat_windows
    )

    beats = script_spec["beats"]
    images_b4 = script_spec.get("images_b4")
    if images_b4 and len(images_b4) > len(beats):
        # Support 7-image B4 list (e.g. beat 5 split into 5a + 5b)
        beat_images = [args.b4_images_dir / f"img_{idx:02d}.png" for idx in range(1, len(images_b4) + 1)]
        missing_imgs = [str(p) for p in beat_images if not p.exists()]
        if missing_imgs:
            raise FileNotFoundError(f"Missing B4 images (run FastSD DreamShaper first): {missing_imgs}")
        nominal_total = max(float(item["t_end"]) for item in images_b4)
        cta_cue = script_spec.get("cta_cue")
        if cta_cue:
            nominal_total = max(nominal_total, float(cta_cue["t_end"]))
        if beat_windows and len(beat_windows) == len(beats):
            # Map each images_b4 item to its beat window; split shared beat proportionally
            img_durations: list[float] = []
            for item in images_b4:
                m_idx = int("".join(ch for ch in str(item.get("beat", "")) if ch.isdigit()) or "1") - 1
                b_start, b_end = beat_windows[min(max(m_idx, 0), len(beat_windows) - 1)]
                b_dur = max(1.0, b_end - b_start)
                same_beat = [
                    x for x in images_b4
                    if int("".join(ch for ch in str(x.get("beat", "")) if ch.isdigit()) or "1") - 1 == m_idx
                ]
                share = (float(item["t_end"]) - float(item["t_start"])) / max(
                    0.1, sum(float(x["t_end"]) - float(x["t_start"]) for x in same_beat)
                )
                img_durations.append(max(1.0, round(b_dur * share, 2)))
            tail_extra = max(0.5, round((audio_dur or beat_windows[-1][1]) - beat_windows[-1][1] + 0.5, 2))
            img_durations[-1] = round(img_durations[-1] + tail_extra, 2)
            beat_durations = img_durations
        else:
            scale = (audio_dur / nominal_total) if (audio_dur and nominal_total) else 1.0
            beat_durations = [max(1.0, round((float(x["t_end"]) - float(x["t_start"])) * scale, 2)) for x in images_b4]
            beat_durations[-1] = round(beat_durations[-1] + 0.5, 2)
    else:
        beat_images = [args.b4_images_dir / f"beat_{idx:02d}.png" for idx in range(1, len(beats) + 1)]
        missing_imgs = [str(p) for p in beat_images if not p.exists()]
        if missing_imgs:
            raise FileNotFoundError(f"Missing B4 beat images (run FastSD DreamShaper first): {missing_imgs}")
        # Match each beat clip duration to real aligned beat windows (+tail buffer on last beat covering CTA)
        if beat_windows:
            beat_durations = [max(1.0, round(end - start, 2)) for start, end in beat_windows]
            tail_extra = max(0.5, round((audio_dur or beat_windows[-1][1]) - beat_windows[-1][1] + 0.5, 2))
            beat_durations[-1] = round(beat_durations[-1] + tail_extra, 2)
        else:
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
            width=target_w,
            height=target_h,
            fps=30,
            preset="veryfast",
            temp_scale_factor=2,
        )

    def stage_b2_master_clean(stage_dir: Path, ctx: dict) -> dict:
        # Clean master WITHOUT subtitles so B3 Shorts never get double-burned captions
        return render_b2_episode(
            video_in=Path(ctx["b4_visual_bed"]["bed_mp4"]),
            audio_in=args.audio,
            out_mp4=ep_out / "b2_master_clean.mp4",
            ass_path=None,
            vertical=is_vertical,
        )

    def stage_b2_render(stage_dir: Path, ctx: dict) -> dict:
        ass_path = write_ass_subtitles(
            captions,
            stage_dir / "episode.ass",
            play_res=(target_w, target_h),
            auto_split=not captions_pre_split,
        )
        res = render_b2_episode(
            video_in=Path(ctx["b4_visual_bed"]["bed_mp4"]),
            audio_in=args.audio,
            out_mp4=ep_out / "b2_episode_60s.mp4",
            ass_path=ass_path,
            vertical=is_vertical,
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
            expected_resolution=target_res,
            expected_duration_sec=audio_dur,
            ass_path=Path(ctx["b2_render"]["ass_file"]),
            review_frames_dir=frames_dir / ("b2_9x16" if is_vertical else "b2_16x9"),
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
