"""Cairo scene renderer (v2): draws one frame from a choreography FrameState.

World space is 1920x1080; the output surface may be any size (the context is
scaled). All randomness is deterministic from frame index / seed.
"""

from __future__ import annotations

import json
import math
import os
import random
import re

import cairo

from . import choreography as choreo
from . import rig

WORLD_W = 1920.0
WORLD_H = 1080.0
HORIZON_Y = 635.0
GROUND_Y = choreo.GROUND_Y
_FRAME_PNG_RE = re.compile(r"^frame_(\d+)\.png$", re.IGNORECASE)
_OVERLAY_LOADER_CACHE: dict[str, "OverlayLoader"] = {}


class OverlayLoader:
    """Cached directory/manifest index for hand-drawn PNG RGBA overlays."""

    def __init__(self, overlays_dir: str | os.PathLike[str]):
        self.root = os.fspath(overlays_dir)
        self._entries: dict[int, tuple[str, bool]] = {}
        self.manifests: dict[str, dict] = {}
        if os.path.isdir(self.root):
            self._scan(self.root)

    def _scan(self, root: str) -> None:
        has_direct = os.path.isfile(os.path.join(root, "manifest.json")) or any(
            _FRAME_PNG_RE.match(name) for name in os.listdir(root)
        )
        if has_direct:
            self._load_shot_dir(root)
        for name in sorted(os.listdir(root)):
            sub = os.path.join(root, name)
            if os.path.isdir(sub):
                self._load_shot_dir(sub)

    def _load_shot_dir(self, shot_dir: str) -> None:
        manifest_path = os.path.join(shot_dir, "manifest.json")
        manifest: dict = {}
        if os.path.isfile(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
            shot_id = str(manifest.get("shot_id") or os.path.basename(shot_dir))
            self.manifests[shot_id] = manifest

        start_frame = int(manifest.get("start_frame", 0))
        relative = str(manifest.get("frame_indexing", "absolute")).lower() == "relative"
        default_replace = bool(manifest.get("default_replace_flash", False))
        replace_set = {
            (start_frame + int(i) if relative else int(i))
            for i in manifest.get("replace_flash_frames", [])
        }

        frames_map = manifest.get("frames", {})
        if isinstance(frames_map, dict):
            for key, meta in frames_map.items():
                raw_idx = int(key)
                abs_idx = start_frame + raw_idx if relative else raw_idx
                if isinstance(meta, dict):
                    fname = meta.get("file") or f"frame_{raw_idx:05d}.png"
                    rep = bool(meta.get("replace_flash", default_replace or abs_idx in replace_set))
                elif isinstance(meta, str):
                    fname = meta
                    rep = default_replace or abs_idx in replace_set
                else:
                    continue
                path = os.path.join(shot_dir, fname)
                if os.path.isfile(path):
                    self._entries[abs_idx] = (path, rep)

        for name in sorted(os.listdir(shot_dir)):
            m = _FRAME_PNG_RE.match(name)
            if not m:
                continue
            raw_idx = int(m.group(1))
            abs_idx = start_frame + raw_idx if relative else raw_idx
            if abs_idx not in self._entries:
                path = os.path.join(shot_dir, name)
                if os.path.isfile(path):
                    self._entries[abs_idx] = (path, default_replace or abs_idx in replace_set)

    def get(self, frame_index: int) -> tuple[str, bool] | None:
        return self._entries.get(frame_index)

    def __len__(self) -> int:
        return len(self._entries)


def _resolve_overlays(overlays) -> OverlayLoader | None:
    if overlays is None:
        return None
    if isinstance(overlays, OverlayLoader):
        return overlays
    key = os.path.abspath(os.fspath(overlays))
    loader = _OVERLAY_LOADER_CACHE.get(key)
    if loader is None:
        loader = OverlayLoader(key)
        _OVERLAY_LOADER_CACHE[key] = loader
    return loader


def _draw_overlay(ctx, overlays, frame_index: int) -> bool:
    """Composite matching PNG RGBA overlay onto ctx. Returns replace_flash."""
    loader = _resolve_overlays(overlays)
    if loader is None:
        return False
    entry = loader.get(frame_index)
    if entry is None:
        return False
    path, replace_flash = entry
    surf = cairo.ImageSurface.create_from_png(path)
    sw, sh = surf.get_width(), surf.get_height()
    if sw <= 0 or sh <= 0:
        return False
    ctx.save()
    if sw != int(WORLD_W) or sh != int(WORLD_H):
        ctx.scale(WORLD_W / sw, WORLD_H / sh)
    ctx.set_source_surface(surf, 0, 0)
    ctx.paint()
    ctx.restore()
    return replace_flash


def _hex_to_rgb(hexstr):
    h = hexstr.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


def _lerp_color(c1, c2, t):
    return tuple(c1[i] + (c2[i] - c1[i]) * t for i in range(3))


def _tapered_limb(ctx, p1, p2, w1, w2):
    """Build a closed tapered capsule/quad polygon from p1 (half-width w1) to p2 (w2)."""
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    ln = math.hypot(dx, dy)
    if ln < 1e-4:
        return
    nx, ny = -dy / ln, dx / ln
    ctx.new_path()
    ctx.move_to(p1[0] + nx * w1, p1[1] + ny * w1)
    ctx.line_to(p2[0] + nx * w2, p2[1] + ny * w2)
    ctx.line_to(p2[0] - nx * w2, p2[1] - ny * w2)
    ctx.line_to(p1[0] - nx * w1, p1[1] - ny * w1)
    ctx.close_path()


# ---------------------------------------------------------------------------
# Background: Sunset Sky, Clouds, Distant Mesas & Desert Arena
# ---------------------------------------------------------------------------

def _draw_sky(ctx, sb, t):
    stops = sb["environment"]["sky_gradient"]
    colors = [_hex_to_rgb(c) for c in stops]
    grad = cairo.LinearGradient(0, -140, 0, HORIZON_Y + 120)
    for i, c in enumerate(colors):
        grad.add_color_stop_rgb(i / max(1, len(colors) - 1), *c)
    ctx.rectangle(-260, -160, WORLD_W + 520, HORIZON_Y + 300)
    ctx.set_source(grad)
    ctx.fill()

    # Low setting sun with multi-layered sunset bloom.
    sun_x, sun_y, sun_r = 960.0, HORIZON_Y - 38.0, 108.0
    outer_glow = cairo.RadialGradient(sun_x, sun_y, 20, sun_x, sun_y, 520)
    outer_glow.add_color_stop_rgba(0.0, 1.0, 0.78, 0.36, 0.50)
    outer_glow.add_color_stop_rgba(0.45, 0.96, 0.48, 0.22, 0.24)
    outer_glow.add_color_stop_rgba(1.0, 0.85, 0.30, 0.15, 0.0)
    ctx.arc(sun_x, sun_y, 520, 0, 2 * math.pi)
    ctx.set_source(outer_glow)
    ctx.fill()

    sun_grad = cairo.LinearGradient(sun_x, sun_y - sun_r, sun_x, sun_y + sun_r)
    sun_grad.add_color_stop_rgb(0.0, 1.0, 0.93, 0.68)
    sun_grad.add_color_stop_rgb(1.0, 1.0, 0.62, 0.28)
    ctx.arc(sun_x, sun_y, sun_r, 0, 2 * math.pi)
    ctx.set_source(sun_grad)
    ctx.fill()

    # Slow-drifting soft wispy sunset cloud bands (feathered gradient, no hard ovals).
    drift = (t * 8.0) % 2400.0
    clouds = (
        (220, 195, 520, 26, 0.24),
        (780, 140, 640, 32, 0.20),
        (1340, 235, 580, 24, 0.24),
        (1780, 165, 480, 22, 0.18),
        (460, 320, 680, 20, 0.22),
        (1180, 350, 600, 18, 0.22),
    )
    for (cx0, cy, cw, ch, alpha) in clouds:
        cx = ((cx0 - drift) % 2400.0) - 260.0
        ctx.save()
        ctx.translate(cx, cy)
        ctx.scale(1.0, ch / (cw * 0.5))
        cg = cairo.RadialGradient(0, 0, cw * 0.05, 0, 0, cw * 0.5)
        cg.add_color_stop_rgba(0.0, 1.0, 0.62, 0.34, alpha)
        cg.add_color_stop_rgba(0.55, 0.94, 0.44, 0.26, alpha * 0.55)
        cg.add_color_stop_rgba(1.0, 0.85, 0.30, 0.20, 0.0)
        ctx.arc(0, 0, cw * 0.5, 0, 2 * math.pi)
        ctx.set_source(cg)
        ctx.fill()
        ctx.restore()


def _draw_distant_mesas(ctx):
    # Far jagged desert mesas & ancient ruined silhouette on the horizon.
    mesa_far = [
        (-220, HORIZON_Y + 40), (-220, HORIZON_Y - 22), (-40, HORIZON_Y - 28),
        (30, HORIZON_Y - 82), (160, HORIZON_Y - 82), (210, HORIZON_Y - 36),
        (420, HORIZON_Y - 20), (540, HORIZON_Y - 48), (640, HORIZON_Y - 48),
        (710, HORIZON_Y - 12), (1180, HORIZON_Y - 10), (1280, HORIZON_Y - 56),
        (1440, HORIZON_Y - 58), (1500, HORIZON_Y - 24), (1710, HORIZON_Y - 90),
        (1860, HORIZON_Y - 90), (1930, HORIZON_Y - 30), (2180, HORIZON_Y - 22),
        (2180, HORIZON_Y + 40),
    ]
    ctx.new_path()
    ctx.move_to(*mesa_far[0])
    for pt in mesa_far[1:]:
        ctx.line_to(*pt)
    ctx.close_path()
    ctx.set_source_rgb(0.32, 0.14, 0.13)
    ctx.fill()

    # Closer desert ridge.
    for (base_y, amp, color, phase) in (
            (HORIZON_Y + 2, 18, (0.27, 0.12, 0.10), 0.4),
            (HORIZON_Y + 24, 22, (0.22, 0.10, 0.08), 2.3)):
        ctx.new_path()
        ctx.move_to(-240, HORIZON_Y + 70)
        for x in range(-240, 2221, 60):
            y = base_y + amp * math.sin(x / 360.0 + phase)
            ctx.line_to(x, y)
        ctx.line_to(2220, HORIZON_Y + 70)
        ctx.close_path()
        ctx.set_source_rgb(*color)
        ctx.fill()


def _draw_ground(ctx, sb):
    ground = _hex_to_rgb(sb["environment"]["ground_color"])
    grad = cairo.LinearGradient(0, HORIZON_Y, 0, WORLD_H + 180)
    grad.add_color_stop_rgb(0.0, *_lerp_color(ground, (0.78, 0.42, 0.20), 0.35))
    grad.add_color_stop_rgb(0.25, *ground)
    grad.add_color_stop_rgb(1.0, *_lerp_color(ground, (0.07, 0.03, 0.02), 0.72))
    ctx.rectangle(-280, HORIZON_Y, WORLD_W + 560, WORLD_H - HORIZON_Y + 220)
    ctx.set_source(grad)
    ctx.fill()

    # Warm horizon sunlight reflection on desert arena floor.
    refl = cairo.RadialGradient(960, HORIZON_Y + 20, 20, 960, HORIZON_Y + 120, 620)
    refl.add_color_stop_rgba(0.0, 1.0, 0.68, 0.32, 0.24)
    refl.add_color_stop_rgba(1.0, 1.0, 0.68, 0.32, 0.0)
    ctx.rectangle(-260, HORIZON_Y, WORLD_W + 520, 380)
    ctx.set_source(refl)
    ctx.fill()

    # Subtle perspective desert floor strata & scattered angular pebbles.
    rng = random.Random(19)
    for _ in range(52):
        x = rng.uniform(-160, WORLD_W + 160)
        y = rng.uniform(HORIZON_Y + 24, WORLD_H + 60)
        depth = (y - HORIZON_Y) / (WORLD_H - HORIZON_Y)
        ln = rng.uniform(35, 160) * (0.4 + 0.9 * depth)
        ctx.move_to(x, y)
        ctx.line_to(x + ln, y + rng.uniform(-2, 2))
        ctx.set_line_width(1.2 + 1.8 * depth)
        ctx.set_source_rgba(0.92, 0.64, 0.36, 0.11 + 0.08 * depth)
        ctx.stroke()

    for _ in range(28):
        px = rng.uniform(-120, WORLD_W + 120)
        py = rng.uniform(GROUND_Y - 120, WORLD_H + 50)
        sz = rng.uniform(5, 16)
        ctx.new_path()
        ctx.move_to(px - sz, py)
        ctx.line_to(px - sz * 0.3, py - sz * 0.55)
        ctx.line_to(px + sz * 0.8, py - sz * 0.35)
        ctx.line_to(px + sz, py + sz * 0.2)
        ctx.close_path()
        ctx.set_source_rgba(0.14, 0.07, 0.04, 0.65)
        ctx.fill()


def _draw_fissure(ctx, progress):
    """Localized deep crater & branching desert ground fissure from S03 slam."""
    if progress <= 0.0:
        return
    cx, cy = 945.0, GROUND_Y + 55.0
    p = progress

    # Impact crater depression shadow.
    ctx.save()
    ctx.translate(cx, cy)
    ctx.scale(1.0, 0.28)
    ctx.arc(0, 0, 165.0 * p, 0, 2 * math.pi)
    ctx.set_source_rgba(0.06, 0.03, 0.015, 0.78 * p)
    ctx.fill()
    ctx.restore()

    # Irregular jagged upturned stone slabs around crater rim.
    rng_rim = random.Random(55)
    for _ in range(7):
        ang = rng_rim.uniform(-math.pi * 0.92, -math.pi * 0.08)
        dist = rng_rim.uniform(85, 165) * p
        rx = cx + math.cos(ang) * dist
        ry = cy + math.sin(ang) * 28.0 * p
        w = rng_rim.uniform(16, 36) * p
        h = rng_rim.uniform(8, 19) * p
        ctx.new_path()
        ctx.move_to(rx - w, ry + 5)
        ctx.line_to(rx - w * 0.45, ry - h)
        ctx.line_to(rx + w * 0.35, ry - h * 0.7)
        ctx.line_to(rx + w, ry + 4)
        ctx.close_path()
        ctx.set_source_rgba(0.42, 0.24, 0.14, 0.92)
        ctx.fill_preserve()
        ctx.set_line_width(1.6)
        ctx.set_source_rgba(0.08, 0.04, 0.02, 0.80)
        ctx.stroke()

    # Jagged radiating chasm branches (localized ~480px span, never crossing pillars).
    rng = random.Random(42)
    branches = [
        (-1.0, 0.08, 6, 62.0),
        (1.0, -0.04, 7, 68.0),
        (-0.85, 0.32, 4, 48.0),
        (0.75, 0.28, 4, 52.0),
    ]
    for (dx_dir, dy_bias, segs, step) in branches:
        pts = [(cx, cy)]
        x, y = cx, cy
        for k in range(segs):
            frac = (k + 1) / segs
            if frac > p + 0.08:
                break
            x += dx_dir * rng.uniform(step * 0.65, step * 1.25) * min(1.0, p / max(0.2, frac))
            y += (dy_bias * step + rng.uniform(-16, 18))
            pts.append((x, y))
        if len(pts) < 2:
            continue
        # Dark chasm stroke.
        ctx.set_line_cap(cairo.LINE_CAP_ROUND)
        ctx.set_line_join(cairo.LINE_JOIN_BEVEL)
        for idx in range(len(pts) - 1):
            w = max(2.0, (14.0 - idx * 1.8) * p)
            ctx.set_line_width(w)
            ctx.move_to(*pts[idx])
            ctx.line_to(*pts[idx + 1])
            ctx.set_source_rgba(0.05, 0.02, 0.01, 0.95)
            ctx.stroke()
            # Warm dusty fracture edge highlight.
            ctx.set_line_width(max(1.0, w * 0.25))
            ctx.move_to(pts[idx][0], pts[idx][1] - w * 0.45)
            ctx.line_to(pts[idx + 1][0], pts[idx + 1][1] - w * 0.45)
            ctx.set_source_rgba(0.92, 0.56, 0.28, 0.42 * p)
            ctx.stroke()


# ---------------------------------------------------------------------------
# Ancient Stone Pillars (3D shaded sandstone with rim light & angular rubble)
# ---------------------------------------------------------------------------

def _pillar_shaft(ctx, x, top_y, bottom_y, width, color, tilt=0.0, sun_side=1):
    """Draw a 3D-shaded ancient weathered stone pillar shaft."""
    ctx.save()
    ctx.translate(x, (top_y + bottom_y) / 2.0)
    ctx.rotate(tilt)
    h = bottom_y - top_y
    hw = width / 2.0
    hh = h / 2.0

    # Main 3D horizontal shading gradient (sunset rim on sun_side).
    light_c = _lerp_color(color, (1.0, 0.66, 0.34), 0.42)
    dark_c = _lerp_color(color, (0.08, 0.04, 0.03), 0.58)
    grad = cairo.LinearGradient(-hw, 0, hw, 0)
    if sun_side > 0:
        grad.add_color_stop_rgb(0.0, *dark_c)
        grad.add_color_stop_rgb(0.55, *color)
        grad.add_color_stop_rgb(0.90, *light_c)
        grad.add_color_stop_rgb(1.0, 1.0, 0.78, 0.46)
    else:
        grad.add_color_stop_rgb(0.0, 1.0, 0.78, 0.46)
        grad.add_color_stop_rgb(0.10, *light_c)
        grad.add_color_stop_rgb(0.45, *color)
        grad.add_color_stop_rgb(1.0, *dark_c)

    # Weathered broken top + shaft outline.
    ctx.new_path()
    ctx.move_to(-hw, hh)
    ctx.line_to(-hw, -hh)
    ctx.line_to(-hw * 0.48, -hh - 22)
    ctx.line_to(hw * 0.08, -hh - 6)
    ctx.line_to(hw * 0.58, -hh - 26)
    ctx.line_to(hw, -hh - 10)
    ctx.line_to(hw, hh)
    ctx.close_path()
    ctx.set_source(grad)
    ctx.fill_preserve()
    ctx.set_line_width(3.0)
    ctx.set_source_rgba(0.09, 0.04, 0.03, 0.75)
    ctx.stroke()

    # Carved ancient horizontal masonry seams & weathered notches.
    ctx.set_line_width(2.5)
    for fy in (-hh * 0.52, -hh * 0.08, hh * 0.36):
        ctx.move_to(-hw + 4, fy)
        ctx.line_to(hw - 4, fy)
        ctx.set_source_rgba(0.06, 0.03, 0.02, 0.45)
        ctx.stroke()
        ctx.move_to(-hw + 4, fy + 2.5)
        ctx.line_to(hw - 4, fy + 2.5)
        ctx.set_source_rgba(1.0, 0.72, 0.42, 0.18)
        ctx.stroke()

    # Vertical fluting shadow lines.
    ctx.set_line_width(2.0)
    for fx in (-hw * 0.45, 0.0, hw * 0.45):
        ctx.move_to(fx, -hh + 14)
        ctx.line_to(fx, hh - 14)
        ctx.set_source_rgba(0.05, 0.02, 0.01, 0.16)
        ctx.stroke()
    ctx.restore()


def _pillar_base(ctx, x, bottom_y, width, color):
    # Stepped ancient stone plinth & ground contact shadow.
    ctx.save()
    ctx.translate(x, bottom_y)
    ctx.scale(1.0, 0.25)
    ctx.arc(0, 14, width * 0.85, 0, 2 * math.pi)
    ctx.set_source_rgba(0.05, 0.02, 0.01, 0.50)
    ctx.fill()
    ctx.restore()

    dark_c = _lerp_color(color, (0.12, 0.06, 0.04), 0.45)
    bw = width * 1.24
    ctx.rectangle(x - bw / 2, bottom_y - 26, bw, 32)
    ctx.set_source_rgb(*dark_c)
    ctx.fill_preserve()
    ctx.set_line_width(2.5)
    ctx.set_source_rgba(0.07, 0.03, 0.02, 0.75)
    ctx.stroke()


def _draw_angular_boulder(ctx, cx, cy, r, angle, color):
    ctx.save()
    ctx.translate(cx, cy)
    ctx.rotate(angle)
    pts = [
        (-r, r * 0.3), (-r * 0.75, -r * 0.65), (r * 0.15, -r * 0.9),
        (r * 0.95, -r * 0.35), (r * 0.8, r * 0.6), (-r * 0.2, r * 0.75),
    ]
    ctx.new_path()
    ctx.move_to(*pts[0])
    for pt in pts[1:]:
        ctx.line_to(*pt)
    ctx.close_path()
    grad = cairo.LinearGradient(-r, -r, r, r)
    grad.add_color_stop_rgb(0.0, *_lerp_color(color, (0.98, 0.66, 0.36), 0.35))
    grad.add_color_stop_rgb(1.0, *_lerp_color(color, (0.08, 0.04, 0.03), 0.65))
    ctx.set_source(grad)
    ctx.fill_preserve()
    ctx.set_line_width(2.2)
    ctx.set_source_rgba(0.08, 0.04, 0.02, 0.85)
    ctx.stroke()
    ctx.restore()


def _draw_pillars(ctx, sb, state):
    color = _hex_to_rgb(sb["environment"]["pillar_color"])
    # Left pillar: intact, sun shines on its right side (+1).
    _pillar_base(ctx, choreo.PILLAR_LEFT_X, GROUND_Y + 62, 134.0, color)
    _pillar_shaft(ctx, choreo.PILLAR_LEFT_X, 250.0, GROUND_Y + 46, 134.0, color, sun_side=1)

    # Right pillar: sun shines on its left side (-1).
    px = choreo.PILLAR_RIGHT_X
    pillar = state.pillar
    _pillar_base(ctx, px, GROUND_Y + 62, 146.0, color)

    if pillar == 0:
        _pillar_shaft(ctx, px, 230.0, GROUND_Y + 46, 146.0, color, sun_side=-1)
    elif pillar == 1:
        _pillar_shaft(ctx, px, 230.0, GROUND_Y + 46, 146.0, color, sun_side=-1)
        # Dramatic spiderweb cracks radiating from Red's impact point.
        rng = random.Random(11)
        ix, iy = px - 25.0, 740.0
        for _ in range(9):
            ang = rng.uniform(-math.pi * 0.9, math.pi * 0.45)
            x, y = ix, iy
            ctx.new_path()
            ctx.move_to(x, y)
            for _s in range(4):
                x += math.cos(ang + rng.uniform(-0.4, 0.4)) * rng.uniform(22, 48)
                y += math.sin(ang + rng.uniform(-0.4, 0.4)) * rng.uniform(22, 54)
                x = max(px - 70, min(px + 70, x))
                ctx.line_to(x, y)
            ctx.set_line_width(rng.uniform(3.0, 5.5))
            ctx.set_source_rgba(0.05, 0.02, 0.01, 0.95)
            ctx.stroke()
    elif 2.0 <= pillar < 3.0:
        progress = pillar - 2.0
        # Lower fractured stump stays; upper shaft shears diagonally inward!
        _pillar_shaft(ctx, px, 540.0, GROUND_Y + 46, 146.0, color, sun_side=-1)
        ctx.save()
        ctx.translate(px, 540.0)
        # Fall slightly inward-left toward arena with gravity acceleration.
        fall_ease = progress * progress
        ctx.rotate(-fall_ease * 1.25)
        ctx.translate(-fall_ease * 120.0, fall_ease * 270.0)
        _pillar_shaft(ctx, 0, -310.0, 0.0, 146.0, color, sun_side=-1)
        ctx.restore()
    else:
        # Collapsed: jagged stump + fallen monolith + angular stone boulders.
        _pillar_shaft(ctx, px, 560.0, GROUND_Y + 46, 146.0, color, sun_side=-1)
        _pillar_shaft(ctx, px - 140.0, GROUND_Y - 120.0, GROUND_Y + 190.0,
                      136.0, color, tilt=-1.28, sun_side=-1)
        rng = random.Random(23)
        for _ in range(16):
            bx = px + rng.uniform(-340, 160)
            by = GROUND_Y + 25 + rng.uniform(0, 85)
            br = rng.uniform(14, 38)
            _draw_angular_boulder(ctx, bx, by, br, rng.uniform(0, 6.28), color)


# ---------------------------------------------------------------------------
# Fighters (Combat Gods style: facing, dark ink outline, glowing eyes, scarf)
# ---------------------------------------------------------------------------

def _draw_figure(ctx, pose, x, hip_y, rot_deg, color_hex, accent_hex,
                 scale=1.0, alpha=1.0, facing=1, t=0.0, draw_details=True):
    color = _hex_to_rgb(color_hex)
    accent = _hex_to_rgb(accent_hex)
    is_yellow = color[0] > 0.85 and color[1] > 0.65

    # Ground shadow anchored to GROUND_Y (shrinks as fighter jumps higher!).
    if alpha > 0.5:
        airborne = max(0.0, GROUND_Y - hip_y)
        sh_scale = max(0.32, 1.0 - airborne / 460.0)
        ctx.save()
        ctx.translate(x, GROUND_Y + 174.0)
        ctx.scale(sh_scale, 0.24 * sh_scale)
        ctx.arc(0, 0, 96.0, 0, 2 * math.pi)
        ctx.set_source_rgba(0.04, 0.01, 0.01, 0.42 * alpha * sh_scale)
        ctx.fill()
        ctx.restore()

    ctx.save()
    ctx.translate(x, hip_y)
    ctx.rotate(math.radians(rot_deg))
    ctx.scale(facing * scale, scale)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)

    # Flowing headband / scarf tail behind the head (kinetic Combat Gods flair!).
    if draw_details and alpha > 0.45:
        hx, hy = pose["head"]
        for tail_i, (length, base_w, phase_off) in enumerate(((108.0, 9.5, 0.0), (76.0, 6.5, 1.4))):
            pts = []
            steps = 8
            for s in range(steps + 1):
                u = s / steps
                wave = math.sin(t * 11.0 - u * 4.5 + phase_off) * (14.0 * u)
                sx = hx - 16.0 - u * length
                sy = hy - 8.0 + u * (14.0 + tail_i * 12.0) + wave
                pts.append((sx, sy))
            ctx.new_path()
            ctx.move_to(*pts[0])
            for pt in pts[1:]:
                ctx.line_to(*pt)
            ctx.set_line_width(base_w)
            ctx.set_source_rgba(0.08, 0.03, 0.02, 0.85 * alpha)
            ctx.stroke_preserve()
            ctx.set_line_width(base_w * 0.62)
            ctx.set_source_rgba(*accent, 0.92 * alpha)
            ctx.stroke()

    # Tapered athletic segment widths: (joint_a, joint_b, half_w_a, half_w_b).
    tapered_segs = (
        ("hip", "neck", 10.5, 13.5),
        ("neck", "head", 7.0, 7.0),
        ("shoulder", "elbow_l", 8.5, 6.8), ("elbow_l", "hand_l", 6.8, 5.5),
        ("shoulder", "elbow_r", 8.5, 6.8), ("elbow_r", "hand_r", 6.8, 5.5),
        ("hip", "knee_l", 9.8, 7.4), ("knee_l", "foot_l", 7.4, 5.6),
        ("hip", "knee_r", 9.8, 7.4), ("knee_r", "foot_r", 7.4, 5.6),
    )

    # Pass 1: Crisp dark ink outer outline for razor-sharp silhouette contrast.
    if alpha > 0.45:
        for (a, b, wa, wb) in tapered_segs:
            _tapered_limb(ctx, pose[a], pose[b], wa + 3.4, wb + 3.4)
            ctx.set_source_rgba(0.06, 0.02, 0.02, 0.92 * alpha)
            ctx.fill()
            for j, w in ((a, wa + 3.4), (b, wb + 3.4)):
                ctx.arc(pose[j][0], pose[j][1], w, 0, 2 * math.pi)
                ctx.fill()

    # Pass 2: Main vibrant fighter body.
    for (a, b, wa, wb) in tapered_segs:
        _tapered_limb(ctx, pose[a], pose[b], wa, wb)
        ctx.set_source_rgba(*color, alpha)
        ctx.fill()
        for j, w in ((a, wa), (b, wb)):
            ctx.arc(pose[j][0], pose[j][1], w, 0, 2 * math.pi)
            ctx.fill()

    # Pass 3: Subtle sunlit rim highlight along torso & lead limbs.
    if alpha > 0.45:
        ctx.set_line_width(4.5)
        ctx.set_source_rgba(*accent, 0.72 * alpha)
        ctx.move_to(pose["hip"][0] + 4, pose["hip"][1])
        ctx.line_to(pose["neck"][0] + 5, pose["neck"][1])
        ctx.stroke()

    # Head with dark ink outline + rich color fill + rim highlight.
    hx, hy = pose["head"]
    head_r = 28.0
    if alpha > 0.45:
        ctx.arc(hx, hy, head_r + 3.8, 0, 2 * math.pi)
        ctx.set_source_rgba(0.06, 0.02, 0.02, 0.95 * alpha)
        ctx.fill()
    ctx.arc(hx, hy, head_r, 0, 2 * math.pi)
    ctx.set_source_rgba(*color, alpha)
    ctx.fill()

    # Combat Gods signature GLOWING EYES (angled fierce eye + bloom halo)!
    if draw_details and alpha > 0.45:
        ex, ey = hx + 13.0, hy - 3.0
        eye_glow_rgb = (1.0, 0.96, 0.62) if is_yellow else (1.0, 0.30, 0.18)
        eye_core_rgb = (1.0, 1.0, 0.94) if is_yellow else (1.0, 0.92, 0.72)
        glow = cairo.RadialGradient(ex, ey, 2.0, ex, ey, 28.0)
        glow.add_color_stop_rgba(0.0, *eye_glow_rgb, 0.92 * alpha)
        glow.add_color_stop_rgba(0.45, *eye_glow_rgb, 0.35 * alpha)
        glow.add_color_stop_rgba(1.0, *eye_glow_rgb, 0.0)
        ctx.arc(ex, ey, 28.0, 0, 2 * math.pi)
        ctx.set_source(glow)
        ctx.fill()

        # Fierce slanted eye slit with dark brow contrast so Yellow's eye pops sharply too.
        ctx.new_path()
        ctx.move_to(ex - 10.5, ey - 6.0)
        ctx.line_to(ex + 10.5, ey - 1.5)
        ctx.line_to(ex + 3.0, ey + 5.2)
        ctx.line_to(ex - 8.5, ey + 2.0)
        ctx.close_path()
        ctx.set_source_rgba(*eye_core_rgb, alpha)
        ctx.fill_preserve()
        ctx.set_line_width(2.2)
        ctx.set_source_rgba(0.08, 0.03, 0.01, 0.85 * alpha)
        ctx.stroke()

    ctx.restore()


