"""Procedural zero-copyright Foley & sound effects generator (48 kHz PCM16, pure stdlib).

Adapted from lemomo-ai/lemo-opuscar `core/audio/sfx.py` under the MIT License
(Copyright (c) 2026 SecondFirst Pty Ltd, trading as LemoLab — Rule 4 `core/` MIT),
implemented in 100% Python standard library (`array`, `math`, `random`, `wave`) so it
runs in every container/venv without `numpy`/`scipy`, and extended with documentary &
whiteboard Foley (`pen_scratch`, `marker_stroke`, `dossier_stamp`).
"""

from __future__ import annotations

import math
import random
import sys
import wave
from array import array
from pathlib import Path
from typing import Any

SR = 48000
_TWO_PI = 2.0 * math.pi
_rng = random.Random(7)


def _lp(x: array, cutoff_hz: float) -> array:
    rc = 1.0 / (_TWO_PI * max(1.0, cutoff_hz))
    dt = 1.0 / SR
    alpha = dt / (rc + dt)
    out = array("d", [0.0]) * len(x)
    prev = 0.0
    for i, val in enumerate(x):
        prev = prev + alpha * (val - prev)
        out[i] = prev
    return out


def _hp(x: array, cutoff_hz: float) -> array:
    low = _lp(x, cutoff_hz)
    return array("d", (val - lv for val, lv in zip(x, low)))


def bp(x: array, lo: float, hi: float) -> array:
    lo_c = max(15.0, min(lo, SR * 0.45))
    hi_c = max(lo_c + 20.0, min(hi, SR * 0.48))
    return _lp(_hp(x, lo_c), hi_c)


def noise(d: float) -> array:
    n = max(1, int(round(d * SR)))
    gauss = _rng.gauss
    return array("d", (gauss(0.0, 1.0) for _ in range(n)))


def norm(x: array, peak_target: float = 1.0) -> array:
    if not x:
        return array("d")
    m = max(abs(v) for v in x)
    if m <= 1e-12:
        return array("d", x)
    scale = peak_target / m
    return array("d", (v * scale for v in x))


def _scale(x: array, gain: float) -> array:
    return array("d", (v * gain for v in x))


def click(pitch: float = 1.0, v: float = 1.0) -> array:
    d = 0.06
    n = int(round(d * SR))
    tr = _hp(noise(d), 2500.0)
    ph1, ph2, ph3 = _rng.random() * 6.0, _rng.random() * 6.0, _rng.random() * 6.0
    out = array("d", [0.0]) * n
    sin = math.sin
    exp = math.exp
    for i in range(n):
        t = i / SR
        res = (
            0.6 * sin(_TWO_PI * 2900.0 * pitch * t + ph1) * exp(-t / 0.012)
            + 0.4 * sin(_TWO_PI * 4600.0 * pitch * t + ph2) * exp(-t / 0.008)
            + 0.35 * sin(_TWO_PI * 1500.0 * pitch * t + ph3) * exp(-t / 0.018)
        )
        body = 0.5 * sin(_TWO_PI * 190.0 * pitch * t) * exp(-t / 0.01)
        out[i] = tr[i] * exp(-t / 0.0015) * 0.8 + res + body
    return norm(out, v)


def clack(pitch: float = 1.0, v: float = 1.0) -> array:
    d = 0.09
    n = int(round(d * SR))
    p = pitch * (0.85 + _rng.random() * 0.3)
    tr = _hp(noise(d), 1200.0)
    out = array("d", [0.0]) * n
    sin = math.sin
    exp = math.exp
    for i in range(n):
        t = i / SR
        tones = (
            0.6 * sin(_TWO_PI * 1200.0 * p * t) * exp(-t / 0.02)
            + 0.5 * sin(_TWO_PI * 2300.0 * p * t) * exp(-t / 0.012)
            + 0.5 * sin(_TWO_PI * 380.0 * p * t) * exp(-t / 0.03)
        )
        out[i] = tr[i] * exp(-t / 0.004) + tones
    return norm(out, v)


