"""Frame loop: storyboard -> Cairo frames -> ffmpeg (H.264 + AAC, loudnorm).

Video is piped to ffmpeg as raw RGB frames (no intermediate PNGs on disk,
so a 75s 1080p render does not fill the disk with frames). Audio comes either
from a pre-mixed wav (synth smoke test) or from real licensed files mixed by
ffmpeg itself (see audio.real_mix_inputs). Output: 1920x1080, 30 fps,
H.264 yuv420p, AAC stereo, loudnorm -14 LUFS / -1.5 dBTP.
"""

from __future__ import annotations

from fractions import Fraction
import io
import json
import os
import subprocess
import time

import cairo

from . import audio as audio_mod
from . import choreography as choreo
from . import scene


def render_frames_to_png(sb, t, width, height, overlays_dir=None):
    """Render a single frame at time t to PNG bytes (debug / tests)."""
    state = choreo.frame_state(sb, t)
    frame_index = int(round(t * sb.get("fps", 30)))
    overlays = scene.OverlayLoader(overlays_dir) if overlays_dir else None
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, width, height)
    ctx = cairo.Context(surface)
    scene.draw_frame(ctx, sb, state, width, height, frame_index,
                     overlays=overlays)
    buf = io.BytesIO()
    surface.write_to_png(buf)
    return buf.getvalue()


def render_video(sb, out_path, start=0.0, end=None, width=1920, height=1080,
                 fps=30, audio_wav=None, audio_dir=None, audio_plan=None,
                 crf=18, preset="medium", log_every=60, progress=None,
                 overlays_dir=None):
    """Render [start, end) seconds of the storyboard to out_path.

    Exactly one audio source: ``audio_wav`` (pre-mixed wav, e.g. synth) or
    (``audio_dir`` + ``audio_plan``) for the real licensed mix. ``None`` for
    both renders video-only. Returns a dict with frames, seconds, out_path.
    """
    if end is None:
        end = float(sb["target_duration_sec"])
    duration = end - start
    if duration <= 0:
        raise ValueError(f"empty render range: start={start} end={end}")
    if audio_wav is not None and audio_dir is not None:
        raise ValueError("pass audio_wav OR audio_dir, not both")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)

    # Build the ffmpeg command. Frames are piped as raw BGRA: cairo
    # FORMAT_ARGB32 stores 32-bit little-endian BGRA, which matches ffmpeg's
    # `bgra` pixel format exactly (opaque content, so premultiplication is
    # a no-op). FORMAT_RGB24 would be wrong here — it is also 32-bit/pixel.
    cmd = ["ffmpeg", "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "bgra",
           "-s", f"{width}x{height}", "-r", str(fps), "-i", "-"]
    audio_map = None
    filter_complex = None
    if audio_wav is not None:
        cmd += ["-i", audio_wav]
        filter_complex = "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        audio_map = "[aout]"
    elif audio_dir is not None:
        files, filter_complex, n_in = audio_mod.real_mix_inputs(
            audio_plan, audio_dir, sb)
        for f in files:
            cmd += ["-i", f]
        audio_map = "[aout]"
    if filter_complex is not None:
        cmd += ["-filter_complex", filter_complex]
    cmd += ["-map", "0:v"]
    if audio_map is not None:
        cmd += ["-map", audio_map]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-preset", preset, "-crf", str(crf),
            "-r", str(fps), "-video_track_timescale", str(fps)]
    if audio_map is not None:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    cmd += ["-t", f"{duration:.3f}", out_path]

    overlays = scene.OverlayLoader(overlays_dir) if overlays_dir else None
    n_frames = int(round(duration * fps))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    try:
        for i in range(n_frames):
            t = start + i / fps
            state = choreo.frame_state(sb, t, fps=fps)
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
            ctx = cairo.Context(surface)
            scene.draw_frame(ctx, sb, state, width, height,
                             int(round(t * fps)), overlays=overlays)
            proc.stdin.write(surface.get_data())
            if progress is not None and (i % log_every == 0 or i == n_frames - 1):
                progress(i + 1, n_frames, time.time() - t0)
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed with code {proc.returncode}")
    return {
        "frames": n_frames,
        "seconds": duration,
        "out_path": out_path,
        "elapsed_sec": round(time.time() - t0, 1),
    }


def probe_video(path):
    """ffprobe a rendered file. Returns dict of stream facts."""
    out = subprocess.run(
        ["ffprobe", "-v", "quiet", "-print_format", "json",
         "-show_streams", "-show_format", path],
        capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    video = next((s for s in data["streams"] if s["codec_type"] == "video"),
                 None)
    audio_s = next((s for s in data["streams"] if s["codec_type"] == "audio"),
                   None)
    fmt = data.get("format", {})
    return {
        "path": path,
        "video_codec": video["codec_name"] if video else None,
        "width": video["width"] if video else None,
        "height": video["height"] if video else None,
        "fps": (float(Fraction(video["avg_frame_rate"])) if video
                and video.get("avg_frame_rate") else None),
        "pix_fmt": video.get("pix_fmt") if video else None,
        "audio_codec": audio_s["codec_name"] if audio_s else None,
        "audio_channels": audio_s.get("channels") if audio_s else None,
        "audio_sample_rate": audio_s.get("sample_rate") if audio_s else None,
        "duration": float(fmt.get("duration", 0.0)),
    }


def check_pilot(path, expect_width=1920, expect_height=1080, expect_fps=30,
                expect_duration=75.0, expect_audio=True, dur_tol=0.6):
    """Verify a rendered pilot against the spec. Returns (passed, checks).

    checks: list of (name, passed, detail). ``passed`` is True only if every
    check passes.
    """
    info = probe_video(path)
    checks = []

    def _add(name, ok, detail):
        checks.append((name, bool(ok), detail))

    _add("video_codec_h264", info["video_codec"] == "h264",
         f"codec={info['video_codec']}")
    _add("resolution", (info["width"], info["height"]) ==
         (expect_width, expect_height),
         f"{info['width']}x{info['height']}")
    _add("fps", info["fps"] is not None and abs(info["fps"] - expect_fps) < 0.5,
         f"fps={info['fps']}")
    _add("pix_fmt_yuv420p", info["pix_fmt"] == "yuv420p",
         f"pix_fmt={info['pix_fmt']}")
    _add("duration", abs(info["duration"] - expect_duration) <= dur_tol,
         f"duration={info['duration']:.2f}s expected {expect_duration}s")
    if expect_audio:
        _add("audio_aac", info["audio_codec"] == "aac",
             f"audio={info['audio_codec']}")
        _add("audio_stereo_48k",
             info["audio_channels"] == 2
             and info["audio_sample_rate"] == "48000",
             f"ch={info['audio_channels']} sr={info['audio_sample_rate']}")
    return all(c[1] for c in checks), checks
