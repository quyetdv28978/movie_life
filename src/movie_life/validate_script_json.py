"""Gate 1 script validator for movie_life (hub task #1414).

Validates a B2 narration script JSON before any TTS work starts, so a
malformed script can never reach the TTS stage (the eleceed_12m incident
on 2026-11-30: AGY parsed the script JSON directly with no schema /
word-count / CTA / TTS-rules gate).

Checks (all stdlib only):
  1. JSON parses cleanly (syntax error reports line/column/char offset).
  2. ``len(beats) == beats_count`` when the field is declared.
  3. Beat IDs (when present) are sequential 1..N.
  4. Timing is seamless: first beat starts at 0s, each beat starts where
     the previous one ends, CTA cue (when timed) continues the last beat,
     and the total matches the declared / expected design duration.
  5. Every beat has non-empty ``narration_display`` / ``narration_tts`` /
     ``visual_prompt``.
  6. Word counts agree: sum of beat ``narration_tts`` words matches
     ``full_script_tts`` / ``word_count_tts`` when declared; sum of beat
     display words matches ``full_script`` / ``word_count_script``;
     ``word_count_with_cta`` matches display words + CTA words.
  7. A supplied ``cta_cue`` (dict, or ``cta_cue_display`` / ``cta_cue_tts``
     fields) has both display and TTS text. A Short (identified by format,
     episode ID, or ``total_duration_sec <= 60``) may omit the CTA.
     Its final beat and CTA must be free of questions (M-22 v3.25).
  8. ``tts_rules`` (when present) is a well-formed dict/list with no
     empty values; a no-raw-digits rule is enforced on ``narration_tts``.
  9. Optional ``shorts_candidates`` (when present): list of objects
     ``{start_beat, end_beat, hook_title, cta_text}`` with valid 1..N
     beat bounds (1-based, ``start_beat <= end_beat``), non-empty hook text
     and optional CTA text without questions. Warns if design duration is
     outside 30–75s (#2457).
  10. SHA-256 of the script file is recorded in the report so research,
      AGY and techlead can sync on the same canonical script hash.

Two schema variants are accepted (both exist in the repo):
  * 60s format (``benchmarks/parasite_ep01_script.json``): beats without
    ``id``, ``cta_cue`` as a dict, ``word_count_script`` /
    ``word_count_with_cta``.
  * 12m format (eleceed_12m): beats with ``id`` 1..N, ``beats_count``,
    ``total_duration_sec`` and ``cta_cue_display`` / ``cta_cue_tts``.
    The real eleceed_12m file itself uses key ``beat`` (not ``id``),
    ``word_count`` = TTS count with a separate ``word_count_display``,
    ``full_script_display`` (not ``full_script``), and a ``cta_cue``
    dict with display/TTS text but no timing — all four are accepted
    as aliases / the untimed-CTA case (hub tasks #1513/#1514).

CLI usage (exit code != 0 on failure, so Gate 1 blocks TTS)::

    python -m movie_life.validate_script_json script.json
    python -m movie_life.validate_script_json script.json \\
        --expect-beats 50 --expect-duration 720 \\
        --expect-sha256 bddcefae... --report gate1_report.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

VALIDATOR_VERSION = "1.2.0"

#: Tolerance (seconds) for timing-continuity comparisons, to absorb
#: float round-tripping in JSON (e.g. 14.399999 vs 14.4).
EPS = 1e-3

_DIGITS_RE = re.compile(r"\d")
_SHORT_ID_RE = re.compile(r"(?<![a-z0-9])shorts?(?![a-z0-9])", re.IGNORECASE)
_SHORT_FORMAT_RE = re.compile(
    r"^shorts?\b|\b(?:9\s*:\s*16|1080\s*[x×]\s*1920)\b", re.IGNORECASE,
)
_ENDING_QUESTION_RE = re.compile(
    r"[?？]|(?:^|[.!\n]\s*)(?:còn )?bạn "
    r"(?:nghĩ (?:sao|thế nào)|(?:sẽ )?(?:chọn|làm) (?:gì|(?:bên )?nào))\b"
    r"|\b(?:cho (?:chúng tôi|mình|tôi) biết|chia sẻ) (?:ý kiến|lựa chọn) của bạn\b",
    re.IGNORECASE,
)

# Top-level keys that may declare the design total duration (seconds).
_DURATION_KEYS = (
    "total_duration_sec",
    "total_duration",
    "duration_sec",
    "duration",
    "design_duration_sec",
)

# Top-level keys that may declare the beat count.
_BEATS_COUNT_KEYS = ("beats_count", "beat_count", "num_beats")


@dataclass
class ValidationReport:
    """Result of one Gate 1 validation run."""

    valid: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    sha256: str | None = None
    script: str = ""

    def to_dict(self) -> dict:
        return {
            "validator": "validate_script_json",
            "version": VALIDATOR_VERSION,
            "script": self.script,
            "sha256": self.sha256,
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
            "stats": self.stats,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }


def count_words(text: str) -> int:
    """Word count by whitespace split (the counting rule used by the
    script prompt: words are counted by script, never by hand)."""
    return len(str(text).split())


def sha256_file(path: str | Path) -> str:
    """SHA-256 hex digest of a file's raw bytes."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _as_number(value, label: str, errors: list[str]):
    """Return value as float, or None + an error if it is not numeric."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        errors.append(f"{label} phải là số, nhận được {value!r}")
        return None
    return float(value)


def _beat_timing(beat: dict, label: str, errors: list[str]):
    """(t_start, t_end) for a beat/CTA cue, accepting t_start/t_end and
    start_sec/end_sec aliases. Returns (None, None) on bad input."""
    start = beat.get("t_start", beat.get("start_sec", beat.get("start")))
    end = beat.get("t_end", beat.get("end_sec", beat.get("end")))
    if start is None or end is None:
        errors.append(f"{label} thiếu t_start/t_end")
        return None, None
    start = _as_number(start, f"{label}.t_start", errors)
    end = _as_number(end, f"{label}.t_end", errors)
    return start, end


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= EPS


def _check_short_ending(fields: dict, label: str, errors: list[str]) -> None:
    for field_name, value in fields.items():
        if isinstance(value, str) and _ENDING_QUESTION_RE.search(value):
            errors.append(f"{label}{field_name}: M-22 v3.25 cấm câu hỏi ở cuối Short")


def validate_script_json(
    data=None,
    *,
    raw_bytes: bytes | None = None,
    script_name: str = "",
    expect_beats: int | None = None,
    expect_duration: float | None = None,
    expect_sha256: str | None = None,
) -> ValidationReport:
    """Validate parsed script JSON (``data``) or raw JSON bytes.

    Pass ``raw_bytes`` to also verify the SHA-256 / JSON syntax from the
    file itself; pass ``data`` for an already-parsed object. Returns a
    :class:`ValidationReport`; ``report.valid`` is False when any error
    was found.
    """
    errors: list[str] = []
    warnings: list[str] = []
    stats: dict = {}
    sha256: str | None = None

    if raw_bytes is not None:
        if isinstance(raw_bytes, str):
            raw_bytes = raw_bytes.encode("utf-8")
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        try:
            data = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            pos = getattr(exc, "pos", None)
            detail = f" (vị trí char {pos})" if pos is not None else ""
            errors.append(f"JSON không hợp lệ: {exc}{detail}")
            return ValidationReport(
                valid=False, errors=errors, warnings=warnings,
                stats=stats, sha256=sha256, script=script_name,
            )

    if expect_sha256 is not None and sha256 is not None:
        if sha256.lower() != expect_sha256.lower():
            errors.append(
                "SHA-256 không khớp bản chuẩn: file "
                f"{sha256}, kỳ vọng {expect_sha256.lower()}"
            )

    if not isinstance(data, dict):
        errors.append(
            f"Script phải là JSON object, nhận được {type(data).__name__}"
        )
        return ValidationReport(
            valid=False, errors=errors, warnings=warnings,
            stats=stats, sha256=sha256, script=script_name,
        )

    beats = data.get("beats")
    if not isinstance(beats, list) or not beats:
        errors.append("Thiếu trường 'beats' (danh sách beat không rỗng)")
        return ValidationReport(
            valid=False, errors=errors, warnings=warnings,
            stats=stats, sha256=sha256, script=script_name,
        )
    if any(not isinstance(b, dict) for b in beats):
        errors.append("Mọi phần tử trong 'beats' phải là JSON object")
        return ValidationReport(
            valid=False, errors=errors, warnings=warnings,
            stats=stats, sha256=sha256, script=script_name,
        )

    n_beats = len(beats)
    stats["beats"] = n_beats
    duration_sec = data.get("total_duration_sec")
    is_short = (
        (type(duration_sec) in (int, float) and duration_sec <= 60)
        or bool(_SHORT_FORMAT_RE.search(str(data.get("format", "")).lstrip()))
        or any(
            _SHORT_ID_RE.search(str(data.get(key, "")))
            for key in ("ep_id", "episode_id", "episode")
        )
    )

    # --- 2. beats_count -------------------------------------------------
    declared_count = None
    for key in _BEATS_COUNT_KEYS:
        if key in data:
            declared_count = data[key]
            break
    if declared_count is not None:
        if not isinstance(declared_count, int) or isinstance(declared_count, bool):
            errors.append(f"'{key}' phải là số nguyên, nhận được {declared_count!r}")
        elif declared_count != n_beats:
            errors.append(
                f"beats_count={declared_count} nhưng len(beats)={n_beats}"
            )
    if expect_beats is not None and expect_beats != n_beats:
        errors.append(
            f"Kỳ vọng {expect_beats} beats nhưng len(beats)={n_beats}"
        )

    # --- 3. Beat IDs 1..N (only when beats carry an id) -----------------
    # Accepts 'id', 'beat_id' and 'beat' (the real eleceed_12m file uses
    # key 'beat' 1..50; without this alias the check was silently skipped).
    ids = []
    for i, beat in enumerate(beats):
        beat_id = beat.get("id", beat.get("beat_id", beat.get("beat")))
        if beat_id is not None:
            ids.append((i, beat_id))
    if ids:
        if len(ids) != n_beats:
            errors.append(
                "Một số beat có 'id' nhưng một số không — phải đồng nhất"
            )
        else:
            bad = [(i, v) for i, v in ids if v != i + 1]
            if bad:
                errors.append(
                    "ID beat không liền mạch 1..N: "
                    + ", ".join(f"beat thứ {i + 1} có id={v!r}" for i, v in bad)
                )
        stats["beat_ids_sequential"] = not bad if len(ids) == n_beats else False
    else:
        stats["beat_ids_sequential"] = None  # no ids declared; index order used

    # --- 4. Timing: seamless 0s -> total --------------------------------
    timings: list[tuple[float | None, float | None]] = []
    for i, beat in enumerate(beats):
        label = f"beat {i + 1}"
        start, end = _beat_timing(beat, label, errors)
        timings.append((start, end))
        if start is not None and end is not None and end <= start:
            errors.append(f"{label}: t_end ({end}) phải > t_start ({start})")
    if timings and timings[0][0] is not None and not _close(timings[0][0], 0.0):
        errors.append(
            f"Beat đầu tiên phải bắt đầu ở 0s, nhận được t_start={timings[0][0]}"
        )
    for i in range(1, n_beats):
        prev_end = timings[i - 1][1]
        cur_start = timings[i][0]
        if prev_end is not None and cur_start is not None and not _close(cur_start, prev_end):
            gap = cur_start - prev_end
            kind = "khoảng trống" if gap > 0 else "chồng lấn"
            errors.append(
                f"Timing không liền mạch giữa beat {i} và beat {i + 1}: "
                f"{kind} {abs(gap):g}s (beat {i} kết thúc {prev_end}, "
                f"beat {i + 1} bắt đầu {cur_start})"
            )

    total_duration: float | None = None
    last_end = timings[-1][1] if timings else None

    # --- 7. CTA cue -------------------------------------------------------
    cta_display_words: int | None = None
    cta_tts_words: int | None = None
    cta_display_text: str | None = None
    cta_tts_text: str | None = None
    cta_cue = data.get("cta_cue")
    top_display = data.get("cta_cue_display")
    top_tts = data.get("cta_cue_tts")
    if isinstance(cta_cue, dict):
        label = "cta_cue"
        display = cta_cue.get("narration_display", cta_cue.get("cta_cue_display"))
        tts = cta_cue.get("narration_tts", cta_cue.get("cta_cue_tts"))
        if not isinstance(display, str) or not display.strip():
            errors.append("cta_cue thiếu narration_display/cta_cue_display (không rỗng)")
        else:
            cta_display_text = display
            cta_display_words = count_words(display)
        if not isinstance(tts, str) or not tts.strip():
            errors.append("cta_cue thiếu narration_tts/cta_cue_tts (không rỗng)")
        else:
            cta_tts_text = tts
            cta_tts_words = count_words(tts)
        # A cta_cue dict WITHOUT timing keys is an untimed CTA (the real
        # eleceed_12m file: dict {cta_cue_display, cta_cue_tts}, beat 50
        # already ends at 720s). Only require t_start/t_end when the dict
        # carries timing at all; a partially-timed dict still errors.
        has_timing = any(
            k in cta_cue
            for k in ("t_start", "t_end", "start_sec", "end_sec", "start", "end")
        )
        if has_timing:
            start, end = _beat_timing(cta_cue, label, errors)
        else:
            start = end = None
        if start is not None and end is not None:
            if end <= start:
                errors.append(f"cta_cue: t_end ({end}) phải > t_start ({start})")
            if last_end is not None and not _close(start, last_end):
                errors.append(
                    f"cta_cue phải bắt đầu ngay sau beat cuối ({last_end}s), "
                    f"nhận được t_start={start}"
                )
            total_duration = end
    elif cta_cue is not None:
        errors.append("cta_cue phải là JSON object")
    if top_display is not None or top_tts is not None:
        if not isinstance(top_display, str) or not top_display.strip():
            errors.append("Thiếu trường top-level 'cta_cue_display' (không rỗng)")
        else:
            cta_display_text = top_display
            cta_display_words = count_words(top_display)
        if not isinstance(top_tts, str) or not top_tts.strip():
            errors.append("Thiếu trường top-level 'cta_cue_tts' (không rỗng)")
        else:
            cta_tts_text = top_tts
            cta_tts_words = count_words(top_tts)
    if not is_short and cta_cue is None and top_display is None and top_tts is None:
        warnings.append("Không có cta_cue / cta_cue_display + cta_cue_tts")
    stats["cta_present"] = cta_display_text is not None

    if is_short:
        last_beat = beats[-1]
        _check_short_ending(
            {key: last_beat.get(key) for key in ("narration_display", "narration_tts")},
            f"beat {n_beats}.", errors,
        )
        if str(last_beat.get("section", "")).strip().casefold() == "câu hỏi cuối":
            errors.append(f"beat {n_beats}.section: M-22 v3.25 cấm beat Câu hỏi cuối")
        _check_short_ending(
            {key: data.get(key) for key in (
                "cta", "cta_text", "cta_tts", "cta_cue_display", "cta_cue_tts",
            )},
            "", errors,
        )
        if isinstance(cta_cue, dict):
            _check_short_ending(
                {key: cta_cue.get(key) for key in (
                    "narration_display", "narration_tts", "cta_cue_display", "cta_cue_tts",
                )},
                "cta_cue.", errors,
            )

    if total_duration is None:
        total_duration = last_end
    if total_duration is not None:
        stats["total_duration_sec"] = total_duration

    # Design total duration. When the CTA cue carries its own timing the
    # total must match it exactly. When the CTA has no timing (eleceed
    # style: top-level cta_cue_display/cta_cue_tts only), the gap between
    # the last beat end and the design total is the CTA window — it must
    # be positive but small (a CTA is a few seconds, never minutes).
    declared_duration = None
    declared_duration_key = None
    for key in _DURATION_KEYS:
        if key in data:
            declared_duration = data[key]
            declared_duration_key = key
            break
    cta_timed = isinstance(cta_cue, dict) and (
        "t_start" in cta_cue or "t_end" in cta_cue
        or "start_sec" in cta_cue or "end_sec" in cta_cue
    )
    cta_untimed = cta_display_text is not None and not cta_timed

    def _resolve_target(target, label):
        nonlocal total_duration
        if target is None or total_duration is None:
            return
        if cta_untimed and target > total_duration + EPS:
            window = target - total_duration
            if window > 30:
                errors.append(
                    f"{label}={target}s vượt quá timing các beat "
                    f"({total_duration}s) tới {window:g}s — cửa sổ CTA "
                    "không thể dài như vậy"
                )
                return
            stats["cta_duration_sec"] = window
            total_duration = target
            stats["total_duration_sec"] = total_duration
        elif not _close(target, total_duration):
            errors.append(
                f"Tổng thời lượng thiết kế {label}={target}s không khớp "
                f"timing thực tế {total_duration}s"
            )

    if declared_duration is not None:
        declared = _as_number(
            declared_duration, f"'{declared_duration_key}'", errors
        )
        if declared is not None:
            _resolve_target(declared, declared_duration_key)
    if expect_duration is not None:
        _resolve_target(float(expect_duration), "kỳ vọng")

    # --- 5. Required beat fields -----------------------------------------
    display_words: list[int] = []
    tts_words: list[int] = []
    for i, beat in enumerate(beats):
        label = f"beat {i + 1}"
        display = beat.get("narration_display")
        tts = beat.get("narration_tts")
        visual = beat.get("visual_prompt")
        if not isinstance(display, str) or not display.strip():
            errors.append(f"{label} thiếu narration_display (không rỗng)")
            display_words.append(0)
        else:
            display_words.append(count_words(display))
        if not isinstance(tts, str) or not tts.strip():
            errors.append(f"{label} thiếu narration_tts (không rỗng)")
            tts_words.append(0)
        else:
            tts_words.append(count_words(tts))
        if not isinstance(visual, str) or not visual.strip():
            errors.append(f"{label} thiếu visual_prompt (không rỗng)")

    display_sum = sum(display_words)
    tts_sum = sum(tts_words)
    stats["word_count_display"] = display_sum
    stats["word_count_tts"] = tts_sum

    # --- 6. Word counts ----------------------------------------------------
    # 'full_script_display' is the display-script alias used by the real
    # eleceed_12m file (instead of 'full_script'); without it the
    # full_script check was silently skipped.
    full_script = data.get("full_script", data.get("full_script_display"))
    if isinstance(full_script, str):
        if count_words(full_script) != display_sum:
            errors.append(
                "full_script có "
                f"{count_words(full_script)} từ nhưng tổng narration_display "
                f"các beat là {display_sum} từ"
            )
        elif " ".join(
            str(b.get("narration_display", "")).strip() for b in beats
        ) != full_script.strip():
            warnings.append(
                "full_script khớp số từ nhưng khác chuỗi nối narration_display "
                "các beat (khoảng trắng/câu chữ)"
            )
    full_script_tts = data.get("full_script_tts")
    if isinstance(full_script_tts, str):
        if count_words(full_script_tts) != tts_sum:
            errors.append(
                "full_script_tts có "
                f"{count_words(full_script_tts)} từ nhưng tổng narration_tts "
                f"các beat là {tts_sum} từ"
            )
        elif " ".join(
            str(b.get("narration_tts", "")).strip() for b in beats
        ) != full_script_tts.strip():
            warnings.append(
                "full_script_tts khớp số từ nhưng khác chuỗi nối narration_tts "
                "các beat (khoảng trắng/câu chữ)"
            )
    for key in ("word_count_script",):
        if key in data:
            declared = data[key]
            if not isinstance(declared, int) or isinstance(declared, bool):
                errors.append(f"'{key}' phải là số nguyên, nhận được {declared!r}")
            elif declared != display_sum:
                errors.append(
                    f"{key}={declared} nhưng tổng narration_display "
                    f"các beat là {display_sum} từ"
                )
    # 'word_count' is the TTS count when 'word_count_display' is declared
    # (real eleceed_12m: word_count=2033 TTS, word_count_display=2043
    # display). Without word_count_display it keeps the legacy comparison
    # against the display sum (parasite-era scripts have no plain
    # 'word_count' key at all).
    if "word_count" in data:
        declared = data["word_count"]
        if not isinstance(declared, int) or isinstance(declared, bool):
            errors.append(f"'word_count' phải là số nguyên, nhận được {declared!r}")
        else:
            if "word_count_display" in data:
                target, target_label = tts_sum, "narration_tts"
            else:
                target, target_label = display_sum, "narration_display"
            if declared != target:
                errors.append(
                    f"word_count={declared} nhưng tổng {target_label} "
                    f"các beat là {target} từ"
                )
    if "word_count_display" in data:
        declared = data["word_count_display"]
        if not isinstance(declared, int) or isinstance(declared, bool):
            errors.append(
                "'word_count_display' phải là số nguyên, "
                f"nhận được {declared!r}"
            )
        elif declared != display_sum:
            errors.append(
                f"word_count_display={declared} nhưng tổng narration_display "
                f"các beat là {display_sum} từ"
            )
    if "word_count_tts" in data:
        declared = data["word_count_tts"]
        if not isinstance(declared, int) or isinstance(declared, bool):
            errors.append(
                f"'word_count_tts' phải là số nguyên, nhận được {declared!r}"
            )
        elif declared != tts_sum:
            errors.append(
                f"word_count_tts={declared} nhưng tổng narration_tts "
                f"các beat là {tts_sum} từ"
            )
    if "word_count_with_cta" in data:
        if cta_display_words is None:
            warnings.append(
                "word_count_with_cta khai báo nhưng không tính được số từ CTA"
            )
        else:
            expected = display_sum + cta_display_words
            declared = data["word_count_with_cta"]
            if not isinstance(declared, int) or isinstance(declared, bool):
                errors.append(
                    "'word_count_with_cta' phải là số nguyên, "
                    f"nhận được {declared!r}"
                )
            elif declared != expected:
                errors.append(
                    f"word_count_with_cta={declared} nhưng kịch bản + CTA "
                    f"là {expected} từ ({display_sum} + {cta_display_words})"
                )
            stats["word_count_with_cta"] = expected

    # CTA cross-checks (warnings only: cta/cta_tts may legitimately be a
    # shorter variant of the cue text).
    cta_text = data.get("cta")
    cta_tts = data.get("cta_tts")
    if isinstance(cta_text, str) and cta_display_text is not None:
        if cta_text.strip() != cta_display_text.strip():
            warnings.append("'cta' khác nội dung cta_cue narration_display")
    if isinstance(cta_tts, str) and cta_tts_text is not None:
        if cta_tts.strip() != cta_tts_text.strip():
            warnings.append("'cta_tts' khác nội dung cta_cue narration_tts")
        elif count_words(cta_tts) != (cta_tts_words or 0):
            errors.append(
                f"cta_tts có {count_words(cta_tts)} từ nhưng cta_cue "
                f"narration_tts có {cta_tts_words} từ"
            )

    # --- 8. tts_rules -------------------------------------------------------
    tts_rules = data.get("tts_rules")
    no_digits_rule = False
    if tts_rules is not None:
        if isinstance(tts_rules, dict):
            for rule_key, rule_value in tts_rules.items():
                if rule_value is None or (
                    isinstance(rule_value, str) and not rule_value.strip()
                ) or (
                    isinstance(rule_value, (list, dict)) and not rule_value
                ):
                    errors.append(f"tts_rules['{rule_key}'] rỗng")
                if "digit" in str(rule_key).lower():
                    no_digits_rule = True
        elif isinstance(tts_rules, list):
            for item in tts_rules:
                if not isinstance(item, str) or not item.strip():
                    errors.append(f"tts_rules chứa mục rỗng/không phải chuỗi: {item!r}")
                elif "digit" in item.lower():
                    no_digits_rule = True
        else:
            errors.append(
                f"tts_rules phải là object hoặc list, nhận được {type(tts_rules).__name__}"
            )
    if no_digits_rule:
        for i, beat in enumerate(beats):
            tts = beat.get("narration_tts")
            if isinstance(tts, str) and _DIGITS_RE.search(tts):
                errors.append(
                    f"beat {i + 1}: narration_tts chứa chữ số thô "
                    "(tts_rules cấm chữ số thô)"
                )
        if isinstance(cta_tts_text, str) and _DIGITS_RE.search(cta_tts_text):
            errors.append("cta_cue narration_tts chứa chữ số thô (tts_rules cấm chữ số thô)")
    else:
        for i, beat in enumerate(beats):
            tts = beat.get("narration_tts")
            if isinstance(tts, str) and _DIGITS_RE.search(tts):
                warnings.append(
                    f"beat {i + 1}: narration_tts chứa chữ số thô "
                    "(nên phiên âm thành chữ cho TTS)"
                )

    # --- 9. shorts_candidates (optional, #2457) -----------------------------
    if "shorts_candidates" in data and data["shorts_candidates"] is not None:
        shorts_candidates = data["shorts_candidates"]
        if not isinstance(shorts_candidates, list):
            errors.append(
                "shorts_candidates phải là danh sách (list), nhận được "
                f"{type(shorts_candidates).__name__}"
            )
        else:
            stats["shorts_candidates_count"] = len(shorts_candidates)
            if not shorts_candidates and not is_short:
                warnings.append(
                    "shorts_candidates rỗng (khuyến nghị 2 đoạn 45–60s kéo về tập dài)"
                )
            for idx, cand in enumerate(shorts_candidates, start=1):
                label = f"shorts_candidates[{idx}]"
                if not isinstance(cand, dict):
                    errors.append(f"{label} phải là JSON object")
                    continue
                sb = cand.get("start_beat")
                eb = cand.get("end_beat")
                sb_ok = isinstance(sb, int) and not isinstance(sb, bool)
                eb_ok = isinstance(eb, int) and not isinstance(eb, bool)
                if not sb_ok:
                    errors.append(f"{label}.start_beat phải là số nguyên (1..{n_beats}), nhận được {sb!r}")
                elif sb < 1 or sb > n_beats:
                    errors.append(f"{label}.start_beat={sb} nằm ngoài phạm vi 1..{n_beats}")
                    sb_ok = False
                if not eb_ok:
                    errors.append(f"{label}.end_beat phải là số nguyên (1..{n_beats}), nhận được {eb!r}")
                elif eb < 1 or eb > n_beats:
                    errors.append(f"{label}.end_beat={eb} nằm ngoài phạm vi 1..{n_beats}")
                    eb_ok = False
                if sb_ok and eb_ok:
                    if eb < sb:
                        errors.append(f"{label}: end_beat ({eb}) phải >= start_beat ({sb})")
                    else:
                        t_s = timings[sb - 1][0]
                        t_e = timings[eb - 1][1]
                        if t_s is not None and t_e is not None:
                            est_dur = round(t_e - t_s, 2)
                            if est_dur < 30.0 or est_dur > 75.0:
                                warnings.append(
                                    f"{label}: thời lượng thiết kế {est_dur}s ngoài khung "
                                    "Shorts phễu khuyến nghị 45–60s (ngưỡng cảnh báo 30–75s)"
                                )
                hook = cand.get("hook_title")
                if not isinstance(hook, str) or not hook.strip():
                    errors.append(f"{label}.hook_title thiếu hoặc rỗng")
                cta = cand.get("cta_text")
                if cta is not None and not isinstance(cta, str):
                    errors.append(f"{label}.cta_text phải là chuỗi nếu có")
                _check_short_ending({"cta_text": cta}, f"{label}.", errors)

    return ValidationReport(
        valid=not errors,
        errors=errors,
        warnings=warnings,
        stats=stats,
        sha256=sha256,
        script=script_name,
    )


def validate_script_file(
    path: str | Path,
    *,
    expect_beats: int | None = None,
    expect_duration: float | None = None,
    expect_sha256: str | None = None,
) -> ValidationReport:
    """Validate a script JSON file on disk (computes its SHA-256)."""
    path = Path(path)
    raw = path.read_bytes()
    return validate_script_json(
        raw_bytes=raw,
        script_name=str(path),
        expect_beats=expect_beats,
        expect_duration=expect_duration,
        expect_sha256=expect_sha256,
    )


def write_gate1_report(report: ValidationReport, path: str | Path) -> Path:
    """Write the Gate 1 report JSON (includes the script SHA-256)."""
    path = Path(path)
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return path


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns 0 on PASS, 1 on validation FAIL,
    2 when the script file cannot be read."""
    parser = argparse.ArgumentParser(
        prog="validate_script_json",
        description="Gate 1: validate a movie_life narration script JSON "
        "before TTS (exit != 0 on failure).",
    )
    parser.add_argument("script", help="Đường dẫn file script JSON cần kiểm tra")
    parser.add_argument(
        "--report",
        default="gate1_report.json",
        help="Đường dẫn file gate1_report.json xuất ra (mặc định: gate1_report.json)",
    )
    parser.add_argument("--expect-beats", type=int, default=None,
                        help="Số beat kỳ vọng (vd: 50 cho eleceed_12m)")
    parser.add_argument("--expect-duration", type=float, default=None,
                        help="Tổng thời lượng thiết kế kỳ vọng, giây (vd: 720)")
    parser.add_argument("--expect-sha256", default=None,
                        help="SHA-256 kỳ vọng của bản script chuẩn")
    args = parser.parse_args(argv)

    script_path = Path(args.script)
    if not script_path.is_file():
        print(f"Không đọc được file script: {script_path}", file=sys.stderr)
        return 2

    report = validate_script_file(
        script_path,
        expect_beats=args.expect_beats,
        expect_duration=args.expect_duration,
        expect_sha256=args.expect_sha256,
    )
    report_path = write_gate1_report(report, args.report)

    status = "PASS" if report.valid else "FAIL"
    print(f"Gate 1 {status}: {script_path}")
    print(f"  SHA-256: {report.sha256}")
    print(f"  beats: {report.stats.get('beats')}, "
          f"tổng thời lượng: {report.stats.get('total_duration_sec')}s, "
          f"từ narration_tts: {report.stats.get('word_count_tts')}")
    for err in report.errors:
        print(f"  LỖI: {err}")
    for warn in report.warnings:
        print(f"  Cảnh báo: {warn}")
    print(f"  Báo cáo: {report_path}")
    return 0 if report.valid else 1


if __name__ == "__main__":
    raise SystemExit(main())
