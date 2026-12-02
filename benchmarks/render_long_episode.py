#!/usr/bin/env python3
"""Generalized CLI for rendering long-form review episodes (20-60 min, 1920x1080).

Takes a script JSON (eleceed_12m_script.json schema: beats with narration_display,
narration_tts, visual_prompt), narration audio, and beat images directory:
  1. Scales beat timings to the real narration audio duration (no drift).
  2. Pre-normalizes audio (+ optional ducked BGM) to -14 LUFS / TP <= -1.0 dBTP
     AAC (.m4a) BEFORE muxing, so video is encoded only once.
  3. Builds a 1080p Ken Burns visual bed across all beats (with optional CTA card).
  4. Muxes visual bed + pre-normalized audio + ASS subtitles via render_b2_episode.
  5. Runs self_review_render and writes render_report.json.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from movie_life.render import (  # noqa: E402
    pre_normalize_audio,
    probe_media_duration,
    render_b2_episode,
    self_review_render,
    validate_ass_layout,
    write_ass_subtitles,
)

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")


def _list_images(images_dir: Path) -> list[Path]:
    imgs = sorted(
        p
        for p in images_dir.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS and p.stat().st_size > 100
    )
    if not imgs:
        raise FileNotFoundError(f"No valid images found in {images_dir}")
    return imgs


def _find_indexed_image(images_dir: Path, idx: int, fallback: list[Path]) -> Path:
    for ext in IMAGE_EXTS:
        for pat in (f"img_{idx:02d}{ext}", f"img_{idx:03d}{ext}", f"beat_{idx:03d}{ext}", f"{idx:02d}{ext}", f"{idx:03d}{ext}"):
            cand = images_dir / pat
            if cand.exists() and cand.stat().st_size > 100:
                return cand
    if 1 <= idx <= len(fallback):
        return fallback[idx - 1]
    raise FileNotFoundError(f"Image index {idx} not found in {images_dir}")


def resolve_beat_images(
    beats: list[dict[str, Any]],
    images_dir: Path,
    beat_map: list[Any] | None = None,
) -> list[Path]:
    """Resolve one image path per beat, avoiding adjacent duplicates when auto-mapping."""
    all_imgs = _list_images(images_dir)
    if beat_map is not None:
        if len(beat_map) != len(beats):
            raise ValueError(f"beat_map length ({len(beat_map)}) != beats length ({len(beats)})")
        resolved: list[Path] = []
        for entry in beat_map:
            if isinstance(entry, int):
                resolved.append(_find_indexed_image(images_dir, entry, all_imgs))
            else:
                p = images_dir / str(entry)
                if not p.exists():
                    raise FileNotFoundError(f"Missing mapped image: {p}")
                resolved.append(p)
        return resolved

    resolved = []
    for idx, beat in enumerate(beats):
        if beat.get("image"):
            p = Path(beat["image"])
            if not p.is_absolute():
                p = images_dir / p
            if not p.exists():
                raise FileNotFoundError(f"Missing beat image: {p}")
            resolved.append(p)
        elif beat.get("image_index") is not None:
            resolved.append(_find_indexed_image(images_dir, int(beat["image_index"]), all_imgs))
        else:
            img = all_imgs[idx % len(all_imgs)]
            if resolved and img == resolved[-1] and len(all_imgs) > 1:
                img = all_imgs[(idx + 1) % len(all_imgs)]
            resolved.append(img)
    return resolved


def compute_beat_timings(
    beats: list[dict[str, Any]],
    audio_duration_sec: float,
    target_minutes: float | None = None,
) -> list[dict[str, Any]]:
    """Scale beat durations proportionally to match actual narration audio duration."""
    if not beats:
        raise ValueError("Script JSON has 0 beats")
    if audio_duration_sec <= 0:
        raise ValueError(f"Invalid audio duration: {audio_duration_sec}")

    raw_weights: list[float] = []
    for b in beats:
        if b.get("duration_sec") is not None and float(b["duration_sec"]) > 0:
            raw_weights.append(float(b["duration_sec"]))
        elif b.get("start_sec") is not None and b.get("end_sec") is not None:
            d = float(b["end_sec"]) - float(b["start_sec"])
            raw_weights.append(max(1.0, d))
        else:
            text = str(b.get("narration_tts") or b.get("narration_display") or "")
            raw_weights.append(float(max(1, len(text.split()))))

    total_weight = sum(raw_weights)
    timings: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, (beat, w) in enumerate(zip(beats, raw_weights), start=1):
        if idx == len(beats):
            dur = round(max(0.5, audio_duration_sec - cursor), 3)
        else:
            dur = round(audio_duration_sec * (w / total_weight), 3)
        start_s = round(cursor, 3)
        end_s = round(cursor + dur, 3)
        cursor = end_s
        timings.append(
            {
                "beat": beat.get("beat", idx),
                "start_sec": start_s,
                "end_sec": end_s,
                "duration_sec": dur,
                "text": str(beat.get("narration_display") or beat.get("narration") or "").strip(),
            }
        )

    if target_minutes is not None and target_minutes > 0:
        target_sec = target_minutes * 60.0
        ratio = audio_duration_sec / target_sec
        if ratio < 0.5 or ratio > 1.8:
            print(
                f"[warn] audio duration ({audio_duration_sec:.1f}s) differs significantly from "
                f"target_minutes ({target_minutes:.1f}m = {target_sec:.1f}s)",
                file=sys.stderr,
                flush=True,
            )
    return timings


def build_endscreen_cta(
    base_img: Path,
    out_png: Path,
    title: str = "TẬP REVIEW HOÀN THÀNH",
    subtitle: str = "ĐĂNG KÝ KÊNH ĐỂ XEM TẬP MỚI!",
    width: int = 1920,
    height: int = 1080,
) -> Path:
    """Create crisp End-Screen CTA frame with Vietnamese subscribe CTA overlay."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(base_img).convert("RGBA")
    scale = max(width / im.width, height / im.height)
    nw, nh = int(round(im.width * scale)), int(round(im.height * scale))
    im = im.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - width) // 2
    top = (nh - height) // 2
    im = im.crop((left, top, left + width, top + height))

    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rounded_rectangle(
        [(int(width * 0.32), int(height * 0.14)), (int(width * 0.94), int(height * 0.80))],
        radius=36,
        fill=(10, 14, 28, 215),
        outline=(56, 189, 248, 230),
        width=4,
    )

    font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font_reg = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    f_tag = ImageFont.truetype(font_bold, 34)
    f_title = ImageFont.truetype(font_bold, 56)
    f_sub = ImageFont.truetype(font_reg, 36)
    f_btn = ImageFont.truetype(font_bold, 42)
    f_note = ImageFont.truetype(font_reg, 28)

    x0 = int(width * 0.36)
    draw.text((x0, int(height * 0.19)), title[:48], font=f_tag, fill=(56, 189, 248, 255))
    draw.text((x0, int(height * 0.26)), "ĐĂNG KÝ KÊNH", font=f_title, fill=(255, 255, 255, 255))
    draw.text((x0, int(height * 0.34)), subtitle[:42], font=f_sub, fill=(250, 204, 21, 255))

    btn_y = int(height * 0.56)
    draw.rounded_rectangle(
        [(x0, btn_y), (x0 + 540, btn_y + 105)],
        radius=52,
        fill=(220, 38, 38, 255),
        outline=(255, 255, 255, 180),
        width=3,
    )
    draw.text((x0 + 70, btn_y + 26), "▶  ĐĂNG KÝ KÊNH", font=f_btn, fill=(255, 255, 255, 255))
    draw.text(
        (x0, int(height * 0.72)),
        "Bấm Like & Chuông thông báo để không bỏ lỡ tập mới",
        font=f_note,
        fill=(203, 213, 225, 255),
    )

    final = Image.alpha_composite(im, overlay).convert("RGB")
    final.save(out_png, format="PNG")
    return out_png


