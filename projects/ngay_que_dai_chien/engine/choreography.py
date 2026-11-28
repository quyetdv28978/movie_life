"""Shot choreography: storyboard JSON -> per-frame director state (v2).

Pure Python (no cairo). For any global time ``t`` (seconds) this module
answers: which shot, where each fighter is, which pose & facing direction,
camera zoom/pan/shake, active impact bursts, crescent smear arcs, and
environmental state (fissure, pillar collapse, shockwave, title card).

World coordinates are 1920x1080. Ground line y ~= 900. Pillars: left x~250,
right x~1670. Centre stage x~960.
"""

from __future__ import annotations

import json
import math

from . import rig

FPS_DEFAULT = 30
DURATION_DEFAULT = 75.0

# ---------------------------------------------------------------------------
# Per-shot choreography.
# Each character track: list of (time_in_shot, pose, x, y_offset, rotation_deg).
#   x: hip x in world coords. y_offset: negative = airborne (px up).
#   rotation_deg: whole-body rotation around the hip (backflip/launched).
# Events: list of (time_in_shot, kind, params).
#   kind "impact": params (hit_stop_frames,) — freezes choreo clock.
#   kind "burst":  params (x, y, intensity, color_hex, bw_flash) — visual burst.
#   kind "smear_arc": params (x, y, rx, ry, a0, a1, color_hex, duration)
#   kind "fissure": params () — ground crack starts growing here.
#   kind "pillar_crack": params () — cracks appear on the right pillar.
#   kind "pillar_collapse": params () — upper shaft starts falling.
#   kind "shockwave": params () — expanding ring + full flash.
# ---------------------------------------------------------------------------

