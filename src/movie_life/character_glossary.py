"""Character glossary validator for movie_life (hub task #5623, extends M-09).

M-09 already keeps ``proper_names_for_pronunciation_glossary`` in every
script JSON (name + ``tts`` pronunciation for TTS). This module extends
it into a *character table* used across episodes (CĐ0): each character
has one canonical name, one form of address (xưng hô) and one fixed
voice (giọng, M-11 — one voice per channel), plus optional aliases and
known-wrong forms left over from renames.

Schema (``templates/character_glossary.example.json``)::

    {
      "episode_id": "an_xua_tap1",
      "version": "1.0.0",
      "characters": [
        {
          "name": "Trần Quốc Chẩn",
          "address": "chàng",
          "voice": "huu_dat",
          "aliases": ["Quốc Chẩn", "Huệ Vũ đại vương"],
          "wrong_forms": ["Quốc Chấn"],
          "type": "nhân vật"
        }
      ]
    }

Checks (all deterministic, stdlib only):

1. ``validate_character_glossary`` — one table: every entry has a
   non-empty ``name`` / ``address`` / ``voice``; canonical names are
   unique (NFC + casefold); no alias collides with another character's
   canonical name or alias; a voice outside the M-11 matrix only warns
   (new voices are added by a TechLead decision, not by this validator).
2. ``validate_glossary_across_episodes`` — cross-episode (CĐ0): the same
   canonical name must keep the same ``address`` and ``voice`` in every
   episode; a mismatch names the episodes and the differing field.
3. ``check_script_character_usage`` — one episode's script against its
   table: every M-09 entry of type ``"nhân vật"`` must have a character
   table entry (missing = error naming the character); every
   ``wrong_forms`` string found in a beat's narration is an error
   naming the beat, the character and the expected canonical name;
   characters never mentioned in the episode are warned about (stale
   table or missing scene).

CLI (exit code != 0 when any error is found)::

    python -m movie_life.character_glossary glossary.json
    python -m movie_life.character_glossary glossary.json --script script.json
    python -m movie_life.character_glossary glossary.json --episodes-dir glossaries/
    python -m movie_life.character_glossary glossary.json --report report.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

GLOSSARY_VERSION = "1.0.0"

#: Fixed voices from the M-11 matrix (one voice per Vietnamese channel,
#: plus the English Kokoro voice). A voice outside this set only warns.
KNOWN_VOICES = frozenset(
    {
        "huu_dat",  # Dấu Vết Xưa + Một Ý Đổi Đời (KorvaTTS Hữu Đạt)
        "Thanh Bình",  # Kỳ Án Châu Á (VieNeu v3 Turbo)
        "Ngọc Linh",  # Kỳ Án Châu Á backup (VieNeu v3 Turbo)
        "tiendat",  # Bóng Đá Việt (đã ngừng) + Que Văn Phòng (ZeroTTS Tiến Đạt)
        "quangminh",  # Địa Kinh Tế (ZeroTTS Quang Minh)
        "giahuy",  # Quy Mô Vũ Trụ + Hồ Sơ Dị Vật (ZeroTTS Gia Huy)
        "Hải Đăng",  # Mổ Xẻ Thiết Bị + WowFacts (VieNeu v3 Turbo)
        "Mỹ Duyên",  # WowFacts backup (VieNeu v3 Turbo)
        "Kokoro-82M",  # English channels (The Nameless Dead, The Origin Plate)
    }
)

REQUIRED_FIELDS = ("name", "address", "voice")


@dataclass
class CharacterGlossaryReport:
    """Validation outcome: ``ok`` is False when ``errors`` is non-empty."""

    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    characters_checked: int = 0
    characters_mentioned: list[str] = field(default_factory=list)
    episode_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "validator": "character_glossary",
            "version": GLOSSARY_VERSION,
            "ok": self.ok,
            "episode_id": self.episode_id,
            "characters_checked": self.characters_checked,
            "characters_mentioned": self.characters_mentioned,
            "errors": self.errors,
            "warnings": self.warnings,
        }


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", str(text).strip())


def _key(text: str) -> str:
    """Case-insensitive comparison key for Vietnamese names."""
    return _norm(text).casefold()


def _as_entries(data: Any) -> list[dict[str, Any]] | None:
    """Accept a bare list, or a dict with a ``characters`` / ``entries`` /
    ``glossary`` list. Returns None when the shape is unusable."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for field_name in ("characters", "entries", "glossary"):
            if isinstance(data.get(field_name), list):
                return data[field_name]
    return None


