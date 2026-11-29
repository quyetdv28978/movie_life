"""Write rendered segments as individual audio files plus a manifest.

Unlike `assemble`, which flattens the rendered pieces onto one timeline, this keeps each piece
separate so it can be re-imported into an editor. The `manifest.json` is the source of truth
for placing each file back at its original offset.
"""

from __future__ import annotations

import json
from pathlib import Path

from pydub import AudioSegment

from .assemble import Rendered
from .models import Segment


def export_chunks(
    rendered: Rendered,
    out_dir: str | Path,
    *,
    backend_name: str,
    voice: str | None,
    chunk_by: str,
    chunk_audio: str,
) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    entries = []
    for i, (seg, audio) in enumerate(rendered, start=1):
        name = f"{i:04d}_{seg.start_ms:07d}ms.wav"
        audio.export(out_dir / name, format="wav")
        entries.append({
            "file": name,
            "index": i,
            "start_ms": seg.start_ms,
            "end_ms": seg.end_ms,
            "duration_ms": seg.duration_ms,
            "audio_ms": len(audio),
            "text": seg.text,
        })

    manifest = {
        "backend": backend_name,
        "voice": voice,
        "chunk_by": chunk_by,
        "chunk_audio": chunk_audio,
        "chunks": entries,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return out_dir


def update_chunks(
    rendered: list[tuple[int, Segment, AudioSegment]],
    out_dir: str | Path,
) -> Path:
    """Surgically replace chunks by index in an existing chunks dir (`--only` re-synthesis).

    Each chunk's audio is rewritten under its existing manifest filename (the name encodes the
    original offset, but the manifest is the source of truth for placement) and its entry's
    timings, `audio_ms`, and `text` are refreshed; every other entry is untouched.
    """
    out_dir = Path(out_dir)
    manifest_path = out_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    by_index = {c["index"]: c for c in manifest.get("chunks") or []}

    for index, seg, audio in rendered:
        entry = by_index.get(index)
        if entry is None:
            raise ValueError(f"chunk index {index} not present in {manifest_path}")
        audio.export(out_dir / entry["file"], format="wav")
        entry.update(
            start_ms=seg.start_ms,
            end_ms=seg.end_ms,
            duration_ms=seg.duration_ms,
            audio_ms=len(audio),
            text=seg.text,
        )

    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return out_dir