def whoosh(d: float = 0.35, v: float = 1.0) -> array:
    raw = noise(d)
    n = len(raw)
    out = array("d", [0.0]) * n
    for i in range(0, n, 960):
        hi = min(n, i + 960)
        f = 600.0 + 2600.0 * math.sin(math.pi * i / max(1, n))
        ctx_lo = max(0, i - 1200)
        seg = bp(raw[ctx_lo:hi], f * 0.7, f * 1.3)
        tail = seg[len(seg) - (hi - i) :]
        for k, val in enumerate(tail):
            t = (i + k) / SR
            env = math.sin(math.pi * min(1.0, t / max(1e-4, d))) ** 2
            out[i + k] = val * env
    return norm(out, v)


def thump(v: float = 1.0, f: float = 70.0) -> array:
    d = 0.35
    n = int(round(d * SR))
    low_n = _lp(noise(d), 300.0)
    out = array("d", [0.0]) * n
    sin = math.sin
    exp = math.exp
    for i in range(n):
        t = i / SR
        out[i] = sin(_TWO_PI * f * t * (1.0 - 0.3 * t)) * exp(-t / 0.07) + low_n[i] * exp(-t / 0.02) * 0.5
    return norm(out, v)


def ding(v: float = 1.0) -> array:
    d = 0.9
    n = int(round(d * SR))
    out = array("d", [0.0]) * n
    sin = math.sin
    exp = math.exp
    for i in range(n):
        t = i / SR
        out[i] = (
            1.0 * sin(_TWO_PI * 1318.0 * t) * exp(-t / 0.45)
            + 0.5 * sin(_TWO_PI * 2637.0 * t) * exp(-t / 0.26)
            + 0.3 * sin(_TWO_PI * 3951.0 * t) * exp(-t / 0.16)
        )
    return norm(out, v)


def pop(v: float = 1.0) -> array:
    d = 0.16
    n = int(round(d * SR))
    out = array("d", [0.0]) * n
    phase = 0.0
    for i in range(n):
        t = i / SR
        freq = 500.0 + 1400.0 * (t / d)
        phase += _TWO_PI * freq / SR
        out[i] = math.sin(phase) * math.exp(-t / 0.045)
    return norm(out, v)


def heartbeat(v: float = 1.0) -> array:
    first = thump(1.0, 55.0)
    second = thump(0.7, 50.0)
    offset = int(0.22 * SR)
    total = max(len(first), offset + len(second))
    out = array("d", [0.0]) * total
    for i, val in enumerate(first):
        out[i] += val
    for i, val in enumerate(second):
        out[offset + i] += val
    return norm(out, v)


def pen_scratch(d: float = 0.28, v: float = 0.7) -> array:
    """Felt-tip / fountain pen sketching on paper (for Sketchnote & Whiteboard)."""
    grain = bp(noise(d), 1400.0, 5800.0)
    n = len(grain)
    out = array("d", [0.0]) * n
    for i, g in enumerate(grain):
        t = i / SR
        cadence = 0.45 + 0.55 * abs(math.sin(_TWO_PI * 7.5 * t))
        fade = math.sin(math.pi * min(1.0, t / max(1e-4, d))) ** 0.6
        out[i] = g * cadence * fade
    return norm(out, v)


def marker_stroke(d: float = 0.22, v: float = 0.75) -> array:
    """Highlighter / telestrator marker swipe across dossier or football pitch board."""
    grain = bp(noise(d), 900.0, 3600.0)
    n = len(grain)
    out = array("d", [0.0]) * n
    for i, g in enumerate(grain):
        t = i / SR
        swipe = g * (math.sin(math.pi * min(1.0, t / max(1e-4, d))) ** 0.8)
        squeak = math.sin(_TWO_PI * (1650.0 + 220.0 * math.sin(_TWO_PI * 5.0 * t)) * t) * math.exp(-t / 0.05) * 0.12
        out[i] = swipe + squeak
    return norm(out, v)


