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
import gc
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from movie_life.branding import (  # noqa: E402
    DEFAULT_CROSSFADE_SEC,
    DEFAULT_FADE_IN_SEC,
    DEFAULT_FADE_OUT_SEC,
    DEFAULT_INTRO_SEC,
    DEFAULT_OUTRO_SEC,
    INTRO_ZOOM_RANGE,
    OUTRO_ZOOM_RANGE,
    build_intro_card,
    build_outro_card,
    detect_channel,
    fade_from_black,
    gentle_zoom_ease,
    pad_audio_for_intro_outro,
    shift_ass_timestamps,
    smoothstep,
    subpixel_crop_box,
)
from movie_life.render import (  # noqa: E402
    _align_norm_tokens,
    align_captions_with_stt,
    align_captions_with_tts_chunks,
    build_youtube_chapters,
    format_youtube_chapters,
    compute_token_wer,
    pre_normalize_audio,
    probe_media_duration,
    render_b2_episode,
    render_b3_shorts,
    prepare_stt_timeline_wav,
    self_review_render,
    validate_ass_audio_sync,
    validate_ass_layout,
    write_ass_subtitles,
)

PHOWHISPER_MEDIUM_MODEL_ID = "qbsmlabs/PhoWhisper-medium"
DEFAULT_STT_MAX_WER = 0.35
DEFAULT_MAX_SYNC_DRIFT_SEC = 1.0

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp")
_ASS_TAG_RE = re.compile(r"\{[^}]*\}")


def format_srt_time(seconds: float) -> str:
    """Format seconds as SRT timestamp HH:MM:SS,mmm."""
    total_ms = max(0, int(round(float(seconds) * 1000)))
    ms = total_ms % 1000
    total_s = total_ms // 1000
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _parse_ass_ts(ts: str) -> float:
    parts = ts.strip().split(":")
    if len(parts) != 3:
        raise ValueError(f"Invalid ASS timestamp: {ts!r}")
    h = int(parts[0])
    m = int(parts[1])
    s = float(parts[2])
    return h * 3600.0 + m * 60.0 + s


