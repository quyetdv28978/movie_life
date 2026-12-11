"""Production CĐ2–CĐ4 + self-review runners for `movie_life.pipeline` (#6835).

Registered in `movie_life.pipeline.RUNNERS` for pilot lanes:
- `ky_an_chau_a`: Long 16:9 (`1920x1080@30fps`), M-11 `VieNeu v3 Turbo · Thanh Bình`, Template A clips.
- `wowfacts`: Vertical 9:16 (`1080x1920@30fps`), M-11 `VieNeu v3 Turbo · Hải Đăng`, Template D_HUD / Flow 3D clips.

Policy compliance:
- M-01: Never modifies CĐ0 `script.json` raw bytes.
- M-03: 0-Gemini; VieNeu v3 Turbo local TTS.
- M-08: HOLD Public — writes only to local staging/output dir, never publishes.
- M-11: Enforces lane-locked voice in `tts_report.json`.
- M-12: Consumes validated `motion_clip` assets from canonical `manifest_cd1.json`.
- M-16: 0 intro / 0 outro / 0 endcard.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from typing import Any

from .motion_templates import probe_video_stream
from .render import (
    _measure_loudness,
    align_captions_with_tts_chunks,
    build_youtube_chapters,
    format_youtube_chapters,
    pre_normalize_audio,
    probe_media_duration,
    render_b2_episode,
    self_review_render,
    write_ass_subtitles,
)


REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class LaneRunnerConfig:
    lane: str
    voice: str
    voice_slug: str
    width: int
    height: int
    vertical: bool
    max_chars_per_line: int
    bgm_rel_path: str | None
    bgm_duck_db: float


LANE_CONFIGS: dict[str, LaneRunnerConfig] = {
    "ky_an_chau_a": LaneRunnerConfig(
        lane="ky_an_chau_a",
        voice="Thanh Bình",
        voice_slug="thanh_binh",
        width=1920,
        height=1080,
        vertical=False,
        max_chars_per_line=42,
        bgm_rel_path="assets/bgm/an_xua_sleepy_upright_piano_859607.wav",
        bgm_duck_db=-26.0,
    ),
    "wowfacts": LaneRunnerConfig(
        lane="wowfacts",
        voice="Hải Đăng",
        voice_slug="hai_dang",
        width=1080,
        height=1920,
        vertical=True,
        max_chars_per_line=28,
        bgm_rel_path=None,
        bgm_duck_db=-24.0,
    ),
}


def _format_srt_ts(seconds: float) -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, rem = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{rem:03d}"


def _write_srt_from_cues(cues: list[dict[str, Any]], srt_path: Path) -> None:
    lines: list[str] = []
    for idx, cue in enumerate(cues, start=1):
        start_s = float(cue.get("start_sec", cue.get("start", 0.0)))
        end_s = float(cue.get("end_sec", cue.get("end", start_s + 0.5)))
        text = str(cue.get("text") or "").replace("\\N", "\n").strip()
        if not text:
            continue
        lines.append(f"{idx}\n{_format_srt_ts(start_s)} --> {_format_srt_ts(end_s)}\n{text}\n")
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def _ordered_motion_clips(script: dict[str, Any], manifest: dict[str, Any], incoming_dir: Path) -> list[Path]:
    """Map validated `manifest_cd1.json` items 1-to-1 to `script['beats']` order."""
    by_index: dict[int, dict[str, Any]] = {}
    by_id: dict[int | str, dict[str, Any]] = {}
    for item in manifest.get("items") or []:
        if "beat_index" in item:
            by_index[int(item["beat_index"])] = item
        elif "beat_id" in item:
            by_id[item["beat_id"]] = item

    clips: list[Path] = []
    for idx, beat in enumerate(script.get("beats") or []):
        if "id" in beat or "beat_id" in beat:
            bid = beat.get("id", beat.get("beat_id"))
            item = by_id.get(bid)
        else:
            item = by_index.get(idx)
        if item is None:
            raise RuntimeError(f"manifest_cd1.json missing item for beat index {idx}")
        if item.get("kind") != "motion_clip":
            raise RuntimeError(
                f"Beat index {idx} has kind={item.get('kind')!r}; pre-render motion_clips via "
                "`python -m movie_life.pilot_prerender build` before running production pipeline."
            )
        clips.append((incoming_dir / item["clip"]).resolve())
    return clips


def synthesize_tts(
    *,
    ep_id: str,
    tts_text: str,
    episode_dir: Path,
    cfg: LaneRunnerConfig,
    repo_root: Path = REPO_ROOT,
) -> tuple[Path, Path]:
    """Run VieNeu v3 Turbo TTS for `cfg.voice` (M-11), reusing existing valid cache if present."""
    raw_wav = episode_dir / f"{ep_id}_{cfg.voice_slug}_raw.wav"
    tts_report_path = episode_dir / "tts_report.json"

    if raw_wav.is_file() and tts_report_path.is_file():
        report = json.loads(tts_report_path.read_text(encoding="utf-8"))
        if report.get("voice") == cfg.voice:
            return raw_wav, tts_report_path

    tts_txt = episode_dir / f"{ep_id}_tts.txt"
    tts_txt.write_text(tts_text.strip() + "\n", encoding="utf-8")

    vieneu_py = repo_root / "work" / "_shared_cd34_cache" / "vieneu_venv" / "bin" / "python"
    vieneu_script = repo_root / "benchmarks" / "vieneu_long_tts.py"
    cache_dir = repo_root / "work" / "_shared_cd34_cache" / "vieneu_pool"
    ckpt_dir = episode_dir / f"tts_ckpt_{cfg.voice_slug}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    ckpt_dir.mkdir(parents=True, exist_ok=True)

    if vieneu_py.is_file() and vieneu_script.is_file():
        cmd = [
            str(vieneu_py),
            str(vieneu_script),
            "--text-file",
            str(tts_txt),
            "--out-wav",
            str(raw_wav),
            "--report-json",
            str(tts_report_path),
            "--checkpoint-dir",
            str(ckpt_dir),
            "--cache-dir",
            str(cache_dir),
            "--voice",
            cfg.voice,
            "--max-chars",
            "280",
            "--pause-ms",
            "180",
        ]
        subprocess.run(cmd, check=True)
    else:
        raise RuntimeError(
            f"VieNeu TTS environment not found at {vieneu_py}; run inside vps-py312-job or pre-stage TTS."
        )
    return raw_wav, tts_report_path


def _fit_motion_clip_to_duration(
    src_mp4: Path,
    out_mp4: Path,
    *,
    target_dur: float,
    width: int,
    height: int,
    fps: int = 30,
) -> None:
    """Fit a pre-rendered 30fps motion clip to exact beat duration (with subtle c0s=2 grain hold if padded)."""
    dur = max(0.5, float(target_dur))
    info = probe_video_stream(src_mp4)
    vf_parts = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        f"fps={fps}",
        "setsar=1",
    ]
    if dur > info["duration_sec"] + 0.04:
        pad_s = dur - info["duration_sec"]
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_s:.3f}")
        vf_parts.append("noise=c0s=2:allf=t")
    vf_parts.append("format=yuv420p")

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src_mp4),
        "-vf",
        ",".join(vf_parts),
        "-t",
        f"{dur:.3f}",
        "-r",
        str(fps),
        "-fps_mode",
        "cfr",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(out_mp4),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def run_motion_manifest_episode(
    script_path: Path,
    manifest_path: Path,
    staged_mp4: Path,
    *,
    lane: str,
) -> dict[str, Any]:
    """Execute CĐ2 (M-11 TTS) -> CĐ3 (.ass/.srt) -> CĐ4 (motion_clips, 0 intro/0 outro) -> self_review."""
    if lane not in LANE_CONFIGS:
        raise ValueError(f"Unsupported production runner lane: {lane!r}")
    cfg = LANE_CONFIGS[lane]

    script = json.loads(script_path.read_text(encoding="utf-8"))
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    ep_id = str(script["ep_id"])
    beats = list(script["beats"])
    episode_dir = script_path.parent
    incoming_dir = manifest_path.parent
    out_dir = staged_mp4.parent.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    repo_root = episode_dir.parent.parent

    motion_clips = _ordered_motion_clips(script, manifest, incoming_dir)

    # 1. CĐ2 TTS (M-11 locked voice)
    tts_text = str(script.get("narration_tts") or "").strip()
    if not tts_text:
        tts_text = " ".join(str(b.get("narration_tts") or b.get("narration_display") or "").strip() for b in beats)
    raw_wav, tts_report_path = synthesize_tts(
        ep_id=ep_id,
        tts_text=tts_text,
        episode_dir=episode_dir,
        cfg=cfg,
        repo_root=repo_root,
    )
    tts_report = json.loads(tts_report_path.read_text(encoding="utf-8"))
    if tts_report.get("voice") != cfg.voice:
        raise RuntimeError(
            f"M-11 voice lock violation for {lane}: got {tts_report.get('voice')!r}, expected {cfg.voice!r}"
        )
    audio_dur = probe_media_duration(raw_wav)
    if not audio_dur or audio_dur <= 0:
        raise RuntimeError(f"Invalid TTS audio duration for {raw_wav}")

    with TemporaryDirectory(prefix=".cd234-", dir=episode_dir) as tmp_str:
        tmp_dir = Path(tmp_str)
        norm_m4a = tmp_dir / "audio_norm.m4a"
        pre_normalize_audio(audio_in=raw_wav, out_audio=norm_m4a, bgm_path=None)

        # 2. CĐ3 Subtitles (.ass + .srt), Tier-2 chunk-anchored (0.0s start, 0 intro — M-16)
        ass_path = out_dir / f"{ep_id}.ass"
        srt_path = out_dir / f"{ep_id}.srt"
        cues, beat_spans = align_captions_with_tts_chunks(
            script_spec=script,
            tts_report=tts_report,
            max_chars_per_line=cfg.max_chars_per_line,
            max_lines=2,
            audio_dur=audio_dur,
        )
        write_ass_subtitles(cues, ass_path, play_res=(cfg.width, cfg.height), auto_split=False)
        _write_srt_from_cues(cues, srt_path)

        timings: list[dict[str, Any]] = []
        for idx, (beat, (_, span_end)) in enumerate(zip(beats, beat_spans)):
            start_s = 0.0 if idx == 0 else float(timings[-1]["end_sec"])
            end_s = float(audio_dur) if idx == len(beats) - 1 else max(start_s + 0.5, float(span_end))
            timings.append(
                {
                    "beat": int(beat.get("beat", idx + 1)),
                    "section": str(beat.get("section") or ""),
                    "start_sec": round(start_s, 3),
                    "end_sec": round(end_s, 3),
                    "duration_sec": round(max(0.5, end_s - start_s), 3),
                }
            )

        # 3. CĐ4 Visual bed from pre-rendered motion_clips (0 intro / 0 outro — M-16)
        fitted_clips: list[Path] = []
        for idx, (clip_src, tinfo) in enumerate(zip(motion_clips, timings)):
            fitted = tmp_dir / f"beat_{idx + 1:03d}_fit.mp4"
            dur_s = float(tinfo["duration_sec"]) + (0.25 if idx == len(timings) - 1 else 0.0)
            _fit_motion_clip_to_duration(
                clip_src,
                fitted,
                target_dur=dur_s,
                width=cfg.width,
                height=cfg.height,
                fps=30,
            )
            fitted_clips.append(fitted)

        concat_txt = tmp_dir / "beats_concat.txt"
        concat_txt.write_text("".join(f"file '{p.resolve()}'\n" for p in fitted_clips), encoding="utf-8")
        bed_mp4 = tmp_dir / "visual_bed.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(bed_mp4)],
            check=True,
            capture_output=True,
            text=True,
        )

        bgm_path = (repo_root / cfg.bgm_rel_path) if cfg.bgm_rel_path else None
        if bgm_path is not None and not bgm_path.is_file():
            bgm_path = None

        render_b2_episode(
            video_in=bed_mp4,
            audio_in=norm_m4a,
            out_mp4=staged_mp4,
            ass_path=ass_path,
            vertical=cfg.vertical,
            bgm_path=bgm_path,
            bgm_duck_db=cfg.bgm_duck_db,
            audio_pre_normalized=True,
        )

        # 4. Chapters (M-09) + self_review_render + Loudness gate
        yt_chapters = build_youtube_chapters(beats, timings)
        if yt_chapters:
            (out_dir / f"{ep_id}_chapters.txt").write_text(format_youtube_chapters(yt_chapters) + "\n", encoding="utf-8")
        shutil.copy2(tts_report_path, out_dir / "tts_report.json")

        review_dir = episode_dir / "review_frames"
        review_dir.mkdir(parents=True, exist_ok=True)
        review_report = self_review_render(
            staged_mp4,
            expected_resolution=f"{cfg.width}x{cfg.height}",
            expected_duration_sec=round(audio_dur, 3),
            ass_path=ass_path,
            review_frames_dir=review_dir,
            tts_report=tts_report,
            script_spec=script,
            max_chars_per_line=cfg.max_chars_per_line,
            max_sync_drift_sec=1.0,
            fail_on_error=False,
            narration_duration_sec=audio_dur,
        )
        loudness = _measure_loudness(staged_mp4)
        lufs = loudness.get("lufs")
        peak = loudness.get("tp")
        review_report["loudness_check"] = {"lufs": lufs, "true_peak_dbtp": peak}
        review_report["intro_sec"] = 0.0
        review_report["outro_sec"] = 0.0

        report_path = out_dir / "render_report.json"
        report_path.write_text(json.dumps(review_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        if review_report.get("status") != "pass":
            raise RuntimeError(f"self_review_render FAILED: {review_report.get('errors')}; report={report_path}")
        if lufs is None or peak is None or not (-15.5 <= lufs <= -12.5 and peak <= -1.0):
            raise RuntimeError(f"Loudness/True Peak FAILED: {lufs} LUFS / {peak} dBTP")

        return review_report


def run_ky_an_chau_a_episode(script_path: Path, manifest_path: Path, staged_mp4: Path) -> None:
    run_motion_manifest_episode(script_path, manifest_path, staged_mp4, lane="ky_an_chau_a")


def run_wowfacts_episode(script_path: Path, manifest_path: Path, staged_mp4: Path) -> None:
    run_motion_manifest_episode(script_path, manifest_path, staged_mp4, lane="wowfacts")


PRODUCTION_RUNNERS = {
    "ky_an_chau_a": run_ky_an_chau_a_episode,
    "wowfacts": run_wowfacts_episode,
}
