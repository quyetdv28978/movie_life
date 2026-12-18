#!/usr/bin/env python3
"""Split CĐ3 .ass subtitles into viral 2-3 word outlined cues (M-20 v3.29) and optionally update template_plan SHA."""
import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import sys
import tempfile
import unicodedata

_SRC_DIR = str(pathlib.Path(__file__).resolve().parents[2] / "src")
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from movie_life.render import viral_sub_four_word_allowance
from movie_life.text_norm import VI_COMPOUND_WORDS

_MIN_CUE_SEC = 0.76
_CHECKER_MIN_CUE_SEC = 0.75
_FOUR_WORD_MAX_CHARS = 22
_FOUR_WORD_PENALTY = 200000
_MAX_CPS = 21.0
_MAX_SHIFT_CS = 75
_SENTENCE_ENDS = ".!?…"
_CLAUSE_ENDS = ",;:—–"
_COMPOUNDS = frozenset(word.lower() for word in VI_COMPOUND_WORDS) | {
    "báo cáo", "buổi sáng", "cà phê", "cả nhóm", "đồng hồ", "duy nhất",
    "quyết định", "tên file", "thư mục", "ý tưởng",
}
_DANGLING_WORDS = frozenset(
    "bằng cả cho của khi là mà nếu những qua rồi sau thì trong trên và vì với".split()
)
_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def parse_ts(ts: str) -> float:
    h, m, s = ts.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fmt_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _min_cue_cs(text: str, min_cue_sec: float = _MIN_CUE_SEC) -> int:
    """Minimum centiseconds to pass the reading-speed check after ASS rounding."""
    required = max(min_cue_sec, len(text) / _MAX_CPS)
    if len(text) >= 18:
        clean = re.sub(r"\s+", "", text)
        cjk_count = len(_CJK_CHAR_RE.findall(clean))
        latin_count = len(clean) - cjk_count
        required = max(required, cjk_count / 4.5 + latin_count / 15.0 + 0.45)
    return math.ceil(required * 100 - 1e-9)


def _source_word_anchors(src_text: str) -> tuple[list[str], list[int], list[int], set[int]]:
    words, starts, ends = [], [], []
    source_boundaries = set()
    for line in src_text.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) < 10:
            continue
        start, end = (round(parse_ts(parts[i].strip()) * 100) for i in (1, 2))
        text = re.sub(r"\{[^}]*\}", "", parts[9])
        tokens = unicodedata.normalize("NFC", re.sub(r"\\[Nnh]", " ", text)).split()
        if end <= start or not tokens:
            continue
        duration = end - start
        total_chars = sum(map(len, tokens))
        consumed = 0
        for word in tokens:
            words.append(word)
            starts.append(start + round(duration * consumed / total_chars))
            consumed += len(word)
            ends.append(start + round(duration * consumed / total_chars))
        source_boundaries.add(len(words))
    return words, starts, ends, source_boundaries


