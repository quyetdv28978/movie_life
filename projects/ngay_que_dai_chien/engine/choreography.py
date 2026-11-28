"""Shot choreography: storyboard JSON -> per-frame director state.

Pure Python (no cairo). For any global time ``t`` (seconds) this module
answers: which shot, where each fighter is, which pose, camera zoom/pan/shake,
and which effects are live (hit-stop, flash, fissure growth, pillar collapse,
shockwave, title card). Hit-stop is implemented by freezing the *choreography
clock*: during a hit-stop window the returned state stops advancing.

World coordinates are 1920x1080. Ground line y ~= 900. Pillars: left x~250,
right x~1670. Centre stage x~960.
"""

from __future__ import annotations

import json
import math
import os
import random

from . import rig

FPS_DEFAULT = 30
DURATION_DEFAULT = 75.0

# ---------------------------------------------------------------------------
# Per-shot choreography.
# Each character track: list of (time_in_shot, pose, x, y_offset, rotation_deg).
#   x: hip x in world coords. y_offset: negative = airborne (px up).
#   rotation_deg: whole-body rotation around the hip (backflip/spin).
# Events: list of (time_in_shot, kind, params).
#   kind "impact": params (hit_stop_frames,) — freezes choreo clock.
#   kind "fissure": params () — ground crack starts growing here.
#   kind "pillar_crack": params () — cracks appear on the right pillar.
#   kind "pillar_collapse": params () — upper shaft starts falling.
#   kind "shockwave": params () — expanding ring + full flash.
# ---------------------------------------------------------------------------