def dossier_stamp(v: float = 0.9) -> array:
    """Heavy rubber stamp / case-file impact for True Crime & History dossiers."""
    impact = thump(1.0, 62.0)
    snap = clack(1.15, 0.65)
    out = array("d", (val * 0.85 for val in impact))
    for i in range(min(len(out), len(snap))):
        out[i] += snap[i] * 0.55
    return norm(out, v)


PRESET_BUILDERS: dict[str, Any] = {
    "click": lambda **kw: click(v=float(kw.get("gain", 1.0))),
    "clack": lambda **kw: clack(v=float(kw.get("gain", 1.0))),
    "whoosh": lambda **kw: whoosh(d=float(kw.get("duration", 0.35)), v=float(kw.get("gain", 1.0))),
    "thump": lambda **kw: thump(v=float(kw.get("gain", 1.0))),
    "ding": lambda **kw: ding(v=float(kw.get("gain", 1.0))),
    "pop": lambda **kw: pop(v=float(kw.get("gain", 1.0))),
    "heartbeat": lambda **kw: heartbeat(v=float(kw.get("gain", 1.0))),
    "pen_scratch": lambda **kw: pen_scratch(d=float(kw.get("duration", 0.28)), v=float(kw.get("gain", 0.7))),
    "marker_stroke": lambda **kw: marker_stroke(d=float(kw.get("duration", 0.22)), v=float(kw.get("gain", 0.75))),
    "dossier_stamp": lambda **kw: dossier_stamp(v=float(kw.get("gain", 0.9))),
}


def add_to_stereo_buffer(buf: array, n_frames: int, x: array, at_sec: float, gain: float = 1.0, pan: float = 0.0) -> None:
    s = int(round(at_sec * SR))
    if s >= n_frames or s + len(x) <= 0:
        return
    src_off = 0
    if s < 0:
        src_off = -s
        s = 0
    e = min(n_frames, s + (len(x) - src_off))
    pan_clamped = max(-1.0, min(1.0, pan))
    left = math.cos((pan_clamped + 1.0) * math.pi / 4.0) * 1.41421356 * gain
    right = math.sin((pan_clamped + 1.0) * math.pi / 4.0) * 1.41421356 * gain
    for idx in range(e - s):
        sample = x[src_off + idx]
        base = (s + idx) * 2
        buf[base] += sample * left
        buf[base + 1] += sample * right


def render_sfx_timeline_wav(
    events: list[dict[str, Any]],
    total_duration_sec: float,
    out_wav: Path,
    master_ceiling: float = 0.85,
) -> dict[str, Any]:
    """Render `{t, type, gain?, duration?, pan?}` Foley events to 48kHz stereo PCM16 WAV."""
    if total_duration_sec <= 0:
        raise ValueError("total_duration_sec must be > 0")
    n_frames = int(round(total_duration_sec * SR))
    buf = array("d", [0.0]) * (n_frames * 2)
    applied = 0
    for ev in events:
        kind = str(ev.get("type") or "").strip()
        if kind not in PRESET_BUILDERS:
            raise ValueError(f"Unknown procedural SFX preset {kind!r}. Available: {sorted(PRESET_BUILDERS)}")
        at_sec = float(ev.get("t", 0.0))
        gain = float(ev.get("gain", 1.0))
        pan = float(ev.get("pan", 0.0))
        dur = float(ev.get("duration", 0.3))
        clip = _scale(PRESET_BUILDERS[kind](gain=1.0, duration=dur), 1.0)
        add_to_stereo_buffer(buf, n_frames, clip, at_sec=at_sec, gain=gain, pan=pan)
        applied += 1

    peak = max((abs(v) for v in buf), default=0.0)
    scale = (master_ceiling / peak) if (peak > master_ceiling and peak > 0) else 1.0
    pcm = array(
        "h",
        (max(-32768, min(32767, int(round(v * scale * 32767.0)))) for v in buf),
    )
    if sys.byteorder != "little":
        pcm.byteswap()

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    return {
        "out_wav": str(out_wav),
        "sample_rate": SR,
        "duration_sec": round(n_frames / SR, 3),
        "events_rendered": applied,
        "bytes": out_wav.stat().st_size,
    }
