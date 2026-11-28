"""Audio for the pilot: real-track mixing (gate) + synthesized smoke audio.

Real tracks: ``audio_plan.json`` lists slots (bgm + sfx) with license info.
The final pilot render REQUIRES every active track to have a verified file in
``--audio-dir`` (Research/AGY lock URLs + licenses in parallel; status is
``PENDING_TRACK_LOCK`` until then). If a slot file is missing the render
fails loudly with the missing list — never silently render a muted pilot.

Smoke test only: ``--synth-audio`` builds a light synthetic mix (taiko-style
drum hits, wind, whooshes, booms) from numpy so the pipeline can be verified
end-to-end without licensed tracks. It is NOT a substitute for the real mix.

Mixing is done by ffmpeg: the mixed wav (or the real-track mix) is passed
through ``loudnorm=I=-14:TP=-1.5:LRA=11`` on mux (same target as the Parasite
pipeline, render.py commit dfb143a).
"""

from __future__ import annotations

import json
import math
import os
import wave

import numpy as np

SR = 48000
LOUDNORM_FILTER = "loudnorm=I=-14:TP=-1.5:LRA=11"


def load_audio_plan(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_audio_plan(plan):
    """Return a list of problems (empty = plan structurally OK)."""
    errors = []
    if "tracks" not in plan or "sfx" not in plan:
        errors.append("audio_plan.json must have 'tracks' and 'sfx'")
        return errors
    for slot in plan["tracks"] + plan["sfx"]:
        if "slot" not in slot:
            errors.append(f"audio slot missing 'slot': {slot}")
        if slot.get("role") == "bgm" and "gain_db" not in slot:
            errors.append(f"bgm slot {slot.get('slot')} missing gain_db")
    return errors


def missing_real_tracks(plan, audio_dir):
    """Slots whose audio file is not present in audio_dir.

    Expected layout: <audio_dir>/<slot>.wav (or .mp3/.ogg/.flac).
    Returns list of slot names with no file.
    """
    exts = (".wav", ".mp3", ".ogg", ".flac")
    missing = []
    for slot in plan["tracks"] + plan["sfx"]:
        name = slot["slot"]
        found = any(os.path.exists(os.path.join(audio_dir, name + ext))
                    for ext in exts)
        if not found:
            missing.append(name)
    return missing


def find_audio_file(audio_dir, slot):
    for ext in (".wav", ".mp3", ".ogg", ".flac"):
        p = os.path.join(audio_dir, slot + ext)
        if os.path.exists(p):
            return p
    return None


# ---------------------------------------------------------------------------
# Synthesis (smoke test only)
# ---------------------------------------------------------------------------

def _sine(sr, freq, dur, attack=0.005, decay=None):
    n = int(sr * dur)
    t = np.arange(n) / sr
    env = np.exp(-t * (decay if decay is not None else 6.0 / max(dur, 0.01)))
    env[: max(1, int(sr * attack))] = np.linspace(
        0, 1, max(1, int(sr * attack)))
    return np.sin(2 * np.pi * freq * t) * env


def taiko_hit(sr=SR, freq=70.0, dur=0.45, gain=0.9):
    """Low drum thump: pitch-dropping sine + a touch of noise snap."""
    n = int(sr * dur)
    t = np.arange(n) / sr
    sweep = freq * np.exp(-t * 6.0) + 38.0
    phase = 2 * np.pi * np.cumsum(sweep) / sr
    body = np.sin(phase) * np.exp(-t * 5.0)
    rng = np.random.default_rng(1)
    snap = rng.standard_normal(n) * np.exp(-t * 60.0) * 0.25
    return (body + snap) * gain


def wind_noise(sr=SR, dur=1.0, gain=0.12, seed=3):
    """Loopable desert wind: brown-ish noise from smoothed white noise."""
    rng = np.random.default_rng(seed)
    n = int(sr * dur)
    white = rng.standard_normal(n)
    kernel = np.ones(64) / 64.0
    brown = np.convolve(white, kernel, mode="same")
    brown /= max(1e-9, np.abs(brown).max())
    # Slow swell so the wind breathes.
    swell = 0.7 + 0.3 * np.sin(2 * np.pi * np.arange(n) / sr / 3.7)
    return brown * swell * gain


def whoosh(sr=SR, dur=0.35, gain=0.5, seed=5):
    rng = np.random.default_rng(seed)
    n = int(sr * dur)
    white = rng.standard_normal(n)
    t = np.arange(n) / sr
    env = np.sin(np.pi * t / dur) ** 2
    # Crude band sweep: difference of the signal approximates a high-pass
    # that rises with the envelope.
    hp = np.diff(white, prepend=white[0])
    return (white * 0.4 + hp * 0.6) * env * gain


def boom(sr=SR, dur=1.2, gain=1.0):
    body = taiko_hit(sr, freq=48.0, dur=dur, gain=gain)
    w = whoosh(sr, dur=min(dur, 0.5), gain=0.35)
    out = body.copy()
    out[:len(w)] += w
    return out


def write_wav(path, stereo_float, sr=SR):
    """Write float32 stereo (-1..1) as 16-bit PCM wav."""
    clipped = np.clip(stereo_float, -1.0, 1.0)
    pcm = (clipped * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return path


def build_synth_mix(storyboard, duration_sec, start_sec=0.0, sr=SR):
    """Build the synthetic smoke-test mix, aligned to storyboard cues.

    Returns a (samples, 2) float32 array covering [start_sec,
    start_sec + duration_sec). BGM: taiko pattern whose tempo follows the
    shot (intro slow -> buildup roll -> climax). SFX: wind under S01/S02,
    slam/boom at the storyboard impact times, whooshes on dashes.
    """
    n_total = int(sr * duration_sec)
    mix = np.zeros((n_total, 2), dtype=np.float64)

    def add(mono, start_sec, gain=1.0, pan=0.0):
        start = int(start_sec * sr)
        if start < 0:
            # Clip the head of the sample when it starts before the mix.
            mono = mono[-start:]
            start = 0
        end = min(n_total, start + len(mono))
        if end <= start:
            return
        seg = mono[: end - start] * gain
        mix[start:end, 0] += seg * (1.0 - max(0.0, pan))
        mix[start:end, 1] += seg * (1.0 - max(0.0, -pan))

    # Wind bed across the whole pilot (quiet).
    add(wind_noise(sr, duration_sec, gain=0.10), 0.0)

    # Taiko pattern per shot (times relative to the mix start).
    for shot in storyboard["shots"]:
        s, e = shot["start_sec"] - start_sec, shot["end_sec"] - start_sec
        cue = shot.get("audio_cue", "")
        if shot["id"] in ("S01",):
            # Slow low drums every 2s.
            t = s + 0.5
            while t < e:
                add(taiko_hit(sr, 62.0, 0.5, 0.8), t)
                t += 2.0
        elif shot["id"] == "S02":
            # Accelerating roll: 0.5s -> 0.22s spacing.
            t = s
            gap = 0.5
            while t < e:
                add(taiko_hit(sr, 72.0, 0.3, 0.7), t)
                t += gap
                gap = max(0.22, gap * 0.92)
        elif shot["id"] in ("S03", "S04"):
            t = s + 0.3
            while t < e:
                add(taiko_hit(sr, 78.0, 0.4, 0.85), t)
                add(taiko_hit(sr, 55.0, 0.5, 0.6), t + 0.18)
                t += 0.9
        elif shot["id"] in ("S05", "S06", "S07"):
            t = s + 0.2
            while t < e:
                add(taiko_hit(sr, 85.0, 0.35, 0.9), t)
                add(taiko_hit(sr, 58.0, 0.45, 0.7), t + 0.25)
                t += 0.6

    # SFX at impact times.
    impacts = [
        (22.0, "slam"), (30.0, "kick"), (32.5, "pillar"),
        (38.0, "collapse"), (54.0, "clash"), (65.0, "shockwave"),
    ]
    for (t0, _kind) in impacts:
        t0 -= start_sec
        if "slam" in _kind or "kick" in _kind:
            add(boom(sr, 0.9, 0.95), t0)
        elif "collapse" in _kind:
            add(boom(sr, 1.6, 1.0), t0)
            add(wind_noise(sr, 2.0, gain=0.25, seed=9), t0)
        else:
            add(boom(sr, 1.2, 1.0), t0)
    # Whooshes on dashes / fast moves.
    for t0 in (8.0, 12.0, 16.0, 20.0, 26.0, 33.0, 49.0, 52.0, 58.0, 66.0):
        add(whoosh(sr, 0.35, 0.4), t0 - start_sec)

    # Gentle limiter: keep peaks under -1 dBFS before loudnorm.
    peak = np.abs(mix).max()
    if peak > 0.89:
        mix *= 0.89 / peak
    return mix.astype(np.float32)


def real_mix_inputs(plan, audio_dir, storyboard):
    """Build the ffmpeg inputs + filter for the real licensed mix.

    Returns (input_files, filter_complex, n_inputs). Raises FileNotFoundError
    listing missing slots (the gate) instead of rendering a muted pilot.

    Layout: BGM slots are trimmed to their shot range (first shot start ->
    last shot end) and delayed to that start; SFX slots are one-shots placed
    at their first shot's start. Every input gets its plan gain, then all are
    mixed with amix and normalized with loudnorm (-14 LUFS / -1.5 dBTP).
    """
    missing = missing_real_tracks(plan, audio_dir)
    if missing:
        raise FileNotFoundError(
            "audio gate: missing licensed tracks in "
            f"{audio_dir}: {', '.join(missing)}. "
            "Lock URLs + licenses in audio_plan.json first (Research/AGY).")
    by_id = {s["id"]: s for s in storyboard["shots"]}

    def shot_range(slot):
        starts = [by_id[sid]["start_sec"] for sid in slot["shots"]]
        ends = [by_id[sid]["end_sec"] for sid in slot["shots"]]
        return min(starts), max(ends)

    files = []
    chains = []
    idx = 0
    for slot in plan["tracks"]:
        start, end = shot_range(slot)
        files.append(find_audio_file(audio_dir, slot["slot"]))
        gain = slot.get("gain_db", 0.0)
        inp = idx + 1  # input 0 is the ffmpeg rawvideo pipe
        chains.append(
            f"[{inp}:a]atrim=0:{end - start:.3f},"
            f"volume={gain:.1f}dB,"
            f"adelay={int(start * 1000)}:all=1[a{idx}]")
        idx += 1
    for slot in plan["sfx"]:
        start, _end = shot_range(slot)
        files.append(find_audio_file(audio_dir, slot["slot"]))
        inp = idx + 1
        chains.append(
            f"[{inp}:a]adelay={int(start * 1000)}:all=1[a{idx}]")
        idx += 1
    labels = "".join(f"[a{i}]" for i in range(idx))
    amix = (f"{labels}amix=inputs={idx}:normalize=0,"
            f"loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
    return files, ";".join(chains + [amix]), idx
