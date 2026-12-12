"""HTML/Playwright + ffmpeg vertical Shorts packaging template (#808, per #806).

Main packaging path (AGY 3-party decision, TechLead cross-check Rule 58):
scene list + narration audio + narration_display + PhoWhisper-medium timing
-> 1080x1920 vertical video.

Pipeline
--------
1. Validate the scene list (pace 2.5-4.0 s/scene, contiguous from 0).
2. Render two 1080x1920 HTML layers per scene: a background layer (image +
   grade + vignette + scrims) and a UI layer (hook title in the first 3 s,
   progress bar, time label, scene label) shot on a transparent background.
   Frame capture prefers Playwright when installed; otherwise it falls back
   to the headless Chromium ``--screenshot`` CLI (same HTML, same output).
3. Turn each background still into a Ken Burns clip (ffmpeg zoompan), then
   composite the static UI layer on top (overlay AFTER zoompan) so the UI
   never moves or crops (#826 fix: zooming the composited frame cut the
   progress bar / time label at zoom > ~1.07), and concat the clips.
4. Mix narration (KorvaTTS only -- never edge-tts) with an optional CC0
   music bed ducked under the voice, then loudnorm to -14 LUFS with the
   true-peak guard from render.py (same helpers as B2/B3).
5. Burn ASS subtitles from narration_display (never STT text), timed by
   PhoWhisper-medium word timestamps when available, else by script beats
   scaled to the real audio length (Rule 59b WER>0.35 fallback).
6. Post-render self-review gate (render.self_review_render).

Explicitly OUT of this template (per #808 brief):
- lumreels is NOT integrated here: it stays an optional packaging layer
  only after research confirms its license + trial evidence.
- No 3D puppet render (RicksClips) as the main visual.
- Nothing in this module touches container #793 (parasite-short-render),
  which is being fixed for subtitles separately.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from movie_life.render import (  # noqa: E402
    align_captions_with_stt,
    probe_media_duration,
    self_review_render,
    write_ass_subtitles,
)
from movie_life.render import _probe_audio_volume, _run_with_tp_guard  # noqa: E402
from movie_life.text_norm import normalize_vi_numbers, normalize_vi_tts  # noqa: E402

WIDTH = 1080
HEIGHT = 1920
FPS = 30
DRAFT_WIDTH = 540
DRAFT_HEIGHT = 960
DRAFT_FPS = 15
MIN_SCENE_SEC = 2.5
MAX_SCENE_SEC = 4.0
CAPTION_FONT = "Be Vietnam Pro"
HOOK_FONT = "Montserrat"
TEMPLATE_DIR = Path(__file__).resolve().parents[2] / "templates" / "shorts"
SCENE_HTML = TEMPLATE_DIR / "scene.html"

# Sample placeholder palettes (one per B4 beat key). Real B4 FastSD images
# replace these on the VPS; placeholders only prove the pipeline locally.
SAMPLE_PALETTES: dict[str, tuple[str, str]] = {
    "beat1": ("#1d3a3a", "#c98a3d"),
    "beat2": ("#3a2a1a", "#8a6a3a"),
    "beat3": ("#2a3a1a", "#d8d8c0"),
    "beat4": ("#101828", "#3a6a8a"),
    "beat5a": ("#0a1a2a", "#1a4a5a"),
    "beat5b": ("#3a5a1a", "#f0d080"),
    "beat6": ("#14100a", "#d4a017"),
    "cta": ("#101010", "#3a3a3a"),
}


# ---------------------------------------------------------------- validation
def validate_scenes(scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Validate pace + contiguity. Returns normalized scenes sorted by start."""
    if not scenes:
        raise ValueError("Scene list is empty")
    norm = sorted(scenes, key=lambda s: float(s["start_sec"]))
    expect = 0.0
    for idx, s in enumerate(norm, start=1):
        start = float(s["start_sec"])
        end = float(s["end_sec"])
        if abs(start - expect) > 0.05:
            raise ValueError(f"Scene #{idx}: gap/overlap, starts at {start}s, expected {expect}s")
        dur = end - start
        if dur < MIN_SCENE_SEC - 0.05 or dur > MAX_SCENE_SEC + 0.05:
            raise ValueError(
                f"Scene #{idx}: duration {dur:.2f}s outside pace "
                f"{MIN_SCENE_SEC}-{MAX_SCENE_SEC}s/scene"
            )
        if not str(s.get("image", "")).strip():
            raise ValueError(f"Scene #{idx}: missing image")
        expect = end
    return norm