def build_fast_visual_bed(
    beat_images: list[Path],
    beat_durations: list[float],
    out_mp4: Path,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    static_last_beat: bool = True,
) -> dict[str, Any]:
    """Sub-pixel smooth Ken Burns visual bed via Pillow BICUBIC + ease-in-out piped to ffmpeg rawvideo."""
    t0 = time.monotonic()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    target_ar = width / float(height)

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for idx, (img_path, dur) in enumerate(zip(beat_images, beat_durations)):
            dur_s = max(0.5, float(dur))
            frames = max(1, int(round(dur_s * fps)))
            with Image.open(img_path) as raw_im:
                im = raw_im.convert("RGB")
            try:
                src_w, src_h = im.size
                src_ar = src_w / float(src_h)
                if src_ar > target_ar:
                    base_h = float(src_h)
                    base_w = base_h * target_ar
                else:
                    base_w = float(src_w)
                    base_h = base_w / target_ar
                cx = src_w / 2.0
                cy = src_h / 2.0

                if static_last_beat and idx == len(beat_images) - 1:
                    box = (cx - base_w / 2.0, cy - base_h / 2.0, cx + base_w / 2.0, cy + base_h / 2.0)
                    frame_bytes = im.resize((width, height), Image.Resampling.BICUBIC, box=box).tobytes()
                    for _ in range(frames):
                        proc.stdin.write(frame_bytes)
                else:
                    z_start, z_end = (1.0, 1.12) if idx % 2 == 0 else (1.12, 1.0)
                    denom = float(max(1, frames - 1))
                    boxes: list[tuple[float, float, float, float]] = []
                    for f in range(frames):
                        t = f / denom
                        ease = t * t * (3.0 - 2.0 * t)
                        z = z_start + (z_end - z_start) * ease
                        cw = base_w / z
                        ch = base_h / z
                        boxes.append((cx - cw / 2.0, cy - ch / 2.0, cx + cw / 2.0, cy + ch / 2.0))

                    def _render_frame(box: tuple[float, float, float, float]) -> bytes:
                        return im.resize((width, height), Image.Resampling.BICUBIC, box=box).tobytes()

                    workers = min(3, max(1, os.cpu_count() or 2))
                    if workers > 1 and frames >= 8:
                        batch_size = 16
                        with ThreadPoolExecutor(max_workers=workers) as pool:
                            for start_i in range(0, frames, batch_size):
                                chunk = boxes[start_i : start_i + batch_size]
                                for frame_bytes in pool.map(_render_frame, chunk):
                                    proc.stdin.write(frame_bytes)
                    else:
                        for box in boxes:
                            proc.stdin.write(_render_frame(box))
            finally:
                im.close()

            if (idx + 1) % 20 == 0 or idx == len(beat_images) - 1:
                print(
                    f"[bed] rendered {idx + 1}/{len(beat_images)} beats ({round(time.monotonic() - t0, 1)}s)",
                    flush=True,
                )
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass

    stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, cmd, stderr=stderr_bytes.decode("utf-8", errors="replace"))

    return {
        "stage": "b4_visual_bed",
        "engine": "pillow-subpixel-bicubic",
        "beat_count": len(beat_images),
        "bed_mp4": str(out_mp4),
        "bytes": out_mp4.stat().st_size,
        "duration_sec": probe_media_duration(out_mp4),
        "resolution": f"{width}x{height}",
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }


def run_long_episode_render(
    script_json: Path,
    audio_path: Path,
    images_dir: Path,
    out_mp4: Path,
    work_dir: Path | None = None,
    target_minutes: float | None = None,
    bgm_path: Path | None = None,
    bgm_duck_db: float = -26.0,
    ass_path: Path | None = None,
    beat_map_json: Path | None = None,
    cta_title: str | None = None,
    cta_subtitle: str = "ĐĂNG KÝ KÊNH ĐỂ XEM TẬP MỚI!",
    enable_cta: bool = True,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    skip_self_review: bool = False,
) -> dict[str, Any]:
    script = json.loads(script_json.read_text(encoding="utf-8"))
    beats = script.get("beats") or []
    if not beats:
        raise ValueError(f"No 'beats' found in {script_json}")

    wdir = work_dir or (out_mp4.parent / f".{out_mp4.stem}_work")
    wdir.mkdir(parents=True, exist_ok=True)

    audio_dur = probe_media_duration(audio_path)
    timings = compute_beat_timings(beats, audio_dur, target_minutes=target_minutes)
    (wdir / "beat_timings.json").write_text(json.dumps(timings, ensure_ascii=False, indent=2), encoding="utf-8")

    beat_map = json.loads(beat_map_json.read_text(encoding="utf-8")) if beat_map_json else None
    beat_images = resolve_beat_images(beats, images_dir, beat_map=beat_map)

    if enable_cta:
        title = cta_title or str(script.get("title") or "TẬP REVIEW HOÀN THÀNH")
        cta_png = build_endscreen_cta(
            beat_images[-1],
            wdir / "endscreen_cta.png",
            title=title,
            subtitle=cta_subtitle,
            width=width,
            height=height,
        )
        beat_images[-1] = cta_png

    if ass_path is None:
        ass_file = wdir / f"{out_mp4.stem}.ass"
        segs = [
            {"start_sec": t["start_sec"], "end_sec": t["end_sec"], "text": t["text"], "style": "Default"}
            for t in timings
            if t["text"]
        ]
        write_ass_subtitles(segs, ass_file, play_res=(width, height))
        # Fail-fast (CĐ3, #2071): a cue >2 lines or a line >44 chars would
        # otherwise fail only ~70 min later in self_review_render.
        ass_violations = validate_ass_layout(ass_file, expected_resolution=f"{width}x{height}")
        if ass_violations:
            raise RuntimeError(f"ASS layout check FAILED for {ass_file.name}: {ass_violations[:5]}")
    else:
        ass_file = ass_path

    # Step 1: Pre-normalize audio (+ BGM ducking) to -14 LUFS / TP <= -1.0 dBTP AAC BEFORE muxing
    norm_m4a = wdir / "audio_norm.m4a"
    norm_report = pre_normalize_audio(
        audio_in=audio_path,
        out_audio=norm_m4a,
        bgm_path=bgm_path,
        bgm_duck_db=bgm_duck_db,
    )
    print(f"[audio] Pre-normalized: {norm_report}", flush=True)

    # Step 2: Build 1080p visual bed (pad final beat by 2.0s so video never ends before audio)
    beat_durations = [float(t["duration_sec"]) for t in timings]
    beat_durations[-1] += 2.0
    bed_mp4 = wdir / "visual_bed.mp4"
    bed_report = build_fast_visual_bed(
        beat_images=beat_images,
        beat_durations=beat_durations,
        out_mp4=bed_mp4,
        width=width,
        height=height,
        fps=fps,
        static_last_beat=enable_cta,
    )

    # Step 3: Single-pass mux + ASS burn-in (audio_pre_normalized=True -> -c:a copy, zero video re-encode)
    render_report = render_b2_episode(
        video_in=bed_mp4,
        audio_in=norm_m4a,
        out_mp4=out_mp4,
        ass_path=ass_file,
        vertical=(height > width),
        bgm_path=bgm_path,
        bgm_duck_db=bgm_duck_db,
        audio_pre_normalized=True,
    )

    review_report: dict[str, Any] | None = None
    if not skip_self_review:
        review_dir = wdir / "review_frames"
        review_dir.mkdir(parents=True, exist_ok=True)
        review_report = self_review_render(
            out_mp4,
            expected_resolution=f"{width}x{height}",
            expected_duration_sec=audio_dur,
            ass_path=ass_file,
            review_frames_dir=review_dir,
        )

    full_report = {
        "episode": script.get("episode", out_mp4.stem),
        "target_minutes": target_minutes,
        "audio_duration_sec": audio_dur,
        "beat_cuts_count": len(beats),
        "avg_beat_sec": round(sum(float(t["duration_sec"]) for t in timings) / len(timings), 2),
        "max_beat_sec": max(float(t["duration_sec"]) for t in timings),
        "pre_normalize": norm_report,
        "bed": bed_report,
        "render": render_report,
        "self_review": review_report,
    }
    (wdir / "render_report.json").write_text(json.dumps(full_report, ensure_ascii=False, indent=2), encoding="utf-8")
    return full_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Generalized long-episode (20-60m) B2/B4 renderer CLI")
    parser.add_argument("--script-json", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--images-dir", type=Path, required=True)
    parser.add_argument("--out-mp4", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--target-minutes", type=float, default=None)
    parser.add_argument("--bgm", type=Path, default=None)
    parser.add_argument("--bgm-duck-db", type=float, default=-26.0)
    parser.add_argument("--ass", type=Path, default=None)
    parser.add_argument("--beat-map", type=Path, default=None)
    parser.add_argument("--cta-title", default=None)
    parser.add_argument("--cta-subtitle", default="ĐĂNG KÝ KÊNH ĐỂ XEM TẬP MỚI!")
    parser.add_argument("--no-cta", action="store_true")
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--height", type=int, default=1080)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--skip-self-review", action="store_true")
    args = parser.parse_args()

    report = run_long_episode_render(
        script_json=args.script_json,
        audio_path=args.audio,
        images_dir=args.images_dir,
        out_mp4=args.out_mp4,
        work_dir=args.work_dir,
        target_minutes=args.target_minutes,
        bgm_path=args.bgm,
        bgm_duck_db=args.bgm_duck_db,
        ass_path=args.ass,
        beat_map_json=args.beat_map,
        cta_title=args.cta_title,
        cta_subtitle=args.cta_subtitle,
        enable_cta=not args.no_cta,
        width=args.width,
        height=args.height,
        fps=args.fps,
        skip_self_review=args.skip_self_review,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "self_review"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
