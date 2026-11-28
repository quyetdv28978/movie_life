"""Cairo scene renderer: draws one frame from a choreography FrameState.

World space is 1920x1080; the output surface may be any size (the context is
scaled). All randomness is seeded from the frame index, so rendering is
deterministic: the same frame index always produces identical pixels.
"""

from __future__ import annotations

import math
import random

import cairo

from . import choreography as choreo
from . import rig

WORLD_W = 1920.0
WORLD_H = 1080.0
HORIZON_Y = 640.0
GROUND_Y = choreo.GROUND_Y


def _hex_to_rgb(hexstr):
    h = hexstr.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _lerp_color(c1, c2, t):
    return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))


# ---------------------------------------------------------------------------
# Background
# ---------------------------------------------------------------------------

def _draw_sky(ctx, sb):
    stops = sb["environment"]["sky_gradient"]
    colors = [_hex_to_rgb(c) for c in stops]
    grad = cairo.LinearGradient(0, 0, 0, HORIZON_Y + 120)
    for i, c in enumerate(colors):
        grad.add_color_stop_rgb(i / max(1, len(colors) - 1), *c)
    ctx.rectangle(0, 0, WORLD_W, HORIZON_Y + 120)
    ctx.set_source(grad)
    ctx.fill()
    # Low sun, half-sunk at the horizon.
    sun_x, sun_y, sun_r = 960.0, HORIZON_Y - 30.0, 95.0
    glow = cairo.RadialGradient(sun_x, sun_y, 10, sun_x, sun_y, 260)
    glow.add_color_stop_rgba(0, 1.0, 0.85, 0.55, 0.55)
    glow.add_color_stop_rgba(1, 1.0, 0.85, 0.55, 0.0)
    ctx.arc(sun_x, sun_y, 260, 0, 2 * math.pi)
    ctx.set_source(glow)
    ctx.fill()
    ctx.arc(sun_x, sun_y, sun_r, 0, 2 * math.pi)
    ctx.set_source_rgb(1.0, 0.78, 0.45)
    ctx.fill()


def _draw_dunes(ctx):
    # Two distant dune ridges, darker than the sky, lighter than the ground.
    for (base_y, amp, color, phase) in (
            (HORIZON_Y - 10, 26, (0.42, 0.20, 0.16), 0.0),
            (HORIZON_Y + 30, 34, (0.34, 0.17, 0.12), 2.1)):
        ctx.move_to(0, HORIZON_Y + 60)
        for x in range(0, 1921, 60):
            y = base_y + amp * math.sin(x / 420.0 + phase)
            ctx.line_to(x, y)
        ctx.line_to(WORLD_W, HORIZON_Y + 60)
        ctx.close_path()
        ctx.set_source_rgb(*color)
        ctx.fill()


def _draw_ground(ctx, sb):
    ground = _hex_to_rgb(sb["environment"]["ground_color"])
    grad = cairo.LinearGradient(0, HORIZON_Y, 0, WORLD_H)
    grad.add_color_stop_rgb(0, *ground)
    grad.add_color_stop_rgb(1, *(_lerp_color(ground, (0.1, 0.05, 0.03), 0.55)))
    ctx.rectangle(0, HORIZON_Y, WORLD_W, WORLD_H - HORIZON_Y)
    ctx.set_source(grad)
    ctx.fill()
    # Wind-blown sand streaks on the ground.
    rng = random.Random(7)
    ctx.set_line_width(2.0)
    for _ in range(46):
        x = rng.uniform(0, WORLD_W)
        y = rng.uniform(HORIZON_Y + 20, WORLD_H - 20)
        ln = rng.uniform(40, 180)
        ctx.move_to(x, y)
        ctx.line_to(x + ln, y + rng.uniform(-3, 3))
        ctx.set_source_rgba(0.85, 0.62, 0.38, 0.16)
        ctx.stroke()