def parse_ass_cues(
    ass_path: Path,
    include_styles: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Parse Dialogue cues from an ASS file, stripping override tags."""
    cues: list[dict[str, Any]] = []
    for raw_line in ass_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line.startswith("Dialogue:"):
            continue
        body = line[len("Dialogue:") :].strip()
        parts = body.split(",", 9)
        if len(parts) < 10:
            continue
        style = parts[3].strip()
        if include_styles is not None and style not in include_styles:
            continue
        try:
            start_sec = _parse_ass_ts(parts[1])
            end_sec = _parse_ass_ts(parts[2])
        except ValueError:
            continue
        if end_sec <= start_sec:
            continue
        text = _ASS_TAG_RE.sub("", parts[9])
        text = text.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ").strip()
        if not text:
            continue
        cues.append(
            {
                "start_sec": round(start_sec, 3),
                "end_sec": round(end_sec, 3),
                "style": style,
                "text": text,
            }
        )
    return cues


def convert_ass_to_srt(ass_path: Path, out_srt: Path) -> Path:
    """Convert an ASS file to UTF-8 SRT (keeping ASS as word-by-word source).

    Consecutive cues with identical stripped text (e.g. word-by-word highlight
    frames from the same caption line) are merged so YouTube CC renders cleanly.
    """
    raw_cues = parse_ass_cues(ass_path)
    merged: list[dict[str, Any]] = []
    for cue in raw_cues:
        if (
            merged
            and merged[-1]["text"] == cue["text"]
            and cue["start_sec"] <= merged[-1]["end_sec"] + 0.05
        ):
            merged[-1]["end_sec"] = max(merged[-1]["end_sec"], cue["end_sec"])
        else:
            merged.append(dict(cue))

    out_srt.parent.mkdir(parents=True, exist_ok=True)
    blocks: list[str] = []
    for idx, cue in enumerate(merged, start=1):
        blocks.append(
            f"{idx}\n"
            f"{format_srt_time(cue['start_sec'])} --> {format_srt_time(cue['end_sec'])}\n"
            f"{cue['text']}\n"
        )
    out_srt.write_text("\n".join(blocks), encoding="utf-8")
    return out_srt


def resolve_shorts_highlights(
    script: dict[str, Any],
    timings: list[dict[str, Any]],
    max_shorts: int = 6,
    channel_key: str | None = None,
) -> list[dict[str, Any]]:
    """Map script.json `shorts_candidates` (or fallback windows) to highlight dicts."""
    if not timings or max_shorts <= 0:
        return []

    ch = channel_key or detect_channel(script)
    lang = str(script.get("language") or "vi").lower()
    if ch == "the_origin_plate":
        # Platform-neutral English CTA (#2792/#2797): avoids YouTube-only wording on TikTok/FB Reels.
        default_cta = "Full story on The Origin Plate"
    elif lang.startswith("en"):
        default_cta = "Watch the full episode — link in pinned comment"
    else:
        default_cta = "Xem trọn tập dài tại link ghim dưới bình luận"
    default_hook = str(script.get("title") or "").strip()[:60]

    candidates = script.get("shorts_candidates")
    if isinstance(candidates, list) and candidates:
        by_beat = {int(t["beat"]): t for t in timings if t.get("beat") is not None}
        highlights: list[dict[str, Any]] = []
        for cand in candidates[:max_shorts]:
            if not isinstance(cand, dict):
                continue
            sb = cand.get("start_beat")
            eb = cand.get("end_beat")
            if not isinstance(sb, int) or not isinstance(eb, int) or sb < 1 or eb < sb:
                continue
            start_entry = by_beat.get(sb) or (timings[sb - 1] if sb <= len(timings) else None)
            end_entry = by_beat.get(eb) or (timings[eb - 1] if eb <= len(timings) else None)
            if not start_entry or not end_entry:
                continue
            start_sec = float(start_entry["start_sec"])
            end_sec = float(end_entry["end_sec"])
            if end_sec <= start_sec:
                continue
            highlights.append(
                {
                    "start_beat": sb,
                    "end_beat": eb,
                    "start_sec": round(start_sec, 3),
                    "end_sec": round(end_sec, 3),
                    "hook_title": str(cand.get("hook_title") or default_hook).strip(),
                    "cta_text": str(cand.get("cta_text") or default_cta).strip(),
                }
            )
        if highlights:
            return highlights

    # Fallback: pick up to max_shorts evenly spaced windows of ~50-55s from beat timings
    total_dur = float(timings[-1]["end_sec"])
    n_fallback = min(max_shorts, max(1, int(total_dur // 60.0)))
    if n_fallback <= 1:
        anchors = [0.0]
    elif n_fallback == 2 and total_dur >= 120.0:
        anchors = [0.0, total_dur * 0.35]
    else:
        span = max(0.0, total_dur - 60.0)
        anchors = [span * i / (n_fallback - 1) for i in range(n_fallback)]

    fallback: list[dict[str, Any]] = []
    for anchor in anchors[:max_shorts]:
        start_idx = 0
        for i, t in enumerate(timings):
            if float(t["start_sec"]) >= anchor:
                start_idx = i
                break
        s_sec = float(timings[start_idx]["start_sec"])
        end_idx = start_idx
        for j in range(start_idx, len(timings)):
            if float(timings[j]["end_sec"]) - s_sec <= 58.0:
                end_idx = j
            else:
                break
        e_sec = float(timings[end_idx]["end_sec"])
        if e_sec <= s_sec:
            continue
        fallback.append(
            {
                "start_beat": int(timings[start_idx].get("beat", start_idx + 1)),
                "end_beat": int(timings[end_idx].get("beat", end_idx + 1)),
                "start_sec": round(s_sec, 3),
                "end_sec": round(e_sec, 3),
                "hook_title": default_hook,
                "cta_text": default_cta,
            }
        )
    return fallback


_POST_PACK_HASHTAGS: dict[str, tuple[str, str]] = {
    "the_origin_plate": (
        "#OriginPlate #TheOriginPlate #FoodHistory #OriginStory #CulinaryHistory #HistoryFacts",
        "#Shorts #OriginPlate #TheOriginPlate #FoodHistory #OriginStory #CulinaryHistory",
    ),
    "the_nameless_dead": (
        "#TheNamelessDead #TrueHistory #UnsolvedHistory #ColdCase #HistoricalMystery",
        "#Shorts #TheNamelessDead #TrueHistory #UnsolvedHistory #ColdCase",
    ),
    "dau_vet_xua": (
        "#DauVetXua #AnXua #LichSuVietNam #HoSoLanh #LichSu",
        "#Shorts #DauVetXua #AnXua #LichSuVietNam #HoSoLanh",
    ),
}

_POST_PACK_HANDLES: dict[str, str] = {
    "the_origin_plate": "TikTok: @originplate (https://www.tiktok.com/@originplate — do NOT use @theoriginplate) | FB Page: The Origin Plate",
}


def write_shorts_post_pack(
    shorts_report: list[dict[str, Any]],
    script: dict[str, Any],
    out_path: Path,
    channel_key: str,
) -> Path:
    """Write a copy-paste post_pack.txt alongside rendered Shorts for TikTok, FB Reels & YT Shorts."""
    ep_title = str(script.get("title") or script.get("episode") or out_path.parent.parent.name).strip()
    tt_tags, yt_tags = _POST_PACK_HASHTAGS.get(
        channel_key,
        ("#History #Storytelling", "#Shorts #History #Storytelling"),
    )
    us_slots = (
        "11:00-13:00 EST (23:00-01:00 gio VN)",
        "17:00-19:00 EST (05:00-07:00 gio VN hom sau)",
    )
    lines = [
        f"POST PACK — {ep_title}",
        f"Channel: {channel_key} | Total Shorts: {len(shorts_report)}",
    ]
    handle_note = _POST_PACK_HANDLES.get(channel_key)
    if handle_note:
        lines.append(f"Official Handles: {handle_note}")
    lines.extend(
        [
            "",
            "=== SEMI-AUTO SCHEDULING (TikTok / FB Reels FIRST) ===",
            "- TikTok Web Studio: https://www.tiktok.com/tiktokstudio/upload (Schedule up to 10 days ahead)",
            "- Meta Business Suite: https://business.facebook.com/ (Create Reel -> Schedule up to 29 days ahead)",
            "- Cadence: 1 Short/day in US prime-time (11:00-13:00 EST or 17:00-19:00 EST).",
            "- IMPORTANT: Use the [TikTok / FB Reels] block WITHOUT #Shorts so algorithms do not suppress reach.",
            "",
        ]
    )
    for item in shorts_report:
        idx = int(item.get("index", 0))
        fname = Path(str(item.get("out_mp4", f"short_{idx:02d}.mp4"))).name
        dur = item.get("duration_sec")
        dur_str = f"{float(dur):.1f}s" if isinstance(dur, (int, float)) else "n/a"
        hook = str(item.get("hook_title") or ep_title).replace("\n", " ").strip()
        cta = str(item.get("cta_text") or "").replace("\n", " ").strip()
        day_offset = max(0, idx - 1)
        slot = us_slots[day_offset % len(us_slots)]

        lines.extend(
            [
                f"------------------------------------------------------------",
                f"SHORT #{idx:02d}: {fname} ({dur_str}) | Suggested Schedule: Day T+{day_offset} — {slot}",
                "",
                "[TikTok / Facebook Reels]",
                f"Caption: {hook} — {cta}" if cta else f"Caption: {hook}",
                f"Hashtags: {tt_tags}",
                "",
                "[YouTube Shorts]",
                f"Title: {hook[:90]} #Shorts",
                f"Description: {hook} ({ep_title}). {cta} {yt_tags}".strip(),
                "",
            ]
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def mux_clean_master(bed_mp4: Path, audio_m4a: Path, out_mp4: Path) -> Path:
    """Stream-copy visual_bed.mp4 + audio_norm.m4a into a clean 16:9 master (no burn-in subs)."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(bed_mp4),
        "-i",
        str(audio_m4a),
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True)
    return out_mp4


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
    beat_windows: list[tuple[float, float]] | None = None,
) -> list[dict[str, Any]]:
    """Compute contiguous beat timings across actual narration audio duration.

    Uses real aligned ``beat_windows`` (from PhoWhisper-medium STT or ``tts_report.json``
    chunk anchors) when available; otherwise weights beats strictly by normalized
    spoken token count (nominal ``end_sec - start_sec`` grid in script.json is ignored).
    """
    if not beats:
        raise ValueError("Script JSON has 0 beats")
    if audio_duration_sec <= 0:
        raise ValueError(f"Invalid audio duration: {audio_duration_sec}")

    timings: list[dict[str, Any]] = []
    if beat_windows is not None and len(beat_windows) == len(beats):
        cursor = 0.0
        n = len(beats)
        for idx, beat in enumerate(beats, start=1):
            if idx == n:
                dur = round(max(0.5, audio_duration_sec - cursor), 3)
            else:
                mid = (float(beat_windows[idx - 1][1]) + float(beat_windows[idx][0])) / 2.0
                max_allowed = max(cursor + 0.5, audio_duration_sec - 0.5 * (n - idx))
                target_end = min(max_allowed, max(cursor + 0.5, mid))
                dur = round(max(0.5, target_end - cursor), 3)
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
    else:
        raw_weights: list[float] = []
        for b in beats:
            text = str(b.get("narration_tts") or b.get("narration_display") or b.get("narration") or "")
            toks = _align_norm_tokens(text)
            raw_weights.append(float(max(1, len(toks) or len(text.split()))))

        total_weight = sum(raw_weights)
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