# ---------------------------------------------------------------------------
# Combat VFX: Crescent Smear Arcs, Impact Starbursts, Angular Debris, Dust
# ---------------------------------------------------------------------------

def _draw_smear_arcs(ctx, state):
    """Tapered calligraphic crescent smears sweeping along punches & kicks."""
    for (sx, sy, rx, ry, a0, a1, color_hex, prog) in state.smear_arcs:
        fade = max(0.0, 1.0 - prog * prog)
        rgb = _hex_to_rgb(color_hex)
        steps = 18
        pts = []
        for i in range(steps + 1):
            u = i / steps
            ang = a0 + (a1 - a0) * u
            pts.append((sx + math.cos(ang) * rx, sy + math.sin(ang) * ry))

        def _ribbon(belly, rgba):
            left, right = [], []
            for i, (px, py) in enumerate(pts):
                dx = pts[min(steps, i + 1)][0] - pts[max(0, i - 1)][0]
                dy = pts[min(steps, i + 1)][1] - pts[max(0, i - 1)][1]
                ln = math.hypot(dx, dy) or 1.0
                nx, ny = -dy / ln, dx / ln
                hw = belly * (math.sin(math.pi * i / steps) ** 0.75) * fade
                left.append((px + nx * hw, py + ny * hw))
                right.append((px - nx * hw, py - ny * hw))
            ctx.new_path()
            ctx.move_to(*left[0])
            for pt in left[1:]:
                ctx.line_to(*pt)
            for pt in reversed(right):
                ctx.line_to(*pt)
            ctx.close_path()
            ctx.set_source_rgba(*rgba)
            ctx.fill()

        _ribbon(28.0, (0.06, 0.02, 0.02, 0.80 * fade))
        _ribbon(19.0, (*rgb, 0.88 * fade))
        _ribbon(9.0, (1.0, 0.98, 0.88, 0.92 * fade))