TRACKS = {
    "S01": {
        "yellow": [
            (0.0, "STAND", 620.0, 0.0, 0.0),
            (6.0, "STAND", 620.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "STAND", 1300.0, 0.0, 0.0),
            (6.0, "STAND", 1300.0, 0.0, 0.0),
        ],
        "events": [],
    },
    "S02": {
        "yellow": [
            (0.0, "GUARD", 620.0, 0.0, 0.0),
            (2.0, "CROUCH", 640.0, 0.0, 0.0),
            (4.0, "DASH", 760.0, 0.0, 0.0),
            (8.0, "DASH", 900.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "GUARD", 1300.0, 0.0, 0.0),
            (2.0, "CROUCH", 1280.0, 0.0, 0.0),
            (4.0, "DASH", 1160.0, 0.0, 0.0),
            (8.0, "DASH", 1020.0, 0.0, 0.0),
        ],
        "events": [],
    },
    "S03": {
        "yellow": [
            (0.0, "PUNCH_JAB", 900.0, 0.0, 0.0),
            (1.5, "GUARD", 920.0, 0.0, 0.0),
            (3.0, "PUNCH_CROSS", 940.0, 0.0, 0.0),
            (4.5, "GUARD", 930.0, 0.0, 0.0),
            (6.0, "BACKFLIP", 920.0, -40.0, -120.0),
            (7.0, "BACKFLIP", 880.0, -110.0, -300.0),
            (8.0, "CROUCH", 840.0, 0.0, -360.0),
            (10.0, "GUARD", 860.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "GUARD", 1020.0, 0.0, 0.0),
            (1.5, "HIT_RECOIL", 1040.0, 0.0, 0.0),
            (3.0, "PUNCH_JAB", 1010.0, 0.0, 0.0),
            (4.5, "HIT_RECOIL", 1030.0, 0.0, 0.0),
            (6.0, "PUNCH_OVERHEAD", 1000.0, 0.0, 0.0),
            (8.0, "PUNCH_OVERHEAD", 990.0, 0.0, 0.0),
            (8.5, "CROUCH", 990.0, 0.0, 0.0),
            (10.0, "GUARD", 1000.0, 0.0, 0.0),
        ],
        "events": [
            (3.0, "impact", (2,)),
            (8.0, "impact", (4,)),
            (8.0, "fissure", ()),
        ],
    },
    "S04": {
        "yellow": [
            (0.0, "SPRINGBOARD", 860.0, 0.0, 0.0),
            (2.0, "DASH", 950.0, -60.0, 0.0),
            (4.0, "KICK_ROUNDHOUSE", 1060.0, -90.0, 180.0),
            (6.0, "KICK_ROUNDHOUSE", 1120.0, -40.0, 360.0),
            (7.0, "GUARD", 1150.0, 0.0, 0.0),
            (11.0, "GUARD", 1180.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "GUARD", 1000.0, 0.0, 0.0),
            (2.0, "GUARD", 1010.0, 0.0, 0.0),
            (4.0, "HIT_RECOIL", 1080.0, -30.0, 0.0),
            (6.0, "LAUNCHED", 1260.0, -50.0, 25.0),
            (8.0, "LAUNCHED", 1520.0, -10.0, 55.0),
            (9.0, "FALLEN", 1600.0, 0.0, 80.0),
            (11.0, "FALLEN", 1600.0, 0.0, 80.0),
        ],
        "events": [
            (6.0, "impact", (5,)),
            (8.5, "impact", (3,)),
            (8.5, "pillar_crack", ()),
        ],
    },
    "S05": {
        "yellow": [
            (0.0, "GUARD", 1180.0, 0.0, 0.0),
            (4.0, "CROUCH", 1150.0, 0.0, 0.0),
            (8.0, "GUARD", 1120.0, 0.0, 0.0),
            (12.0, "GUARD", 1100.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "FALLEN", 1600.0, 0.0, 80.0),
            (4.0, "FALLEN", 1600.0, 0.0, 80.0),
            (8.0, "CROUCH", 1560.0, 0.0, 0.0),
            (12.0, "GUARD", 1500.0, 0.0, 0.0),
        ],
        "events": [
            (3.0, "impact", (3,)),
            (3.0, "pillar_collapse", ()),
        ],
    },
    "S06": {
        "yellow": [
            (0.0, "GUARD", 1100.0, 0.0, 0.0),
            (2.0, "DASH", 1180.0, -50.0, 0.0),
            (5.0, "MID_AIR_CLASH", 1300.0, -140.0, 0.0),
            (7.0, "MID_AIR_CLASH", 1340.0, -160.0, 0.0),
            (9.0, "PUNCH_CROSS", 1280.0, -20.0, 0.0),
            (12.0, "KICK_ROUNDHOUSE", 1360.0, -60.0, 90.0),
            (15.0, "GUARD", 1300.0, 0.0, 0.0),
            (17.0, "GUARD", 1280.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "CROUCH", 1500.0, 0.0, 0.0),
            (2.0, "DASH", 1420.0, -70.0, 0.0),
            (5.0, "MID_AIR_CLASH", 1340.0, -150.0, 0.0),
            (7.0, "MID_AIR_CLASH", 1300.0, -170.0, 0.0),
            (9.0, "HIT_RECOIL", 1360.0, -30.0, 0.0),
            (12.0, "PUNCH_JAB", 1300.0, -40.0, 0.0),
            (15.0, "GUARD", 1340.0, 0.0, 0.0),
            (17.0, "GUARD", 1360.0, 0.0, 0.0),
        ],
        "events": [
            (7.0, "impact", (4,)),
            (12.0, "impact", (2,)),
        ],
    },
    "S07": {
        "yellow": [
            (0.0, "PUNCH_CROSS", 1280.0, 0.0, 0.0),
            (1.0, "PUNCH_CROSS", 1300.0, 0.0, 0.0),
            (2.5, "SLIDE_BACK", 1180.0, 0.0, 0.0),
            (5.0, "EXHAUSTED_GUARD", 1120.0, 0.0, 0.0),
            (11.0, "EXHAUSTED_GUARD", 1120.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "PUNCH_CROSS", 1360.0, 0.0, 0.0),
            (1.0, "PUNCH_CROSS", 1340.0, 0.0, 0.0),
            (2.5, "SLIDE_BACK", 1460.0, 0.0, 0.0),
            (5.0, "EXHAUSTED_GUARD", 1520.0, 0.0, 0.0),
            (11.0, "EXHAUSTED_GUARD", 1520.0, 0.0, 0.0),
        ],
        "events": [
            (1.0, "impact", (6,)),
            (1.0, "shockwave", ()),
        ],
    },
}

# Global times (seconds) of structural events, derived from the tracks.
FISSURE_START = 14.0 + 8.0        # S03 slam
PILLAR_CRACK_START = 24.0 + 8.5   # S04 red hits the pillar
PILLAR_COLLAPSE_START = 35.0 + 3.0  # S05 shaft shears off
PILLAR_COLLAPSE_END = PILLAR_COLLAPSE_START + 5.0
SHOCKWAVE_START = 64.0 + 1.0
TITLE_START = 64.0 + 8.5
FADE_START = 64.0 + 8.0