def _has_faster_whisper() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def _script_ref_tokens(script: dict[str, Any]) -> list[str]:
    is_vi = not str(script.get("language") or "vi").lower().startswith("en")
    parts = [
        str(b.get("narration_tts") or b.get("narration_display") or b.get("narration") or "").strip()
        for b in (script.get("beats") or [])
    ]
    cta = str(script.get("cta") or "").strip()
    if cta and (not parts or cta not in parts[-1]):
        parts.append(cta)
    return _align_norm_tokens(" ".join(p for p in parts if p), normalize_vi=is_vi)


def run_phowhisper_medium_stt(
    audio_path: Path,
    script: dict[str, Any],
    out_json: Path | None = None,
    model_id: str = PHOWHISPER_MEDIUM_MODEL_ID,
) -> dict[str, Any]:
    """Run PhoWhisper-medium int8 word-timestamp STT on CPU (M-03: small tier forbidden)."""
    if "small" in model_id.lower():
        raise ValueError(f"M-03 forbids PhoWhisper-small for forced-alignment; got {model_id!r}")
    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

    t0 = time.monotonic()
    stt_wav, timeline_reconciled = prepare_stt_timeline_wav(audio_path)
    model = WhisperModel(model_id, device="cpu", compute_type="int8", cpu_threads=2)
    try:
        segments, info = model.transcribe(
            str(stt_wav),
            language="vi",
            beam_size=1,
            word_timestamps=True,
            condition_on_previous_text=False,
        )
        words: list[dict[str, Any]] = []
        seg_texts: list[str] = []
        for seg in segments:
            s_txt = seg.text.strip()
            if s_txt:
                seg_texts.append(s_txt)
            for w in getattr(seg, "words", None) or []:
                w_txt = str(w.word).strip()
                if w_txt:
                    words.append(
                        {
                            "word": w_txt,
                            "start": round(float(w.start), 3),
                            "end": round(float(w.end), 3),
                        }
                    )
        audio_dur = round(float(getattr(info, "duration", 0.0)), 3)
    finally:
        if timeline_reconciled and stt_wav != audio_path:
            stt_wav.unlink(missing_ok=True)
        del model
        gc.collect()

    elapsed = round(time.monotonic() - t0, 2)
    ref_toks = _script_ref_tokens(script)
    hyp_toks: list[str] = []
    for w in words:
        hyp_toks.extend(_align_norm_tokens(w["word"], normalize_vi=True))
    wer = compute_token_wer(ref_toks, hyp_toks) if ref_toks else 0.0
    report: dict[str, Any] = {
        "stage": "cd3_phowhisper_stt",
        "tier": "medium",
        "model_id": model_id,
        "compute_type": "int8",
        "timeline_reconciled": timeline_reconciled,
        "status": "ok",
        "audio_duration_sec": audio_dur,
        "elapsed_sec": elapsed,
        "rtf": round(elapsed / audio_dur, 3) if audio_dur > 0 else None,
        "wer": wer,
        "word_count": len(words),
        "transcript": " ".join(seg_texts),
        "words": words,
    }
    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def _discover_tts_report(
    audio_path: Path,
    work_dir: Path,
    explicit_path: Path | None = None,
) -> dict[str, Any] | None:
    candidates = [explicit_path] if explicit_path is not None else [
        audio_path.parent / "tts_report.json",
        work_dir / "tts_report.json",
        work_dir.parent / "tts_report.json",
    ]
    for cand in candidates:
        if cand is not None and cand.is_file():
            data = json.loads(cand.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("chunks"):
                return data
            if explicit_path is not None:
                raise ValueError(f"Invalid tts_report.json (missing non-empty 'chunks'): {cand}")
    return None


def build_cd3_subtitles(
    script: dict[str, Any],
    audio_path: Path,
    out_ass: Path,
    work_dir: Path,
    width: int = 1920,
    height: int = 1080,
    intro_sec: float = 0.0,
    target_minutes: float | None = None,
    tts_report: dict[str, Any] | None = None,
    stt_json: Path | None = None,
    stt_mode: str = "auto",
    stt_max_wer: float = DEFAULT_STT_MAX_WER,
    max_sync_drift_sec: float = DEFAULT_MAX_SYNC_DRIFT_SEC,
) -> dict[str, Any]:
    """Tier-1 PhoWhisper-medium STT -> Tier-2 tts_chunk_anchored (WER > 0.35) -> Tier-3 word-proportional."""
    beats = script.get("beats") or []
    audio_dur = probe_media_duration(audio_path)
    if audio_dur is None or audio_dur <= 0:
        raise RuntimeError(f"Cannot probe valid audio duration from {audio_path}")

    is_vertical = height > width
    caption_max_chars = 26 if is_vertical else 42
    lang = str(script.get("language") or "vi").lower()
    is_vi = not lang.startswith("en")

    stt_data: dict[str, Any] | None = None
    stt_words: list[dict[str, Any]] | None = None
    stt_wer: float | None = None
    stt_cache = stt_json or (work_dir / "phowhisper_stt.json")

    if stt_mode != "off":
        if stt_json is not None and stt_json.is_file():
            stt_data = json.loads(stt_json.read_text(encoding="utf-8"))
        elif stt_cache.is_file():
            cached = json.loads(stt_cache.read_text(encoding="utf-8"))
            c_dur = cached.get("audio_duration_sec")
            if cached.get("words") and (c_dur is None or abs(float(c_dur) - float(audio_dur)) <= 1.0):
                stt_data = cached
        elif is_vi and (stt_mode == "phowhisper" or _has_faster_whisper()):
            print(f"[sub] Running PhoWhisper-medium int8 STT on {audio_path.name}...", flush=True)
            stt_data = run_phowhisper_medium_stt(audio_path, script, out_json=stt_cache)
        elif stt_mode == "phowhisper" and not is_vi:
            raise ValueError(f"--stt-mode=phowhisper is only supported for Vietnamese scripts (got language={lang!r})")

    if stt_data is not None:
        raw_words = stt_data.get("words") if isinstance(stt_data, dict) else stt_data
        if isinstance(raw_words, list) and raw_words:
            stt_words = raw_words
            if isinstance(stt_data, dict) and stt_data.get("wer") is not None:
                stt_wer = float(stt_data["wer"])
            else:
                hyp_toks: list[str] = []
                for w in stt_words:
                    hyp_toks.extend(_align_norm_tokens(str(w.get("word") or w.get("text") or ""), normalize_vi=is_vi))
                stt_wer = compute_token_wer(_script_ref_tokens(script), hyp_toks)

    cues: list[dict[str, Any]] | None = None
    beat_windows: list[tuple[float, float]] | None = None
    timing_method = "word_count_proportional"
    fallback_reason: str | None = None

    if stt_words and (stt_wer is None or stt_wer <= stt_max_wer):
        cand_cues, cand_windows = align_captions_with_stt(
            script,
            stt_words,
            max_chars_per_line=caption_max_chars,
            max_lines=2,
            audio_dur=audio_dur,
        )
        # If ground-truth tts_report chunks exist, verify STT did not locally hallucinate > max_sync_drift_sec
        if tts_report is not None:
            tmp_ass = work_dir / f".{out_ass.stem}_stt_probe.ass"
            write_ass_subtitles(cand_cues, tmp_ass, play_res=(width, height), auto_split=False)
            probe_sync = validate_ass_audio_sync(
                tmp_ass,
                tts_report=tts_report,
                script_spec=script,
                intro_offset_sec=0.0,
                max_drift_sec=max_sync_drift_sec,
                audio_dur=audio_dur,
            )
            try:
                tmp_ass.unlink()
            except OSError:
                pass
            if probe_sync.get("status") == "pass":
                cues, beat_windows = cand_cues, cand_windows
                timing_method = "phowhisper_medium_word_aligned"
            else:
                fallback_reason = (
                    f"stt_local_chunk_drift_{probe_sync.get('max_abs_delta_sec')}s_gt_{max_sync_drift_sec}s"
                )
                print(f"[sub] PhoWhisper local drift ({fallback_reason}) -> fallback tts_chunk_anchored", flush=True)
        else:
            cues, beat_windows = cand_cues, cand_windows
            timing_method = "phowhisper_medium_word_aligned"
    elif stt_wer is not None and stt_wer > stt_max_wer:
        fallback_reason = f"wer_{stt_wer:.4f}_gt_{stt_max_wer}"
        print(f"[sub] PhoWhisper WER={stt_wer:.4f} > {stt_max_wer} -> fallback tts_chunk_anchored", flush=True)

    if cues is None and tts_report is not None:
        cues, beat_windows = align_captions_with_tts_chunks(
            script,
            tts_report,
            max_chars_per_line=caption_max_chars,
            max_lines=2,
            audio_dur=audio_dur,
        )
        timing_method = "tts_chunk_anchored"

    timings = compute_beat_timings(
        beats,
        audio_dur,
        target_minutes=target_minutes,
        beat_windows=beat_windows,
    )

    if cues is not None:
        shifted_segs = [
            {
                "start_sec": round(float(c["start_sec"]) + intro_sec, 3),
                "end_sec": round(float(c["end_sec"]) + intro_sec, 3),
                "text": c["text"],
                "style": c.get("style", "Default"),
            }
            for c in cues
            if str(c.get("text", "")).strip()
        ]
        write_ass_subtitles(shifted_segs, out_ass, play_res=(width, height), auto_split=False)
    else:
        segs = [
            {
                "start_sec": round(float(t["start_sec"]) + intro_sec, 3),
                "end_sec": round(float(t["end_sec"]) + intro_sec, 3),
                "text": t["text"],
                "style": "Default",
            }
            for t in timings
            if t["text"]
        ]
        write_ass_subtitles(segs, out_ass, play_res=(width, height), auto_split=True)

    ass_violations = validate_ass_layout(out_ass, expected_resolution=f"{width}x{height}")
    if ass_violations:
        raise RuntimeError(f"ASS layout check FAILED for {out_ass.name}: {ass_violations[:5]}")

    sync_check = validate_ass_audio_sync(
        out_ass,
        tts_report=tts_report,
        stt_words=stt_words if timing_method == "phowhisper_medium_word_aligned" else None,
        script_spec=script,
        intro_offset_sec=intro_sec,
        max_drift_sec=max_sync_drift_sec,
        audio_dur=audio_dur,
    )
    if sync_check.get("status") == "fail":
        raise RuntimeError(
            f"CĐ3 ASS audio sync gate FAILED for {out_ass.name} "
            f"(max |Δ|={sync_check.get('max_abs_delta_sec')}s > {max_sync_drift_sec}s): "
            f"{(sync_check.get('violations') or [])[:5]}"
        )

    sub_report = {
        "ass_path": str(out_ass),
        "audio_duration_sec": audio_dur,
        "intro_offset_sec": round(intro_sec, 3),
        "timing_method": timing_method,
        "stt_wer": stt_wer,
        "fallback_reason": fallback_reason,
        "sync_check": sync_check,
    }
    (work_dir / "cd3_sub_report.json").write_text(
        json.dumps(sub_report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {
        "ass_file": out_ass,
        "timings": timings,
        "timing_method": timing_method,
        "stt_wer": stt_wer,
        "stt_words": stt_words,
        "sync_check": sync_check,
        "audio_dur": audio_dur,
        "audio_duration_sec": audio_dur,
    }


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
    static_beat_indices: set[int] | None = None,
    beat_motion_profiles: dict[int, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Sub-pixel smooth Ken Burns visual bed via Pillow BICUBIC + ease-in-out piped to ffmpeg rawvideo."""
    t0 = time.monotonic()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    target_ar = width / float(height)
    profiles = dict(beat_motion_profiles or {})
    static_indices: set[int] = set(static_beat_indices or ())
    if static_last_beat and beat_images and (len(beat_images) - 1) not in profiles:
        static_indices.add(len(beat_images) - 1)

    def _default_zoom_start(beat_idx: int) -> float:
        prof = profiles.get(beat_idx)
        if prof is not None and "zoom_start" in prof:
            return float(prof["zoom_start"])
        if beat_idx in static_indices:
            return 1.0
        return 1.0 if beat_idx % 2 == 0 else 1.12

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
    black_frame = Image.new("RGB", (width, height), (0, 0, 0))
    black_bytes = black_frame.tobytes()
    prev_last_frame: Image.Image | None = None
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for idx, (img_path, dur) in enumerate(zip(beat_images, beat_durations)):
            dur_s = max(0.5, float(dur))
            frames = max(1, int(round(dur_s * fps)))
            prof = profiles.get(idx)
            next_prof = profiles.get(idx + 1)
            need_last_frame = bool(next_prof and float(next_prof.get("crossfade_in_sec", 0.0)) > 0.0)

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

                if prof is not None:
                    z_start = float(prof.get("zoom_start", 1.0))
                    z_end = float(prof.get("zoom_end", 1.0))
                    fade_in_frames = max(0, int(round(max(0.0, float(prof.get("fade_in_sec", 0.0))) * fps)))
                    fade_out_frames = max(0, int(round(max(0.0, float(prof.get("fade_out_sec", 0.0))) * fps)))
                    xfade_in_frames = max(0, int(round(max(0.0, float(prof.get("crossfade_in_sec", 0.0))) * fps)))
                    xfade_out_frames = max(0, int(round(max(0.0, float(prof.get("crossfade_out_sec", 0.0))) * fps)))
                    fade_out_end_sec = prof.get("fade_out_end_sec")
                    visible_frames = (
                        min(frames, max(1, int(round(float(fade_out_end_sec) * fps))))
                        if fade_out_end_sec is not None
                        else frames
                    )
                    xfade_in_frames = min(xfade_in_frames, visible_frames)
                    xfade_out_frames = min(xfade_out_frames, visible_frames)

                    next_first_frame: Image.Image | None = None
                    if xfade_out_frames > 0 and idx + 1 < len(beat_images):
                        with Image.open(beat_images[idx + 1]) as next_raw:
                            next_im = next_raw.convert("RGB")
                        try:
                            nbox = subpixel_crop_box(
                                next_im.width, next_im.height, width, height, _default_zoom_start(idx + 1)
                            )
                            next_first_frame = next_im.resize((width, height), Image.Resampling.BICUBIC, box=nbox)
                        finally:
                            next_im.close()

                    denom = float(max(1, visible_frames - 1))
                    src_prev = prev_last_frame if (xfade_in_frames > 0 and prev_last_frame is not None) else None

                    def _render_profile_frame(f_idx: int) -> bytes:
                        if f_idx >= visible_frames:
                            return black_bytes
                        ease = gentle_zoom_ease(f_idx / denom)
                        z = z_start + (z_end - z_start) * ease
                        cw = base_w / z
                        ch = base_h / z
                        box = (cx - cw / 2.0, cy - ch / 2.0, cx + cw / 2.0, cy + ch / 2.0)
                        frame_img = im.resize((width, height), Image.Resampling.BICUBIC, box=box)

                        if src_prev is not None and f_idx < xfade_in_frames:
                            mix = smoothstep((f_idx + 1) / float(xfade_in_frames + 1))
                            frame_img = Image.blend(src_prev, frame_img, mix)
                        if next_first_frame is not None and f_idx >= visible_frames - xfade_out_frames:
                            pos = f_idx - (visible_frames - xfade_out_frames)
                            mix = smoothstep((pos + 1) / float(xfade_out_frames + 1))
                            frame_img = Image.blend(frame_img, next_first_frame, mix)

                        alpha = 1.0
                        if fade_in_frames > 0 and f_idx < fade_in_frames:
                            alpha = min(alpha, smoothstep(f_idx / float(fade_in_frames)))
                        if fade_out_frames > 0 and f_idx >= visible_frames - fade_out_frames:
                            rem = (visible_frames - 1 - f_idx) / float(fade_out_frames)
                            alpha = min(alpha, smoothstep(rem))
                        if alpha < 0.9999:
                            frame_img = fade_from_black(frame_img, alpha, black_ref=black_frame)
                        return frame_img.tobytes()

                    workers = min(3, max(1, os.cpu_count() or 2))
                    if workers > 1 and frames >= 8:
                        batch_size = 16
                        with ThreadPoolExecutor(max_workers=workers) as pool:
                            for start_i in range(0, frames, batch_size):
                                chunk = range(start_i, min(frames, start_i + batch_size))
                                for frame_bytes in pool.map(_render_profile_frame, chunk):
                                    proc.stdin.write(frame_bytes)
                    else:
                        for f_idx in range(frames):
                            proc.stdin.write(_render_profile_frame(f_idx))

                    if need_last_frame:
                        last_box = subpixel_crop_box(src_w, src_h, width, height, z_end)
                        prev_last_frame = im.resize((width, height), Image.Resampling.BICUBIC, box=last_box)
                    else:
                        prev_last_frame = None
                elif idx in static_indices:
                    box = (cx - base_w / 2.0, cy - base_h / 2.0, cx + base_w / 2.0, cy + base_h / 2.0)
                    static_img = im.resize((width, height), Image.Resampling.BICUBIC, box=box)
                    frame_bytes = static_img.tobytes()
                    for _ in range(frames):
                        proc.stdin.write(frame_bytes)
                    prev_last_frame = static_img if need_last_frame else None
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

                    prev_last_frame = (
                        im.resize((width, height), Image.Resampling.BICUBIC, box=boxes[-1])
                        if need_last_frame
                        else None
                    )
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
    export_srt: bool = True,
    render_shorts: bool | None = None,
    shorts_out_dir: Path | None = None,
    max_shorts: int = 6,
    shorts_safe_zone: str = "auto",
    channel: str = "auto",
    enable_intro_outro: bool = True,
    intro_sec: float = DEFAULT_INTRO_SEC,
    outro_sec: float = DEFAULT_OUTRO_SEC,
    next_episode_title: str | None = None,
    branding_dir: Path | None = None,
    tts_report_json: Path | None = None,
    stt_json: Path | None = None,
    stt_mode: str = "auto",
    stt_max_wer: float = DEFAULT_STT_MAX_WER,
    max_sync_drift_sec: float = DEFAULT_MAX_SYNC_DRIFT_SEC,
) -> dict[str, Any]:
    script = json.loads(script_json.read_text(encoding="utf-8"))
    beats = script.get("beats") or []
    if not beats:
        raise ValueError(f"No 'beats' found in {script_json}")

    wdir = work_dir or (out_mp4.parent / f".{out_mp4.stem}_work")
    wdir.mkdir(parents=True, exist_ok=True)

    channel_key = detect_channel(script, explicit_channel=channel)
    effective_intro = max(0.0, float(intro_sec)) if enable_intro_outro else 0.0
    effective_outro = max(0.0, float(outro_sec)) if enable_intro_outro else 0.0

    tts_report_data = _discover_tts_report(audio_path, wdir, explicit_path=tts_report_json)
    stt_words_for_gate: list[dict[str, Any]] | None = None
    timing_method = "external_ass"
    stt_wer: float | None = None

    if ass_path is None:
        cd3_res = build_cd3_subtitles(
            script=script,
            audio_path=audio_path,
            out_ass=wdir / f"{out_mp4.stem}.ass",
            work_dir=wdir,
            width=width,
            height=height,
            intro_sec=effective_intro,
            target_minutes=target_minutes,
            tts_report=tts_report_data,
            stt_json=stt_json,
            stt_mode=stt_mode,
            stt_max_wer=stt_max_wer,
            max_sync_drift_sec=max_sync_drift_sec,
        )
        ass_file = cd3_res["ass_file"]
        timings = cd3_res["timings"]
        timing_method = cd3_res["timing_method"]
        stt_wer = cd3_res["stt_wer"]
        stt_words_for_gate = cd3_res["stt_words"] if timing_method == "phowhisper_medium_word_aligned" else None
        audio_dur = cd3_res["audio_dur"]
    else:
        audio_dur = probe_media_duration(audio_path)
        ext_beat_windows: list[tuple[float, float]] | None = None
        if tts_report_data is not None:
            _, ext_beat_windows = align_captions_with_tts_chunks(
                script,
                tts_report_data,
                max_chars_per_line=26 if height > width else 42,
                max_lines=2,
                audio_dur=audio_dur,
            )
        timings = compute_beat_timings(
            beats,
            audio_dur,
            target_minutes=target_minutes,
            beat_windows=ext_beat_windows,
        )
        if stt_json is not None and stt_json.is_file():
            raw_stt = json.loads(stt_json.read_text(encoding="utf-8"))
            stt_words_for_gate = raw_stt.get("words") if isinstance(raw_stt, dict) else raw_stt
        if effective_intro > 0:
            ass_file = wdir / f"{out_mp4.stem}_shifted.ass"
            shift_ass_timestamps(ass_path, ass_file, effective_intro)
        else:
            ass_file = ass_path
        if not skip_self_review:
            ext_sync = validate_ass_audio_sync(
                ass_file,
                tts_report=tts_report_data,
                stt_words=stt_words_for_gate,
                script_spec=script,
                intro_offset_sec=effective_intro,
                max_drift_sec=max_sync_drift_sec,
                audio_dur=audio_dur,
            )
            if ext_sync.get("status") == "fail":
                raise RuntimeError(
                    f"External ASS audio sync gate FAILED for {ass_file.name} "
                    f"(max |Δ|={ext_sync.get('max_abs_delta_sec')}s > {max_sync_drift_sec}s): "
                    f"{(ext_sync.get('violations') or [])[:5]}"
                )

    (wdir / "beat_timings.json").write_text(json.dumps(timings, ensure_ascii=False, indent=2), encoding="utf-8")

    beat_map = json.loads(beat_map_json.read_text(encoding="utf-8")) if beat_map_json else None
    beat_images = resolve_beat_images(beats, images_dir, beat_map=beat_map)

    # Legacy CTA overlay only applies when branded outro end-card is disabled
    if enable_cta and not (enable_intro_outro and effective_outro > 0):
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

    intro_meta: dict[str, Any] | None = None
    outro_meta: dict[str, Any] | None = None
    bed_images = list(beat_images)
    bed_durations = [float(t["duration_sec"]) for t in timings]
    static_indices: set[int] = set()
    motion_profiles: dict[int, dict[str, Any]] = {}

    if effective_intro > 0:
        intro_png = wdir / "intro_card.png"
        intro_meta = build_intro_card(
            channel_key=channel_key,
            out_png=intro_png,
            width=width,
            height=height,
            branding_dir=branding_dir,
        )
        bed_images.insert(0, intro_png)
        bed_durations.insert(0, effective_intro)
        motion_profiles[0] = {
            "zoom_start": INTRO_ZOOM_RANGE[0],
            "zoom_end": INTRO_ZOOM_RANGE[1],
            "fade_in_sec": min(DEFAULT_FADE_IN_SEC, effective_intro * 0.25),
            "crossfade_out_sec": min(DEFAULT_CROSSFADE_SEC, effective_intro * 0.25),
        }

    if effective_outro > 0:
        outro_png = wdir / "outro_card.png"
        resolved_next = next_episode_title or (str(script.get("next_episode_title") or "").strip() or None)
        outro_meta = build_outro_card(
            channel_key=channel_key,
            out_png=outro_png,
            next_episode_title=resolved_next,
            width=width,
            height=height,
            branding_dir=branding_dir,
        )
        bed_images.append(outro_png)
        bed_durations.append(effective_outro)
        motion_profiles[len(bed_images) - 1] = {
            "zoom_start": OUTRO_ZOOM_RANGE[0],
            "zoom_end": OUTRO_ZOOM_RANGE[1],
            "crossfade_in_sec": min(DEFAULT_CROSSFADE_SEC, effective_outro * 0.15),
            "fade_out_sec": min(DEFAULT_FADE_OUT_SEC, effective_outro * 0.2),
            "fade_out_end_sec": effective_outro,
        }
    elif enable_cta:
        static_indices.add(len(bed_images) - 1)

    # Export .srt from .ass (keeping .ass as word-by-word source, #2457)
    srt_out_path: Path | None = None
    if export_srt:
        work_srt = ass_file.with_suffix(".srt")
        convert_ass_to_srt(ass_file, work_srt)
        out_srt = out_mp4.parent / f"{out_mp4.stem}.srt"
        out_srt.parent.mkdir(parents=True, exist_ok=True)
        if work_srt.resolve() != out_srt.resolve():
            shutil.copy2(work_srt, out_srt)
        srt_out_path = out_srt
        print(f"[sub] Exported SRT: {out_srt}", flush=True)

    # Step 1: Pad audio for intro/outro (if enabled) and pre-normalize full track
    # (+ optional BGM ducking) to -14 LUFS / TP <= -1.0 dBTP AAC BEFORE muxing.
    audio_for_norm = audio_path
    if effective_intro > 0 or effective_outro > 0:
        audio_for_norm = wdir / "audio_padded.wav"
        pad_audio_for_intro_outro(
            audio_in=audio_path,
            out_wav=audio_for_norm,
            intro_sec=effective_intro,
            outro_sec=effective_outro,
        )

    norm_m4a = wdir / "audio_norm.m4a"
    norm_report = pre_normalize_audio(
        audio_in=audio_for_norm,
        out_audio=norm_m4a,
        bgm_path=bgm_path,
        bgm_duck_db=bgm_duck_db,
    )
    print(f"[audio] Pre-normalized: {norm_report}", flush=True)

    # Step 2: Build 1080p visual bed (pad final segment slightly so video never ends before audio)
    bed_durations[-1] += 1.0 if effective_outro > 0 else 2.0
    bed_mp4 = wdir / "visual_bed.mp4"
    bed_report = build_fast_visual_bed(
        beat_images=bed_images,
        beat_durations=bed_durations,
        out_mp4=bed_mp4,
        width=width,
        height=height,
        fps=fps,
        static_last_beat=False,
        static_beat_indices=static_indices,
        beat_motion_profiles=motion_profiles,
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

    total_expected_dur = round(effective_intro + float(audio_dur) + effective_outro, 3)
    review_report: dict[str, Any] | None = None
    if not skip_self_review:
        review_dir = wdir / "review_frames"
        review_dir.mkdir(parents=True, exist_ok=True)
        review_report = self_review_render(
            out_mp4,
            expected_resolution=f"{width}x{height}",
            expected_duration_sec=total_expected_dur,
            ass_path=ass_file,
            review_frames_dir=review_dir,
            tts_report=tts_report_data,
            stt_words=stt_words_for_gate,
            script_spec=script,
            intro_offset_sec=effective_intro,
            outro_offset_sec=effective_outro,
            max_sync_drift_sec=max_sync_drift_sec,
            narration_duration_sec=audio_dur,
        )

    # Step 4 (#2457): Cut 9:16 funnel Shorts directly from clean visual_bed.mp4 + audio_norm.m4a
    # BEFORE sync-and-clean deletes work/ (avoids Drive round-trip and 16:9 burn-in subtitle crop).
    should_render_shorts = (
        bool(script.get("shorts_candidates"))
        if render_shorts is None
        else bool(render_shorts)
    )
    shorts_report: list[dict[str, Any]] = []
    shorts_post_pack: Path | None = None
    effective_shorts_safe_zone = (
        "multiplatform"
        if shorts_safe_zone == "auto" and channel_key == "the_origin_plate"
        else ("standard" if shorts_safe_zone == "auto" else shorts_safe_zone)
    )
    if should_render_shorts:
        highlights = resolve_shorts_highlights(
            script,
            timings,
            max_shorts=max_shorts,
            channel_key=channel_key,
        )
        if effective_intro > 0:
            highlights = [
                {
                    **h,
                    "start_sec": round(float(h["start_sec"]) + effective_intro, 3),
                    "end_sec": round(float(h["end_sec"]) + effective_intro, 3),
                }
                for h in highlights
            ]
        if highlights:
            clean_master = wdir / "clean_master.mp4"
            try:
                mux_clean_master(bed_mp4, norm_m4a, clean_master)
                caption_segs = parse_ass_cues(ass_file, include_styles={"Default"})
                s_dir = shorts_out_dir or (out_mp4.parent / "shorts")
                shorts_report = render_b3_shorts(
                    clean_master,
                    highlights,
                    s_dir,
                    caption_segments=caption_segs,
                    safe_zone=effective_shorts_safe_zone,
                )
                if export_srt:
                    for item in shorts_report:
                        s_ass = item.get("ass_file")
                        if s_ass and Path(s_ass).is_file():
                            s_srt = convert_ass_to_srt(Path(s_ass), Path(s_ass).with_suffix(".srt"))
                            item["srt_file"] = str(s_srt)
                shorts_post_pack = write_shorts_post_pack(
                    shorts_report,
                    script,
                    s_dir / "post_pack.txt",
                    channel_key=channel_key,
                )
                print(
                    f"[shorts] Rendered {len(shorts_report)} Shorts ({effective_shorts_safe_zone}) -> {s_dir}",
                    flush=True,
                )
            finally:
                if clean_master.exists():
                    try:
                        clean_master.unlink()
                    except OSError:
                        pass

    yt_chapters = build_youtube_chapters(beats, timings, intro_sec=effective_intro)
    chapters_txt_path: Path | None = None
    if yt_chapters:
        chapters_txt_path = out_mp4.with_name(f"{out_mp4.stem}_chapters.txt")
        chapters_txt_path.write_text(format_youtube_chapters(yt_chapters) + "\n", encoding="utf-8")

    full_report = {
        "episode": script.get("episode", out_mp4.stem),
        "target_minutes": target_minutes,
        "audio_duration_sec": audio_dur,
        "total_duration_sec": total_expected_dur,
        "branding": {
            "channel": channel_key,
            "enabled": enable_intro_outro,
            "intro_sec": effective_intro,
            "outro_sec": effective_outro,
            "intro_card": intro_meta,
            "outro_card": outro_meta,
        },
        "beat_cuts_count": len(beats),
        "timing_method": timing_method,
        "stt_wer": stt_wer,
        "avg_beat_sec": round(sum(float(t["duration_sec"]) for t in timings) / len(timings), 2),
        "max_beat_sec": max(float(t["duration_sec"]) for t in timings),
        "srt_path": str(srt_out_path) if srt_out_path else None,
        "chapters_path": str(chapters_txt_path) if chapters_txt_path else None,
        "youtube_chapters": yt_chapters,
        "pre_normalize": norm_report,
        "bed": bed_report,
        "render": render_report,
        "self_review": review_report,
        "shorts": shorts_report,
        "shorts_safe_zone": effective_shorts_safe_zone,
        "shorts_post_pack": str(shorts_post_pack) if shorts_post_pack else None,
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
    parser.add_argument("--no-export-srt", action="store_true", help="Tắt xuất kèm .srt từ .ass")
    shorts_grp = parser.add_mutually_exclusive_group()
    shorts_grp.add_argument(
        "--render-shorts",
        action="store_true",
        help="Luôn cắt kèm Shorts 9:16 từ visual_bed.mp4 (dùng shorts_candidates hoặc fallback)",
    )
    shorts_grp.add_argument(
        "--no-render-shorts",
        action="store_true",
        help="Tắt cắt Shorts 9:16 kể cả khi script.json có shorts_candidates",
    )
    parser.add_argument("--shorts-out-dir", type=Path, default=None)
    parser.add_argument("--max-shorts", type=int, default=6)
    parser.add_argument(
        "--shorts-safe-zone",
        choices=("auto", "standard", "multiplatform"),
        default="auto",
        help="Safe-zone 9:16 cho Shorts: auto (multiplatform voi the_origin_plate), standard, hoac multiplatform",
    )
    parser.add_argument(
        "--channel",
        default="auto",
        help="Kênh branding: auto | dau_vet_xua | the_nameless_dead | the_origin_plate (mặc định: auto từ script.json)",
    )
    parser.add_argument("--intro-sec", type=float, default=DEFAULT_INTRO_SEC, help="Thời lượng intro (mặc định 4.0s)")
    parser.add_argument("--outro-sec", type=float, default=DEFAULT_OUTRO_SEC, help="Thời lượng outro (mặc định 12.0s)")
    parser.add_argument("--no-intro-outro", action="store_true", help="Tắt intro/outro chuẩn của kênh")
    parser.add_argument("--next-episode-title", default=None, help="Tiêu đề tập tiếp theo hiển thị trên outro card")
    parser.add_argument("--branding-dir", type=Path, default=None, help="Thư mục chứa logo kênh (mặc định assets/branding)")
    parser.add_argument("--tts-report", type=Path, default=None, help="Đường dẫn tts_report.json (tự tìm cạnh file audio nếu bỏ trống)")
    parser.add_argument("--stt-json", type=Path, default=None, help="File JSON lưu/đọc word timestamps PhoWhisper-medium")
    parser.add_argument(
        "--stt-mode",
        choices=("auto", "phowhisper", "off"),
        default="auto",
        help="Chế độ CĐ3 STT: auto (chạy PhoWhisper-medium nếu có faster_whisper), phowhisper (bắt buộc), off (dùng tts_chunk_anchored)",
    )
    parser.add_argument("--stt-max-wer", type=float, default=DEFAULT_STT_MAX_WER)
    parser.add_argument("--max-sync-drift-sec", type=float, default=DEFAULT_MAX_SYNC_DRIFT_SEC)
    args = parser.parse_args()

    render_shorts_opt: bool | None = None
    if args.render_shorts:
        render_shorts_opt = True
    elif args.no_render_shorts:
        render_shorts_opt = False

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
        export_srt=not args.no_export_srt,
        render_shorts=render_shorts_opt,
        shorts_out_dir=args.shorts_out_dir,
        max_shorts=args.max_shorts,
        shorts_safe_zone=args.shorts_safe_zone,
        channel=args.channel,
        enable_intro_outro=not args.no_intro_outro,
        intro_sec=args.intro_sec,
        outro_sec=args.outro_sec,
        next_episode_title=args.next_episode_title,
        branding_dir=args.branding_dir,
        tts_report_json=args.tts_report,
        stt_json=args.stt_json,
        stt_mode=args.stt_mode,
        stt_max_wer=args.stt_max_wer,
        max_sync_drift_sec=args.max_sync_drift_sec,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "self_review"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