def _draw_impact_bursts(ctx, state, frame_index):
    """Crisp directional impact starbursts, spark needles, and shock rings."""
    for idx, (bx, by, prog, intensity, color_hex) in enumerate(state.bursts):
        fade = max(0.0, 1.0 - prog)
        rgb = _hex_to_rgb(color_hex)
        rng = random.Random(frame_index * 997 + idx * 31 + 7)

        # Expanding crisp shock ring.
        ring_r = (35.0 + 190.0 * prog) * intensity
        ctx.arc(bx, by, ring_r, 0, 2 * math.pi)
        ctx.set_line_width(max(2.0, 10.0 * fade * intensity))
        ctx.set_source_rgba(1.0, 0.96, 0.82, 0.80 * fade)
        ctx.stroke()

        # Jagged high-contrast impact starburst core (first 55% of burst).
        if prog < 0.55:
            sf = 1.0 - prog / 0.55
            spikes = 14
            ctx.new_path()
            for i in range(spikes * 2):
                ang = (math.pi * i / spikes) + rng.uniform(-0.08, 0.08)
                r = (rng.uniform(75, 165) if i % 2 == 0 else rng.uniform(18, 42)) * intensity * (0.6 + 0.5 * sf)
                px, py = bx + math.cos(ang) * r, by + math.sin(ang) * r
                if i == 0:
                    ctx.move_to(px, py)
                else:
                    ctx.line_to(px, py)
            ctx.close_path()
            ctx.set_source_rgba(*rgb, 0.92 * sf)
            ctx.fill_preserve()
            ctx.set_line_width(3.0)
            ctx.set_source_rgba(0.06, 0.02, 0.01, 0.85 * sf)
            ctx.stroke()

            # Hot white center star.
            ctx.arc(bx, by, 22.0 * intensity * sf, 0, 2 * math.pi)
            ctx.set_source_rgba(1.0, 1.0, 0.96, 0.95 * sf)
            ctx.fill()

        # Radiating sharp spark streaks flying outward.
        for _ in range(int(16 * intensity)):
            ang = rng.uniform(0, 2 * math.pi)
            r0 = (25.0 + 140.0 * prog + rng.uniform(0, 45)) * intensity
            r1 = r0 + rng.uniform(35, 95) * fade * intensity
            ctx.move_to(bx + math.cos(ang) * r0, by + math.sin(ang) * r0)
            ctx.line_to(bx + math.cos(ang) * r1, by + math.sin(ang) * r1)
            ctx.set_line_width(rng.uniform(2.5, 5.5) * fade)
            ctx.set_source_rgba(1.0, 0.94, 0.72, 0.90 * fade)
            ctx.stroke()


