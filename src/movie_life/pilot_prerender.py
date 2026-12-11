"""Shared CĐ1 motion-clip pre-renderer and canonical `manifest_cd1.json` packager (#6835).

Implements `docs/pilot_runner_spec.md` (commit 8cac34e):
- Validates `<ep_id>_evidence_sidecar.json` (Template `A` for `ky_an_chau_a`,
  Template `D_HUD` for `wowfacts`) fail-closed against CĐ0 raw bytes SHA-256 and
  optional locked still manifest SHA-256.
- Pre-renders per-beat `motion_clips/beatXX_motion.mp4` (H.264, `yuv420p`,
  `+faststart`, 30fps CFR, exact lane resolution).
- Emits canonical `work/<ep_id>/incoming/manifest_cd1.json` (`schema_version: 1`,
  `beat_index: 0..N-1`, `kind: "motion_clip"`, per-clip `sha256`) and verifies it
  directly against `movie_life.pipeline._validate_manifest()`.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
from concurrent.futures import ProcessPoolExecutor
import json
import os
from pathlib import Path
import tarfile
from typing import Any

from .motion_templates import (
    ALLOWED_HUD_MOTIONS,
    ALLOWED_HUD_SOURCE_MODES,
    DEFAULT_BEAT_CLIP_SEC,
    DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC,
    MAX_HUD_LABEL_CHARS,
    infer_primary_evidence_motion,
    infer_primary_hud_motion,
    probe_video_stream,
    render_d_hud_beat,
    render_evidence_beat,
)
from . import pipeline
from .validate_script_json import sha256_file

SUPPORTED_LANE_TEMPLATES: dict[str, dict[str, Any]] = {
    "ky_an_chau_a": {
        "template": "A",
        "resolution": "1920x1080",
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "default_format": "Template A Bàn Hồ Sơ Điều Tra Động (M-12/M-13)",
    },
    "wowfacts": {
        "template": "D_HUD",
        "resolution": "1080x1920",
        "width": 1080,
        "height": 1920,
        "fps": 30,
        "default_format": "Template D_HUD 9:16 + Flow 3D 30fps CFR (M-12)",
    },
}

MAX_DOC_TITLE_CHARS = 46


class PilotPrerenderError(ValueError):
    """Fail-closed validation or pre-render error for pilot CĐ1 packages."""


def _is_sha256_hex(value: object) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value.lower())


def _extract_from_still_manifest(
    still_manifest: dict[str, Any],
    incoming_dir: Path,
    dest_dir: Path,
) -> dict[str, Path]:
    """Ensure all beat images declared in a still manifest exist in `dest_dir` with matching SHA-256."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    resolved: dict[str, Path] = {}
    for item in still_manifest.get("items") or []:
        fname = str(item.get("file") or "").strip()
        expected_sha = str(item.get("sha256") or "").strip().lower()
        pkg_name = str(item.get("package") or "").strip()
        if not fname:
            continue
        dest = dest_dir / Path(fname).name
        if dest.is_file():
            if expected_sha and sha256_file(dest) != expected_sha:
                raise PilotPrerenderError(
                    f"Existing still {dest.name} SHA-256 mismatch: {sha256_file(dest)} != {expected_sha}"
                )
            resolved[dest.name] = dest
            continue
        if not pkg_name:
            raise PilotPrerenderError(f"Missing still asset {fname} and no package tarball specified")
        pkg_path = incoming_dir / pkg_name
        if not pkg_path.is_file():
            raise PilotPrerenderError(f"Missing still package tarball: {pkg_path}")
        found = False
        with tarfile.open(pkg_path, "r:gz") as tf:
            for mem in tf.getmembers():
                if mem.isfile() and Path(mem.name).name == Path(fname).name:
                    fobj = tf.extractfile(mem)
                    if fobj is None:
                        continue
                    data = fobj.read()
                    actual = hashlib.sha256(data).hexdigest()
                    if expected_sha and actual != expected_sha:
                        raise PilotPrerenderError(
                            f"SHA mismatch extracting {fname} from {pkg_name}: {actual} != {expected_sha}"
                        )
                    dest.write_bytes(data)
                    resolved[dest.name] = dest
                    found = True
                    break
        if not found:
            raise PilotPrerenderError(f"Member {fname} not found in {pkg_path}")
    return resolved