def split_beats_into_scenes(
    beats: list[dict[str, Any]],
    scale: float = 1.0,
    total_end: float | None = None,
) -> list[dict[str, Any]]:
    """Split script beats into 2.5-4.0s scenes (even split per beat)."""
    scenes: list[dict[str, Any]] = []
    for b in beats:
        s0 = float(b["t_start"]) * scale
        s1 = float(b["t_end"]) * scale
        dur = s1 - s0
        if dur <= 0:
            continue
        n = max(1, round(dur / 3.25))
        while dur / n > MAX_SCENE_SEC:
            n += 1
        while n > 1 and dur / n < MIN_SCENE_SEC:
            n -= 1
        step = dur / n
        for i in range(n):
            scenes.append(
                {
                    "start_sec": round(s0 + i * step, 2),
                    "end_sec": round(s0 + (i + 1) * step, 2),
                    "image": f"sample:{b.get('image_key', 'beat1')}",
                    "beat": str(b.get("beat", "")),
                    "label": str(b.get("label", "")),
                }
            )
    if total_end is not None and scenes:
        # Only stretch the last scene if it stays inside the pace band;
        # otherwise the caller must add a trailing (CTA) beat instead.
        last_dur = round(total_end, 2) - scenes[-1]["start_sec"]
        if MIN_SCENE_SEC - 0.05 <= last_dur <= MAX_SCENE_SEC + 0.05:
            scenes[-1]["end_sec"] = round(total_end, 2)
    return scenes


# ---------------------------------------------------------------- captions
def build_captions_from_beats(
    script_spec: dict[str, Any],
    audio_dur: float | None,
) -> list[dict[str, Any]]:
    """Captions from narration_display (+ CTA), beats scaled to real audio length.

    Same scaling rule as benchmarks/b2_b3_parasite_e2e.py (Rule 59c): never
    clamp, scale proportionally so the short is never cut short.
    """
    beats = script_spec["beats"]
    cta_cue = script_spec.get("cta_cue")
    nominal_end = max(
        [float(b["t_end"]) for b in beats]
        + ([float(cta_cue["t_end"])] if cta_cue else [])
    ) or 60.0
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
        cta_cue = script_spec.get("cta_cue")
        if cta_cue:
            # CTA has its own timed window: scale it, trim any beat overlap.
            cs = round(float(cta_cue["t_start"]) * scale, 2)
            ce = round(float(cta_cue["t_end"]) * scale, 2)
            if captions[-1]["end_sec"] > cs:
                captions[-1]["end_sec"] = cs
            captions.append({"start_sec": cs, "end_sec": ce, "style": "Default", "text": cta})
        else:
            # No cta_cue: reserve the tail of the final beat for the CTA.
            last = captions[-1]
            last_w = max(1, len(last["text"].split()))
            cta_w = max(1, len(cta.split()))
            span = max(0.5, last["end_sec"] - last["start_sec"])
            cta_dur = max(1.5, round(span * (cta_w / (last_w + cta_w)), 2))
            split_at = round(max(last["start_sec"] + 0.5, last["end_sec"] - cta_dur), 2)
            end_at = last["end_sec"]
            last["end_sec"] = split_at
            captions.append({"start_sec": split_at, "end_sec": end_at, "style": "Default", "text": cta})
    return captions


def _rough_wer(ref_text: str, stt_words: list[dict[str, Any]]) -> float:
    """Rough WER proxy from token diff (used only for the Rule 59b guard)."""
    ref = re.findall(r"[^\W_]+", normalize_vi_tts(unicodedata.normalize("NFC", ref_text)).lower())
    hyp = []
    for w in stt_words:
        hyp.extend(re.findall(r"[^\W_]+", normalize_vi_numbers(str(w.get("word", ""))).lower()))
    if not ref:
        return 1.0
    sm = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    edits = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "equal":
            edits += max(i2 - i1, j2 - j1)
    return round(edits / len(ref), 3)