def _impact_events():
    """Global (time, x, y, count) of angular rock-debris eruptions."""
    return [
        (14.0 + 8.0, 945.0, GROUND_Y + 40, 34),    # S03 ground slam
        (24.0 + 6.0, 1215.0, GROUND_Y - 120, 18),  # S04 roundhouse connect
        (24.0 + 8.5, 1645.0, GROUND_Y - 80, 36),   # S04 red hits pillar
        (35.0 + 3.0, 1670.0, 540.0, 42),           # S05 pillar shears
        (35.0 + 7.6, 1580.0, GROUND_Y + 20, 30),   # S05 pillar hits floor
        (47.0 + 7.0, 1315.0, GROUND_Y - 220, 22),  # S06 mid-air clash
        (64.0 + 1.0, 1320.0, GROUND_Y - 100, 28),  # S07 cross-counter
    ]


def _draw_rock_chips(ctx, t):
    for (t0, ox, oy, count) in _impact_events():
        dt = t - t0
        if dt < 0.0 or dt > 1.05:
            continue
        rng = random.Random(int(t0 * 100) + 5)
        alpha = max(0.0, 1.0 - dt / 1.05)
        for _ in range(count):
            ang = rng.uniform(-math.pi * 0.92, -math.pi * 0.08)
            speed = rng.uniform(280, 1020)
            vx, vy = math.cos(ang) * speed, math.sin(ang) * speed
            x = ox + vx * dt
            y = oy + vy * dt + 0.5 * 1480.0 * dt * dt
            if y > WORLD_H + 60:
                continue
            r = rng.uniform(5.0, 16.0)
            spin = rng.uniform(-10.0, 10.0) * dt
            ctx.save()
            ctx.translate(x, y)
            ctx.rotate(spin)
            ctx.new_path()
            ctx.move_to(-r, -r * 0.3)
            ctx.line_to(0, -r * 0.85)
            ctx.line_to(r * 0.9, r * 0.2)
            ctx.line_to(-r * 0.2, r * 0.7)
            ctx.close_path()
            ctx.set_source_rgba(0.38, 0.23, 0.14, 0.92 * alpha)
            ctx.fill_preserve()
            ctx.set_line_width(1.6)
            ctx.set_source_rgba(0.08, 0.04, 0.02, 0.85 * alpha)
            ctx.stroke()
            ctx.restore()