def _draw_fissure(ctx, progress):
    """Jagged ground crack growing from the S03 slam point."""
    if progress <= 0.0:
        return
    rng = random.Random(42)
    cx, cy = 990.0, GROUND_Y + 40
    ctx.set_line_width(10.0 * progress + 2.0)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    for direction in (-1, 1):
        ctx.move_to(cx, cy)
        x, y = cx, cy
        for _ in range(9):
            x += direction * rng.uniform(60, 150)
            y += rng.uniform(-26, 34)
            ctx.line_to(x, y)
        ctx.set_source_rgba(0.08, 0.04, 0.02, 0.9)
        ctx.stroke()
    # Glow of fresh break along the crack.
    ctx.set_line_width(3.0)
    ctx.move_to(cx - 260 * progress, cy)
    ctx.line_to(cx + 260 * progress, cy + 8)
    ctx.set_source_rgba(1.0, 0.55, 0.25, 0.35 * progress)
    ctx.stroke()


# ---------------------------------------------------------------------------
# Pillars
# ---------------------------------------------------------------------------

def _pillar_shaft(ctx, x, top_y, bottom_y, width, color, tilt=0.0):
    ctx.save()
    ctx.translate(x, (top_y + bottom_y) / 2.0)
    ctx.rotate(tilt)
    h = bottom_y - top_y
    ctx.rectangle(-width / 2, -h / 2, width, h)
    ctx.set_source_rgb(*color)
    ctx.fill()
    # Carved horizontal bands.
    ctx.set_source_rgba(0.0, 0.0, 0.0, 0.25)
    ctx.set_line_width(3.0)
    for fy in (-h / 4, 0.0, h / 4):
        ctx.move_to(-width / 2 + 6, fy)
        ctx.line_to(width / 2 - 6, fy)
        ctx.stroke()
    # Broken top edge.
    ctx.move_to(-width / 2, -h / 2)
    ctx.line_to(-width / 4, -h / 2 - 18)
    ctx.line_to(width / 6, -h / 2 - 6)
    ctx.line_to(width / 2, -h / 2 - 14)
    ctx.line_to(width / 2, -h / 2)
    ctx.close_path()
    ctx.set_source_rgb(*color)
    ctx.fill()
    ctx.restore()


def _draw_pillars(ctx, sb, state):
    color = _hex_to_rgb(sb["environment"]["pillar_color"])
    # Left pillar: always intact.
    _pillar_shaft(ctx, choreo.PILLAR_LEFT_X, 260.0, GROUND_Y + 60, 130.0, color)
    # Right pillar: intact / cracked / collapsing / collapsed.
    px = choreo.PILLAR_RIGHT_X
    pillar = state.pillar
    if pillar == 0:
        _pillar_shaft(ctx, px, 240.0, GROUND_Y + 60, 140.0, color)
    elif pillar == 1:
        _pillar_shaft(ctx, px, 240.0, GROUND_Y + 60, 140.0, color)
        rng = random.Random(11)
        ctx.set_source_rgba(0.05, 0.03, 0.02, 0.95)
        ctx.set_line_width(4.0)
        for _ in range(5):
            x = px + rng.uniform(-60, 60)
            y = rng.uniform(320, 620)
            ctx.move_to(x, y)
            ctx.line_to(x + rng.uniform(-40, 40), y + rng.uniform(30, 90))
            ctx.line_to(x + rng.uniform(-70, 70), y + rng.uniform(110, 170))
            ctx.stroke()
    elif 2.0 <= pillar < 3.0:
        progress = pillar - 2.0
        # Lower stump stays; upper shaft shears off and falls diagonally.
        _pillar_shaft(ctx, px, 520.0, GROUND_Y + 60, 140.0, color)
        ctx.save()
        ctx.translate(px, 520.0)
        ctx.rotate(progress * 1.15)
        ctx.translate(0, progress * progress * 240.0)
        _pillar_shaft(ctx, 0, -280.0, 0.0, 140.0, color)
        ctx.restore()
    else:
        # Collapsed: stump + fallen shaft lying on the ground + rubble.
        _pillar_shaft(ctx, px, 520.0, GROUND_Y + 60, 140.0, color)
        ctx.save()
        ctx.translate(px + 30, GROUND_Y + 30)
        ctx.rotate(1.15)
        ctx.rectangle(-190, -70, 380, 140)
        ctx.set_source_rgb(*color)
        ctx.fill()
        ctx.restore()
        rng = random.Random(23)
        for _ in range(14):
            bx = px + rng.uniform(-260, 320)
            by = GROUND_Y + 40 + rng.uniform(0, 60)
            br = rng.uniform(12, 42)
            ctx.arc(bx, by, br, 0, 2 * math.pi)
            ctx.set_source_rgb(*_lerp_color(color, (0.2, 0.12, 0.08), 0.4))
            ctx.fill()