TRACKS = {
    "S01": {
        "yellow": [
            (0.0, "STAND", 580.0, 0.0, 0.0),
            (3.0, "STAND", 580.0, 2.0, 0.0),
            (6.0, "STAND", 580.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "STAND", 1340.0, 0.0, 0.0),
            (3.0, "STAND", 1340.0, 2.0, 0.0),
            (6.0, "STAND", 1340.0, 0.0, 0.0),
        ],
        "events": [],
    },
    "S02": {
        "yellow": [
            (0.0, "STAND", 580.0, 0.0, 0.0),
            (1.2, "GUARD", 590.0, 0.0, 0.0),
            (3.2, "GUARD", 595.0, 0.0, 0.0),
            (4.2, "CROUCH", 605.0, 0.0, 0.0),
            (5.4, "CROUCH", 605.0, 0.0, 0.0),
            (6.0, "DASH", 710.0, -10.0, 0.0),
            (7.5, "DASH", 840.0, -4.0, 0.0),
            (8.0, "WINDUP_PUNCH", 860.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "STAND", 1340.0, 0.0, 0.0),
            (1.5, "GUARD", 1330.0, 0.0, 0.0),
            (3.2, "GUARD", 1325.0, 0.0, 0.0),
            (4.3, "CROUCH", 1315.0, 0.0, 0.0),
            (5.4, "CROUCH", 1315.0, 0.0, 0.0),
            (6.0, "DASH", 1210.0, -10.0, 0.0),
            (7.5, "DASH", 1080.0, -4.0, 0.0),
            (8.0, "GUARD", 1060.0, 0.0, 0.0),
        ],
        "events": [
            (5.9, "smear_arc", (680.0, 840.0, 120.0, 55.0, -0.5, 0.7, "#F5C542", 0.35)),
            (5.9, "smear_arc", (1240.0, 840.0, 120.0, 55.0, 2.4, 3.6, "#E63946", 0.35)),
        ],
    },
    "S03": {
        # Rapid close-quarters exchange, Yellow backflips clear, Red slams floor.
        "yellow": [
            (0.0, "WINDUP_PUNCH", 860.0, 0.0, 0.0),
            (0.35, "PUNCH_JAB", 880.0, 0.0, 0.0),
            (0.75, "GUARD", 865.0, 0.0, 0.0),
            (1.15, "BLOCK_HEAVY", 845.0, 0.0, 0.0),
            (1.55, "CROUCH", 855.0, 0.0, 0.0),
            (1.90, "UPPERCUT", 885.0, -18.0, 0.0),
            (2.40, "GUARD", 870.0, 0.0, 0.0),
            (2.75, "WINDUP_PUNCH", 860.0, 0.0, 0.0),
            (3.00, "PUNCH_CROSS", 895.0, 0.0, 0.0),
            (3.45, "GUARD", 880.0, 0.0, 0.0),
            (4.10, "BLOCK_HEAVY", 850.0, 0.0, 0.0),
            (4.55, "KICK_ROUNDHOUSE", 875.0, -10.0, 0.0),
            (5.10, "GUARD", 865.0, 0.0, 0.0),
            (5.60, "CROUCH", 850.0, 0.0, 0.0),
            # Clean acrobatic backflip away from Red's overhead slam.
            (6.05, "BACKFLIP", 780.0, -120.0, -110.0),
            (6.55, "BACKFLIP", 690.0, -195.0, -240.0),
            (7.10, "BACKFLIP", 620.0, -90.0, -340.0),
            (7.45, "CROUCH", 590.0, 0.0, -360.0),
            (8.00, "CROUCH", 585.0, 0.0, -360.0),
            (8.70, "GUARD", 610.0, 0.0, -360.0),
            (10.0, "SPRINGBOARD", 660.0, 0.0, -360.0),
        ],
        "red": [
            (0.0, "GUARD", 1060.0, 0.0, 0.0),
            (0.35, "BLOCK_HEAVY", 1075.0, 0.0, 0.0),
            (0.80, "WINDUP_PUNCH", 1070.0, 0.0, 0.0),
            (1.15, "PUNCH_CROSS", 1045.0, 0.0, 0.0),
            (1.60, "GUARD", 1055.0, 0.0, 0.0),
            (1.90, "HIT_RECOIL", 1095.0, -10.0, 0.0),
            (2.50, "GUARD", 1080.0, 0.0, 0.0),
            (3.00, "HIT_RECOIL", 1125.0, -16.0, 0.0),
            (3.60, "SLIDE_BACK", 1140.0, 0.0, 0.0),
            (4.10, "PUNCH_JAB", 1065.0, 0.0, 0.0),
            (4.55, "BLOCK_HEAVY", 1085.0, 0.0, 0.0),
            (5.20, "CROUCH", 1060.0, 0.0, 0.0),
            # Heavy overhead slam leaping slightly and smashing desert floor!
            (6.10, "PUNCH_OVERHEAD", 1020.0, -75.0, 0.0),
            (7.35, "PUNCH_OVERHEAD", 1005.0, -110.0, 0.0),
            (7.80, "PUNCH_OVERHEAD", 995.0, -35.0, 0.0),
            (8.00, "SLAM_IMPACT", 990.0, 0.0, 0.0),
            (8.85, "SLAM_IMPACT", 990.0, 0.0, 0.0),
            (9.45, "CROUCH", 1005.0, 0.0, 0.0),
            (10.0, "GUARD", 1020.0, 0.0, 0.0),
        ],
        "events": [
            (0.35, "burst", (970.0, 770.0, 0.65, "#FFF3B0", False)),
            (0.30, "smear_arc", (930.0, 770.0, 140.0, 75.0, -0.9, 0.6, "#F5C542", 0.22)),
            (1.15, "burst", (950.0, 780.0, 0.70, "#FF9F1C", False)),
            (1.10, "smear_arc", (990.0, 780.0, 145.0, 75.0, 2.5, 4.0, "#E63946", 0.22)),
            (1.90, "burst", (995.0, 725.0, 0.80, "#FFF3B0", False)),
            (1.85, "smear_arc", (955.0, 755.0, 130.0, 120.0, -1.6, 0.1, "#F5C542", 0.24)),
            (3.00, "impact", (2,)),
            (3.00, "burst", (1015.0, 775.0, 1.0, "#FFF3B0", True)),
            (2.92, "smear_arc", (960.0, 775.0, 170.0, 85.0, -1.0, 0.7, "#F5C542", 0.26)),
            (4.55, "burst", (985.0, 795.0, 0.75, "#FFF3B0", False)),
            (4.48, "smear_arc", (940.0, 800.0, 165.0, 95.0, -1.1, 0.5, "#F5C542", 0.24)),
            (7.88, "smear_arc", (955.0, 810.0, 165.0, 190.0, -1.8, 0.5, "#E63946", 0.28)),
            (8.00, "impact", (4,)),
            (8.00, "burst", (920.0, 935.0, 1.25, "#FF9F1C", True)),
            (8.00, "fissure", ()),
        ],
    },
    "S04": {
        # Yellow launches off fissure edge with blazing flying roundhouse kick,
        # blasting Red across the desert into the right stone pillar!
        "yellow": [
            (0.0, "SPRINGBOARD", 660.0, 0.0, 0.0),
            (0.9, "CROUCH", 690.0, 0.0, 0.0),
            (1.6, "DASH", 790.0, -18.0, 0.0),
            (2.8, "SPRINGBOARD", 880.0, -10.0, 0.0),
            (3.9, "DASH", 960.0, -95.0, 0.0),
            (5.4, "FLYING_KICK", 1040.0, -110.0, 0.0),
            (6.0, "KICK_ROUNDHOUSE", 1075.0, -70.0, 0.0),
            (6.8, "KICK_ROUNDHOUSE", 1090.0, -45.0, 0.0),
            (7.6, "CROUCH", 1110.0, 0.0, 0.0),
            (8.5, "GUARD", 1130.0, 0.0, 0.0),
            (11.0, "GUARD", 1140.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "GUARD", 1020.0, 0.0, 0.0),
            (1.8, "GUARD", 1060.0, 0.0, 0.0),
            (3.6, "WINDUP_PUNCH", 1140.0, 0.0, 0.0),
            (5.2, "BLOCK_HEAVY", 1220.0, 0.0, 0.0),
            (6.0, "HIT_RECOIL", 1255.0, -35.0, 10.0),
            (6.9, "LAUNCHED", 1410.0, -85.0, 26.0),
            (7.9, "LAUNCHED", 1560.0, -55.0, 42.0),
            (8.5, "LAUNCHED", 1595.0, -35.0, 58.0),
            (9.4, "FALLEN", 1565.0, 0.0, 0.0),
            (11.0, "FALLEN", 1565.0, 0.0, 0.0),
        ],
        "events": [
            (5.85, "smear_arc", (1120.0, 770.0, 200.0, 120.0, -1.2, 0.85, "#F5C542", 0.35)),
            (6.0, "impact", (5,)),
            (6.0, "burst", (1215.0, 765.0, 1.30, "#FFF3B0", True)),
            (8.5, "impact", (3,)),
            (8.5, "burst", (1645.0, 780.0, 1.35, "#FF9F1C", True)),
            (8.5, "pillar_crack", ()),
        ],
    },
    "S05": {
        # Cracks spiderweb -> upper shaft shears off and collapses -> dust cloud
        # -> Red rises from rubble with glowing crimson eyes!
        "yellow": [
            (0.0, "GUARD", 1140.0, 0.0, 0.0),
            (2.8, "CROUCH", 1100.0, 0.0, 0.0),
            (4.2, "SLIDE_BACK", 1040.0, 0.0, 0.0),
            (7.5, "GUARD", 1030.0, 0.0, 0.0),
            (12.0, "GUARD", 1050.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "FALLEN", 1565.0, 0.0, 0.0),
            (5.5, "FALLEN", 1555.0, 0.0, 0.0),
            (8.2, "CROUCH", 1520.0, 0.0, 0.0),
            (10.4, "GUARD", 1480.0, 0.0, 0.0),
            (12.0, "CROUCH", 1470.0, 0.0, 0.0),
        ],
        "events": [
            (3.0, "impact", (3,)),
            (3.0, "burst", (1670.0, 540.0, 1.15, "#FF9F1C", True)),
            (3.0, "pillar_collapse", ()),
            (7.6, "burst", (1620.0, 880.0, 1.0, "#E07A3C", False)),
        ],
    },
    "S06": {
        # High-speed climax: Red explodes out of dust, mid-air clash above
        # rubble, rapid-fire smeared combo exchange!
        "yellow": [
            (0.0, "GUARD", 1050.0, 0.0, 0.0),
            (1.2, "SPRINGBOARD", 1070.0, 0.0, 0.0),
            (2.6, "DASH", 1150.0, -90.0, 0.0),
            (4.4, "FLYING_KICK", 1210.0, -170.0, 0.0),
            (5.8, "MID_AIR_CLASH", 1225.0, -195.0, 0.0),
            (7.0, "MID_AIR_CLASH", 1235.0, -205.0, 0.0),
            (7.9, "BACKFLIP", 1140.0, -140.0, -180.0),
            (8.6, "CROUCH", 1120.0, 0.0, -360.0),
            (9.2, "PUNCH_CROSS", 1170.0, -12.0, -360.0),
            (9.9, "BLOCK_HEAVY", 1155.0, 0.0, -360.0),
            (10.6, "UPPERCUT", 1185.0, -30.0, -360.0),
            (11.4, "DASH", 1205.0, -70.0, -360.0),
            (12.0, "KICK_ROUNDHOUSE", 1220.0, -85.0, -360.0),
            (12.8, "SLIDE_BACK", 1140.0, 0.0, -360.0),
            (14.0, "CROUCH", 1130.0, 0.0, -360.0),
            (15.4, "GUARD", 1150.0, 0.0, -360.0),
            (17.0, "WINDUP_PUNCH", 1160.0, 0.0, -360.0),
        ],
        "red": [
            (0.0, "CROUCH", 1470.0, 0.0, 0.0),
            (1.1, "SPRINGBOARD", 1465.0, -25.0, 0.0),
            (2.6, "DASH", 1405.0, -120.0, 0.0),
            (4.4, "DASH", 1370.0, -180.0, 0.0),
            (5.8, "MID_AIR_CLASH", 1385.0, -195.0, 0.0),
            (7.0, "MID_AIR_CLASH", 1395.0, -205.0, 0.0),
            (8.2, "CROUCH", 1430.0, 0.0, 0.0),
            (9.2, "HIT_RECOIL", 1445.0, -15.0, 0.0),
            (9.9, "PUNCH_CROSS", 1395.0, 0.0, 0.0),
            (10.6, "HIT_RECOIL", 1430.0, -35.0, 0.0),
            (11.4, "DASH", 1405.0, -60.0, 0.0),
            (12.0, "PUNCH_CROSS", 1400.0, -75.0, 0.0),
            (12.8, "SLIDE_BACK", 1470.0, 0.0, 0.0),
            (14.0, "CROUCH", 1485.0, 0.0, 0.0),
            (15.4, "GUARD", 1475.0, 0.0, 0.0),
            (17.0, "WINDUP_PUNCH", 1480.0, 0.0, 0.0),
        ],
        "events": [
            (6.85, "smear_arc", (1270.0, 665.0, 165.0, 105.0, -1.1, 0.8, "#F5C542", 0.30)),
            (6.85, "smear_arc", (1360.0, 665.0, 165.0, 105.0, 2.3, 4.2, "#E63946", 0.30)),
            (7.0, "impact", (4,)),
            (7.0, "burst", (1315.0, 655.0, 1.30, "#FFF3B0", True)),
            (9.15, "smear_arc", (1240.0, 770.0, 160.0, 80.0, -0.9, 0.7, "#F5C542", 0.25)),
            (9.2, "burst", (1310.0, 770.0, 0.85, "#FFF3B0", False)),
            (9.85, "smear_arc", (1320.0, 770.0, 160.0, 80.0, 2.4, 4.0, "#E63946", 0.25)),
            (9.9, "burst", (1260.0, 770.0, 0.85, "#FF9F1C", False)),
            (10.55, "smear_arc", (1265.0, 740.0, 130.0, 130.0, -1.6, 0.1, "#F5C542", 0.25)),
            (10.6, "burst", (1305.0, 710.0, 0.90, "#FFF3B0", False)),
            (11.90, "smear_arc", (1275.0, 720.0, 180.0, 110.0, -1.2, 0.7, "#F5C542", 0.28)),
            (11.90, "smear_arc", (1355.0, 720.0, 180.0, 110.0, 2.4, 4.3, "#E63946", 0.28)),
            (12.0, "impact", (2,)),
            (12.0, "burst", (1315.0, 715.0, 1.15, "#FF9F1C", True)),
        ],
    },
    "S07": {
        # Simultaneous cross-counter clash -> 6-frame sakuga impact overlay ->
        # slide back onto opposite rubble -> exhausted guard -> TO BE CONTINUED
        "yellow": [
            (0.0, "WINDUP_PUNCH", 1160.0, 0.0, 0.0),
            (0.55, "DASH", 1190.0, -6.0, 0.0),
            (1.0, "PUNCH_CROSS", 1215.0, 0.0, 0.0),
            (1.3, "PUNCH_CROSS", 1215.0, 0.0, 0.0),
            (2.5, "SLIDE_BACK", 1040.0, 0.0, 0.0),
            (4.8, "EXHAUSTED_GUARD", 990.0, 0.0, 0.0),
            (11.0, "EXHAUSTED_GUARD", 990.0, 0.0, 0.0),
        ],
        "red": [
            (0.0, "WINDUP_PUNCH", 1480.0, 0.0, 0.0),
            (0.55, "DASH", 1450.0, -6.0, 0.0),
            (1.0, "PUNCH_CROSS", 1425.0, 0.0, 0.0),
            (1.3, "PUNCH_CROSS", 1425.0, 0.0, 0.0),
            (2.5, "SLIDE_BACK", 1600.0, 0.0, 0.0),
            (4.8, "EXHAUSTED_GUARD", 1640.0, 0.0, 0.0),
            (11.0, "EXHAUSTED_GUARD", 1640.0, 0.0, 0.0),
        ],
        "events": [
            (0.88, "smear_arc", (1260.0, 780.0, 180.0, 100.0, -1.1, 0.8, "#F5C542", 0.25)),
            (0.88, "smear_arc", (1380.0, 780.0, 180.0, 100.0, 2.3, 4.2, "#E63946", 0.25)),
            (1.0, "impact", (6,)),
            (1.0, "burst", (1320.0, 780.0, 1.5, "#FFF3B0", True)),
            (1.0, "shockwave", ()),
        ],
    },
}