def _dust_count(level):
    return (38, 72, 120, 190)[level]


def _draw_dust(ctx, state, frame_index):
    """Smoothly flowing continuous desert wind streaks + billowing dust clouds."""
    level = state.dust
    n = _dust_count(level)
    t = state.t
    # Continuous deterministic streaks (never flicker like TV static!).
    rng = random.Random(9001)
    for i in range(n):
        x0 = rng.uniform(0, WORLD_W + 300)
        y0 = rng.uniform(HORIZON_Y - 100, WORLD_H)
        speed = rng.uniform(420.0, 1180.0) * (1.0 + 0.35 * level)
        length = rng.uniform(55.0, 210.0) * (1.0 + 0.25 * level)
        w = rng.uniform(1.5, 3.8)
        a = rng.uniform(0.10, 0.28)
        x = (x0 - speed * t) % (WORLD_W + 320.0) - 160.0
        y = y0 + math.sin(t * 2.5 + i) * 6.0
        ctx.move_to(x, y)
        ctx.line_to(x + length, y - 4.0)
        ctx.set_line_width(w)
        ctx.set_source_rgba(0.92, 0.68, 0.42, a)
        ctx.stroke()

    # Billowing warm dust clouds during heavy/extreme action (S05 collapse, S03/S04/S06).
    if level >= 2:
        puffs = 12 if level == 2 else 26
        puff_alpha = 0.14 if level == 2 else 0.28
        rng_p = random.Random(404)
        for i in range(puffs):
            px0 = rng_p.uniform(100, WORLD_W + 200)
            py = rng_p.uniform(GROUND_Y - 120, WORLD_H + 60)
            pr = rng_p.uniform(110, 260)
            spd = rng_p.uniform(60, 190)
            px = (px0 - spd * t) % (WORLD_W + 520) - 260
            g = cairo.RadialGradient(px, py, pr * 0.1, px, py, pr)
            g.add_color_stop_rgba(0.0, 0.78, 0.56, 0.36, puff_alpha)
            g.add_color_stop_rgba(1.0, 0.78, 0.56, 0.36, 0.0)
            ctx.arc(px, py, pr, 0, 2 * math.pi)
            ctx.set_source(g)
            ctx.fill()