# ---------------------------------------------------------------------------
# Fighters
# ---------------------------------------------------------------------------

def _draw_figure(ctx, pose, x, hip_y, rot_deg, color_hex, accent_hex,
                 scale=1.0, alpha=1.0):
    color = _hex_to_rgb(color_hex)
    accent = _hex_to_rgb(accent_hex)
    ctx.save()
    ctx.translate(x, hip_y)
    ctx.rotate(math.radians(rot_deg))
    ctx.scale(scale, scale)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    # Ground shadow (drawn in unrotated space below the figure).
    ctx.set_source_rgba(0, 0, 0, 0.30 * alpha)
    ctx.save()
    ctx.rotate(math.radians(-rot_deg))
    ctx.translate(0, 178)
    ctx.scale(1.0, 0.28)
    ctx.arc(0, 0, 95, 0, 2 * math.pi)
    ctx.fill()
    ctx.restore()
    # Limbs.
    ctx.set_line_width(13.0)
    ctx.set_source_rgba(*color, alpha)
    for (a, b) in rig.SEGMENTS:
        ctx.move_to(*pose[a])
        ctx.line_to(*pose[b])
        ctx.stroke()
    # Torso highlight.
    ctx.set_line_width(16.0)
    ctx.set_source_rgba(*accent, alpha * 0.85)
    ctx.move_to(*pose["hip"])
    ctx.line_to(*pose["neck"])
    ctx.stroke()
    # Head.
    hx, hy = pose["head"]
    ctx.arc(hx, hy, 27.0, 0, 2 * math.pi)
    ctx.set_source_rgba(*color, alpha)
    ctx.fill()
    ctx.arc(hx, hy, 27.0, 0, 2 * math.pi)
    ctx.set_line_width(4.0)
    ctx.set_source_rgba(*accent, alpha)
    ctx.stroke()
    ctx.restore()


# ---------------------------------------------------------------------------
# Particles, flash, shockwave
# ---------------------------------------------------------------------------

def _dust_count(level):
    return (40, 90, 180, 320)[level]


def _draw_dust(ctx, state, frame_index):
    level = state.dust
    n = _dust_count(level)
    rng = random.Random(frame_index * 7919 + 13)
    for _ in range(n):
        x = rng.uniform(-40, WORLD_W + 40)
        y = rng.uniform(HORIZON_Y - 60, WORLD_H)
        # Wind pushes sand leftwards; older streaks are longer.
        age = rng.uniform(0.0, 1.0)
        length = 20 + 90 * age
        alpha = 0.10 + 0.20 * (1.0 - age)
        ctx.move_to(x, y)
        ctx.line_to(x - length, y + rng.uniform(-6, 6))
        ctx.set_line_width(rng.uniform(1.5, 3.5))
        ctx.set_source_rgba(0.85, 0.66, 0.42, alpha)
        ctx.stroke()
    # Heavy dust cloud hugging the ground in S05.
    if level >= 3:
        grad = cairo.LinearGradient(0, HORIZON_Y + 120, 0, WORLD_H)
        grad.add_color_stop_rgba(0, 0.72, 0.55, 0.38, 0.0)
        grad.add_color_stop_rgba(1, 0.72, 0.55, 0.38, 0.42)
        ctx.rectangle(0, HORIZON_Y + 120, WORLD_W, WORLD_H - HORIZON_Y - 120)
        ctx.set_source(grad)
        ctx.fill()


def _impact_events(sb):
    """Global (time, x, y) of rock-chip impacts."""
    return [
        (14.0 + 8.0, 990.0, GROUND_Y + 40),    # S03 ground slam
        (24.0 + 6.0, 1120.0, GROUND_Y - 40),   # S04 roundhouse connect
        (24.0 + 8.5, 1670.0, GROUND_Y),        # S04 red hits pillar
        (35.0 + 3.0, 1670.0, 560.0),           # S05 pillar shears
        (47.0 + 7.0, 1320.0, GROUND_Y - 140),  # S06 mid-air clash
        (64.0 + 1.0, 1320.0, GROUND_Y - 60),   # S07 cross-counter
    ]


