"""Fail-closed entry point for the VPS zero-token episode worker."""

from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from typing import Callable
import unicodedata

from .pipeline_runner import TTS_PRESETS, render_motion_episode
from .validate_script_json import sha256_file


REPO_ROOT = Path(__file__).resolve().parents[2]
EP_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{1,63}")
LANE_PREFIXES = {
    "an_xua": ("an_xua_", "dau_vet_xua_", "ngo_sach_tuan_", "duong_nhat_le_", "le_van_thinh_", "flow1_pov_"),
    "ky_an_chau_a": ("ky_an_chau_a_", "kaca_"),
    "sach_vi": ("sach_vi_",),
    "bong_da_vi": ("bong_da_vi_",),
    "moxe": ("moxe_",),
    "the_origin_plate": ("the_origin_plate_", "food_en_"),
    "the_nameless_dead": ("the_nameless_dead_", "nameless_dead_", "pilot_en", "heist_en"),
    "wowfacts": ("wowfacts_", "flow2_whatif_"),
}
# Accepted M-11 engine and voice declarations. Kokoro's English preset is not lane-locked.
LANE_VOICES = {
    "an_xua": r"korvatts huu_dat",
    "ky_an_chau_a": r"vieneu(?:[- ]tts)?(?: v3 turbo)? thanh bình",
    "sach_vi": r"korvatts huu_dat",
    "bong_da_vi": r"zerotts (?:tiendat|tiến đạt)",
    "moxe": r"vieneu(?:[- ]tts)?(?: v3 turbo)? hải đăng",
    "the_origin_plate": r"kokoro(?:-82m)?(?: [a-z]{2}_[a-z0-9_]+)?",
    "the_nameless_dead": r"kokoro(?:-82m)?(?: [a-z]{2}_[a-z0-9_]+)?",
    "wowfacts": r"vieneu(?:[- ]tts)?(?: v3 turbo)? hải đăng",
}
MOTION_ASSETS = {
    "motion_clip": ("clip", {".mp4", ".webm", ".mov"}),
    "motion_sidecar": ("sidecar", {".json"}),
}

# A runner receives the validated script and manifest paths plus a staging MP4 path.
# It must finish CĐ2–CĐ4 and self-review before returning.
Runner = Callable[[Path, Path, Path], None]
RUNNERS: dict[str, Runner] = {lane: render_motion_episode for lane in TTS_PRESETS}


class PipelineError(ValueError):
    pass