def _draw_shockwave(ctx, progress):
    if progress is None:
        return
    cx, cy = 1320.0, GROUND_Y - 100.0
    radius = 65 + progress * 980
    alpha = max(0.0, 1.0 - progress)
    ctx.arc(cx, cy, radius, 0, 2 * math.pi)
    ctx.set_line_width(16 * (1.0 - progress) + 2)
    ctx.set_source_rgba(1.0, 0.94, 0.76, 0.80 * alpha)
    ctx.stroke()
    ctx.arc(cx, cy, radius * 0.58, 0, 2 * math.pi)
    ctx.set_line_width(6)
    ctx.set_source_rgba(1.0, 0.86, 0.54, 0.55 * alpha)
    ctx.stroke()


def _draw_vignette(ctx):
    """Subtle dark cinema corner vignette to focus eye on the fighters."""
    vig = cairo.RadialGradient(WORLD_W * 0.5, WORLD_H * 0.5, WORLD_W * 0.36,
                               WORLD_W * 0.5, WORLD_H * 0.5, WORLD_W * 0.72)
    vig.add_color_stop_rgba(0.0, 0.0, 0.0, 0.0, 0.0)
    vig.add_color_stop_rgba(1.0, 0.04, 0.01, 0.02, 0.42)
    ctx.rectangle(0, 0, WORLD_W, WORLD_H)
    ctx.set_source(vig)
    ctx.fill()


