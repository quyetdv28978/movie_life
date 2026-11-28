"""Procedural hand-drawn ink FX overlay generator (Jhanzou / Combat Gods style).

Generates deterministic 1920x1080 PNG RGBA overlay sequences and a matching
``manifest.json`` for the Ngay Que Dai Chien pilot engine. Uses variable-width
tapered brush ribbons, organic hand-tremor jitter, negative/positive B&W impact
frames, forked ink lightning, and broken calligraphic shockwave rings — never
flat uniform geometry.

CLI usage:
    python3 -m engine.handdrawn_fx --shot S07 --out-dir overlays/S07 --seed 2026
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random

import cairo

WORLD_W = 1920
WORLD_H = 1080

# S07 cross-counter timeline (fps=30, 64.0s..69.5s -> frames 1920..2085).
# Impact occurs at t=65.0s (frame 1950) with 6 hit-stop frames (1950..1955).
S07_IMPACT_CX = 1320.0
S07_IMPACT_CY = 840.0
S07_SMEAR_FRAMES = (1946, 1947, 1948, 1949)
S07_IMPACT_FRAMES = (1950, 1951, 1952, 1953, 1954, 1955)
S07_SHOCKWAVE_FRAMES = (1956, 1957, 1958, 1959, 1960, 1961, 1962, 1963)
DEFAULT_SEED = 2026


# ---------------------------------------------------------------------------
# Hand-drawn brush primitives
# ---------------------------------------------------------------------------

def _tapered_ribbon(ctx, points, half_widths, rng=None, jitter=0.0):
    """Fill a variable-width organic brush stroke along ``points``."""
    n = len(points)
    if n < 2:
        return
    left = []
    right = []
    for i, (px, py) in enumerate(points):
        if i == 0:
            dx, dy = points[1][0] - px, points[1][1] - py
        elif i == n - 1:
            dx, dy = px - points[i - 1][0], py - points[i - 1][1]
        else:
            dx = points[i + 1][0] - points[i - 1][0]
            dy = points[i + 1][1] - points[i - 1][1]
        ln = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / ln, dx / ln
        hw = max(0.0, half_widths[i])
        if rng is not None and jitter > 0.0 and 0 < i < n - 1:
            jl = rng.uniform(-jitter, jitter)
            jr = rng.uniform(-jitter, jitter)
        else:
            jl = jr = 0.0
        left.append((px + nx * (hw + jl), py + ny * (hw + jl)))
        right.append((px - nx * (hw + jr), py - ny * (hw + jr)))

    ctx.new_path()
    ctx.move_to(*left[0])
    for pt in left[1:]:
        ctx.line_to(*pt)
    for pt in reversed(right):
        ctx.line_to(*pt)
    ctx.close_path()
    ctx.fill()


def _arc_points(cx, cy, rx, ry, a0, a1, steps, rng, wobble=0.0):
    pts = []
    for i in range(steps + 1):
        u = i / steps
        ang = a0 + (a1 - a0) * u
        w = rng.uniform(-wobble, wobble) if wobble > 0.0 and 0 < i < steps else 0.0
        pts.append((cx + math.cos(ang) * (rx + w), cy + math.sin(ang) * (ry + w)))
    return pts


def _draw_ink_splatter(ctx, cx, cy, radius_min, radius_max, count, rgba, rng,
                       angle_range=(0.0, 2.0 * math.pi)):
    """Organic stretched ink droplets and micro-flecks."""
    ctx.set_source_rgba(*rgba)
    for _ in range(count):
        ang = rng.uniform(*angle_range)
        dist = rng.uniform(radius_min, radius_max)
        x = cx + math.cos(ang) * dist
        y = cy + math.sin(ang) * dist
        rx = rng.uniform(3.0, 14.0)
        ry = rx * rng.uniform(0.25, 0.75)
        ctx.save()
        ctx.translate(x, y)
        ctx.rotate(ang + rng.uniform(-0.35, 0.35))
        ctx.scale(1.0, ry / rx)
        ctx.arc(0, 0, rx, 0, 2.0 * math.pi)
        ctx.fill()
        ctx.restore()


def _draw_lightning_branch(ctx, x0, y0, ang, length, width, depth, rgba, rng):
    """Forked jagged ink-lightning / crack line with tapered thickness."""
    segs = rng.randint(5, 8)
    pts = [(x0, y0)]
    x, y = x0, y0
    step_len = length / segs
    for i in range(segs):
        a = ang + rng.uniform(-0.55, 0.55)
        x += math.cos(a) * step_len * rng.uniform(0.75, 1.25)
        y += math.sin(a) * step_len * rng.uniform(0.75, 1.25)
        pts.append((x, y))
        if depth > 0 and 1 <= i <= segs - 2 and rng.random() < 0.48:
            fork_ang = a + rng.choice((-1.0, 1.0)) * rng.uniform(0.35, 0.95)
            _draw_lightning_branch(
                ctx, x, y, fork_ang, length * rng.uniform(0.35, 0.6),
                width * 0.55, depth - 1, rgba, rng)
    widths = [width * (1.0 - (i / segs) * 0.88) for i in range(len(pts))]
    ctx.set_source_rgba(*rgba)
    _tapered_ribbon(ctx, pts, widths, rng=rng, jitter=width * 0.15)


# ---------------------------------------------------------------------------
# S07 keyframe renderers
# ---------------------------------------------------------------------------

def _draw_s07_smear(ctx, step, total, rng):
    """Crescent punch smears converging from Yellow (left) and Red (right)."""
    p = (step + 1) / total  # 0.25 -> 1.0 approaching impact
    cx, cy = S07_IMPACT_CX, S07_IMPACT_CY

    # Two converging crescent punch arcs: Yellow (left->center) & Red (right->center).
    arcs = [
        # (center_x, center_y, rx, ry, a0, a1, core_rgba, ink_rgba)
        (cx - 190 * (1.15 - p), cy + 15, 220 + 90 * p, 165 + 45 * p,
         -1.35 + 0.35 * p, 0.75 + 0.25 * p,
         (1.0, 0.94, 0.62, 0.78 + 0.16 * p), (0.10, 0.05, 0.02, 0.92)),
        (cx + 190 * (1.15 - p), cy - 10, 220 + 90 * p, 165 + 45 * p,
         math.pi - 0.75 - 0.25 * p, math.pi + 1.35 - 0.35 * p,
         (1.0, 0.42, 0.32, 0.78 + 0.16 * p), (0.10, 0.03, 0.03, 0.92)),
    ]

    for (ax, ay, rx, ry, a0, a1, core_rgba, ink_rgba) in arcs:
        steps = 22
        pts = _arc_points(ax, ay, rx, ry, a0, a1, steps, rng, wobble=7.5)
        belly = 24.0 + 28.0 * p
        # Dark outer sumi-e ink envelope.
        outer_w = [belly * (math.sin(math.pi * i / steps) ** 0.75) + 4.0
                   for i in range(steps + 1)]
        ctx.set_source_rgba(*ink_rgba)
        _tapered_ribbon(ctx, pts, outer_w, rng=rng, jitter=4.5)
        # Bright inner smear core.
        inner_w = [max(0.0, w * 0.68 - 2.0) for w in outer_w]
        ctx.set_source_rgba(*core_rgba)
        _tapered_ribbon(ctx, pts, inner_w, rng=rng, jitter=2.5)
        # Razor-sharp dry-brush bristle trails offset slightly behind.
        for b in range(3):
            b_pts = _arc_points(
                ax, ay, rx - 18 - b * 16, ry - 12 - b * 10,
                a0 + rng.uniform(0.05, 0.25), a1 - rng.uniform(0.05, 0.25),
                14, rng, wobble=9.0)
            b_w = [(6.5 - b * 1.4) * math.sin(math.pi * i / 14)
                   for i in range(15)]
            ctx.set_source_rgba(*ink_rgba[:3], 0.55 - b * 0.12)
            _tapered_ribbon(ctx, b_pts, b_w, rng=rng, jitter=2.0)

    # Converging tension speed-needles right before fist contact.
    for _ in range(18 + step * 6):
        ang = rng.uniform(0, 2.0 * math.pi)
        r_in = rng.uniform(90, 260) * (1.2 - 0.5 * p)
        r_out = r_in + rng.uniform(140, 380)
        pts = [
            (cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in),
            (cx + math.cos(ang) * ((r_in + r_out) * 0.5) + rng.uniform(-6, 6),
             cy + math.sin(ang) * ((r_in + r_out) * 0.5) + rng.uniform(-6, 6)),
            (cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out),
        ]
        ctx.set_source_rgba(0.08, 0.04, 0.03, 0.65)
        _tapered_ribbon(ctx, pts, [1.0, rng.uniform(3.0, 6.5), 0.5])


def _draw_s07_impact(ctx, step, total, rng):
    """High-contrast B&W negative/positive sakuga impact frame (replace_flash)."""
    inverted = (step % 2 == 0)  # Even: black bg + white ink; Odd: white bg + black ink
    bg = (0.03, 0.03, 0.04, 1.0) if inverted else (0.97, 0.96, 0.93, 1.0)
    fg = (0.98, 0.98, 0.96, 1.0) if inverted else (0.04, 0.03, 0.04, 1.0)
    accent = (0.98, 0.85, 0.35, 0.95) if step in (2, 3) else fg

    cx, cy = S07_IMPACT_CX + rng.uniform(-14, 14), S07_IMPACT_CY + rng.uniform(-10, 10)

    # Full-frame high-contrast impact canvas.
    ctx.set_source_rgba(*bg)
    ctx.rectangle(0, 0, WORLD_W, WORLD_H)
    ctx.fill()

    # Radial converging variable-width speedlines (thick at screen edge, needle near core).
    n_rays = 76
    for i in range(n_rays):
        ang = (2.0 * math.pi * i / n_rays) + rng.uniform(-0.045, 0.045)
        r_in = rng.uniform(95, 340)
        r_out = 1550.0 + rng.uniform(0, 300)
        mid_r = (r_in + r_out) * 0.45
        pts = [
            (cx + math.cos(ang) * r_in, cy + math.sin(ang) * r_in),
            (cx + math.cos(ang + rng.uniform(-0.008, 0.008)) * mid_r,
             cy + math.sin(ang + rng.uniform(-0.008, 0.008)) * mid_r),
            (cx + math.cos(ang) * r_out, cy + math.sin(ang) * r_out),
        ]
        edge_w = rng.uniform(4.0, 26.0)
        ctx.set_source_rgba(*fg)
        _tapered_ribbon(ctx, pts, [0.5, edge_w * 0.42, edge_w], rng=rng, jitter=2.0)

    # Jagged asymmetrical impact star burst at the fist clash core.
    spikes = 22
    star_pts = []
    for i in range(spikes * 2):
        ang = (math.pi * i / spikes) + rng.uniform(-0.06, 0.06)
        r = (rng.uniform(220, 440) if i % 2 == 0 else rng.uniform(55, 130))
        star_pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    ctx.new_path()
    ctx.move_to(*star_pts[0])
    for pt in star_pts[1:]:
        ctx.line_to(*pt)
    ctx.close_path()
    ctx.set_source_rgba(*fg)
    ctx.fill()

    # Inner negative core tear for maximum visual punch.
    inner_pts = []
    for i in range(16):
        ang = (2.0 * math.pi * i / 16) + rng.uniform(-0.08, 0.08)
        r = rng.uniform(35, 95) if i % 2 == 0 else rng.uniform(18, 45)
        inner_pts.append((cx + math.cos(ang) * r, cy + math.sin(ang) * r))
    ctx.new_path()
    ctx.move_to(*inner_pts[0])
    for pt in inner_pts[1:]:
        ctx.line_to(*pt)
    ctx.close_path()
    ctx.set_source_rgba(*bg)
    ctx.fill()

    # Forked lightning / ink-fracture cracks radiating from impact point.
    for _ in range(10):
        ang = rng.uniform(0, 2.0 * math.pi)
        _draw_lightning_branch(
            ctx, cx + math.cos(ang) * 45, cy + math.sin(ang) * 45,
            ang, rng.uniform(360, 760), rng.uniform(7.0, 14.0),
            depth=2, rgba=accent, rng=rng)

    # Gritty ink splatter flecks around the clash.
    _draw_ink_splatter(ctx, cx, cy, 120, 620, 55, fg, rng)


def _draw_s07_shockwave(ctx, step, total, rng):
    """Expanding broken ink shockwave rings + flying ink debris & skid dust."""
    p = step / max(1, total - 1)  # 0.0 -> 1.0
    fade = max(0.08, 1.0 - 0.82 * p)
    cx, cy = S07_IMPACT_CX, S07_IMPACT_CY

    # Primary & secondary broken calligraphic shockwave arcs (non-uniform rings).
    for ring_idx, (r_base, r_span, thick, ink) in enumerate((
        (190.0, 740.0, 24.0, (0.06, 0.04, 0.03, 0.88 * fade)),
        (120.0, 480.0, 14.0, (0.98, 0.92, 0.72, 0.78 * fade)),
    )):
        rx = r_base + p * r_span
        ry = rx * 0.78  # slightly compressed perspective ellipse
        n_arcs = 5 + ring_idx * 2
        for k in range(n_arcs):
            a0 = (2.0 * math.pi * k / n_arcs) + rng.uniform(-0.18, 0.18) + p * 0.35
            a1 = a0 + rng.uniform(0.55, 1.05)
            pts = _arc_points(cx, cy, rx, ry, a0, a1, 16, rng, wobble=12.0 + 10.0 * p)
            w_max = thick * (1.0 - 0.55 * p) * rng.uniform(0.75, 1.25)
            widths = [w_max * (math.sin(math.pi * i / 16) ** 0.7) for i in range(17)]
            ctx.set_source_rgba(*ink)
            _tapered_ribbon(ctx, pts, widths, rng=rng, jitter=3.5)

    # Directional flying ink shards & debris chunks outward from center.
    _draw_ink_splatter(
        ctx, cx, cy, 140 + 280 * p, 360 + 560 * p,
        int(42 * (1.0 - 0.45 * p)), (0.08, 0.05, 0.03, 0.82 * fade), rng)
    _draw_ink_splatter(
        ctx, cx, cy, 110 + 220 * p, 290 + 440 * p,
        int(20 * (1.0 - 0.4 * p)), (0.96, 0.84, 0.56, 0.65 * fade), rng)

    # Sketchy skid-dust ink plumes under Yellow (sliding left) and Red (sliding right).
    left_x = 1280.0 - 110.0 * p
    right_x = 1360.0 + 110.0 * p
    for (fx, direction) in ((left_x, -1.0), (right_x, 1.0)):
        for j in range(4):
            ox = fx + direction * (25.0 + j * 38.0 * (0.5 + p))
            oy = 895.0 - j * 14.0 + rng.uniform(-12, 12)
            a0 = 0.2 if direction > 0 else math.pi - 1.4
            a1 = a0 + rng.uniform(1.1, 1.8)
            pts = _arc_points(ox, oy, 36 + j * 14, 24 + j * 9, a0, a1, 10, rng, wobble=5.0)
            widths = [(9.0 - j * 1.4) * math.sin(math.pi * i / 10) for i in range(11)]
            ctx.set_source_rgba(0.12, 0.07, 0.04, 0.68 * fade)
            _tapered_ribbon(ctx, pts, widths, rng=rng, jitter=2.0)


# ---------------------------------------------------------------------------
# Manifest & generator API
# ---------------------------------------------------------------------------

def build_s07_manifest(seed: int = DEFAULT_SEED,
                       width: int = WORLD_W,
                       height: int = WORLD_H) -> dict:
    """Return the deterministic manifest dictionary for Shot S07 overlays."""
    frames: dict[str, dict] = {}
    for f in S07_SMEAR_FRAMES:
        frames[str(f)] = {
            "file": f"frame_{f:05d}.png",
            "kind": "smear",
            "replace_flash": False,
        }
    for f in S07_IMPACT_FRAMES:
        frames[str(f)] = {
            "file": f"frame_{f:05d}.png",
            "kind": "impact",
            "replace_flash": True,
        }
    for f in S07_SHOCKWAVE_FRAMES:
        frames[str(f)] = {
            "file": f"frame_{f:05d}.png",
            "kind": "shockwave",
            "replace_flash": False,
        }
    return {
        "shot_id": "S07",
        "fps": 30,
        "width": width,
        "height": height,
        "start_frame": 1920,
        "end_frame": 2085,
        "frame_indexing": "absolute",
        "default_replace_flash": False,
        "generator": "engine.handdrawn_fx",
        "seed": seed,
        "frames": frames,
    }


def _render_s07_frame(frame_index: int, kind: str, step: int, total: int,
                      width: int, height: int, seed: int) -> cairo.ImageSurface:
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surf)
    if width != WORLD_W or height != WORLD_H:
        ctx.scale(width / WORLD_W, height / WORLD_H)
    rng = random.Random(seed * 10007 + frame_index)
    if kind == "smear":
        _draw_s07_smear(ctx, step, total, rng)
    elif kind == "impact":
        _draw_s07_impact(ctx, step, total, rng)
    elif kind == "shockwave":
        _draw_s07_shockwave(ctx, step, total, rng)
    else:
        raise ValueError(f"unknown overlay kind: {kind}")
    return surf


def generate_s07_overlays(out_dir: str | os.PathLike[str],
                          width: int = WORLD_W,
                          height: int = WORLD_H,
                          seed: int = DEFAULT_SEED) -> dict:
    """Generate all S07 hand-drawn PNG RGBA overlays + manifest.json in ``out_dir``."""
    out_path = os.fspath(out_dir)
    os.makedirs(out_path, exist_ok=True)
    manifest = build_s07_manifest(seed=seed, width=width, height=height)

    groups = (
        ("smear", S07_SMEAR_FRAMES),
        ("impact", S07_IMPACT_FRAMES),
        ("shockwave", S07_SHOCKWAVE_FRAMES),
    )
    for kind, frame_list in groups:
        total = len(frame_list)
        for step, frame_idx in enumerate(frame_list):
            surf = _render_s07_frame(frame_idx, kind, step, total, width, height, seed)
            png_path = os.path.join(out_path, f"frame_{frame_idx:05d}.png")
            surf.write_to_png(png_path)

    manifest_path = os.path.join(out_path, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)
        fh.write("\n")
    return manifest


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Generate deterministic hand-drawn PNG RGBA overlays")
    ap.add_argument("--shot", default="S07", choices=["S07"],
                    help="Shot ID to generate overlays for")
    ap.add_argument("--out-dir", required=True,
                    help="Output directory for PNGs and manifest.json")
    ap.add_argument("--width", type=int, default=WORLD_W)
    ap.add_argument("--height", type=int, default=WORLD_H)
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = ap.parse_args(argv)

    manifest = generate_s07_overlays(
        args.out_dir, width=args.width, height=args.height, seed=args.seed)
    print(f"generated {len(manifest['frames'])} {args.shot} overlays "
          f"({args.width}x{args.height}, seed={args.seed}) -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
