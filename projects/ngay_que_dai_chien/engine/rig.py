"""Skeletal rig for stick-figure fighters (Ngay Que Dai Chien pilot v2).

A pose is a dict of joint -> (x, y) in local coordinates, origin at the hip,
y pointing DOWN (screen space), facing RIGHT (+x), unit = pixels at 1080p.
Body height ~340px.
Joints: head, neck, shoulder, elbow_l/r, hand_l/r, hip, knee_l/r, foot_l/r.

All math is pure Python (no cairo dependency) so the rig is unit-testable.
"""

from __future__ import annotations

import math

JOINTS = (
    "head", "neck", "shoulder",
    "elbow_l", "hand_l", "elbow_r", "hand_r",
    "hip", "knee_l", "foot_l", "knee_r", "foot_r",
)

# Segments drawn as tapered athletic limbs (joint pairs).
SEGMENTS = (
    ("neck", "head"),
    ("hip", "neck"),
    ("shoulder", "elbow_l"), ("elbow_l", "hand_l"),
    ("shoulder", "elbow_r"), ("elbow_r", "hand_r"),
    ("hip", "knee_l"), ("knee_l", "foot_l"),
    ("hip", "knee_r"), ("knee_r", "foot_r"),
)

# Base martial-arts ready stance (facing right, weight balanced).
_STAND = {
    "head": (6.0, -196.0), "neck": (2.0, -148.0), "shoulder": (2.0, -138.0),
    "elbow_l": (-46.0, -84.0), "hand_l": (-18.0, -34.0),
    "elbow_r": (52.0, -86.0), "hand_r": (78.0, -40.0),
    "hip": (0.0, 0.0),
    "knee_l": (-34.0, 90.0), "foot_l": (-56.0, 172.0),
    "knee_r": (38.0, 90.0), "foot_r": (64.0, 172.0),
}


def _pose(**overrides):
    p = dict(_STAND)
    p.update(overrides)
    return p


