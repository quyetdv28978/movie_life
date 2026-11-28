#!/usr/bin/env python3
"""Live B2 + B3 end-to-end smoke run using real KorvaTTS 60s audio + thin ffmpeg layer (#426).

Produces:
- B2: 1920x1080 60s episode MP4 (synthetic copyright-clean bed + KorvaTTS audio + Vietnamese ASS)
- B3: 3x vertical 1080x1920 (9:16) Shorts cut from highlight windows + burned HookBold/Default ASS
- Report: benchmarks/b2_b3_live_report.json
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
from movie_life.render import render_b2_episode, render_b3_shorts, write_ass_subtitles

INCEPTION_CAPTIONS = [
    {"start_sec": 0.0, "end_sec": 8.0, "style": "HookBold", "text": "Giấc mơ 5 phút nhưng trôi qua cả chục năm?"},
    {"start_sec": 8.0, "end_sec": 19.0, "text": "Inception của Christopher Nolan là bài toán tâm lý cực kỳ tàn nhẫn."},
    {"start_sec": 19.0, "end_sec": 31.0, "text": "Dom Cobb (Leonardo DiCaprio) đi gieo ý tưởng sâu vào tiềm thức qua nhiều tầng mơ."},
    {"start_sec": 31.0, "end_sec": 44.0, "text": "Nhạc nền Hans Zimmer làm chậm từ ca khúc cổ điển Pháp để khớp độ giãn thời gian."},
    {"start_sec": 44.0, "end_sec": 55.0, "text": "Con quay totem cảnh cuối không quan trọng ngã hay đứng — Cobb đã không còn nhìn lại."},
    {"start_sec": 55.0, "end_sec": 63.2, "text": "Cảnh cuối là hiện thực hay Limbo? Bình luận bên dưới nhé!"},
]

INCEPTION_HIGHLIGHTS = [
    {
        "start_sec": 0.0,
        "end_sec": 18.0,
        "hook_title": "Giấc mơ 5 phút = 10 năm?",
        "reason": "Opening hook + Inception premise",
    },
    {
        "start_sec": 30.0,
        "end_sec": 45.0,
        "hook_title": "Bí mật nhạc nền Hans Zimmer",
        "reason": "Standout trivia beat on time dilation score",
    },
    {
        "start_sec": 45.0,
        "end_sec": 63.0,
        "hook_title": "Cảnh cuối: Thực hay Limbo?",
        "reason": "Emotional payoff + comment CTA",
    },
]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run live B2 + B3 smoke pipeline")
    parser.add_argument("--episode-id", default="ep_inception_smoke")
    parser.add_argument("--audio", type=Path, default=ROOT / "voices/korva-tts/sample_60s_khanh_vy.wav")
    parser.add_argument("--out-root", type=Path, default=ROOT / "infra/vps/out")
    parser.add_argument("--report", type=Path, default=ROOT / "benchmarks/b2_b3_live_report.json")
    args = parser.parse_args()

    ep_out = args.out_root / args.episode_id
    orch = EpisodeOrchestrator(args.out_root)

    def stage_visual_bed(stage_dir: Path, ctx: dict) -> dict:
        bed = generate_synthetic_clip(stage_dir / "bed_10s.mp4", duration_sec=10)
        return {"bed_mp4": str(bed), "bytes": bed.stat().st_size}

    def stage_b2_render(stage_dir: Path, ctx: dict) -> dict:
        ass_path = write_ass_subtitles(INCEPTION_CAPTIONS, stage_dir / "episode.ass", play_res=(1920, 1080))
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
            highlights=INCEPTION_HIGHLIGHTS,
            out_dir=ep_out / "b3_shorts",
            caption_segments=INCEPTION_CAPTIONS,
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
        "audio_source": str(args.audio.relative_to(ROOT)) if args.audio.is_relative_to(ROOT) else str(args.audio),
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