def validate_character_glossary(
    entries: list[dict[str, Any]],
    episode_id: str | None = None,
) -> CharacterGlossaryReport:
    """Validate one character table (structural checks only)."""
    report = CharacterGlossaryReport(ok=False, episode_id=episode_id)
    if not isinstance(entries, list) or not entries:
        report.errors.append("bảng nhân vật phải là list không rỗng")
        return report
    canonical: dict[str, str] = {}  # key -> display name
    alias_owner: dict[str, str] = {}  # alias key -> character display name
    for idx, entry in enumerate(entries):
        label = f"nhân vật[{idx}]"
        if not isinstance(entry, dict):
            report.errors.append(f"{label}: mỗi nhân vật phải là một object")
            continue
        name = _norm(str(entry.get("name") or ""))
        if name:
            label = f"nhân vật '{name}'"
        report.characters_checked += 1
        for req in REQUIRED_FIELDS:
            if not _norm(str(entry.get(req) or "")):
                report.errors.append(f"{label}: thiếu trường bắt buộc '{req}'")
        if not name:
            continue
        key = _key(name)
        if key in canonical:
            report.errors.append(
                f"{label}: trùng tên chuẩn với nhân vật '{canonical[key]}' — mỗi nhân vật chỉ có một tên chuẩn"
            )
        else:
            if key in alias_owner and alias_owner[key] != name:
                report.errors.append(
                    f"{label}: tên chuẩn {name!r} đã là alias của nhân vật '{alias_owner[key]}'"
                )
            canonical[key] = name
        voice = _norm(str(entry.get("voice") or ""))
        if voice and voice not in KNOWN_VOICES:
            report.warnings.append(
                f"{label}: giọng {voice!r} chưa có trong ma trận M-11 "
                f"({sorted(KNOWN_VOICES)}) — kiểm tra lại trước khi chốt giọng kênh"
            )
        aliases = entry.get("aliases") or []
        if not isinstance(aliases, list):
            report.errors.append(f"{label}: 'aliases' phải là một list")
            continue
        wrong_forms = entry.get("wrong_forms") or []
        if not isinstance(wrong_forms, list):
            report.errors.append(f"{label}: 'wrong_forms' phải là một list")
            continue
        for alias in aliases:
            alias_norm = _norm(str(alias))
            if not alias_norm:
                continue
            akey = _key(alias_norm)
            if akey == key:
                report.warnings.append(f"{label}: alias {alias_norm!r} trùng chính tên chuẩn — bỏ alias thừa này")
                continue
            if akey in canonical:
                report.errors.append(
                    f"{label}: alias {alias_norm!r} trùng tên chuẩn của nhân vật '{canonical[akey]}'"
                )
            elif akey in alias_owner and alias_owner[akey] != name:
                report.errors.append(
                    f"{label}: alias {alias_norm!r} đã thuộc về nhân vật '{alias_owner[akey]}' — một biệt danh chỉ thuộc về một nhân vật"
                )
            else:
                alias_owner[akey] = name
        for wrong in wrong_forms:
            wrong_norm = _norm(str(wrong))
            if not wrong_norm:
                continue
            if _key(wrong_norm) == key or _key(wrong_norm) in alias_owner:
                report.errors.append(
                    f"{label}: wrong_forms {wrong_norm!r} trùng tên chuẩn/alias — dạng sai không được là dạng đúng"
                )
    report.ok = not report.errors
    return report


