"""Skeletal rig for stick-figure fighters (Ngay Que Dai Chien pilot).

A pose is a dict of joint -> (x, y) in local coordinates, origin at the hip,
y pointing DOWN (screen space), unit = pixels at 1080p. Body height ~340px.
Joints: head, neck, shoulder, elbow_l/r, hand_l/r, hip, knee_l/r, foot_l/r.

Poses are interpolated with smoothstep easing between keyframes. All math is
pure Python (no cairo dependency) so the rig is unit-testable on its own.
"""

from __future__ import annotations

import math

JOINTS = (
    "head", "neck", "shoulder",
    "elbow_l", "hand_l", "elbow_r", "hand_r",
    "hip", "knee_l", "foot_l", "knee_r", "foot_r",
)

# Segments drawn as thick rounded lines (joint pairs).
SEGMENTS = (
    ("neck", "head"),
    ("hip", "neck"),
    ("shoulder", "elbow_l"), ("elbow_l", "hand_l"),
    ("shoulder", "elbow_r"), ("elbow_r", "hand_r"),
    ("hip", "knee_l"), ("knee_l", "foot_l"),
    ("hip", "knee_r"), ("knee_r", "foot_r"),
)

# Base standing pose; every other pose is written as a full joint map so a
# missing joint is a loud bug, not a silent default.
_STAND = {
    "head": (0.0, -198.0), "neck": (0.0, -150.0), "shoulder": (0.0, -140.0),
    "elbow_l": (-72.0, -92.0), "hand_l": (-122.0, -42.0),
    "elbow_r": (72.0, -92.0), "hand_r": (122.0, -42.0),
    "hip": (0.0, 0.0),
    "knee_l": (-38.0, 92.0), "foot_l": (-62.0, 172.0),
    "knee_r": (38.0, 92.0), "foot_r": (62.0, 172.0),
}


def _pose(**overrides):
    p = dict(_STAND)
    p.update(overrides)
    return p