GROUND_Y = 900.0
PILLAR_RIGHT_X = 1670.0
PILLAR_LEFT_X = 250.0


class FrameState:
    """Everything the scene renderer needs for one frame."""

    def __init__(self, t, shot, y_pose, y_x, y_y, y_rot, r_pose, r_x, r_y,
                 r_rot, zoom, pan_x, pan_y, shake, flash, smear, dust,
                 fissure, pillar, shockwave, title, fade, ghosts):
        self.t = t
        self.shot = shot
        self.yellow_pose = y_pose
        self.yellow_x = y_x
        self.yellow_y = y_y
        self.yellow_rot = y_rot
        self.red_pose = r_pose
        self.red_x = r_x
        self.red_y = r_y
        self.red_rot = r_rot
        self.zoom = zoom
        self.pan_x = pan_x
        self.pan_y = pan_y
        self.shake = shake
        self.flash = flash
        self.smear = smear
        self.dust = dust            # 0 light, 1 medium, 2 heavy, 3 extreme
        self.fissure = fissure      # 0..1 growth
        self.pillar = pillar        # 0 intact, 1 cracked, 2 collapsing (0..1), 3 collapsed
        self.shockwave = shockwave  # None or 0..1 progress
        self.title = title          # 0..1 title-card alpha
        self.fade = fade            # 0..1 fade-to-black
        self.ghosts = ghosts        # [(pose, x, y, rot, alpha, color, accent)]