POSES = {
    "STAND": dict(_STAND),
    # Low martial-arts guard: lead fist out, rear fist protecting chin.
    "GUARD": _pose(
        head=(14.0, -184.0), neck=(8.0, -138.0), shoulder=(10.0, -128.0),
        elbow_l=(-40.0, -90.0), hand_l=(18.0, -142.0),
        elbow_r=(66.0, -96.0), hand_r=(112.0, -148.0),
        hip=(0.0, 18.0),
        knee_l=(-56.0, 92.0), foot_l=(-88.0, 168.0),
        knee_r=(54.0, 92.0), foot_r=(88.0, 168.0),
    ),
    # Deep predatory crouch, coiled to explode forward.
    "CROUCH": _pose(
        head=(34.0, -138.0), neck=(24.0, -98.0), shoulder=(22.0, -90.0),
        elbow_l=(-48.0, -64.0), hand_l=(-92.0, -28.0),
        elbow_r=(62.0, -56.0), hand_r=(108.0, -18.0),
        hip=(0.0, 48.0),
        knee_l=(-68.0, 102.0), foot_l=(-104.0, 162.0),
        knee_r=(68.0, 96.0), foot_r=(100.0, 162.0),
    ),
    # Explosive forward dash: steep forward lean, trailing arms.
    "DASH": _pose(
        head=(72.0, -152.0), neck=(52.0, -116.0), shoulder=(48.0, -108.0),
        elbow_l=(-26.0, -96.0), hand_l=(-106.0, -86.0),
        elbow_r=(88.0, -66.0), hand_r=(38.0, -28.0),
        hip=(0.0, 14.0),
        knee_l=(-86.0, 68.0), foot_l=(-156.0, 134.0),
        knee_r=(78.0, 86.0), foot_r=(44.0, 160.0),
    ),
    # Coiled punch windup: torso pulled back, rear fist cocked.
    "WINDUP_PUNCH": _pose(
        head=(-12.0, -188.0), neck=(-10.0, -142.0), shoulder=(-12.0, -132.0),
        elbow_l=(52.0, -112.0), hand_l=(108.0, -136.0),
        elbow_r=(-74.0, -104.0), hand_r=(-116.0, -126.0),
        hip=(0.0, 12.0),
        knee_l=(-56.0, 92.0), foot_l=(-90.0, 168.0),
        knee_r=(54.0, 92.0), foot_r=(92.0, 168.0),
    ),
    # Snappy straight jab: lead fist extended full reach.
    "PUNCH_JAB": _pose(
        head=(26.0, -186.0), neck=(18.0, -140.0), shoulder=(22.0, -132.0),
        elbow_l=(-46.0, -98.0), hand_l=(-8.0, -146.0),
        elbow_r=(112.0, -134.0), hand_r=(216.0, -138.0),
        hip=(0.0, 10.0),
        knee_l=(-58.0, 92.0), foot_l=(-96.0, 170.0),
        knee_r=(60.0, 92.0), foot_r=(104.0, 168.0),
    ),
    # Heavy committed cross: full shoulder drive, rear fist punched deep.
    "PUNCH_CROSS": _pose(
        head=(44.0, -176.0), neck=(32.0, -134.0), shoulder=(36.0, -126.0),
        elbow_l=(-58.0, -98.0), hand_l=(-34.0, -148.0),
        elbow_r=(126.0, -122.0), hand_r=(236.0, -122.0),
        hip=(0.0, 14.0),
        knee_l=(-70.0, 90.0), foot_l=(-116.0, 168.0),
        knee_r=(66.0, 90.0), foot_r=(112.0, 166.0),
    ),
    # Rising uppercut: explosive upward drive.
    "UPPERCUT": _pose(
        head=(12.0, -196.0), neck=(8.0, -148.0), shoulder=(10.0, -138.0),
        elbow_l=(-52.0, -92.0), hand_l=(-20.0, -138.0),
        elbow_r=(72.0, -158.0), hand_r=(118.0, -242.0),
        hip=(0.0, -6.0),
        knee_l=(-44.0, 86.0), foot_l=(-72.0, 168.0),
        knee_r=(48.0, 86.0), foot_r=(80.0, 168.0),
    ),
    # Overhead slam windup: both fists raised high above the head.
    "PUNCH_OVERHEAD": _pose(
        head=(-8.0, -194.0), neck=(-6.0, -146.0), shoulder=(-6.0, -136.0),
        elbow_l=(-42.0, -206.0), hand_l=(-10.0, -268.0),
        elbow_r=(48.0, -206.0), hand_r=(22.0, -268.0),
        hip=(0.0, 6.0),
        knee_l=(-54.0, 92.0), foot_l=(-88.0, 168.0),
        knee_r=(54.0, 92.0), foot_r=(92.0, 168.0),
    ),
    # Ground slam impact: torso folded low, both fists buried in the floor.
    "SLAM_IMPACT": _pose(
        head=(54.0, -96.0), neck=(38.0, -68.0), shoulder=(42.0, -58.0),
        elbow_l=(76.0, 42.0), hand_l=(118.0, 162.0),
        elbow_r=(92.0, 38.0), hand_r=(132.0, 164.0),
        hip=(0.0, 42.0),
        knee_l=(-64.0, 102.0), foot_l=(-112.0, 164.0),
        knee_r=(46.0, 108.0), foot_r=(26.0, 166.0),
    ),
    # High roundhouse kick: torso leaned back for counterbalance, leg snapped high.
    "KICK_ROUNDHOUSE": _pose(
        head=(-46.0, -168.0), neck=(-34.0, -126.0), shoulder=(-32.0, -118.0),
        elbow_l=(-96.0, -92.0), hand_l=(-138.0, -52.0),
        elbow_r=(16.0, -138.0), hand_r=(52.0, -172.0),
        hip=(0.0, 6.0),
        knee_l=(-26.0, 86.0), foot_l=(-42.0, 168.0),
        knee_r=(108.0, -52.0), foot_r=(224.0, -108.0),
    ),
    # Flying jump kick: airborne horizontal extension toward target.
    "FLYING_KICK": _pose(
        head=(-56.0, -148.0), neck=(-40.0, -110.0), shoulder=(-36.0, -102.0),
        elbow_l=(-104.0, -80.0), hand_l=(-150.0, -48.0),
        elbow_r=(14.0, -124.0), hand_r=(66.0, -146.0),
        hip=(0.0, 0.0),
        knee_l=(-64.0, 48.0), foot_l=(-24.0, 108.0),
        knee_r=(118.0, -18.0), foot_r=(234.0, -44.0),
    ),
    # Tight acrobatic backflip tuck (rotation applied by director).
    "BACKFLIP": _pose(
        head=(-14.0, -146.0), neck=(-8.0, -108.0), shoulder=(-8.0, -100.0),
        elbow_l=(-60.0, -72.0), hand_l=(-30.0, -24.0),
        elbow_r=(54.0, -72.0), hand_r=(32.0, -24.0),
        hip=(0.0, 0.0),
        knee_l=(-34.0, 42.0), foot_l=(-58.0, 96.0),
        knee_r=(38.0, 38.0), foot_r=(12.0, 96.0),
    ),
    # Heavy guard block: arms crossed tight absorbing impact.
    "BLOCK_HEAVY": _pose(
        head=(-12.0, -182.0), neck=(-10.0, -136.0), shoulder=(-8.0, -128.0),
        elbow_l=(36.0, -108.0), hand_l=(58.0, -168.0),
        elbow_r=(52.0, -102.0), hand_r=(70.0, -164.0),
        hip=(0.0, 22.0),
        knee_l=(-62.0, 92.0), foot_l=(-102.0, 168.0),
        knee_r=(52.0, 94.0), foot_r=(88.0, 168.0),
    ),
    # Sharp hit recoil: head whipped back, torso bent backward.
    "HIT_RECOIL": _pose(
        head=(-62.0, -182.0), neck=(-42.0, -138.0), shoulder=(-38.0, -130.0),
        elbow_l=(-104.0, -118.0), hand_l=(-156.0, -156.0),
        elbow_r=(36.0, -144.0), hand_r=(94.0, -186.0),
        hip=(0.0, 14.0),
        knee_l=(-46.0, 92.0), foot_l=(-76.0, 168.0),
        knee_r=(44.0, 94.0), foot_r=(72.0, 170.0),
    ),
    # Launched backward through the air from a heavy strike.
    "LAUNCHED": _pose(
        head=(-96.0, -128.0), neck=(-68.0, -96.0), shoulder=(-62.0, -90.0),
        elbow_l=(-120.0, -142.0), hand_l=(-168.0, -184.0),
        elbow_r=(12.0, -116.0), hand_r=(66.0, -150.0),
        hip=(0.0, 0.0),
        knee_l=(44.0, 62.0), foot_l=(112.0, 88.0),
        knee_r=(68.0, 24.0), foot_r=(144.0, 42.0),
    ),
    # Flat on the ground / rubble after pillar smash.
    "FALLEN": _pose(
        head=(-146.0, 122.0), neck=(-110.0, 134.0), shoulder=(-102.0, 136.0),
        elbow_l=(-126.0, 94.0), hand_l=(-92.0, 74.0),
        elbow_r=(-66.0, 108.0), hand_r=(-34.0, 142.0),
        hip=(0.0, 152.0),
        knee_l=(64.0, 136.0), foot_l=(132.0, 158.0),
        knee_r=(74.0, 156.0), foot_r=(146.0, 166.0),
    ),
    # Springboard push-off: deep knee drive, coiling upward.
    "SPRINGBOARD": _pose(
        head=(30.0, -166.0), neck=(20.0, -124.0), shoulder=(20.0, -116.0),
        elbow_l=(-56.0, -76.0), hand_l=(-96.0, -34.0),
        elbow_r=(74.0, -76.0), hand_r=(118.0, -40.0),
        hip=(0.0, 28.0),
        knee_l=(-64.0, 96.0), foot_l=(-104.0, 162.0),
        knee_r=(64.0, 66.0), foot_r=(94.0, 132.0),
    ),
    # Mid-air clash: knee driven up, lead fist punching straight into opponent.
    "MID_AIR_CLASH": _pose(
        head=(26.0, -182.0), neck=(16.0, -138.0), shoulder=(20.0, -130.0),
        elbow_l=(-56.0, -104.0), hand_l=(-18.0, -152.0),
        elbow_r=(108.0, -126.0), hand_r=(212.0, -134.0),
        hip=(0.0, 0.0),
        knee_l=(-46.0, 66.0), foot_l=(-74.0, 132.0),
        knee_r=(86.0, -6.0), foot_r=(54.0, 66.0),
    ),
    # Sliding back after heavy impact: heels dug in, torso leaned back.
    "SLIDE_BACK": _pose(
        head=(-36.0, -172.0), neck=(-26.0, -128.0), shoulder=(-24.0, -120.0),
        elbow_l=(-74.0, -96.0), hand_l=(-36.0, -142.0),
        elbow_r=(44.0, -104.0), hand_r=(92.0, -136.0),
        hip=(0.0, 24.0),
        knee_l=(-44.0, 98.0), foot_l=(-84.0, 166.0),
        knee_r=(74.0, 96.0), foot_r=(126.0, 168.0),
    ),
    # Exhausted guard: hunched shoulders, breathing hard, fists ready.
    "EXHAUSTED_GUARD": _pose(
        head=(24.0, -166.0), neck=(14.0, -124.0), shoulder=(14.0, -116.0),
        elbow_l=(-42.0, -76.0), hand_l=(8.0, -114.0),
        elbow_r=(58.0, -76.0), hand_r=(92.0, -112.0),
        hip=(0.0, 28.0),
        knee_l=(-54.0, 96.0), foot_l=(-86.0, 168.0),
        knee_r=(56.0, 96.0), foot_r=(90.0, 168.0),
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


def ease_out_cubic(t):
    """Snappy attack curve: fast launch, crisp settle."""
    t = max(0.0, min(1.0, t))
    inv = 1.0 - t
    return 1.0 - inv * inv * inv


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


def pose_track(keyframes, t, snappy=False):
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
            if snappy and span <= 0.45:
                return lerp_pose(get_pose(name0), get_pose(name1),
                                 ease_out_cubic(f), ease=False), f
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