def build_captions(
    script_spec: dict[str, Any],
    audio_dur: float | None,
    stt_words: list[dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Captions timed by PhoWhisper-medium when usable, else scaled beats.

    Returns (cues, method). Method is 'phowhisper_aligned' or
    'script_beats_scaled' (fallback when no STT words, alignment fails, or
    rough WER > 0.35 per Rule 59b).
    """
    fallback = build_captions_from_beats(script_spec, audio_dur)
    if not stt_words:
        return fallback, "script_beats_scaled"
    try:
        ref_text = " ".join(
            str(b.get("narration_display") or b["narration"]) for b in script_spec["beats"]
        )
        wer = _rough_wer(ref_text, stt_words)
        if wer > 0.35:
            return fallback, f"script_beats_scaled (WER {wer} > 0.35)"
        aligned, _ = align_captions_with_stt(
            script_spec, stt_words, max_chars_per_line=26, max_lines=2, audio_dur=audio_dur
        )
        cues = [
            {
                "start_sec": c["start_sec"],
                "end_sec": c["end_sec"],
                "style": c.get("style", "Default"),
                "text": c["text"],
            }
            for c in aligned
        ]
        return cues, f"phowhisper_aligned (WER {wer})"
    except Exception:  # noqa: BLE001 - any alignment failure falls back to beats
        return fallback, "script_beats_scaled (alignment failed)"


# ---------------------------------------------------------------- HTML frames
def _find_chromium() -> str | None:
    candidates = [
        os.environ.get("CHROMIUM_BIN", ""),
        str(Path.home() / ".cache/ms-playwright/chromium-1255/chrome-linux64/chrome"),
        str(Path.home() / ".cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _render_workers(default: int = 2) -> int:
    raw = os.environ.get("MOVIE_LIFE_RENDER_WORKERS", str(default)).strip()
    try:
        return max(1, min(4, int(raw)))
    except ValueError:
        return default


def _screenshot_playwright(
    html_path: Path,
    png_path: Path,
    transparent: bool = False,
    page: Any = None,
) -> bool:
    if page is not None:
        page.goto(html_path.as_uri())
        page.wait_for_timeout(200)
        page.screenshot(path=str(png_path), omit_background=transparent)
        return True
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
    except ImportError:
        return False
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pw_page = browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
        pw_page.goto(html_path.as_uri())
        pw_page.wait_for_timeout(250)
        pw_page.screenshot(path=str(png_path), omit_background=transparent)
        browser.close()
    return True


def _screenshot_chromium_cli(html_path: Path, png_path: Path, transparent: bool = False) -> None:
    chrome = _find_chromium()
    if not chrome:
        raise RuntimeError(
            "No Playwright and no Chromium binary found. Install Playwright "
            "(pip install playwright) or set CHROMIUM_BIN."
        )
    cmd = [
        chrome,
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--hide-scrollbars",
        f"--window-size={WIDTH},{HEIGHT}",
        f"--screenshot={png_path}",
    ]
    if transparent:
        # Transparent default background so the PNG keeps its alpha channel.
        cmd.append("--default-background-color=00000000")
    cmd.append(html_path.as_uri())
    subprocess.run(
        cmd,
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    )


def render_scene_frame(
    scene: dict[str, Any],
    total_dur: float,
    hook_title: str,
    frame_png: Path,
    html_template: Path = SCENE_HTML,
    fonts_dir: Path | None = None,
    layer: str = "bg",
    page: Any = None,
) -> Path:
    """Render one 1080x1920 HTML layer for a scene (Playwright, else Chromium CLI).

    ``layer="bg"``: background only (image + grade + vignette + scrims).
    ``layer="ui"``: UI only (progress bar, time label, hook, scene label),
    shot on a transparent background so it can be overlaid after zoompan.
    """
    if layer not in ("bg", "ui"):
        raise ValueError(f"Unknown frame layer: {layer!r} (expected 'bg' or 'ui')")
    transparent = layer == "ui"
    tpl = html_template.read_text(encoding="utf-8")
    fonts = (fonts_dir or TEMPLATE_DIR / "fonts").resolve()
    start = float(scene["start_sec"])
    end = float(scene["end_sec"])
    show_hook = "block" if start < 3.0 else "none"
    grade = str(scene.get("grade", "teal"))
    label = html.escape(str(scene.get("label", scene.get("beat", ""))))
    image = str(scene["image"])
    if image.startswith("sample:"):
        image_path = str(Path(scene["_sample_dir"]) / f"{image[7:]}.png") if "_sample_dir" in scene else image
    else:
        image_path = str(Path(image).resolve())
    image_uri = Path(image_path).as_uri() if Path(image_path).exists() else ""
    filled = (
        tpl.replace("__FONT_DIR__", fonts.as_uri())
        .replace("__IMAGE_URL__", image_uri)
        .replace("__HOOK_TITLE__", html.escape(hook_title))
        .replace("__SHOW_HOOK__", str(show_hook))
        .replace("__PROGRESS_PCT__", f"{100.0 * start / total_dur:.1f}")
        .replace("__SCENE_LABEL__", label)
        .replace("__TIME_LABEL__", f"{start:.1f}s / {total_dur:.1f}s")
        .replace("__GRADE__", grade)
        .replace("__BG_DISPLAY__", "none" if transparent else "block")
        .replace("__UI_DISPLAY__", "block" if transparent else "none")
        .replace("__BODY_BG__", "transparent" if transparent else "#000")
    )
    frame_png.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", suffix=".html", dir=str(frame_png.parent), delete=False, encoding="utf-8"
    ) as f:
        f.write(filled)
        tmp_html = Path(f.name)
    try:
        if not _screenshot_playwright(tmp_html, frame_png, transparent=transparent, page=page):
            _screenshot_chromium_cli(tmp_html, frame_png, transparent=transparent)
    finally:
        tmp_html.unlink(missing_ok=True)
    if not frame_png.exists() or frame_png.stat().st_size < 1000:
        raise RuntimeError(f"Frame render failed for scene {scene}: {frame_png}")
    return frame_png


# ------------------------------------------------------- sample placeholders
def make_sample_image(image_key: str, out_png: Path) -> Path:
    """Generate a clearly-marked SAMPLE placeholder still (gradient + label).

    Stands in for a real B4 FastSD image, which is generated on the VPS and
    is not present on this VM. Never used as a production visual.
    """
    c0, c1 = SAMPLE_PALETTES.get(image_key, ("#222222", "#555555"))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    label = f"SAMPLE {image_key} - placeholder, not B4 art"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i",
            f"gradients=s={WIDTH}x{HEIGHT}:c0={c0}:c1={c1}:x0=0:y0=0:x1={WIDTH}:y1={HEIGHT}",
            "-frames:v", "1",
            "-vf",
            f"drawtext=fontfile={TEMPLATE_DIR}/fonts/BeVietnamPro-Bold.ttf:"
            f"text='{label}':fontsize=44:fontcolor=white:borderw=2:bordercolor=black:"
            f"x=(w-text_w)/2:y=h-220",
            str(out_png),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return out_png


def resolve_scene_image(scene: dict[str, Any], work_dir: Path) -> Path:
    """Resolve a scene image path; sample: keys generate placeholders."""
    image = str(scene["image"])
    if image.startswith("sample:"):
        key = image[7:]
        out = work_dir / "sample_images" / f"{key}.png"
        if not out.exists():
            make_sample_image(key, out)
        return out
    p = Path(image)
    if not p.exists():
        raise FileNotFoundError(f"Scene image not found: {image}")
    return p


# ---------------------------------------------------------------- ffmpeg assembly
def _scene_clip_cache_key(
    still_png: Path,
    duration: float,
    zoom_in: bool,
    ui_png: Path | None,
    width: int,
    height: int,
    fps: int,
    preset: str,
    crf: str,
) -> str:
    h = hashlib.sha256()
    h.update(f"{duration:.4f}|{int(zoom_in)}|{width}x{height}@{fps}|{preset}|{crf}".encode())
    h.update(still_png.read_bytes())
    h.update(b"|ui:" + (ui_png.read_bytes() if ui_png is not None else b"none"))
    return h.hexdigest()


def _scene_clip(
    still_png: Path,
    duration: float,
    out_mp4: Path,
    zoom_in: bool,
    ui_png: Path | None = None,
    width: int = WIDTH,
    height: int = HEIGHT,
    fps: int = FPS,
    preset: str = "veryfast",
    crf: str = "22",
    use_cache: bool = True,
) -> bool:
    """One Ken Burns clip from a still (zoompan, alternating direction).

    Returns True if rendered, False if reused from per-scene cache.
    The zoom applies ONLY to the background still. When ``ui_png`` is given
    (transparent UI layer: progress bar, time label, hook, scene label) it
    is composited AFTER zoompan, so the UI stays pixel-static for the whole
    scene (#826: zooming the composited frame cropped the progress bar and
    time label whenever zoom exceeded ~1.07).
    """
    cache_key = _scene_clip_cache_key(
        still_png, duration, zoom_in, ui_png, width, height, fps, preset, str(crf),
    )
    key_path = out_mp4.with_suffix(".mp4.key")
    if (
        use_cache
        and out_mp4.exists()
        and out_mp4.stat().st_size > 0
        and key_path.exists()
        and key_path.read_text(encoding="utf-8").strip() == cache_key
    ):
        return False

    frames = max(1, int(round(duration * fps)))
    zoom_expr = f"1+0.15*on/{frames}" if zoom_in else f"1.15-0.15*on/{frames}"
    bg_vf = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
        f"crop={width * 2}:{height * 2},"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={width}x{height}:fps={fps}"
    )
    tmp_mp4 = out_mp4.with_name(f".{out_mp4.stem}.tmp.{os.getpid()}_{threading.get_ident()}.mp4")
    try:
        if ui_png is None:
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-loop", "1", "-i", str(still_png),
                "-t", f"{duration:.3f}",
                "-vf", bg_vf,
                "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                str(tmp_mp4),
            ]
        else:
            filter_complex = (
                f"[0:v]{bg_vf}[bg];"
                f"[1:v]scale={width}:{height},fps={fps},format=rgba[ui];"
                f"[bg][ui]overlay=0:0:format=yuv420[v]"
            )
            cmd = [
                "ffmpeg", "-y", "-v", "error",
                "-loop", "1", "-i", str(still_png),
                "-loop", "1", "-i", str(ui_png),
                "-filter_complex", filter_complex,
                "-map", "[v]",
                "-t", f"{duration:.3f}",
                "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                "-pix_fmt", "yuv420p",
                str(tmp_mp4),
            ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        os.replace(tmp_mp4, out_mp4)
        key_path.write_text(cache_key, encoding="utf-8")
        return True
    finally:
        if tmp_mp4.exists():
            tmp_mp4.unlink(missing_ok=True)


def _mix_audio(
    narration: Path,
    music: Path | None,
    out_wav: Path,
) -> Path:
    """Mix narration + optional CC0 bed (bed ducked to -18 dB under voice)."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    if music is None:
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(narration),
             "-ac", "2", "-ar", "44100", str(out_wav)],
            check=True, capture_output=True, text=True,
        )
        return out_wav
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-i", str(narration), "-stream_loop", "-1", "-i", str(music),
            "-filter_complex",
            "[1:a]volume=0.12,apad[bed];[0:a][bed]amix=inputs=2:duration=first:normalize=0[a]",
            "-map", "[a]", "-ac", "2", "-ar", "44100",
            str(out_wav),
        ],
        check=True, capture_output=True, text=True,
    )
    return out_wav


