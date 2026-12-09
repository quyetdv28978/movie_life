"""Scene -> asset/still manifest validator for movie_life (hub task #5623, M-10).

A scene manifest is the JSON that pairs every scene of an episode with
the reference asset / still that illustrates it, so CĐ1 (editor) and CĐ4
(render) can never drift apart: a scene with no still, a still with no
provenance, or two scenes sharing one id all fail loudly here, before
any render starts.

Schema (``templates/scene_manifest.example.json``)::

    {
      "episode_id": "an_xua_tap1",
      "version": "1.0.0",
      "scenes": [
        {
          "scene_id": 1,
          "beat": 1,
          "ref_group": "NV",
          "asset": "ref_media/nv_tran_quoc_chan.png",
          "still": "ref_media/still_01.png"
        }
      ]
    }

* ``scene_id`` (int, required, unique): the scene number, ``1..N``.
* ``beat`` (int, optional): the script beat this scene illustrates.
* ``ref_group`` (optional): one of the six M-10 reference groups —
  ``NV`` (nhân vật), ``SP`` (sản phẩm), ``TP`` (tác phẩm), ``BC`` (bối
  cảnh), ``ĐC`` (địa danh), ``LG`` (logo). The groups are classification
  labels inside the manifest, not tools.
* ``asset`` / ``still`` (at least one required): relative paths to the
  media files. Paths resolve against ``base_dir`` (default: the
  manifest file's directory); if a path is not found there, the
  validator also tries ``base_dir / "ref_media" / <basename>``, matching
  the M-10 layout ``work/<ep_id>/incoming/ref_media/``.
* Provenance (M-10): every ``asset`` must carry a ``.provenance.json``
  file — either a sibling ``<asset>.provenance.json`` next to the file
  (the canonical form written by ``yt_editor_clip`` mode
  ``download_free``) or an entry for the asset inside a
  ``ref_media/.provenance.json`` index. A still only needs to exist;
  no provenance is required for stills (they are usually frames cut
  from the episode itself, not downloaded reference media).

CLI (exit code != 0 when any error is found)::

    python -m movie_life.scene_manifest manifest.json
    python -m movie_life.scene_manifest manifest.json --base-dir work/ep1/incoming
    python -m movie_life.scene_manifest manifest.json --report report.json

Stdlib only, mirroring ``validate_script_json.py``.
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MANIFEST_VERSION = "1.0.0"

#: The six M-10 reference groups (classification labels only, not tools).
VALID_REF_GROUPS = ("NV", "SP", "TP", "BC", "ĐC", "LG")

#: Where a manifest-level provenance index lives, relative to base_dir.
PROVENANCE_INDEX = Path("ref_media") / ".provenance.json"


@dataclass
class SceneManifestReport:
    """Validation outcome: ``ok`` is False when ``errors`` is non-empty."""

    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    scenes_checked: int = 0
    assets_checked: int = 0
    episode_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "validator": "scene_manifest",
            "version": MANIFEST_VERSION,
            "ok": self.ok,
            "episode_id": self.episode_id,
            "scenes_checked": self.scenes_checked,
            "assets_checked": self.assets_checked,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", str(text).strip())


def _resolve_asset(rel: str, base_dir: Path) -> Path | None:
    """Resolve a manifest asset path: ``base_dir/<rel>`` first, then
    ``base_dir/ref_media/<basename>`` (the M-10 incoming layout)."""
    direct = base_dir / rel
    if direct.is_file():
        return direct
    fallback = base_dir / "ref_media" / Path(rel).name
    if fallback.is_file():
        return fallback
    return None


def _load_provenance_index(base_dir: Path) -> set[str]:
    """Read ``ref_media/.provenance.json`` (if present) and return the set
    of asset names/paths it covers. Accepts a list of entries or a dict
    keyed by asset path; each entry may be a string or a dict with a
    ``file`` / ``asset`` / ``path`` key. Returns an empty set when the
    index is missing or unparseable (a warning is added by the caller)."""
    index_path = base_dir / PROVENANCE_INDEX
    if not index_path.is_file():
        return set()
    try:
        raw = json.loads(index_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return set()
    covered: set[str] = set()
    entries = raw if isinstance(raw, list) else raw.values() if isinstance(raw, dict) else []
    for entry in entries:
        if isinstance(entry, str):
            covered.add(_norm(entry))
        elif isinstance(entry, dict):
            for key in ("file", "asset", "path", "name"):
                if entry.get(key):
                    covered.add(_norm(str(entry[key])))
    return covered


def _has_provenance(asset_path: Path, rel: str, index_covered: set[str]) -> bool:
    """True when the asset has a sibling ``<asset>.provenance.json`` or
    is listed in the manifest-level provenance index."""
    sibling = asset_path.parent / (asset_path.name + ".provenance.json")
    if sibling.is_file():
        return True
    name = _norm(Path(rel).name)
    return name in index_covered or _norm(rel) in index_covered


def validate_scene_manifest(
    manifest: dict[str, Any],
    base_dir: Path | None = None,
) -> SceneManifestReport:
    """Validate a parsed scene manifest dict. ``base_dir`` is the directory
    asset paths resolve against (default: current working directory)."""
    report = SceneManifestReport(ok=False)
    if not isinstance(manifest, dict):
        report.errors.append("manifest phải là một JSON object, không phải " + type(manifest).__name__)
        return report
    report.episode_id = manifest.get("episode_id")
    scenes = manifest.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        report.errors.append("manifest thiếu danh sách 'scenes' (phải là list không rỗng)")
        return report

    base = Path(base_dir) if base_dir is not None else Path.cwd()
    index_covered = _load_provenance_index(base)
    index_path = base / PROVENANCE_INDEX
    if index_path.is_file() and not index_covered:
        report.warnings.append(
            f"không đọc được mục nào trong {PROVENANCE_INDEX} (file rỗng/sai định dạng) — kiểm tra provenance theo file lẻ"
        )

    seen_ids: dict[int, int] = {}  # scene_id -> first scene index
    for idx, scene in enumerate(scenes):
        label = f"scene[{idx}]"
        if not isinstance(scene, dict):
            report.errors.append(f"{label}: mỗi scene phải là một object")
            continue
        sid = scene.get("scene_id")
        if isinstance(sid, bool) or not isinstance(sid, int):
            report.errors.append(f"{label}: thiếu 'scene_id' (số nguyên)")
            continue
        label = f"cảnh {sid}"
        report.scenes_checked += 1
        if sid in seen_ids:
            report.errors.append(
                f"{label}: trùng scene_id với scene[{seen_ids[sid]}] — mỗi cảnh chỉ có một id"
            )
        else:
            seen_ids[sid] = idx
        if sid < 1:
            report.errors.append(f"{label}: scene_id phải >= 1")
        beat = scene.get("beat")
        if beat is not None and (isinstance(beat, bool) or not isinstance(beat, int) or beat < 1):
            report.errors.append(f"{label}: 'beat' phải là số nguyên >= 1")
        ref_group = scene.get("ref_group")
        if ref_group is not None:
            if _norm(str(ref_group)) not in VALID_REF_GROUPS:
                report.errors.append(
                    f"{label}: 'ref_group' {ref_group!r} không hợp lệ — phải là một trong {list(VALID_REF_GROUPS)}"
                )
        else:
            report.warnings.append(f"{label}: thiếu 'ref_group' (nhãn phân loại NV/SP/TP/BC/ĐC/LG)")
        asset = scene.get("asset")
        still = scene.get("still")
        if not asset and not still:
            report.errors.append(f"{label}: thiếu cả 'asset' lẫn 'still' — mỗi cảnh phải ghép với ít nhất một file")
            continue
        for key, value in (("asset", asset), ("still", still)):
            if not value:
                continue
            rel = _norm(str(value))
            resolved = _resolve_asset(rel, base)
            if resolved is None:
                report.errors.append(f"{label}: thiếu file {key} {rel!r} (không tìm thấy trong {base})")
                continue
            report.assets_checked += 1
            if key == "asset" and not _has_provenance(resolved, rel, index_covered):
                report.errors.append(
                    f"{label}: thiếu provenance cho asset {rel!r} "
                    f"(cần {resolved.name}.provenance.json cạnh file hoặc mục trong {PROVENANCE_INDEX})"
                )

    ids = sorted(seen_ids)
    if ids and ids != list(range(1, len(ids) + 1)):
        report.warnings.append(
            f"scene_id không liên tục 1..{len(ids)} (đang có {ids}) — kiểm tra có cảnh bị sót số không"
        )
    report.ok = not report.errors
    return report


def load_manifest(path: Path) -> dict[str, Any]:
    """Load a manifest JSON file (raises on syntax error / wrong type)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"manifest {path} phải là một JSON object")
    return raw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a scene -> asset/still manifest (M-10, #5623)."
    )
    parser.add_argument("manifest", type=Path, help="đường dẫn file manifest JSON")
    parser.add_argument(
        "--base-dir",
        type=Path,
        default=None,
        help="thư mục gốc để giải quyết đường dẫn asset (mặc định: thư mục chứa manifest)",
    )
    parser.add_argument("--report", type=Path, default=None, help="ghi báo cáo JSON ra file này")
    args = parser.parse_args(argv)
    try:
        manifest = load_manifest(args.manifest)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"FAIL: không đọc được manifest {args.manifest}: {exc}", file=sys.stderr)
        return 2
    base = args.base_dir or args.manifest.parent
    report = validate_scene_manifest(manifest, base_dir=base)
    if args.report:
        args.report.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    for err in report.errors:
        print(f"ERROR: {err}")
    for warn in report.warnings:
        print(f"WARN: {warn}")
    print(
        f"{'PASS' if report.ok else 'FAIL'}: {report.scenes_checked} cảnh, "
        f"{report.assets_checked} file, {len(report.errors)} lỗi, {len(report.warnings)} cảnh báo"
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