def _load_object(path: Path) -> tuple[dict, bytes]:
    raw = path.read_bytes()
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise PipelineError(f"{path.name}: invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PipelineError(f"{path.name}: expected a JSON object")
    return data, raw


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_beat_id(value: object) -> bool:
    return (type(value) is int and value > 0) or _text(value)


def _beat_keys(beats: list[dict]) -> set[tuple[str, int | str]]:
    keys = set()
    for index, beat in enumerate(beats):
        ids = [beat[key] for key in ("id", "beat_id") if key in beat]
        if ids:
            if not all(_valid_beat_id(value) for value in ids) or ids[0] != ids[-1]:
                raise PipelineError(f"script.json: invalid id/beat_id at beat index {index}")
            key = ("beat_id", ids[0])
        else:
            key = ("beat_index", index)
        if key in keys:
            raise PipelineError(f"script.json: duplicate beat identifier {key[1]!r}")
        keys.add(key)
    return keys


def _validate_script(script: dict, ep_id: str) -> tuple[str, set[tuple[str, int | str]]]:
    if script.get("ep_id") != ep_id:
        raise PipelineError(f"script.json ep_id must match {ep_id}")
    beats = script.get("beats")
    if not isinstance(beats, list) or not beats or not all(isinstance(beat, dict) for beat in beats):
        raise PipelineError("script.json requires a non-empty beats array of objects")
    lane = next((name for name, prefixes in LANE_PREFIXES.items() if ep_id.startswith(prefixes)), None)
    if lane is None:
        raise PipelineError(f"unsupported lane / runner missing: {script.get('lane', ep_id)}")
    if "lane" in script and script["lane"] != lane:
        raise PipelineError(f"script.json lane must match {lane}")

    for field in ("tts_voice", "voice"):
        if field not in script:
            continue
        value = script[field]
        if isinstance(value, dict) and _text(value.get("engine")) and _text(value.get("voice_id")):
            value = f"{value['engine']} {value['voice_id']}"
        if not _text(value):
            raise PipelineError(f"script.json {field} must declare a valid voice for {lane}")
        voice = unicodedata.normalize("NFC", value.casefold())
        voice = re.sub(r"\s*[·–—]\s*", " ", voice)
        if not re.fullmatch(LANE_VOICES[lane], " ".join(voice.split())):
            raise PipelineError(f"script.json {field} does not match the M-11 voice for {lane}")
    return lane, _beat_keys(beats)


def _validate_approval(manifest: dict) -> None:
    if manifest.get("status") != "approved":
        raise PipelineError("CĐ1 manifest status must be approved")
    if manifest.get("approved_by") not in ("editor", "techlead", "agy"):
        raise PipelineError("CĐ1 manifest approved_by must be editor, techlead or agy")
    task_id = manifest.get("approval_task_id")
    if type(task_id) is not int or task_id <= 0:
        raise PipelineError("CĐ1 manifest approval_task_id must be a positive integer")
    timestamp = manifest.get("approved_at")
    if not isinstance(timestamp, str):
        raise PipelineError("CĐ1 manifest approved_at must be ISO-8601 with timezone")
    if timestamp.endswith("Z"):
        timestamp = timestamp[:-1] + "+00:00"
    try:
        approved_at = datetime.fromisoformat(timestamp)
    except ValueError as exc:
        raise PipelineError("CĐ1 manifest approved_at must be ISO-8601 with timezone") from exc
    if approved_at.utcoffset() is None:
        raise PipelineError("CĐ1 manifest approved_at must be ISO-8601 with timezone")


def _validate_asset(item: dict, incoming: Path, label: str) -> None:
    kind = item.get("kind")
    if not isinstance(kind, str) or kind not in MOTION_ASSETS:
        raise PipelineError(f"{label}: expected motion_clip or motion_sidecar; still images are blocked")
    field, suffixes = MOTION_ASSETS[kind]
    other_field = "sidecar" if field == "clip" else "clip"
    if other_field in item or not _text(item.get(field)):
        raise PipelineError(f"{label}: expected exactly one primary motion asset ({field})")
    relative = Path(item[field])
    if relative.is_absolute() or ".." in relative.parts:
        raise PipelineError(f"{label}: asset path must stay inside incoming/")
    asset = (incoming / relative).resolve()
    if not asset.is_relative_to(incoming):
        raise PipelineError(f"{label}: asset path must stay inside incoming/")
    if relative.suffix.lower() not in suffixes or asset.suffix.lower() not in suffixes:
        raise PipelineError(f"{label}: invalid {kind} extension: {relative}")
    if not asset.is_file() or asset.stat().st_size == 0:
        raise PipelineError(f"{label}: missing or empty asset: {relative}")
    if item.get("sha256") != sha256_file(asset):
        raise PipelineError(f"{label}: asset SHA-256 mismatch: {relative}")
    if kind == "motion_sidecar":
        sidecar, _ = _load_object(asset)
        if not _text(sidecar.get("template")):
            raise PipelineError(f"{label}: motion sidecar requires a non-empty template: {relative}")


def _validate_manifest(
    path: Path,
    ep_id: str,
    lane: str,
    script_sha256: str,
    expected_beats: set[tuple[str, int | str]],
) -> dict:
    incoming = path.parent.resolve()
    if not path.is_file():
        raise PipelineError(f"cd1 manifest missing: {path}")
    if not path.resolve().is_relative_to(incoming):
        raise PipelineError("CĐ1 manifest path must stay inside incoming/")
    manifest, manifest_raw = _load_object(path)
    if type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1:
        raise PipelineError("CĐ1 manifest schema_version must be 1")
    if manifest.get("ep_id") != ep_id or manifest.get("lane") != lane:
        raise PipelineError(f"CĐ1 manifest ep_id/lane must match {ep_id}/{lane}")
    if not _text(manifest.get("format")):
        raise PipelineError("CĐ1 manifest requires a non-empty format")
    _validate_approval(manifest)
    if manifest.get("script_sha256") != script_sha256:
        raise PipelineError("CĐ1 manifest script SHA-256 mismatch")

    items = manifest.get("items")
    if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
        raise PipelineError("CĐ1 manifest items must be an array of objects")
    remaining = expected_beats.copy()
    for index, item in enumerate(items):
        label = f"CĐ1 manifest items[{index}]"
        if "beat_id" in item and "beat_index" not in item and _valid_beat_id(item["beat_id"]):
            key = ("beat_id", item["beat_id"])
        elif "beat_id" not in item and type(item.get("beat_index")) is int:
            key = ("beat_index", item["beat_index"])
        else:
            raise PipelineError(f"{label}: expected exactly one valid beat_id or beat_index")
        if key not in remaining:
            raise PipelineError(f"{label}: unexpected or duplicate {key[0]} {key[1]!r}")
        remaining.remove(key)
        _validate_asset(item, incoming, label)
    if remaining:
        raise PipelineError(f"CĐ1 manifest is missing {len(remaining)} beat(s)")
    if path.read_bytes() != manifest_raw:
        raise PipelineError("CĐ1 manifest changed during validation")
    return {"ep_id": ep_id, "lane": lane, "script_sha256": script_sha256,
            "manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
            "beats_checked": len(expected_beats)}


def run_episode(
    ep_id: str, repo_root: Path, runners: dict[str, Runner],
    expected_sha256: str | None = None,
) -> Path:
    episode_dir = repo_root / "work" / ep_id
    script_path = episode_dir / f"{ep_id}_script.json"
    if not script_path.is_file():
        raise PipelineError(f"Missing script.json: {script_path}")
    script, raw = _load_object(script_path)
    lane, beats = _validate_script(script, ep_id)
    sha256 = hashlib.sha256(raw).hexdigest()
    if expected_sha256 is not None and sha256 != expected_sha256:
        raise PipelineError("CĐ0 raw SHA-256 differs from the Hub approval")
    manifest_path = episode_dir / "incoming" / "manifest_cd1.json"
    receipt = _validate_manifest(manifest_path, ep_id, lane, sha256, beats)
    if lane not in runners:
        raise PipelineError(f"unsupported lane / runner missing: {lane}")

    output_dir = repo_root / "infra" / "vps" / "out" / ep_id
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"{ep_id}.mp4"
    with TemporaryDirectory(prefix=".render-", dir=output_dir) as temp_dir:
        staged = Path(temp_dir) / output.name
        runners[lane](script_path, manifest_path, staged)
        if not staged.is_file() or staged.is_symlink() or staged.stat().st_size == 0:
            raise PipelineError(f"runner produced no MP4 for {ep_id}")
        if sha256_file(script_path) != sha256 or sha256_file(manifest_path) != receipt["manifest_sha256"]:
            raise PipelineError("CĐ0 or CĐ1 manifest changed during render")
        for sidecar in staged.parent.iterdir():
            if sidecar != staged and sidecar.is_file() and not sidecar.is_symlink():
                sidecar.replace(output_dir / sidecar.name)
        staged.replace(output)
    return output


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a movie_life episode.")
    parser.add_argument("--ep-id", required=True, help="Episode ID")
    parser.add_argument("--stage", choices=("prepare", "render", "validate-cd1"), default="render")
    parser.add_argument("--expect-sha256")
    args = parser.parse_args(argv)
    if not EP_ID.fullmatch(args.ep_id):
        parser.error("--ep-id must match [A-Za-z0-9][A-Za-z0-9_-]{1,63}")
    try:
        if args.stage != "render":
            script_path = REPO_ROOT / "work" / args.ep_id / f"{args.ep_id}_script.json"
            script, raw = _load_object(script_path)
            lane, beats = _validate_script(script, args.ep_id)
            sha256 = hashlib.sha256(raw).hexdigest()
            if sha256 != args.expect_sha256:
                raise PipelineError("CĐ0 raw SHA-256 differs from the Hub approval")
            if args.stage == "validate-cd1":
                receipt = _validate_manifest(
                    script_path.parent / "incoming" / "manifest_cd1.json",
                    args.ep_id, lane, sha256, beats,
                )
                print(json.dumps(receipt, ensure_ascii=False))
                return 0
            from .pipeline_runner import prepare
            prepare(script_path, lane, sha256)
            return 0
        if args.expect_sha256 is None and render_motion_episode in RUNNERS.values():
            raise PipelineError("Provide --expect-sha256 from Hub sha:<ep_id>")
        output = run_episode(args.ep_id, REPO_ROOT, RUNNERS, args.expect_sha256)
    except Exception as exc:  # Report input and runner failures to the zero-token worker.
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