def _fit_cues_with_budget(
    words: list[str],
    starts: list[int],
    ends: list[int],
    source_boundaries: set[int],
    max_words: int,
    max_chars: int,
    min_cue_sec: float,
    max_four_word_cues: int = 0,
    four_word_max_chars: int = _FOUR_WORD_MAX_CHARS,
) -> list[tuple[int, int, str]] | None:
    clean = [word.strip(".,;:!?…—–()[]“”\"").lower() for word in words]
    # At each word boundary and 4-word count, keep the lowest-cost schedule per end time.
    # A state records (cost, first word, prior k4, prior end, cue start) for backtracking.
    states: list[list[dict[int, tuple[int, int, int, int, int]]]] = [
        [{} for _ in range(max_four_word_cues + 1)] for _ in range(len(words) + 1)
    ]
    states[0][0][starts[0]] = (0, 0, 0, 0, 0)
    for first in range(len(words)):
        anchors = [starts[0]] if first == 0 else _candidate_times(starts[first], starts[0], ends[-1])
        for k4 in range(max_four_word_cues + 1):
            prior = states[first][k4]
            if not prior:
                continue
            prior_ends = iter(sorted(prior.items()))
            next_prior = next(prior_ends, None)
            best_prior = None
            start_options = []
            for start in anchors:
                while next_prior is not None and next_prior[0] <= start:
                    prior_end, state = next_prior
                    option = (state[0], -prior_end)
                    if best_prior is None or option < best_prior:
                        best_prior = option
                    next_prior = next(prior_ends, None)
                if best_prior is not None:
                    cost, neg_prior_end = best_prior
                    start_options.append((start, cost + (start - starts[first]) ** 2, -neg_prior_end))
            for stop in range(first + 2, min(first + max_words, len(words)) + 1):
                is_four = (stop - first == 4)
                next_k4 = k4 + (1 if is_four else 0)
                if next_k4 > max_four_word_cues:
                    continue
                internal_words = words[first:stop - 1]
                if any(word.rstrip('”")').endswith(tuple(_SENTENCE_ENDS)) for word in internal_words):
                    continue
                text = " ".join(words[first:stop])
                cue_char_limit = min(max_chars, four_word_max_chars) if is_four else max_chars
                if len(text) > cue_char_limit:
                    continue
                boundary_cost = 5000 * sum(word[-1] in _CLAUSE_ENDS for word in internal_words)
                if is_four:
                    boundary_cost += _FOUR_WORD_PENALTY
                if stop < len(words) and words[stop - 1][-1] not in _SENTENCE_ENDS + _CLAUSE_ENDS:
                    tail = clean[stop - 1]
                    if tail == "một":
                        continue
                    pair = f"{tail} {clean[stop]}"
                    boundary_cost += 0 if stop in source_boundaries else 100
                    boundary_cost += 1500 if tail in _DANGLING_WORDS else 0
                    boundary_cost += 150000 if pair in _COMPOUNDS else 0

                needed = _min_cue_cs(text, min_cue_sec=min_cue_sec)
                stop_options = _candidate_times(ends[stop - 1], starts[0], ends[-1])
                if stop == len(words):
                    stop_options = [ends[-1]]
                start_cursor = 0
                best_start = None
                for end in stop_options:
                    while start_cursor < len(start_options) and start_options[start_cursor][0] + needed <= end:
                        start, cost, prior_end = start_options[start_cursor]
                        option = (cost, start, prior_end)
                        if best_start is None or option < best_start:
                            best_start = option
                        start_cursor += 1
                    if best_start is None:
                        continue
                    start_cost, start, prior_end = best_start
                    cost = start_cost + (end - ends[stop - 1]) ** 2 + boundary_cost
                    previous = states[stop][next_k4].get(end)
                    if previous is None or cost < previous[0]:
                        states[stop][next_k4][end] = (cost, first, k4, prior_end, start)

    for chosen_k4 in range(max_four_word_cues + 1):
        if ends[-1] not in states[len(words)][chosen_k4]:
            continue
        cues = []
        stop, cur_k4, end = len(words), chosen_k4, ends[-1]
        while stop:
            _, first, prior_k4, prior_end, start = states[stop][cur_k4][end]
            cues.append((start, end, " ".join(words[first:stop])))
            stop, cur_k4, end = first, prior_k4, prior_end
        return cues[::-1]
    return None


def _fit_cues(src_text: str, max_words: int, max_chars: int) -> list[tuple[int, int, str]]:
    words, starts, ends, source_boundaries = _source_word_anchors(src_text)
    if not words:
        raise ValueError("No valid CĐ3 subtitle cues")
    if max_words not in (2, 3) or not 1 <= max_chars <= 28:
        raise ValueError("Viral subtitles require 2–3 words and at most 28 characters per cue")

    cues = _fit_cues_with_budget(
        words, starts, ends, source_boundaries,
        max_words=max_words, max_chars=max_chars, min_cue_sec=_MIN_CUE_SEC, max_four_word_cues=0,
    )
    if cues is not None:
        return cues

    if max_words == 3:
        allowance = viral_sub_four_word_allowance(
            words, (ends[-1] - starts[0]) / 100.0, min_sec=_CHECKER_MIN_CUE_SEC
        )
        cues = _fit_cues_with_budget(
            words, starts, ends, source_boundaries,
            max_words=4 if allowance > 0 else 3,
            max_chars=max_chars,
            min_cue_sec=_CHECKER_MIN_CUE_SEC,
            max_four_word_cues=allowance,
            four_word_max_chars=min(max_chars, _FOUR_WORD_MAX_CHARS),
        )
        if cues is not None:
            return cues

    raise ValueError("No 2–3-word cue schedule fits the CĐ3 timing and reading limits")