# ---------------------------------------------------------------------------
# Frame entry point
# ---------------------------------------------------------------------------

def draw_frame(ctx, sb, state, width, height, frame_index, overlays=None):
    """Draw one frame. ``ctx`` is a cairo context for a width x height surface."""
    scale = width / WORLD_W
    ctx.save()
    ctx.scale(scale, scale)

    # Camera shake + zoom/pan.
    rng = random.Random(frame_index * 104729 + 3)
    sh_x = rng.uniform(-1, 1) * state.shake * 18.0
    sh_y = rng.uniform(-1, 1) * state.shake * 14.0
    cx, cy = WORLD_W / 2.0, WORLD_H * 0.62

    # Layer 1: Sky & Sun (gentle parallax).
    ctx.save()
    sky_zoom = 1.0 + (state.zoom - 1.0) * 0.30
    ctx.translate(cx, cy)
    ctx.scale(sky_zoom, sky_zoom)
    ctx.translate(-cx + state.pan_x * 0.25 + sh_x * 0.3,
                  -cy + state.pan_y * 0.25 + sh_y * 0.3)
    _draw_sky(ctx, sb, state.t)
    ctx.restore()

    # Layer 2: Distant mesas (mid parallax).
    ctx.save()
    mesa_zoom = 1.0 + (state.zoom - 1.0) * 0.55
    ctx.translate(cx, cy)
    ctx.scale(mesa_zoom, mesa_zoom)
    ctx.translate(-cx + state.pan_x * 0.50 + sh_x * 0.55,
                  -cy + state.pan_y * 0.50 + sh_y * 0.55)
    _draw_distant_mesas(ctx)
    ctx.restore()

    # Layer 3: Full World Space (Ground, Fissure, Pillars, Fighters, VFX)
    # ALL share the exact same camera transform so fighters never slip off!
    ctx.save()
    ctx.translate(cx, cy)
    ctx.scale(state.zoom, state.zoom)
    ctx.translate(-cx - state.pan_x * 0.65 + sh_x,
                  -cy - state.pan_y * 0.65 + sh_y)

    _draw_ground(ctx, sb)
    _draw_fissure(ctx, state.fissure)
    _draw_pillars(ctx, sb, state)

    chars = sb["characters"]
    y_col = chars["yellow"]["color_hex"]
    r_col = chars["red"]["color_hex"]

    # Smear afterimages (behind live fighters, matching each fighter's facing).
    for (g_pose, g_x, g_y, g_rot, g_alpha, g_color, g_accent) in state.ghosts:
        g_face = state.yellow_facing if g_color == y_col else state.red_facing
        _draw_figure(ctx, g_pose, g_x, g_y, g_rot, g_color, g_accent,
                     alpha=g_alpha, facing=g_face, t=state.t, draw_details=False)

    # Crescent motion smears.
    _draw_smear_arcs(ctx, state)

    # Live fighters (Yellow & Red facing each other with glowing eyes!).
    _draw_figure(ctx, state.yellow_pose, state.yellow_x, state.yellow_y,
                 state.yellow_rot, y_col, chars["yellow"]["accent_hex"],
                 facing=state.yellow_facing, t=state.t)
    _draw_figure(ctx, state.red_pose, state.red_x, state.red_y,
                 state.red_rot, r_col, chars["red"]["accent_hex"],
                 facing=state.red_facing, t=state.t)

    _draw_rock_chips(ctx, state.t)
    _draw_impact_bursts(ctx, state, frame_index)
    _draw_shockwave(ctx, state.shockwave)
    ctx.restore()

    # Layer 4: Flowing desert wind & billowing dust clouds.
    _draw_dust(ctx, state, frame_index)
    _draw_vignette(ctx)

    # Layer 5: Hand-drawn PNG RGBA overlay (e.g. S07 sakuga clash).
    replace_flash = _draw_overlay(ctx, overlays, frame_index)

    # Layer 6: Crisp high-contrast B&W sakuga flash on major hits (replaces
    # washed-out milky white rectangle!).
    if state.bw_invert and not replace_flash:
        ctx.save()
        ctx.rectangle(0, 0, WORLD_W, WORLD_H)
        ctx.set_source_rgba(0.04, 0.02, 0.03, 0.72)
        ctx.fill()
        # Re-draw crisp white-hot impact starbursts on top of dark flash!
        ctx.translate(cx, cy)
        ctx.scale(state.zoom, state.zoom)
        ctx.translate(-cx - state.pan_x * 0.65 + sh_x,
                      -cy - state.pan_y * 0.65 + sh_y)
        _draw_impact_bursts(ctx, state, frame_index)
        ctx.restore()
    elif state.flash > 0.0 and not replace_flash:
        # S07 cross-counter fallback flash stays bright when no replace_flash overlay is active;
        # other shots use a crisp warm rim flash so they never wash out like fog.
        flash_alpha = 0.72 * state.flash if state.shot == "S07" else 0.22 * state.flash
        ctx.rectangle(0, 0, WORLD_W, WORLD_H)
        ctx.set_source_rgba(1.0, 0.96, 0.86, flash_alpha)
        ctx.fill()

    # Layer 7: Fade to black + dramatic title card.
    if state.fade > 0.0:
        ctx.rectangle(0, 0, WORLD_W, WORLD_H)
        ctx.set_source_rgba(0, 0, 0, state.fade)
        ctx.fill()
    if state.title > 0.0:
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL,
                             cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(64)
        text = "TO BE CONTINUED..."
        ext = ctx.text_extents(text)
        tx = (WORLD_W - ext.width) / 2.0
        ty = (WORLD_H + ext.height) / 2.0
        # Subtle golden glow behind title text.
        ctx.move_to(tx + 3, ty + 3)
        ctx.set_source_rgba(0.95, 0.55, 0.20, 0.45 * state.title)
        ctx.show_text(text)
        ctx.move_to(tx, ty)
        ctx.set_source_rgba(1.0, 0.97, 0.90, state.title)
        ctx.show_text(text)

    ctx.restore()