def _draw_rock_chips(ctx, t):
    for (t0, ox, oy) in _impact_events(None):
        dt = t - t0
        if dt < 0.0 or dt > 0.9:
            continue
        rng = random.Random(int(t0 * 100) + 5)
        for _ in range(26):
            ang = rng.uniform(-math.pi * 0.85, -math.pi * 0.15)
            speed = rng.uniform(260, 900)
            vx, vy = math.cos(ang) * speed, math.sin(ang) * speed
            x = ox + vx * dt
            y = oy + vy * dt + 0.5 * 1400.0 * dt * dt
            if y > WORLD_H:
                continue
            r = rng.uniform(3, 10)
            ctx.arc(x, y, r, 0, 2 * math.pi)
            ctx.set_source_rgba(0.35, 0.22, 0.14, 0.9 * (1.0 - dt / 0.9))
            ctx.fill()


def _draw_shockwave(ctx, progress):
    if progress is None:
        return
    cx, cy = 1320.0, GROUND_Y - 60
    radius = 60 + progress * 950
    alpha = max(0.0, 1.0 - progress)
    ctx.arc(cx, cy, radius, 0, 2 * math.pi)
    ctx.set_line_width(14 * (1.0 - progress) + 2)
    ctx.set_source_rgba(1.0, 0.95, 0.8, 0.75 * alpha)
    ctx.stroke()
    ctx.arc(cx, cy, radius * 0.55, 0, 2 * math.pi)
    ctx.set_line_width(6)
    ctx.set_source_rgba(1.0, 0.9, 0.6, 0.5 * alpha)
    ctx.stroke()


# ---------------------------------------------------------------------------
# Frame entry point
# ---------------------------------------------------------------------------

def draw_frame(ctx, sb, state, width, height, frame_index):
    """Draw one frame. ``ctx`` is a cairo context for a width x height surface."""
    scale = width / WORLD_W
    ctx.save()
    ctx.scale(scale, scale)

    _draw_sky(ctx, sb)
    _draw_dunes(ctx)
    _draw_ground(ctx, sb)
    _draw_fissure(ctx, state.fissure)
    _draw_pillars(ctx, sb, state)

    # Camera: zoom/pan around the frame centre + shake.
    rng = random.Random(frame_index * 104729 + 3)
    sh_x = (rng.uniform(-1, 1)) * state.shake * 16.0
    sh_y = (rng.uniform(-1, 1)) * state.shake * 12.0
    cx, cy = WORLD_W / 2.0, WORLD_H * 0.55
    ctx.save()
    ctx.translate(cx, cy)
    ctx.scale(state.zoom, state.zoom)
    ctx.translate(-cx + state.pan_x + sh_x, -cy + state.pan_y + sh_y)

    chars = sb["characters"]
    # Smear ghosts first (behind the real figures).
    for (g_pose, g_x, g_y, g_rot, g_alpha, g_color, g_accent) in state.ghosts:
        _draw_figure(ctx, g_pose, g_x, g_y, g_rot, g_color, g_accent,
                     alpha=g_alpha)
    _draw_figure(ctx, state.yellow_pose, state.yellow_x, state.yellow_y,
                 state.yellow_rot, chars["yellow"]["color_hex"],
                 chars["yellow"]["accent_hex"])
    _draw_figure(ctx, state.red_pose, state.red_x, state.red_y,
                 state.red_rot, chars["red"]["color_hex"],
                 chars["red"]["accent_hex"])
    _draw_rock_chips(ctx, state.t)
    ctx.restore()

    _draw_dust(ctx, state, frame_index)
    _draw_shockwave(ctx, state.shockwave)

    # Impact flash (white overlay).
    if state.flash > 0.0:
        ctx.rectangle(0, 0, WORLD_W, WORLD_H)
        ctx.set_source_rgba(1, 1, 1, 0.72 * state.flash)
        ctx.fill()

    # Fade to black + title card.
    if state.fade > 0.0:
        ctx.rectangle(0, 0, WORLD_W, WORLD_H)
        ctx.set_source_rgba(0, 0, 0, state.fade)
        ctx.fill()
    if state.title > 0.0:
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL,
                             cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(58)
        text = "TO BE CONTINUED..."
        ext = ctx.text_extents(text)
        ctx.move_to((WORLD_W - ext.width) / 2.0,
                    (WORLD_H - ext.height) / 2.0)
        ctx.set_source_rgba(1, 1, 1, state.title)
        ctx.show_text(text)

    ctx.restore()