def validate_sidecar(
    script_path: Path,
    sidecar_path: Path,
    *,
    still_manifest_path: Path | None = None,
    assets_dir: Path | None = None,
) -> dict[str, Any]:
    """Validate `<ep_id>_evidence_sidecar.json` against `docs/pilot_runner_spec.md`."""
    if not script_path.is_file():
        raise PilotPrerenderError(f"Missing script.json: {script_path}")
    if not sidecar_path.is_file():
        raise PilotPrerenderError(f"Missing sidecar JSON: {sidecar_path}")

    script_raw = script_path.read_bytes()
    script_sha = hashlib.sha256(script_raw).hexdigest()
    script = json.loads(script_raw.decode("utf-8"))
    ep_id = str(script.get("ep_id") or "").strip()
    if not ep_id:
        raise PilotPrerenderError("script.json missing ep_id")

    # Validate script against pipeline M-11 & lane rules
    lane, _ = pipeline._validate_script(script, ep_id)
    if lane not in SUPPORTED_LANE_TEMPLATES:
        raise PilotPrerenderError(f"Unsupported pilot lane: {lane!r}")
    lane_cfg = SUPPORTED_LANE_TEMPLATES[lane]

    sidecar_raw = sidecar_path.read_bytes()
    sidecar_sha = hashlib.sha256(sidecar_raw).hexdigest()
    sidecar = json.loads(sidecar_raw.decode("utf-8"))
    if not isinstance(sidecar, dict):
        raise PilotPrerenderError("Sidecar JSON must be an object")

    if type(sidecar.get("schema_version")) is not int or sidecar["schema_version"] != 1:
        raise PilotPrerenderError("Sidecar schema_version must be integer 1")
    if sidecar.get("ep_id") != ep_id:
        raise PilotPrerenderError(f"Sidecar ep_id {sidecar.get('ep_id')!r} != script ep_id {ep_id!r}")
    if sidecar.get("lane") != lane:
        raise PilotPrerenderError(f"Sidecar lane {sidecar.get('lane')!r} != expected {lane!r}")
    if sidecar.get("template") != lane_cfg["template"]:
        raise PilotPrerenderError(
            f"Sidecar template {sidecar.get('template')!r} != expected {lane_cfg['template']!r} for lane {lane}"
        )
    if sidecar.get("script_sha256") != script_sha:
        raise PilotPrerenderError(
            f"Sidecar script_sha256 mismatch: {sidecar.get('script_sha256')} != {script_sha}"
        )
    if sidecar.get("resolution") != lane_cfg["resolution"]:
        raise PilotPrerenderError(
            f"Sidecar resolution {sidecar.get('resolution')!r} != expected {lane_cfg['resolution']!r}"
        )
    if type(sidecar.get("fps")) is not int or sidecar["fps"] != lane_cfg["fps"]:
        raise PilotPrerenderError(f"Sidecar fps must be {lane_cfg['fps']}")

    still_sha_declared = str(sidecar.get("cd1_still_manifest_sha256") or "").strip().lower()
    if not _is_sha256_hex(still_sha_declared):
        raise PilotPrerenderError("Sidecar cd1_still_manifest_sha256 must be a 64-char hex SHA-256")
    if still_manifest_path is not None:
        if not still_manifest_path.is_file():
            raise PilotPrerenderError(f"Missing still manifest: {still_manifest_path}")
        actual_still_sha = sha256_file(still_manifest_path)
        if actual_still_sha != still_sha_declared:
            raise PilotPrerenderError(
                f"cd1_still_manifest_sha256 mismatch: {actual_still_sha} != {still_sha_declared}"
            )

    script_beats = script.get("beats") or []
    sc_beats = sidecar.get("beats")
    if not isinstance(sc_beats, list) or len(sc_beats) != len(script_beats):
        raise PilotPrerenderError(
            f"Sidecar beats count ({len(sc_beats) if isinstance(sc_beats, list) else 'invalid'}) "
            f"must match script beats count ({len(script_beats)})"
        )

    sc_by_beat: dict[int, dict[str, Any]] = {}
    for idx, entry in enumerate(sc_beats):
        if not isinstance(entry, dict):
            raise PilotPrerenderError(f"Sidecar beats[{idx}] must be an object")
        b_no = entry.get("beat")
        if type(b_no) is not int or b_no < 1 or b_no > len(script_beats):
            raise PilotPrerenderError(f"Sidecar beats[{idx}].beat invalid: {b_no!r}")
        if b_no in sc_by_beat:
            raise PilotPrerenderError(f"Duplicate beat {b_no} in sidecar")
        sc_by_beat[b_no] = entry

        if lane == "ky_an_chau_a":
            ev = entry.get("evidence")
            if not isinstance(ev, dict):
                raise PilotPrerenderError(f"Beat {b_no}: missing 'evidence' object for ky_an_chau_a")
            for req in ("doc_image", "doc_image_sha256", "doc_source", "doc_title", "primary_motion"):
                if not isinstance(ev.get(req), str) or not ev[req].strip():
                    raise PilotPrerenderError(f"Beat {b_no}: evidence.{req} must be a non-empty string")
            if not _is_sha256_hex(ev["doc_image_sha256"]):
                raise PilotPrerenderError(f"Beat {b_no}: evidence.doc_image_sha256 must be 64-hex")
            if len(ev["doc_title"].strip()) > MAX_DOC_TITLE_CHARS:
                raise PilotPrerenderError(
                    f"Beat {b_no}: evidence.doc_title exceeds {MAX_DOC_TITLE_CHARS} chars ({len(ev['doc_title'].strip())})"
                )
            pm = infer_primary_evidence_motion(ev)
            if pm == "auto":
                raise PilotPrerenderError(f"Beat {b_no}: evidence.primary_motion must be explicit (highlight|red_string|slide_in)")
            if pm == "highlight" and not str(ev.get("highlight_text") or "").strip():
                raise PilotPrerenderError(f"Beat {b_no}: highlight_text required when primary_motion='highlight'")
            if pm == "red_string":
                pins = ev.get("pins") or []
                links = ev.get("links") or []
                if len(pins) < 2 or len(links) < 1:
                    raise PilotPrerenderError(f"Beat {b_no}: red_string requires >=2 pins and >=1 links")
            if assets_dir is not None:
                img_p = assets_dir / Path(ev["doc_image"]).name
                if not img_p.is_file():
                    raise PilotPrerenderError(f"Beat {b_no}: missing doc_image {img_p}")
                if sha256_file(img_p) != ev["doc_image_sha256"].lower():
                    raise PilotPrerenderError(f"Beat {b_no}: doc_image SHA-256 mismatch for {img_p.name}")
        else:
            hud = entry.get("hud")
            if not isinstance(hud, dict):
                raise PilotPrerenderError(f"Beat {b_no}: missing 'hud' object for wowfacts")
            sm = str(hud.get("source_mode") or "").strip()
            if sm not in ALLOWED_HUD_SOURCE_MODES:
                raise PilotPrerenderError(f"Beat {b_no}: invalid hud.source_mode {sm!r}")
            pm = infer_primary_hud_motion(hud)
            if pm not in ALLOWED_HUD_MOTIONS:
                raise PilotPrerenderError(f"Beat {b_no}: invalid hud.primary_motion {pm!r}")
            if sm == "still_to_hud_motion" and pm == "flow_passthrough":
                raise PilotPrerenderError(f"Beat {b_no}: still_to_hud_motion cannot use flow_passthrough")
            lbl = str(hud.get("hud_label") or "").strip()
            if not lbl or len(lbl) > MAX_HUD_LABEL_CHARS:
                raise PilotPrerenderError(f"Beat {b_no}: hud_label required and <= {MAX_HUD_LABEL_CHARS} chars")
            if not str(hud.get("source_asset") or "").strip():
                raise PilotPrerenderError(f"Beat {b_no}: hud.source_asset required")
            asset_sha = str(hud.get("source_asset_sha256") or "").strip().lower()
            if not _is_sha256_hex(asset_sha):
                raise PilotPrerenderError(f"Beat {b_no}: hud.source_asset_sha256 must be 64-hex")
            if assets_dir is not None:
                ap = assets_dir / hud["source_asset"]
                if not ap.is_file():
                    ap = assets_dir / Path(hud["source_asset"]).name
                if not ap.is_file():
                    raise PilotPrerenderError(f"Beat {b_no}: missing source_asset {hud['source_asset']}")
                if sha256_file(ap) != asset_sha:
                    raise PilotPrerenderError(f"Beat {b_no}: source_asset SHA-256 mismatch for {ap.name}")

    return {
        "valid": True,
        "ep_id": ep_id,
        "lane": lane,
        "template": lane_cfg["template"],
        "resolution": lane_cfg["resolution"],
        "width": lane_cfg["width"],
        "height": lane_cfg["height"],
        "fps": lane_cfg["fps"],
        "beats_count": len(script_beats),
        "script_sha256": script_sha,
        "sidecar_sha256": sidecar_sha,
        "cd1_still_manifest_sha256": still_sha_declared,
        "script": script,
        "sidecar": sidecar,
        "sidecar_by_beat": sc_by_beat,
    }



