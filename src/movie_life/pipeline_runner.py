"""Local CĐ2–CĐ4 runner for approved CĐ0 and CĐ1 inputs."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

from .validate_script_json import sha256_file


TTS_PRESETS = {
    "an_xua": ("korva", "huu_dat"),
    "sach_vi": ("korva", "huu_dat"),
    "ky_an_chau_a": ("vieneu", "Thanh Bình"),
    "moxe": ("vieneu", "Hải Đăng"),
    "wowfacts": ("vieneu", "Hải Đăng"),
    "the_nameless_dead": ("kokoro", "bm_george"),
}
TTS_PROGRAMS = {
    "korva": "korva_long_tts.py",
    "vieneu": "vieneu_long_tts.py",
    "kokoro": "kokoro_en_tts.py",
}


def video_duration_and_format(script: dict) -> tuple[float, bool]:
    duration = float(script.get("duration_sec") or script.get("duration_target_s") or 0)
    if not 0 < duration < float("inf"):
        raise ValueError("CĐ0 thiếu duration_sec/duration_target_s hợp lệ để xếp hàng")
    video_type = script.get("video_type")
    if video_type and video_type not in ("short", "long"):
        raise ValueError(f"video_type không hợp lệ: {video_type}")
    return duration, video_type == "short" if video_type else duration <= 180


def _write_json(path: Path, data: dict | list) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _runtime(script_path: Path, lane: str) -> tuple[Path, Path, str, str]:
    if lane not in TTS_PRESETS:
        raise ValueError(f"unsupported or stopped lane: {lane}")
    root = script_path.parents[2]
    cache = root / "work" / "_shared_cd34_cache"
    engine, voice = TTS_PRESETS[lane]
    python = cache / f"{engine}_venv/bin/python"
    stt_python = cache / "venv/bin/python"
    if not python.is_file() or not stt_python.is_file():
        raise ValueError(f"Runtime M-11/CĐ3 chưa sẵn sàng: {python}, {stt_python}")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("Runtime thiếu ffmpeg/ffprobe")
    os.environ["HF_HOME"] = str(cache / "hf")
    os.environ["HF_HUB_OFFLINE"] = "1"
    return cache, python, engine, voice


def prepare(script_path: Path, lane: str, sha: str) -> Path:
    """Build or reuse the narration and sync-checked ASS for an exact raw SHA."""
    raw = script_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("CĐ0 changed before CĐ2")
    script = json.loads(raw)
    _, short = video_duration_and_format(script)
    cache, python, engine, voice = _runtime(script_path, lane)
    root = script_path.parents[2]
    if engine == "kokoro":
        declared = script.get("tts_voice", script.get("voice"))
        if isinstance(declared, dict):
            declared = declared.get("voice_id")
        matches = re.findall(r"\b[a-z]{2}_[a-z0-9_]+\b", str(declared or "").lower())
        if matches:
            voice = matches[-1]
    # Package metadata fingerprints namespace caches when the engine/voice runtime changes.
    package_metadata = sorted((python.parent.parent / "lib").glob("python*/site-packages/*.dist-info/RECORD"))
    if not package_metadata:
        raise ValueError(f"Không tìm được metadata phiên bản của runtime {python}")
    version = hashlib.sha256("".join(item.parent.name for item in package_metadata).encode()).hexdigest()[:16]
    work = script_path.parent / "auto_render" / f"{sha}-{engine}-{voice}-{version}"
    work.mkdir(parents=True, exist_ok=True)
    source = work / "narration.txt"
    raw_wav = work / "narration_raw.wav"
    audio = work / "narration.m4a"
    report = work / "tts_report.json"
    ass = work / "narration.ass"
    receipt = work / "prepared.json"
    if receipt.is_file():
        hashes = json.loads(receipt.read_text(encoding="utf-8"))
        required = {audio.name, ass.name, report.name, "timings.json", "cd3_sub_report.json"}
        allowed = required | {"phowhisper_stt.json"}
        if required <= hashes.keys() <= allowed and all(
            (work / name).is_file() and sha256_file(work / name) == digest for name, digest in hashes.items()
        ):
            return work
    receipt.unlink(missing_ok=True)

    narration = script.get("narration_tts") or script.get("full_script_tts")
    if not isinstance(narration, str) or not narration.strip():
        narration = "\n".join(str(beat.get("narration_tts") or "") for beat in script["beats"])
    if not narration.strip():
        raise ValueError("Thiếu lời thoại narration_tts CĐ0")
    source.write_text(narration, encoding="utf-8")
    cmd = [str(python), str(root / "benchmarks" / TTS_PROGRAMS[engine]),
           "--text-file", str(source), "--out-wav", str(raw_wav), "--report-json", str(report),
           "--checkpoint-dir", str(work / "checkpoint"), "--voice", voice]
    if engine != "kokoro":
        cmd.extend(["--cache-dir", str(cache / f"{engine}_pool_{version}")])
    subprocess.run(cmd, check=True)
    subprocess.run([str(cache / "venv/bin/python"), "-m", "movie_life.pipeline_runner",
                    str(script_path), str(work), "short" if short else "long"], check=True)
    if sha256_file(script_path) != sha:
        raise ValueError("CĐ0 changed during CĐ2–CĐ3")
    prepared_files = [audio, ass, report, work / "timings.json", work / "cd3_sub_report.json"]
    if (work / "phowhisper_stt.json").is_file():
        prepared_files.append(work / "phowhisper_stt.json")
    _write_json(receipt, {p.name: sha256_file(p) for p in prepared_files})
    return work


def _prepare_subtitles(script_path: Path, work: Path, short: bool) -> None:
    import sys

    sys.path.insert(0, str(script_path.parents[2] / "benchmarks"))
    from render_long_episode import build_cd3_subtitles
    from .render import pre_normalize_audio

    width, height = (1080, 1920) if short else (1920, 1080)
    audio = work / "narration.m4a"
    pre_normalize_audio(work / "narration_raw.wav", audio)
    script = json.loads(script_path.read_text(encoding="utf-8"))
    report = json.loads((work / "tts_report.json").read_text(encoding="utf-8"))
    if not report.get("chunks"):
        raise ValueError("Thiếu TTS chunk anchors cho CĐ3")
    subtitles = build_cd3_subtitles(
        script, audio, work / "narration.ass", work, width=width, height=height,
        tts_report=report, stt_mode="off" if str(script.get("language", "vi")).lower().startswith("en") else "phowhisper",
    )
    if subtitles["timing_method"] not in ("phowhisper_medium_word_aligned", "tts_chunk_anchored"):
        raise ValueError(f"CĐ3 không có STT/chunk anchor hợp lệ: {subtitles['timing_method']}")
    _write_json(work / "timings.json", subtitles["timings"])


def _encode_beat(source: Path, out: Path, seconds: float, width: int, height: int) -> None:
    from .render import probe_media_duration

    duration = probe_media_duration(source)
    if not duration or duration <= 0:
        raise ValueError(f"Không đọc được thời lượng clip CĐ1: {source}")
    filters = (f"setpts={seconds / duration:.12f}*(PTS-STARTPTS),"
               f"scale={width}:{height}:force_original_aspect_ratio=increase,"
               f"crop={width}:{height},setsar=1,fps=30,tpad=stop_mode=clone:stop_duration=0.1")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(source), "-an", "-vf", filters,
         "-frames:v", str(max(1, round(seconds * 30))), "-c:v", "libx264",
         "-preset", "veryfast", "-pix_fmt", "yuv420p", "-threads", "2", str(out)],
        check=True,
    )


def render_motion_episode(script_path: Path, manifest_path: Path, output: Path) -> None:
    import sys

    sys.path.insert(0, str(script_path.parents[2] / "benchmarks"))
    from render_long_episode import convert_ass_to_srt
    from .render import (
        build_youtube_chapters, format_youtube_chapters, render_b2_episode, self_review_render,
    )

    raw = script_path.read_bytes()
    script_sha = hashlib.sha256(raw).hexdigest()
    script = json.loads(raw)
    manifest_raw = manifest_path.read_bytes()
    manifest = json.loads(manifest_raw)
    if script_sha != manifest["script_sha256"]:
        raise ValueError("CĐ0 SHA lệch manifest tại điểm đọc")
    lane = manifest["lane"]
    _, short = video_duration_and_format(script)
    width, height = (1080, 1920) if short else (1920, 1080)
    work = prepare(script_path, lane, script_sha)
    timings = json.loads((work / "timings.json").read_text(encoding="utf-8"))
    sub_report = json.loads((work / "cd3_sub_report.json").read_text(encoding="utf-8"))
    stt = None
    if sub_report["timing_method"] == "phowhisper_medium_word_aligned":
        stt = json.loads((work / "phowhisper_stt.json").read_text(encoding="utf-8"))["words"]
    if len(timings) != len(script["beats"]):
        raise ValueError("Số mốc CĐ3 không khớp số beat CĐ0")
    items = {(item.get("beat_id"), item.get("beat_index")): item for item in manifest["items"]}
    clips = work / "clips"
    clips.mkdir(exist_ok=True)
    paths = []
    started = time.monotonic()
    for index, (beat, timing) in enumerate(zip(script["beats"], timings, strict=True)):
        beat_id = beat.get("id", beat.get("beat_id"))
        item = items[(beat_id, None) if beat_id is not None else (None, index)]
        asset = (manifest_path.parent / item.get("clip", item.get("sidecar", ""))).resolve()
        if not asset.is_relative_to(manifest_path.parent.resolve()) or sha256_file(asset) != item["sha256"]:
            raise ValueError(f"Clip CĐ1 thay đổi tại beat {index + 1}")
        seconds = float(timing["duration_sec"])
        if seconds <= 0:
            raise ValueError(f"Beat {index + 1} không có thời lượng hợp lệ")
        cache_key = hashlib.sha256(f"{item['sha256']}:{seconds}:{width}:{height}:veryfast".encode()).hexdigest()
        clip = clips / f"{cache_key}.mp4"
        if not clip.is_file():
            staged_clip = clip.with_suffix(".tmp.mp4")
            if item["kind"] == "motion_sidecar":
                sidecar = json.loads(asset.read_text(encoding="utf-8"))
                evidence = sidecar.get("evidence")
                if lane != "an_xua" or short or sidecar["template"] != "evidence" or not isinstance(evidence, dict):
                    raise ValueError(f"Beat {index + 1}: preset sidecar chưa có runner; cần clip CĐ1 đã duyệt")
                if evidence.get("doc_image"):
                    doc = (manifest_path.parent / evidence["doc_image"]).resolve()
                    if (not doc.is_relative_to(manifest_path.parent.resolve())
                            or sha256_file(doc) != sidecar.get("doc_image_sha256")):
                        raise ValueError(f"Ảnh CĐ1 thiếu hoặc lệch SHA tại beat {index + 1}")
                    evidence["doc_image"] = str(doc)
                from .motion_templates import render_evidence_beat

                render_evidence_beat(
                    evidence, staged_clip, beat_text=str(beat.get("narration_display") or ""),
                    beat_start_sec=float(timing["start_sec"]), duration_sec=seconds,
                    stt_words=stt, width=width, height=height,
                )
            else:
                _encode_beat(asset, staged_clip, seconds, width, height)
            if sha256_file(asset) != item["sha256"]:
                raise ValueError(f"CĐ1 thay đổi trong lúc dựng beat {index + 1}")
            staged_clip.replace(clip)
        paths.append(clip)
    concat = work / "concat.txt"
    concat.write_text("".join(f"file 'clips/{clip.name}'\n" for clip in paths), encoding="utf-8")
    bed = work / "visual_bed.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "1",
                    "-i", str(concat), "-c", "copy", str(bed)], check=True)
    beat_encode_sec = time.monotonic() - started
    ass = work / "narration.ass"
    package_ass = output.with_suffix(".ass")
    shutil.copy2(ass, package_ass)
    started = time.monotonic()
    mux = render_b2_episode(
        bed, work / "narration.m4a", output, ass_path=package_ass,
        vertical=short, audio_pre_normalized=True,
    )
    final_encode_sec = time.monotonic() - started
    if mux["true_peak_status"] != "pass" or mux["true_peak_dbtp"] > -1.0:
        raise ValueError(f"True Peak vượt -1,0 dBTP: {mux['true_peak_dbtp']}")
    review = self_review_render(
        output, f"{width}x{height}", expected_duration_sec=sub_report["audio_duration_sec"],
        ass_path=package_ass, tts_report=work / "tts_report.json", stt_words=stt,
        script_spec=script, narration_duration_sec=sub_report["audio_duration_sec"],
        fail_on_slideshow_risk=True,
    )
    if manifest_path.read_bytes() != manifest_raw:
        raise ValueError("Manifest CĐ1 đổi trong lúc render")
    convert_ass_to_srt(package_ass, output.with_suffix(".srt"))
    chapters = build_youtube_chapters(script["beats"], timings) if not short else []
    if chapters:
        output.with_name(f"{output.stem}_chapters.txt").write_text(
            format_youtube_chapters(chapters) + "\n", encoding="utf-8",
        )
    shutil.copy2(work / "tts_report.json", output.parent)
    shutil.copy2(work / "cd3_sub_report.json", output.parent)
    review.update(mp4=output.name, mp4_sha256=sha256_file(output), script_sha256=script_sha,
                  manifest_sha256=hashlib.sha256(manifest_raw).hexdigest(),
                  beat_encode_sec=beat_encode_sec, final_encode_sec=final_encode_sec,
                  loudness_lufs=mux["loudness_lufs"], true_peak_dbtp=mux["true_peak_dbtp"])
    _write_json(output.parent / "render_report.json", review)


if __name__ == "__main__":
    import sys

    _prepare_subtitles(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] == "short")