def render_template_video(
    scenes: list[dict[str, Any]],
    audio: Path,
    out_mp4: Path,
    script_spec: dict[str, Any] | None = None,
    stt_words: list[dict[str, Any]] | None = None,
    music: Path | None = None,
    hook_title: str = "",
    work_dir: Path | None = None,
    keep_frames: bool = False,
    draft: bool = False,
) -> dict[str, Any]:
    """Full template render: frames -> Ken Burns clips -> concat -> mix -> ASS -> loudnorm."""
    out_w, out_h, out_fps = (DRAFT_WIDTH, DRAFT_HEIGHT, DRAFT_FPS) if draft else (WIDTH, HEIGHT, FPS)
    clip_preset, clip_crf = ("ultrafast", "28") if draft else ("veryfast", "22")
    final_preset, final_crf = ("ultrafast", "28") if draft else ("veryfast", "23")
    scenes = validate_scenes(scenes)
    total_dur = float(scenes[-1]["end_sec"])
    audio_dur = probe_media_duration(audio) or total_dur
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    wd = work_dir or Path(tempfile.mkdtemp(prefix="movie_template_"))
    wd.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()

    # 1. HTML layers (bg + transparent UI) per scene, then Ken Burns clips
    #    with the UI composited after zoompan (see _scene_clip).
    frames_dir = wd / "frames"
    clips_dir = wd / "clips"
    frames_dir.mkdir(exist_ok=True)
    clips_dir.mkdir(exist_ok=True)
    clip_jobs: list[tuple[int, Path, float, Path, bool, Path]] = []
    # Reuse one Playwright Chromium instance across all scenes to avoid 2xN cold-starts.
    pw_ctx = None
    pw_browser = None
    pw_page = None
    try:
        from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]
        pw_ctx = sync_playwright().start()
        pw_browser = pw_ctx.chromium.launch()
        pw_page = pw_browser.new_page(viewport={"width": WIDTH, "height": HEIGHT})
    except Exception:
        pw_page = None
    try:
        for idx, scene in enumerate(scenes):
            still = resolve_scene_image(scene, wd)
            scene2 = dict(scene)
            scene2["image"] = str(still)
            png = frames_dir / f"scene_{idx + 1:02d}.png"
            render_scene_frame(scene2, total_dur, hook_title, png, page=pw_page)
            ui_png = frames_dir / f"scene_{idx + 1:02d}_ui.png"
            render_scene_frame(scene2, total_dur, hook_title, ui_png, layer="ui", page=pw_page)
            clip = clips_dir / f"scene_{idx + 1:02d}.mp4"
            dur = float(scene["end_sec"]) - float(scene["start_sec"])
            clip_jobs.append((idx, png, dur, clip, idx % 2 == 0, ui_png))
    finally:
        if pw_browser is not None:
            try:
                pw_browser.close()
            except Exception:
                pass
        if pw_ctx is not None:
            try:
                pw_ctx.stop()
            except Exception:
                pass

    workers = _render_workers(default=2)
    cached_count = 0
    if workers > 1 and len(clip_jobs) > 1:
        def _run_clip(job: tuple[int, Path, float, Path, bool, Path]) -> tuple[int, Path, bool]:
            j_idx, j_png, j_dur, j_clip, j_zoom, j_ui = job
            rendered = _scene_clip(
                j_png, j_dur, j_clip, zoom_in=j_zoom, ui_png=j_ui,
                width=out_w, height=out_h, fps=out_fps, preset=clip_preset, crf=clip_crf,
            )
            return j_idx, j_clip, rendered

        with ThreadPoolExecutor(max_workers=workers) as pool:
            done = sorted(pool.map(_run_clip, clip_jobs), key=lambda x: x[0])
        clip_paths = [c for _, c, _ in done]
        cached_count = sum(1 for _, _, r in done if not r)
    else:
        clip_paths = []
        for _, j_png, j_dur, j_clip, j_zoom, j_ui in clip_jobs:
            if not _scene_clip(
                j_png, j_dur, j_clip, zoom_in=j_zoom, ui_png=j_ui,
                width=out_w, height=out_h, fps=out_fps, preset=clip_preset, crf=clip_crf,
            ):
                cached_count += 1
            clip_paths.append(j_clip)

    # 2. Concat clips (same codec params, stream copy)
    concat_txt = wd / "concat.txt"
    concat_txt.write_text("".join(f"file '{p.as_posix()}'\n" for p in clip_paths), encoding="utf-8")
    silent_mp4 = wd / "silent.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
         "-i", str(concat_txt), "-c", "copy", "-movflags", "+faststart", str(silent_mp4)],
        check=True, capture_output=True, text=True,
    )

    # 3. Captions (PhoWhisper-aligned when possible, else scaled beats)
    captions: list[dict[str, Any]] = []
    caption_method = "none"
    if script_spec is not None:
        captions, caption_method = build_captions(script_spec, audio_dur, stt_words)
    ass_path: Path | None = None
    if captions:
        ass_path = wd / "captions.ass"
        write_ass_subtitles(captions, ass_path, play_res=(out_w, out_h), font_name=CAPTION_FONT)

    # 4. Audio mix + loudnorm (-14 LUFS, TP guard from render.py)
    mixed_wav = _mix_audio(audio, music, wd / "mixed.wav")
    vol = _probe_audio_volume(mixed_wav)
    has_audio = (vol.get("max_volume_db") or -99) > -80.0
    # Measure once; the TP-guard loop only lowers the ceiling per round.
    from movie_life.render import _loudnorm_filter, _probe_loudnorm_stats

    ln_stats = _probe_loudnorm_stats(mixed_wav) if has_audio else None

    def build_cmd(tp_ceiling: float) -> list[str]:
        vf_parts = [
            f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase",
            f"crop={out_w}:{out_h}",
            f"fps={out_fps}",
        ]
        if ass_path is not None:
            esc = str(ass_path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
            vf_parts.append(f"ass='{esc}'")
        cmd = [
            "ffmpeg", "-y",
            "-i", str(silent_mp4), "-i", str(mixed_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", ",".join(vf_parts),
            "-c:v", "libx264", "-preset", final_preset, "-crf", final_crf,
            "-pix_fmt", "yuv420p",
        ]
        if has_audio:
            cmd += ["-af", _loudnorm_filter(ln_stats, tp_ceiling)]
        cmd += ["-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(out_mp4)]
        return cmd

    loud = _run_with_tp_guard(build_cmd, out_mp4, loudnorm_applied=has_audio)
    elapsed = round(time.monotonic() - t0, 2)

    result: dict[str, Any] = {
        "stage": "template_render",
        "out_mp4": str(out_mp4),
        "bytes": out_mp4.stat().st_size,
        "duration_sec": probe_media_duration(out_mp4),
        "resolution": f"{out_w}x{out_h}",
        "fps": out_fps,
        "draft": draft,
        "clips_cached": cached_count,
        "scene_count": len(scenes),
        "total_scene_sec": total_dur,
        "audio_dur_sec": audio_dur,
        "caption_method": caption_method,
        "caption_cues": len(captions),
        "ass_file": str(ass_path) if ass_path else None,
        "music_bed": str(music) if music else None,
        "voice": "KorvaTTS (locked; no edge-tts fallback)",
        "elapsed_sec": elapsed,
        **loud,
    }
    if not keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    return result


# ---------------------------------------------------------------- CLI
def main() -> None:
    parser = argparse.ArgumentParser(description="movie_life HTML/Playwright + ffmpeg Shorts template (#808)")
    parser.add_argument("--scenes", type=Path, required=True, help="Scene list JSON")
    parser.add_argument("--audio", type=Path, required=True, help="Narration audio (KorvaTTS wav)")
    parser.add_argument("--out", type=Path, required=True, help="Output MP4 (1080x1920)")
    parser.add_argument("--script", type=Path, default=None, help="Script spec JSON (beats + narration_display + CTA)")
    parser.add_argument("--stt-words", type=Path, default=None, help="PhoWhisper-medium word timestamps JSON")
    parser.add_argument("--music", type=Path, default=None, help="Optional CC0 music bed audio")
    parser.add_argument("--hook-title", default="", help="Hook title shown in the first 3s")
    parser.add_argument("--work-dir", type=Path, default=None)
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--draft", action="store_true", help="Fast 540x960@15fps draft render for CĐ4 QC before 1080p final")
    parser.add_argument("--review", action="store_true", help="Run post-render self-review gate")
    args = parser.parse_args()

    scenes_data = json.loads(args.scenes.read_text(encoding="utf-8"))
    scenes_hook = scenes_data.get("hook_title", "") if isinstance(scenes_data, dict) else ""
    scenes = scenes_data["scenes"] if isinstance(scenes_data, dict) else scenes_data
    script_spec = json.loads(args.script.read_text(encoding="utf-8")) if args.script else None
    stt_words = json.loads(args.stt_words.read_text(encoding="utf-8")) if args.stt_words else None
    if isinstance(stt_words, dict):
        stt_words = stt_words.get("words") or stt_words.get("segments") or []
    hook = args.hook_title or scenes_hook or (script_spec or {}).get("hook", "")

    res = render_template_video(
        scenes, args.audio, args.out,
        script_spec=script_spec, stt_words=stt_words,
        music=args.music, hook_title=hook,
        work_dir=args.work_dir, keep_frames=args.keep_frames,
        draft=args.draft,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    if args.review:
        expected_res = f"{DRAFT_WIDTH}x{DRAFT_HEIGHT}" if args.draft else f"{WIDTH}x{HEIGHT}"
        review = self_review_render(
            args.out, expected_resolution=expected_res,
            ass_path=Path(res["ass_file"]) if res.get("ass_file") else None,
            review_frames_dir=(args.work_dir / "review_frames") if args.work_dir else None,
            fail_on_error=False,
        )
        print(json.dumps(review, ensure_ascii=False, indent=2))
        if review["status"] != "pass":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