POSES = {
    "STAND": dict(_STAND),
    # Low guard: knees bent (hip drops), fists up near the face.
    "GUARD": _pose(
        neck=(0.0, -132.0), shoulder=(0.0, -124.0),
        elbow_l=(-58.0, -108.0), hand_l=(-34.0, -158.0),
        elbow_r=(58.0, -108.0), hand_r=(34.0, -158.0),
        hip=(0.0, 18.0),
        knee_l=(-52.0, 92.0), foot_l=(-78.0, 168.0),
        knee_r=(52.0, 92.0), foot_r=(78.0, 168.0),
    ),
    # Deep crouch, ready to spring.
    "CROUCH": _pose(
        head=(8.0, -150.0), neck=(6.0, -108.0), shoulder=(6.0, -100.0),
        elbow_l=(-52.0, -70.0), hand_l=(-96.0, -18.0),
        elbow_r=(56.0, -72.0), hand_r=(100.0, -20.0),
        hip=(0.0, 44.0),
        knee_l=(-66.0, 96.0), foot_l=(-92.0, 156.0),
        knee_r=(66.0, 96.0), foot_r=(92.0, 156.0),
    ),
    # Full-speed dash: body leaned forward, arms pumping back.
    "DASH": _pose(
        head=(34.0, -178.0), neck=(26.0, -138.0), shoulder=(24.0, -130.0),
        elbow_l=(-38.0, -96.0), hand_l=(-96.0, -150.0),
        elbow_r=(66.0, -88.0), hand_r=(118.0, -140.0),
        hip=(0.0, 6.0),
        knee_l=(-78.0, 70.0), foot_l=(-128.0, 132.0),
        knee_r=(72.0, 96.0), foot_r=(128.0, 150.0),
    ),
    # Straight jab: rear arm extended forward.
    "PUNCH_JAB": _pose(
        head=(10.0, -192.0), neck=(6.0, -146.0), shoulder=(6.0, -138.0),
        elbow_l=(-58.0, -96.0), hand_l=(-30.0, -150.0),
        elbow_r=(96.0, -128.0), hand_r=(196.0, -132.0),
        hip=(0.0, 4.0),
        knee_l=(-48.0, 92.0), foot_l=(-76.0, 170.0),
        knee_r=(48.0, 92.0), foot_r=(84.0, 168.0),
    ),
    # Heavy cross: torso twisted, rear fist driven through.
    "PUNCH_CROSS": _pose(
        head=(16.0, -190.0), neck=(10.0, -144.0), shoulder=(10.0, -136.0),
        elbow_l=(-66.0, -100.0), hand_l=(-44.0, -158.0),
        elbow_r=(88.0, -120.0), hand_r=(210.0, -118.0),
        hip=(0.0, 6.0),
        knee_l=(-56.0, 92.0), foot_l=(-88.0, 168.0),
        knee_r=(56.0, 92.0), foot_r=(96.0, 166.0),
    ),
    # Overhead slam: both fists raised high, about to come down.
    "PUNCH_OVERHEAD": _pose(
        head=(-6.0, -196.0), neck=(-2.0, -148.0), shoulder=(-2.0, -140.0),
        elbow_l=(-64.0, -196.0), hand_l=(-40.0, -252.0),
        elbow_r=(64.0, -196.0), hand_r=(40.0, -252.0),
        hip=(0.0, 10.0),
        knee_l=(-48.0, 92.0), foot_l=(-80.0, 168.0),
        knee_r=(48.0, 92.0), foot_r=(80.0, 168.0),
    ),
    # Spinning roundhouse: one leg extended high, body twisted.
    "KICK_ROUNDHOUSE": _pose(
        head=(-14.0, -186.0), neck=(-8.0, -142.0), shoulder=(-8.0, -134.0),
        elbow_l=(-84.0, -110.0), hand_l=(-140.0, -80.0),
        elbow_r=(52.0, -160.0), hand_r=(96.0, -196.0),
        hip=(0.0, 2.0),
        knee_l=(-30.0, 60.0), foot_l=(-58.0, 130.0),
        knee_r=(96.0, -40.0), foot_r=(208.0, -96.0),
    ),
    # Tucked mid-backflip (rotation applied separately by the director).
    "BACKFLIP": _pose(
        head=(-10.0, -160.0), neck=(-6.0, -122.0), shoulder=(-6.0, -114.0),
        elbow_l=(-70.0, -90.0), hand_l=(-110.0, -60.0),
        elbow_r=(70.0, -90.0), hand_r=(110.0, -60.0),
        hip=(0.0, 0.0),
        knee_l=(-40.0, 60.0), foot_l=(-30.0, 120.0),
        knee_r=(40.0, 60.0), foot_r=(30.0, 120.0),
    ),
    # Hit recoil: head snapped back, arms flailing up, knees buckling.
    "HIT_RECOIL": _pose(
        head=(-34.0, -200.0), neck=(-22.0, -150.0), shoulder=(-20.0, -142.0),
        elbow_l=(-96.0, -140.0), hand_l=(-150.0, -190.0),
        elbow_r=(88.0, -150.0), hand_r=(140.0, -200.0),
        hip=(0.0, 12.0),
        knee_l=(-30.0, 90.0), foot_l=(-52.0, 166.0),
        knee_r=(44.0, 94.0), foot_r=(74.0, 170.0),
    ),
    # Launched through the air, limbs loose.
    "LAUNCHED": _pose(
        head=(-26.0, -196.0), neck=(-16.0, -148.0), shoulder=(-14.0, -140.0),
        elbow_l=(-104.0, -120.0), hand_l=(-160.0, -90.0),
        elbow_r=(96.0, -130.0), hand_r=(150.0, -100.0),
        hip=(0.0, 0.0),
        knee_l=(-58.0, 70.0), foot_l=(-100.0, 110.0),
        knee_r=(62.0, 80.0), foot_r=(110.0, 130.0),
    ),
    # Flat on the ground (rubble), one arm shielding the face.
    "FALLEN": _pose(
        head=(-150.0, -40.0), neck=(-118.0, -28.0), shoulder=(-112.0, -26.0),
        elbow_l=(-140.0, -70.0), hand_l=(-170.0, -90.0),
        elbow_r=(-80.0, -60.0), hand_r=(-60.0, -96.0),
        hip=(0.0, 0.0),
        knee_l=(60.0, 20.0), foot_l=(120.0, 8.0),
        knee_r=(70.0, 34.0), foot_r=(140.0, 26.0),
    ),
    # Springboard push-off: deep knee drive, arms swinging down.
    "SPRINGBOARD": _pose(
        head=(12.0, -188.0), neck=(8.0, -144.0), shoulder=(8.0, -136.0),
        elbow_l=(-70.0, -80.0), hand_l=(-110.0, -30.0),
        elbow_r=(70.0, -80.0), hand_r=(110.0, -30.0),
        hip=(0.0, 16.0),
        knee_l=(-60.0, 96.0), foot_l=(-90.0, 158.0),
        knee_r=(70.0, 60.0), foot_r=(110.0, 110.0),
    ),
    # Mid-air clash: knee up, both fists forward.
    "MID_AIR_CLASH": _pose(
        head=(8.0, -192.0), neck=(4.0, -146.0), shoulder=(4.0, -138.0),
        elbow_l=(-60.0, -120.0), hand_l=(-20.0, -170.0),
        elbow_r=(70.0, -130.0), hand_r=(150.0, -150.0),
        hip=(0.0, 0.0),
        knee_l=(-44.0, 60.0), foot_l=(-70.0, 120.0),
        knee_r=(80.0, -10.0), foot_r=(150.0, -60.0),
    ),
    # Sliding back after a heavy exchange, heels dug in.
    "SLIDE_BACK": _pose(
        head=(-18.0, -196.0), neck=(-12.0, -148.0), shoulder=(-12.0, -140.0),
        elbow_l=(-70.0, -110.0), hand_l=(-110.0, -160.0),
        elbow_r=(66.0, -120.0), hand_r=(104.0, -168.0),
        hip=(0.0, 10.0),
        knee_l=(-58.0, 90.0), foot_l=(-96.0, 162.0),
        knee_r=(58.0, 94.0), foot_r=(96.0, 166.0),
    ),
    # Exhausted guard: breathing hard, fists low.
    "EXHAUSTED_GUARD": _pose(
        head=(4.0, -184.0), neck=(2.0, -138.0), shoulder=(2.0, -130.0),
        elbow_l=(-56.0, -84.0), hand_l=(-30.0, -118.0),
        elbow_r=(56.0, -84.0), hand_r=(30.0, -118.0),
        hip=(0.0, 22.0),
        knee_l=(-50.0, 92.0), foot_l=(-76.0, 166.0),
        knee_r=(50.0, 92.0), foot_r=(76.0, 166.0),
    ),
}


