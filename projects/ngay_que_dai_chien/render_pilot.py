#!/usr/bin/env python3
"""Render the Ngay Que Dai Chien pilot (75s, 1920x1080, 30fps, H.264 + AAC).

Usage (local smoke test, 3s at reduced size, synthesized audio):
    python3 render_pilot.py --out out/smoke.mp4 --synth-audio \\
        --start 14 --end 17 --width 640 --height 360

Usage (full pilot on VPS B0b, real licensed tracks — see README.md):
    ./render_pilot.sh

Audio rules:
  * --synth-audio builds a light synthetic mix (drums/wind/whoosh/boom) for
    technical smoke tests ONLY. It is never the submitted pilot.
  * --audio-dir <dir> mixes the real licensed tracks from audio_plan.json.
    If any slot file is missing the render FAILS (gate) — lock the tracks
    first (Research/AGY), do not render a muted pilot.
  * With neither flag the output is video-only.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import audio as audio_mod
from engine import choreography as choreo
from engine import handdrawn_fx
from engine import render as render_mod


def main(argv=None):
    ap = argparse.ArgumentParser(description="Render Ngay Que Dai Chien pilot")
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--storyboard",
                    default=os.path.join(here, "storyboard_pilot.json"))
    ap.add_argument("--audio-plan",
                    default=os.path.join(here, "audio_plan.json"))
    ap.add_argument("--out", required=True,
                    help="Output mp4 path, e.g. /out/ngay_que_dai_chien/pilot_ngay_que_dai_chien.mp4")
    ap.add_argument("--audio-dir", default=None,
                    help="Directory with licensed <slot>.wav/.mp3 files")
    ap.add_argument("--synth-audio", action="store_true",
                    help="Synthesize a light drum/wind/SFX mix (smoke test only)")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=None)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--crf", type=int, default=18)
    ap.add_argument("--preset", default="medium")
    ap.add_argument("--overlays-dir", default=None,
                    help="Directory with hand-drawn PNG RGBA overlays (shot subdirs or single shot dir)")
    ap.add_argument("--generate-overlays", action="store_true",
                    help="Generate deterministic procedural hand-drawn overlays (S07) into --overlays-dir before rendering")
    ap.add_argument("--frame-png", default=None,
                    help="Also dump one PNG frame at --start time (debug)")
    ap.add_argument("--check", action="store_true",
                    help="ffprobe-verify the output against the pilot spec")
    args = ap.parse_args(argv)

    sb = choreo.load_storyboard(args.storyboard)
    errors = choreo.validate_storyboard(sb)
    if errors:
        print("storyboard errors:")
        for e in errors:
            print(f"  - {e}")
        return 2
    if args.fps != sb.get("fps", 30):
        print(f"warning: --fps {args.fps} differs from storyboard "
              f"fps {sb.get('fps')}")

    end = args.end if args.end is not None else float(sb["target_duration_sec"])
    audio_wav = None
    audio_plan = None
    if args.synth_audio and args.audio_dir:
        print("error: --synth-audio and --audio-dir are mutually exclusive")
        return 2
    if args.synth_audio:
        print("building synthetic smoke-test mix ...")
        mix = audio_mod.build_synth_mix(sb, end - args.start,
                                        start_sec=args.start)
        out_dir = os.path.dirname(os.path.abspath(args.out))
        os.makedirs(out_dir, exist_ok=True)
        audio_wav = os.path.join(out_dir, "_synth_mix.wav")
        audio_mod.write_wav(audio_wav, mix)
        print(f"  synth mix: {audio_wav} ({end - args.start:.1f}s)")
    if args.audio_dir:
        audio_plan = audio_mod.load_audio_plan(args.audio_plan)
        plan_errors = audio_mod.validate_audio_plan(audio_plan)
        if plan_errors:
            print("audio plan errors:")
            for e in plan_errors:
                print(f"  - {e}")
            return 2
        missing = audio_mod.missing_real_tracks(audio_plan, args.audio_dir)
        if missing:
            print("AUDIO GATE: missing licensed tracks in "
                  f"{args.audio_dir}: {', '.join(missing)}")
            print("Lock URLs + licenses in audio_plan.json first "
                  "(Research/AGY). Refusing to render a muted pilot.")
            return 3

    overlays_dir = args.overlays_dir or None
    if args.generate_overlays:
        if not overlays_dir:
            overlays_dir = os.path.join(
                os.path.dirname(os.path.abspath(args.out)), "_overlays")
        s07_dir = (overlays_dir if os.path.basename(os.path.normpath(overlays_dir)).upper() == "S07"
                   else os.path.join(overlays_dir, "S07"))
        generated = handdrawn_fx.generate_s07_overlays(s07_dir)
        print(f"generated {len(generated['frames'])} S07 hand-drawn overlays -> {s07_dir}")

    if args.frame_png:
        png = render_mod.render_frames_to_png(
            sb, args.start, args.width, args.height,
            overlays_dir=overlays_dir)
        with open(args.frame_png, "wb") as fh:
            fh.write(png)
        print(f"debug frame at {args.start}s -> {args.frame_png} "
              f"({len(png)} bytes)")

    def progress(done, total, elapsed):
        rate = done / max(elapsed, 0.01)
        print(f"  frame {done}/{total} ({rate:.1f} fps, {elapsed:.0f}s)",
              flush=True)

    print(f"rendering {args.start:.1f}s..{end:.1f}s "
          f"({args.width}x{args.height}@{args.fps}) -> {args.out}")
    t0 = time.time()
    try:
        result = render_mod.render_video(
            sb, args.out, start=args.start, end=end,
            width=args.width, height=args.height, fps=args.fps,
            audio_wav=audio_wav, audio_dir=args.audio_dir,
            audio_plan=audio_plan, crf=args.crf, preset=args.preset,
            progress=progress, overlays_dir=overlays_dir)
    except FileNotFoundError as exc:
        print(f"AUDIO GATE: {exc}")
        return 3
    print(f"done: {result['frames']} frames in {result['elapsed_sec']}s "
          f"(wall {time.time() - t0:.1f}s)")

    if args.check:
        expect_dur = end - args.start
        passed, checks = render_mod.check_pilot(
            args.out, expect_width=args.width, expect_height=args.height,
            expect_fps=args.fps, expect_duration=expect_dur,
            expect_audio=(audio_wav is not None or args.audio_dir is not None))
        for (name, ok, detail) in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        return 0 if passed else 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