def _pilot_render_workers(default: int = 2) -> int:
    raw = os.environ.get("MOVIE_LIFE_RENDER_WORKERS", str(default)).strip()
    try:
        return max(1, min(4, int(raw)))
    except ValueError:
        return default


def _render_single_pilot_beat(job: dict[str, Any]) -> tuple[int, dict[str, Any], dict[str, Any]]:
    idx = int(job["idx"])
    beat_no = idx + 1
    lane = job["lane"]
    clip_rel = Path(job["clip_rel"])
    clip_abs = Path(job["clip_abs"])
    assets_dir = Path(job["assets_dir"])
    width = int(job["width"])
    height = int(job["height"])
    fps = int(job["fps"])

    if lane == "ky_an_chau_a":
        rep = render_evidence_beat(
            job["ev"],
            clip_abs,
            beat_text=job["beat_text"],
            beat_start_sec=float(job["b_start"]),
            duration_sec=float(job["clip_dur"]),
            images_dir=assets_dir,
            stt_words=job["stt_words"],
            width=width,
            height=height,
            fps=fps,
            max_drift_sec=float(job["max_drift_sec"]),
            fail_on_sync_gate=bool(job["fail_on_sync_gate"]),
        )
    else:
        rep = render_d_hud_beat(
            job["hud"],
            clip_abs,
            beat_text=job["beat_text"],
            duration_sec=float(job["clip_dur"]),
            assets_dir=assets_dir,
            width=width,
            height=height,
            fps=fps,
            crf=int(job["crf"]),
            preset=str(job["preset"]),
        )

    stream = probe_video_stream(clip_abs)
    if stream["codec_name"] != "h264":
        raise PilotPrerenderError(f"{clip_rel}: expected h264, got {stream['codec_name']}")
    if stream["pix_fmt"] != "yuv420p":
        raise PilotPrerenderError(f"{clip_rel}: expected yuv420p, got {stream['pix_fmt']}")
    if stream["r_frame_rate"] != f"{fps}/1":
        raise PilotPrerenderError(f"{clip_rel}: expected {fps}/1 CFR, got {stream['r_frame_rate']}")
    if stream["width"] != width or stream["height"] != height:
        raise PilotPrerenderError(
            f"{clip_rel}: expected {width}x{height}, got {stream['width']}x{stream['height']}"
        )

    clip_sha = sha256_file(clip_abs)
    item_entry: dict[str, Any] = {
        "kind": "motion_clip",
        "clip": clip_rel.as_posix(),
        "sha256": clip_sha,
    }
    if job["has_beat_id"]:
        item_entry["beat_id"] = job["beat_id_val"]
    else:
        item_entry["beat_index"] = idx

    report_entry = {
        "beat": beat_no,
        "clip": clip_rel.as_posix(),
        "sha256": clip_sha,
        "resolution": f"{stream['width']}x{stream['height']}",
        "r_frame_rate": stream["r_frame_rate"],
        "pix_fmt": stream["pix_fmt"],
        "duration_sec": stream["duration_sec"],
        "has_audio": stream["has_audio"],
        "primary_motion": rep.get("primary_motion"),
    }
    return idx, item_entry, report_entry


