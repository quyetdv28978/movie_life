"""Standardized channel branding (Intro / Outro cards + timing helpers) for movie_life.

Supports active channels:
- ``dau_vet_xua`` (Dấu Vết Xưa — Vietnamese)
- ``the_nameless_dead`` (The Nameless Dead — English)
- ``the_origin_plate`` (The Origin Plate — English food history, multi-platform)

Drop official channel logo PNGs into:
- ``assets/branding/dau_vet_xua/dau_vet_xua_logo_1000x1000.png`` (or ``logo.png``)
- ``assets/branding/the_nameless_dead/logo.png`` (or any PNG/JPG/WEBP in that folder)
- ``assets/branding/the_origin_plate/logo.png`` (or any PNG/JPG/WEBP in that folder)
"""

from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BRANDING_DIR = REPO_ROOT / "assets" / "branding"
DEFAULT_INTRO_SEC = 4.0
DEFAULT_OUTRO_SEC = 12.0
INTRO_ZOOM_RANGE: tuple[float, float] = (1.0, 1.04)
OUTRO_ZOOM_RANGE: tuple[float, float] = (1.045, 1.0)
DEFAULT_FADE_IN_SEC = 0.6
DEFAULT_FADE_OUT_SEC = 0.8
DEFAULT_CROSSFADE_SEC = 0.6
IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp")


@dataclass(frozen=True)
class ChannelProfile:
    key: str
    display_name: str
    tagline: str
    language: str
    logo_dir: str
    preferred_logos: tuple[str, ...]
    bg_color: tuple[int, int, int]
    card_color: tuple[int, int, int]
    accent_color: tuple[int, int, int]
    secondary_accent: tuple[int, int, int]
    text_color: tuple[int, int, int]
    muted_color: tuple[int, int, int]
    subscribe_heading: str
    subscribe_button: str
    subscribe_note: str
    next_label: str
    next_placeholder: str
    end_thanks: str


CHANNEL_PROFILES: dict[str, ChannelProfile] = {
    "dau_vet_xua": ChannelProfile(
        key="dau_vet_xua",
        display_name="DẤU VẾT XƯA",
        tagline="ÁN XƯA · HỒ SƠ LẠNH · DARK HISTORY",
        language="vi",
        logo_dir="dau_vet_xua",
        preferred_logos=(
            "dau_vet_xua_logo_1000x1000.png",
            "logo.png",
            "avatar.png",
            "dau_vet_xua_logo_van_tay_1000x1000.png",
        ),
        bg_color=(14, 13, 12),
        card_color=(24, 22, 20),
        accent_color=(212, 168, 87),
        secondary_accent=(156, 46, 42),
        text_color=(245, 240, 230),
        muted_color=(182, 174, 160),
        subscribe_heading="ĐĂNG KÝ KÊNH",
        subscribe_button="ĐĂNG KÝ KÊNH",
        subscribe_note="Bấm Đăng ký & Chuông thông báo để không bỏ lỡ hồ sơ mới",
        next_label="TẬP TIẾP THEO",
        next_placeholder="Xem tập tiếp theo tại đây",
        end_thanks="Cảm ơn bạn đã lắng nghe cùng Dấu Vết Xưa",
    ),
    "the_nameless_dead": ChannelProfile(
        key="the_nameless_dead",
        display_name="THE NAMELESS DEAD",
        tagline="REAL RECORDS · UNSOLVED HISTORY",
        language="en",
        logo_dir="the_nameless_dead",
        preferred_logos=(
            "logo.png",
            "avatar.png",
            "the_nameless_dead_logo.png",
            "nameless_dead_logo.png",
            "wax_seal_logo.png",
        ),
        bg_color=(11, 12, 16),
        card_color=(20, 22, 29),
        accent_color=(201, 162, 77),
        secondary_accent=(132, 30, 38),
        text_color=(243, 239, 230),
        muted_color=(168, 171, 180),
        subscribe_heading="SUBSCRIBE",
        subscribe_button="SUBSCRIBE",
        subscribe_note="Subscribe & ring the bell for weekly archival investigations",
        next_label="UP NEXT",
        next_placeholder="Watch the next case file here",
        end_thanks="Thank you for watching The Nameless Dead",
    ),
    "the_origin_plate": ChannelProfile(
        key="the_origin_plate",
        display_name="THE ORIGIN PLATE",
        tagline="FOOD HISTORY · ORIGIN STORIES",
        language="en",
        logo_dir="the_origin_plate",
        preferred_logos=(
            "logo.png",
            "avatar.png",
            "the_origin_plate_logo.png",
            "origin_plate_logo.png",
        ),
        bg_color=(18, 13, 10),
        card_color=(30, 22, 17),
        accent_color=(224, 165, 76),
        secondary_accent=(166, 62, 38),
        text_color=(248, 242, 232),
        muted_color=(190, 176, 158),
        subscribe_heading="FOLLOW",
        subscribe_button="SUBSCRIBE",
        subscribe_note="Follow The Origin Plate for weekly food origin stories",
        next_label="UP NEXT",
        next_placeholder="Watch the next origin story here",
        end_thanks="Thank you for watching The Origin Plate",
    ),
}