def validate_glossary_across_episodes(
    episode_entries: dict[str, list[dict[str, Any]]],
) -> CharacterGlossaryReport:
    """Cross-episode consistency (CĐ0): one canonical name keeps one
    ``address`` and one ``voice`` in every episode."""
    report = CharacterGlossaryReport(ok=False)
    seen: dict[str, dict[str, str]] = {}  # name key -> {"address", "voice", "episode_id", "name"}
    for ep_id in sorted(episode_entries):
        entries = episode_entries[ep_id]
        sub = validate_character_glossary(entries, episode_id=ep_id)
        report.errors.extend(sub.errors)
        report.warnings.extend(sub.warnings)
        report.characters_checked += sub.characters_checked
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = _norm(str(entry.get("name") or ""))
            if not name:
                continue
            key = _key(name)
            address = _norm(str(entry.get("address") or ""))
            voice = _norm(str(entry.get("voice") or ""))
            if key not in seen:
                seen[key] = {"address": address, "voice": voice, "episode_id": ep_id, "name": name}
                continue
            prev = seen[key]
            if address and prev["address"] and address != prev["address"]:
                report.errors.append(
                    f"nhân vật '{name}': xưng hô lệch xuyên tập — tập {prev['episode_id']} dùng {prev['address']!r}, "
                    f"tập {ep_id} dùng {address!r}"
                )
            if voice and prev["voice"] and voice != prev["voice"]:
                report.errors.append(
                    f"nhân vật '{name}': giọng lệch xuyên tập — tập {prev['episode_id']} dùng {prev['voice']!r}, "
                    f"tập {ep_id} dùng {voice!r} (M-11: 1 kênh = 1 giọng cố định)"
                )
    report.ok = not report.errors
    return report


def _beat_texts(script: dict[str, Any]) -> list[tuple[int, str]]:
    """(beat_no, combined narration text) for every beat in a script JSON."""
    beats = script.get("beats")
    if not isinstance(beats, list):
        return []
    out: list[tuple[int, str]] = []
    for idx, beat in enumerate(beats):
        if not isinstance(beat, dict):
            continue
        no = beat.get("beat")
        if not isinstance(no, int):
            no = beat.get("id")
        if not isinstance(no, int):
            no = idx + 1
        text = " ".join(
            _norm(str(beat.get(k) or ""))
            for k in ("narration_display", "narration_tts")
        )
        out.append((no, text))
    return out


def check_script_character_usage(
    entries: list[dict[str, Any]],
    script: dict[str, Any],
) -> CharacterGlossaryReport:
    """Check one episode's script against its character table.

    Errors name the beat and the character, so CĐ0 can point the writer
    at the exact line to fix.
    """
    episode_id = script.get("ep_id") or script.get("episode")
    report = validate_character_glossary(entries, episode_id=episode_id)
    if report.errors:
        return report  # table itself is broken; script checks would mislead
    # --- M-09 coverage: every nhân vật in the pronunciation glossary
    # must have a character table entry.
    table_names = {_key(str(e.get("name") or "")) for e in entries if isinstance(e, dict)}
    table_by_key = {_key(str(e.get("name") or "")): e for e in entries if isinstance(e, dict)}
    m09 = script.get("proper_names_for_pronunciation_glossary") or []
    if isinstance(m09, list):
        for item in m09:
            if not isinstance(item, dict):
                continue
            if _norm(str(item.get("type") or "")) != "nhân vật":
                continue  # tước hiệu / địa danh / thuật ngữ: không thuộc bảng nhân vật
            name = _norm(str(item.get("name") or ""))
            if name and _key(name) not in table_names:
                report.errors.append(
                    f"nhân vật '{name}': có trong proper_names_for_pronunciation_glossary (M-09) "
                    f"nhưng thiếu trong bảng nhân vật — bổ sung tên chuẩn + xưng hô + giọng"
                )
    # Reverse: table characters missing from M-09 only warn (their TTS
    # pronunciation may simply be unambiguous Vietnamese).
    if isinstance(m09, list):
        m09_names = {_key(str(i.get("name") or "")) for i in m09 if isinstance(i, dict)}
        for e in entries:
            if not isinstance(e, dict):
                continue
            name = _norm(str(e.get("name") or ""))
            if name and _key(name) not in m09_names:
                report.warnings.append(
                    f"nhân vật '{name}': chưa có trong proper_names_for_pronunciation_glossary (M-09) — "
                    f"thêm mục phiên âm nếu tên khó đọc"
                )
    # --- Narration scan: wrong forms + mention coverage.
    wrong_map: list[tuple[str, str, str]] = []  # (wrong key, display name, wrong form)
    for e in entries:
        if not isinstance(e, dict):
            continue
        name = _norm(str(e.get("name") or ""))
        for wrong in e.get("wrong_forms") or []:
            wrong_norm = _norm(str(wrong))
            if wrong_norm:
                wrong_map.append((_key(wrong_norm), name, wrong_norm))
    mentioned: set[str] = set()
    for beat_no, text in _beat_texts(script):
        if not text:
            continue
        folded = text.casefold()
        for wrong_key, char_name, wrong_form in wrong_map:
            if re.search(r"(?<!\w)" + re.escape(wrong_key) + r"(?!\w)", folded):
                report.errors.append(
                    f"beat {beat_no}: nhân vật '{char_name}' bị gọi sai dạng {wrong_form!r} "
                    f"(tên chuẩn: {char_name!r}) — sửa lời dẫn theo bảng nhân vật"
                )
        for key, entry in table_by_key.items():
            if not key:
                continue
            if re.search(r"(?<!\w)" + re.escape(key) + r"(?!\w)", folded):
                mentioned.add(entry.get("name"))
    report.characters_mentioned = sorted(m for m in mentioned if m)
    for e in entries:
        if not isinstance(e, dict):
            continue
        name = _norm(str(e.get("name") or ""))
        if name and name not in mentioned:
            report.warnings.append(
                f"nhân vật '{name}': không được nhắc tới trong tập này — kiểm tra bảng thừa hay cảnh thiếu"
            )
    report.ok = not report.errors
    return report