def validate_pose(pose):
    """Raise ValueError if a pose is missing joints or has bad numbers."""
    missing = [j for j in JOINTS if j not in pose]
    if missing:
        raise ValueError(f"pose missing joints: {missing}")
    for joint, pt in pose.items():
        if joint not in JOINTS:
            raise ValueError(f"unknown joint: {joint}")
        x, y = pt
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ValueError(f"joint {joint} has non-finite coords: {pt}")
    return True


def get_pose(name):
    try:
        return dict(POSES[name])
    except KeyError:
        raise ValueError(f"unknown pose: {name}") from None


def smoothstep(t):
    """Ease in/out: 0->0, 0.5->0.5, 1->1, flat tangents at both ends."""
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_pose(pose_a, pose_b, t, ease=True):
    """Interpolate joint-by-joint between two poses."""
    if ease:
        t = smoothstep(t)
    return {
        j: (lerp(pose_a[j][0], pose_b[j][0], t),
            lerp(pose_a[j][1], pose_b[j][1], t))
        for j in JOINTS
    }


def pose_track(keyframes, t):
    """Evaluate a pose track at time ``t``.

    keyframes: list of (time, pose_name) sorted by time. Before the first
    keyframe the first pose holds; after the last, the last pose holds.
    Returns (pose, blend) where blend is the interpolation factor used.
    """
    if not keyframes:
        raise ValueError("empty pose track")
    if t <= keyframes[0][0]:
        return get_pose(keyframes[0][1]), 0.0
    for i in range(len(keyframes) - 1):
        t0, name0 = keyframes[i]
        t1, name1 = keyframes[i + 1]
        if t0 <= t <= t1:
            span = t1 - t0
            f = 0.0 if span <= 0 else (t - t0) / span
            return lerp_pose(get_pose(name0), get_pose(name1), f), f
    return get_pose(keyframes[-1][1]), 1.0


def scalar_track(keyframes, t, ease=True):
    """Interpolate a scalar track: list of (time, value)."""
    if not keyframes:
        raise ValueError("empty scalar track")
    if t <= keyframes[0][0]:
        return keyframes[0][1]
    for i in range(len(keyframes) - 1):
        t0, v0 = keyframes[i]
        t1, v1 = keyframes[i + 1]
        if t0 <= t <= t1:
            span = t1 - t0
            f = 0.0 if span <= 0 else (t - t0) / span
            if ease:
                f = smoothstep(f)
            return lerp(v0, v1, f)
    return keyframes[-1][1]