# Global times (seconds) of structural events, derived from the tracks.
FISSURE_START = 14.0 + 8.0          # S03 slam
PILLAR_CRACK_START = 24.0 + 8.5     # S04 red hits the pillar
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
                 fissure, pillar, shockwave, title, fade, ghosts,
                 y_facing=1, r_facing=-1, bursts=None, smear_arcs=None,
                 bw_invert=False):
        self.t = t
        self.shot = shot
        self.yellow_pose = y_pose
        self.yellow_x = y_x
        self.yellow_y = y_y
        self.yellow_rot = y_rot
        self.yellow_facing = y_facing
        self.red_pose = r_pose
        self.red_x = r_x
        self.red_y = r_y
        self.red_rot = r_rot
        self.red_facing = r_facing
        self.zoom = zoom
        self.pan_x = pan_x
        self.pan_y = pan_y
        self.shake = shake
        self.flash = flash
        self.smear = smear
        self.dust = dust            # 0 light, 1 medium, 2 heavy, 3 extreme
        self.fissure = fissure      # 0..1 growth
        self.pillar = pillar        # 0 intact, 1 cracked, 2.x collapsing, 3 collapsed
        self.shockwave = shockwave  # None or 0..1 progress
        self.title = title          # 0..1 title-card alpha
        self.fade = fade            # 0..1 fade-to-black
        self.ghosts = ghosts        # [(pose, x, y, rot, alpha, color, accent)]
        self.bursts = bursts or []  # [(x, y, progress, intensity, color_hex)]
        self.smear_arcs = smear_arcs or []  # [(x, y, rx, ry, a0, a1, color_hex, progress)]
        self.bw_invert = bw_invert  # brief 1-2 frame high-contrast impact inversion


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
    """Map real time -> frozen choreography time (hit-stop)."""
    shift = 0.0
    for (t_i, d) in impacts:
        if t < t_i:
            break
        if t <= t_i + d:
            return t_i - shift
        shift += d
    return t - shift


