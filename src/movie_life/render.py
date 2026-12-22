"""Thin ffmpeg rendering layer for B2 (60s episode), B3 (3x 9:16 Shorts), B4 Ken Burns bed, and post-render self-review."""

from __future__ import annotations

import argparse
import difflib
import json
import math
from fractions import Fraction
import os
import re
import subprocess
import tempfile
import time
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from movie_life.text_norm import VI_COMPOUND_WORDS, normalize_vi_numbers, normalize_vi_tts

DEFAULT_FONT = "DejaVu Sans"
_MIN_CUE_CHARS = 10
# #3346: an STT token longer than this next to a 'delete' block is treated as
# having swallowed the deleted words (PhoWhisper merged them into one span,
# e.g. 13 date words folded into '.muc' 312.54 -> 315.98, 3.44s for 1 syllable).
_BLOATED_STT_TOKEN_SEC = 0.8
# #3346: readability floor — no cue may read faster than this (chars/sec);
# a short cue may borrow time from a neighbour that still has spare time.
_MAX_CUE_CPS = 22.0
# EBU R128 delivery targets (YouTube): -14 LUFS, true peak <= -1.0 dBTP.
# Trial #625 measured a B2 file at -0.7 dBTP after loudnorm TP=-1.5: the AAC
# encoder adds its own overshoot on top of loudnorm's ceiling, so the ceiling
# alone cannot guarantee the delivery target. Fix (#627): start the ceiling
# at -2.0 dBTP (headroom for the observed ~+0.8 dB overshoot) AND measure the
# encoded file, re-rendering with a lowered ceiling until the measured true
# peak is within target (+0.1 dB tolerance) — see _run_with_tp_guard.
TARGET_INTEGRATED_LUFS = -14.0
TARGET_TRUE_PEAK_DBTP = -1.0
TARGET_LRA = 11.0
INITIAL_TP_CEILING_DBTP = -2.0
TP_TOLERANCE_DB = 0.1
MAX_TP_ROUNDS = 3
# B3 Shorts upgrades (#2456): word-by-word karaoke, 6s end CTA, TP limiter, framed layout.
CTA_SECONDS = 6.0
CTA_MARGIN_V_VERTICAL = 220
# Multi-platform 9:16 safe-zone (#2792/#2797): clears TikTok & FB Reels bottom UI (320-420px)
# and right-side action buttons while keeping Default captions cleanly above CTA and below 16:9 frame.
CTA_MARGIN_V_MULTIPLATFORM = 420
SUB_MARGIN_V_MULTIPLATFORM = 520
MARGIN_LR_MULTIPLATFORM = 120
B3_SAFE_ZONES = ("standard", "multiplatform")
DEFAULT_CTA_TEXT = "Xem tập đầy đủ trên kênh Dấu Vết Xưa"
TP_LIMITER_LIMIT = 0.891  # -1.0 dBTP as linear amplitude: 10 ** (-1 / 20)
TP_LIMITER_FILTER = f"alimiter=limit={TP_LIMITER_LIMIT}:attack=5:release=50:level=false"
B3_LAYOUTS = ("framed", "full_bleed")
# Hybrid Tier A (#3040): Flow .mp4 clips from motion_plan.json sit under the
# -14 LUFS narration; the SFX bed is mixed at this level via render_b2_episode's
# existing bgm duck path (bgm_duck_db=HYBRID_SFX_DUCK_DB).
HYBRID_SFX_DUCK_DB = -18.0


@dataclass(frozen=True)
class SidechainDuckingConfig:
    """Config for FFmpeg sidechain ducking of BGM under narration (#5623).

    Unlike the static ``bgm_duck_db`` cut (BGM held at one fixed level for
    the whole mix), sidechain ducking lets the BGM breathe: it dips while
    the narration speaks and rises again in the gaps, driven by
    ``sidechaincompress`` with the voice track as the sidechain source.

    Defaults target the ~65% duck reference from research #5622: with
    threshold -30 dB and ratio 8, a voice peaking ~10 dB over the
    threshold pulls the BGM down ~8-9 dB (to ~35% amplitude, i.e. a ~65%
    duck) while it speaks. All parameters live here — never hard-code
    them into a filter string elsewhere.

    ``enabled`` is False by default: existing callers keep the old static
    behaviour until QA passes the ducked render. Voice loudness is still
    normalised to -14 LUFS / TP <= -1.0 dBTP by the loudnorm stage that
    follows the mix, in both modes.

    ``threshold_db`` is in dB for humans; ffmpeg's ``sidechaincompress``
    takes a *linear* threshold, so :func:`sidechaincompress_filter`
    converts it (``10 ** (db / 20)``) when building the filter string.
    """

    enabled: bool = False
    threshold_db: float = -30.0
    ratio: float = 8.0
    attack_ms: float = 20.0
    release_ms: float = 250.0
    makeup_db: float = 0.0
    detection: str = "rms"


#: Default ducking: OFF, so every existing caller keeps the static
#: ``bgm_duck_db`` behaviour until QA passes a ducked render (#5623).
DEFAULT_SIDECHAIN_DUCKING = SidechainDuckingConfig()


def sidechaincompress_filter(cfg: SidechainDuckingConfig) -> str:
    """Build the ffmpeg ``sidechaincompress`` filter string for ``cfg``.

    The filter takes the BGM stream as its main input and the voice
    track as its sidechain input: ``[bgm][vo]sidechaincompress=...``.
    Note ffmpeg wants the threshold as a *linear* amplitude (range
    ~0.001–1) and the makeup as a *linear* gain factor (range 1–64),
    so the config's dB values are converted here.
    """
    threshold_linear = 10 ** (cfg.threshold_db / 20)
    makeup_linear = 10 ** (cfg.makeup_db / 20)
    return (
        "sidechaincompress="
        f"threshold={threshold_linear:g}:"
        f"ratio={cfg.ratio:g}:"
        f"attack={cfg.attack_ms:g}:"
        f"release={cfg.release_ms:g}:"
        f"makeup={makeup_linear:g}:"
        f"detection={cfg.detection}"
    )
_COMPOUND_SET: frozenset[str] = frozenset(unicodedata.normalize("NFC", w).lower() for w in VI_COMPOUND_WORDS)
_MAX_COMPOUND_WORDS: int = max((len(w.split()) for w in _COMPOUND_SET), default=1)
_CLAUSE_STARTERS: frozenset[str] = frozenset(
    {
        "rồi", "nhưng", "và", "thì", "cũng", "nếu", "liệu", "mà", "nên", "vì",
        "tuy", "dù", "hoặc", "khi", "còn", "vẫn", "bằng", "để", "như", "gồm", "với",
    }
)
_DANGLING_END_WORDS: frozenset[str] = frozenset(
    {
        "của", "và", "nhưng", "rồi", "bằng", "với", "cho", "về", "đến", "tới",
        "qua", "vào", "trong", "trên", "dưới", "một", "những", "các", "là",
        "thì", "mà", "nếu", "khi", "vì", "nên", "cũng", "vẫn", "để", "như",
        "hay", "hoặc", "liệu", "giả", "làm", "buộc",
    }
)
_SENTENCE_END_CHARS = ".!?…"
_CLAUSE_END_CHARS = ",;:—–-"


