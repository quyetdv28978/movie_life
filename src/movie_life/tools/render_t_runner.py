"""0-Token M-13 `window.render(t)` Compiler & Lemo-Opuscar VPS CĐ4 Runner.

Bridges `movie_life` (`script.json` + CĐ2 M-11 voice WAV + PhoWhisper `word_timestamps`
+ `procedural_sfx.py` + CĐ3 `.ass` + `self_review_render`) with `/opt/data/workspace/lemo-opuscar`
(`core/render/video.mjs`) across all 4 channel-family templates:
  1. `telestrator`          — Bóng Đá Việt (`ZeroTTS · Tiến Đạt`)
  2. `visual-investigation` — Kỳ Án Châu Á (`VieNeu · Thanh Bình`) & Dấu Vết Xưa (`KorvaTTS · Hữu Đạt`)
  3. `sketchnote`           — Một Ý Đổi Đời (`KorvaTTS · Hữu Đạt`)
  4. `exploded-teardown`    — Mổ Xẻ Thiết Bị (`VieNeu · Hải Đăng`)
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from movie_life import render as ml_render
from movie_life.tools.procedural_sfx import PRESET_BUILDERS, render_sfx_timeline_wav

REPO_ROOT = Path(__file__).resolve().parents[3]
TEMPLATES_DIR = REPO_ROOT / "templates" / "render_t"
DEFAULT_LEMO_ROOT = Path(os.environ.get("LEMO_OPUSCAR_HOME", "/opt/data/workspace/lemo-opuscar"))
DEFAULT_BROWSERS_PATH = os.environ.get("PLAYWRIGHT_BROWSERS_PATH_LEMO", "/opt/data/.cache/ms-playwright")

TEMPLATE_META: dict[str, dict[str, str]] = {
    "telestrator": {
        "html": "telestrator.html",
        "channel": "Bóng Đá Việt",
        "voice": "tiendat",
    },
    "visual-investigation": {
        "html": "visual-investigation.html",
        "channel": "Kỳ Án Châu Á",
        "voice": "Thanh Bình",
    },
    "halftone-dossier": {
        "html": "visual-investigation.html",
        "channel": "Dấu Vết Xưa",
        "voice": "huu_dat",
    },
    "archive-lighttable": {
        "html": "visual-investigation.html",
        "channel": "Dấu Vết Xưa",
        "voice": "huu_dat",
    },
    "pen-wash": {
        "html": "pen-wash.html",
        "channel": "Một Ý Đổi Đời",
        "voice": "huu_dat",
    },
    "sketchnote": {
        "html": "sketchnote.html",
        "channel": "Một Ý Đổi Đời",
        "voice": "huu_dat",
    },
    "exploded-teardown": {
        "html": "exploded-teardown.html",
        "channel": "Mổ Xẻ Thiết Bị",
        "voice": "Hải Đăng",
    },
}


def _norm_token(word: str) -> str:
    s = unicodedata.normalize("NFC", str(word or "")).lower()
    return re.sub(r"[^\w]+", "", s, flags=re.UNICODE)


def _short_phrase(text: str, max_words: int = 7, max_chars: int = 44) -> str:
    clean = re.sub(r"\s+", " ", str(text or "").strip())
    if not clean:
        return "Chi tiết trọng tâm"
    first_clause = re.split(r"[.!?;:—–]", clean)[0].strip() or clean
    words = first_clause.split()
    out: list[str] = []
    word_count = 0
    for w in words:
        is_sep = bool(re.fullmatch(r"[\W_]+", w))
        if not is_sep and word_count >= max_words:
            break
        cand = " ".join([*out, w])
        if len(cand) > max_chars and out:
            break
        out.append(w)
        if not is_sep:
            word_count += 1
    while out and re.fullmatch(r"[\W_]+", out[-1]):
        out.pop()
    return " ".join(out).strip(", ") or words[0][:max_chars]


def _clean_source_tag(text: str, max_chars: int = 42) -> str:
    base = re.split(r"\s+[—–]\s+", re.sub(r"\s+", " ", str(text or "").strip()))[0].strip()
    if "·" in base:
        parts = [p.strip() for p in base.split("·") if p.strip()]
        acc: list[str] = []
        for p in parts:
            p_clean = re.split(r"\s*&\s*", p)[0].strip()
            cand = " · ".join([*acc, p_clean])
            if len(cand) <= max_chars:
                acc.append(p_clean)
            else:
                break
        if acc:
            return " · ".join(acc).upper()
    return _short_phrase(base, 8, max_chars).upper()


def _word_truncate(text: str, max_chars: int = 168) -> str:
    """Truncate text cleanly at sentence or word boundary (never mid-word)."""
    clean = re.sub(r"\s+", " ", str(text or "").strip())
    if len(clean) <= max_chars:
        return clean
    head = clean[: max_chars + 1]
    sent_ends = [m.end() for m in re.finditer(r"[.!?](?=\s|$)", head)]
    good_sents = [pos for pos in sent_ends if max_chars // 2 <= pos <= max_chars]
    if good_sents:
        return clean[: good_sents[-1]].strip()
    sp = head[:max_chars].rfind(" ")
    if sp <= 0:
        return clean[: max_chars - 1].rstrip() + "…"
    trimmed = clean[:sp].rstrip(" ,;:-–—")
    return trimmed + "…"


def _fit_hold_window(text: str, at_sec: float, min_hold: float, total_dur: float) -> tuple[float, float]:
    """Ensure `duration_sec >= required_reading_seconds(text)` inside `[0, total_dur]`."""
    needed = max(float(min_hold), ml_render.required_reading_seconds(text) + 0.25)
    needed = round(min(total_dur, needed), 3)
    start = round(max(0.0, min(float(at_sec), total_dur - needed)), 3)
    dur = round(min(total_dur - start, needed), 3)
    return start, dur


def align_script_beats_and_words(
    script: dict[str, Any],
    stt_words: list[dict[str, Any]] | None = None,
    tts_report: dict[str, Any] | None = None,
    total_duration_sec: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], float]:
    """Build seamless `beats` (0..D) and PhoWhisper-aligned `word_timestamps` matching `narration_display`."""
    raw_beats = list(script.get("beats") or [])
    if not raw_beats:
        raise ValueError("script.json must contain non-empty beats[]")

    flat_stt: list[dict[str, Any]] = []
    for w in stt_words or []:
        tok = str(w.get("word") or "").strip()
        if not tok:
            continue
        s = float(w.get("start", w.get("start_sec", 0.0)))
        e = float(w.get("end", w.get("end_sec", s + 0.15)))
        if e > s:
            flat_stt.append({"word": tok, "norm": _norm_token(tok), "start": s, "end": e})

    if total_duration_sec is not None and total_duration_sec > 0:
        dur = round(float(total_duration_sec), 3)
    elif flat_stt:
        dur = round(max(float(raw_beats[-1].get("end_sec", 0.0)), flat_stt[-1]["end"] + 0.35), 3)
    elif tts_report and float(tts_report.get("total_duration_sec") or 0) > 0:
        dur = round(float(tts_report["total_duration_sec"]), 3)
    else:
        dur = round(float(script.get("duration_sec") or raw_beats[-1].get("end_sec") or 45.0), 3)

    # Tokenize display narration per beat
    beat_tokens: list[list[str]] = []
    all_disp_tokens: list[tuple[int, int, str, str]] = []
    for b_idx, b in enumerate(raw_beats):
        disp = re.sub(r"\s+", " ", str(b.get("narration_display") or b.get("narration_tts") or "").strip())
        toks = disp.split()
        beat_tokens.append(toks)
        for w_idx, tok in enumerate(toks):
            all_disp_tokens.append((b_idx, w_idx, tok, _norm_token(tok)))

    # Map display tokens onto PhoWhisper word timestamps via SequenceMatcher if available
    mapped_times: list[tuple[float, float] | None] = [None] * len(all_disp_tokens)
    if flat_stt and all_disp_tokens:
        a_norms = [t[3] for t in all_disp_tokens]
        b_norms = [w["norm"] for w in flat_stt]
        sm = difflib.SequenceMatcher(a=a_norms, b=b_norms, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                for k in range(i2 - i1):
                    sw = flat_stt[j1 + k]
                    mapped_times[i1 + k] = (sw["start"], sw["end"])
            elif tag == "replace" and (i2 - i1) == (j2 - j1):
                for k in range(i2 - i1):
                    sw = flat_stt[j1 + k]
                    mapped_times[i1 + k] = (sw["start"], sw["end"])

    # Determine seamless beat boundaries [0 .. dur]
    n_beats = len(raw_beats)
    beat_bounds: list[tuple[float, float]] = []
    if any(m is not None for m in mapped_times):
        # Infer beat start from first mapped token of each beat, falling back to proportional weights
        total_words = max(1, len(all_disp_tokens))
        starts: list[float] = [0.0] * n_beats
        offset = 0
        for b_idx, toks in enumerate(beat_tokens):
            if b_idx == 0:
                starts[0] = 0.0
            else:
                found: float | None = None
                for k in range(len(toks)):
                    mt = mapped_times[offset + k]
                    if mt is not None:
                        found = max(starts[b_idx - 1] + 1.0, mt[0] - 0.08)
                        break
                if found is None:
                    found = dur * (offset / total_words)
                starts[b_idx] = round(min(dur - (n_beats - b_idx) * 1.0, found), 3)
            offset += len(toks)
        for b_idx in range(n_beats):
            s = 0.0 if b_idx == 0 else starts[b_idx]
            e = dur if b_idx == n_beats - 1 else starts[b_idx + 1]
            beat_bounds.append((round(s, 3), round(e, 3)))
    else:
        nom_total = sum(
            max(1.0, float(b.get("end_sec", 0)) - float(b.get("start_sec", 0)))
            for b in raw_beats
        )
        acc = 0.0
        for b_idx, b in enumerate(raw_beats):
            w_dur = max(1.0, float(b.get("end_sec", 0)) - float(b.get("start_sec", 0)))
            s = 0.0 if b_idx == 0 else round(dur * (acc / nom_total), 3)
            acc += w_dur
            e = dur if b_idx == n_beats - 1 else round(dur * (acc / nom_total), 3)
            beat_bounds.append((s, e))

    beats_out: list[dict[str, Any]] = []
    words_out: list[dict[str, Any]] = []
    flat_offset = 0
    for b_idx, (b, toks, (bs, be)) in enumerate(zip(raw_beats, beat_tokens, beat_bounds), start=1):
        disp_str = " ".join(toks)
        tts_str = re.sub(r"\s+", " ", str(b.get("narration_tts") or disp_str).strip())
        sec_name = str(b.get("section") or f"Phần {b_idx}").strip()
        beats_out.append(
            {
                "id": f"b{b_idx}",
                "section": sec_name,
                "start_sec": bs,
                "end_sec": be,
                "narration_display": disp_str,
                "narration_tts": tts_str,
            }
        )
        if not toks:
            continue
        pad_s = min(0.18, (be - bs) * 0.04)
        win_s = bs + pad_s
        win_e = be - pad_s
        char_weights = [max(1, len(w)) for w in toks]
        total_chars = sum(char_weights)
        cur_t = win_s
        for k, tok in enumerate(toks):
            mt = mapped_times[flat_offset + k]
            rem_tokens = len(toks) - k - 1
            max_end = win_e - rem_tokens * 0.04
            if mt is not None and win_s - 0.05 <= mt[0] < max_end:
                ws = round(max(cur_t, mt[0]), 3)
                we = round(min(max_end, max(ws + 0.04, mt[1])), 3)
            else:
                share = (win_e - win_s) * (char_weights[k] / total_chars)
                ws = round(cur_t, 3)
                we = round(min(max_end, max(ws + 0.04, ws + share * 0.92)), 3)
            words_out.append({"word": tok, "start": ws, "end": we})
            cur_t = round(min(max_end, we + 0.015), 3)
        flat_offset += len(toks)

    return beats_out, words_out, dur


def compile_script_to_render_t(
    script: dict[str, Any],
    template: str,
    *,
    stt_words: list[dict[str, Any]] | None = None,
    tts_report: dict[str, Any] | None = None,
    duration_sec: float | None = None,
    sidecar: dict[str, Any] | None = None,
    mode: str | None = None,
    voice: str | None = None,
    channel: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """0-Token compiler: `script.json` (+ optional sidecar/PhoWhisper) -> `(fixture, sfx)`."""
    if template not in TEMPLATE_META:
        raise ValueError(f"Unknown render_t template {template!r}; expected {sorted(TEMPLATE_META)}")
    meta = TEMPLATE_META[template]
    beats, words, dur = align_script_beats_and_words(
        script,
        stt_words=stt_words,
        tts_report=tts_report,
        total_duration_sec=duration_sec,
    )
    resolved_voice = voice or meta["voice"]
    resolved_channel = channel or str(script.get("series") or meta["channel"])
    title = str(script.get("title_vi") or script.get("title") or resolved_channel).strip()
    canonical_tpl = (
        "visual-investigation"
        if template in ("visual-investigation", "halftone-dossier", "archive-lighttable")
        else template
    )

    events: list[dict[str, Any]] = []

    def add_sfx(at_t: float, kind: str, gain: float = 0.7, duration: float | None = None, pan: float = 0.0) -> None:
        if kind not in PRESET_BUILDERS:
            raise ValueError(f"Invalid SFX preset {kind!r}")
        t_clamped = round(max(0.02, min(dur - 0.15, float(at_t))), 3)
        ev: dict[str, Any] = {"t": t_clamped, "type": kind, "gain": round(gain, 2), "pan": round(pan, 2)}
        if duration is not None:
            ev["duration"] = round(duration, 2)
        events.append(ev)

    cues: dict[str, Any]
    if canonical_tpl == "pen-wash":
        scenes = (sidecar or {}).get("scenes", {})
        expected = [str(beat.get("beat", i)) for i, beat in enumerate(script["beats"], 1)]
        missing = [number for number in expected if not scenes.get(number)]
        if missing:
            raise ValueError(f"R51 sidecar missing scenes for beats: {', '.join(missing)}")
        if tts_report and not stt_words:
            _, windows = ml_render.align_captions_with_tts_chunks(script, tts_report, audio_dur=dur)
            for index, beat in enumerate(beats):
                beat["start_sec"] = round(windows[index][0], 3) if index else 0.0
                beat["end_sec"] = round(windows[index + 1][0], 3) if index + 1 < len(beats) else dur
        cues = {"scenes": [scenes[number] for number in expected]}
        for beat in beats:
            add_sfx(beat["start_sec"] + 0.12, "pen_scratch", gain=0.32, duration=0.65)
    elif canonical_tpl == "visual-investigation":
        vis_mode = mode or (
            template if template in ("halftone-dossier", "archive-lighttable") else "visual-investigation"
        )
        ep_code = str(script.get("ep_id") or "CASE").upper()[:24]
        sc_beats = {int(b.get("beat", i + 1)): b for i, b in enumerate((sidecar or {}).get("beats") or [])}
        raw_beats_src = list(script.get("beats") or [])
        pins: list[dict[str, Any]] = []
        links: list[dict[str, Any]] = []
        docs: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = []
        stamps: list[dict[str, Any]] = []
        pin_slots = [(22.0, 34.0), (70.0, 36.0), (28.0, 72.0), (74.0, 70.0), (48.0, 52.0)]
        stamp_txt = "ĐÃ ĐỐI CHIẾU HỒ SƠ" if vis_mode != "halftone-dossier" else "HỒ SƠ LƯU TRỮ"
        st_at, st_dur = _fit_hold_window(stamp_txt, max(0.5, beats[-1]["start_sec"] + 0.35), 6.0, dur)

        def _pin_stage_dist(ax: float, ay: float, bx: float, by: float) -> float:
            return (((ax - bx) * 10.68) ** 2 + ((ay - by) * 7.26) ** 2) ** 0.5

        for idx, b in enumerate(beats):
            raw_b = raw_beats_src[idx] if idx < len(raw_beats_src) else {}
            sc_b = sc_beats.get(idx + 1, {})
            ev_b = sc_b.get("evidence") or {}
            slot_x, slot_y = pin_slots[idx % len(pin_slots)]
            raw_anchors = sc_b.get("cd1_pin_anchors_1000") or ev_b.get("pins") or []
            if raw_anchors:
                p_label = _short_phrase(str(raw_anchors[0].get("label") or b["section"]), 6, 38)
            else:
                p_label = _short_phrase(f"{b['section']}: {b['narration_display']}", 6, 38)

            # Cap simultaneous nodes to <= 4 in long-form (>5 beats) so the board never overcrowds
            if len(beats) <= 5:
                target_end = dur
            else:
                target_end = float(beats[min(len(beats) - 1, idx + 3)]["end_sec"])
            p_at, p_dur = _fit_hold_window(p_label, b["start_sec"], max(1.0, target_end - b["start_sec"]), dur)
            p_end = p_at + p_dur
            overlaps_stamp = max(p_at, st_at) < min(p_end, st_at + st_dur) - 0.05

            cand_coords: list[tuple[float, float]] = []
            for anc in raw_anchors:
                ax = round(clamp_num(float(anc.get("x", slot_x * 10)) / 10.0, 16.0, 84.0), 1)
                ay = round(clamp_num(float(anc.get("y", slot_y * 10)) / 10.0, 18.0, 80.0), 1)
                if overlaps_stamp and ax > 56.0 and ay < 32.0:
                    ay = 35.0
                cand_coords.append((ax, ay))
            for sx, sy in (*pin_slots[idx % len(pin_slots) :], *pin_slots[: idx % len(pin_slots)]):
                cand_coords.append((sx, sy))

            co_pins = [
                prev
                for prev in pins
                if max(p_at, float(prev["at_sec"])) < min(p_end, float(prev["at_sec"]) + float(prev["duration_sec"])) - 0.05
            ]
            px, py = cand_coords[0]
            best_min_d = -1.0
            for cx, cy in cand_coords:
                if overlaps_stamp and cx > 56.0 and cy < 32.0:
                    continue
                min_d = min((_pin_stage_dist(cx, cy, float(op["x"]), float(op["y"])) for op in co_pins), default=9999.0)
                if min_d >= 230.0:
                    px, py = cx, cy
                    break
                if min_d > best_min_d:
                    best_min_d = min_d
                    px, py = cx, cy

            pin_id = f"p{idx + 1}"
            pins.append(
                {
                    "id": pin_id,
                    "tag": f"{idx + 1:02d}",
                    "label": p_label,
                    "x": px,
                    "y": py,
                    "at_sec": p_at,
                    "duration_sec": p_dur,
                }
            )
            add_sfx(b["start_sec"] + 0.08, "click", gain=0.62, pan=-0.2 if px < 50 else 0.2)
            add_sfx(b["start_sec"] + 0.42, "marker_stroke", gain=0.68, duration=0.35, pan=0.15)

            if idx > 0:
                prev_pin = pins[idx - 1]
                lk_at = round(b["start_sec"] + 0.2, 3)
                prev_end = float(prev_pin["at_sec"]) + float(prev_pin["duration_sec"])
                lk_end = min(p_end, prev_end)
                if lk_end - lk_at >= 1.2:
                    links.append(
                        {
                            "from": prev_pin["id"],
                            "to": pin_id,
                            "at_sec": lk_at,
                            "duration_sec": round(lk_end - lk_at, 3),
                            "draw_sec": 0.75,
                        }
                    )
                    add_sfx(b["start_sec"] + 0.2, "whoosh", gain=0.55, duration=0.32)

            hl_txt = str(ev_b.get("highlight_text") or _short_phrase(b["narration_display"], 9, 54)).strip()
            raw_doc_title = str(ev_b.get("doc_title") or raw_b.get("title") or b["section"]).strip()
            clean_doc_title = re.sub(r"\s*\([“\"'].*?[”\"']\)\s*$", "", raw_doc_title).strip() or raw_doc_title
            raw_excerpt = str(ev_b.get("excerpt_text") or b["narration_display"]).strip()
            doc_entry: dict[str, Any] = {
                "source_tag": _clean_source_tag(str(ev_b.get("doc_source") or resolved_channel), 42),
                "title": _short_phrase(clean_doc_title, 12, 48).upper(),
                "excerpt": _word_truncate(raw_excerpt, 168),
                "highlight": hl_txt,
            }
            if sc_b.get("cd1_image"):
                doc_entry["image"] = str(sc_b["cd1_image"])
            docs.append(doc_entry)

            f_txt = _short_phrase(hl_txt, 6, 38)
            f_at, f_dur = _fit_hold_window(f_txt, b["start_sec"] + 0.3, max(1.0, target_end - b["start_sec"] - 0.3), dur)
            findings.append(
                {
                    "text": f_txt,
                    "status": "unresolved" if ("không rõ" in b["narration_display"].lower() or "chưa" in b["narration_display"].lower()) else "verified",
                    "at_sec": f_at,
                    "duration_sec": f_dur,
                }
            )

        stamps.append({"text": stamp_txt, "x": 79, "y": 18, "angle_deg": -7, "at_sec": st_at, "duration_sec": st_dur})
        add_sfx(st_at, "dossier_stamp", gain=0.88, pan=0.18)
        if dur >= 12.0:
            add_sfx(min(dur - 1.0, beats[-1]["start_sec"]), "heartbeat", gain=0.55)

        cues = {
            "mode": vis_mode,
            "case_code": f"HỒ SƠ #{ep_code}",
            "pins": pins,
            "links": links,
            "documents": docs,
            "findings": findings,
            "stamps": stamps,
        }
    elif canonical_tpl == "exploded-teardown":
        layer_kinds = ["housing", "roller", "pcb", "sensor", "chassis"]
        layer_Defaults = [
            ("Vỏ mặt & Khe dẫn hướng", "Hợp kim nhôm · Khe chuẩn 1,2 mm"),
            ("Cụm con lăn tách đơn", "Ma sát kép · Tách từng đơn vị"),
            ("Bo mạch điều khiển FR-4", "Vi xử lý MCU-U1 · Xung kiểm tra"),
            ("Cầu cảm biến quang kép", "Thu phát hồng ngoại · Đo 2 lớp"),
            ("Khung đáy & Ngăn thu hồi", "Thép dập · Cách ly mẫu lỗi"),
        ]
        layers = []
        callouts = []
        for idx, (kind, (def_name, def_spec)) in enumerate(zip(layer_kinds, layer_Defaults)):
            lid = f"L{idx + 1}"
            layers.append(
                {
                    "id": lid,
                    "kind": kind,
                    "name": def_name,
                    "spec": def_spec,
                    "width_units": 225 - (10 if kind == "pcb" else 0),
                    "depth_units": 145 - (8 if kind == "pcb" else 0),
                    "thickness_px": 16 if kind == "pcb" else 22,
                }
            )
        add_sfx(2.2, "whoosh", gain=0.68, duration=0.45)
        add_sfx(2.6, "clack", gain=0.65, pan=-0.15)

        for idx, b in enumerate(beats[:4]):
            lid = f"L{min(idx + 1, len(layers))}"
            c_name = _short_phrase(b["section"], 5, 32)
            c_spec = layer_Defaults[min(idx, len(layer_Defaults) - 1)][1]
            c_detail = _short_phrase(b["narration_display"], 9, 54)
            c_at, c_dur = _fit_hold_window(
                f"{c_name} {c_spec}",
                b["start_sec"] + 0.2,
                max(6.5, b["end_sec"] - b["start_sec"] - 0.2),
                dur,
            )
            callouts.append(
                {
                    "index": f"0{idx + 1}",
                    "layer": lid,
                    "slot": idx % 4,
                    "name": c_name,
                    "spec": c_spec,
                    "detail": c_detail,
                    "at_sec": c_at,
                    "duration_sec": c_dur,
                }
            )
            add_sfx(c_at, "click", gain=0.62, pan=0.22)
            add_sfx(c_at + 0.25, "pen_scratch", gain=0.65, duration=0.35, pan=0.25)

        dim_text = "SAI SỐ ĐO < 0,05 mm"
        dm_at, dm_dur = _fit_hold_window(dim_text, max(3.0, dur * 0.25), max(8.0, dur * 0.55), dur)
        close_at = round(max(dur - 5.2, dur * 0.84), 2)
        add_sfx(close_at, "whoosh", gain=0.62, duration=0.38)
        add_sfx(min(dur - 0.6, close_at + 2.2), "thump", gain=0.72)
        cues = {
            "surface": mode if mode in ("studio", "whiteboard") else "studio",
            "open_at_sec": 2.0,
            "open_duration_sec": 4.2,
            "close_at_sec": close_at,
            "close_duration_sec": 3.4,
            "layers": layers,
            "callouts": callouts,
            "dimensions": [{"text": dim_text, "span_px": 132, "at_sec": dm_at, "duration_sec": dm_dur}],
        }
    elif canonical_tpl == "telestrator":
        raw_beats_src = list(script.get("beats") or [])
        formations = [
            (idx, rb.get("formation"))
            for idx, rb in enumerate(raw_beats_src)
            if isinstance(rb.get("formation"), dict)
        ]
        is_vn = any(
            kw in f"{title} {resolved_channel}".lower()
            for kw in ("việt", "mỹ đình", "công vinh", "thường châu")
        )
        home_color = "#C81D25" if is_vn else "#1d4ed8"
        away_color = "#1E3A5F" if is_vn else "#dc2626"
        attack_banner = (
            "ĐỘI TUYỂN VIỆT NAM  →  HƯỚNG TẤN CÔNG" if is_vn else "ĐỘI CHỦ NHÀ  →  HƯỚNG TẤN CÔNG"
        )

        players_by_id: dict[str, dict[str, Any]] = {}
        explicit_passes_by_beat: dict[int, list[dict[str, Any]]] = {}

        for b_idx, form in formations:
            if b_idx >= len(beats):
                continue
            b_info = beats[b_idx]
            if form.get("home_color"):
                home_color = str(form["home_color"])
            if form.get("away_color"):
                away_color = str(form["away_color"])
            for fp in form.get("players") or []:
                pid = str(fp.get("id") or fp.get("number") or f"P{len(players_by_id) + 1}")
                p_name = str(fp.get("label") or fp.get("name") or "").strip()
                px_val = float(fp.get("x", 50))
                py_val = float(fp.get("y", 50))
                if pid not in players_by_id:
                    players_by_id[pid] = {
                        "id": pid,
                        "name": p_name,
                        "label": p_name,
                        "number": int(fp.get("number", len(players_by_id) + 1)),
                        "team": str(fp.get("team") or "home"),
                        "x": px_val,
                        "y": py_val,
                        "runs": [],
                    }
                else:
                    if p_name and not players_by_id[pid].get("name"):
                        players_by_id[pid]["name"] = p_name
                        players_by_id[pid]["label"] = p_name
                if fp.get("to_x") is not None and fp.get("to_y") is not None:
                    players_by_id[pid]["runs"].append(
                        {
                            "at_sec": round(b_info["start_sec"] + 0.35, 3),
                            "duration_sec": round(min(2.6, max(1.1, (b_info["end_sec"] - b_info["start_sec"]) * 0.38)), 3),
                            "from_x": px_val,
                            "from_y": py_val,
                            "to_x": float(fp["to_x"]),
                            "to_y": float(fp["to_y"]),
                        }
                    )

            for ps in form.get("passes") or []:
                p_from = str(ps.get("from") or "")
                p_to = str(ps.get("to") or "")
                if p_from and p_to and p_from != p_to:
                    rel_at = float(ps.get("at_sec", 0.4))
                    abs_at = round(min(b_info["end_sec"] - 0.8, b_info["start_sec"] + max(0.25, rel_at)), 3)
                    p_dur = round(max(1.1, float(ps.get("duration_sec", 1.8))), 3)
                    explicit_passes_by_beat.setdefault(b_idx, []).append(
                        {
                            "from": p_from,
                            "to": p_to,
                            "at_sec": abs_at,
                            "duration_sec": p_dur,
                            "color": str(ps.get("color") or "#facc15"),
                        }
                    )

        if players_by_id:
            support_pool = [
                {"id": "S_GK", "name": "Hồng Sơn" if is_vn else "Thủ môn", "number": 1, "team": "home", "x": 10.0, "y": 50.0},
                {"id": "S_CB", "name": "Như Thành" if is_vn else "Trung vệ", "number": 4, "team": "home", "x": 28.0, "y": 36.0},
                {"id": "S_CM", "name": "Tài Em" if is_vn else "Tiền vệ", "number": 22, "team": "home", "x": 45.0, "y": 42.0},
                {"id": "S_RW", "name": "Vũ Phong" if is_vn else "Tiền vệ phải", "number": 17, "team": "home", "x": 62.0, "y": 72.0},
                {"id": "S_D1", "name": "Trung vệ", "number": 5, "team": "away", "x": 79.0, "y": 34.0},
                {"id": "S_D2", "name": "Hậu vệ", "number": 6, "team": "away", "x": 76.0, "y": 64.0},
                {"id": "S_AGK", "name": "Thủ môn", "number": 23, "team": "away", "x": 95.0, "y": 50.0},
            ]
            used_nums = {(p["team"], p["number"]) for p in players_by_id.values()}
            has_away_gk = any(p["team"] == "away" and float(p["x"]) >= 88.0 for p in players_by_id.values())
            for sp in support_pool:
                if sp["id"] == "S_AGK" and has_away_gk:
                    continue
                if (sp["team"], sp["number"]) in used_nums:
                    continue
                too_close = any(
                    ((float(ep["x"]) - sp["x"]) ** 2 + (float(ep["y"]) - sp["y"]) ** 2) ** 0.5 < 13.0
                    for ep in players_by_id.values()
                )
                if too_close:
                    continue
                players_by_id[sp["id"]] = {**sp, "label": sp["name"], "runs": []}
                used_nums.add((sp["team"], sp["number"]))
            players = list(players_by_id.values())
        else:
            players = [
                {"id": "H1", "name": "Thủ môn", "label": "Thủ môn", "number": 1, "team": "home", "x": 10, "y": 50},
                {
                    "id": "H2",
                    "name": "Hậu vệ",
                    "label": "Hậu vệ",
                    "number": 4,
                    "team": "home",
                    "x": 26,
                    "y": 32,
                    "to_x": 34,
                    "to_y": 28,
                    "run_at_sec": 0.5,
                    "run_duration_sec": 4.0,
                },
                {
                    "id": "H3",
                    "name": "Tiền vệ trụ",
                    "label": "Tiền vệ trụ",
                    "number": 8,
                    "team": "home",
                    "x": 43,
                    "y": 54,
                    "to_x": 51,
                    "to_y": 48,
                    "run_at_sec": round(dur * 0.22, 2),
                    "run_duration_sec": 4.2,
                },
                {
                    "id": "H4",
                    "name": "Nhạc trưởng",
                    "label": "Nhạc trưởng",
                    "number": 10,
                    "team": "home",
                    "x": 59,
                    "y": 35,
                    "to_x": 68,
                    "to_y": 39,
                    "run_at_sec": round(dur * 0.45, 2),
                    "run_duration_sec": 4.2,
                },
                {
                    "id": "H5",
                    "name": "Tiền đạo",
                    "label": "Tiền đạo",
                    "number": 9,
                    "team": "home",
                    "x": 76,
                    "y": 50,
                    "to_x": 85,
                    "to_y": 47,
                    "run_at_sec": round(dur * 0.65, 2),
                    "run_duration_sec": 3.8,
                },
                {"id": "A1", "name": "Trung vệ", "label": "Trung vệ", "number": 5, "team": "away", "x": 73, "y": 36},
                {"id": "A2", "name": "Hậu vệ", "label": "Hậu vệ", "number": 3, "team": "away", "x": 69, "y": 65},
                {"id": "A3", "name": "Thủ môn", "label": "Thủ môn", "number": 23, "team": "away", "x": 93, "y": 50},
            ]

        home_outfield = sorted(
            [p for p in players if p["team"] == "home" and float(p["x"]) > 16.0],
            key=lambda item: float(item["x"]),
        )
        if len(home_outfield) < 2:
            home_outfield = [p for p in players if p["team"] == "home"]

        passes = []
        highlights = []
        labels = []
        for idx, b in enumerate(beats):
            b_len = max(1.5, float(b["end_sec"]) - float(b["start_sec"]))
            sec_label = _short_phrase(b["section"], 7, 34)
            beat_passes = explicit_passes_by_beat.get(idx)
            if beat_passes:
                for p_i, bp in enumerate(beat_passes):
                    ps_entry = dict(bp)
                    if p_i == 0 and not ps_entry.get("label"):
                        from_obj = next((p for p in players if p["id"] == ps_entry["from"]), None)
                        to_obj = next((p for p in players if p["id"] == ps_entry["to"]), None)
                        if from_obj and to_obj and from_obj.get("name") and to_obj.get("name"):
                            ps_entry["label"] = f"{from_obj['name']} → {to_obj['name']}"
                        else:
                            ps_entry["label"] = sec_label
                    passes.append(ps_entry)
                    add_sfx(ps_entry["at_sec"], "marker_stroke", gain=0.75, duration=0.45)
                hl_player_id = beat_passes[0]["to"] if beat_passes[0]["to"] in {p["id"] for p in players} else beat_passes[0]["from"]
            else:
                p_from = home_outfield[idx % len(home_outfield)]["id"]
                p_to = home_outfield[(idx + 1) % len(home_outfield)]["id"]
                if p_from != p_to:
                    p_at = round(b["start_sec"] + 0.45, 3)
                    from_obj = next((p for p in players if p["id"] == p_from), None)
                    to_obj = next((p for p in players if p["id"] == p_to), None)
                    p_lbl = (
                        f"#{from_obj['number']} → #{to_obj['number']}"
                        if (from_obj and to_obj)
                        else sec_label
                    )
                    passes.append(
                        {
                            "from": p_from,
                            "to": p_to,
                            "at_sec": p_at,
                            "duration_sec": round(min(2.6, b_len * 0.42), 3),
                            "label": p_lbl,
                        }
                    )
                    add_sfx(p_at, "marker_stroke", gain=0.75, duration=0.45)
                # Add a mid-beat continuation pass on long beats (>10s) so tactical motion stays rich
                if b_len >= 10.5 and len(home_outfield) >= 3:
                    p2_from = p_to
                    p2_to = home_outfield[(idx + 2) % len(home_outfield)]["id"]
                    if p2_from != p2_to:
                        p2_at = round(b["start_sec"] + b_len * 0.54, 3)
                        passes.append(
                            {
                                "from": p2_from,
                                "to": p2_to,
                                "at_sec": p2_at,
                                "duration_sec": round(min(2.4, b_len * 0.28), 3),
                            }
                        )
                        add_sfx(p2_at, "whoosh", gain=0.58, duration=0.35)
                hl_player_id = p_to

            hl_label = _short_phrase(b["section"], 7, 32)
            hl_stat = _short_phrase(b["narration_display"], 6, 32)
            h_at, h_dur = _fit_hold_window(
                f"{hl_label} {hl_stat}", b["start_sec"], b_len, dur
            )
            highlights.append(
                {
                    "player": hl_player_id,
                    "at_sec": h_at,
                    "duration_sec": h_dur,
                    "label": hl_label,
                    "stat": hl_stat,
                }
            )
            add_sfx(b["start_sec"] + 0.1, "pop", gain=0.65)

        lb_txt = _short_phrase(resolved_channel or title, 6, 36)
        l_at, l_dur = _fit_hold_window(lb_txt, beats[0]["start_sec"] + 0.5, min(12.0, dur * 0.4), dur)
        labels.append({"text": lb_txt, "at_sec": l_at, "duration_sec": l_dur, "x": 50, "y": 82})
        cues = {
            "freeze_label": {"text": "PHÂN TÍCH SA BÀN", "at_sec": 0.0, "duration_sec": dur},
            "home_color": home_color,
            "away_color": away_color,
            "attack_banner": attack_banner,
            "players": players,
            "passes": passes,
            "highlights": highlights,
            "labels": labels,
        }
    else:  # sketchnote
        raw_beats_src = list(script.get("beats") or [])
        sketch_stopwords = {
            "của", "cho", "với", "như", "này", "khi", "một", "các", "những",
            "trong", "hay", "được", "phải", "rằng", "theo", "trên", "dưới",
        }

        def _infer_sketch_icon(txt: str, fallback_idx: int) -> str:
            low = txt.lower()
            if any(k in low for k in ("không phải", "đọc sai", "sai lầm", "ngụy biện")):
                return "ban"
            if any(k in low for k in ("kiểm chứng", "nghiên cứu", "khoa học", "bằng chứng", "đối chứng")):
                return "scale"
            if any(k in low for k in ("vũ trụ", "la bàn", "trung tâm", "định hướng")):
                return "compass"
            if any(k in low for k in ("núi", "hành động", "bước", "chú ý", "thói quen")):
                return "mountain"
            if any(k in low for k in ("ngụ ngôn", "bí mật", "truyền thuyết", "cuốn sách", "chương", "trang")):
                return "book"
            if any(k in low for k in ("hấp dẫn", "nam châm", "thu hút")):
                return "magnet"
            if any(k in low for k in ("nên đọc", "verdict", "kết luận")):
                return "check"
            return ("compass", "book", "bulb", "mountain", "check")[fallback_idx % 5]

        def _format_am_node_text(raw_label: str, rel_note: str, beat_num: int, is_primary: bool) -> tuple[str, str]:
            clean_lbl = re.sub(r"\s+", " ", str(raw_label or "").strip())
            clean_note = re.sub(r"\s+", " ", str(rel_note or "").strip())
            prefix = f"{beat_num} · " if is_primary else ""
            if ":" in clean_lbl:
                head, tail = [p.strip() for p in clean_lbl.split(":", 1)]
                n_title = _word_truncate(f"{prefix}{head}", 30)
                cap_tail = tail[:1].upper() + tail[1:] if tail else ""
                if len(cap_tail) <= 18 and clean_note:
                    note_tail = clean_note.split(":", 1)[-1].strip() if ":" in clean_note else clean_note
                    if note_tail.lower() != cap_tail.lower() and cap_tail.lower() not in note_tail.lower():
                        n_text = _word_truncate(f"{cap_tail} — {note_tail}", 52)
                    else:
                        n_text = _word_truncate(clean_note, 52)
                else:
                    n_text = _word_truncate(cap_tail or clean_note or clean_lbl, 52)
                return n_title, n_text

            if len(clean_lbl) <= 26:
                n_title = _word_truncate(f"{prefix}{clean_lbl}", 30)
                if clean_note and clean_note.lower() != clean_lbl.lower():
                    n_text = _word_truncate(clean_note, 52)
                else:
                    n_text = _word_truncate(clean_lbl, 52)
                return n_title, n_text

            if clean_note and ":" in clean_note:
                note_head = clean_note.split(":", 1)[0].strip()
                n_title = _word_truncate(f"{prefix}{note_head}", 30)
            else:
                m_paren = re.match(r"^(.+?\(\d{4}\))", clean_lbl)
                short_head = m_paren.group(1) if m_paren else _short_phrase(clean_lbl, 3, 22)
                n_title = _word_truncate(f"{prefix}{short_head}", 30)
            n_text = _word_truncate(clean_lbl, 54)
            return n_title, n_text

        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        spreads: list[dict[str, Any]] = []
        known_prev_nodes: dict[str, dict[str, Any]] = {}

        for idx, b in enumerate(beats):
            raw_b = raw_beats_src[idx] if idx < len(raw_beats_src) else {}
            am = raw_b.get("argument_map") if isinstance(raw_b.get("argument_map"), dict) else None
            bs = float(b["start_sec"])
            be = float(b["end_sec"])
            b_len = max(1.2, be - bs)
            beat_words = [
                w for w in words if bs - 0.02 <= float(w["start"]) and float(w["end"]) <= be + 0.02
            ]
            if idx > 0:
                add_sfx(bs + 0.04, "whoosh", gain=0.46, duration=0.28)

            if am and isinstance(am.get("nodes"), list) and am["nodes"]:
                am_nodes = [nd for nd in am["nodes"] if isinstance(nd, dict)]
                am_links = [lk for lk in (am.get("links") or []) if isinstance(lk, dict)]
                scale_div = 10.0 if any(
                    float(nd.get("x", 0)) > 100.0 or float(nd.get("y", 0)) > 100.0 for nd in am_nodes
                ) else 1.0
                cur_orig_ids = {str(nd.get("id") or f"b{idx + 1}_n{j}") for j, nd in enumerate(am_nodes)}

                # Index helpful link notes per node id
                note_for_node: dict[str, str] = {}
                for lk in am_links:
                    lf = str(lk.get("from") or "")
                    lt = str(lk.get("to") or "")
                    lnote = str(lk.get("note") or "").strip()
                    if lnote:
                        if lt in cur_orig_ids and lt not in note_for_node:
                            note_for_node[lt] = lnote
                        if lf in cur_orig_ids and lf not in note_for_node:
                            note_for_node[lf] = lnote

                raw_coords = [
                    (
                        round(clamp_num(float(nd.get("x", 50.0 * scale_div)) / scale_div, 22.0, 78.0), 1),
                        round(clamp_num(float(nd.get("y", 50.0 * scale_div)) / scale_div, 28.0, 74.0), 1),
                    )
                    for nd in am_nodes
                ]

                # Check incoming cross-beat links so previous beat connects visually into this spread
                incoming_links = [
                    lk
                    for lk in am_links
                    if str(lk.get("from") or "") in known_prev_nodes
                    and str(lk.get("to") or "") in cur_orig_ids
                ]
                bridge_map: dict[str, str] = {}
                if incoming_links:
                    src_orig = str(incoming_links[0].get("from"))
                    top_center_busy = any(abs(cx - 50.0) < 18.0 and cy < 44.0 for cx, cy in raw_coords)
                    if top_center_busy:
                        bx_pos, by_pos = 19.5, 20.0
                        raw_coords = [
                            (round(max(55.0, cx), 1) if (abs(cx - 50.0) < 16.0 and cy < 44.0) else cx, cy)
                            for cx, cy in raw_coords
                        ]
                    else:
                        bx_pos, by_pos = 50.0, 17.5
                        raw_coords = [
                            (cx, round(max(36.0, cy), 1) if cy < 35.0 else cy)
                            for cx, cy in raw_coords
                        ]
                    br_id = f"b{idx + 1}_bridge"
                    br_title = "Mạch trước"
                    br_text = _word_truncate(known_prev_nodes[src_orig]["short"], 36)
                    br_need = max(2.0, ml_render.required_reading_seconds(f"{br_title} {br_text}") + 0.2)
                    if b_len >= br_need + 0.1:
                        br_at, br_dur = round(bs + 0.04, 3), round(be - (bs + 0.04), 3)
                    else:
                        br_at, br_dur = _fit_hold_window(f"{br_title} {br_text}", bs, b_len, dur)
                    nodes.append(
                        {
                            "id": br_id,
                            "beat_id": b["id"],
                            "kind": "bridge",
                            "icon": "compass",
                            "title": br_title,
                            "text": br_text,
                            "x": bx_pos,
                            "y": by_pos,
                            "at_sec": br_at,
                            "duration_sec": br_dur,
                        }
                    )
                    bridge_map[src_orig] = br_id

                mapped_ids: dict[str, str] = {}
                node_lookup: dict[str, dict[str, Any]] = {}
                prev_at = bs
                for j, (nd, (nx, ny)) in enumerate(zip(am_nodes, raw_coords)):
                    orig_id = str(nd.get("id") or f"b{idx + 1}_n{j + 1}")
                    nid = f"b{idx + 1}_{orig_id}" if not orig_id.startswith(f"b{idx + 1}_") else orig_id
                    raw_lbl = str(nd.get("label") or b["section"]).strip()
                    n_title, n_text = _format_am_node_text(
                        raw_lbl, note_for_node.get(orig_id, ""), idx + 1, j == 0
                    )
                    needed = max(2.2, ml_render.required_reading_seconds(f"{n_title} {n_text}") + 0.25)

                    if j == 0:
                        cand_at = bs + (0.28 if bridge_map else 0.06)
                    else:
                        kw_norms = [
                            _norm_token(tok)
                            for tok in raw_lbl.split()
                            if len(_norm_token(tok)) >= 3 and _norm_token(tok) not in sketch_stopwords
                        ]
                        matched_t: float | None = None
                        if kw_norms and beat_words:
                            bw_norms = [_norm_token(w["word"]) for w in beat_words]
                            # Prefer 2-word phrase match after prev_at + 0.8s
                            if len(kw_norms) >= 2:
                                for wi in range(len(beat_words) - 1):
                                    if float(beat_words[wi]["start"]) < prev_at + 0.8:
                                        continue
                                    pair = (bw_norms[wi], bw_norms[wi + 1])
                                    if any(
                                        pair == (kw_norms[ki], kw_norms[ki + 1])
                                        for ki in range(len(kw_norms) - 1)
                                    ):
                                        matched_t = float(beat_words[wi]["start"]) - 0.12
                                        break
                            if matched_t is None:
                                for wi, bwn in enumerate(bw_norms):
                                    if float(beat_words[wi]["start"]) < prev_at + 1.0:
                                        continue
                                    if len(bwn) >= 3 and bwn in kw_norms:
                                        matched_t = float(beat_words[wi]["start"]) - 0.12
                                        break
                        prop_at = bs + (j / max(2, len(am_nodes))) * (b_len * 0.60)
                        cand_at = min(bs + b_len * 0.68, matched_t) if matched_t is not None else prop_at
                        cand_at = max(prev_at + min(2.0, b_len * 0.18), cand_at)

                    if b_len >= needed + 0.12:
                        n_at = round(clamp_num(cand_at, bs, be - needed), 3)
                        n_dur = round(be - n_at, 3)
                    else:
                        n_at, n_dur = _fit_hold_window(f"{n_title} {n_text}", cand_at, max(needed, b_len * 0.5), dur)
                    prev_at = n_at

                    node_obj = {
                        "id": nid,
                        "beat_id": b["id"],
                        "kind": "primary" if j == 0 else "detail",
                        "icon": _infer_sketch_icon(f"{raw_lbl} {n_text}", idx + j),
                        "title": n_title,
                        "text": n_text,
                        "x": nx,
                        "y": ny,
                        "at_sec": n_at,
                        "duration_sec": n_dur,
                    }
                    nodes.append(node_obj)
                    mapped_ids[orig_id] = nid
                    node_lookup[nid] = node_obj
                    known_prev_nodes[orig_id] = {"short": raw_lbl, "mapped_id": nid}
                    add_sfx(
                        n_at + 0.06,
                        "pen_scratch",
                        gain=0.68,
                        duration=0.40,
                        pan=-0.18 if nx < 40 else (0.18 if nx > 60 else 0.0),
                    )

                seen_edges: set[tuple[str, str]] = set()
                for lk in am_links:
                    lf_raw = str(lk.get("from") or "")
                    lt_raw = str(lk.get("to") or "")
                    src_id = mapped_ids.get(lf_raw) or bridge_map.get(lf_raw)
                    dst_id = mapped_ids.get(lt_raw)
                    if not src_id or not dst_id or src_id == dst_id or (src_id, dst_id) in seen_edges:
                        continue
                    seen_edges.add((src_id, dst_id))
                    dst_at = float(node_lookup[dst_id]["at_sec"])
                    src_at = float(node_lookup[src_id]["at_sec"]) if src_id in node_lookup else bs
                    e_at = round(min(be - 0.7, max(src_at, dst_at) + 0.12), 3)
                    raw_note = str(lk.get("note") or "").strip()
                    dst_txt = f"{node_lookup[dst_id]['title']} {node_lookup[dst_id]['text']}".lower()
                    src_txt = (
                        f"{node_lookup[src_id]['title']} {node_lookup[src_id]['text']}".lower()
                        if src_id in node_lookup
                        else ""
                    )
                    note_tail = raw_note.split(":", 1)[-1].strip().lower() if ":" in raw_note else raw_note.lower()
                    e_note = (
                        ""
                        if (not raw_note or (note_tail and (note_tail in dst_txt or note_tail in src_txt)))
                        else _word_truncate(raw_note, 34)
                    )
                    edges.append(
                        {
                            "from": src_id,
                            "to": dst_id,
                            "beat_id": b["id"],
                            "at_sec": e_at,
                            "duration_sec": 1.15,
                            "label": e_note,
                        }
                    )
                    add_sfx(e_at, "marker_stroke", gain=0.64, duration=0.32)

                hl_range = am.get("highlight_word_range")
                if (
                    isinstance(hl_range, list)
                    and len(hl_range) == 2
                    and beat_words
                    and 0 <= int(hl_range[0]) < len(beat_words)
                ):
                    hi0 = max(0, int(hl_range[0]))
                    hi1 = min(len(beat_words) - 1, max(hi0, int(hl_range[1])))
                    hl_s = round(float(beat_words[hi0]["start"]), 3)
                    hl_e = round(float(beat_words[hi1]["end"]), 3)
                else:
                    hl_s = round(bs + b_len * 0.25, 3)
                    hl_e = round(bs + b_len * 0.78, 3)
                add_sfx(hl_s, "pop", gain=0.52)

                spreads.append(
                    {
                        "beat_id": b["id"],
                        "beat_index": idx + 1,
                        "total_beats": len(beats),
                        "start_sec": bs,
                        "end_sec": be,
                        "section": b["section"],
                        "thesis": _word_truncate(str(am.get("thesis") or b["narration_display"]), 96),
                        "highlight_text": _word_truncate(str(am.get("highlight_text") or ""), 88),
                        "highlight_start_sec": hl_s,
                        "highlight_end_sec": hl_e,
                    }
                )
            else:
                # 0-Token fallback for scripts without explicit argument_map: split beat into 2-3 progressive clauses
                clauses = [
                    c.strip()
                    for c in re.split(r"(?<=[.!?;:])\s+", b["narration_display"])
                    if c.strip()
                ]
                if len(clauses) == 1 and len(clauses[0]) > 54 and "," in clauses[0]:
                    parts = [p.strip() for p in clauses[0].split(",") if p.strip()]
                    if len(parts) >= 2:
                        mid = max(1, len(parts) // 2)
                        clauses = [", ".join(parts[:mid]), ", ".join(parts[mid:])]
                clauses = clauses[:3] if b_len >= 9.0 else clauses[:2]
                if not clauses:
                    clauses = [b["narration_display"]]

                slot_sets = {
                    1: [(50.0, 48.0)],
                    2: [(33.0, 34.0), (67.0, 68.0)],
                    3: [(50.0, 28.0), (24.0, 72.0), (76.0, 72.0)],
                }
                slots = slot_sets[min(3, len(clauses))]
                beat_nids: list[str] = []
                prev_at = bs
                for j, (cl, (nx, ny)) in enumerate(zip(clauses, slots)):
                    nid = f"b{idx + 1}_n{j + 1}"
                    if j == 0:
                        n_title = _word_truncate(f"{idx + 1} · {b['section']}", 28)
                    else:
                        n_title = _word_truncate(f"Ý {idx + 1}.{j + 1}", 24)
                    n_text = _word_truncate(cl, 52)
                    needed = max(2.2, ml_render.required_reading_seconds(f"{n_title} {n_text}") + 0.25)
                    cand_at = bs + (0.06 if j == 0 else (j / len(clauses)) * (b_len * 0.58))
                    cand_at = max(prev_at + (0.0 if j == 0 else min(1.8, b_len * 0.22)), cand_at)
                    if b_len >= needed + 0.12:
                        n_at = round(clamp_num(cand_at, bs, be - needed), 3)
                        n_dur = round(be - n_at, 3)
                    else:
                        n_at, n_dur = _fit_hold_window(f"{n_title} {n_text}", cand_at, max(needed, b_len * 0.5), dur)
                    prev_at = n_at
                    nodes.append(
                        {
                            "id": nid,
                            "beat_id": b["id"],
                            "kind": "primary" if j == 0 else "detail",
                            "icon": _infer_sketch_icon(f"{b['section']} {cl}", idx + j),
                            "title": n_title,
                            "text": n_text,
                            "x": nx,
                            "y": ny,
                            "at_sec": n_at,
                            "duration_sec": n_dur,
                        }
                    )
                    beat_nids.append(nid)
                    add_sfx(n_at + 0.06, "pen_scratch", gain=0.68, duration=0.38)
                    if j > 0:
                        e_at = round(min(be - 0.6, n_at + 0.12), 3)
                        edges.append(
                            {
                                "from": beat_nids[0],
                                "to": nid,
                                "beat_id": b["id"],
                                "at_sec": e_at,
                                "duration_sec": 1.1,
                                "label": "",
                            }
                        )
                        add_sfx(e_at, "marker_stroke", gain=0.64, duration=0.30)

                spreads.append(
                    {
                        "beat_id": b["id"],
                        "beat_index": idx + 1,
                        "total_beats": len(beats),
                        "start_sec": bs,
                        "end_sec": be,
                        "section": b["section"],
                        "thesis": _word_truncate(clauses[0], 92),
                        "highlight_text": _word_truncate(clauses[-1], 84),
                        "highlight_start_sec": round(bs + b_len * 0.22, 3),
                        "highlight_end_sec": round(bs + b_len * 0.80, 3),
                    }
                )

        clean_book_title = re.split(r"\s+[—–]\s+Trích đoạn", title)[0].strip()
        cues = {
            "title": {"text": _word_truncate(clean_book_title, 54), "at_sec": 0.0, "duration_sec": dur},
            "nodes": nodes,
            "edges": edges,
            "spreads": spreads,
        }

    events.sort(key=lambda e: float(e["t"]))
    fixture = {
        "template": canonical_tpl,
        "title": title,
        "channel": resolved_channel,
        "voice": resolved_voice,
        "duration_sec": dur,
        "sample": True,
        "beats": beats,
        "word_timestamps": words,
        "cues": cues,
    }
    sfx = {
        "template": canonical_tpl,
        "duration_sec": dur,
        "events": events,
    }
    return fixture, sfx


def clamp_num(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def stage_lemo_demo(
    template: str,
    fixture: dict[str, Any],
    demo_dir: Path,
    *,
    templates_dir: Path = TEMPLATES_DIR,
    assets_dir: Path | None = None,
    show_captions: bool = False,
) -> Path:
    """Stage `<demo_dir>/index.html` + `fixture.json` compatible with Lemo-Opuscar `video.mjs`."""
    if template not in TEMPLATE_META:
        raise ValueError(f"Unknown template {template!r}")
    demo_dir.mkdir(parents=True, exist_ok=True)
    html_src = (templates_dir / TEMPLATE_META[template]["html"]).read_text(encoding="utf-8")

    # Ensure Builder's PR #38 templates (telestrator.html / sketchnote.html) also satisfy Lemo-Opuscar's
    # window.READY / window.DUR contract and suppress built-in caption bar when CĐ4 burns .ass subtitles.
    adapter_snippet = (
        f"\n<script>\n"
        f"/* Lemo-Opuscar M-13 stage adapter */\n"
        f"(function(){{\n"
        f"  window.DUR = {float(fixture['duration_sec']):.3f};\n"
        f"  var _ hideCap = {'true' if not show_captions else 'false'};\n"
        .replace("_ hideCap", "_hideCap")
        + "  if (_hideCap && typeof window.drawCaption === 'function') {\n"
        "    window.drawCaption = function(){};\n"
        "  }\n"
        "  var _origRender = window.render;\n"
        "  if (typeof _origRender === 'function') {\n"
        "    window.render = function(t){\n"
        "      if (_hideCap && typeof window.drawCaption === 'function') { window.drawCaption = function(){}; }\n"
        "      var r = _origRender(t);\n"
        "      if (window.__renderReady) { window.READY = true; }\n"
        "      return r;\n"
        "    };\n"
        "  }\n"
        "  if (window.__renderReady) { window.READY = true; }\n"
        "})();\n"
        "</script>\n"
    )
    patched_html = html_src.replace("</body>", adapter_snippet + "</body>")
    index_path = demo_dir / "index.html"
    index_path.write_text(patched_html, encoding="utf-8")

    fx_path = demo_dir / "fixture.json"
    fx_path.write_text(json.dumps(fixture, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    if assets_dir and assets_dir.is_dir():
        for item in assets_dir.iterdir():
            if item.is_file():
                dst = demo_dir / item.name
                if not dst.exists():
                    shutil.copy2(item, dst)
    return index_path


def render_lemo_video_bed(
    demo_dir: Path,
    out_video_mp4: Path,
    *,
    fps: int = 30,
    workers: int = 3,
    size: str = "1920x1080",
    show_captions: bool = False,
    lemo_root: Path = DEFAULT_LEMO_ROOT,
) -> dict[str, Any]:
    """Render deterministic frame-by-frame MP4 using Lemo-Opuscar `core/render/video.mjs`."""
    video_mjs = lemo_root / "core" / "render" / "video.mjs"
    if not video_mjs.is_file():
        raise FileNotFoundError(f"Lemo-Opuscar video.mjs missing at {video_mjs}")
    out_video_mp4.parent.mkdir(parents=True, exist_ok=True)
    query = f"fixture=fixture.json&captions={'1' if show_captions else '0'}"
    env = os.environ.copy()
    if Path(DEFAULT_BROWSERS_PATH).is_dir():
        env["PLAYWRIGHT_BROWSERS_PATH"] = DEFAULT_BROWSERS_PATH

    cmd = [
        "node",
        str(video_mjs),
        str(demo_dir.resolve()),
        "--fps",
        str(fps),
        "--workers",
        str(workers),
        "--size",
        size,
        "--q",
        query,
        "--out",
        str(out_video_mp4.resolve()),
    ]
    res = subprocess.run(cmd, cwd=str(lemo_root), env=env, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Lemo-Opuscar video.mjs failed (exit {res.returncode}):\n"
            f"STDOUT: {res.stdout[-600:]}\nSTDERR: {res.stderr[-800:]}"
        )
    return {
        "video_mp4": str(out_video_mp4),
        "bytes": out_video_mp4.stat().st_size,
        "fps": fps,
        "workers": workers,
    }


def mix_narration_with_sfx(
    narration_wav: Path,
    sfx_events: list[dict[str, Any]],
    duration_sec: float,
    out_mix_wav: Path,
    *,
    sfx_gain_db: float = -16.0,
) -> dict[str, Any]:
    """Render procedural Foley timeline WAV (MIT) and mix gently under narration WAV."""
    out_mix_wav.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        foley_wav = Path(td) / "foley_48k.wav"
        sfx_rep = render_sfx_timeline_wav(
            events=sfx_events,
            total_duration_sec=duration_sec,
            out_wav=foley_wav,
        )
        af = (
            f"[0:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad=whole_dur={duration_sec:.3f}[vo];"
            f"[1:a]volume={sfx_gain_db:.1f}dB[fx];"
            f"[vo][fx]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(narration_wav),
                "-i",
                str(foley_wav),
                "-filter_complex",
                af,
                "-map",
                "[aout]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                "-t",
                f"{duration_sec:.3f}",
                str(out_mix_wav),
            ],
            check=True,
        )
    return {
        "mix_wav": str(out_mix_wav),
        "sfx_events_rendered": sfx_rep["events_rendered"],
        "sfx_gain_db": sfx_gain_db,
        "bytes": out_mix_wav.stat().st_size,
    }


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Compile & render 0-token M-13 window.render(t) episode")
    ap.add_argument("--template", required=True, choices=sorted(TEMPLATE_META))
    ap.add_argument("--script", type=Path, help="Path to CĐ0 script.json (optional if --fixture given)")
    ap.add_argument("--fixture", type=Path, help="Pre-built fixture JSON")
    ap.add_argument("--sfx", type=Path, help="Pre-built SFX JSON")
    ap.add_argument("--stt-json", type=Path, help="Optional PhoWhisper phowhisper_stt.json")
    ap.add_argument("--tts-report", type=Path, help="Optional CĐ2 tts_report.json")
    ap.add_argument("--sidecar", type=Path, help="Optional aligned evidence/formation sidecar JSON")
    ap.add_argument("--assets-dir", type=Path, help="Optional CĐ1 images directory")
    ap.add_argument("--narration-wav", type=Path, help="Real CĐ2 M-11 voice WAV")
    ap.add_argument("--ass", type=Path, help="Optional CĐ3 .ass subtitle file to burn & verify")
    ap.add_argument("--out-mp4", type=Path, required=True, help="Output MP4 path")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--mode", default=None, help="Optional visual sub-mode")
    args = ap.parse_args(argv)

    if args.fixture:
        fixture = json.loads(args.fixture.read_text(encoding="utf-8"))
        sfx = (
            json.loads(args.sfx.read_text(encoding="utf-8"))
            if args.sfx and args.sfx.is_file()
            else {"template": args.template, "duration_sec": fixture["duration_sec"], "events": []}
        )
    else:
        if not args.script:
            raise SystemExit("Either --script or --fixture is required")
        script = json.loads(args.script.read_text(encoding="utf-8"))
        stt_words = None
        if args.stt_json and args.stt_json.is_file():
            stt_data = json.loads(args.stt_json.read_text(encoding="utf-8"))
            stt_words = stt_data.get("words") if isinstance(stt_data, dict) else stt_data
        tts_rep = json.loads(args.tts_report.read_text(encoding="utf-8")) if args.tts_report and args.tts_report.is_file() else None
        sidecar = json.loads(args.sidecar.read_text(encoding="utf-8")) if args.sidecar and args.sidecar.is_file() else None
        wav_dur = ml_render.probe_media_duration(args.narration_wav) if args.narration_wav and args.narration_wav.is_file() else None
        fixture, sfx = compile_script_to_render_t(
            script,
            args.template,
            stt_words=stt_words,
            tts_report=tts_rep,
            duration_sec=wav_dur,
            sidecar=sidecar,
            mode=args.mode,
        )

    dur = float(fixture["duration_sec"])
    burn_ass = bool(args.ass and args.ass.is_file())
    out_dir = args.out_mp4.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="m13_lemo_") as td:
        tdir = Path(td)
        demo_dir = tdir / "demo"
        stage_lemo_demo(
            args.template,
            fixture,
            demo_dir,
            assets_dir=args.assets_dir,
            show_captions=not burn_ass,
        )
        raw_bed = tdir / "raw_bed.mp4"
        render_lemo_video_bed(
            demo_dir,
            raw_bed,
            fps=args.fps,
            workers=args.workers,
            show_captions=not burn_ass,
        )
        # Add subtle Lemo temporal grain (c0s=2) so H.264 blocks stay smooth & 0 exact-dup frames
        grained_bed = tdir / "grained_bed.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(raw_bed),
                "-vf",
                "noise=c0s=2:allf=t,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "medium",
                "-crf",
                "17",
                str(grained_bed),
            ],
            check=True,
        )
        if args.narration_wav and args.narration_wav.is_file():
            mix_wav = tdir / "narration_plus_foley.wav"
            mix_narration_with_sfx(args.narration_wav, sfx["events"], dur, mix_wav)
            norm_m4a = tdir / "audio_norm.m4a"
            ml_render.pre_normalize_audio(audio_in=mix_wav, out_audio=norm_m4a)
            ml_render.render_b2_episode(
                video_in=grained_bed,
                audio_in=norm_m4a,
                out_mp4=args.out_mp4,
                ass_path=args.ass if burn_ass else None,
                vertical=False,
                audio_pre_normalized=True,
            )
        else:
            foley_wav = tdir / "foley_only.wav"
            render_sfx_timeline_wav(sfx["events"], dur, foley_wav)
            subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-v",
                    "error",
                    "-i",
                    str(grained_bed),
                    "-i",
                    str(foley_wav),
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    "-shortest",
                    str(args.out_mp4),
                ],
                check=True,
            )

    print(json.dumps({"ok": True, "out_mp4": str(args.out_mp4), "sha256": sha256_file(args.out_mp4)}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