def prerender_pilot_package(
    script_path: Path,
    sidecar_path: Path,
    out_incoming_dir: Path,
    *,
    assets_dir: Path,
    still_manifest_path: Path | None = None,
    beat_timings_path: Path | None = None,
    stt_json_path: Path | None = None,
    approved_by: str = "agy",
    approval_task_id: int = 6835,
    approved_at: str | None = None,
    format_name: str | None = None,
    clip_sec_override: float | None = None,
    max_drift_sec: float = DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC,
    fail_on_sync_gate: bool = False,
    crf: int = 19,
    preset: str = "veryfast",
) -> dict[str, Any]:
    """Pre-render `motion_clips/beatXX_motion.mp4` for all beats and write canonical `manifest_cd1.json`."""
    # Extract locked stills from tarballs if still_manifest is provided and images aren't unpacked yet
    if still_manifest_path is not None and still_manifest_path.is_file():
        still_data = json.loads(still_manifest_path.read_text(encoding="utf-8"))
        if still_data.get("items") and any(it.get("package") for it in still_data["items"]):
            _extract_from_still_manifest(still_data, still_manifest_path.parent, assets_dir)

    validated = validate_sidecar(
        script_path,
        sidecar_path,
        still_manifest_path=still_manifest_path,
        assets_dir=assets_dir,
    )
    ep_id = validated["ep_id"]
    lane = validated["lane"]
    width = validated["width"]
    height = validated["height"]
    fps = validated["fps"]
    script = validated["script"]
    sc_by_beat = validated["sidecar_by_beat"]
    script_beats = script["beats"]

    timings_by_beat: dict[int, dict[str, Any]] = {}
    if beat_timings_path is not None and beat_timings_path.is_file():
        raw_t = json.loads(beat_timings_path.read_text(encoding="utf-8"))
        entries = raw_t.get("timings") if isinstance(raw_t, dict) else raw_t
        for idx, t in enumerate(entries or [], start=1):
            b_no = int(t.get("beat", idx))
            timings_by_beat[b_no] = t

    stt_words: list[dict[str, Any]] | None = None
    if stt_json_path is not None and stt_json_path.is_file():
        raw_s = json.loads(stt_json_path.read_text(encoding="utf-8"))
        stt_words = raw_s.get("words") if isinstance(raw_s, dict) else raw_s

    out_incoming_dir.mkdir(parents=True, exist_ok=True)
    clips_dir = out_incoming_dir / "motion_clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    beat_jobs: list[dict[str, Any]] = []
    for idx, beat in enumerate(script_beats):
        beat_no = idx + 1
        sc_entry = sc_by_beat[beat_no]
        t_info = timings_by_beat.get(beat_no)
        if t_info:
            b_start = float(t_info.get("start_sec", 0.0))
            b_dur_nominal = float(t_info.get("duration_sec", DEFAULT_BEAT_CLIP_SEC))
        else:
            b_start = float(beat.get("start_sec", beat.get("t_start", 0.0)))
            b_end = float(beat.get("end_sec", beat.get("t_end", b_start + DEFAULT_BEAT_CLIP_SEC)))
            b_dur_nominal = max(1.5, b_end - b_start)

        clip_rel = Path("motion_clips") / f"beat{beat_no:02d}_motion.mp4"
        clip_abs = out_incoming_dir / clip_rel
        beat_text = str(beat.get("narration_display") or beat.get("text") or "").strip()

        if lane == "ky_an_chau_a":
            ev = sc_entry["evidence"]
            clip_dur = (
                float(clip_sec_override)
                if clip_sec_override is not None
                else float(ev.get("clip_duration_sec") or min(b_dur_nominal, 2.5))
            )
        else:
            hud = sc_entry["hud"]
            clip_dur = (
                float(clip_sec_override)
                if clip_sec_override is not None
                else float(hud.get("clip_duration_sec") or b_dur_nominal)
            )

        beat_jobs.append(
            {
                "idx": idx,
                "lane": lane,
                "clip_rel": clip_rel.as_posix(),
                "clip_abs": str(clip_abs),
                "assets_dir": str(assets_dir),
                "width": width,
                "height": height,
                "fps": fps,
                "beat_text": beat_text,
                "b_start": b_start,
                "clip_dur": clip_dur,
                "ev": sc_entry.get("evidence"),
                "hud": sc_entry.get("hud"),
                "stt_words": stt_words,
                "max_drift_sec": max_drift_sec,
                "fail_on_sync_gate": fail_on_sync_gate,
                "crf": crf,
                "preset": preset,
                "has_beat_id": ("id" in beat or "beat_id" in beat),
                "beat_id_val": beat.get("id", beat.get("beat_id")),
            }
        )

    workers = _pilot_render_workers(default=2)
    if workers > 1 and len(beat_jobs) > 1:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rendered = sorted(pool.map(_render_single_pilot_beat, beat_jobs), key=lambda r: r[0])
    else:
        rendered = [_render_single_pilot_beat(j) for j in beat_jobs]

    manifest_items = [item for _, item, _ in rendered]
    clip_reports = [rep for _, _, rep in rendered]

    # Confirm M-01: CĐ0 raw bytes untouched
    if sha256_file(script_path) != validated["script_sha256"]:
        raise PilotPrerenderError("M-01 violation: script.json SHA-256 changed during pre-render")

    ts = approved_at or datetime.now(timezone.utc).isoformat()
    manifest_payload = {
        "schema_version": 1,
        "ep_id": ep_id,
        "script_sha256": validated["script_sha256"],
        "lane": lane,
        "format": format_name or SUPPORTED_LANE_TEMPLATES[lane]["default_format"],
        "status": "approved",
        "approved_by": approved_by,
        "approved_at": ts,
        "approval_task_id": int(approval_task_id),
        "sidecar_sha256": validated["sidecar_sha256"],
        "cd1_still_manifest_sha256": validated["cd1_still_manifest_sha256"],
        "items": manifest_items,
    }
    manifest_path = out_incoming_dir / "manifest_cd1.json"
    manifest_path.write_text(json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # Self-verify generated manifest_cd1.json with pipeline fail-closed validator
    _, expected_beats = pipeline._validate_script(script, ep_id)
    pipeline._validate_manifest(manifest_path, ep_id, lane, validated["script_sha256"], expected_beats)

    return {
        "ok": True,
        "ep_id": ep_id,
        "lane": lane,
        "template": validated["template"],
        "clips_rendered": len(clip_reports),
        "script_sha256": validated["script_sha256"],
        "sidecar_sha256": validated["sidecar_sha256"],
        "manifest_cd1_path": str(manifest_path),
        "manifest_cd1_sha256": sha256_file(manifest_path),
        "clips": clip_reports,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Shared pilot CĐ1 motion-clip pre-renderer & canonical manifest_cd1.json packager"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate <ep_id>_evidence_sidecar.json without rendering")
    p_val.add_argument("--script-json", type=Path, required=True)
    p_val.add_argument("--sidecar-json", type=Path, required=True)
    p_val.add_argument("--still-manifest", type=Path, default=None)
    p_val.add_argument("--assets-dir", type=Path, default=None)

    p_bld = sub.add_parser("build", help="Pre-render motion_clips/beatXX_motion.mp4 and emit canonical manifest_cd1.json")
    p_bld.add_argument("--script-json", type=Path, required=True)
    p_bld.add_argument("--sidecar-json", type=Path, required=True)
    p_bld.add_argument("--out-incoming-dir", type=Path, required=True)
    p_bld.add_argument("--assets-dir", type=Path, required=True)
    p_bld.add_argument("--still-manifest", type=Path, default=None)
    p_bld.add_argument("--beat-timings", type=Path, default=None)
    p_bld.add_argument("--stt-json", type=Path, default=None)
    p_bld.add_argument("--approved-by", choices=("editor", "techlead", "agy"), default="agy")
    p_bld.add_argument("--approval-task-id", type=int, required=True)
    p_bld.add_argument("--approved-at", default=None)
    p_bld.add_argument("--format", dest="format_name", default=None)
    p_bld.add_argument("--clip-sec", type=float, default=None)
    p_bld.add_argument("--max-drift-sec", type=float, default=DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC)
    p_bld.add_argument("--fail-on-sync-gate", action="store_true")
    p_bld.add_argument("--crf", type=int, default=19)
    p_bld.add_argument("--preset", default="veryfast")

    args = parser.parse_args(argv)
    if args.cmd == "validate":
        res = validate_sidecar(
            args.script_json,
            args.sidecar_json,
            still_manifest_path=args.still_manifest,
            assets_dir=args.assets_dir,
        )
        summary = {k: v for k, v in res.items() if k not in ("script", "sidecar", "sidecar_by_beat")}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    res = prerender_pilot_package(
        args.script_json,
        args.sidecar_json,
        args.out_incoming_dir,
        assets_dir=args.assets_dir,
        still_manifest_path=args.still_manifest,
        beat_timings_path=args.beat_timings,
        stt_json_path=args.stt_json,
        approved_by=args.approved_by,
        approval_task_id=args.approval_task_id,
        approved_at=args.approved_at,
        format_name=args.format_name,
        clip_sec_override=args.clip_sec,
        max_drift_sec=args.max_drift_sec,
        fail_on_sync_gate=args.fail_on_sync_gate,
        crf=args.crf,
        preset=args.preset,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