def format_ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc."""
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _parse_ass_time(ts: str) -> float:
    h, m, s = ts.strip().split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _strip_edge_punct(token: str) -> str:
    return re.sub(r"^[^\w]+|[^\w]+$", "", token, flags=re.UNICODE)


def _strip_punct_for_len(text: str) -> str:
    cleaned = re.sub(r"[^\w\s]", "", unicodedata.normalize("NFC", text), flags=re.UNICODE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _count_tokens(text: str) -> int:
    return len(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text), flags=re.UNICODE))


def _is_orphan_cue(text: str) -> bool:
    return _count_tokens(text) <= 1 or len(_strip_punct_for_len(text)) < _MIN_CUE_CHARS


def _group_atomic_units(text: str) -> list[str]:
    """Group protected Vietnamese compound words into atomic units so wrapping never splits them."""
    norm = unicodedata.normalize("NFC", text.strip())
    words = norm.split()
    if not words:
        return []
    units: list[str] = []
    i = 0
    n = len(words)
    while i < n:
        matched = 1
        max_k = min(_MAX_COMPOUND_WORDS, n - i)
        for k in range(max_k, 1, -1):
            span = words[i : i + k]
            # Never bridge across internal punctuation
            if any(re.search(r"[.!?,;:…—–]$", w) for w in span[:-1]):
                continue
            key = " ".join(_strip_edge_punct(w).lower() for w in span)
            if key in _COMPOUND_SET:
                matched = k
                break
        units.append(" ".join(words[i : i + matched]))
        i += matched
    return units


def _wrap_words_nfc(text: str, max_chars_per_line: int) -> list[str]:
    """Wrap NFC-normalized text on atomic word/compound boundaries so each line fits max_chars_per_line."""
    units = _group_atomic_units(text)
    if not units:
        return []
    lines: list[str] = []
    cur = units[0]
    for u in units[1:]:
        candidate = f"{cur} {u}"
        if len(candidate) <= max_chars_per_line:
            cur = candidate
        else:
            lines.append(cur)
            cur = u
    lines.append(cur)
    return lines


def _split_long_clause(text: str, max_chars_per_line: int, max_lines: int) -> list[str]:
    """Recursively split an over-capacity clause at a conjunction or balanced non-dangling atomic boundary."""
    if len(_wrap_words_nfc(text, max_chars_per_line)) <= max_lines:
        return [text]
    units = _group_atomic_units(text)
    if len(units) < 2:
        return [text]

    total_len = len(text)
    best_conj: tuple[float, int] | None = None
    best_clean: tuple[float, int] | None = None
    best_bal: tuple[float, int] | None = None
    best_two_tok: tuple[float, int] | None = None
    for idx in range(1, len(units)):
        left = " ".join(units[:idx])
        right = " ".join(units[idx:])
        dist = abs(len(left) - total_len / 2.0)
        if _count_tokens(left) >= 2 and _count_tokens(right) >= 2:
            if best_two_tok is None or dist < best_two_tok[0]:
                best_two_tok = (dist, idx)
        if _is_orphan_cue(left) or _is_orphan_cue(right):
            continue
        first_right = _strip_edge_punct(units[idx].split()[0]).lower()
        last_left = _strip_edge_punct(units[idx - 1].split()[-1]).lower()
        if first_right in _CLAUSE_STARTERS:
            if best_conj is None or dist < best_conj[0]:
                best_conj = (dist, idx)
        elif last_left not in _DANGLING_END_WORDS:
            if best_bal is None or dist < best_bal[0]:
                best_bal = (dist, idx)
        # Prefer a split where the left part ends at a sentence/clause
        # boundary (#2071): a merely balanced split can leave the left cue
        # ending mid-sentence while containing an earlier sentence boundary
        # (e.g. 'Chưa hết. ... mua' | 'một chiếc...'), which trips
        # self_review_render's mid-sentence-cut guard on the next cue.
        if left and left[-1] in _SENTENCE_END_CHARS + _CLAUSE_END_CHARS:
            if best_clean is None or dist < best_clean[0]:
                best_clean = (dist, idx)

    if best_conj is not None:
        chosen = best_conj[1]
    elif best_clean is not None:
        chosen = best_clean[1]
    elif best_bal is not None:
        chosen = best_bal[1]
    else:
        chosen = best_two_tok[1] if best_two_tok is not None else None
    if chosen is None:
        lines = _wrap_words_nfc(text, max_chars_per_line)
        chunks = [" ".join(lines[i : i + max_lines]) for i in range(0, len(lines), max_lines)]
        merged: list[str] = []
        for idx, ch in enumerate(chunks):
            if _count_tokens(ch) <= 1 and merged:
                merged[-1] = f"{merged[-1]} {ch}"
            elif _count_tokens(ch) <= 1 and idx + 1 < len(chunks):
                chunks[idx + 1] = f"{ch} {chunks[idx + 1]}"
            else:
                merged.append(ch)
        return merged

    left = " ".join(units[:chosen])
    right = " ".join(units[chosen:])
    return _split_long_clause(left, max_chars_per_line, max_lines) + _split_long_clause(
        right, max_chars_per_line, max_lines
    )


def _chunk_text_by_clauses(text: str, max_chars_per_line: int, max_lines: int) -> list[str]:
    """Chunk text by sentence/clause boundaries first, respecting compound words and merging orphan cues."""
    norm = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text.strip()))
    if not norm:
        return []
    if len(_wrap_words_nfc(norm, max_chars_per_line)) <= max_lines:
        return ["\n".join(_wrap_words_nfc(norm, max_chars_per_line))]

    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", norm) if s.strip()]
    raw_chunks: list[str] = []
    for sent in sentences:
        if len(_wrap_words_nfc(sent, max_chars_per_line)) <= max_lines:
            raw_chunks.append(sent)
            continue
        clauses = [c.strip() for c in re.split(r"(?<=[,;:—–])\s+", sent) if c.strip()]
        # Merge orphan clauses (<10 chars or 1 token) with neighbor inside the same sentence
        merged_clauses: list[str] = []
        i = 0
        while i < len(clauses):
            cl = clauses[i]
            if _is_orphan_cue(cl):
                if merged_clauses:
                    merged_clauses[-1] = f"{merged_clauses[-1]} {cl}"
                elif i + 1 < len(clauses):
                    clauses[i + 1] = f"{cl} {clauses[i + 1]}"
                else:
                    merged_clauses.append(cl)
            else:
                merged_clauses.append(cl)
            i += 1
        # Greedily pack adjacent clauses of the same sentence if they fit cleanly into 1 cue
        packed: list[str] = []
        for cl in merged_clauses:
            if packed and len(_wrap_words_nfc(f"{packed[-1]} {cl}", max_chars_per_line)) <= max_lines:
                packed[-1] = f"{packed[-1]} {cl}"
            else:
                packed.append(cl)
        for cl in packed:
            raw_chunks.extend(_split_long_clause(cl, max_chars_per_line, max_lines))

    # Final orphan-cue merge pass across the beat (prefer previous cue, else next)
    final_plain: list[str] = []
    for idx, ch in enumerate(raw_chunks):
        if _is_orphan_cue(ch) and final_plain:
            combined = f"{final_plain[-1]} {ch}"
            if len(_wrap_words_nfc(combined, max_chars_per_line)) <= max_lines:
                final_plain[-1] = combined
            else:
                final_plain[-1:] = _split_long_clause(combined, max_chars_per_line, max_lines)
        elif _is_orphan_cue(ch) and idx + 1 < len(raw_chunks):
            raw_chunks[idx + 1] = f"{ch} {raw_chunks[idx + 1]}"
        else:
            # Guard (#2071): a forward-merged orphan cue (or any other
            # over-capacity chunk) must be re-checked here. Appending it
            # unchecked created pilot1 cue #83: 'Chưa hết.' merged into a
            # long sentence produced a 3-line cue [40, 42, 5] that only
            # failed ~70 min later in self_review_render.
            if len(_wrap_words_nfc(ch, max_chars_per_line)) <= max_lines:
                final_plain.append(ch)
            else:
                final_plain.extend(_split_long_clause(ch, max_chars_per_line, max_lines))

    return ["\n".join(_wrap_words_nfc(ch, max_chars_per_line)) for ch in final_plain if ch.strip()]


def _word_timings_for_cue(
    text: str,
    start_sec: float,
    end_sec: float,
    words: list[dict[str, Any]] | None = None,
) -> list[tuple[str, float, float]]:
    """Split one cue into (word, start, end) timings (#2456).

    Uses STT word-level timings when ``words`` is given (each entry with
    ``word``/``text`` + ``start``/``start_sec`` + ``end``/``end_sec``, already in
    the cue's time base), matched sequentially against the cue words with
    difflib (same approach as align_captions_with_stt). Any word the STT
    timings do not cover falls back to an even split of the cue window,
    weighted by word length. Returned timings are strictly increasing and
    clamped inside [start_sec, end_sec].
    """
    cue_words = re.findall(r"\S+", unicodedata.normalize("NFC", text))
    if not cue_words:
        return []
    duration = max(0.01, end_sec - start_sec)

    stt: list[tuple[str, float, float]] = []
    for w in words or []:
        w_text = str(w.get("word") or w.get("text") or "").strip()
        if not w_text:
            continue
        w_start = w.get("start", w.get("start_sec"))
        w_end = w.get("end", w.get("end_sec"))
        if w_start is None or w_end is None:
            continue
        stt.append((w_text, float(w_start), float(w_end)))

    aligned: list[tuple[float, float] | None] = [None] * len(cue_words)
    if stt:
        stt_norm = [_strip_punct_for_len(w).lower() for w, _, _ in stt]
        cue_norm = [_strip_punct_for_len(w).lower() for w in cue_words]
        sm = difflib.SequenceMatcher(None, cue_norm, stt_norm, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    _, ws, we = stt[j1 + k]
                    aligned[i1 + k] = (ws, we)
            elif tag == "replace":
                s0 = stt[j1][1]
                s1 = stt[j2 - 1][2]
                n = i2 - i1
                for k in range(n):
                    aligned[i1 + k] = (s0 + (s1 - s0) * k / n, s0 + (s1 - s0) * (k + 1) / n)

    # Base: even split weighted by word length over the cue window.
    weights = [max(1, len(_strip_punct_for_len(w))) for w in cue_words]
    total_w = sum(weights)
    bounds: list[tuple[float, float]] = []
    cursor = start_sec
    for idx, w in enumerate(weights):
        nxt = end_sec if idx == len(weights) - 1 else cursor + duration * (w / total_w)
        bounds.append((cursor, nxt))
        cursor = nxt
    for idx, val in enumerate(aligned):
        if val is not None:
            bounds[idx] = val

    out: list[tuple[str, float, float]] = []
    prev_end = start_sec
    for idx, word in enumerate(cue_words):
        ws, we = bounds[idx]
        ws = max(prev_end, min(ws, end_sec - 0.01))
        we = max(ws + 0.01, min(we, end_sec))
        out.append((word, round(ws, 3), round(we, 3)))
        prev_end = we
    return out


def _karaoke_ass_text(
    text: str,
    start_sec: float,
    end_sec: float,
    words: list[dict[str, Any]] | None = None,
) -> str:
    """Render one cue as karaoke-tagged ASS text: {\\k<cs>}word ... (#2456).

    ``\\k`` durations are centiseconds per word; libass renders the word being
    read in the style's SecondaryColour, so the highlight moves word by word.
    Line breaks in the chunk text are kept as ASS ``\\N``.
    """
    timings = _word_timings_for_cue(text, start_sec, end_sec, words)
    if not timings:
        return _escape_ass_text(text)
    norm_text = unicodedata.normalize("NFC", text)
    gaps = [m.group(0) for m in re.finditer(r"\s+", norm_text)]
    parts: list[str] = []
    for idx, (word, ws, we) in enumerate(timings):
        cs = max(1, int(round((we - ws) * 100)))
        if idx:
            sep = gaps[idx - 1] if idx - 1 < len(gaps) else " "
            parts.append(r"\N" if "\n" in sep else " ")
        parts.append(f"{{\\k{cs}}}{_escape_ass_text(word)}")
    return "".join(parts)


def split_captions(
    segments: list[dict[str, Any]],
    max_chars_per_line: int = 42,
    max_lines: int = 2,
) -> list[dict[str, Any]]:
    """Split long beats into <=max_lines cues using clause boundaries, NFC char length, and atomic compounds."""
    if max_chars_per_line < 10 or max_lines < 1:
        raise ValueError("Invalid max_chars_per_line or max_lines")

    out: list[dict[str, Any]] = []
    for seg in segments:
        raw_text = unicodedata.normalize("NFC", str(seg.get("text", "")).strip())
        if not raw_text:
            continue
        start_sec = float(seg["start_sec"])
        end_sec = float(seg["end_sec"])
        style = str(seg.get("style", "Default"))

        chunks = _chunk_text_by_clauses(raw_text, max_chars_per_line, max_lines)
        if len(chunks) == 1 or end_sec <= start_sec:
            cue: dict[str, Any] = {
                "start_sec": round(start_sec, 2),
                "end_sec": round(end_sec, 2),
                "text": chunks[0],
                "style": style,
            }
            # Keep STT word timings for the karaoke path (#2456) when the cue
            # was not split; split chunks fall back to the even split.
            if seg.get("words"):
                cue["words"] = seg["words"]
            out.append(cue)
            continue

        weights = [max(1, len(c.replace("\n", ""))) for c in chunks]
        total_weight = sum(weights)
        dur = end_sec - start_sec
        cur_t = start_sec
        for idx, (chunk, w) in enumerate(zip(chunks, weights)):
            next_t = end_sec if idx == len(chunks) - 1 else cur_t + dur * (w / total_weight)
            out.append(
                {
                    "start_sec": round(cur_t, 2),
                    "end_sec": round(next_t, 2),
                    "text": chunk,
                    "style": style,
                }
            )
            cur_t = next_t
    return out


def write_ass_subtitles(
    segments: list[dict[str, Any]],
    out_ass: Path,
    play_res: tuple[int, int] = (1080, 1920),
    font_name: str = DEFAULT_FONT,
    auto_split: bool = True,
    max_chars_per_line: int | None = None,
    max_lines: int = 2,
    karaoke: bool = False,
    safe_zone: str = "standard",
) -> Path:
    """Write a clean V4+ ASS subtitle file (WrapStyle 0) from [{start_sec, end_sec, text, style?}] segments.

    With ``karaoke=True`` (#2456), ``Default`` cues are written with word-by-word
    ``{\\k<cs>}`` tags so the word being read renders in SecondaryColour; each
    segment may carry STT word timings in ``words`` (else the cue window is
    split evenly by word length). Hook/CTA cues stay plain. The header always
    declares the ``CTA`` style (opaque box, bottom-centre) used by B3 end cards.
    Use ``safe_zone="multiplatform"`` for TikTok / FB Reels / YT Shorts safe margins.
    """
    if safe_zone not in B3_SAFE_ZONES:
        raise ValueError(f"Unknown safe_zone {safe_zone!r}; expected one of {B3_SAFE_ZONES}")
    out_ass.parent.mkdir(parents=True, exist_ok=True)
    w, h = play_res
    is_vertical = w < h
    # Agreed specs (#470/#473): 16:9 Fontsize 48, MarginL/R 120, MarginV 70; 9:16 Fontsize 54, MarginL/R 80, MarginV 340
    base_size = 54 if is_vertical else 48
    hook_size = 64 if is_vertical else 56
    if is_vertical and safe_zone == "multiplatform":
        margin_lr = MARGIN_LR_MULTIPLATFORM
        margin_v = SUB_MARGIN_V_MULTIPLATFORM
        cta_margin_v = CTA_MARGIN_V_MULTIPLATFORM
    else:
        margin_lr = 80 if is_vertical else 120
        margin_v = 340 if is_vertical else 70
        cta_margin_v = CTA_MARGIN_V_VERTICAL if is_vertical else 60
    hook_margin_v = 400 if is_vertical else 110
    chars_limit = max_chars_per_line if max_chars_per_line is not None else (26 if is_vertical else 42)
    # CTA end card (#2456): slightly larger, opaque box (BorderStyle 3), lower
    # than the captions so it never covers them (MarginV 220/420 vertical / 60 landscape).
    cta_size = 58 if is_vertical else 52

    final_segs = (
        split_captions(segments, max_chars_per_line=chars_limit, max_lines=max_lines)
        if auto_split
        else segments
    )

    header = (
        "[Script Info]\n"
        "Title: movie_life Subtitles\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font_name},{base_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,"
        f"-1,0,0,0,100,100,0,0,1,4,2,2,{margin_lr},{margin_lr},{margin_v},1\n"
        f"Style: HookBold,{font_name},{hook_size},&H0018C5F5,&H000000FF,&H00000000,&H90000000,"
        f"-1,0,0,0,100,100,0,0,1,5,3,5,{margin_lr},{margin_lr},{hook_margin_v},1\n"
        f"Style: CTA,{font_name},{cta_size},&H00FFFFFF,&H0000FFFF,&H00000000,&HCC000000,"
        f"-1,0,0,0,100,100,0,0,3,3,1,2,{margin_lr},{margin_lr},{cta_margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = [header]
    for seg in final_segs:
        start = format_ass_time(float(seg["start_sec"]))
        end = format_ass_time(float(seg["end_sec"]))
        style = str(seg.get("style", "Default"))
        raw_text = str(seg["text"]).strip()
        if not raw_text:
            continue
        if karaoke and style == "Default":
            text = _karaoke_ass_text(
                raw_text, float(seg["start_sec"]), float(seg["end_sec"]), seg.get("words")
            )
        else:
            text = _escape_ass_text(raw_text)
        lines.append(f"Dialogue: 0,{start},{end},{style},,0,0,0,,{text}\n")
    out_ass.write_text("".join(lines), encoding="utf-8")
    return out_ass


def _align_norm_tokens(text: str, normalize_vi: bool = True) -> list[str]:
    base = unicodedata.normalize("NFC", text)
    norm = (normalize_vi_tts(base) if normalize_vi else base).lower().replace("-", " ")
    return re.findall(r"[^\W_]+", norm, flags=re.UNICODE)


def compute_token_wer(ref_tokens: list[str], hyp_tokens: list[str]) -> float:
    """Compute word error rate on normalized token lists with O(M) memory."""
    if not ref_tokens:
        return 0.0
    m = len(hyp_tokens)
    prev = list(range(m + 1))
    for r_tok in ref_tokens:
        cur = [prev[0] + 1] + [0] * m
        for j, h_tok in enumerate(hyp_tokens, start=1):
            cost = 0 if r_tok == h_tok else 1
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
        prev = cur
    return round(prev[m] / len(ref_tokens), 4)


def _chunk_tts_sentences(text: str, max_chars: int = 350) -> list[str]:
    """Sentence/clause chunker matching korva_long_tts.py and kokoro_en_tts.py."""
    clean = re.sub(r"\s+", " ", text.strip())
    if not clean:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", clean) if s.strip()]
    chunks: list[str] = []
    cur = ""
    for sent in sentences:
        if len(sent) > max_chars:
            if cur:
                chunks.append(cur)
                cur = ""
            clauses = [c.strip() for c in re.split(r"(?<=[,;:])\s+", sent) if c.strip()]
            for cl in clauses:
                if len(cl) > max_chars:
                    part = ""
                    for w in cl.split():
                        cand = f"{part} {w}".strip()
                        if len(cand) <= max_chars:
                            part = cand
                        else:
                            if part:
                                chunks.append(part)
                            part = w
                    if part:
                        chunks.append(part)
                elif cur and len(f"{cur} {cl}") <= max_chars:
                    cur = f"{cur} {cl}"
                else:
                    if cur:
                        chunks.append(cur)
                    cur = cl
            continue
        cand = f"{cur} {sent}".strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = sent
    if cur:
        chunks.append(cur)
    return chunks


def _build_tts_chunk_windows(
    tts_report: dict[str, Any],
    script_spec: dict[str, Any] | None = None,
    audio_dur: float | None = None,
) -> list[dict[str, Any]]:
    """Build real audio [start_sec, end_sec] windows for each CĐ2 TTS chunk."""
    raw_chunks = tts_report.get("chunks") or []
    if not raw_chunks:
        return []
    pause_sec = max(0.0, float(tts_report.get("pause_ms", 180)) / 1000.0)
    lang = str((script_spec or {}).get("language") or tts_report.get("lang") or "vi").lower()
    is_vi = not lang.startswith("en") and tts_report.get("provider") != "kokoro-onnx"
    max_chars = int(tts_report.get("max_chars", 350 if is_vi else 400))

    reconstructed: list[str] = []
    if script_spec and script_spec.get("beats"):
        parts = [
            str(b.get("narration_tts") or b.get("narration_display") or b.get("narration") or "").strip()
            for b in script_spec["beats"]
        ]
        cta = str(script_spec.get("cta") or "").strip()
        if cta and (not parts or cta not in parts[-1]):
            parts.append(cta)
        joined = " ".join(p for p in parts if p)
        norm_joined = normalize_vi_tts(joined) if is_vi else re.sub(r"\s+", " ", joined.strip())
        cand_chunks = _chunk_tts_sentences(norm_joined, max_chars=max_chars)
        if len(cand_chunks) == len(raw_chunks):
            reconstructed = cand_chunks

    def _opt_float(chunk: dict[str, Any], *keys: str) -> float | None:
        for key in keys:
            value = chunk.get(key)
            if value is None:
                continue
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
        return None

    windows: list[dict[str, Any]] = []
    cursor = 0.0
    for idx, ch in enumerate(raw_chunks):
        # #15803: some tts_report.json chunks carry absolute start_s/end_s
        # (or duration_sec) instead of audio_sec. Use the absolute window
        # directly — accumulating pause_ms on top of it (or clamping a
        # missing audio_sec to 0.01s) fabricates ~tens of seconds of drift
        # in validate_ass_audio_sync.
        abs_start = _opt_float(ch, "start_s", "start_sec")
        abs_end = _opt_float(ch, "end_s", "end_sec")
        if abs_start is not None and abs_end is not None and abs_end > abs_start:
            start_s = abs_start
            end_s = abs_end
            dur = max(0.01, end_s - start_s)
        else:
            if idx > 0:
                cursor += pause_sec
            dur_value = _opt_float(ch, "audio_sec", "duration_sec")
            if dur_value is None or dur_value <= 0:
                dur_value = _opt_float(ch, "duration_sec")
            dur = max(0.01, dur_value or 0.0)
            start_s = cursor
            end_s = cursor + dur
        cursor = end_s
        ch_text = str(ch["text"]) if ch.get("text") else (reconstructed[idx] if idx < len(reconstructed) else "")
        windows.append(
            {
                "chunk": int(ch.get("index", idx + 1)),
                "start_sec": start_s,
                "end_sec": end_s,
                "audio_sec": dur,
                "words": int(ch.get("words") or (len(ch_text.split()) if ch_text else 1)),
                "text": ch_text,
            }
        )

    raw_total = windows[-1]["end_sec"]
    scale = (audio_dur / raw_total) if (audio_dur and audio_dur > 0 and raw_total > 0) else 1.0
    for w in windows:
        w["start_sec"] = round(w["start_sec"] * scale, 3)
        w["end_sec"] = round(w["end_sec"] * scale, 3)
    if audio_dur and audio_dur > 0:
        windows[-1]["end_sec"] = round(float(audio_dur), 3)
    return windows


def _build_display_cues_for_alignment(
    script_spec: dict[str, Any],
    max_chars_per_line: int,
    max_lines: int,
) -> list[dict[str, Any]]:
    beats = script_spec["beats"]
    cues: list[dict[str, Any]] = []
    for b_idx, b in enumerate(beats):
        text = str(b.get("narration_display") or b.get("narration") or "").strip()
        for chunk in _chunk_text_by_clauses(text, max_chars_per_line, max_lines):
            cues.append({"beat_idx": b_idx, "style": "Default", "text": chunk})
    cta = str(script_spec.get("cta") or "").strip()
    if cta and (not cues or cta not in cues[-1]["text"]):
        for chunk in _chunk_text_by_clauses(cta, max_chars_per_line, max_lines):
            cues.append({"beat_idx": len(beats), "style": "Default", "text": chunk})
    return cues


def _finalize_aligned_cues(
    cues: list[dict[str, Any]],
    tok_to_cue: list[int],
    tok_times: list[tuple[float, float] | None],
    num_beats: int,
    max_end: float,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]]]:
    for i, val in enumerate(tok_times):
        if val is None:
            prev_e = next((tok_times[p][1] for p in range(i - 1, -1, -1) if tok_times[p]), 0.0)
            next_s = next((tok_times[p][0] for p in range(i + 1, len(tok_times)) if tok_times[p]), max_end)
            tok_times[i] = (prev_e, max(prev_e, next_s))

    cue_tok_idxs: list[list[int]] = [[] for _ in range(len(cues))]
    for tok_i, cue_i in enumerate(tok_to_cue):
        cue_tok_idxs[cue_i].append(tok_i)

    aligned: list[dict[str, Any]] = []
    prev_end = 0.0
    for c_idx, c in enumerate(cues):
        idxs = cue_tok_idxs[c_idx]
        if not idxs:
            continue
        s0 = max(prev_end, round(tok_times[idxs[0]][0], 2))  # type: ignore[index]
        s1 = max(round(s0 + 0.2, 2), round(tok_times[idxs[-1]][1], 2))  # type: ignore[index]
        aligned.append(
            {
                "beat_idx": c["beat_idx"],
                "start_sec": s0,
                "end_sec": s1,
                "style": c["style"],
                "text": c["text"],
            }
        )
        prev_end = s1

    # #3346: readability floor — a cue must last at least len(text) / 22s
    # (CPS <= 22). A short cue borrows time from the next cue first, then
    # the previous one, but only while the neighbour keeps its own floor.
    for i, c in enumerate(aligned):
        min_dur = len(c["text"].replace("\n", "")) / _MAX_CUE_CPS
        need = min_dur - (c["end_sec"] - c["start_sec"])
        if need <= 0:
            continue
        if i + 1 < len(aligned):
            nxt = aligned[i + 1]
            spare = (nxt["end_sec"] - nxt["start_sec"]) - len(nxt["text"].replace("\n", "")) / _MAX_CUE_CPS
            take = min(need, max(0.0, spare))
            if take > 0:
                c["end_sec"] = round(c["end_sec"] + take, 2)
                nxt["start_sec"] = round(nxt["start_sec"] + take, 2)
                need -= take
        if need > 0 and i > 0:
            prev = aligned[i - 1]
            spare = (prev["end_sec"] - prev["start_sec"]) - len(prev["text"].replace("\n", "")) / _MAX_CUE_CPS
            take = min(need, max(0.0, spare))
            if take > 0:
                c["start_sec"] = round(c["start_sec"] - take, 2)
                prev["end_sec"] = round(prev["end_sec"] - take, 2)

    beat_windows: list[tuple[float, float]] = []
    for b_idx in range(num_beats):
        b_cues = [c for c in aligned if c["beat_idx"] == b_idx]
        if b_cues:
            beat_windows.append((b_cues[0]["start_sec"], b_cues[-1]["end_sec"]))
        else:
            prev = beat_windows[-1][1] if beat_windows else 0.0
            beat_windows.append((prev, prev + 1.0))
    return aligned, beat_windows


def _split_span_by_chars(
    span: tuple[float, float], tokens: list[str]
) -> list[tuple[float, float]]:
    """Split one time span into per-token slices proportional to char length
    (weight = max(1, len(token))), as the TTS-chunk synth path does."""
    weights = [max(1, len(t)) for t in tokens]
    total = sum(weights)
    span_len = max(0.0, span[1] - span[0])
    out: list[tuple[float, float]] = []
    cur = span[0]
    for idx, w in enumerate(weights):
        nxt = span[1] if idx == len(weights) - 1 else cur + span_len * (w / total)
        out.append((cur, nxt))
        cur = nxt
    return out


def align_captions_with_stt(
    script_spec: dict[str, Any],
    stt_words: list[dict[str, Any]],
    max_chars_per_line: int = 42,
    max_lines: int = 2,
    audio_dur: float | None = None,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]]]:
    """Align script narration_display cues (+ CTA) to real STT word timestamps."""
    beats = script_spec["beats"]
    is_vi = not str(script_spec.get("language") or "vi").lower().startswith("en")
    cues = _build_display_cues_for_alignment(script_spec, max_chars_per_line, max_lines)

    ref_toks: list[str] = []
    tok_to_cue: list[int] = []
    for c_idx, c in enumerate(cues):
        for t in _align_norm_tokens(c["text"], normalize_vi=is_vi):
            ref_toks.append(t)
            tok_to_cue.append(c_idx)

    stt_toks: list[str] = []
    stt_idx_map: list[int] = []
    for s_idx, w in enumerate(stt_words):
        for t in _align_norm_tokens(str(w.get("word", "")), normalize_vi=is_vi):
            stt_toks.append(t)
            stt_idx_map.append(s_idx)

    if not ref_toks or not stt_toks:
        raise ValueError("Cannot align empty script or STT word list")

    max_end = audio_dur or float(stt_words[-1]["end"])
    sm = difflib.SequenceMatcher(None, ref_toks, stt_toks, autojunk=False)
    tok_times: list[tuple[float, float] | None] = [None] * len(ref_toks)
    hyp_to_ref: dict[int, int] = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                w = stt_words[stt_idx_map[j1 + k]]
                tok_times[i1 + k] = (float(w["start"]), float(w["end"]))
                hyp_to_ref[j1 + k] = i1 + k
        elif tag == "replace":
            s_start = float(stt_words[stt_idx_map[j1]]["start"])
            s_end = float(stt_words[stt_idx_map[j2 - 1]]["end"])
            n = i2 - i1
            for k in range(n):
                a = s_start + (s_end - s_start) * (k / n)
                b = s_start + (s_end - s_start) * ((k + 1) / n)
                tok_times[i1 + k] = (a, b)

    # #3346: 'delete' blocks (words the STT skipped) used to collapse to
    # zero width in _finalize_aligned_cues. When the STT token next to the
    # block is bloated (> 0.8s for a single word) it has swallowed the
    # deleted words into its own span: split that span back out, by char
    # count, over the deleted tokens + the bloated token itself.
    used_bloated: set[int] = set()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag != "delete" or i1 == i2:
            continue
        # Neighbour candidates: following STT token first (the swallowed
        # words were spoken before it), then the preceding one.
        for hyp_idx, before in ((j1, False), (j1 - 1, True)):
            if hyp_idx < 0 or hyp_idx >= len(stt_toks) or hyp_idx in used_bloated:
                continue
            ref_idx = hyp_to_ref.get(hyp_idx)
            if ref_idx is None:
                continue
            w = stt_words[stt_idx_map[hyp_idx]]
            span = (float(w["start"]), float(w["end"]))
            if span[1] - span[0] <= _BLOATED_STT_TOKEN_SEC:
                continue
            if before:
                parts = [stt_toks[hyp_idx]] + ref_toks[i1:i2]
                slices = _split_span_by_chars(span, parts)
                tok_times[ref_idx] = slices[0]
                for k in range(i2 - i1):
                    tok_times[i1 + k] = slices[k + 1]
            else:
                parts = ref_toks[i1:i2] + [stt_toks[hyp_idx]]
                slices = _split_span_by_chars(span, parts)
                for k in range(i2 - i1):
                    tok_times[i1 + k] = slices[k]
                tok_times[ref_idx] = slices[-1]
            used_bloated.add(hyp_idx)
            break

    return _finalize_aligned_cues(cues, tok_to_cue, tok_times, len(beats), max_end)


def align_captions_with_tts_chunks(
    script_spec: dict[str, Any],
    tts_report: dict[str, Any],
    max_chars_per_line: int = 42,
    max_lines: int = 2,
    audio_dur: float | None = None,
) -> tuple[list[dict[str, Any]], list[tuple[float, float]]]:
    """Anchor narration_display cues to real CĐ2 TTS chunk durations (tts_chunk_anchored)."""
    beats = script_spec["beats"]
    is_vi = not str(script_spec.get("language") or "vi").lower().startswith("en") and (
        tts_report.get("provider") != "kokoro-onnx"
    )
    cues = _build_display_cues_for_alignment(script_spec, max_chars_per_line, max_lines)
    chunk_wins = _build_tts_chunk_windows(tts_report, script_spec=script_spec, audio_dur=audio_dur)
    if not cues or not chunk_wins:
        raise ValueError("Cannot anchor empty script cues or TTS chunks")

    ref_toks: list[str] = []
    tok_to_cue: list[int] = []
    for c_idx, c in enumerate(cues):
        for t in _align_norm_tokens(c["text"], normalize_vi=is_vi):
            ref_toks.append(t)
            tok_to_cue.append(c_idx)
    if not ref_toks:
        raise ValueError("Script cues produced 0 normalized tokens")

    if all(cw.get("text") for cw in chunk_wins):
        synth_words: list[dict[str, Any]] = []
        for cw in chunk_wins:
            c_toks = _align_norm_tokens(str(cw["text"]), normalize_vi=is_vi)
            if not c_toks:
                continue
            weights = [max(1, len(tok)) for tok in c_toks]
            total_w = sum(weights)
            span = max(0.01, float(cw["end_sec"]) - float(cw["start_sec"]))
            cur = float(cw["start_sec"])
            for idx, (tok, w) in enumerate(zip(c_toks, weights)):
                nxt = float(cw["end_sec"]) if idx == len(c_toks) - 1 else cur + span * (w / total_w)
                synth_words.append({"word": tok, "start": cur, "end": nxt})
                cur = nxt
        if synth_words:
            return align_captions_with_stt(
                script_spec,
                synth_words,
                max_chars_per_line=max_chars_per_line,
                max_lines=max_lines,
                audio_dur=audio_dur or chunk_wins[-1]["end_sec"],
            )

    # Fallback when tts_report has only word counts (no matching chunk texts)
    total_rep_words = max(1, sum(max(1, int(cw["words"])) for cw in chunk_wins))
    tok_times: list[tuple[float, float] | None] = [None] * len(ref_toks)
    cum_w = 0
    start_tok = 0
    for idx, cw in enumerate(chunk_wins):
        cum_w += max(1, int(cw["words"]))
        end_tok = len(ref_toks) if idx == len(chunk_wins) - 1 else round(len(ref_toks) * cum_w / total_rep_words)
        end_tok = max(start_tok, min(len(ref_toks), end_tok))
        count = end_tok - start_tok
        if count > 0:
            c_start = float(cw["start_sec"])
            c_span = max(0.01, float(cw["end_sec"]) - c_start)
            weights = [max(1, len(ref_toks[k])) for k in range(start_tok, end_tok)]
            tw = sum(weights)
            cur = c_start
            for off, w in enumerate(weights):
                nxt = float(cw["end_sec"]) if off == count - 1 else cur + c_span * (w / tw)
                tok_times[start_tok + off] = (cur, nxt)
                cur = nxt
        start_tok = end_tok

    return _finalize_aligned_cues(cues, tok_to_cue, tok_times, len(beats), audio_dur or chunk_wins[-1]["end_sec"])


def prepare_stt_timeline_wav(
    audio_path: Path,
    out_wav: Path | None = None,
    sample_rate: int = 16000,
) -> tuple[Path, bool]:
    """Extract 16 kHz mono PCM WAV with timestamp reconciliation before Whisper STT.

    Uses ``aresample=async=1:first_pts=0`` (VideoLingo audio-timeline fix) so
    container packet gaps/overlaps do not stretch the recognition clock and
    cause >0.8s late subtitle drift near the end of 10-20 minute episodes.
    Returns ``(wav_path, True)`` on success, or ``(audio_path, False)`` fallback.
    """
    if not audio_path.exists():
        return audio_path, False
    if out_wav is None:
        fd, tmp_name = tempfile.mkstemp(prefix="stt_sync_", suffix=".wav")
        os.close(fd)
        dst = Path(tmp_name)
    else:
        dst = out_wav
        dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        proc = subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(audio_path),
                "-vn",
                "-af",
                "aresample=async=1:first_pts=0",
                "-ar",
                str(sample_rate),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(dst),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        if out_wav is None and dst.exists():
            dst.unlink(missing_ok=True)
        return audio_path, False
    if proc.returncode != 0 or not dst.exists() or dst.stat().st_size <= 44:
        if out_wav is None and dst.exists():
            dst.unlink(missing_ok=True)
        return audio_path, False
    return dst, True


def probe_media_duration(path: Path) -> float | None:
    """Return media duration in seconds via ffprobe, or None if unavailable."""
    try:
        res = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return round(float(res.stdout.strip()), 2)
    except Exception:  # noqa: BLE001
        return None


def probe_media_streams(path: Path) -> dict[str, Any]:
    """Return structured ffprobe info for video + audio streams and container."""
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,duration,nb_frames:format=duration,size",
            "-of",
            "json",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps: int | float | None = None
    if v_stream and v_stream.get("r_frame_rate"):
        parts = str(v_stream["r_frame_rate"]).split("/")
        try:
            num = float(parts[0])
            den = float(parts[1]) if len(parts) > 1 else 1.0
            if num > 0 and den > 0:
                val = round(num / den, 3)
                fps = int(val) if val.is_integer() else val
        except (ValueError, ZeroDivisionError):
            fps = None
    if v_stream is not None:
        v_stream["fps"] = fps
    fmt = data.get("format") or {}
    return {
        "duration_sec": round(float(fmt["duration"]), 2) if "duration" in fmt else None,
        "bytes": int(fmt["size"]) if "size" in fmt else path.stat().st_size,
        "fps": fps,
        "video": v_stream,
        "audio": a_stream,
    }


def _escape_ffmpeg_filter_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def load_motion_plan(plan_path: Path) -> dict[int, Path]:
    """Load a Hybrid motion_plan.json sidecar: beat number (1-based) -> Flow .mp4 clip.

    Schema: ``{"version": 1, "clips": [{"beat": 1, "clip": "clips/beat01_flow.mp4"}]}``.
    Clip paths resolve relative to the plan file's directory. The plan lives
    next to ``<ep_id>_script.json`` and never inside it, so the CĐ0 raw-bytes
    SHA-256 stays intact (M-01, #3040).
    """
    plan = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    clips: dict[int, Path] = {}
    for entry in plan.get("clips") or []:
        beat = int(entry["beat"])
        if beat < 1:
            raise ValueError(f"motion_plan beat must be >= 1, got {beat}")
        clip = Path(entry["clip"])
        if not clip.is_absolute():
            clip = Path(plan_path).parent / clip
        if not clip.exists():
            raise FileNotFoundError(f"motion_plan beat {beat} clip not found: {clip}")
        clips[beat] = clip
    return clips


def _hybrid_sfx_segment(clip: Path | None, dur_s: float, out_m4a: Path) -> None:
    """One beat of the Hybrid SFX bed: the Flow clip's native audio looped/trimmed
    to ``dur_s``, or silence for a still beat. All segments are AAC 44.1 kHz
    stereo so the bed concats with ``-c copy``."""
    if clip is not None and probe_media_streams(clip).get("audio") is not None:
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-stream_loop", "-1", "-i", str(clip),
            "-t", f"{dur_s:.3f}", "-vn",
            "-ar", "44100", "-ac", "2",
            "-c:a", "aac", "-b:a", "128k", str(out_m4a),
        ]
    else:
        cmd = [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", f"{dur_s:.3f}",
            "-c:a", "aac", "-b:a", "128k", str(out_m4a),
        ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


def build_b4_visual_bed(
    image_paths: list[Path],
    beat_durations: list[float],
    out_mp4: Path,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    preset: str = "veryfast",
    temp_scale_factor: int = 2,
    motion_plan: dict[int, Path] | None = None,
) -> dict[str, Any]:
    """Render Ken Burns clips from B4 beat images (still-motion, fallback ffmpeg zoompan) and concat.

    Hybrid Tier A (#3040): beats listed in ``motion_plan`` (from
    :func:`load_motion_plan`, 1-based) render their Flow .mp4 clip instead of
    the still image — ffmpeg upscales Lanczos to ``width``x``height`` @ ``fps``
    (1080x1920 when called with Shorts dimensions), looping/trimming to the
    beat's TTS duration — and the clip's native audio is laid into an SFX bed
    (``<out>_sfx.m4a``, silence on still beats) for the caller to mix under
    the -14 LUFS narration via ``render_b2_episode(..., bgm_duck_db=-18.0)``.
    """
    if not image_paths or len(image_paths) != len(beat_durations):
        raise ValueError("image_paths and beat_durations must be non-empty and same length")

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    engine = "still-motion"
    try:
        from still_motion import KenBurns, RenderConfig  # type: ignore[import-not-found]
    except ImportError:
        KenBurns = None  # type: ignore[assignment]
        RenderConfig = None  # type: ignore[assignment]
        engine = "ffmpeg-zoompan"

    motion_presets = [
        (1.0, 1.18, (0.5, 0.5), (0.56, 0.44)),
        (1.15, 1.0, (0.45, 0.5), (0.55, 0.5)),
        (1.0, 1.16, (0.52, 0.48), (0.46, 0.52)),
        (1.14, 1.0, (0.5, 0.45), (0.5, 0.55)),
    ]

    with tempfile.TemporaryDirectory(prefix="b4_bed_") as td:
        td_path = Path(td)
        clip_paths: list[Path] = []
        sfx_paths: list[Path] = []
        has_hybrid = bool(motion_plan)
        for idx, (img_path, dur) in enumerate(zip(image_paths, beat_durations)):
            dur_s = max(1.0, float(dur))
            clip_out = td_path / f"beat_{idx + 1:02d}.mp4"
            hybrid_clip = (motion_plan or {}).get(idx + 1)
            if hybrid_clip is not None:
                vf = (
                    f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
                    f"crop={width}:{height},fps={fps}"
                )
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-v",
                        "error",
                        "-stream_loop",
                        "-1",
                        "-i",
                        str(hybrid_clip),
                        "-t",
                        f"{dur_s:.3f}",
                        "-vf",
                        vf,
                        "-an",
                        "-c:v",
                        "libx264",
                        "-preset",
                        preset,
                        "-crf",
                        "22",
                        "-pix_fmt",
                        "yuv420p",
                        str(clip_out),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                clip_paths.append(clip_out)
                sfx_out = td_path / f"sfx_{idx + 1:02d}.m4a"
                _hybrid_sfx_segment(hybrid_clip, dur_s, sfx_out)
                sfx_paths.append(sfx_out)
                continue
            if has_hybrid:
                sfx_out = td_path / f"sfx_{idx + 1:02d}.m4a"
                _hybrid_sfx_segment(None, dur_s, sfx_out)
                sfx_paths.append(sfx_out)
            if KenBurns is not None and RenderConfig is not None:
                z0, z1, f0, f1 = motion_presets[idx % len(motion_presets)]
                clip = KenBurns(
                    image=str(img_path),
                    duration=dur_s,
                    zoom_start=z0,
                    zoom_end=z1,
                    focus=f0,
                    focus_end=f1,
                    easing="ease-in-out",
                )
                cfg = RenderConfig(
                    width=width,
                    height=height,
                    fps=fps,
                    temp_scale_factor=temp_scale_factor,
                    video_codec="libx264",
                    pixel_format="yuv420p",
                    crf=22,
                    preset=preset,
                )
                clip.render(str(clip_out), config=cfg)
            else:
                frames = max(1, int(round(dur_s * fps)))
                zoom_expr = f"1+0.15*on/{frames}" if idx % 2 == 0 else f"1.15-0.15*on/{frames}"
                vf = (
                    f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
                    f"crop={width * 2}:{height * 2},"
                    f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                    f"d={frames}:s={width}x{height}:fps={fps}"
                )
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-v",
                        "error",
                        "-loop",
                        "1",
                        "-i",
                        str(img_path),
                        "-t",
                        f"{dur_s:.3f}",
                        "-vf",
                        vf,
                        "-c:v",
                        "libx264",
                        "-preset",
                        preset,
                        "-crf",
                        "22",
                        "-pix_fmt",
                        "yuv420p",
                        str(clip_out),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            clip_paths.append(clip_out)

        concat_txt = td_path / "concat.txt"
        concat_txt.write_text(
            "".join(f"file '{p.as_posix()}'\n" for p in clip_paths),
            encoding="utf-8",
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_txt),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        sfx_bed: Path | None = None
        if has_hybrid:
            sfx_bed = out_mp4.with_name(f"{out_mp4.stem}_sfx.m4a")
            sfx_txt = td_path / "sfx_concat.txt"
            sfx_txt.write_text(
                "".join(f"file '{p.as_posix()}'\n" for p in sfx_paths),
                encoding="utf-8",
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(sfx_txt),
                    "-c",
                    "copy",
                    str(sfx_bed),
                ],
                check=True,
                capture_output=True,
                text=True,
            )

    return {
        "stage": "b4_visual_bed",
        "engine": engine,
        "beat_count": len(image_paths),
        "hybrid_clips": len(motion_plan or {}),
        "bed_mp4": str(out_mp4),
        "sfx_bed": str(sfx_bed) if sfx_bed is not None else None,
        "bytes": out_mp4.stat().st_size,
        "duration_sec": probe_media_duration(out_mp4),
        "resolution": f"{width}x{height}",
        "elapsed_sec": round(time.monotonic() - t0, 2),
    }


def _parse_ass_dialogues(ass_path: Path) -> tuple[str | None, list[dict[str, Any]], tuple[int, int] | None]:
    wrap_style: str | None = None
    play_res_x: int | None = None
    play_res_y: int | None = None
    dialogues: list[dict[str, Any]] = []
    for raw_line in ass_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line.startswith("WrapStyle:"):
            wrap_style = line.split(":", 1)[1].strip()
        elif line.startswith("PlayResX:"):
            try:
                play_res_x = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("PlayResY:"):
            try:
                play_res_y = int(line.split(":", 1)[1].strip())
            except ValueError:
                pass
        elif line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            if len(parts) < 10:
                continue
            start_s = _parse_ass_time(parts[1])
            end_s = _parse_ass_time(parts[2])
            style = parts[3].strip()
            text = re.sub(r"\{[^}]*\}", "", parts[9])
            dialogues.append({"start_sec": start_s, "end_sec": end_s, "style": style, "text": text})
    play_res = (play_res_x, play_res_y) if (play_res_x is not None and play_res_y is not None) else None
    return wrap_style, dialogues, play_res


def _probe_audio_volume(mp4_path: Path) -> dict[str, float | None]:
    proc = subprocess.run(
        ["ffmpeg", "-v", "info", "-i", str(mp4_path), "-af", "volumedetect", "-f", "null", "-"],
        check=False,
        capture_output=True,
        text=True,
    )
    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", proc.stderr)
    return {
        "mean_volume_db": float(mean_m.group(1)) if mean_m else None,
        "max_volume_db": float(max_m.group(1)) if max_m else None,
    }


def _compute_window_frame_mads(
    mp4_path: Path,
    start_sec: float,
    window_sec: float,
    crop_w: int,
    crop_h: int,
) -> list[float]:
    """Decode a short center-cropped grayscale window and compute consecutive frame MADs."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{start_sec:.2f}",
        "-t",
        f"{window_sec:.2f}",
        "-i",
        str(mp4_path),
        "-vf",
        f"crop={crop_w}:{crop_h}:(iw-{crop_w})/2:(ih-{crop_h})/2,format=gray",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]
    res = subprocess.run(cmd, check=True, capture_output=True)
    raw = res.stdout
    frame_bytes = crop_w * crop_h
    n_frames = len(raw) // frame_bytes
    if n_frames < 2:
        return []

    try:
        from PIL import Image, ImageChops, ImageStat  # type: ignore[import-not-found]
    except ImportError:
        Image = None  # type: ignore[assignment]
        ImageChops = None  # type: ignore[assignment]
        ImageStat = None  # type: ignore[assignment]

    mads: list[float] = []
    if Image is not None and ImageChops is not None and ImageStat is not None:
        prev_im = Image.frombytes("L", (crop_w, crop_h), raw[:frame_bytes])
        for i in range(1, n_frames):
            cur_im = Image.frombytes("L", (crop_w, crop_h), raw[i * frame_bytes : (i + 1) * frame_bytes])
            diff = ImageChops.difference(prev_im, cur_im)
            mads.append(round(float(ImageStat.Stat(diff).mean[0]), 4))
            prev_im = cur_im
    else:
        prev = raw[:frame_bytes]
        inv = 1.0 / frame_bytes
        for i in range(1, n_frames):
            cur = raw[i * frame_bytes : (i + 1) * frame_bytes]
            mads.append(round(sum(abs(a - b) for a, b in zip(prev, cur)) * inv, 4))
            prev = cur
    return mads


_TRANSITION_DURATION_KINDS = {"crossfade", "dissolve", "xfade"}


def _parse_boundary_transition(
    raw_transition: Any,
    fallback_duration: Any = None,
) -> tuple[str, float]:
    kind = "hard_cut"
    dur = 0.0
    if isinstance(raw_transition, dict):
        raw_kind = raw_transition.get("type") or raw_transition.get("kind") or ""
        kind = str(raw_kind).strip().lower() or "hard_cut"
        raw_dur = (
            raw_transition.get("duration_sec")
            if raw_transition.get("duration_sec") is not None
            else raw_transition.get("duration")
        )
        if raw_dur is None:
            raw_dur = fallback_duration
        if raw_dur is not None:
            try:
                dur = float(raw_dur)
            except (TypeError, ValueError):
                dur = 0.0
    else:
        if raw_transition is not None:
            kind = str(raw_transition).strip().lower() or "hard_cut"
        if fallback_duration is not None:
            try:
                dur = float(fallback_duration)
            except (TypeError, ValueError):
                dur = 0.0

    if kind in _TRANSITION_DURATION_KINDS and dur > 0.0:
        return kind, float(dur)
    return "hard_cut", 0.0


def normalize_beat_boundaries(
    beat_boundaries: Sequence[float | int | dict[str, Any]] | None = None,
    template_plan: dict[str, Any] | Path | str | None = None,
) -> list[dict[str, Any]]:
    """Normalize explicit beat/scene boundaries and optional declared transitions.

    Never infers boundaries from MAD spikes. Only boundaries explicitly provided
    via ``beat_boundaries`` or ``template_plan`` are returned, sorted and
    deduplicated within ``1e-6`` seconds. Only declared ``crossfade``/``dissolve``/
    ``xfade`` transitions with positive duration retain a non-zero duration.
    """
    entries: list[dict[str, Any]] = []

    def _add(time_val: Any, transition: Any = None, duration_val: Any = None) -> None:
        if time_val is None:
            return
        try:
            t = float(time_val)
        except (TypeError, ValueError):
            return
        if not math.isfinite(t) or t <= 0.0:
            return
        kind, trans_dur = _parse_boundary_transition(transition, duration_val)
        entries.append(
            {
                "time_sec": round(t, 6),
                "transition": kind,
                "transition_duration_sec": round(trans_dur, 6),
            }
        )

    def _ingest_list(items: Sequence[Any]) -> None:
        for item in items:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                _add(item)
            elif isinstance(item, dict):
                t_val = None
                for k in ("time_sec", "time", "t", "start_sec", "timelineStartSec"):
                    if item.get(k) is not None:
                        t_val = item[k]
                        break
                raw_trans = item.get("transition") or item.get("type") or item.get("kind")
                raw_dur = None
                for k in (
                    "transition_duration_sec",
                    "transitionDurationSec",
                    "duration_sec",
                    "duration",
                    "xfadeDurationSec",
                    "crossfade_sec",
                ):
                    if item.get(k) is not None:
                        raw_dur = item[k]
                        break
                _add(t_val, raw_trans, raw_dur)

    if template_plan is not None:
        plan_obj: dict[str, Any]
        if isinstance(template_plan, (Path, str)):
            plan_obj = json.loads(Path(template_plan).read_text(encoding="utf-8"))
        else:
            plan_obj = dict(template_plan)

        segments = plan_obj.get("segments")
        if isinstance(segments, list):
            cum_t = 0.0
            for idx, seg in enumerate(segments):
                if not isinstance(seg, dict):
                    continue
                t_val = None
                for k in ("timelineStartSec", "start_sec", "startSec"):
                    if seg.get(k) is not None:
                        t_val = seg[k]
                        break
                if t_val is None:
                    t_val = cum_t
                try:
                    t_float = float(t_val)
                except (TypeError, ValueError):
                    t_float = cum_t
                raw_trans = (
                    seg.get("transition")
                    or seg.get("transitionType")
                    or seg.get("transition_type")
                )
                raw_dur = None
                for k in (
                    "transitionDurationSec",
                    "transition_duration_sec",
                    "xfadeDurationSec",
                    "crossfade_sec",
                ):
                    if seg.get(k) is not None:
                        raw_dur = seg[k]
                        break
                if not (idx == 0 and t_float <= 0.0):
                    _add(t_float, raw_trans, raw_dur)
                seg_dur = seg.get("duration")
                if seg_dur is None:
                    seg_dur = seg.get("durationSec") or seg.get("duration_sec")
                try:
                    cum_t = t_float + float(seg_dur) if seg_dur is not None else t_float
                except (TypeError, ValueError):
                    cum_t = t_float

        for top_key in ("beat_boundaries", "boundaries"):
            top_val = plan_obj.get(top_key)
            if isinstance(top_val, list):
                _ingest_list(top_val)

    if beat_boundaries is not None:
        _ingest_list(beat_boundaries)

    if not entries:
        return []

    entries.sort(key=lambda e: (e["time_sec"], -e["transition_duration_sec"]))
    deduped: list[dict[str, Any]] = []
    for entry in entries:
        if deduped and abs(entry["time_sec"] - deduped[-1]["time_sec"]) <= 1e-6:
            if entry["transition_duration_sec"] > deduped[-1]["transition_duration_sec"]:
                deduped[-1] = entry
        else:
            deduped.append(entry)
    return deduped


def _analyze_motion_window(
    mads: list[float],
    start_s: float,
    *,
    fps: float = 30.0,
    beat_boundaries: Sequence[float | int | dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Classify one sampled window from its frame-to-frame MAD series.

    A smooth sinusoidal bounce (e.g. a character bobbing with period ~0.84s)
    drives MAD toward zero at each turning point, so the frame right after the
    dip can be >=3x the dip frame even though the motion is continuous. Those
    jumps are exempted only when the whole window looks like smooth
    oscillation (low p90/median, bounded max, almost no exact-dup frames) AND
    the jump itself is V-shaped: MAD was descending into the dip and keeps
    rising after the jump frame, which is still below p90 (ramping up, not a
    peak). Real stair-stepping jumps land on a peak and drop straight back to
    a held/duplicated frame, so they never match the V shape and still count.
    The raw adjacent-jump count is kept for reporting continuity; the jitter
    decision uses the effective (non-exempt) count.

    When ``beat_boundaries`` is explicitly provided (even empty ``[]``), only
    declared beat/scene boundaries may exempt jumps (never inferred from MAD
    spikes):
    - Hard cut: at most ONE ``>=3x`` jump per boundary whose frame midpoint
      falls within ``±1 frame`` around the boundary timestamp.
    - Declared crossfade/dissolve/xfade with positive duration: ``>=3x`` jumps
      falling within ``[boundary - 0.5*frame_dur, boundary + duration + 0.5*frame_dur]``
      (exact width ``duration + 1 frame``).

    When ``beat_boundaries`` is ``None``, the legacy #12627 single isolated
    cut-frame heuristic is preserved for backward compatibility.
    """
    sm = sorted(mads)
    n = len(sm)
    med = sm[n // 2]
    p90 = sm[int(0.90 * (n - 1))]
    p95 = sm[int(0.95 * (n - 1))]
    p98 = sm[int(0.98 * (n - 1))]
    mx = sm[-1]
    exact_dup = sum(1 for m in mads if m == 0.0)
    exact_dup_ratio = round(exact_dup / n, 4)

    eff_fps = float(fps) if (fps and fps > 0) else 30.0
    frame_dur = 1.0 / eff_fps
    eps = 1e-6
    norm_boundaries = (
        normalize_beat_boundaries(beat_boundaries=beat_boundaries)
        if beat_boundaries is not None
        else None
    )

    is_static = p90 < 0.05
    jump_indices: list[int] = []
    if not is_static:
        jump_indices = [
            i
            for i in range(1, len(mads))
            if mads[i] >= 2.0 and mads[i] >= 3.0 * max(mads[i - 1], 0.1)
        ]

    known_exempt: dict[int, tuple[str, float]] = {}
    if norm_boundaries is not None and not is_static:
        for b_spec in norm_boundaries:
            b = b_spec["time_sec"]
            trans = b_spec["transition"]
            trans_dur = b_spec["transition_duration_sec"]
            if trans_dur > 0.0:
                lo = b - 0.5 * frame_dur - eps
                hi = b + trans_dur + 0.5 * frame_dur + eps
                for i in jump_indices:
                    t_mid = start_s + (i + 0.5) * frame_dur
                    if lo <= t_mid <= hi:
                        known_exempt.setdefault(i, (f"known_{trans}", b))
            else:
                candidates = [
                    i
                    for i in jump_indices
                    if i not in known_exempt
                    and abs((start_s + (i + 0.5) * frame_dur) - b) <= frame_dur + eps
                ]
                if candidates:
                    best = min(
                        candidates,
                        key=lambda idx: (
                            abs((start_s + (idx + 0.5) * frame_dur) - b),
                            -mads[idx],
                        ),
                    )
                    known_exempt[best] = ("known_hard_cut", b)

    jump_3x_count = 0
    jump_3x_ratio = 0.0
    jump_3x_effective_count = 0
    jump_3x_effective_ratio = 0.0
    jump_3x_exempt_count = 0
    boundary_jump_exempt_count = 0
    jump_3x_details: list[dict[str, Any]] = []
    p90_p50_ratio = round(p90 / max(med, 0.05), 2) if not is_static else 1.0
    hard_cut_excluded_count = 0
    mx_for_smooth = mx
    if norm_boundaries is not None:
        hard_cut_excluded_count = len(known_exempt)
        if known_exempt:
            remaining = [mads[k] for k in range(n) if k not in known_exempt]
            mx_for_smooth = max(remaining) if len(remaining) >= 3 else mx
    elif med > 0 and n >= 3 and mx >= 4.0 * med:
        cut_idx = mads.index(mx)
        neighbours = [
            mads[cut_idx - 1] if cut_idx > 0 else None,
            mads[cut_idx + 1] if cut_idx + 1 < n else None,
        ]
        second_max = sm[-2]
        if second_max < 2.5 * med and all(
            v is None or v < 2.5 * med for v in neighbours
        ):
            hard_cut_excluded_count = 1
            mx_for_smooth = second_max
    smooth_oscillation = (
        not is_static
        and med > 0
        and p90_p50_ratio <= 2.0
        and mx_for_smooth < 2.5 * med
        and exact_dup_ratio < 0.05
    )
    jitter = False
    reasons: list[str] = []

    if not is_static:
        for i in jump_indices:
            jump_3x_count += 1
            t_i = start_s + i * frame_dur
            t_end = t_i + frame_dur
            t_mid = t_i + 0.5 * frame_dur
            nearest_b: float | None = None
            dist_sec: float | None = None
            abs_dist_frames: float | None = None
            if norm_boundaries:
                nearest_b = min(
                    (b["time_sec"] for b in norm_boundaries),
                    key=lambda b: abs(t_mid - b),
                )
                dist_sec = t_mid - nearest_b
                abs_dist_frames = abs(dist_sec) / frame_dur

            turning_point = (
                smooth_oscillation
                and i >= 2
                and i + 1 < len(mads)
                and mads[i - 2] > mads[i - 1]
                and mads[i + 1] > mads[i]
                and mads[i] < p90
            )
            if i in known_exempt:
                exempt = True
                exempt_reason: str | None = known_exempt[i][0]
                jump_3x_exempt_count += 1
                boundary_jump_exempt_count += 1
            elif turning_point:
                exempt = True
                exempt_reason = "smooth_turning_point"
                jump_3x_exempt_count += 1
            else:
                exempt = False
                exempt_reason = None
                jump_3x_effective_count += 1

            jump_3x_details.append(
                {
                    "frame_index": i,
                    "start_sec": round(t_i, 4),
                    "end_sec": round(t_end, 4),
                    "mid_sec": round(t_mid, 4),
                    "prev_mad": round(mads[i - 1], 4),
                    "mad": round(mads[i], 4),
                    "ratio_vs_prev": round(mads[i] / max(mads[i - 1], 0.1), 2),
                    "exempt": exempt,
                    "exempt_reason": exempt_reason,
                    "nearest_boundary_sec": round(nearest_b, 4) if nearest_b is not None else None,
                    "distance_to_nearest_boundary_sec": round(dist_sec, 4) if dist_sec is not None else None,
                    "abs_distance_frames": round(abs_dist_frames, 2) if abs_dist_frames is not None else None,
                }
            )
        jump_3x_ratio = round(jump_3x_count / max(1, len(mads) - 1), 4)
        jump_3x_effective_ratio = round(jump_3x_effective_count / max(1, len(mads) - 1), 4)
        if jump_3x_effective_count >= 5 and jump_3x_effective_ratio >= 0.05:
            jitter = True
            reasons.append(
                f"periodic >=3x MAD jumps ({jump_3x_effective_count}/{len(mads)-1} = {jump_3x_effective_ratio:.1%})"
            )
        if p90 >= 1.0 and (med >= 0.15 or jump_3x_effective_count >= 3) and exact_dup >= 3 and exact_dup_ratio >= 0.05:
            jitter = True
            reasons.append(f"stuck exact-dup frames during motion ({exact_dup}/{n} = {exact_dup_ratio:.1%})")
        if med >= 0.3 and p90 >= 3.0 and p90_p50_ratio >= 4.0 and jump_3x_effective_count >= 4:
            jitter = True
            reasons.append(f"high p90/median MAD ratio ({p90_p50_ratio}x)")

    return {
        "start_sec": start_s,
        "fps": round(eff_fps, 3),
        "frames_analyzed": n + 1,
        "median_mad": round(med, 3),
        "p90_mad": round(p90, 3),
        "p95_mad": round(p95, 3),
        "p98_mad": round(p98, 3),
        "max_mad": round(mx, 3),
        "hard_cut_excluded_count": hard_cut_excluded_count,
        "boundary_jump_exempt_count": boundary_jump_exempt_count,
        "known_boundaries_in_window": [
            round(b["time_sec"], 4)
            for b in (norm_boundaries or [])
            if start_s - frame_dur <= b["time_sec"] <= start_s + n * frame_dur + frame_dur
        ],
        "max_mad_excluding_hard_cut": round(mx_for_smooth, 3),
        "p90_p50_ratio": p90_p50_ratio,
        "exact_dup_frames": exact_dup,
        "exact_dup_ratio": exact_dup_ratio,
        "jump_3x_count": jump_3x_count,
        "jump_3x_ratio": jump_3x_ratio,
        "jump_3x_effective_count": jump_3x_effective_count,
        "jump_3x_effective_ratio": jump_3x_effective_ratio,
        "jump_3x_exempt_count": jump_3x_exempt_count,
        "jump_3x_details": jump_3x_details,
        "smooth_oscillation": smooth_oscillation,
        "static": is_static,
        "jitter_detected": jitter,
        "reasons": reasons,
    }


def check_motion_smoothness(
    mp4_path: Path,
    duration_sec: float | None = None,
    width: int | None = None,
    height: int | None = None,
    window_sec: float = 4.0,
    crop_size: int = 256,
    fps: float | None = None,
    beat_boundaries: Sequence[float | int | dict[str, Any]] | None = None,
    template_plan: dict[str, Any] | Path | str | None = None,
) -> dict[str, Any]:
    """Sample start/mid/late windows and detect zoompan stair-stepping jitter via frame-to-frame MAD."""
    dur = duration_sec if duration_sec is not None else probe_media_duration(mp4_path)
    if dur is None or dur < 0.8:
        return {"checked": False, "status": "skipped", "reason": "duration_too_short", "windows": []}

    has_boundaries = beat_boundaries is not None or template_plan is not None
    if fps and fps > 0:
        eff_fps = float(fps)
    elif has_boundaries:
        probed_fps = probe_media_streams(mp4_path).get("fps")
        eff_fps = float(probed_fps) if (probed_fps and float(probed_fps) > 0) else 30.0
    else:
        eff_fps = 30.0

    norm_boundaries = (
        normalize_beat_boundaries(beat_boundaries=beat_boundaries, template_plan=template_plan)
        if has_boundaries
        else None
    )

    cw = min(width or crop_size, crop_size)
    ch = min(height or crop_size, crop_size)
    cw = max(16, cw - (cw % 2))
    ch = max(16, ch - (ch % 2))

    if dur <= window_sec + 1.5:
        starts = [0.0]
        win_len = min(dur, window_sec)
    else:
        win_len = window_sec
        candidates = [
            round(min(1.0, dur * 0.05), 2),
            round(max(0.0, dur * 0.50 - win_len / 2.0), 2),
            round(max(0.0, min(dur - win_len - 0.5, dur * 0.85)), 2),
        ]
        starts = []
        for s in candidates:
            if not starts or s - starts[-1] >= win_len * 0.75:
                starts.append(s)

    windows: list[dict[str, Any]] = []
    jitter_windows: list[dict[str, Any]] = []
    for start_s in starts:
        mads = _compute_window_frame_mads(mp4_path, start_s, win_len, cw, ch)
        if len(mads) < 10:
            continue
        win_info = _analyze_motion_window(
            mads,
            start_s,
            fps=eff_fps,
            beat_boundaries=norm_boundaries,
        )
        windows.append(win_info)
        if win_info["jitter_detected"]:
            jitter_windows.append(win_info)

    static_windows_count = sum(1 for w in windows if w["static"] or w["median_mad"] < 0.08)
    win_total = len(windows)
    static_window_ratio = round(static_windows_count / win_total, 4) if win_total else 0.0
    mean_exact_dup_ratio = (
        round(sum(float(w["exact_dup_ratio"]) for w in windows) / win_total, 4) if win_total else 0.0
    )
    if not win_total:
        slideshow_risk = "unknown"
    elif static_window_ratio >= 0.66 or mean_exact_dup_ratio >= 0.80:
        slideshow_risk = "high"
    elif static_windows_count >= 1 or mean_exact_dup_ratio >= 0.45:
        slideshow_risk = "medium"
    else:
        slideshow_risk = "low"

    status = "fail" if jitter_windows else "pass"
    return {
        "checked": True,
        "status": status,
        "crop": f"{cw}x{ch}",
        "fps": round(eff_fps, 3),
        "beat_boundaries_count": len(norm_boundaries) if norm_boundaries is not None else 0,
        "beat_boundaries": norm_boundaries or [],
        "windows": windows,
        "jitter_windows_count": len(jitter_windows),
        "static_windows_count": static_windows_count,
        "static_window_ratio": static_window_ratio,
        "mean_exact_dup_ratio": mean_exact_dup_ratio,
        "slideshow_risk": slideshow_risk,
    }


_CJK_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]")


def required_reading_seconds(
    text: str,
    latin_cps: float = 15.0,
    cjk_cps: float = 4.5,
    pad_sec: float = 0.45,
    min_sec: float = 0.75,
) -> float:
    """Minimum seconds an on-screen text/subtitle cue should stay visible (MIT readcheck formula)."""
    clean = re.sub(r"\s+", "", re.sub(r"\{[^}]*\}", "", str(text or "")))
    if not clean:
        return min_sec
    cjk_count = len(_CJK_CHAR_RE.findall(clean))
    other_count = max(0, len(clean) - cjk_count)
    return round(max(min_sec, cjk_count / cjk_cps + other_count / latin_cps + pad_sec), 3)


def extend_caption_reading_time(
    cues: list[dict[str, Any]],
    *,
    max_line_chars: int = 42,
    pad_sec: float = 0.45,
) -> list[dict[str, Any]]:
    """Improve readability while bounding movement relative to the aligned narration."""
    if not cues:
        return []

    def minimum(text: str) -> int:
        plain = " ".join(text.split())
        seconds = required_reading_seconds(plain, pad_sec=pad_sec) if len(plain) >= 18 else 0.75
        return math.ceil(max(seconds, len(plain) / 21) * 100 - 1e-8)

    adjusted = [cue.copy() for cue in cues]
    index = 0
    while index < len(adjusted):
        cue = adjusted[index]
        if cue["end_sec"] - cue["start_sec"] < 1.0:
            options = []
            for first in (index - 1, index):
                if not 0 <= first < len(adjusted) - 1:
                    continue
                left, right = adjusted[first:first + 2]
                if (left.get("beat_idx") != right.get("beat_idx")
                        or left.get("style") != right.get("style")
                        or abs(left["end_sec"] - right["start_sec"]) > 0.20):
                    continue
                lines = _wrap_words_nfc(f'{left["text"]} {right["text"]}', max_line_chars)
                duration = round((right["end_sec"] - left["start_sec"]) * 100)
                if len(lines) > 2 or any(len(line) > max_line_chars for line in lines):
                    continue
                text = "\n".join(lines)
                if minimum(text) - duration <= 25 and len(" ".join(lines)) <= 21 * duration / 100:
                    options.append((minimum(text) - duration, first, dict(left, text=text, end_sec=right["end_sec"])))
            if options:
                _, first, merged = min(options, key=lambda item: item[0])
                adjusted[first:first + 2] = [merged]
                index = first + 1
                continue
        index += 1

    original = [[round(cue["start_sec"] * 100), round(cue["end_sec"] * 100)] for cue in adjusted]
    times = [span.copy() for span in original]
    needed = [minimum(cue["text"]) for cue in adjusted]
    # Use adjacent empty time first, then borrow surplus across contiguous
    # same-style cues without moving any aligned edge by more than 850 ms
    # (safely within the 1.0 s validate_ass_audio_sync limit).
    max_shift = 85
    for i, (start, end) in enumerate(times):
        missing = max(0, needed[i] - (end - start))
        lower = times[i - 1][1] if i else start
        upper = times[i + 1][0] if i + 1 < len(times) else end
        early = min(max_shift, missing, max(0, start - lower))
        late = min(max_shift, missing - early, max(0, upper - end))
        times[i] = [start - early, end + late]

    order = sorted(
        (i for i in range(len(times)) if (times[i][1] - times[i][0]) < needed[i]),
        key=lambda i: (times[i][1] - times[i][0], needed[i] - (times[i][1] - times[i][0])),
    )
    for i in order:
        need = needed[i] - (times[i][1] - times[i][0])
        if need <= 0:
            continue
        for j in range(i - 1, -1, -1):
            if need <= 0 or adjusted[j].get("style") != adjusted[i].get("style"):
                break
            surp_j = (times[j][1] - times[j][0]) - needed[j]
            gap_after_j = times[j + 1][0] - times[j][1]
            avail = max(0, surp_j) + max(0, gap_after_j)
            if avail <= 0:
                continue
            room = avail
            for k in range(j + 1, i + 1):
                room = min(room, times[k][0] - (original[k][0] - max_shift))
                if k > j + 1:
                    room = min(room, times[k - 1][1] - (original[k - 1][1] - max_shift))
                elif gap_after_j == 0:
                    room = min(room, times[j][1] - (original[j][1] - max_shift))
            take = min(need, room)
            if take > 0:
                times[i][0] -= take
                for k in range(i - 1, j, -1):
                    times[k][1] -= take
                    times[k][0] -= take
                if gap_after_j < take:
                    times[j][1] -= take - gap_after_j
                need -= take
        for j in range(i + 1, len(times)):
            if need <= 0 or adjusted[j].get("style") != adjusted[i].get("style"):
                break
            surp_j = (times[j][1] - times[j][0]) - needed[j]
            gap_before_j = times[j][0] - times[j - 1][1]
            avail = max(0, surp_j) + max(0, gap_before_j)
            if avail <= 0:
                continue
            room = avail
            for k in range(i, j):
                room = min(room, (original[k][1] + max_shift) - times[k][1])
                if k + 1 < j:
                    room = min(room, (original[k + 1][0] + max_shift) - times[k + 1][0])
                elif gap_before_j == 0:
                    room = min(room, (original[j][0] + max_shift) - times[j][0])
            take = min(need, room)
            if take > 0:
                times[i][1] += take
                for k in range(i + 1, j):
                    times[k][0] += take
                    times[k][1] += take
                if gap_before_j < take:
                    times[j][0] += take - gap_before_j
                need -= take
    return [dict(cue, start_sec=start / 100, end_sec=end / 100)
            for cue, (start, end) in zip(adjusted, times)]


_VIRAL_SUB_FOUR_WORD_MAX_CHARS = 22


def viral_sub_four_word_allowance(
    words: list[str],
    span_sec: float,
    min_sec: float = 0.75,
) -> int:
    """Return the minimum 4-word ViralSub cues needed when 2–3-word cues cannot fit span_sec."""
    if not words or span_sec <= 0:
        return 0
    sentence_lengths: list[int] = []
    cur_len = 0
    for word in words:
        cur_len += 1
        if word.rstrip('”")').endswith(tuple(_SENTENCE_END_CHARS)):
            sentence_lengths.append(cur_len)
            cur_len = 0
    if cur_len:
        sentence_lengths.append(cur_len)

    min_cues_2_3 = sum(1 if n <= 3 else math.ceil(n / 3) for n in sentence_lengths)
    if min_cues_2_3 * min_sec <= span_sec + 1e-9:
        return 0

    max_cues = math.floor((span_sec + 1e-9) / min_sec)
    deficit = min_cues_2_3 - max_cues
    if deficit <= 0:
        return 0

    dp: dict[int, int] = {0: 0}
    for n in sentence_lengths:
        c3 = 1 if n <= 3 else math.ceil(n / 3)
        per_sentence: dict[int, int] = {}
        for k4 in range(0, n // 4 + 1):
            rem = n - 4 * k4
            if rem == 1:
                continue
            c_with_k4 = k4 + (0 if rem == 0 else math.ceil(rem / 3))
            saved = c3 - c_with_k4
            if saved >= 0 and (saved not in per_sentence or k4 < per_sentence[saved]):
                per_sentence[saved] = k4
        next_dp: dict[int, int] = {}
        for total_saved, total_k4 in dp.items():
            for s_saved, s_k4 in per_sentence.items():
                ns = total_saved + s_saved
                nk = total_k4 + s_k4
                if ns not in next_dp or nk < next_dp[ns]:
                    next_dp[ns] = nk
        dp = next_dp
    return min((k4 for saved, k4 in dp.items() if saved >= deficit), default=0)


def check_ass_reading_speed(
    ass_path: Path,
    max_cps: float = 21.0,
    latin_cps: float = 15.0,
    cjk_cps: float = 4.5,
    pad_sec: float = 0.45,
    min_sec: float = 0.75,
    max_reported_cues: int | None = 15,
) -> dict[str, Any]:
    """Audit ASS cues for unreadable fast-flashing captions (adapted from MIT readcheck)."""
    if not ass_path.exists():
        raise FileNotFoundError(f"ASS subtitle file missing: {ass_path}")
    _wrap, dialogues, _play_res = _parse_ass_dialogues(ass_path)
    flashed: list[dict[str, Any]] = []
    peak_cps = 0.0
    for idx, d in enumerate(dialogues, start=1):
        dur = round(float(d["end_sec"]) - float(d["start_sec"]), 3)
        plain = re.sub(r"\{[^}]*\}", "", d["text"].replace(r"\N", " ")).strip()
        if not plain or dur <= 0:
            continue
        cps = len(plain) / dur
        peak_cps = max(peak_cps, cps)
        needed = required_reading_seconds(plain, latin_cps=latin_cps, cjk_cps=cjk_cps, pad_sec=pad_sec, min_sec=min_sec)
        reasons = []
        if cps > max_cps:
            reasons.append("over_max_cps")
        if dur + 1e-6 < min_sec:
            reasons.append("shorter_than_minimum")
        if len(plain) >= 18 and dur + 1e-6 < needed:
            reasons.append("shorter_than_reading_formula")
        if reasons:
            flashed.append(
                {
                    "cue": idx,
                    "start_sec": round(float(d["start_sec"]), 2),
                    "duration_sec": dur,
                    "needed_sec": needed,
                    "cps": round(cps, 2),
                    "reasons": reasons,
                    "text": plain[:60],
                }
            )
    warnings: list[str] = []
    if flashed:
        warnings.append(
            f"Reading-speed audit flagged {len(flashed)}/{len(dialogues)} fast-flashing ASS cues "
            f"(first: cue #{flashed[0]['cue']} {flashed[0]['duration_sec']}s @ {flashed[0]['cps']} CPS, needs >={flashed[0]['needed_sec']}s)"
        )
    return {
        "checked": True,
        "total_cues": len(dialogues),
        "flashed_count": len(flashed),
        "flashed_cues": flashed[:max_reported_cues],
        "max_cps": round(peak_cps, 3),
        "status": "warn" if flashed else "pass",
        "warnings": warnings,
    }


def check_ass_safe_zone(
    ass_path: Path,
    expected_resolution: str = "1080x1920",
) -> dict[str, Any]:
    """Verify 9:16 vertical ASS subtitles clear YouTube Shorts / TikTok / Reels UI dead-zones."""
    if not ass_path.exists():
        raise FileNotFoundError(f"ASS subtitle file missing: {ass_path}")
    exp_w, exp_h = (int(x) for x in expected_resolution.split("x"))
    if exp_w >= exp_h:
        return {
            "checked": False,
            "is_vertical": False,
            "status": "not_applicable",
            "yt_shorts_ready": True,
            "tiktok_reels_ready": True,
            "violations": [],
            "warnings": [],
        }

    raw_lines = ass_path.read_text(encoding="utf-8").splitlines()
    play_w, play_h = exp_w, exp_h
    style_fmt: list[str] = []
    styles: dict[str, dict[str, int]] = {}
    used_styles: set[str] = set()
    violations: list[dict[str, Any]] = []
    warnings: list[str] = []

    min_bottom_v = max(40, round(180 * play_h / 1920))
    min_side_lr = max(20, round(60 * play_w / 1080))
    right_icon_x = play_w - max(30, round(90 * play_w / 1080))

    cue_idx = 0
    for raw in raw_lines:
        ln = raw.strip()
        if ln.startswith("PlayResX:"):
            try:
                play_w = int(ln.split(":", 1)[1].strip())
                min_side_lr = max(20, round(60 * play_w / 1080))
                right_icon_x = play_w - max(30, round(90 * play_w / 1080))
            except ValueError:
                pass
        elif ln.startswith("PlayResY:"):
            try:
                play_h = int(ln.split(":", 1)[1].strip())
                min_bottom_v = max(40, round(180 * play_h / 1920))
            except ValueError:
                pass
        elif ln.startswith("Format:") and not style_fmt and "Alignment" in ln and "MarginV" in ln:
            style_fmt = [c.strip() for c in ln.split(":", 1)[1].split(",")]
        elif ln.startswith("Style:") and style_fmt:
            vals = [c.strip() for c in ln.split(":", 1)[1].split(",")]
            if len(vals) >= len(style_fmt):
                row = dict(zip(style_fmt, vals))
                sname = row.get("Name", "Default")
                try:
                    styles[sname] = {
                        "alignment": int(row.get("Alignment", "2")),
                        "margin_l": int(row.get("MarginL", "0")),
                        "margin_r": int(row.get("MarginR", "0")),
                        "margin_v": int(row.get("MarginV", "0")),
                    }
                except ValueError:
                    pass
        elif ln.startswith("Dialogue:"):
            parts = ln.split(",", 9)
            if len(parts) < 10:
                continue
            cue_idx += 1
            st_name = parts[3].strip() or "Default"
            used_styles.add(st_name)
            st_meta = styles.get(st_name, {"alignment": 2, "margin_l": 0, "margin_r": 0, "margin_v": 0})
            try:
                ov_l = int(parts[5].strip())
                ov_r = int(parts[6].strip())
                ov_v = int(parts[7].strip())
            except ValueError:
                ov_l = ov_r = ov_v = 0
            eff_v = ov_v if ov_v > 0 else st_meta["margin_v"]
            raw_txt = parts[9]
            pos_m = re.search(r"\\pos\(\s*([\d.]+)\s*,\s*([\d.]+)\s*\)", raw_txt)
            if pos_m:
                px, py = float(pos_m.group(1)), float(pos_m.group(2))
                if py > play_h - min_bottom_v:
                    violations.append(
                        {"cue": cue_idx, "reason": f"9:16 safe-zone bottom UI collision: \\pos y={py} > {play_h - min_bottom_v}"}
                    )
                if px > right_icon_x and py > play_h * 0.35:
                    violations.append(
                        {"cue": cue_idx, "reason": f"9:16 safe-zone right-rail icon collision: \\pos x={px} > {right_icon_x}"}
                    )
            elif ov_v > 0 and st_meta["alignment"] in (1, 2, 3) and eff_v < min_bottom_v:
                violations.append(
                    {"cue": cue_idx, "reason": f"9:16 safe-zone MarginV override {eff_v} < {min_bottom_v}"}
                )

    tiktok_sub_v = round(SUB_MARGIN_V_MULTIPLATFORM * play_h / 1920)
    tiktok_cta_v = round(CTA_MARGIN_V_MULTIPLATFORM * play_h / 1920)
    tiktok_lr = round(MARGIN_LR_MULTIPLATFORM * play_w / 1080)
    tiktok_ready = True

    for st_name in sorted(used_styles):
        st_meta = styles.get(st_name)
        if not st_meta:
            continue
        if st_meta["margin_l"] < min_side_lr or st_meta["margin_r"] < min_side_lr:
            violations.append(
                {
                    "cue": 0,
                    "style": st_name,
                    "reason": f"9:16 safe-zone Style '{st_name}' MarginL/R ({st_meta['margin_l']}/{st_meta['margin_r']}) < {min_side_lr}",
                }
            )
        if st_meta["alignment"] in (1, 2, 3) and st_meta["margin_v"] < min_bottom_v:
            violations.append(
                {
                    "cue": 0,
                    "style": st_name,
                    "reason": f"9:16 safe-zone Style '{st_name}' MarginV={st_meta['margin_v']} < {min_bottom_v} (covered by Shorts/TikTok bottom UI)",
                }
            )
        req_v = tiktok_cta_v if st_name == "CTA" else tiktok_sub_v
        if st_meta["alignment"] in (1, 2, 3) and (
            st_meta["margin_v"] < req_v or st_meta["margin_r"] < tiktok_lr
        ):
            tiktok_ready = False

    if not violations and not tiktok_ready:
        warnings.append(
            f"9:16 ASS passes YT Shorts safe-zone, but uses standard margins (< MarginV {tiktok_sub_v} / MarginR {tiktok_lr}); "
            "use safe_zone='multiplatform' when cross-posting to TikTok/Reels."
        )

    return {
        "checked": True,
        "is_vertical": True,
        "status": "fail" if violations else "pass",
        "play_res": f"{play_w}x{play_h}",
        "yt_shorts_ready": len(violations) == 0,
        "tiktok_reels_ready": len(violations) == 0 and tiktok_ready,
        "violations": violations,
        "warnings": warnings,
    }


def check_ass_cues_quality(
    dialogues: list[dict[str, Any]],
    *,
    expected_resolution: str = "1920x1080",
    max_chars_per_line: int | None = None,
    max_lines: int = 2,
) -> tuple[list[dict[str, Any]], int]:
    """Run exact ASS cue layout and quality checks shared by CĐ3 fail-fast and self_review_render."""
    exp_w, exp_h = (int(x) for x in expected_resolution.split("x"))
    char_limit = max_chars_per_line if max_chars_per_line is not None else (28 if exp_w < exp_h else 44)
    bad_lines: list[dict[str, Any]] = []
    prev_default_plain: str | None = None
    wrap_check_limit = max(10, char_limit - 2)
    max_line_chars = 0
    viral_dialogues = [d for d in dialogues if d["style"] == "ViralSub"]
    viral_four_word_allowance = 0
    if viral_dialogues:
        viral_words = [
            w
            for vd in viral_dialogues
            for w in re.sub(
                r"\{[^}]*\}",
                "",
                " ".join(unicodedata.normalize("NFC", ln.strip()) for ln in vd["text"].split(r"\N") if ln.strip()),
            ).split()
        ]
        viral_span_sec = max(d["end_sec"] for d in viral_dialogues) - min(d["start_sec"] for d in viral_dialogues)
        viral_four_word_allowance = viral_sub_four_word_allowance(viral_words, viral_span_sec, min_sec=0.75)
    viral_four_word_cues: list[tuple[int, str]] = []
    for idx, d in enumerate(dialogues, start=1):
        st = d["style"]
        if r"\\N" in d["text"]:
            bad_lines.append({"cue": idx, "reason": r"escaped double-backslash \\N in cue", "text": d["text"]})
        sub_lines = [unicodedata.normalize("NFC", ln.strip()) for ln in d["text"].split(r"\N")]
        if len(sub_lines) > max_lines:
            bad_lines.append({"cue": idx, "reason": f"{len(sub_lines)} lines > {max_lines}", "text": d["text"]})
        for ln in sub_lines:
            if len(ln) > max_line_chars:
                max_line_chars = len(ln)
            if len(ln) > char_limit:
                bad_lines.append({"cue": idx, "reason": f"{len(ln)} chars > {char_limit}", "line": ln})

        plain = " ".join(ln for ln in sub_lines if ln).strip()
        if st == "ViralSub":
            words = re.sub(r"\{[^}]*\}", "", plain).split()
            if len(words) == 4:
                if viral_four_word_allowance == 0:
                    bad_lines.append({"cue": idx, "reason": "ViralSub requires 2–3 words", "text": plain})
                else:
                    viral_four_word_cues.append((idx, plain))
                    if len(plain) > _VIRAL_SUB_FOUR_WORD_MAX_CHARS:
                        bad_lines.append(
                            {
                                "cue": idx,
                                "reason": f"ViralSub 4-word exception cue exceeds {_VIRAL_SUB_FOUR_WORD_MAX_CHARS} chars",
                                "text": plain,
                            }
                        )
                    elif any(word.rstrip('”")').endswith(tuple(_SENTENCE_END_CHARS)) for word in words[:-1]):
                        bad_lines.append({"cue": idx, "reason": "ViralSub crosses a sentence boundary", "text": plain})
                    elif words[-1][-1] not in _SENTENCE_END_CHARS + _CLAUSE_END_CHARS and (
                        _strip_edge_punct(words[-1]).lower() == "một"
                    ):
                        bad_lines.append({"cue": idx, "reason": "ViralSub ends with dangling 'một'", "text": plain})
            elif not 2 <= len(words) <= 3:
                bad_lines.append({"cue": idx, "reason": "ViralSub requires 2–3 words", "text": plain})
            elif any(word.rstrip('”")').endswith(tuple(_SENTENCE_END_CHARS)) for word in words[:-1]):
                bad_lines.append({"cue": idx, "reason": "ViralSub crosses a sentence boundary", "text": plain})
            elif words[-1][-1] not in _SENTENCE_END_CHARS + _CLAUSE_END_CHARS and (
                _strip_edge_punct(words[-1]).lower() == "một"
            ):
                bad_lines.append({"cue": idx, "reason": "ViralSub ends with dangling 'một'", "text": plain})
        elif st != "HookBold":
            tok_count = _count_tokens(plain)
            clean_len = len(_strip_punct_for_len(plain))
            if tok_count <= 1:
                bad_lines.append({"cue": idx, "reason": f"orphan cue ({tok_count} token)", "text": plain})
            elif clean_len < _MIN_CUE_CHARS:
                bad_lines.append(
                    {"cue": idx, "reason": f"short cue ({clean_len} chars < {_MIN_CUE_CHARS})", "text": plain}
                )
            if prev_default_plain is not None and plain:
                prev_ends_clean = prev_default_plain[-1] in (_SENTENCE_END_CHARS + _CLAUSE_END_CHARS)
                prev_words = prev_default_plain.split()
                cur_words = plain.split()
                last_w = _strip_edge_punct(prev_words[-1]).lower() if prev_words else ""
                first_w = _strip_edge_punct(cur_words[0]).lower() if cur_words else ""
                if not prev_ends_clean and first_w not in _CLAUSE_STARTERS:
                    mid_reason: str | None = None
                    if f"{last_w} {first_w}" in _COMPOUND_SET:
                        mid_reason = f"split compound word '{last_w} {first_w}'"
                    elif last_w in _DANGLING_END_WORDS:
                        mid_reason = f"mid-sentence cut after dangling word '{last_w}'"
                    elif re.search(r"[.!?…]\s+\S", prev_default_plain):
                        mid_reason = "mid-sentence cut ignoring sentence boundary in previous cue"
                    else:
                        # Check if previous cue had a usable clause boundary (>=10 chars prefix)
                        cl_parts = re.split(r"(?<=[,;:—–])\s+", prev_default_plain)
                        if len(cl_parts) > 1 and not _is_orphan_cue(cl_parts[0]):
                            mid_reason = "mid-sentence cut ignoring clause boundary in previous cue"
                        elif len(_wrap_words_nfc(f"{prev_default_plain} {plain}", wrap_check_limit)) <= max_lines:
                            mid_reason = "mid-sentence cut without clause boundary"
                    if mid_reason:
                        bad_lines.append(
                            {
                                "cue": idx,
                                "reason": mid_reason,
                                "prev": prev_default_plain,
                                "text": plain,
                            }
                        )
            prev_default_plain = plain
    if viral_four_word_allowance > 0 and len(viral_four_word_cues) > viral_four_word_allowance:
        extra_idx, extra_plain = viral_four_word_cues[viral_four_word_allowance]
        bad_lines.append(
            {
                "cue": extra_idx,
                "reason": f"ViralSub uses {len(viral_four_word_cues)} 4-word cues > minimum allowed {viral_four_word_allowance}",
                "text": extra_plain,
            }
        )
    return bad_lines, max_line_chars


def validate_ass_layout(
    ass_path: Path,
    expected_resolution: str = "1920x1080",
    max_lines: int = 2,
) -> list[dict[str, Any]]:
    """Fail-fast ASS layout and cue-quality check (CĐ3).

    Runs the exact same cue quality/layout checks as self_review_render (44 chars/line
    landscape, 28 vertical, at most max_lines lines per cue, orphan/compound/clause-boundary
    and ViralSub guards) plus safe-zone validation. Returns a list of violations (empty = pass);
    raises FileNotFoundError if the file is missing. Call this right after write_ass_subtitles
    so a bad .ass fails in seconds instead of after rendering (#2071, #13661).
    """
    if not ass_path.exists():
        raise FileNotFoundError(f"ASS subtitle file missing: {ass_path}")
    _wrap_style, dialogues, _play_res = _parse_ass_dialogues(ass_path)
    violations, _max_line_chars = check_ass_cues_quality(
        dialogues,
        expected_resolution=expected_resolution,
        max_lines=max_lines,
    )
    sz = check_ass_safe_zone(ass_path, expected_resolution=expected_resolution)
    if sz.get("violations"):
        violations.extend(sz["violations"])
    return violations


def validate_ass_audio_sync(
    ass_path: Path,
    tts_report: dict[str, Any] | Path | None = None,
    stt_words: list[dict[str, Any]] | Path | None = None,
    script_spec: dict[str, Any] | Path | None = None,
    intro_offset_sec: float = 0.0,
    max_drift_sec: float = 1.0,
    audio_dur: float | None = None,
) -> dict[str, Any]:
    """Compare ASS narration cue timestamps against real TTS chunk ends or STT word anchors.

    Returns a structured dict; ``status == "fail"`` if any chunk drifts by ``|Δ| > max_drift_sec``.
    """
    if isinstance(tts_report, Path):
        tts_report = json.loads(tts_report.read_text(encoding="utf-8"))
    if isinstance(script_spec, Path):
        script_spec = json.loads(script_spec.read_text(encoding="utf-8"))
    if isinstance(stt_words, Path):
        raw_stt = json.loads(stt_words.read_text(encoding="utf-8"))
        stt_words = raw_stt.get("words") if isinstance(raw_stt, dict) else raw_stt

    has_tts_chunks = bool(isinstance(tts_report, dict) and tts_report.get("chunks"))
    has_stt_words = bool(isinstance(stt_words, list) and stt_words)
    if not has_tts_chunks and not has_stt_words:
        return {"checked": False, "status": "skipped", "reason": "no_sync_anchors"}

    _ws, dialogues, _pr = _parse_ass_dialogues(ass_path)
    is_vi = not str((script_spec or {}).get("language") or (tts_report or {}).get("lang") or "vi").lower().startswith("en")
    if isinstance(tts_report, dict) and tts_report.get("provider") == "kokoro-onnx":
        is_vi = False

    cues: list[dict[str, Any]] = []
    cue_toks: list[str] = []
    tok_to_cue_pos: list[tuple[int, int, int]] = []  # (cue_list_idx, pos_in_cue, cue_tok_len)
    for idx, d in enumerate(dialogues, start=1):
        if d["style"] not in ("Default", "ViralSub"):
            continue
        plain = " ".join(ln.strip() for ln in d["text"].split(r"\N") if ln.strip()).strip()
        if not plain:
            continue
        toks = _align_norm_tokens(plain, normalize_vi=is_vi)
        if not toks:
            continue
        c_pos = len(cues)
        cues.append(
            {
                "cue": idx,
                "start_sec": round(float(d["start_sec"]) - intro_offset_sec, 3),
                "end_sec": round(float(d["end_sec"]) - intro_offset_sec, 3),
                "text": plain,
            }
        )
        for p_i, tok in enumerate(toks):
            cue_toks.append(tok)
            tok_to_cue_pos.append((c_pos, p_i, len(toks)))

    if not cues or not cue_toks:
        return {
            "checked": True,
            "status": "fail",
            "anchor_source": "tts_report_chunks" if has_tts_chunks else "stt_word_anchors",
            "max_drift_limit_sec": max_drift_sec,
            "chunks_checked": 0,
            "max_abs_delta_sec": None,
            "chunks": [],
            "violations": [{"reason": "0 Default/ViralSub cues in ASS"}],
        }

    def _sub_time_at_token(tok_idx: int) -> tuple[float, int]:
        clamped = max(0, min(len(tok_to_cue_pos) - 1, tok_idx))
        c_pos, p_i, c_len = tok_to_cue_pos[clamped]
        cue = cues[c_pos]
        frac = (p_i + 1) / float(max(1, c_len))
        t_sub = cue["start_sec"] + (cue["end_sec"] - cue["start_sec"]) * frac
        return round(t_sub, 3), int(cue["cue"])

    anchors: list[dict[str, Any]] = []
    if has_tts_chunks and isinstance(tts_report, dict):
        anchor_source = "tts_report_chunks"
        chunk_wins = _build_tts_chunk_windows(tts_report, script_spec=script_spec, audio_dur=audio_dur)
        if all(cw.get("text") for cw in chunk_wins):
            ch_toks: list[str] = []
            ch_end_tok_idx: list[int] = []
            for cw in chunk_wins:
                toks = _align_norm_tokens(str(cw["text"]), normalize_vi=is_vi)
                ch_toks.extend(toks)
                ch_end_tok_idx.append(max(0, len(ch_toks) - 1))
            sm = difflib.SequenceMatcher(None, ch_toks, cue_toks, autojunk=False)
            ch_to_cue_tok: list[int | None] = [None] * len(ch_toks)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    for k in range(i2 - i1):
                        ch_to_cue_tok[i1 + k] = j1 + k
                elif tag == "replace" and (j2 - j1) > 0:
                    n = i2 - i1
                    m = j2 - j1
                    for k in range(n):
                        ch_to_cue_tok[i1 + k] = j1 + min(m - 1, int((k + 1) * m / n) - 1 if (k + 1) * m >= n else 0)
            last_mapped = 0
            for idx_t, val in enumerate(ch_to_cue_tok):
                if val is None:
                    ch_to_cue_tok[idx_t] = last_mapped
                else:
                    last_mapped = val
            for cw, end_ti in zip(chunk_wins, ch_end_tok_idx):
                mapped_ti = ch_to_cue_tok[end_ti] if ch_to_cue_tok else 0
                t_sub, cue_num = _sub_time_at_token(int(mapped_ti or 0))
                t_voice = float(cw["end_sec"])
                delta = round(t_sub - t_voice, 3)
                anchors.append(
                    {
                        "chunk": cw["chunk"],
                        "cue": cue_num,
                        "sub_end_sec": t_sub,
                        "voice_end_sec": round(t_voice, 3),
                        "delta_sec": delta,
                    }
                )
        else:
            total_w = max(1, sum(max(1, int(cw["words"])) for cw in chunk_wins))
            cum_w = 0
            for idx_c, cw in enumerate(chunk_wins):
                cum_w += max(1, int(cw["words"]))
                target_ti = (
                    len(cue_toks) - 1
                    if idx_c == len(chunk_wins) - 1
                    else max(0, round(len(cue_toks) * cum_w / total_w) - 1)
                )
                t_sub, cue_num = _sub_time_at_token(target_ti)
                t_voice = float(cw["end_sec"])
                delta = round(t_sub - t_voice, 3)
                anchors.append(
                    {
                        "chunk": cw["chunk"],
                        "cue": cue_num,
                        "sub_end_sec": t_sub,
                        "voice_end_sec": round(t_voice, 3),
                        "delta_sec": delta,
                    }
                )
    else:
        anchor_source = "stt_word_anchors"
        assert isinstance(stt_words, list)
        stt_toks: list[str] = []
        stt_ends: list[float] = []
        for w in stt_words:
            w_end = w.get("end", w.get("end_sec"))
            if w_end is None:
                continue
            for t in _align_norm_tokens(str(w.get("word") or w.get("text") or ""), normalize_vi=is_vi):
                stt_toks.append(t)
                stt_ends.append(float(w_end))
        sm = difflib.SequenceMatcher(None, cue_toks, stt_toks, autojunk=False)
        pairs: list[tuple[int, float]] = []
        for tag, i1, i2, j1, _j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    pairs.append((i1 + k, stt_ends[j1 + k]))
        if not pairs:
            return {
                "checked": True,
                "status": "fail",
                "anchor_source": anchor_source,
                "max_drift_limit_sec": max_drift_sec,
                "chunks_checked": 0,
                "max_abs_delta_sec": None,
                "chunks": [],
                "violations": [{"reason": "0 lexical matches between ASS cues and STT words"}],
            }
        last_bucket_t = -999.0
        chunk_no = 0
        for p_idx, (cue_ti, v_end) in enumerate(pairs):
            if v_end - last_bucket_t >= 15.0 or p_idx == len(pairs) - 1:
                chunk_no += 1
                t_sub, cue_num = _sub_time_at_token(cue_ti)
                delta = round(t_sub - v_end, 3)
                anchors.append(
                    {
                        "chunk": chunk_no,
                        "cue": cue_num,
                        "sub_end_sec": t_sub,
                        "voice_end_sec": round(v_end, 3),
                        "delta_sec": delta,
                    }
                )
                last_bucket_t = v_end

    violations = [a for a in anchors if abs(float(a["delta_sec"])) > max_drift_sec]
    max_abs = round(max((abs(float(a["delta_sec"])) for a in anchors), default=0.0), 3)
    return {
        "checked": True,
        "status": "fail" if violations else "pass",
        "anchor_source": anchor_source,
        "intro_offset_sec": round(intro_offset_sec, 3),
        "max_drift_limit_sec": max_drift_sec,
        "chunks_checked": len(anchors),
        "max_abs_delta_sec": max_abs,
        "chunks": anchors,
        "violations": violations,
    }




def _format_yt_ts(sec: float) -> str:
    total = max(0, int(round(sec)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def _clean_chapter_title(raw: str, is_first: bool = False) -> str:
    s = re.sub(r"^(?:Phần\s*\d+\s*[—–\-:]\s*|Cầu\s*nối\s*[—–\-:]\s*)", "", raw.strip(), flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s).strip(" .,:;—–-")
    if is_first and s.lower() in ("", "hook", "intro", "mở đầu"):
        return "Mở đầu"
    return s[:70]


def build_youtube_chapters(
    beats: list[dict[str, Any]],
    timings: list[dict[str, Any]],
    intro_sec: float = 0.0,
    min_gap_sec: float = 25.0,
) -> list[dict[str, Any]]:
    """Build YouTube-compliant chapters (starts at 00:00, >=3 chapters, >=min_gap_sec spacing) from beat sections."""
    if not beats or not timings:
        return []
    raw_groups: list[tuple[float, str]] = []
    last_sec_name = None
    for idx, t in enumerate(timings):
        b = beats[idx] if idx < len(beats) else {}
        sec_name = str(b.get("section") or "").strip()
        if not sec_name or sec_name == last_sec_name:
            continue
        last_sec_name = sec_name
        start_s = 0.0 if not raw_groups else round(float(t.get("start_sec", 0.0)) + max(0.0, intro_sec), 2)
        raw_groups.append((start_s, sec_name))

    chapters: list[dict[str, Any]] = []
    for start_s, sec_name in raw_groups:
        if not chapters:
            title = _clean_chapter_title(sec_name, is_first=True) or "Mở đầu"
            chapters.append({"start_sec": 0.0, "time": "00:00", "title": title})
            continue
        if start_s - float(chapters[-1]["start_sec"]) < min_gap_sec:
            if len(chapters) == 1 and chapters[0]["title"] == "Mở đầu":
                cand = _clean_chapter_title(sec_name)
                if cand and cand.lower() != "mở đầu":
                    chapters[0]["title"] = f"Mở đầu — {cand}"[:70]
            continue
        title = _clean_chapter_title(sec_name)
        if title and title != chapters[-1]["title"]:
            chapters.append({"start_sec": start_s, "time": _format_yt_ts(start_s), "title": title})

    return chapters if len(chapters) >= 3 else []


def format_youtube_chapters(chapters: list[dict[str, Any]]) -> str:
    return "\n".join(f"{c['time']} {c['title']}" for c in chapters if c.get("time") and c.get("title"))


def assess_narration_coverage(
    dialogues: list[dict[str, Any]],
    total_duration_sec: float,
    intro_sec: float = 0.0,
    outro_sec: float = 0.0,
    warn_min_share: float = 0.55,
    warn_max_gap_sec: float = 10.0,
) -> dict[str, Any]:
    """Measure speech coverage ratio (narr_share) and longest silent gap inside the body window."""
    body_start = max(0.0, float(intro_sec))
    body_end = max(body_start, float(total_duration_sec) - max(0.0, float(outro_sec)))
    body_dur = body_end - body_start
    if body_dur <= 0.1:
        return {"checked": False}

    intervals: list[tuple[float, float]] = []
    for d in dialogues:
        s = max(body_start, float(d.get("start_sec", 0.0)))
        e = min(body_end, float(d.get("end_sec", 0.0)))
        if e > s:
            intervals.append((s, e))
    intervals.sort()

    merged: list[list[float]] = []
    for s, e in intervals:
        if not merged or s > merged[-1][1]:
            merged.append([s, e])
        elif e > merged[-1][1]:
            merged[-1][1] = e

    voiced_sec = sum(e - s for s, e in merged)
    narr_share = round(min(1.0, voiced_sec / body_dur), 4)

    max_gap = 0.0
    max_gap_at = body_start
    cursor = body_start
    for s, e in merged:
        gap = s - cursor
        if gap > max_gap:
            max_gap = gap
            max_gap_at = cursor
        cursor = max(cursor, e)
    tail_gap = body_end - cursor
    if tail_gap > max_gap:
        max_gap = tail_gap
        max_gap_at = cursor

    cov_warnings: list[str] = []
    if narr_share < warn_min_share:
        cov_warnings.append(f"Low narration coverage: narr_share={narr_share:.1%} (< {warn_min_share:.0%})")
    if max_gap > warn_max_gap_sec:
        cov_warnings.append(f"Long silent/unvoiced gap: {max_gap:.2f}s at t={max_gap_at:.2f}s (> {warn_max_gap_sec:.1f}s)")

    return {
        "checked": True,
        "body_duration_sec": round(body_dur, 2),
        "voiced_duration_sec": round(voiced_sec, 2),
        "narr_share": narr_share,
        "max_silent_gap_sec": round(max_gap, 2),
        "max_gap_at_sec": round(max_gap_at, 2),
        "warnings": cov_warnings,
    }


# waveform_silence_check (#4195, trả #4191): cue-based narration_coverage đo trên
# khoảng cue .ass nên báo sai khi PhoWhisper kéo end của từ cuối câu chạm sát
# start của câu sau (cue nối khít 0,00→28,58s nhưng max_silent_gap_sec vẫn 0,02).
# Chỉ số này đo trực tiếp trên waveform bằng ffmpeg silencedetect nên mới là
# khoảng lặng thật; ngưỡng -50 dBFS / tối thiểu 0,5s lấy theo chuẩn "digital
# silence" của check.py (SILENT_PEAK_DBFS / CONTENT_SILENCE_MIN).
WAVEFORM_SILENCE_NOISE_DB = -50.0
WAVEFORM_SILENCE_MIN_SEC = 0.5
_SILENCE_RE = re.compile(r"silence_(start|end): ([0-9.]+)")


def assess_waveform_silence(
    mp4_path: Path,
    total_duration_sec: float,
    intro_sec: float = 0.0,
    outro_sec: float = 0.0,
    noise_db: float = WAVEFORM_SILENCE_NOISE_DB,
    min_silence_sec: float = WAVEFORM_SILENCE_MIN_SEC,
    warn_max_gap_sec: float = 10.0,
) -> dict[str, Any]:
    """Measure real silent gaps on the rendered waveform (ffmpeg silencedetect).

    Same body window as :func:`assess_narration_coverage` so the two metrics
    are directly comparable: cue-based gaps are subtitle-boundary artefacts,
    waveform gaps are real silence in the mixed audio. Never raises: an ffmpeg
    failure returns ``{"checked": False, ...}`` so the self-review gate keeps
    its existing behaviour.
    """
    body_start = max(0.0, float(intro_sec))
    body_end = max(body_start, float(total_duration_sec) - max(0.0, float(outro_sec)))
    body_dur = body_end - body_start
    if body_dur <= 0.1:
        return {"checked": False}
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-v", "info",
            "-i", str(mp4_path),
            "-map", "0:a:0", "-vn",
            "-af", f"silencedetect=noise={noise_db:g}dB:d={min_silence_sec:g}",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return {
            "checked": False,
            "error": (proc.stderr or "").strip()[-300:] or "ffmpeg silencedetect failed",
        }
    raw_gaps: list[tuple[float, float]] = []
    start: float | None = None
    for kind, val in _SILENCE_RE.findall(proc.stderr or ""):
        if kind == "start":
            start = float(val)
        elif start is not None:
            raw_gaps.append((start, float(val)))
            start = None
    if start is not None:  # silence runs to the end of the file
        raw_gaps.append((start, float(total_duration_sec)))

    clipped: list[dict[str, float]] = []
    for s, e in raw_gaps:
        cs, ce = max(s, body_start), min(e, body_end)
        if ce - cs >= min_silence_sec:
            clipped.append(
                {"start_sec": round(cs, 2), "end_sec": round(ce, 2), "duration_sec": round(ce - cs, 2)}
            )
    total_silent = sum(g["duration_sec"] for g in clipped)
    max_gap = max((g["duration_sec"] for g in clipped), default=0.0)
    max_gap_at = (
        next((g["start_sec"] for g in clipped if g["duration_sec"] == max_gap), body_start)
        if clipped
        else body_start
    )
    wave_warnings: list[str] = []
    if max_gap > warn_max_gap_sec:
        wave_warnings.append(
            f"Long real silent gap on waveform: {max_gap:.2f}s at t={max_gap_at:.2f}s "
            f"(> {warn_max_gap_sec:.1f}s)"
        )
    return {
        "checked": True,
        "method": "ffmpeg silencedetect on rendered audio",
        "noise_db": noise_db,
        "min_silence_sec": min_silence_sec,
        "body_duration_sec": round(body_dur, 2),
        "total_silent_sec": round(total_silent, 2),
        "silent_share": round(min(1.0, total_silent / body_dur), 4),
        "silent_gaps": clipped,
        "max_silent_gap_sec": round(max_gap, 2),
        "max_gap_at_sec": round(max_gap_at, 2),
        "warnings": wave_warnings,
    }


def _within_video_frame(duration: object, expected: float, rate: object) -> bool:
    """A continuous audio plan can end between two decoded video frames."""
    try:
        fps = Fraction(str(rate))
        delta = abs(Fraction(str(duration)) - Fraction(str(expected)))
    except (ValueError, ZeroDivisionError):
        return False
    return fps > 0 and delta * fps <= 1


def self_review_render(
    mp4_path: Path,
    expected_resolution: str,
    expected_duration_sec: float | None = None,
    ass_path: Path | None = None,
    max_chars_per_line: int | None = None,
    max_lines: int = 2,
    review_frames_dir: Path | None = None,
    check_audio_non_silent: bool = True,
    check_motion: bool = True,
    fail_on_error: bool = True,
    tts_report: dict[str, Any] | Path | None = None,
    stt_words: list[dict[str, Any]] | Path | None = None,
    script_spec: dict[str, Any] | Path | None = None,
    intro_offset_sec: float = 0.0,
    outro_offset_sec: float = 0.0,
    max_sync_drift_sec: float = 1.0,
    narration_duration_sec: float | None = None,
    fail_on_slideshow_risk: bool = False,
    expected_video_frames: int | None = None,
    beat_boundaries: Sequence[float | int | dict[str, Any]] | None = None,
    template_plan: dict[str, Any] | Path | str | None = None,
) -> dict[str, Any]:
    """Post-render self-review gate: ffprobe + audio volume + ASS layout/sync checks + review frames."""
    errors: list[str] = []
    warnings: list[str] = []

    if not mp4_path.exists() or mp4_path.stat().st_size < 1000:
        errors.append(f"Output MP4 missing or too small: {mp4_path}")
        report = {"status": "fail", "mp4": str(mp4_path), "errors": errors, "warnings": warnings}
        if fail_on_error:
            raise RuntimeError(f"Post-render self-review FAILED for {mp4_path.name}: {errors}")
        return report

    probe = probe_media_streams(mp4_path)
    v = probe.get("video")
    a = probe.get("audio")
    dur = probe.get("duration_sec")

    if not v:
        errors.append("Missing video stream")
    else:
        actual_res = f"{v.get('width')}x{v.get('height')}"
        if actual_res != expected_resolution:
            errors.append(f"Resolution mismatch: got {actual_res}, expected {expected_resolution}")
        if v.get("codec_name") != "h264":
            warnings.append(f"Unexpected video codec: {v.get('codec_name')}")
        if expected_video_frames is not None:
            if str(v.get("nb_frames")) != str(expected_video_frames):
                errors.append(f"Video track frame count: got {v.get('nb_frames')}, expected {expected_video_frames}")
            if expected_duration_sec is not None:
                track_duration = v.get("duration")
                rate = v.get("r_frame_rate") or v.get("fps")
                if not _within_video_frame(track_duration, expected_duration_sec, rate):
                    errors.append(f"Video track duration: got {track_duration}s, expected {expected_duration_sec}s")
                elif float(track_duration) != expected_duration_sec:
                    delta = abs(Fraction(str(track_duration)) - Fraction(str(expected_duration_sec)))
                    offset = "=1" if delta * Fraction(str(rate)) == 1 else "<1"
                    warnings.append(
                        f"Video track duration quantization ({offset} frame): got {track_duration}s "
                        f"at {rate} fps, expected {expected_duration_sec}s"
                    )

    if not a:
        errors.append("Missing audio stream")

    if dur is None or dur <= 0:
        errors.append(f"Invalid duration: {dur}")
    elif expected_duration_sec is not None and abs(dur - expected_duration_sec) > 2.5:
        errors.append(f"Duration mismatch: got {dur}s, expected ~{expected_duration_sec}s")

    audio_vol = _probe_audio_volume(mp4_path) if a else {"mean_volume_db": None, "max_volume_db": None}
    if check_audio_non_silent and a:
        mean_db = audio_vol.get("mean_volume_db")
        max_db = audio_vol.get("max_volume_db")
        if mean_db is None or max_db is None or max_db < -45.0 or mean_db < -60.0:
            errors.append(f"Audio appears silent or invalid: {audio_vol}")

    sub_check: dict[str, Any] = {"checked": False}
    sample_timestamps: list[float] = []
    if ass_path is not None:
        if not ass_path.exists():
            errors.append(f"ASS subtitle file missing: {ass_path}")
        else:
            wrap_style, dialogues, play_res = _parse_ass_dialogues(ass_path)
            exp_w, exp_h = (int(x) for x in expected_resolution.split("x"))
            char_limit = max_chars_per_line if max_chars_per_line is not None else (28 if exp_w < exp_h else 44)
            bad_lines: list[dict[str, Any]] = []
            if wrap_style != "0":
                errors.append(f"ASS WrapStyle must be 0, got {wrap_style!r}")
            if play_res is not None and play_res != (exp_w, exp_h):
                errors.append(f"ASS PlayRes mismatch: got {play_res[0]}x{play_res[1]}, expected {expected_resolution}")
            if not dialogues:
                errors.append("ASS file has 0 Dialogue events")
            prev_end_by_style: dict[str, float] = {}
            for idx, d in enumerate(dialogues, start=1):
                st = d["style"]
                if st in prev_end_by_style and d["start_sec"] < prev_end_by_style[st] - 0.05:
                    errors.append(
                        f"ASS cue overlap ({st}) at cue {idx}: {d['start_sec']}s < prev end {prev_end_by_style[st]}s"
                    )
                prev_end_by_style[st] = max(prev_end_by_style.get(st, 0.0), d["end_sec"])
            bad_lines, max_line_chars = check_ass_cues_quality(
                dialogues,
                expected_resolution=expected_resolution,
                max_chars_per_line=max_chars_per_line,
                max_lines=max_lines,
            )
            safe_zone_check = check_ass_safe_zone(ass_path, expected_resolution=expected_resolution)
            if safe_zone_check.get("violations"):
                bad_lines.extend(safe_zone_check["violations"])
            for sz_w in safe_zone_check.get("warnings", []):
                warnings.append(sz_w)
            reading_speed_check = check_ass_reading_speed(ass_path)
            if reading_speed_check["flashed_count"] and any(d["style"] == "ViralSub" for d in dialogues):
                errors.extend(reading_speed_check["warnings"])
            else:
                warnings.extend(reading_speed_check["warnings"])
            if bad_lines:
                errors.append(f"ASS cues failed quality/layout checks: {bad_lines[:5]}")
            sync_check = validate_ass_audio_sync(
                ass_path,
                tts_report=tts_report,
                stt_words=stt_words,
                script_spec=script_spec,
                intro_offset_sec=intro_offset_sec,
                max_drift_sec=max_sync_drift_sec,
                audio_dur=narration_duration_sec,
            )
            if sync_check.get("status") == "fail":
                bad_sync = sync_check.get("violations") or []
                errors.append(
                    f"ASS audio sync check FAILED (|Δ| > {max_sync_drift_sec}s in "
                    f"{len(bad_sync)}/{sync_check.get('chunks_checked', 0)} chunks, "
                    f"max |Δ|={sync_check.get('max_abs_delta_sec')}s): {bad_sync[:5]}"
                )
            sub_check = {
                "checked": True,
                "wrap_style": wrap_style,
                "play_res": f"{play_res[0]}x{play_res[1]}" if play_res else None,
                "cue_count": len(dialogues),
                "char_limit": char_limit,
                "sub_max_chars": max_line_chars,
                "violations": bad_lines,
                "sync_check": sync_check,
                "safe_zone_check": safe_zone_check,
                "reading_speed_check": reading_speed_check,
            }
            # Pick midpoints of the top-5 longest cues (sorted chronologically) for visual review-frame inspection
            ranked = sorted(dialogues, key=lambda d: len(d["text"]), reverse=True)[:5]
            sample_timestamps = sorted(round((d["start_sec"] + d["end_sec"]) / 2.0, 2) for d in ranked)
            if dur and dur > 0:
                narr_cov = assess_narration_coverage(dialogues, dur, intro_sec=intro_offset_sec, outro_sec=outro_offset_sec)
                sub_check["narration_coverage"] = narr_cov
                for cw in narr_cov.get("warnings", []):
                    warnings.append(cw)

    review_frames: list[dict[str, Any]] = []
    review_frames_source: str | None = None
    if review_frames_dir is not None and dur and dur > 0:
        review_frames_dir.mkdir(parents=True, exist_ok=True)
        if sample_timestamps:
            review_frames_source = "ass_top5_longest_cue_midpoints"
        else:
            sample_timestamps = [round(dur * f, 2) for f in (0.15, 0.35, 0.55, 0.75, 0.9)]
            review_frames_source = "duration_percentiles_15_35_55_75_90"
        for idx, ts in enumerate(sample_timestamps, start=1):
            clamped_ts = min(max(0.05, ts), max(0.05, dur - 0.1))
            frame_png = review_frames_dir / f"{mp4_path.stem}_frame_{idx:02d}_{clamped_ts:.2f}s.png"
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    f"{clamped_ts:.2f}",
                    "-i",
                    str(mp4_path),
                    "-frames:v",
                    "1",
                    str(frame_png),
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            fbytes = frame_png.stat().st_size if frame_png.exists() else 0
            if fbytes < 1000:
                errors.append(f"Extracted review frame too small/corrupt: {frame_png}")
            review_frames.append({"timestamp_sec": clamped_ts, "file": str(frame_png), "bytes": fbytes})

    motion_check: dict[str, Any] = {"checked": False}
    if check_motion and v and dur and dur > 0:
        motion_check = check_motion_smoothness(
            mp4_path,
            duration_sec=dur,
            width=v.get("width"),
            height=v.get("height"),
            fps=probe.get("fps"),
            beat_boundaries=beat_boundaries,
            template_plan=template_plan,
        )
        if motion_check.get("status") == "fail":
            bad_wins = [w for w in motion_check.get("windows", []) if w.get("jitter_detected")]
            errors.append(
                "Motion jitter/stair-stepping detected in "
                f"{len(bad_wins)}/{len(motion_check.get('windows', []))} sampled windows: "
                + "; ".join(f"t={w['start_sec']}s ({', '.join(w['reasons'])})" for w in bad_wins)
            )
        if motion_check.get("slideshow_risk") == "high":
            ss_msg = (
                f"High slideshow/reused-content risk: {motion_check.get('static_windows_count')}/"
                f"{len(motion_check.get('windows', []))} sampled windows static "
                f"(mean_exact_dup_ratio={motion_check.get('mean_exact_dup_ratio')})"
            )
            if fail_on_slideshow_risk:
                errors.append(ss_msg)
            else:
                warnings.append(ss_msg)

    # waveform_silence_check (#4195): real silence measured on the rendered
    # waveform, next to the cue-based narration_coverage. Additive only: its
    # own warnings stay inside this dict and never touch the gate's
    # errors/warnings, so existing checks behave exactly as before.
    wave_check: dict[str, Any] = {"checked": False}
    if a and dur and dur > 0:
        wave_check = assess_waveform_silence(
            mp4_path, dur, intro_sec=intro_offset_sec, outro_sec=outro_offset_sec
        )
        if not wave_check.get("checked") and wave_check.get("error"):
            warnings.append(f"waveform_silence_check unavailable: {wave_check['error']}")
        narr_cov = sub_check.get("narration_coverage")
        if narr_cov and narr_cov.get("checked") and wave_check.get("checked"):
            cue_gap = narr_cov.get("max_silent_gap_sec")
            wave_gap = wave_check.get("max_silent_gap_sec")
            if cue_gap is not None and wave_gap is not None and abs(float(cue_gap) - float(wave_gap)) > 1.0:
                wave_check["note"] = (
                    f"Cue-based max_silent_gap_sec={cue_gap}s disagrees with waveform "
                    f"max_silent_gap_sec={wave_gap}s: cue gaps are PhoWhisper "
                    f"cue-boundary artefacts (cue ends stretched to the next cue start), "
                    f"not real silence. Waveform value is authoritative."
                )

    status = "pass" if not errors else "fail"
    report = {
        "status": status,
        "mp4": str(mp4_path),
        "fps": probe.get("fps"),
        "sub_max_chars": sub_check.get("sub_max_chars"),
        "probe": probe,
        "audio_volume": audio_vol,
        "subtitle_check": sub_check,
        "narration_coverage": sub_check.get("narration_coverage", {"checked": False}),
        "waveform_silence_check": wave_check,
        "sync_check": sub_check.get("sync_check", {"checked": False}),
        "safe_zone_check": sub_check.get("safe_zone_check", {"checked": False}),
        "motion_check": motion_check,
        "slideshow_risk": motion_check.get("slideshow_risk", "unknown"),
        "review_frames": review_frames,
        "review_frames_source": review_frames_source,
        "review_frames_note": "Review frames extracted at subtitle midpoints (or duration percentiles), NOT H.264 IDR keyframe timestamps.",
        "keyframes": review_frames,  # legacy alias for review_frames
        "errors": errors,
        "warnings": warnings,
    }
    if status != "pass" and fail_on_error:
        raise RuntimeError(f"Post-render self-review FAILED for {mp4_path.name}: {errors}")
    return report


EN_COMPRESSOR_FILTER = "acompressor=threshold=-18dB:ratio=3:attack=5:release=50:makeup=2"

# CĐ2 auto-compressor (#3323, [GUIDE] Điều 46 — trả #3322): raw VieNeu Minh Quân
# có crest 19.61 dB (input -19.55 LUFS / TP +0.06 dBTP) nên 2-pass loudnorm bị
# trần TP kẹp lại, chỉ đạt -15.3 LUFS và trượt gate [-15.0, -13.0]. Khi probe
# pass-1 cho thấy crest cao hoặc loudnorm dự báo không đạt -14 LUFS thì tự gắn
# acompressor (hằng EN_COMPRESSOR_FILTER, trước đây chỉ dùng cho tiếng Anh)
# trước 2-pass loudnorm, áp cho mọi giọng (VieNeu/Korva/EN).
AUTO_COMPRESSOR_CREST_DB = 15.5
AUTO_COMPRESSOR_MIN_OUTPUT_I_LUFS = -14.9


def _should_auto_compress(stats: dict[str, float] | None) -> tuple[bool, float | None, float | None]:
    """Decide whether the CĐ2 auto-compressor (#3323) must fire.

    Returns ``(triggered, crest_db, output_i_lufs)`` from a pass-1 probe:
    fires when crest factor (``input_tp - input_i``) exceeds
    ``AUTO_COMPRESSOR_CREST_DB`` or the probe's predicted output falls below
    ``AUTO_COMPRESSOR_MIN_OUTPUT_I_LUFS`` — either means the TP ceiling will
    clamp 2-pass loudnorm under the -14 LUFS target.
    """
    if stats is None:
        return False, None, None
    crest_db = stats["input_tp"] - stats["input_i"]
    output_i = stats.get("output_i")
    triggered = crest_db > AUTO_COMPRESSOR_CREST_DB or (
        output_i is not None and output_i < AUTO_COMPRESSOR_MIN_OUTPUT_I_LUFS
    )
    return triggered, crest_db, output_i


def _probe_loudnorm_stats(
    media_path: Path,
    start_sec: float | None = None,
    duration: float | None = None,
    pre_filter: str | None = None,
) -> dict[str, float] | None:
    """First loudnorm pass: measure input I/TP/LRA/threshold/offset (or None if unusable).

    Also returns the probe's predicted ``output_i`` when ffmpeg reports it
    (used by the CĐ2 auto-compressor decision, #3323).
    """
    probe_cmd = ["ffmpeg", "-hide_banner"]
    if start_sec is not None:
        probe_cmd += ["-ss", str(start_sec)]
    if duration is not None:
        probe_cmd += ["-t", str(duration)]
    ln_measure = (
        f"loudnorm=I={TARGET_INTEGRATED_LUFS:g}:TP={INITIAL_TP_CEILING_DBTP:g}:LRA={TARGET_LRA:g}:print_format=json"
    )
    af = f"{pre_filter},{ln_measure}" if pre_filter else ln_measure
    probe_cmd += [
        "-i",
        str(media_path),
        "-af",
        af,
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(probe_cmd, capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", res.stderr, flags=re.DOTALL)
    if not m:
        return None
    try:
        stats = json.loads(m.group(0))
        out = {
            "input_i": float(stats["input_i"]),
            "input_tp": float(stats["input_tp"]),
            "input_lra": float(stats["input_lra"]),
            "input_thresh": float(stats["input_thresh"]),
            "target_offset": float(stats.get("target_offset", 0.0)),
        }
        try:
            out["output_i"] = float(stats["output_i"])
        except (ValueError, KeyError, TypeError):
            out["output_i"] = None
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
    if out["input_i"] <= -70.0:
        return None
    return out


def _loudnorm_filter(stats: dict[str, float] | None, tp_ceiling: float) -> str:
    """Second-pass loudnorm filter at the given true-peak ceiling (linear, measured)."""
    if stats is None:
        return (
            f"loudnorm=I={TARGET_INTEGRATED_LUFS:g}:TP={tp_ceiling:g}:LRA={TARGET_LRA:g},"
            "aresample=44100"
        )
    return (
        f"loudnorm=I={TARGET_INTEGRATED_LUFS:g}:TP={tp_ceiling:g}:LRA={TARGET_LRA:g}"
        f":measured_I={stats['input_i']}:measured_TP={stats['input_tp']}"
        f":measured_LRA={stats['input_lra']}:measured_thresh={stats['input_thresh']}"
        f":offset={stats['target_offset']}:linear=true,"
        "aresample=44100"
    )


def _loudnorm_args(
    media_path: Path,
    start_sec: float | None = None,
    duration: float | None = None,
    tp_ceiling: float = INITIAL_TP_CEILING_DBTP,
) -> list[str]:
    """Apply 2-pass EBU R128 loudnorm (-14 LUFS, TP ceiling, LRA 11) when input has non-silent audio."""
    vol = _probe_audio_volume(media_path)
    max_db = vol.get("max_volume_db")
    if max_db is None or max_db <= -80.0:
        return []
    return ["-af", _loudnorm_filter(_probe_loudnorm_stats(media_path, start_sec, duration), tp_ceiling)]


def _measure_loudness(media_path: Path) -> dict[str, float]:
    """Measure a rendered file's integrated loudness / true peak / LRA ({} when unmeasurable).

    Same loudnorm measure pass check.py uses, so the numbers here and in the
    delivery check agree.
    """
    proc = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-nostdin", "-i", str(media_path), "-vn",
            "-af",
            f"loudnorm=I={TARGET_INTEGRATED_LUFS:g}:TP={TARGET_TRUE_PEAK_DBTP:g}:LRA={TARGET_LRA:g}:print_format=json",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, flags=re.DOTALL)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
        return {"lufs": float(d["input_i"]), "tp": float(d["input_tp"]), "lra": float(d["input_lra"])}
    except (ValueError, KeyError, json.JSONDecodeError):
        return {}


def _run_with_tp_guard(
    build_cmd: Any,
    out_mp4: Path,
    loudnorm_applied: bool = True,
) -> dict[str, Any]:
    """Run a render command, then verify the encoded file's true peak.

    loudnorm's ceiling holds on the float samples it outputs, but the lossy
    AAC encoder adds its own overshoot (trial #625: TP=-1.5 in, -0.7 dBTP out),
    so a fixed ceiling alone cannot guarantee the -1.0 dBTP delivery target.
    When the measured true peak exceeds the target (+0.1 dB tolerance),
    re-render with the ceiling lowered by the measured excess + 0.2 dB margin
    — the retry loop loudness.py (ffmpeg-skill v4.26.1) uses — up to
    MAX_TP_ROUNDS extra rounds. Returns loudness fields merged into the
    caller's result dict; ``true_peak_status`` is "fail" when the target is
    still missed after all rounds (the check.py wrapper gate then FAILs it).
    """
    ceiling = INITIAL_TP_CEILING_DBTP
    rounds = 0
    measured: dict[str, float] = {}
    while True:
        subprocess.run(build_cmd(ceiling), check=True, capture_output=True, text=True)
        if not loudnorm_applied:
            break
        measured = _measure_loudness(out_mp4)
        tp = measured.get("tp")
        # Aim for the strict -1.0 dBTP target; the +0.1 dB tolerance is only
        # the final acceptance (matching check.py), not the retry threshold.
        if tp is None or tp <= TARGET_TRUE_PEAK_DBTP:
            break
        if rounds >= MAX_TP_ROUNDS:
            break
        ceiling = round(ceiling - (tp - TARGET_TRUE_PEAK_DBTP) - 0.2, 2)
        rounds += 1
    status = "pass"
    if loudnorm_applied:
        tp = measured.get("tp")
        if tp is None or tp > TARGET_TRUE_PEAK_DBTP + TP_TOLERANCE_DB:
            status = "fail"
    return {
        "loudness_lufs": measured.get("lufs"),
        "true_peak_dbtp": measured.get("tp"),
        "tp_rounds": rounds,
        "true_peak_status": status,
    }


def pre_normalize_audio(
    audio_in: Path,
    out_audio: Path,
    bgm_path: Path | None = None,
    bgm_duck_db: float = -26.0,
    audio_bitrate: str = "128k",
    pre_filter: str | None = None,
    ducking: SidechainDuckingConfig | None = None,
) -> dict[str, Any]:
    """Pre-normalize audio (and optional ducked BGM) to -14 LUFS / TP <= -1.0 dBTP AAC (.m4a).

    Running the TP-guard retry loop on audio-only avoids re-encoding the full
    video+audio stream if the AAC encoder overshoots -1.0 dBTP.
    When ``pre_filter`` is not given, the pass-1 probe decides automatically:
    if crest factor (``input_tp - input_i``) exceeds 15.5 dB or the probe's
    predicted output falls below -14.9 LUFS, ``EN_COMPRESSOR_FILTER`` is
    applied before 2-pass loudnorm (CĐ2 #3323 — VieNeu/Korva voices with sharp
    peaks, previously English-only). An explicit ``pre_filter`` always wins.

    BGM ducking (#5623): by default the BGM is mixed at one fixed level
    (``bgm_duck_db``, the old static cut). Pass
    ``ducking=SidechainDuckingConfig(enabled=True, ...)`` to duck with
    ``sidechaincompress`` instead: the BGM dips while the narration speaks
    and rises again in the gaps. The static ``bgm_duck_db`` cut is NOT
    applied on top of the sidechain path. Ducking is OFF by default, so
    existing callers keep byte-identical behaviour until QA passes it.
    """
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    duck = ducking or DEFAULT_SIDECHAIN_DUCKING
    vol = _probe_audio_volume(audio_in)
    max_db = vol.get("max_volume_db")
    has_audio = max_db is not None and max_db > -80.0
    use_bgm = has_audio and bgm_path is not None
    if use_bgm and not bgm_path.exists():
        raise FileNotFoundError(f"BGM file not found: {bgm_path}")
    pre_filter = pre_filter or None
    stats: dict[str, float] | None = None
    crest_db: float | None = None
    probe_output_i: float | None = None
    compressor_auto = False
    if has_audio and pre_filter is not None:
        # Caller pinned a filter: probe with it, as before.
        stats = _probe_loudnorm_stats(audio_in, pre_filter=pre_filter) if not use_bgm else None
    elif has_audio:
        # No pinned filter: probe unfiltered, decide the auto-compressor
        # (#3323), and re-probe with it so the linear 2nd pass measures the
        # compressed audio. The BGM mix ignores measured stats, but the voice
        # track's crest still decides the compressor for the voice chain.
        probe = _probe_loudnorm_stats(audio_in)
        compressor_auto, crest_db, probe_output_i = _should_auto_compress(probe)
        if compressor_auto:
            pre_filter = EN_COMPRESSOR_FILTER
            stats = _probe_loudnorm_stats(audio_in, pre_filter=pre_filter) if not use_bgm else None
        else:
            stats = probe if not use_bgm else None

    def build_audio_cmd(tp_ceiling: float) -> list[str]:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(audio_in)]
        if use_bgm:
            cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
            ln_filter = _loudnorm_filter(None, tp_ceiling)
            vo_chain = f"{pre_filter},aresample=44100" if pre_filter else "aresample=44100"
            if duck.enabled:
                # Sidechain ducking (#5623): BGM dips while the voice speaks.
                # Both chains are normalised to 44.1k stereo first so the
                # sidechaincompress inputs match; the static bgm_duck_db
                # cut is NOT applied on this path.
                filter_complex = (
                    f"[0:a]{vo_chain},aformat=channel_layouts=stereo[vo];"
                    f"[1:a]aresample=44100,aformat=channel_layouts=stereo[bgm];"
                    f"[bgm][vo]{sidechaincompress_filter(duck)}[bgm_ducked];"
                    f"[vo][bgm_ducked]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[mix];"
                    f"[mix]{ln_filter}[aout]"
                )
            else:
                filter_complex = (
                    f"[0:a]{vo_chain}[vo];"
                    f"[1:a]aresample=44100,volume={bgm_duck_db:g}dB[bgm];"
                    f"[vo][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[mix];"
                    f"[mix]{ln_filter}[aout]"
                )
            cmd += ["-filter_complex", filter_complex, "-map", "[aout]"]
        else:
            cmd += ["-map", "0:a:0"]
            if has_audio:
                ln = _loudnorm_filter(stats, tp_ceiling)
                cmd += ["-af", f"{pre_filter},{ln}" if pre_filter else ln]
        cmd += ["-vn", "-c:a", "aac", "-b:a", audio_bitrate, "-movflags", "+faststart", str(out_audio)]
        return cmd

    t0 = time.monotonic()
    loud = _run_with_tp_guard(build_audio_cmd, out_audio, loudnorm_applied=has_audio)
    elapsed = round(time.monotonic() - t0, 2)
    return {
        "stage": "pre_normalize_audio",
        "out_audio": str(out_audio),
        "bytes": out_audio.stat().st_size,
        "duration_sec": probe_media_duration(out_audio),
        "has_audio": has_audio,
        "bgm_mixed": use_bgm,
        # Static cut does not apply on the sidechain path (#5623).
        "bgm_duck_db": (None if (use_bgm and duck.enabled) else (bgm_duck_db if use_bgm else None)),
        "ducking_enabled": bool(use_bgm and duck.enabled),
        "ducking": (
            {
                "threshold_db": duck.threshold_db,
                "ratio": duck.ratio,
                "attack_ms": duck.attack_ms,
                "release_ms": duck.release_ms,
                "makeup_db": duck.makeup_db,
                "detection": duck.detection,
            }
            if (use_bgm and duck.enabled)
            else None
        ),
        "crest_db": round(crest_db, 2) if crest_db is not None else None,
        "probe_output_i_lufs": probe_output_i,
        "compressor_auto_triggered": compressor_auto,
        "pre_filter": pre_filter,
        "elapsed_sec": elapsed,
        **loud,
    }


def render_b2_episode(
    video_in: Path,
    audio_in: Path,
    out_mp4: Path,
    ass_path: Path | None = None,
    vertical: bool = False,
    bgm_path: Path | None = None,
    bgm_duck_db: float = -26.0,
    audio_pre_normalized: bool = False,
    ducking: SidechainDuckingConfig | None = None,
) -> dict[str, Any]:
    """B2 thin-layer render: loop visual bed to match TTS audio length + optional BGM ducking + optional ASS.

    Pre-normalizes audio to -14 LUFS / TP <= -1.0 dBTP AAC before muxing (unless
    ``audio_pre_normalized=True`` is passed with an already-normalized ``.m4a``),
    so video is encoded only once even if the AAC encoder requires TP retries.
    Pass ``ducking=SidechainDuckingConfig(enabled=True, ...)`` for sidechain
    ducking (#5623); default is the old static ``bgm_duck_db`` cut.
    """
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    target_w, target_h = (1080, 1920) if vertical else (1920, 1080)
    vf_parts = [
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase",
        f"crop={target_w}:{target_h}",
        "fps=30",
    ]
    if ass_path is not None:
        vf_parts.append(f"ass='{_escape_ffmpeg_filter_path(ass_path)}'")

    t0 = time.monotonic()

    def _mux_video_and_audio(mux_audio: Path, copy_audio: bool) -> None:
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(video_in),
            "-i",
            str(mux_audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            ",".join(vf_parts),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy" if copy_audio else "aac",
        ]
        if not copy_audio:
            cmd += ["-b:a", "128k"]
        cmd += ["-shortest", "-movflags", "+faststart", str(out_mp4)]
        subprocess.run(cmd, check=True, capture_output=True, text=True)

    if audio_pre_normalized:
        can_copy = audio_in.suffix.lower() in {".m4a", ".aac", ".mp4"}
        _mux_video_and_audio(audio_in, copy_audio=can_copy)
        measured = _measure_loudness(out_mp4)
        tp = measured.get("tp")
        status = "pass" if (tp is not None and tp <= TARGET_TRUE_PEAK_DBTP + TP_TOLERANCE_DB) else "fail"
        loud = {
            "loudness_lufs": measured.get("lufs"),
            "true_peak_dbtp": tp,
            "tp_rounds": 0,
            "true_peak_status": status,
            # Ducking only happens in the pre-normalize step below; an
            # already-normalized input is muxed as-is (#5623).
            "ducking_enabled": False,
            "ducking": None,
        }
        use_bgm = bgm_path is not None
    else:
        with tempfile.TemporaryDirectory(prefix="b2_prenorm_") as td:
            norm_m4a = Path(td) / "audio_norm.m4a"
            norm_res = pre_normalize_audio(
                audio_in=audio_in,
                out_audio=norm_m4a,
                bgm_path=bgm_path,
                bgm_duck_db=bgm_duck_db,
                ducking=ducking,
            )
            use_bgm = bool(norm_res["bgm_mixed"])
            _mux_video_and_audio(norm_m4a, copy_audio=True)
            loud = {
                "loudness_lufs": norm_res.get("loudness_lufs"),
                "true_peak_dbtp": norm_res.get("true_peak_dbtp"),
                "tp_rounds": norm_res.get("tp_rounds", 0),
                "true_peak_status": norm_res.get("true_peak_status", "pass"),
                "ducking_enabled": norm_res.get("ducking_enabled", False),
                "ducking": norm_res.get("ducking"),
            }

    elapsed = round(time.monotonic() - t0, 2)
    return {
        "stage": "b2_render",
        "out_mp4": str(out_mp4),
        "bytes": out_mp4.stat().st_size,
        "duration_sec": probe_media_duration(out_mp4),
        "resolution": f"{target_w}x{target_h}",
        "bgm_mixed": use_bgm,
        # Static cut does not apply on the sidechain path (#5623).
        "bgm_duck_db": (
            None
            if (use_bgm and loud.get("ducking_enabled"))
            else (bgm_duck_db if use_bgm else None)
        ),
        "audio_pre_normalized": True,
        "elapsed_sec": elapsed,
        **loud,
    }


def _b3_video_filters(layout: str) -> list[str]:
    """Video filter chain for one B3 Short (#2456).

    ``framed`` (default): the 16:9 master is scaled into a clean bordered frame
    centred on a dark blurred fill of itself (the layout AGY's funnel-Shorts
    test used). ``full_bleed``: the previous behaviour (scale up + centre-crop
    to 1080x1920). The framed entry is a single filtergraph element (the caller
    joins elements with ","), so its ";" graph stays intact.
    """
    if layout == "full_bleed":
        return [
            "scale=1080:1920:force_original_aspect_ratio=increase",
            "crop=1080:1920",
            "fps=30",
        ]
    if layout != "framed":
        raise ValueError(f"Unknown B3 layout {layout!r}; expected one of {B3_LAYOUTS}")
    return [
        "split=2[bgin][fgin];"
        "[bgin]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "scale=540:960,gblur=sigma=20,scale=1080:1920,eq=brightness=-0.3[bg];"
        "[fgin]scale=1040:-2,pad=iw+8:ih+8:4:4:color=white[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=30"
    ]


def _b3_audio_filter(stats: dict[str, float] | None, tp_ceiling: float) -> str:
    """B3 audio chain: loudnorm (-14 LUFS) then a true-peak limiter (#2456, #2677).

    loudnorm's ceiling holds on its float output, but the AAC encoder can still
    overshoot, so alimiter caps the encoded samples. At the initial ceiling
    (-2.0 dBTP) this uses TP_LIMITER_FILTER (limit 0.891 = -1.0 dBTP); on
    lowered retry ceilings (< -2.0 dBTP) the limiter threshold scales down to
    10**(tp_ceiling/20) so retries actually reduce true peak.
    """
    if tp_ceiling < INITIAL_TP_CEILING_DBTP:
        lim = max(0.0625, min(TP_LIMITER_LIMIT, round(10 ** (tp_ceiling / 20.0), 4)))
        limiter = f"alimiter=limit={lim}:attack=5:release=50:level=false"
    else:
        limiter = TP_LIMITER_FILTER
    return f"{_loudnorm_filter(stats, tp_ceiling)},{limiter}"


def snap_highlight_window(
    start_sec: float,
    end_sec: float,
    caption_segments: list[dict[str, Any]] | None,
    *,
    max_snap_sec: float = 3.0,
    max_dur_sec: float = 59.5,
    source_duration_sec: float | None = None,
) -> tuple[float, float]:
    """Snap [start_sec, end_sec] onto clean subtitle cue boundaries so Shorts never cut mid-sentence."""
    s = float(start_sec)
    e = float(end_sec)
    if not caption_segments or e <= s:
        return round(s, 3), round(e, 3)

    cues = sorted(
        (
            (float(c["start_sec"]), float(c["end_sec"]))
            for c in caption_segments
            if float(c["end_sec"]) > float(c["start_sec"])
        ),
        key=lambda pair: pair[0],
    )
    if not cues:
        return round(s, 3), round(e, 3)

    # 1) Snap start_sec if it cuts strictly inside an active spoken cue
    for cs, ce in cues:
        if cs + 0.05 < s < ce - 0.05:
            if s - cs <= max_snap_sec:
                s = max(0.0, cs)
            elif ce - s <= max_snap_sec and ce < e - 1.0:
                s = ce
            break

    # 2) Snap end_sec if it cuts strictly inside an active spoken cue
    for cs, ce in cues:
        if cs + 0.05 < e < ce - 0.05:
            cand_ce = min(ce, source_duration_sec) if source_duration_sec and source_duration_sec > 0 else ce
            if cand_ce > s and (cand_ce - e) <= max_snap_sec and (cand_ce - s) <= max_dur_sec:
                e = cand_ce
            elif (e - cs) <= max_snap_sec and (cs - s) >= 1.0:
                e = cs
            break

    if source_duration_sec and source_duration_sec > 0 and e > source_duration_sec:
        e = max(s + 0.2, float(source_duration_sec))
    if e <= s:
        return round(float(start_sec), 3), round(float(end_sec), 3)
    return round(s, 3), round(e, 3)


def dedupe_overlapping_highlights(
    highlights: list[dict[str, Any]],
    *,
    max_overlap_ratio: float = 0.5,
) -> list[dict[str, Any]]:
    """Filter out candidate Shorts windows that overlap >= max_overlap_ratio with an earlier kept window."""
    kept: list[dict[str, Any]] = []
    for item in highlights:
        s = float(item["start_sec"])
        e = float(item["end_sec"])
        dur = max(0.01, e - s)
        is_dup = False
        for prev in kept:
            ps = float(prev["start_sec"])
            pe = float(prev["end_sec"])
            pdur = max(0.01, pe - ps)
            ov = max(0.0, min(e, pe) - max(s, ps))
            if ov / min(dur, pdur) >= max_overlap_ratio:
                is_dup = True
                break
        if not is_dup:
            kept.append(item)
    return kept


def render_b3_shorts(
    source_mp4: Path,
    highlights: list[dict[str, Any]],
    out_dir: Path,
    caption_segments: list[dict[str, Any]] | None = None,
    layout: str = "framed",
    safe_zone: str = "standard",
    snap_to_captions: bool = True,
) -> list[dict[str, Any]]:
    """B3 thin-layer render: cut vertical 9:16 Shorts from a clean master MP4 + burn 9:16 ASS.

    Each short gets word-by-word karaoke captions (``{\\k}`` tags, SecondaryColour
    highlight), a 6s end CTA card (``highlight["cta_text"]`` or DEFAULT_CTA_TEXT),
    a loudnorm + alimiter audio chain targeting -14 LUFS / TP <= -1.0 dBTP in
    one pass (TP guard still retries with a lowered ceiling), and the ``layout``
    frame (``framed`` default, ``full_bleed`` opt-in). CĐ4 calls this with
    ``caption_segments`` parsed from the episode .ass and converts each
    ``short_XX.ass`` to .srt afterwards; the karaoke tags strip cleanly there.
    """
    _b3_video_filters(layout)  # Fail fast on an unknown layout before rendering.
    if safe_zone not in B3_SAFE_ZONES:
        raise ValueError(f"Unknown safe_zone {safe_zone!r}; expected one of {B3_SAFE_ZONES}")
    out_dir.mkdir(parents=True, exist_ok=True)
    src_dur: float | None = None
    if snap_to_captions and caption_segments and source_mp4.is_file():
        try:
            src_dur = float(ffprobe_media(source_mp4).get("duration") or 0.0) or None
        except Exception:
            src_dur = None
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(highlights, start=1):
        raw_start = float(item["start_sec"])
        raw_end = float(item["end_sec"])
        if raw_start < 0 or raw_end <= raw_start:
            raise ValueError(f"Invalid highlight window #{idx}: {raw_start}..{raw_end}")
        if snap_to_captions and caption_segments and bool(item.get("snap", True)):
            start_sec, end_sec = snap_highlight_window(
                raw_start,
                raw_end,
                caption_segments,
                source_duration_sec=src_dur,
            )
        else:
            start_sec, end_sec = raw_start, raw_end
        duration = round(end_sec - start_sec, 3)
        hook_title = re.sub(r"\\+[Nn]", "\n", str(item.get("hook_title", "")).strip())

        # Build shifted ASS subtitles for this highlight window
        short_segs: list[dict[str, Any]] = []
        if hook_title:
            short_segs.append(
                {
                    "start_sec": 0.0,
                    "end_sec": min(3.0, duration),
                    "text": hook_title,
                    "style": "HookBold",
                }
            )
        for seg in caption_segments or []:
            seg_s = float(seg["start_sec"])
            seg_e = float(seg["end_sec"])
            s0 = max(seg_s, start_sec)
            s1 = min(seg_e, end_sec)
            overlap = s1 - s0
            seg_dur = max(0.01, seg_e - seg_s)
            # Drop tiny edge slivers (<0.35s and <50% of cue) so long cues never cram into a short slice
            if overlap > 0 and (overlap >= 0.35 or overlap / seg_dur >= 0.5):
                short_segs.append(
                    {
                        "start_sec": round(s0 - start_sec, 2),
                        "end_sec": round(s1 - start_sec, 2),
                        "text": seg["text"].replace("\n", " "),
                        "style": "Default",
                    }
                )

        # End CTA (#2456): the last CTA_SECONDS of the short. It may overlap
        # the hook title in time (different position: CTA MarginV 220 vs hook
        # 400, so they never cover each other). When the short is shorter than
        # CTA_SECONDS, the CTA covers everything left after the hook title.
        cta_text = re.sub(r"\\+[Nn]", "\n", str(item.get("cta_text") or "").strip()) or DEFAULT_CTA_TEXT
        hook_end = min(3.0, duration) if hook_title else 0.0
        cta_start = max(0.0, duration - CTA_SECONDS)
        if cta_start == 0.0 and hook_title:
            cta_start = hook_end
        if duration - cta_start < 0.5:
            cta_start = max(0.0, duration - 0.5)
        short_segs.append(
            {
                "start_sec": round(cta_start, 2),
                "end_sec": round(duration, 2),
                "text": cta_text,
                "style": "CTA",
            }
        )

        ass_file = out_dir / f"short_{idx:02d}.ass"
        vf_parts = _b3_video_filters(layout)
        if short_segs:
            write_ass_subtitles(
                short_segs,
                ass_file,
                play_res=(1080, 1920),
                karaoke=True,
                safe_zone=safe_zone,
            )
            if r"\\N" in ass_file.read_text(encoding="utf-8"):
                raise ValueError(f"Escaped double-backslash \\\\N detected in {ass_file}")
            vf_parts.append(f"ass='{_escape_ffmpeg_filter_path(ass_file)}'")

        out_mp4 = out_dir / f"short_{idx:02d}.mp4"

        vol = _probe_audio_volume(source_mp4)
        max_db = vol.get("max_volume_db")
        has_audio = max_db is not None and max_db > -80.0

        t0 = time.monotonic()
        if has_audio:
            # Pre-normalize audio slice first (#2677, #2716): use 2-pass linear
            # loudnorm + 20ms boundary fade (prevents 1-pass dynamic LUFS drift
            # and slice-boundary click/TP spikes) and avoids re-encoding
            # 1080x1920 gblur video on TP retries.
            stats = _probe_loudnorm_stats(source_mp4, start_sec=start_sec, duration=duration)
            with tempfile.TemporaryDirectory(prefix="b3_audio_") as td:
                norm_m4a = Path(td) / "short_audio.m4a"

                def build_audio_cmd(
                    tp_ceiling: float,
                    _start=start_sec,
                    _dur=duration,
                    _stats=stats,
                ) -> list[str]:
                    af = _b3_audio_filter(_stats, tp_ceiling)
                    if _dur > 0.1:
                        af += f",afade=t=in:d=0.02,afade=t=out:st={max(0.0, _dur - 0.02):.3f}:d=0.02"
                    return [
                        "ffmpeg",
                        "-y",
                        "-v",
                        "error",
                        "-ss",
                        str(_start),
                        "-t",
                        str(_dur),
                        "-i",
                        str(source_mp4),
                        "-vn",
                        "-af",
                        af,
                        "-c:a",
                        "aac",
                        "-b:a",
                        "128k",
                        "-movflags",
                        "+faststart",
                        str(norm_m4a),
                    ]

                loud = _run_with_tp_guard(build_audio_cmd, norm_m4a, loudnorm_applied=True)
                mux_cmd = [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-ss",
                    str(start_sec),
                    "-t",
                    str(duration),
                    "-i",
                    str(source_mp4),
                    "-i",
                    str(norm_m4a),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-vf",
                    ",".join(vf_parts),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "23",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-shortest",
                    "-movflags",
                    "+faststart",
                    str(out_mp4),
                ]
                subprocess.run(mux_cmd, check=True, capture_output=True, text=True)
            final_measured = _measure_loudness(out_mp4)
            if final_measured:
                final_tp = final_measured.get("tp")
                loud["loudness_lufs"] = final_measured.get("lufs")
                loud["true_peak_dbtp"] = final_tp
                loud["true_peak_status"] = (
                    "pass"
                    if (final_tp is not None and final_tp <= TARGET_TRUE_PEAK_DBTP + TP_TOLERANCE_DB)
                    else "fail"
                )
        else:
            no_audio_cmd = [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                str(start_sec),
                "-t",
                str(duration),
                "-i",
                str(source_mp4),
                "-vf",
                ",".join(vf_parts),
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "23",
                "-pix_fmt",
                "yuv420p",
                "-an",
                "-movflags",
                "+faststart",
                str(out_mp4),
            ]
            subprocess.run(no_audio_cmd, check=True, capture_output=True, text=True)
            loud = {
                "loudness_lufs": None,
                "true_peak_dbtp": None,
                "tp_rounds": 0,
                "true_peak_status": "pass",
            }
        results.append(
            {
                "index": idx,
                "start_sec": start_sec,
                "end_sec": end_sec,
                "raw_start_sec": raw_start,
                "raw_end_sec": raw_end,
                "snapped": (start_sec != raw_start or end_sec != raw_end),
                "hook_title": hook_title,
                "cta_text": cta_text,
                "layout": layout,
                "safe_zone": safe_zone,
                "reason": item.get("reason", ""),
                "out_mp4": str(out_mp4),
                "ass_file": str(ass_file) if short_segs else None,
                "bytes": out_mp4.stat().st_size,
                "duration_sec": probe_media_duration(out_mp4),
                "resolution": "1080x1920",
                "elapsed_sec": round(time.monotonic() - t0, 2),
                **loud,
            }
        )
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="movie_life thin ffmpeg B2/B3 renderer")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_b2 = sub.add_parser("b2", help="Render B2 episode MP4 from visual + TTS audio + optional ASS")
    p_b2.add_argument("--video", type=Path, required=True)
    p_b2.add_argument("--audio", type=Path, required=True)
    p_b2.add_argument("--out", type=Path, required=True)
    p_b2.add_argument("--ass", type=Path, default=None)
    p_b2.add_argument("--vertical", action="store_true")
    p_b2.add_argument("--bgm", type=Path, default=None)
    p_b2.add_argument("--bgm-duck-db", type=float, default=-26.0)

    p_b3 = sub.add_parser("b3", help="Cut 9:16 Shorts from source MP4 + highlights JSON")
    p_b3.add_argument("--source", type=Path, required=True)
    p_b3.add_argument("--highlights", type=Path, required=True)
    p_b3.add_argument("--out-dir", type=Path, required=True)
    p_b3.add_argument("--captions", type=Path, default=None)
    p_b3.add_argument("--layout", choices=list(B3_LAYOUTS), default="framed",
                      help="Shorts frame layout: framed (default) or full_bleed")
    p_b3.add_argument("--safe-zone", choices=list(B3_SAFE_ZONES), default="standard",
                      help="9:16 subtitle/CTA safe-zone: standard or multiplatform (TikTok/FB Reels)")

    p_rev = sub.add_parser("review", help="Run post-render self-review on an MP4")
    p_rev.add_argument("--mp4", type=Path, required=True)
    p_rev.add_argument("--resolution", default="1920x1080")
    p_rev.add_argument("--ass", type=Path, default=None)
    p_rev.add_argument("--frames-dir", type=Path, default=None)
    p_rev.add_argument("--tts-report", type=Path, default=None)
    p_rev.add_argument("--stt-report", type=Path, default=None)
    p_rev.add_argument("--script-json", type=Path, default=None)
    p_rev.add_argument("--intro-offset-sec", type=float, default=0.0)
    p_rev.add_argument("--max-sync-drift-sec", type=float, default=1.0)
    p_rev.add_argument("--template-plan", type=Path, default=None)

    args = parser.parse_args()
    if args.cmd == "b2":
        res = render_b2_episode(
            args.video,
            args.audio,
            args.out,
            args.ass,
            args.vertical,
            bgm_path=args.bgm,
            bgm_duck_db=args.bgm_duck_db,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "b3":
        highlights = json.loads(args.highlights.read_text(encoding="utf-8"))
        captions = json.loads(args.captions.read_text(encoding="utf-8")) if args.captions else None
        res = render_b3_shorts(
            args.source,
            highlights,
            args.out_dir,
            captions,
            layout=args.layout,
            safe_zone=args.safe_zone,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        res = self_review_render(
            args.mp4,
            expected_resolution=args.resolution,
            ass_path=args.ass,
            review_frames_dir=args.frames_dir,
            fail_on_error=False,
            tts_report=args.tts_report,
            stt_words=args.stt_report,
            script_spec=args.script_json,
            intro_offset_sec=args.intro_offset_sec,
            max_sync_drift_sec=args.max_sync_drift_sec,
            template_plan=args.template_plan,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        if res["status"] != "pass":
            raise SystemExit(1)


if __name__ == "__main__":
    main()