def _char_track(track, u):
    """Evaluate one character track at local time u."""
    pose_keys = [(t, p) for (t, p, _x, _y, _r) in track]
    pose, _ = rig.pose_track(pose_keys, u, snappy=True)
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
    shot_dur = max(0.01, shot["end_sec"] - shot["start_sec"])
    impacts = _all_impacts(sb, fps)
    t_choreo = choreo_time(t, impacts)
    u = max(0.0, min(t_choreo - shot["start_sec"], shot_dur))

    track = TRACKS[shot["id"]]
    y_pose, y_x, y_y, y_rot = _char_track(track["yellow"], u)
    r_pose, r_x, r_y, r_rot = _char_track(track["red"], u)

    # Subtle breathing motion during standoffs & exhausted guard.
    if shot["id"] in ("S01", "S07") and (shot["id"] == "S01" or u_real > 4.5):
        breath = math.sin(t * 3.8) * 3.5
        y_pose = {k: (vx, vy + (breath if k in ("head", "neck", "shoulder", "elbow_l", "elbow_r", "hand_l", "hand_r") else 0.0))
                  for k, (vx, vy) in y_pose.items()}
        r_pose = {k: (vx, vy + (-breath if k in ("head", "neck", "shoulder", "elbow_l", "elbow_r", "hand_l", "hand_r") else 0.0))
                  for k, (vx, vy) in r_pose.items()}

    # Facing: Yellow always faces Red, Red always faces Yellow!
    y_facing = 1 if r_x >= y_x else -1
    r_facing = -1 if r_x >= y_x else 1

    cam = shot["camera"]
    base_zoom = cam.get("zoom", 1.0)
    # Slow dramatic push-in during S01 standoff (kept within [1.0, 1.3]).
    if shot["id"] == "S01":
        zoom = min(1.3, base_zoom + 0.07 * (u_real / shot_dur))
    else:
        zoom = max(1.0, min(1.3, base_zoom))

    pan_x, pan_y = cam.get("pan", [0, 0])
    # Dynamic decaying camera shake triggered by impacts & bursts, plus subtle
    # rumble during pillar collapse.
    base_shake = cam.get("shake", 0.0)
    shake = 0.0
    if shot["id"] == "S05" and 3.0 <= u_real <= 8.5:
        shake = max(shake, base_shake * 0.65)
    elif shot["id"] == "S02" and u_real >= 5.5:
        shake = max(shake, 0.18)

    flash = 0.0
    bw_invert = False
    bursts = []
    smear_arcs = []

    for (u_ev, kind, params) in track["events"]:
        dt = u_real - u_ev
        if kind == "impact":
            if 0.0 <= dt <= 0.35:
                decay = 1.0 - dt / 0.35
                shake = max(shake, max(0.55, base_shake) * (decay ** 1.2) * 1.4)
            if shot["effects"].get("impact_flash") and 0.0 <= dt <= 0.18:
                flash = max(flash, (1.0 - dt / 0.18) * 0.65)
        elif kind == "burst":
            bx, by, intensity, color_hex, use_bw = params
            if 0.0 <= dt <= 0.30:
                prog = dt / 0.30
                bursts.append((bx, by, prog, intensity, color_hex))
                shake = max(shake, intensity * 0.7 * (1.0 - prog))
            if use_bw and shot["id"] != "S07" and 0.0 <= dt <= (2.0 / fps):
                bw_invert = True
        elif kind == "smear_arc":
            sx, sy, rx, ry, a0, a1, color_hex, dur = params
            if 0.0 <= dt <= dur:
                smear_arcs.append((sx, sy, rx, ry, a0, a1, color_hex, dt / dur))

    # S07 cross-counter flash (replaced by hand-drawn overlay during hit-stop).
    if shot["id"] == "S07":
        dt = u_real - 1.0
        if 0.0 <= dt <= 0.35:
            flash = max(flash, 1.0 - dt / 0.35)

    # Smear ghosts: richer afterimage trails (-1, -2, -3 frames) when moving fast.
    ghosts = []
    if shot["effects"].get("smear"):
        chars = sb["characters"]
        for lag, alpha in ((1, 0.34), (2, 0.18), (3, 0.08)):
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

    # Ground fissure grows over 1.2s after the S03 slam.
    fissure = 0.0
    if t >= FISSURE_START:
        fissure = min(1.0, (t - FISSURE_START) / 1.2)

    # Right pillar: intact -> cracked -> collapsing -> collapsed.
    if t < PILLAR_CRACK_START:
        pillar = 0
    elif t < PILLAR_COLLAPSE_START:
        pillar = 1
    elif t < PILLAR_COLLAPSE_END:
        progress = (t - PILLAR_COLLAPSE_START) / (
            PILLAR_COLLAPSE_END - PILLAR_COLLAPSE_START)
        pillar = 2.0 + progress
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
        zoom=zoom, pan_x=pan_x, pan_y=pan_y, shake=shake,
        flash=flash, smear=bool(shot["effects"].get("smear")),
        dust=_dust_level(shot["effects"].get("dust_level", "light")),
        fissure=fissure, pillar=pillar, shockwave=shockwave,
        title=title, fade=fade, ghosts=ghosts,
        y_facing=y_facing, r_facing=r_facing,
        bursts=bursts, smear_arcs=smear_arcs, bw_invert=bw_invert,
    )


def shot_at(sb, t):
    for s in sb["shots"]:
        if s["start_sec"] <= t < s["end_sec"]:
            return s["id"]
    return sb["shots"][-1]["id"]