def load_glossary_file(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    """Load a glossary JSON file; returns (entries, episode_id)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = _as_entries(raw)
    if entries is None:
        raise ValueError(f"glossary {path} phải là list hoặc object có key 'characters'/'entries'/'glossary'")
    episode_id = raw.get("episode_id") if isinstance(raw, dict) else None
    return entries, episode_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a character glossary (M-09 extension, #5623)."
    )
    parser.add_argument("glossary", type=Path, help="đường dẫn file glossary JSON")
    parser.add_argument("--script", type=Path, default=None, help="script JSON của tập để đối chiếu")
    parser.add_argument(
        "--episodes-dir",
        type=Path,
        default=None,
        help="thư mục chứa glossary JSON của nhiều tập để kiểm tra nhất quán xuyên tập",
    )
    parser.add_argument("--report", type=Path, default=None, help="ghi báo cáo JSON ra file này")
    args = parser.parse_args(argv)
    try:
        entries, episode_id = load_glossary_file(args.glossary)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"FAIL: không đọc được glossary {args.glossary}: {exc}", file=sys.stderr)
        return 2
    if args.episodes_dir is not None:
        episode_entries: dict[str, list[dict[str, Any]]] = {}
        for path in sorted(args.episodes_dir.glob("*.json")):
            try:
                eps, ep_id = load_glossary_file(path)
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                print(f"FAIL: không đọc được {path}: {exc}", file=sys.stderr)
                return 2
            episode_entries[ep_id or path.stem] = eps
        episode_entries[episode_id or args.glossary.stem] = entries
        report = validate_glossary_across_episodes(episode_entries)
    elif args.script is not None:
        try:
            script = json.loads(args.script.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"FAIL: không đọc được script {args.script}: {exc}", file=sys.stderr)
            return 2
        if not isinstance(script, dict):
            print(f"FAIL: script {args.script} phải là một JSON object", file=sys.stderr)
            return 2
        report = check_script_character_usage(entries, script)
    else:
        report = validate_character_glossary(entries, episode_id=episode_id)
    if args.report:
        args.report.write_text(
            json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
    for err in report.errors:
        print(f"ERROR: {err}")
    for warn in report.warnings:
        print(f"WARN: {warn}")
    print(
        f"{'PASS' if report.ok else 'FAIL'}: {report.characters_checked} nhân vật, "
        f"{len(report.characters_mentioned)} được nhắc tới, {len(report.errors)} lỗi, {len(report.warnings)} cảnh báo"
    )
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