def _candidate_times(anchor: int, earliest: int, latest: int) -> range:
    return range(max(earliest, anchor - _MAX_SHIFT_CS), min(latest, anchor + _MAX_SHIFT_CS) + 1)


def convert_ass(
    src_text: str,
    font_size: int = 80,
    margin_v: int = 330,
    max_words: int = 3,
    max_chars: int = 22,
    style_name: str = "ViralSub",
) -> str:
    header = (
        "[Script Info]\n"
        "Title: Viral 2-3 Word Subtitles\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: {style_name},DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00141414,&H90000000,"
        f"-1,0,0,0,100,100,0,0,1,7,3,2,80,80,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events = [
        f"Dialogue: 0,{fmt_ts(start / 100)},{fmt_ts(end / 100)},{style_name},,0,0,0,,{text}"
        for start, end, text in _fit_cues(src_text, max_words, max_chars)
    ]
    return header + "\n".join(events) + "\n"


def update_sha_recursive(obj, new_sha: str, out_ass_path: str):
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            kl = k.lower()
            if isinstance(v, str) and "ass" in kl and "sha" in kl:
                obj[k] = new_sha
            elif k == "captionsAss" and isinstance(v, str):
                obj[k] = out_ass_path
            else:
                update_sha_recursive(v, new_sha, out_ass_path)
    elif isinstance(obj, list):
        for item in obj:
            update_sha_recursive(item, new_sha, out_ass_path)


def _write_text_atomic(path: pathlib.Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tf:
        tmp = pathlib.Path(tf.name)
        try:
            tf.write(content)
            tf.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def main():
    ap = argparse.ArgumentParser(description="Convert CĐ3 ASS to viral 2-3 word ASS (M-20 v3.29)")
    ap.add_argument("--in-ass", required=True, help="Input CĐ3 .ass file")
    ap.add_argument("--out-ass", required=True, help="Output 2-3 word .ass file")
    ap.add_argument("--plan-json", help="Optional template_plan.json to sync captionsAss & ASS SHA-256")
    ap.add_argument("--font-size", type=int, default=80)
    ap.add_argument("--margin-v", type=int, default=330)
    ap.add_argument("--max-words", type=int, default=3)
    ap.add_argument("--max-chars", type=int, default=22)
    ap.add_argument("--style-name", default="ViralSub")
    args = ap.parse_args()

    in_p = pathlib.Path(args.in_ass)
    out_p = pathlib.Path(args.out_ass)
    out_p.parent.mkdir(parents=True, exist_ok=True)

    out_text = convert_ass(
        in_p.read_text(encoding="utf-8"),
        font_size=args.font_size,
        margin_v=args.margin_v,
        max_words=args.max_words,
        max_chars=args.max_chars,
        style_name=args.style_name,
    )
    _write_text_atomic(out_p, out_text)
    new_sha = hashlib.sha256(out_p.read_bytes()).hexdigest()
    print(f"WROTE {out_p} (sha256={new_sha})")

    if args.plan_json:
        plan_p = pathlib.Path(args.plan_json)
        plan = json.loads(plan_p.read_text(encoding="utf-8"))
        rel_ass = os.path.relpath(out_p.resolve(), plan_p.resolve().parent).replace(os.sep, "/")
        update_sha_recursive(plan, new_sha, rel_ass)
        _write_text_atomic(plan_p, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")
        print(f"UPDATED plan ASS SHA -> {plan_p} (captionsAss={rel_ass})")


if __name__ == "__main__":
    main()