def load_storyboard(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def validate_storyboard(sb):
    """Check the storyboard is complete and contiguous. Returns error list."""
    errors = []
    shots = sb.get("shots", [])
    if len(shots) != 7:
        errors.append(f"expected 7 shots, got {len(shots)}")
    expect_start = 0.0
    for shot in shots:
        if abs(shot["start_sec"] - expect_start) > 1e-6:
            errors.append(
                f"shot {shot['id']} starts at {shot['start_sec']}, "
                f"expected {expect_start} (gap/overlap)")
        expect_start = shot["end_sec"]
        if shot["id"] not in TRACKS:
            errors.append(f"shot {shot['id']} has no choreography track")
        fx = shot.get("effects", {})
        for key in ("hit_stop_frames", "smear", "impact_flash", "dust_level"):
            if key not in fx:
                errors.append(f"shot {shot['id']} missing effects.{key}")
    if abs(expect_start - sb.get("target_duration_sec", 0.0)) > 1e-6:
        errors.append(
            f"shots end at {expect_start}, target duration is "
            f"{sb.get('target_duration_sec')}")
    return errors


def _all_impacts(sb, fps):
    """Global (time, hit_stop_seconds) list, sorted."""
    impacts = []
    for shot in sb["shots"]:
        for (u, kind, params) in TRACKS[shot["id"]]["events"]:
            if kind == "impact":
                impacts.append((shot["start_sec"] + u, params[0] / fps))
    return sorted(impacts)


def choreo_time(t, impacts):
    """Map real time -> frozen choreography time (hit-stop).

    During a hit-stop window [t_i, t_i + d] the choreography clock stays at
    t_i; afterwards it resumes shifted by d (the frozen frames are dropped
    from the choreography, not stretched).
    """
    shift = 0.0
    for (t_i, d) in impacts:
        if t < t_i:
            break
        if t <= t_i + d:
            # Freeze at the choreography time of this impact (earlier
            # hit-stops already shifted the clock).
            return t_i - shift
        shift += d
    return t - shift


def _char_track(track, u):
    """Evaluate one character track at local time u.

    Returns (pose, x, y, rot). Pose keyframes interpolate; x/y/rot lerp.
    """
    pose_keys = [(t, p) for (t, p, _x, _y, _r) in track]
    pose, _ = rig.pose_track(pose_keys, u)
    x = rig.scalar_track([(t, v) for (t, _p, v, _y, _r) in track], u)
    y = rig.scalar_track([(t, v) for (t, _p, _x, v, _r) in track], u)
    rot = rig.scalar_track([(t, v) for (t, _p, _x, _y, v) in track], u)
    return pose, x, y, rot


def _dust_level(name):
    return {"light": 0, "medium": 1, "heavy": 2, "extreme": 3}.get(name, 0)


def frame_state(sb, t, fps=FPS_DEFAULT):
    """Director state for global time t (seconds)."""
    shots = sb["shots"]
    shot = shots[-1]
    for s in shots:
        if s["start_sec"] <= t < s["end_sec"]:
            shot = s
            break
    u_real = t - shot["start_sec"]
    impacts = _all_impacts(sb, fps)
    t_choreo = choreo_time(t, impacts)
    # Local choreography time inside this shot (frozen during hit-stop).
    u = t_choreo - shot["start_sec"]
    u = max(0.0, min(u, shot["end_sec"] - shot["start_sec"]))

    track = TRACKS[shot["id"]]
    y_pose, y_x, y_y, y_rot = _char_track(track["yellow"], u)
    r_pose, r_x, r_y, r_rot = _char_track(track["red"], u)

    cam = shot["camera"]
    shake = cam.get("shake", 0.0)

    # Impact flash: bright for ~0.2s after each impact (real time, not frozen).
    flash = 0.0
    if shot["effects"].get("impact_flash"):
        for (u_ev, kind, _params) in track["events"]:
            if kind == "impact":
                dt = u_real - u_ev
                if 0.0 <= dt <= 0.25:
                    flash = max(flash, 1.0 - dt / 0.25)
    # S07 cross-counter: full-frame flash.
    if shot["id"] == "S07":
        dt = u_real - 1.0
        if 0.0 <= dt <= 0.4:
            flash = max(flash, 1.0 - dt / 0.4)

    # Smear ghosts: previous choreography poses at -1/-2 frames.
    ghosts = []
    if shot["effects"].get("smear"):
        chars = sb["characters"]
        for lag, alpha in ((1, 0.16), (2, 0.07)):
            u_g = u - lag / fps
            if u_g >= 0.0:
                g_pose, g_x, g_y, g_rot = _char_track(track["yellow"], u_g)
                ghosts.append((g_pose, g_x, GROUND_Y + g_y, g_rot, alpha,
                               chars["yellow"]["color_hex"],
                               chars["yellow"]["accent_hex"]))
                g_pose, g_x, g_y, g_rot = _char_track(track["red"], u_g)
                ghosts.append((g_pose, g_x, GROUND_Y + g_y, g_rot, alpha,
                               chars["red"]["color_hex"],
                               chars["red"]["accent_hex"]))

    # Ground fissure grows over 1.5s after the S03 slam.
    fissure = 0.0
    if t >= FISSURE_START:
        fissure = min(1.0, (t - FISSURE_START) / 1.5)

    # Right pillar: intact -> cracked -> collapsing -> collapsed.
    if t < PILLAR_CRACK_START:
        pillar = 0
    elif t < PILLAR_COLLAPSE_START:
        pillar = 1
    elif t < PILLAR_COLLAPSE_END:
        progress = (t - PILLAR_COLLAPSE_START) / (
            PILLAR_COLLAPSE_END - PILLAR_COLLAPSE_START)
        pillar = 2.0 + progress  # 2.x = collapsing, x = progress 0..1
    else:
        pillar = 3

    shockwave = None
    if SHOCKWAVE_START <= t <= SHOCKWAVE_START + 0.9:
        shockwave = (t - SHOCKWAVE_START) / 0.9

    fade = 0.0
    if t >= FADE_START:
        fade = min(1.0, (t - FADE_START) / 2.0)
    title = 0.0
    if t >= TITLE_START:
        title = min(1.0, (t - TITLE_START) / 1.0)

    return FrameState(
        t=t, shot=shot["id"],
        y_pose=y_pose, y_x=y_x, y_y=GROUND_Y + y_y, y_rot=y_rot,
        r_pose=r_pose, r_x=r_x, r_y=GROUND_Y + r_y, r_rot=r_rot,
        zoom=cam.get("zoom", 1.0), pan_x=cam.get("pan", [0, 0])[0],
        pan_y=cam.get("pan", [0, 0])[1], shake=shake,
        flash=flash, smear=bool(shot["effects"].get("smear")),
        dust=_dust_level(shot["effects"].get("dust_level", "light")),
        fissure=fissure, pillar=pillar, shockwave=shockwave,
        title=title, fade=fade, ghosts=ghosts,
    )


def shot_at(sb, t):
    for s in sb["shots"]:
        if s["start_sec"] <= t < s["end_sec"]:
            return s["id"]
    return sb["shots"][-1]["id"]