_CHANNEL_ALIASES: dict[str, str] = {
    "dau_vet_xua": "dau_vet_xua",
    "dvx": "dau_vet_xua",
    "vi": "dau_vet_xua",
    "vietnamese": "dau_vet_xua",
    "an_xua": "dau_vet_xua",
    "dau vet xua": "dau_vet_xua",
    "dấu vết xưa": "dau_vet_xua",
    "the_nameless_dead": "the_nameless_dead",
    "nameless_dead": "the_nameless_dead",
    "tnd": "the_nameless_dead",
    "en": "the_nameless_dead",
    "english": "the_nameless_dead",
    "the nameless dead": "the_nameless_dead",
    "the_origin_plate": "the_origin_plate",
    "origin_plate": "the_origin_plate",
    "originplate": "the_origin_plate",
    "@originplate": "the_origin_plate",
    "the origin plate": "the_origin_plate",
    "origin plate": "the_origin_plate",
    "top": "the_origin_plate",
}

_FONT_BOLD_CANDIDATES = (
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_SEMIBOLD_CANDIDATES = (
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-SemiBold.ttf",
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_REG_CANDIDATES = (
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_FONT_SERIF_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in candidates:
        if Path(path).is_file():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def normalize_channel_key(channel: str) -> str:
    """Normalize a channel name or alias to a canonical key in CHANNEL_PROFILES."""
    cleaned = re.sub(r"[\s\-]+", "_", channel.strip().lower())
    if cleaned in CHANNEL_PROFILES:
        return cleaned
    raw_lower = channel.strip().lower()
    if raw_lower in _CHANNEL_ALIASES:
        return _CHANNEL_ALIASES[raw_lower]
    if cleaned in _CHANNEL_ALIASES:
        return _CHANNEL_ALIASES[cleaned]
    raise ValueError(f"Unknown channel {channel!r}. Expected one of: {sorted(CHANNEL_PROFILES)}")


def detect_channel(script: dict[str, Any] | None = None, explicit_channel: str | None = None) -> str:
    """Resolve canonical channel key from explicit flag or script.json metadata."""
    if explicit_channel and explicit_channel.strip().lower() not in ("", "auto"):
        return normalize_channel_key(explicit_channel)

    if not script:
        return "dau_vet_xua"

    raw_ch = str(script.get("channel") or "").strip()
    if raw_ch:
        try:
            return normalize_channel_key(raw_ch)
        except ValueError:
            raw_low = raw_ch.lower()
            if "origin" in raw_low and "plate" in raw_low:
                return "the_origin_plate"
            if "nameless" in raw_low:
                return "the_nameless_dead"
            if "dau" in raw_low or "dấu" in raw_low:
                return "dau_vet_xua"

    # Check series/episode markers before language fallback so English sub-brands
    # like the_origin_plate do not collapse into the_nameless_dead.
    for field in ("series", "ep_id", "episode_id"):
        val = str(script.get(field) or "").strip().lower()
        if (
            "origin_plate" in val
            or "origin plate" in val
            or "originplate" in val
            or val.startswith("food_en")
            or "food history" in val
        ):
            return "the_origin_plate"

    lang = str(script.get("language") or "").strip().lower()
    if lang.startswith("en") or "english" in lang:
        return "the_nameless_dead"
    if lang.startswith("vi") or "viet" in lang:
        return "dau_vet_xua"

    for field in ("series", "ep_id", "episode_id"):
        val = str(script.get(field) or "").strip().lower()
        if re.search(r"(^|_)en(\d|_|$)", val) or "nameless" in val:
            return "the_nameless_dead"

    return "dau_vet_xua"


def get_channel_profile(channel_key: str) -> ChannelProfile:
    return CHANNEL_PROFILES[normalize_channel_key(channel_key)]


def resolve_channel_logo(channel_key: str, branding_dir: Path | None = None) -> Path | None:
    """Locate the official channel logo PNG/JPG in assets/branding/<channel>/."""
    profile = get_channel_profile(channel_key)
    root = branding_dir or DEFAULT_BRANDING_DIR
    ch_dir = root / profile.logo_dir
    if not ch_dir.is_dir():
        return None
    for name in profile.preferred_logos:
        cand = ch_dir / name
        if cand.is_file() and cand.stat().st_size > 100:
            return cand
    # Auto-pick any non-banner image in the channel directory (e.g., dropped-in avatar/logo)
    candidates = sorted(
        p
        for p in ch_dir.iterdir()
        if p.is_file()
        and p.suffix.lower() in IMAGE_EXTS
        and p.stat().st_size > 100
        and "banner" not in p.stem.lower()
    )
    return candidates[0] if candidates else None


def _build_vignette_background(
    width: int,
    height: int,
    bg_color: tuple[int, int, int],
    accent_color: tuple[int, int, int],
) -> Image.Image:
    """Build a dark editorial background with subtle center warmth and vignette."""
    # Render radial glow at 1/4 resolution and smoothly upscale for speed & zero banding
    sw, sh = max(64, width // 4), max(36, height // 4)
    small = Image.new("RGB", (sw, sh), bg_color)
    px = small.load()
    cx, cy = sw * 0.5, sh * 0.46
    max_r = math.hypot(sw * 0.62, sh * 0.62)
    br, bg_c, bb = bg_color
    ar, ag, ab = accent_color
    for y in range(sh):
        dy = y - cy
        for x in range(sw):
            dx = x - cx
            dist = math.hypot(dx, dy) / max_r
            # Subtle warm lift near center, deep dark corners
            glow = max(0.0, 1.0 - dist * 1.15) ** 2.2
            vig = max(0.42, 1.0 - 0.52 * (dist ** 1.8))
            r = int(min(255, max(0, br * vig + (ar - br) * 0.08 * glow + 14 * glow)))
            g = int(min(255, max(0, bg_c * vig + (ag - bg_c) * 0.07 * glow + 12 * glow)))
            b = int(min(255, max(0, bb * vig + (ab - bb) * 0.06 * glow + 10 * glow)))
            px[x, y] = (r, g, b)
    return small.resize((width, height), Image.Resampling.BICUBIC).convert("RGBA")


def _draw_wax_seal_key_emblem(size: int, profile: ChannelProfile) -> Image.Image:
    """Fallback high-res crimson wax seal + antique gold key emblem for The Nameless Dead."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    cx, cy = size // 2, size // 2
    r_outer = int(size * 0.45)

    # Outer organic wax-seal scallops
    wax_dark = (88, 18, 24, 255)
    wax_mid = (132, 28, 36, 255)
    wax_hi = (164, 42, 50, 255)
    gold = (*profile.accent_color, 255)
    gold_hi = (232, 200, 118, 255)

    n_lobes = 16
    pts: list[tuple[float, float]] = []
    for i in range(n_lobes * 4):
        ang = 2.0 * math.pi * i / (n_lobes * 4)
        wobble = 1.0 + 0.045 * math.sin(ang * n_lobes) + 0.02 * math.cos(ang * 5)
        rr = r_outer * wobble
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    draw.polygon(pts, fill=wax_dark)

    r_mid = int(size * 0.40)
    draw.ellipse((cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid), fill=wax_mid, outline=wax_hi, width=max(2, size // 90))
    r_ring = int(size * 0.34)
    draw.ellipse((cx - r_ring, cy - r_ring, cx + r_ring, cy + r_ring), outline=gold, width=max(3, size // 75))

    # Antique gold key centered vertically
    bow_r = int(size * 0.105)
    bow_cy = int(cy - size * 0.13)
    stroke = max(4, size // 42)
    draw.ellipse((cx - bow_r, bow_cy - bow_r, cx + bow_r, bow_cy + bow_r), outline=gold_hi, width=stroke)
    inner_r = int(bow_r * 0.46)
    draw.ellipse((cx - inner_r, bow_cy - inner_r, cx + inner_r, bow_cy + inner_r), outline=gold, width=max(2, stroke // 2))

    # Key shaft
    shaft_w = max(5, size // 34)
    shaft_top = bow_cy + bow_r - stroke // 2
    shaft_bot = int(cy + size * 0.24)
    draw.rounded_rectangle(
        (cx - shaft_w // 2, shaft_top, cx + shaft_w // 2, shaft_bot),
        radius=shaft_w // 2,
        fill=gold_hi,
    )
    # Decorative collar on shaft
    collar_y = shaft_top + int(size * 0.045)
    draw.rounded_rectangle(
        (cx - shaft_w * 1.4, collar_y, cx + shaft_w * 1.4, collar_y + shaft_w // 2 + 2),
        radius=3,
        fill=gold,
    )
    # Key bit (teeth)
    bit_y1 = shaft_bot - int(size * 0.095)
    bit_len = int(size * 0.095)
    tooth_h = max(5, size // 38)
    draw.rectangle((cx + shaft_w // 2 - 2, bit_y1, cx + bit_len, bit_y1 + tooth_h), fill=gold_hi)
    draw.rectangle((cx + shaft_w // 2 - 2, bit_y1 + tooth_h * 2, cx + int(bit_len * 0.78), bit_y1 + tooth_h * 3), fill=gold_hi)

    return img


def _make_circular_medallion(
    logo_path: Path | None,
    size: int,
    profile: ChannelProfile,
) -> Image.Image:
    """Create a crisp circular logo medallion with subtle gold border & drop shadow."""
    pad = int(size * 0.14)
    canvas_sz = size + pad * 2
    canvas = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))

    # Soft halo behind medallion
    halo = Image.new("RGBA", (canvas_sz, canvas_sz), (0, 0, 0, 0))
    hdraw = ImageDraw.Draw(halo)
    hdraw.ellipse(
        (pad - 6, pad - 6, pad + size + 6, pad + size + 6),
        fill=(*profile.accent_color, 55),
    )
    halo = halo.filter(ImageFilter.GaussianBlur(radius=max(6, size // 18)))
    canvas = Image.alpha_composite(canvas, halo)

    if logo_path is not None and logo_path.is_file():
        with Image.open(logo_path) as raw:
            im = raw.convert("RGBA")
        # Center-crop to square then resize
        w, h = im.size
        side = min(w, h)
        left = (w - side) // 2
        top = (h - side) // 2
        im = im.crop((left, top, left + side, top + side)).resize((size, size), Image.Resampling.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        circ = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        circ.paste(im, (0, 0), mask)
    else:
        if profile.key == "the_nameless_dead":
            circ = _draw_wax_seal_key_emblem(size, profile)
        else:
            circ = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            cdraw = ImageDraw.Draw(circ)
            cdraw.ellipse((4, 4, size - 4, size - 4), fill=(26, 24, 22, 255), outline=(*profile.accent_color, 255), width=4)
            f = _load_font(_FONT_SERIF_BOLD_CANDIDATES, int(size * 0.30))
            initials = "".join(w[0] for w in profile.display_name.split()[:3])
            bbox = cdraw.textbbox((0, 0), initials, font=f)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            cdraw.text(((size - tw) // 2, (size - th) // 2 - bbox[1]), initials, font=f, fill=(*profile.accent_color, 255))

    canvas.alpha_composite(circ, (pad, pad))

    # Crisp antique gold rings around medallion
    draw = ImageDraw.Draw(canvas)
    ring_w = max(3, size // 70)
    draw.ellipse((pad, pad, pad + size, pad + size), outline=(*profile.accent_color, 235), width=ring_w)
    outer_gap = max(8, size // 28)
    draw.ellipse(
        (pad - outer_gap, pad - outer_gap, pad + size + outer_gap, pad + size + outer_gap),
        outline=(*profile.accent_color, 95),
        width=max(1, ring_w // 2),
    )
    return canvas


def _draw_editorial_frame(draw: ImageDraw.ImageDraw, width: int, height: int, accent: tuple[int, int, int]) -> None:
    """Draw a clean thin archival double-border around the 16:9 canvas."""
    m1 = int(min(width, height) * 0.035)
    m2 = m1 + 10
    draw.rectangle((m1, m1, width - m1, height - m1), outline=(*accent, 85), width=2)
    draw.rectangle((m2, m2, width - m2, height - m2), outline=(*accent, 35), width=1)


def _draw_centered_text(
    draw: ImageDraw.ImageDraw,
    center_x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    fill: tuple[int, int, int, int],
) -> tuple[int, int, int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    x = int(round(center_x - tw / 2))
    draw.text((x, y), text, font=font, fill=fill)
    return (x, y, x + tw, y + (bbox[3] - bbox[1]))


def _wrap_text_to_width(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
    max_width: int,
    max_lines: int = 3,
) -> list[str]:
    words = text.strip().split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    truncated = False
    for idx, w in enumerate(words[1:], start=1):
        cand = f"{cur} {w}"
        bbox = draw.textbbox((0, 0), cand, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            cur = cand
        else:
            if len(lines) >= max_lines - 1:
                truncated = True
                break
            lines.append(cur)
            cur = w
    if truncated:
        cand = cur.rstrip(".,;:!?…")
        while len(cand) > 4:
            bbox = draw.textbbox((0, 0), cand + "…", font=font)
            if (bbox[2] - bbox[0]) <= max_width:
                cur = cand + "…"
                break
            cand = cand[:-1].rstrip()
    lines.append(cur)
    return lines[:max_lines]


def build_intro_card(
    channel_key: str,
    out_png: Path,
    width: int = 1920,
    height: int = 1080,
    branding_dir: Path | None = None,
    logo_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a clean 16:9 dark branded intro card (logo + channel name + tagline)."""
    profile = get_channel_profile(channel_key)
    resolved_logo = logo_path if (logo_path and logo_path.is_file()) else resolve_channel_logo(profile.key, branding_dir)

    canvas = _build_vignette_background(width, height, profile.bg_color, profile.accent_color)
    draw = ImageDraw.Draw(canvas)
    _draw_editorial_frame(draw, width, height, profile.accent_color)

    # Centered circular logo medallion
    logo_sz = int(height * 0.31)
    medallion = _make_circular_medallion(resolved_logo, logo_sz, profile)
    med_x = (width - medallion.width) // 2
    med_y = int(height * 0.145)
    canvas.alpha_composite(medallion, (med_x, med_y))

    # Channel title
    title_font_candidates = _FONT_SERIF_BOLD_CANDIDATES if profile.language == "en" else _FONT_BOLD_CANDIDATES
    f_title = _load_font(title_font_candidates, int(height * 0.072))
    f_tag = _load_font(_FONT_REG_CANDIDATES, int(height * 0.028))

    title_y = med_y + medallion.height + int(height * 0.025)
    title_box = _draw_centered_text(
        draw,
        width // 2,
        title_y,
        profile.display_name,
        f_title,
        (*profile.text_color, 255),
    )

    # Gold divider rule with center diamond
    div_y = title_box[3] + int(height * 0.036)
    half_rule = int(width * 0.12)
    cx = width // 2
    draw.line((cx - half_rule, div_y, cx - 16, div_y), fill=(*profile.accent_color, 210), width=2)
    draw.line((cx + 16, div_y, cx + half_rule, div_y), fill=(*profile.accent_color, 210), width=2)
    d = 7
    draw.polygon([(cx, div_y - d), (cx + d, div_y), (cx, div_y + d), (cx - d, div_y)], fill=(*profile.accent_color, 240))

    # Channel tagline
    tag_y = div_y + int(height * 0.032)
    _draw_centered_text(
        draw,
        width // 2,
        tag_y,
        profile.tagline,
        f_tag,
        (*profile.muted_color, 235),
    )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_png, format="PNG")
    return {
        "channel": profile.key,
        "path": str(out_png),
        "logo_source": str(resolved_logo) if resolved_logo else "generated_fallback_emblem",
        "used_official_logo": resolved_logo is not None,
        "resolution": f"{width}x{height}",
    }


def build_outro_card(
    channel_key: str,
    out_png: Path,
    next_episode_title: str | None = None,
    width: int = 1920,
    height: int = 1080,
    branding_dir: Path | None = None,
    logo_path: Path | None = None,
) -> dict[str, Any]:
    """Generate a 16:9 YouTube End-Screen compatible outro card.

    Layout respects YouTube End Screen safe zones:
    - Left column: circular channel logo medallion + localized Subscribe CTA.
    - Right column: crisp 16:9 framed placeholder box for Next Video End Screen card.
    """
    profile = get_channel_profile(channel_key)
    resolved_logo = logo_path if (logo_path and logo_path.is_file()) else resolve_channel_logo(profile.key, branding_dir)

    canvas = _build_vignette_background(width, height, profile.bg_color, profile.accent_color)
    draw = ImageDraw.Draw(canvas)
    _draw_editorial_frame(draw, width, height, profile.accent_color)

    # Left column center (Subscribe safe zone)
    left_cx = int(width * 0.24)
    logo_sz = int(height * 0.23)
    medallion = _make_circular_medallion(resolved_logo, logo_sz, profile)
    med_x = left_cx - medallion.width // 2
    med_y = int(height * 0.16)
    canvas.alpha_composite(medallion, (med_x, med_y))

    title_font_candidates = _FONT_SERIF_BOLD_CANDIDATES if profile.language == "en" else _FONT_BOLD_CANDIDATES
    f_ch = _load_font(title_font_candidates, int(height * 0.036))
    f_btn = _load_font(_FONT_BOLD_CANDIDATES, int(height * 0.031))
    f_note = _load_font(_FONT_REG_CANDIDATES, int(height * 0.023))
    f_label = _load_font(_FONT_BOLD_CANDIDATES, int(height * 0.027))
    f_next = _load_font(_FONT_SEMIBOLD_CANDIDATES, int(height * 0.031))
    f_thanks = _load_font(_FONT_REG_CANDIDATES, int(height * 0.022))

    ch_y = med_y + medallion.height + int(height * 0.02)
    ch_box = _draw_centered_text(draw, left_cx, ch_y, profile.display_name, f_ch, (*profile.text_color, 255))

    # Subscribe pill button
    btn_w = int(width * 0.22)
    btn_h = int(height * 0.074)
    btn_x0 = left_cx - btn_w // 2
    btn_y0 = ch_box[3] + int(height * 0.042)
    draw.rounded_rectangle(
        (btn_x0, btn_y0, btn_x0 + btn_w, btn_y0 + btn_h),
        radius=btn_h // 2,
        fill=(185, 28, 28, 255),
        outline=(*profile.accent_color, 180),
        width=2,
    )
    btn_text = profile.subscribe_button
    btn_bbox = draw.textbbox((0, 0), btn_text, font=f_btn)
    bt_w = btn_bbox[2] - btn_bbox[0]
    bt_h = btn_bbox[3] - btn_bbox[1]
    tri_sz = max(10, int(btn_h * 0.20))
    gap = 18
    total_w = tri_sz + gap + bt_w
    start_x = left_cx - total_w // 2
    tri_cy = btn_y0 + btn_h // 2
    draw.polygon(
        [
            (start_x, tri_cy - tri_sz // 2),
            (start_x, tri_cy + tri_sz // 2),
            (start_x + tri_sz, tri_cy),
        ],
        fill=(255, 255, 255, 255),
    )
    draw.text(
        (start_x + tri_sz + gap, btn_y0 + (btn_h - bt_h) // 2 - btn_bbox[1] // 2),
        btn_text,
        font=f_btn,
        fill=(255, 255, 255, 255),
    )

    # Subscribe note (wrapped cleanly)
    note_y = btn_y0 + btn_h + int(height * 0.03)
    note_lines = _wrap_text_to_width(draw, profile.subscribe_note, f_note, int(width * 0.30), max_lines=3)
    for i, ln in enumerate(note_lines):
        _draw_centered_text(draw, left_cx, note_y + i * int(height * 0.035), ln, f_note, (*profile.muted_color, 230))

    # Subtle vertical divider between left Subscribe zone and right Next Video zone
    div_x = int(width * 0.435)
    draw.line(
        (div_x, int(height * 0.15), div_x, int(height * 0.80)),
        fill=(*profile.accent_color, 65),
        width=2,
    )

    # Right column: 16:9 YouTube End Screen Next Video slot
    box_w = int(width * 0.475)
    box_h = int(round(box_w * 9.0 / 16.0))
    box_x0 = int(width * 0.475)
    box_y0 = int(height * 0.225)
    box_x1 = box_x0 + box_w
    box_y1 = box_y0 + box_h

    # Section label above 16:9 slot
    draw.rectangle(
        (box_x0, box_y0 - int(height * 0.056), box_x0 + 8, box_y0 - int(height * 0.022)),
        fill=(*profile.accent_color, 255),
    )
    draw.text(
        (box_x0 + 22, box_y0 - int(height * 0.058)),
        profile.next_label,
        font=f_label,
        fill=(*profile.accent_color, 245),
    )

    # 16:9 placeholder card
    draw.rounded_rectangle(
        (box_x0, box_y0, box_x1, box_y1),
        radius=18,
        fill=(*profile.card_color, 235),
        outline=(*profile.accent_color, 175),
        width=3,
    )

    # Corner viewfinder accents
    c_len = 28
    c_off = 14
    c_col = (*profile.accent_color, 230)
    for (cx0, cy0, dx, dy) in (
        (box_x0 + c_off, box_y0 + c_off, 1, 1),
        (box_x1 - c_off, box_y0 + c_off, -1, 1),
        (box_x0 + c_off, box_y1 - c_off, 1, -1),
        (box_x1 - c_off, box_y1 - c_off, -1, -1),
    ):
        draw.line((cx0, cy0, cx0 + dx * c_len, cy0), fill=c_col, width=3)
        draw.line((cx0, cy0, cx0, cy0 + dy * c_len), fill=c_col, width=3)

    # Subtle play circle inside placeholder
    slot_cx = (box_x0 + box_x1) // 2
    slot_cy = (box_y0 + box_y1) // 2 - int(box_h * 0.08)
    play_r = int(box_h * 0.115)
    draw.ellipse(
        (slot_cx - play_r, slot_cy - play_r, slot_cx + play_r, slot_cy + play_r),
        fill=(*profile.bg_color, 180),
        outline=(*profile.accent_color, 190),
        width=3,
    )
    tri_r = int(play_r * 0.42)
    draw.polygon(
        [
            (slot_cx - tri_r // 2 + 4, slot_cy - tri_r),
            (slot_cx - tri_r // 2 + 4, slot_cy + tri_r),
            (slot_cx + tri_r + 4, slot_cy),
        ],
        fill=(*profile.accent_color, 225),
    )

    # Placeholder or next episode title inside box
    next_text = (next_episode_title or "").strip() or profile.next_placeholder
    next_lines = _wrap_text_to_width(draw, next_text, f_next, int(box_w * 0.82), max_lines=2)
    text_start_y = slot_cy + play_r + int(box_h * 0.07)
    for i, ln in enumerate(next_lines):
        _draw_centered_text(draw, slot_cx, text_start_y + i * int(height * 0.044), ln, f_next, (*profile.text_color, 235))

    # Bottom thank-you footer
    footer_y = int(height * 0.875)
    _draw_centered_text(
        draw,
        width // 2,
        footer_y,
        f"{profile.end_thanks}  ·  {profile.tagline}",
        f_thanks,
        (*profile.muted_color, 195),
    )

    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.convert("RGB").save(out_png, format="PNG")
    return {
        "channel": profile.key,
        "path": str(out_png),
        "logo_source": str(resolved_logo) if resolved_logo else "generated_fallback_emblem",
        "used_official_logo": resolved_logo is not None,
        "next_episode_title": next_episode_title,
        "resolution": f"{width}x{height}",
    }


def pad_audio_for_intro_outro(
    audio_in: Path,
    out_wav: Path,
    intro_sec: float = 0.0,
    outro_sec: float = 0.0,
    sample_rate: int = 44100,
) -> Path:
    """Pad narration audio with leading silence (intro_sec) and trailing silence (outro_sec).

    The resulting WAV is fed into ``pre_normalize_audio`` so that BGM (if any) and
    EBU R128 loudness normalization (-14 LUFS, TP <= -1.0 dBTP) cover the entire
    video including intro and outro.
    """
    intro_s = max(0.0, float(intro_sec))
    outro_s = max(0.0, float(outro_sec))
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    filters: list[str] = []
    if intro_s > 0.0:
        intro_ms = int(round(intro_s * 1000.0))
        filters.append(f"adelay={intro_ms}:all=1")
    if outro_s > 0.0:
        filters.append(f"apad=pad_dur={outro_s:.3f}")
    filters.append(f"aresample={sample_rate}")

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(audio_in),
        "-af",
        ",".join(filters),
        "-c:a",
        "pcm_s16le",
        str(out_wav),
    ]
    subprocess.run(cmd, check=True)
    return out_wav


def _format_ass_ts(seconds: float) -> str:
    total_cs = max(0, int(round(seconds * 100)))
    cs = total_cs % 100
    total_s = total_cs // 100
    s = total_s % 60
    total_m = total_s // 60
    m = total_m % 60
    h = total_m // 60
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _parse_ass_ts(ts: str) -> float:
    h, m, s = ts.strip().split(":")
    return int(h) * 3600.0 + int(m) * 60.0 + float(s)


def shift_ass_timestamps(ass_in: Path, ass_out: Path, offset_sec: float) -> Path:
    """Shift all Dialogue start/end timestamps in an ASS file by ``offset_sec``."""
    lines = ass_in.read_text(encoding="utf-8", errors="replace").splitlines()
    shifted: list[str] = []
    for line in lines:
        if line.startswith("Dialogue:"):
            body = line[len("Dialogue:") :]
            parts = body.split(",", 9)
            if len(parts) >= 10:
                try:
                    s_new = _parse_ass_ts(parts[1]) + offset_sec
                    e_new = _parse_ass_ts(parts[2]) + offset_sec
                    parts[1] = _format_ass_ts(s_new)
                    parts[2] = _format_ass_ts(e_new)
                    line = "Dialogue:" + ",".join(parts)
                except ValueError:
                    pass
        shifted.append(line)
    ass_out.parent.mkdir(parents=True, exist_ok=True)
    ass_out.write_text("\n".join(shifted) + "\n", encoding="utf-8")
    return ass_out


def smoothstep(t: float) -> float:
    """Cubic Hermite ease-in-out curve clamped to [0.0, 1.0]."""
    x = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))
    return x * x * (3.0 - 2.0 * x)


def gentle_zoom_ease(t: float) -> float:
    """Soft S-curve (70% smoothstep + 30% linear) so slow zooms never stall into duplicate 8-bit frames."""
    x = 0.0 if t <= 0.0 else (1.0 if t >= 1.0 else float(t))
    return 0.30 * x + 0.70 * (x * x * (3.0 - 2.0 * x))


def subpixel_crop_box(
    src_w: int,
    src_h: int,
    target_w: int,
    target_h: int,
    zoom: float = 1.0,
) -> tuple[float, float, float, float]:
    """Compute a sub-pixel float crop box centered on the source image for Pillow BICUBIC resize."""
    target_ar = target_w / float(target_h)
    src_ar = src_w / float(src_h)
    if src_ar > target_ar:
        base_h = float(src_h)
        base_w = base_h * target_ar
    else:
        base_w = float(src_w)
        base_h = base_w / target_ar
    z = max(1.0, float(zoom))
    cw = base_w / z
    ch = base_h / z
    cx = src_w / 2.0
    cy = src_h / 2.0
    return (cx - cw / 2.0, cy - ch / 2.0, cx + cw / 2.0, cy + ch / 2.0)


def fade_from_black(img: Image.Image, alpha: float, black_ref: Image.Image | None = None) -> Image.Image:
    """Blend an RGB image with black using alpha in [0.0, 1.0]."""
    if alpha >= 0.9999:
        return img
    blk = black_ref if black_ref is not None else Image.new("RGB", img.size, (0, 0, 0))
    if alpha <= 0.0001:
        return blk
    return Image.blend(blk, img, float(alpha))


def render_branded_card_clip(
    card_png: Path,
    out_mp4: Path,
    duration_sec: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    zoom_start: float = INTRO_ZOOM_RANGE[0],
    zoom_end: float = INTRO_ZOOM_RANGE[1],
    fade_in_sec: float = DEFAULT_FADE_IN_SEC,
    fade_out_sec: float = DEFAULT_FADE_OUT_SEC,
    preset: str = "veryfast",
    crf: int = 19,
) -> Path:
    """Render a smooth intro/outro MP4 clip using Pillow sub-pixel BICUBIC + cubic ease-in-out + fades.

    Avoids FFmpeg zoompan integer-rounding stutter and frozen-frame stiffness.
    """
    dur_s = max(0.5, float(duration_sec))
    frames = max(1, int(round(dur_s * fps)))
    fade_in_frames = max(0, int(round(max(0.0, fade_in_sec) * fps)))
    fade_out_frames = max(0, int(round(max(0.0, fade_out_sec) * fps)))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-preset",
        preset,
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-an",
        str(out_mp4),
    ]
    black = Image.new("RGB", (width, height), (0, 0, 0))
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        with Image.open(card_png) as raw_im:
            im = raw_im.convert("RGB")
        try:
            src_w, src_h = im.size
            denom = float(max(1, frames - 1))
            for f in range(frames):
                ease = gentle_zoom_ease(f / denom)
                z = zoom_start + (zoom_end - zoom_start) * ease
                box = subpixel_crop_box(src_w, src_h, width, height, z)
                frame_img = im.resize((width, height), Image.Resampling.BICUBIC, box=box)

                alpha = 1.0
                if fade_in_frames > 0 and f < fade_in_frames:
                    alpha = min(alpha, smoothstep(f / float(fade_in_frames)))
                if fade_out_frames > 0 and f >= frames - fade_out_frames:
                    rem = (frames - 1 - f) / float(fade_out_frames)
                    alpha = min(alpha, smoothstep(rem))
                if alpha < 0.9999:
                    frame_img = fade_from_black(frame_img, alpha, black_ref=black)
                proc.stdin.write(frame_img.tobytes())
        finally:
            im.close()
    finally:
        try:
            proc.stdin.close()
        except OSError:
            pass

    stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, cmd, stderr=stderr_bytes.decode("utf-8", errors="replace"))
    return out_mp4
