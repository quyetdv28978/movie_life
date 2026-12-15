"""Code-driven Motion Documentary pre-renderer (Sidecar MP4 generator for CĐ4 — #3922/#3927/#3930).

Generates short per-beat 1080p30 (or 1080x1920@30fps) MP4 clips + a `motion_plan.json`
sidecar consumed directly by `movie_life.render.load_motion_plan` / `build_b4_visual_bed`
WITHOUT modifying `src/movie_life/render.py` or touching CĐ0 `script.json` raw bytes (M-01).

Templates implemented:
1. (A) `evidence` — Dynamic Investigation Desk (Kỳ Án / Sử):
   - World of materials: dark walnut/ink desk + film grain, aged parchment dossier,
     mounted CĐ1 illustration/photo, iron-gall ink text, brass/crimson push-pins,
     multiply-blended amber ink phrase highlight, and crimson investigation thread.
   - Guardrails (#3922/#3930): max 3–4 evidence beats/episode (default cap=4),
     2–3s primary motion with STRICTLY ONE primary motion per beat
     (`highlight` | `red_string` | `slide_in`), phrase-level sweep (never karaoke
     word-by-word), and mandatory highlight sync gate `|Δ| <= 1.0s` against
     PhoWhisper STT word timestamps (Tier 1) or TTS/beat proportional anchor (Tier 2).
2. (B1) `formation` — 2.5D Football Tactical Board (`@ChuyenBongDaViet`):
   - 100% code-drawn vector SVG + 2x-supersampled anti-aliased 2.5D perspective pitch,
     numbered jersey tokens (`players: [{id, number, team, x, y, to_x?, to_y?}]`),
     and glowing Bézier pass/shot arrows (`passes: [{from, to, at_sec, duration_sec?}]`).
   - Emits both standalone `.svg` vector snapshot and smooth 30fps `yuv420p` `.mp4`.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import html
import json
import math
import random
import re
import subprocess
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from movie_life.branding import gentle_zoom_ease, smoothstep, subpixel_crop_box

REPO_ROOT = Path(__file__).resolve().parents[2]
FONTS_DIR = REPO_ROOT / "assets" / "fonts"

MAX_EVIDENCE_BEATS_PER_EPISODE = 4
DEFAULT_BEAT_CLIP_SEC = 2.8
DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC = 1.0
ALLOWED_EVIDENCE_MOTIONS = ("auto", "highlight", "red_string", "slide_in")
ALLOWED_HUD_MOTIONS = ("hud_counter", "parallax_zoom", "split_compare", "flow_passthrough")
ALLOWED_HUD_SOURCE_MODES = ("flow_3d_clip", "still_to_hud_motion")
MAX_HUD_LABEL_CHARS = 32
MAX_HUD_CPS = 21.0

_FONT_HEAVY_CANDIDATES = (
    str(FONTS_DIR / "BeVietnamPro-Black.ttf"),
    str(FONTS_DIR / "Montserrat-ExtraBold.ttf"),
    "/opt/agy-runtime/.local/share/fonts/Montserrat-ExtraBold.ttf",
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_BOLD_CANDIDATES = (
    str(FONTS_DIR / "BeVietnamPro-Bold.ttf"),
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
_FONT_DOC_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    str(FONTS_DIR / "BeVietnamPro-Regular.ttf"),
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)
_FONT_DOC_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    str(FONTS_DIR / "BeVietnamPro-Bold.ttf"),
    "/opt/agy-runtime/.local/share/fonts/BeVietnamPro-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)


def _load_font(candidates: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for p in candidates:
        if Path(p).is_file():
            return ImageFont.truetype(p, max(10, int(size)))
    return ImageFont.load_default()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_token(tok: str) -> str:
    cleaned = re.sub(r"[^\w]", "", unicodedata.normalize("NFC", tok), flags=re.UNICODE)
    return cleaned.lower().strip()


def _parse_hex_rgb(color: str | tuple[int, int, int], fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(color, tuple) and len(color) >= 3:
        return (int(color[0]), int(color[1]), int(color[2]))
    s = str(color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _open_ffmpeg_rawvideo_writer(
    out_mp4: Path,
    width: int,
    height: int,
    fps: int,
    preset: str = "veryfast",
    crf: int = 19,
    vf: str | None = None,
) -> subprocess.Popen[bytes]:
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
    ]
    if vf:
        cmd.extend(["-vf", vf])
    cmd.extend(
        [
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
    )
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _close_ffmpeg_writer(proc: subprocess.Popen[bytes]) -> None:
    if proc.stdin is not None:
        try:
            proc.stdin.close()
        except OSError:
            pass
    stderr_bytes = proc.stderr.read() if proc.stderr is not None else b""
    if proc.stderr is not None:
        proc.stderr.close()
    rc = proc.wait()
    if rc != 0:
        raise subprocess.CalledProcessError(rc, proc.args, stderr=stderr_bytes.decode("utf-8", errors="replace"))


# ============================================================================
# (A) BÀN HỒ SƠ ĐIỀU TRA ĐỘNG (Kỳ Án & Sử)
# ============================================================================


def infer_primary_evidence_motion(evidence: dict[str, Any]) -> str:
    """Enforce strictly 1 primary motion per (A) beat (#3922/#3930)."""
    explicit = str(evidence.get("primary_motion") or "auto").strip().lower()
    if "+" in explicit or "," in explicit:
        raise ValueError(
            f"Mỗi beat (A) Bàn hồ sơ chỉ được phép có 1 chuyển động chính, nhận được primary_motion={explicit!r}"
        )
    if explicit not in ALLOWED_EVIDENCE_MOTIONS:
        raise ValueError(
            f"primary_motion không hợp lệ: {explicit!r}. Chỉ chấp nhận {ALLOWED_EVIDENCE_MOTIONS}"
        )
    if explicit != "auto":
        return explicit

    links = evidence.get("links") or []
    pins = evidence.get("pins") or []
    if links and len(pins) >= 2:
        return "red_string"
    if str(evidence.get("highlight_text") or "").strip():
        return "highlight"
    return "slide_in"


def resolve_highlight_timing_and_gate(
    *,
    beat_text: str,
    beat_start_sec: float = 0.0,
    beat_duration_sec: float = DEFAULT_BEAT_CLIP_SEC,
    highlight_text: str = "",
    highlight_word_range: list[int] | tuple[int, int] | None = None,
    stt_words: list[dict[str, Any]] | None = None,
    explicit_highlight_start_sec: float | None = None,
    max_drift_sec: float = DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC,
    fail_on_violation: bool = True,
) -> dict[str, Any]:
    """Compute phrase highlight window inside the beat + validate |Δ| <= 1.0s sync gate.

    Tier 1 (`phowhisper_word_timestamps`): aligns beat words with PhoWhisper STT word
    timestamps inside `[beat_start_sec - 1.5, beat_start_sec + beat_duration_sec + 1.5]`.
    Tier 2 (`tts_beat_phrase_fallback`): proportional phrase anchor across beat duration.
    """
    dur = max(0.8, float(beat_duration_sec))
    raw_words = [w for w in unicodedata.normalize("NFC", beat_text or "").split() if w]
    n_words = len(raw_words)

    # Determine 0-based inclusive [w_start, w_end] inside raw_words
    w_start, w_end = 0, max(0, n_words - 1)
    if highlight_word_range and len(highlight_word_range) >= 2 and n_words > 0:
        r0, r1 = int(highlight_word_range[0]), int(highlight_word_range[1])
        w_start = max(0, min(n_words - 1, r0))
        w_end = max(w_start, min(n_words - 1, r1))
    elif highlight_text and n_words > 0:
        hl_toks = [_norm_token(t) for t in highlight_text.split() if _norm_token(t)]
        bt_toks = [_norm_token(t) for t in raw_words]
        if hl_toks:
            for i in range(0, max(1, len(bt_toks) - len(hl_toks) + 1)):
                if bt_toks[i : i + len(hl_toks)] == hl_toks:
                    w_start, w_end = i, i + len(hl_toks) - 1
                    break

    anchor_source = "tts_beat_phrase_fallback"
    voice_rel_start: float | None = None
    voice_rel_end: float | None = None

    if stt_words and n_words > 0:
        win_lo = float(beat_start_sec) - 1.5
        win_hi = float(beat_start_sec) + dur + 1.5
        cand_stt: list[tuple[str, float, float]] = []
        for item in stt_words:
            ws = item.get("start", item.get("start_sec"))
            we = item.get("end", item.get("end_sec"))
            wt = _norm_token(str(item.get("word") or item.get("text") or ""))
            if ws is None or we is None or not wt:
                continue
            ws_f, we_f = float(ws), float(we)
            if we_f >= win_lo and ws_f <= win_hi:
                cand_stt.append((wt, ws_f, we_f))

        if cand_stt:
            bt_norm = [_norm_token(w) for w in raw_words]
            st_norm = [t for t, _, _ in cand_stt]
            sm = difflib.SequenceMatcher(None, bt_norm, st_norm, autojunk=False)
            word_times: list[tuple[float, float] | None] = [None] * n_words
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag == "equal":
                    for k in range(i2 - i1):
                        _, s_t, e_t = cand_stt[j1 + k]
                        word_times[i1 + k] = (s_t - beat_start_sec, e_t - beat_start_sec)
                elif tag == "replace" and (j2 - j1) > 0 and (i2 - i1) > 0:
                    s0 = cand_stt[j1][1] - beat_start_sec
                    e0 = cand_stt[j2 - 1][2] - beat_start_sec
                    span = max(0.05, e0 - s0)
                    cnt = i2 - i1
                    for k in range(cnt):
                        word_times[i1 + k] = (s0 + span * k / cnt, s0 + span * (k + 1) / cnt)

            matched = [word_times[i] for i in range(w_start, w_end + 1) if word_times[i] is not None]
            if matched:
                anchor_source = "phowhisper_word_timestamps"
                voice_rel_start = max(0.0, min(dur - 0.25, matched[0][0]))
                voice_rel_end = max(voice_rel_start + 0.35, min(dur, matched[-1][1]))

    if voice_rel_start is None or voice_rel_end is None:
        if n_words > 0:
            frac_s = w_start / float(n_words)
            frac_e = (w_end + 1) / float(n_words)
            usable = max(0.5, dur * 0.86)
            pad_lead = min(0.25, dur * 0.08)
            voice_rel_start = pad_lead + usable * frac_s
            voice_rel_end = max(voice_rel_start + 0.45, min(dur - 0.1, pad_lead + usable * frac_e))
        else:
            voice_rel_start = min(0.30, dur * 0.15)
            voice_rel_end = min(dur - 0.15, voice_rel_start + max(0.75, dur * 0.45))

    hl_start = float(explicit_highlight_start_sec) if explicit_highlight_start_sec is not None else voice_rel_start
    sweep_dur = max(0.45, min(1.35, voice_rel_end - voice_rel_start))
    hl_end = min(dur - 0.05, hl_start + sweep_dur)
    if hl_end <= hl_start + 0.2:
        hl_start = max(0.0, dur - 0.65)
        hl_end = dur - 0.05

    delta_sec = round(hl_start - voice_rel_start, 3)
    abs_delta = round(abs(delta_sec), 3)
    status = "pass" if abs_delta <= max_drift_sec else "fail"
    report = {
        "checked": True,
        "status": status,
        "anchor_source": anchor_source,
        "word_range_resolved": [w_start, w_end],
        "highlight_start_sec": round(hl_start, 3),
        "highlight_end_sec": round(hl_end, 3),
        "voice_anchor_sec": round(voice_rel_start, 3),
        "delta_sec": delta_sec,
        "abs_delta_sec": abs_delta,
        "max_drift_limit_sec": max_drift_sec,
    }
    if status != "pass" and fail_on_violation:
        raise ValueError(
            f"Gate sync highlight FAILED: |Δ|={abs_delta:.3f}s > {max_drift_sec:.3f}s "
            f"(highlight_start={hl_start:.3f}s vs voice_anchor={voice_rel_start:.3f}s, source={anchor_source})"
        )
    return report


def _build_archival_desk_surface(width: int, height: int, seed: int = 3930) -> Image.Image:
    """Dark walnut/ink investigation desk with warm lamp pool + procedural archival film grain."""
    sw, sh = max(96, width // 6), max(54, height // 6)
    small = Image.new("RGB", (sw, sh), (18, 15, 13))
    px = small.load()
    cx, cy = sw * 0.50, sh * 0.42
    max_r = math.hypot(sw * 0.65, sh * 0.65)
    for y in range(sh):
        wood_streak = 2.0 * math.sin(y * 0.45) + 1.2 * math.cos(y * 1.1)
        for x in range(sw):
            dist = math.hypot(x - cx, y - cy) / max_r
            lamp = max(0.0, 1.0 - dist * 1.05) ** 1.9
            r = int(min(255, max(0, 17 + 26 * lamp + wood_streak)))
            g = int(min(255, max(0, 14 + 20 * lamp + wood_streak * 0.8)))
            b = int(min(255, max(0, 12 + 14 * lamp + wood_streak * 0.5)))
            px[x, y] = (r, g, b)
    desk = small.resize((width, height), Image.Resampling.BICUBIC)

    # Subtle archival film grain (seeded, deterministic)
    rng = random.Random(seed)
    gw, gh = max(160, width // 3), max(90, height // 3)
    grain_bytes = bytes(min(255, max(0, 128 + rng.randint(-16, 16))) for _ in range(gw * gh))
    grain = Image.frombytes("L", (gw, gh), grain_bytes).resize((width, height), Image.Resampling.BILINEAR)
    grain_rgb = Image.merge("RGB", (grain, grain, grain))
    desk = ImageChops.overlay(desk, grain_rgb) if hasattr(ImageChops, "overlay") else Image.blend(desk, grain_rgb, 0.08)
    return desk.convert("RGBA")


def _build_parchment_card(card_w: int, card_h: int, seed: int = 17) -> Image.Image:
    """Aged cotton/parchment dossier card with fiber texture and subtle ink rule."""
    sw, sh = max(48, card_w // 5), max(48, card_h // 5)
    rng = random.Random(seed)
    small = Image.new("RGB", (sw, sh), (226, 213, 189))
    px = small.load()
    cx, cy = sw / 2.0, sh / 2.0
    max_r = math.hypot(cx, cy)
    for y in range(sh):
        for x in range(sw):
            edge = math.hypot(x - cx, y - cy) / max(1.0, max_r)
            darken = 20.0 * (edge ** 2.1)
            jitter = rng.randint(-5, 5)
            r = int(min(255, max(0, 232 - darken + jitter)))
            g = int(min(255, max(0, 219 - darken * 1.05 + jitter)))
            b = int(min(255, max(0, 194 - darken * 1.18 + jitter)))
            px[x, y] = (r, g, b)
    paper = small.resize((card_w, card_h), Image.Resampling.BICUBIC).convert("RGBA")
    draw = ImageDraw.Draw(paper)
    draw.rectangle((0, 0, card_w - 1, card_h - 1), outline=(142, 122, 96, 220), width=2)
    draw.rectangle((10, 10, card_w - 11, card_h - 11), outline=(120, 100, 78, 95), width=1)
    return paper


def _paste_card_with_shadow(
    desk: Image.Image,
    card: Image.Image,
    pos: tuple[int, int],
    angle_deg: float = 0.0,
) -> None:
    c = card.rotate(angle_deg, expand=True, resample=Image.Resampling.BICUBIC) if abs(angle_deg) > 0.05 else card
    shadow = Image.new("RGBA", (c.width + 36, c.height + 36), (0, 0, 0, 0))
    alpha = c.getchannel("A")
    black_fill = Image.new("RGBA", c.size, (4, 3, 2, 170))
    shadow.paste(black_fill, (18, 18), alpha)
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=10))
    desk.alpha_composite(shadow, (pos[0] - 10, pos[1] - 6))
    desk.alpha_composite(c, pos)


def _draw_push_pin(draw: ImageDraw.ImageDraw, x: int, y: int, radius: int = 13, crimson: bool = True) -> None:
    draw.ellipse((x - radius + 3, y - radius + 5, x + radius + 3, y + radius + 5), fill=(8, 6, 5, 165))
    outer = (152, 26, 30, 255) if crimson else (176, 138, 68, 255)
    inner = (206, 48, 52, 255) if crimson else (222, 186, 110, 255)
    spec = (248, 195, 195, 220) if crimson else (255, 242, 205, 220)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=outer, outline=(40, 14, 14, 230), width=2)
    r_in = max(4, int(radius * 0.62))
    draw.ellipse((x - r_in, y - r_in, x + r_in, y + r_in), fill=inner)
    r_sp = max(2, int(radius * 0.24))
    draw.ellipse((x - r_in // 2 - r_sp, y - r_in // 2 - r_sp, x - r_in // 2 + r_sp, y - r_in // 2 + r_sp), fill=spec)


_RED_STRING_SAG_PX = 10.0


def _norm_pin_xy(raw_x: float, raw_y: float, width: int, height: int) -> tuple[int, int]:
    if raw_x <= 1.5 and raw_y <= 1.5:
        px, py = int(round(raw_x * width)), int(round(raw_y * height))
    elif raw_x <= 100.0 and raw_y <= 100.0:
        px, py = int(round(raw_x / 100.0 * width)), int(round(raw_y / 100.0 * height))
    elif raw_x <= 1000.0 and raw_y <= 1000.0:
        px, py = int(round(raw_x / 1000.0 * width)), int(round(raw_y / 1000.0 * height))
    else:
        px, py = int(round(raw_x)), int(round(raw_y))
    # Clamp above bottom 22% ASS subtitle safe zone
    px = max(int(width * 0.08), min(int(width * 0.92), px))
    py = max(int(height * 0.10), min(int(height * 0.77), py))
    return px, py


def _wrap_lines(draw: ImageDraw.ImageDraw, text: str, font: Any, max_w: int, max_lines: int | None = 6) -> list[str]:
    words = unicodedata.normalize("NFC", text).strip().split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        cand = f"{cur} {w}"
        bb = draw.textbbox((0, 0), cand, font=font)
        if (bb[2] - bb[0]) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
            if max_lines is not None and len(lines) >= max_lines - 1:
                break
    lines.append(cur)
    return lines[:max_lines]


def render_evidence_beat(
    evidence: dict[str, Any],
    out_mp4: Path,
    *,
    beat_text: str = "",
    beat_start_sec: float = 0.0,
    duration_sec: float = DEFAULT_BEAT_CLIP_SEC,
    images_dir: Path | None = None,
    stt_words: list[dict[str, Any]] | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    max_drift_sec: float = DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC,
    fail_on_sync_gate: bool = True,
    continuous_highlight: bool = False,
    ass_path: Path | None = None,
    highlight_window: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Render one (A) Investigation Desk beat MP4 clip (1 primary motion, material world preserved)."""
    dur_s = max(1.5, float(duration_sec))
    frames = max(2, int(round(dur_s * fps)))
    primary_motion = infer_primary_evidence_motion(evidence)

    highlight_text = unicodedata.normalize("NFC", str(evidence.get("highlight_text") or "").strip())
    word_range = evidence.get("highlight_word_range")
    explicit_hl_start = evidence.get("highlight_start_sec")

    sync_gate: dict[str, Any] = {"checked": False, "status": "skipped", "reason": "non_highlight_motion"}
    if continuous_highlight and highlight_window is not None:
        start, end = highlight_window
        if not 0 <= start < end <= frames / fps:
            raise ValueError(f"Invalid aligned highlight window {highlight_window}")
        sync_gate = {
            "checked": True,
            "status": "pass",
            "anchor_source": "aligned_narration_cues",
            "highlight_start_sec": start,
            "highlight_end_sec": end,
            "voice_anchor_sec": start,
            "delta_sec": 0.0,
            "abs_delta_sec": 0.0,
            "max_drift_limit_sec": max_drift_sec,
        }
    elif primary_motion == "highlight" or highlight_text or word_range:
        sync_gate = resolve_highlight_timing_and_gate(
            beat_text=beat_text or highlight_text,
            beat_start_sec=beat_start_sec,
            beat_duration_sec=dur_s,
            highlight_text=highlight_text,
            highlight_word_range=word_range,
            stt_words=stt_words,
            explicit_highlight_start_sec=float(explicit_hl_start) if explicit_hl_start is not None else None,
            max_drift_sec=max_drift_sec,
            fail_on_violation=fail_on_sync_gate and (primary_motion == "highlight"),
        )

    # Resolve optional doc_image
    doc_img_path: Path | None = None
    raw_doc_img = str(evidence.get("doc_image") or "").strip()
    if raw_doc_img:
        cand = Path(raw_doc_img)
        if not cand.is_file() and images_dir is not None:
            cand = images_dir / raw_doc_img
            if not cand.is_file():
                cand = images_dir / Path(raw_doc_img).name
        if cand.is_file():
            doc_img_path = cand

    desk_base = _build_archival_desk_surface(width, height)

    # Build foreground dossier composition (kept above bottom 22% subtitle safe zone)
    fg_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg_layer)

    is_vertical = height > width
    safe_bottom_y = int(height * (0.72 if is_vertical else 0.77))

    # Build parchment dossier card + highlight target box
    hl_boxes_canvas: list[tuple[int, int, int, int]] = []
    text_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    text_draw = ImageDraw.Draw(text_layer)

    pins_raw = evidence.get("pins") or []
    links_raw = evidence.get("links") or []
    pin_coords: dict[str, tuple[int, int]] = {}
    resolved_links: list[tuple[tuple[int, int], tuple[int, int]]] = []

    desk_pins: list[tuple[int, int]] = []
    if primary_motion == "red_string" and len(pins_raw) >= 2:
        # Multi-pin investigation board layout: pinned archival evidence cards connected by crimson thread
        card_w = int(width * (0.38 if is_vertical else 0.24))
        card_h = int(height * (0.16 if is_vertical else 0.24))
        f_lbl = _load_font(_FONT_DOC_BOLD_CANDIDATES, int(height * (0.020 if is_vertical else 0.026)))
        f_sub = _load_font(_FONT_DOC_CANDIDATES, int(height * (0.015 if is_vertical else 0.019)))

        card_origins: list[tuple[str, dict[str, Any], int, int]] = []
        for p_idx, p in enumerate(pins_raw):
            pid = str(p.get("id") or f"p{p_idx + 1}")
            px, py = _norm_pin_xy(float(p.get("x", 0.3)), float(p.get("y", 0.35)), width, height)
            cx0 = max(20, min(width - card_w - 20, px - card_w // 2))
            cy0 = max(20, min(safe_bottom_y - card_h, py - 14))
            pin_coords[pid] = (cx0 + card_w // 2, cy0 + 16)
            card_origins.append((pid, p, cx0, cy0))

        for lk in links_raw:
            p_from = pin_coords.get(str(lk.get("from") or ""))
            p_to = pin_coords.get(str(lk.get("to") or ""))
            if p_from and p_to and p_from != p_to:
                resolved_links.append((p_from, p_to))

        for p_idx, (pid, p, cx0, cy0) in enumerate(card_origins):
            p_card = _build_parchment_card(card_w, card_h, seed=101 + p_idx)
            p_draw = ImageDraw.Draw(p_card)
            p_img_path: Path | None = None
            p_img_raw = str(p.get("image") or (raw_doc_img if p_idx == 0 else "") or "").strip()
            if p_img_raw:
                c_p = Path(p_img_raw)
                if not c_p.is_file() and images_dir is not None:
                    c_p = images_dir / Path(p_img_raw).name
                if c_p.is_file():
                    p_img_path = c_p

            inner_pad = 14
            lbl = str(p.get("label") or (highlight_text if p_idx == 0 and highlight_text else f"Mục tiêu {pid}")).strip()
            wrapped = _wrap_lines(p_draw, lbl, f_lbl, card_w - inner_pad * 2, max_lines=4)
            line_step = int(f_lbl.size * 1.25)

            if p_img_path is not None:
                with Image.open(p_img_path) as pim_raw:
                    pim = pim_raw.convert("RGB")
                img_top = 34
                ph_h = int(card_h * 0.50)
                ph_w = card_w - inner_pad * 2
                pim_fit = pim.resize((ph_w, ph_h), Image.Resampling.LANCZOS)
                # Warm sepia tint so photo sits naturally in paper/ink world
                sepia = Image.new("RGB", (ph_w, ph_h), (225, 208, 178))
                pim_fit = ImageChops.multiply(pim_fit, sepia)
                p_card.paste(pim_fit.convert("RGBA"), (inner_pad, img_top))
                p_draw.rectangle((inner_pad, img_top, inner_pad + ph_w, img_top + ph_h), outline=(72, 58, 44, 200), width=2)
                text_y = img_top + ph_h + 10
            else:
                hdr_to_line = max(22, int(f_sub.size * 1.15))
                hdr_to_text = hdr_to_line + 10
                block_h = hdr_to_text + max(1, len(wrapped)) * line_step
                lo_lim, hi_lim = 34, max(34 + block_h, card_h - 12)
                # Place card header + title in the first vertical corridor clear of crossing red threads (#4073)
                blocked: list[tuple[int, int]] = []
                span_x0, span_x1 = cx0 + inner_pad - 6, cx0 + card_w - inner_pad + 6
                for (lx0, ly0), (lx1, ly1) in resolved_links:
                    ys = [
                        ly0 + (ly1 - ly0) * (si / 32.0) + _RED_STRING_SAG_PX * 4.0 * (si / 32.0) * (1.0 - si / 32.0) - cy0
                        for si in range(33)
                        if span_x0 <= lx0 + (lx1 - lx0) * (si / 32.0) <= span_x1
                    ]
                    if ys:
                        blocked.append((int(math.floor(min(ys) - 12)), int(math.ceil(max(ys) + 11))))
                blocked.sort()
                merged: list[tuple[int, int]] = []
                for b0, b1 in blocked:
                    if merged and b0 <= merged[-1][1]:
                        merged[-1] = (merged[-1][0], max(merged[-1][1], b1))
                    else:
                        merged.append((b0, b1))
                gaps: list[tuple[int, int]] = []
                cur_lo = lo_lim
                for b0, b1 in merged:
                    if b0 > cur_lo:
                        gaps.append((cur_lo, min(hi_lim, b0)))
                    cur_lo = max(cur_lo, b1)
                if cur_lo < hi_lim:
                    gaps.append((cur_lo, hi_lim))
                fit_gaps = [g for g in gaps if (g[1] - g[0]) >= block_h]
                chosen = fit_gaps[0] if fit_gaps else (max(gaps, key=lambda g: g[1] - g[0]) if gaps else (lo_lim, hi_lim))
                hdr_y = max(lo_lim, min(hi_lim - block_h, chosen[0]))
                line_y = hdr_y + hdr_to_line
                p_draw.text((inner_pad, hdr_y), f"HỒ SƠ #{p_idx + 1:02d}", font=f_sub, fill=(125, 36, 32, 235))
                p_draw.line((inner_pad, line_y, card_w - inner_pad, line_y), fill=(138, 42, 38, 190), width=2)
                text_y = hdr_y + hdr_to_text

            for li, ln in enumerate(wrapped):
                if text_y + (li + 1) * line_step > card_h - 6:
                    break
                p_draw.text((inner_pad, text_y + li * line_step), ln, font=f_lbl, fill=(30, 24, 19, 245))

            _paste_card_with_shadow(fg_layer, p_card, (cx0, cy0), angle_deg=(-1.4 if p_idx % 2 == 0 else 1.3))
    else:
        # Dossier document + optional mounted illustration layout
        has_photo = doc_img_path is not None and not is_vertical
        if has_photo and doc_img_path is not None:
            ph_card_w = int(width * 0.36)
            ph_card_h = int(height * 0.54)
            ph_x = int(width * 0.07)
            ph_y = int(height * 0.14)
            ph_frame = _build_parchment_card(ph_card_w, ph_card_h, seed=31)
            with Image.open(doc_img_path) as raw_im:
                im_rgb = raw_im.convert("RGB")
            iw, ih = ph_card_w - 36, ph_card_h - 68
            box = subpixel_crop_box(im_rgb.width, im_rgb.height, iw, ih, 1.0)
            cropped = im_rgb.resize((iw, ih), Image.Resampling.LANCZOS, box=box)
            sepia_tint = Image.new("RGB", (iw, ih), (236, 224, 202))
            cropped = ImageChops.multiply(cropped, sepia_tint)
            ph_frame.paste(cropped.convert("RGBA"), (18, 18))
            pdraw = ImageDraw.Draw(ph_frame)
            pdraw.rectangle((18, 18, 18 + iw, 18 + ih), outline=(68, 54, 42, 210), width=2)
            f_cap = _load_font(_FONT_DOC_CANDIDATES, int(height * 0.019))
            pdraw.text((22, 24 + ih), "Ảnh minh họa", font=f_cap, fill=(78, 62, 48, 225))
            _paste_card_with_shadow(fg_layer, ph_frame, (ph_x, ph_y), angle_deg=-1.6)
            desk_pins.append((ph_x + ph_card_w // 2, ph_y + 14))
            if not continuous_highlight:
                _draw_push_pin(fg_draw, *desk_pins[-1], radius=13, crimson=False)

            doc_w = int(width * 0.46)
            doc_h = int(height * 0.56)
            doc_x = int(width * 0.47)
            doc_y = int(height * 0.13)
        else:
            doc_w = int(width * (0.84 if is_vertical else 0.66))
            doc_h = int(height * (0.50 if is_vertical else 0.58))
            doc_x = (width - doc_w) // 2
            doc_y = int(height * (0.14 if is_vertical else 0.12))

        paper = _build_parchment_card(doc_w, doc_h, seed=42)
        _paste_card_with_shadow(fg_layer, paper, (doc_x, doc_y), angle_deg=0.0)
        desk_pins.append((doc_x + doc_w // 2, doc_y + 16))
        if not continuous_highlight:
            _draw_push_pin(fg_draw, *desk_pins[-1], radius=14, crimson=True)

        # Render header + excerpt + highlight phrase onto text_layer (so multiply ink sits BETWEEN paper and dark ink text!)
        pad_x = int(doc_w * 0.08)
        cur_y = doc_y + int(doc_h * 0.10)
        f_hdr = _load_font(_FONT_DOC_BOLD_CANDIDATES, int(height * (0.018 if is_vertical else 0.023)))
        f_key = _load_font(_FONT_DOC_BOLD_CANDIDATES, int(height * (0.026 if is_vertical else 0.038)))
        f_body = _load_font(_FONT_DOC_CANDIDATES, int(height * (0.020 if is_vertical else 0.028)))

        hdr_title = str(evidence.get("doc_title") or "TRÍCH LỤC HỒ SƠ ĐIỀU TRA").strip().upper()
        text_draw.text((doc_x + pad_x, cur_y), hdr_title, font=f_hdr, fill=(138, 34, 30, 240))
        cur_y += int(f_hdr.size * 1.45)
        text_draw.line(
            (doc_x + pad_x, cur_y, doc_x + doc_w - pad_x, cur_y),
            fill=(96, 78, 58, 195),
            width=2,
        )
        cur_y += int(doc_h * 0.055)

        max_tw = doc_w - pad_x * 2
        if highlight_text:
            key_lines = _wrap_lines(
                text_draw, f"“{highlight_text}”", f_key, max_tw,
                max_lines=None if continuous_highlight else 2,
            )
            for ln in key_lines:
                bb = text_draw.textbbox((doc_x + pad_x, cur_y), ln, font=f_key)
                hl_boxes_canvas.append((bb[0] - 8, bb[1] - 4, bb[2] + 10, bb[3] + 6))
                text_draw.text((doc_x + pad_x, cur_y), ln, font=f_key, fill=(26, 21, 17, 250))
                cur_y += int(f_key.size * 1.38)
            cur_y += int(doc_h * 0.035)

        excerpt = unicodedata.normalize("NFC", str(evidence.get("excerpt_text") or beat_text or "").strip())
        if excerpt:
            body_lines = _wrap_lines(text_draw, excerpt, f_body, max_tw, max_lines=4)
            if continuous_highlight:
                # Leave room below the excerpt for the animated dossier label.
                available = min(doc_y + doc_h - 24, int(height * 0.613)) - cur_y
                line_step = int(f_body.size * 1.35)
                line_limit = max(0, available // line_step)
                body_lines = []
                body = ""
                for sentence in re.split(r"(?<=[.!?…])\s+", excerpt):
                    candidate = " ".join(filter(None, (body, sentence)))
                    wrapped = _wrap_lines(text_draw, candidate, f_body, max_tw, max_lines=None)
                    if len(wrapped) > line_limit:
                        break
                    body, body_lines = candidate, wrapped
                if not body_lines and line_limit:
                    wrapped = _wrap_lines(text_draw, excerpt, f_body, max_tw, max_lines=None)
                    body_lines = wrapped[:line_limit]
                    if len(wrapped) > line_limit:
                        words = body_lines[-1].split()
                        while words and text_draw.textlength(" ".join(words) + "…", font=f_body) > max_tw:
                            words.pop()
                        body_lines[-1] = " ".join(words).rstrip(",;:") + "…"
            for ln in body_lines:
                if cur_y + int(f_body.size * 1.2) > doc_y + doc_h - 24:
                    break
                text_draw.text((doc_x + pad_x, cur_y), ln, font=f_body, fill=(48, 40, 33, 232))
                cur_y += int(f_body.size * 1.35)

        for p_idx, p in enumerate(pins_raw):
            pid = str(p.get("id") or f"p{p_idx + 1}")
            px, py = _norm_pin_xy(float(p.get("x", 0.5)), float(p.get("y", 0.2)), width, height)
            pin_coords[pid] = (px, py)
            _draw_push_pin(fg_draw, px, py, radius=12, crimson=True)

    # Resolved links for red_string (if not already resolved in multi-pin branch)
    if not resolved_links:
        for lk in links_raw:
            p_from = pin_coords.get(str(lk.get("from") or ""))
            p_to = pin_coords.get(str(lk.get("to") or ""))
            if p_from and p_to and p_from != p_to:
                resolved_links.append((p_from, p_to))

    hl_start_s = float(sync_gate.get("highlight_start_sec", 0.35))
    hl_end_s = float(sync_gate.get("highlight_end_sec", min(dur_s - 0.1, 1.45)))

    # Pre-composite invariant layers outside the 30fps loop (8-10x faster under M-04 --cpus=2.5)
    combined_doc = fg_layer.copy()
    combined_doc.alpha_composite(text_layer)
    static_desk_fg_rgba = Image.alpha_composite(desk_base, fg_layer)
    static_desk_all_rgba = Image.alpha_composite(static_desk_fg_rgba, text_layer)
    static_desk_all_rgb = static_desk_all_rgba.convert("RGB")
    hl_roi: tuple[int, int, int, int] | None = None
    hl_base_patch_rgb: Image.Image | None = None
    hl_text_patch_rgba: Image.Image | None = None
    if hl_boxes_canvas:
        rx0 = max(0, min(b[0] for b in hl_boxes_canvas) - 4)
        ry0 = max(0, min(b[1] for b in hl_boxes_canvas) - 4)
        rx1 = min(width, max(b[2] for b in hl_boxes_canvas) + 4)
        ry1 = min(height, max(b[3] for b in hl_boxes_canvas) + 4)
        hl_roi = (rx0, ry0, rx1, ry1)
        hl_base_patch_rgb = static_desk_fg_rgba.crop(hl_roi).convert("RGB")
        hl_text_patch_rgba = text_layer.crop(hl_roi)

    if continuous_highlight:
        if primary_motion != "highlight" or not hl_boxes_canvas:
            raise ValueError("Continuous Template A requires highlight text")
        _encode_continuous_dossier(
            static_desk_all_rgb, static_desk_fg_rgba, text_layer, hl_boxes_canvas,
            desk_pins, sync_gate, out_mp4, frames, fps, ass_path, beat_start_sec,
        )
        return _evidence_clip_report(
            out_mp4, dur_s, width, height, fps, primary_motion, doc_img_path, sync_gate,
        )

    # Use one fixed-size output per input frame and center the crop at each zoom level.
    # Keep 4:4:4 through the crop so the origin can move in single-pixel steps.
    denom_i = max(1, frames - 1)
    zoom_vf = (
        f"format=yuv444p,zoompan=z='1+0.024*(0.5-0.5*cos(PI*on/{denom_i}))'"
        f":x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={width}x{height}:fps={fps}"
    )
    static_bytes = static_desk_all_rgb.tobytes()
    settled_bytes: bytes | None = None

    proc = _open_ffmpeg_rawvideo_writer(out_mp4, width, height, fps, preset="superfast", vf=zoom_vf)
    assert proc.stdin is not None
    try:
        denom = float(denom_i)
        for f_idx in range(frames):
            t_sec = (f_idx / denom) * dur_s

            if primary_motion == "slide_in":
                prog = smoothstep(min(1.0, t_sec / min(1.35, dur_s * 0.55)))
                dy = int(round((1.0 - prog) * height * 0.18))
                if dy > 0:
                    frame = desk_base.copy()
                    frame.alpha_composite(combined_doc, (0, dy))
                    out_bytes = frame.convert("RGB").tobytes()
                else:
                    out_bytes = static_bytes

            elif primary_motion == "highlight":
                if hl_boxes_canvas and hl_roi is not None and hl_base_patch_rgb is not None and hl_text_patch_rgba is not None:
                    raw_p = (t_sec - hl_start_s) / max(0.15, hl_end_s - hl_start_s)
                    prog = smoothstep(raw_p)
                    if prog <= 0.005:
                        out_bytes = static_bytes
                    elif prog >= 0.999 and settled_bytes is not None:
                        out_bytes = settled_bytes
                    else:
                        frame_rgb = static_desk_all_rgb.copy()
                        rx0, ry0, rx1, ry1 = hl_roi
                        rw_p, rh_p = rx1 - rx0, ry1 - ry0
                        total_w = sum(max(1, b[2] - b[0]) for b in hl_boxes_canvas)
                        rem_w = prog * total_w
                        ink_mask = Image.new("RGB", (rw_p, rh_p), (255, 255, 255))
                        idraw = ImageDraw.Draw(ink_mask)
                        for bx0, by0, bx1, by1 in hl_boxes_canvas:
                            seg_w = max(1, bx1 - bx0)
                            if rem_w <= 0:
                                break
                            fill_w = min(seg_w, int(round(rem_w)))
                            if fill_w > 2:
                                idraw.rounded_rectangle(
                                    (bx0 - rx0, by0 - ry0, bx0 - rx0 + fill_w, by1 - ry0),
                                    radius=6,
                                    fill=(238, 174, 68),
                                )
                            rem_w -= seg_w
                        mult_patch = ImageChops.multiply(hl_base_patch_rgb, ink_mask).convert("RGBA")
                        mult_patch.alpha_composite(hl_text_patch_rgba)
                        frame_rgb.paste(mult_patch.convert("RGB"), (rx0, ry0))
                        out_bytes = frame_rgb.tobytes()
                        if prog >= 0.999:
                            settled_bytes = out_bytes
                else:
                    out_bytes = static_bytes

            else:  # primary_motion == "red_string"
                if resolved_links:
                    t0_str = min(0.25, dur_s * 0.10)
                    span_str = min(1.8, max(0.7, dur_s * 0.62))
                    total_prog = smoothstep((t_sec - t0_str) / span_str)
                    if total_prog >= 0.999 and settled_bytes is not None:
                        out_bytes = settled_bytes
                    else:
                        frame = static_desk_all_rgba.copy()
                        sdraw = ImageDraw.Draw(frame)
                        n_lk = len(resolved_links)
                        for lk_i, ((x0, y0), (x1, y1)) in enumerate(resolved_links):
                            seg_p = max(0.0, min(1.0, total_prog * n_lk - lk_i))
                            if seg_p <= 0.005:
                                continue
                            ex = x0 + (x1 - x0) * seg_p
                            ey = y0 + (y1 - y0) * seg_p
                            sag = _RED_STRING_SAG_PX * math.sin(seg_p * math.pi * 0.5)
                            pts_shadow: list[tuple[float, float]] = []
                            pts_core: list[tuple[float, float]] = []
                            pts_hi: list[tuple[float, float]] = []
                            steps = 24
                            for si in range(steps + 1):
                                u = si / float(steps)
                                px_u = x0 + (ex - x0) * u
                                py_u = y0 + (ey - y0) * u + sag * 4.0 * u * (1.0 - u)
                                pts_shadow.append((px_u + 3.0, py_u + 6.0))
                                pts_core.append((px_u, py_u))
                                pts_hi.append((px_u, py_u - 1.0))
                            sdraw.line(pts_shadow, fill=(8, 5, 4, 130), width=6)
                            sdraw.line(pts_core, fill=(158, 24, 28, 248), width=5)
                            sdraw.line(pts_hi, fill=(216, 62, 66, 185), width=2)
                        for px, py in pin_coords.values():
                            _draw_push_pin(sdraw, px, py, radius=13, crimson=True)
                        out_bytes = frame.convert("RGB").tobytes()
                        if total_prog >= 0.999:
                            settled_bytes = out_bytes
                else:
                    out_bytes = static_bytes

            proc.stdin.write(out_bytes)
    finally:
        _close_ffmpeg_writer(proc)

    return _evidence_clip_report(
        out_mp4, dur_s, width, height, fps, primary_motion, doc_img_path, sync_gate,
    )


def _evidence_clip_report(
    out_mp4: Path, dur_s: float, width: int, height: int, fps: int,
    primary_motion: str, doc_img_path: Path | None, sync_gate: dict[str, Any],
) -> dict[str, Any]:
    return {
        "template": "A_evidence",
        "primary_motion": primary_motion,
        "out_mp4": str(out_mp4),
        "duration_sec": round(dur_s, 3),
        "resolution": f"{width}x{height}",
        "fps": fps,
        "bytes": out_mp4.stat().st_size,
        "sha256": _sha256_file(out_mp4),
        "doc_image_used": str(doc_img_path) if doc_img_path else None,
        "sync_gate": sync_gate,
    }


def _encode_continuous_dossier(
    desk: Image.Image,
    desk_without_text: Image.Image,
    text_layer: Image.Image,
    highlight_boxes: list[tuple[int, int, int, int]],
    pins: list[tuple[int, int]],
    timing: dict[str, Any],
    out_mp4: Path,
    frames: int,
    fps: int,
    ass_path: Path | None,
    beat_start_sec: float,
) -> None:
    """Rasterize the existing layout once and animate its layers in FFmpeg."""
    width, height = desk.size
    duration = frames / fps
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out_mp4.parent) as workspace:
        layers = Path(workspace)
        base = layers / "desk.png"
        desk.save(base)
        args = ["ffmpeg", "-y", "-v", "error", "-filter_complex_threads", "2",
                "-loop", "1", "-framerate", str(fps), "-i", str(base)]
        graph = ["[0:v]format=yuv420p[desk]"]
        current = "desk"
        layer_number = 0

        def overlay(layer: Image.Image, x: int, y: int, start: float, end: float | None = None) -> None:
            nonlocal current, layer_number
            layer_number += 1
            path = layers / f"layer-{layer_number}.png"
            layer.save(path)
            args.extend(["-framerate", str(fps), "-i", str(path)])
            source = f"layer{layer_number}"
            if end is None:
                graph.append(f"[{layer_number}:v]format=yuva420p[{source}]")
            else:
                # Repeat the small layer before evaluating its time-dependent alpha mask.
                alpha = f"alpha(X,Y)*clip((T-{start:.6f})/{end-start:.6f}*W-X,0,1)"
                graph.append(
                    f"[{layer_number}:v]format=rgba,loop=-1:1:0,setpts=N/{fps}/TB,"
                    f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha}',"
                    f"format=yuva420p[{source}]"
                )
            following = f"desk{layer_number}"
            graph.append(f"[{current}][{source}]overlay={x}:{y}:enable='gte(t,{start:.6f})'[{following}]")
            current = following

        # Finish highlighting at the end of the spoken phrase.
        start = timing["highlight_start_sec"]
        end = timing["highlight_end_sec"]
        total_width = sum(x1 - x0 for x0, _, x1, _ in highlight_boxes)
        swept = 0
        for x0, y0, x1, y1 in highlight_boxes:
            rx = max(0, x0 - x0 % 2)
            ry = max(0, y0 - y0 % 2)
            bounds = (rx, ry, min(width, x1 + 2), min(height, y1 + 2))
            ink = Image.new("RGB", (bounds[2] - rx, bounds[3] - ry), (255, 255, 255))
            ImageDraw.Draw(ink).rounded_rectangle(
                (x0 - rx, y0 - ry, x1 - rx, y1 - ry), radius=6, fill=(238, 174, 68),
            )
            patch = ImageChops.multiply(desk_without_text.crop(bounds).convert("RGB"), ink).convert("RGBA")
            patch.alpha_composite(text_layer.crop(bounds))
            line_start = start + (end - start) * swept / total_width
            swept += x1 - x0
            line_end = start + (end - start) * swept / total_width
            overlay(patch, rx, ry, line_start, line_end)

        if len(pins) == 2:
            (x0, y0), (x1, y1) = pins
            left, top = (x0 + 8) // 2 * 2, (min(y0, y1) - 4) // 2 * 2
            thread = Image.new("RGBA", (x1 - left - 7, max(y0, y1) - top + 24))
            points = [(0, y0 - top), (thread.width // 2, max(y0, y1) - top + 15),
                      (thread.width - 1, y1 - top)]
            draw = ImageDraw.Draw(thread)
            draw.line([(x, y + 3) for x, y in points], fill=(40, 18, 12, 130), width=5)
            draw.line(points, fill=(170, 36, 40, 235), width=3)
            overlay(thread, left, top, duration * 0.36, duration * 0.74)
        for index, (x, y) in enumerate(pins):
            pin = Image.new("RGBA", (48, 48))
            _draw_push_pin(ImageDraw.Draw(pin), 24, 24, radius=13, crimson=index > 0)
            cue = min(duration * 0.32, start) if index == 0 else duration * 0.36
            overlay(pin, (x - 24) // 2 * 2, (y - 24) // 2 * 2, cue)
        if len(pins) == 2:
            label_width = max(52, int(width * 0.115))
            label_height = max(15, int(height * 0.039))
            label = Image.new("RGBA", (label_width, label_height))
            label_draw = ImageDraw.Draw(label)
            label_draw.rounded_rectangle(
                (0, 0, label_width - 1, label_height - 1), radius=4,
                fill=(236, 212, 164, 250), outline=(140, 48, 36, 225), width=2,
            )
            label_font = _load_font(_FONT_DOC_BOLD_CANDIDATES, max(8, int(label_height * 0.48)))
            label_draw.text(
                (label_width // 2, label_height // 2), "THẺ HỒ SƠ",
                anchor="mm", font=label_font, fill=(126, 42, 33, 245),
            )
            overlay(label, int(width * 0.77) // 2 * 2, int(height * 0.622) // 2 * 2,
                    duration * 0.73, duration * 0.83)

        # Floating-point affine coordinates give genuine subpixel motion at 30 fps.
        # The desk margins absorb the crop without cutting either dossier column.
        progress = f"on/{max(1, frames - 1)}"
        left = f"W*(0.014+0.024*{progress})"
        right = f"W*(0.986+0.006*{progress})"
        top = f"H*(0.014+0.018*{progress})"
        bottom = f"H*(0.986)"
        graph.append(
            f"[{current}]perspective=x0={left}:y0={top}:x1={right}:y1={top}:"
            f"x2={left}:y2={bottom}:x3={right}:y3={bottom}:eval=frame,setsar=1[camera]"
        )
        if ass_path is not None:
            from movie_life.render import _escape_ffmpeg_filter_path

            ass = _escape_ffmpeg_filter_path(ass_path)
            graph.append(f"[camera]setpts=PTS+{beat_start_sec:.9f}/TB,ass='{ass}',setpts=PTS-STARTPTS[out]")
        else:
            graph.append("[camera]null[out]")
        args += ["-filter_complex", ";".join(graph), "-map", "[out]", "-frames:v", str(frames),
                 "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "19",
                 "-g", str(fps * 6), "-pix_fmt", "yuv420p", str(out_mp4)]
        subprocess.run(args, check=True)


# ============================================================================
# (B1) SA BÀN BÓNG ĐÁ 2.5D (Sân cỏ + Nút cầu thủ số áo + Mũi tên chuyền phát sáng)
# ============================================================================


def _project_pitch_25d(u: float, v: float, width: int, height: int) -> tuple[float, float, float]:
    """Project normalized pitch coordinates (u in [0..1] left->right, v in [0..1] far->near)
    onto a 2.5D perspective tactical board. Returns `(screen_x, screen_y, depth_scale)`.
    """
    uu = max(-0.08, min(1.08, float(u)))
    vv = max(-0.08, min(1.08, float(v)))
    is_vertical = height > width

    # Perspective foreshortening: v=0 (far touchline) is narrower; v=1 (near touchline) is wider
    persp_v = (vv * 1.32) / (1.0 + 0.32 * vv)
    top_y = height * (0.22 if is_vertical else 0.15)
    bot_y = height * (0.72 if is_vertical else 0.78)  # Clears bottom 22% ASS subtitle safe zone
    sy = top_y + (bot_y - top_y) * persp_v

    far_half_w = width * (0.34 if is_vertical else 0.33)
    near_half_w = width * (0.46 if is_vertical else 0.45)
    half_w = far_half_w + (near_half_w - far_half_w) * persp_v
    sx = (width * 0.5) + (uu - 0.5) * 2.0 * half_w
    scale = 0.76 + 0.34 * persp_v
    return sx, sy, scale


def _norm_pitch_coord(val: float) -> float:
    f = float(val)
    return f / 100.0 if abs(f) > 1.5 else f


def _normalize_formation_spec(formation: dict[str, Any], duration_sec: float) -> dict[str, Any]:
    raw_players = formation.get("players") or []
    if not raw_players:
        raise ValueError("Block 'formation' phải có danh sách 'players' không rỗng")

    home_rgb = _parse_hex_rgb(formation.get("home_color", "#C81D25"), (200, 29, 37))
    away_rgb = _parse_hex_rgb(formation.get("away_color", "#1E3A5F"), (30, 58, 95))

    players: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for idx, p in enumerate(raw_players):
        pid = str(p.get("id") if p.get("id") is not None else p.get("number", p.get("jersey", idx + 1)))
        num = str(p.get("number", p.get("jersey", p.get("num", pid))))
        team_raw = str(p.get("team") or "home").strip().lower()
        if team_raw.startswith("#"):
            color = _parse_hex_rgb(team_raw, home_rgb)
        elif team_raw in ("away", "opponent", "b", "2"):
            color = away_rgb
        else:
            color = home_rgb

        x0 = _norm_pitch_coord(p.get("x", 0.5))
        y0 = _norm_pitch_coord(p.get("y", 0.5))
        x1 = _norm_pitch_coord(p["to_x"]) if p.get("to_x") is not None else x0
        y1 = _norm_pitch_coord(p["to_y"]) if p.get("to_y") is not None else y0
        entry = {
            "id": pid,
            "number": num,
            "team": team_raw,
            "color": color,
            "x0": x0,
            "y0": y0,
            "x1": x1,
            "y1": y1,
            "move_start_sec": float(p.get("move_start_sec", 0.2)),
            "move_end_sec": float(p.get("move_end_sec", min(duration_sec - 0.15, 2.0))),
            "label": str(p.get("label") or p.get("name") or "").strip(),
        }
        players.append(entry)
        by_key[pid] = entry
        by_key[num] = entry

    raw_passes = formation.get("passes") or formation.get("arrows") or formation.get("links") or []
    passes: list[dict[str, Any]] = []
    for p_idx, ps in enumerate(raw_passes):
        at_s = float(ps.get("at_sec", ps.get("time_sec", ps.get("start_sec", ps.get("t", 0.35 + p_idx * 0.65)))))
        p_dur = float(ps.get("duration_sec", min(1.15, max(0.55, (duration_sec - at_s) * 0.65))))
        passes.append(
            {
                "from": ps.get("from"),
                "to": ps.get("to"),
                "at_sec": max(0.0, at_s),
                "duration_sec": max(0.25, p_dur),
                "arc": float(ps.get("arc", 0.065)),
                "style": str(ps.get("style") or "pass").lower(),
                "color": _parse_hex_rgb(ps.get("color", "#FFD400"), (255, 212, 0)),
            }
        )

    return {
        "title": str(formation.get("title") or "").strip(),
        "weather": str(formation.get("weather") or "clear").strip().lower(),
        "players": players,
        "by_key": by_key,
        "passes": passes,
    }


def _player_pos_at(p: dict[str, Any], t_sec: float) -> tuple[float, float]:
    if p["x0"] == p["x1"] and p["y0"] == p["y1"]:
        return p["x0"], p["y0"]
    span = max(0.15, p["move_end_sec"] - p["move_start_sec"])
    prog = smoothstep((t_sec - p["move_start_sec"]) / span)
    return p["x0"] + (p["x1"] - p["x0"]) * prog, p["y0"] + (p["y1"] - p["y0"]) * prog


def _resolve_endpoint_uv(ref: Any, by_key: dict[str, dict[str, Any]], t_sec: float) -> tuple[float, float] | None:
    if isinstance(ref, (list, tuple)) and len(ref) >= 2:
        return _norm_pitch_coord(ref[0]), _norm_pitch_coord(ref[1])
    if isinstance(ref, dict) and "x" in ref and "y" in ref:
        return _norm_pitch_coord(ref["x"]), _norm_pitch_coord(ref["y"])
    key = str(ref)
    if key in by_key:
        return _player_pos_at(by_key[key], t_sec)
    return None


def _build_25d_pitch_base(width: int, height: int, title: str = "", weather: str = "clear") -> Image.Image:
    """Render 2x-supersampled 2.5D tactical football pitch backdrop."""
    ss = 2
    W, H = width * ss, height * ss
    bg = Image.new("RGBA", (W, H), (10, 15, 22, 255))
    draw = ImageDraw.Draw(bg)

    # Subtle stadium floodlight glow at top-center
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow)
    gdraw.ellipse((int(W * 0.12), int(-H * 0.15), int(W * 0.88), int(H * 0.75)), fill=(28, 56, 72, 90))
    glow = glow.filter(ImageFilter.GaussianBlur(radius=48 * ss))
    bg.alpha_composite(glow)
    draw = ImageDraw.Draw(bg)

    def proj(u: float, v: float) -> tuple[float, float]:
        sx, sy, _ = _project_pitch_25d(u, v, W, H)
        return (sx, sy)

    # 3D turf slab thickness (front lip under near touchline)
    p_bl = proj(0.0, 1.0)
    p_br = proj(1.0, 1.0)
    lip_h = int(14 * ss)
    draw.polygon(
        [p_bl, p_br, (p_br[0], p_br[1] + lip_h), (p_bl[0], p_bl[1] + lip_h)],
        fill=(18, 38, 24, 255),
    )

    # 12 alternating mowed turf stripes
    n_stripes = 12
    for i in range(n_stripes):
        u0 = i / float(n_stripes)
        u1 = (i + 1) / float(n_stripes)
        col = (29, 82, 46, 255) if i % 2 == 0 else (35, 94, 53, 255)
        if weather == "snow":
            col = (54, 96, 68, 255) if i % 2 == 0 else (62, 106, 76, 255)
        draw.polygon([proj(u0, 0.0), proj(u1, 0.0), proj(u1, 1.0), proj(u0, 1.0)], fill=col)

    line_col = (242, 247, 244, 222)
    lw = max(2, int(2.4 * ss))

    def draw_pitch_poly(pts_uv: list[tuple[float, float]], closed: bool = False) -> None:
        pts = [proj(u, v) for u, v in pts_uv]
        if closed:
            pts.append(pts[0])
        draw.line(pts, fill=line_col, width=lw, joint="curve")

    # Outer boundary + halfway line
    draw_pitch_poly([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], closed=True)
    draw_pitch_poly([(0.5, 0.0), (0.5, 1.0)])

    # Perspective center circle & center spot
    circle_uv = [
        (0.5 + 0.088 * math.cos(2 * math.pi * k / 48), 0.5 + 0.135 * math.sin(2 * math.pi * k / 48))
        for k in range(49)
    ]
    draw_pitch_poly(circle_uv)
    csx, csy = proj(0.5, 0.5)
    draw.ellipse((csx - 4 * ss, csy - 3 * ss, csx + 4 * ss, csy + 3 * ss), fill=line_col)

    # Left & right penalty boxes + 6-yard boxes + 2.5D goals
    for side in (0, 1):
        u_edge = 0.0 if side == 0 else 1.0
        d_pen = 0.155 if side == 0 else -0.155
        d_six = 0.055 if side == 0 else -0.055
        d_goal = -0.024 if side == 0 else 0.024

        draw_pitch_poly([(u_edge, 0.21), (u_edge + d_pen, 0.21), (u_edge + d_pen, 0.79), (u_edge, 0.79)])
        draw_pitch_poly([(u_edge, 0.36), (u_edge + d_six, 0.36), (u_edge + d_six, 0.64), (u_edge, 0.64)])

        psx, psy = proj(u_edge + (0.105 if side == 0 else -0.105), 0.5)
        draw.ellipse((psx - 3 * ss, psy - 2 * ss, psx + 3 * ss, psy + 2 * ss), fill=line_col)

        # 2.5D Goal frame (extruded upward in screen Y)
        g0 = proj(u_edge, 0.44)
        g1 = proj(u_edge, 0.56)
        gb0 = proj(u_edge + d_goal, 0.44)
        gb1 = proj(u_edge + d_goal, 0.56)
        post_h = 22 * ss
        goal_col = (255, 255, 255, 215)
        net_col = (210, 225, 230, 85)
        draw.polygon([g0, gb0, (gb0[0], gb0[1] - post_h), (g0[0], g0[1] - post_h)], fill=net_col)
        draw.polygon([g1, gb1, (gb1[0], gb1[1] - post_h), (g1[0], g1[1] - post_h)], fill=net_col)
        draw.line([g0, (g0[0], g0[1] - post_h), (g1[0], g1[1] - post_h), g1], fill=goal_col, width=lw)

    if weather == "snow":
        rng = random.Random(2018)
        for _ in range(180):
            sx_f = rng.randint(int(W * 0.06), int(W * 0.94))
            sy_f = rng.randint(int(H * 0.08), int(H * 0.80))
            rr = rng.randint(1 * ss, 3 * ss)
            draw.ellipse((sx_f - rr, sy_f - rr, sx_f + rr, sy_f + rr), fill=(245, 250, 255, rng.randint(70, 155)))

    if title:
        f_title = _load_font(_FONT_HEAVY_CANDIDATES, int(height * 0.030 * ss))
        bb = draw.textbbox((0, 0), title.upper(), font=f_title)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        px0 = int(W * 0.06)
        py0 = int(H * 0.045)
        draw.rounded_rectangle(
            (px0, py0, px0 + tw + 36 * ss, py0 + th + 20 * ss),
            radius=8 * ss,
            fill=(14, 22, 32, 220),
            outline=(255, 212, 0, 195),
            width=2 * ss,
        )
        draw.text((px0 + 18 * ss, py0 + 8 * ss - bb[1]), title.upper(), font=f_title, fill=(248, 250, 252, 255))

    return bg.resize((width, height), Image.Resampling.LANCZOS)


def _bezier_quad(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    t: float,
) -> tuple[float, float]:
    omt = 1.0 - t
    return (
        omt * omt * p0[0] + 2.0 * omt * t * p1[0] + t * t * p2[0],
        omt * omt * p0[1] + 2.0 * omt * t * p1[1] + t * t * p2[1],
    )


def export_formation_svg(spec: dict[str, Any], out_svg: Path, width: int = 1920, height: int = 1080, t_sec: float = 2.2) -> Path:
    """Export standalone W3C SVG vector snapshot of the 2.5D tactical pitch, jersey tokens, and glowing arrows."""
    out_svg.parent.mkdir(parents=True, exist_ok=True)

    def proj(u: float, v: float) -> tuple[float, float, float]:
        return _project_pitch_25d(u, v, width, height)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">',
        "<defs>",
        '<filter id="passGlow" x="-30%" y="-30%" width="160%" height="160%">',
        '<feGaussianBlur stdDeviation="6" result="blur"/>',
        "<feMerge><feMergeNode in=\"blur\"/><feMergeNode in=\"SourceGraphic\"/></feMerge>",
        "</filter>",
        "</defs>",
        f'<rect width="{width}" height="{height}" fill="#0A0F16"/>',
    ]

    # Turf stripes
    for i in range(12):
        u0, u1 = i / 12.0, (i + 1) / 12.0
        fill = "#1D522E" if i % 2 == 0 else "#235E35"
        pts = " ".join(f"{proj(u, v)[0]:.1f},{proj(u, v)[1]:.1f}" for u, v in [(u0, 0), (u1, 0), (u1, 1), (u0, 1)])
        parts.append(f'<polygon points="{pts}" fill="{fill}"/>')

    # Pitch outline & halfway line
    b_pts = " ".join(f"{proj(u, v)[0]:.1f},{proj(u, v)[1]:.1f}" for u, v in [(0, 0), (1, 0), (1, 1), (0, 1)])
    parts.append(f'<polygon points="{b_pts}" fill="none" stroke="#F2F7F4" stroke-opacity="0.88" stroke-width="2.5"/>')
    h0, h1 = proj(0.5, 0.0), proj(0.5, 1.0)
    parts.append(
        f'<line x1="{h0[0]:.1f}" y1="{h0[1]:.1f}" x2="{h1[0]:.1f}" y2="{h1[1]:.1f}" '
        'stroke="#F2F7F4" stroke-opacity="0.88" stroke-width="2.2"/>'
    )

    # Glowing passes
    for ps in spec["passes"]:
        uv0 = _resolve_endpoint_uv(ps["from"], spec["by_key"], ps["at_sec"])
        uv1 = _resolve_endpoint_uv(ps["to"], spec["by_key"], t_sec)
        if not uv0 or not uv1:
            continue
        x0, y0, _ = proj(*uv0)
        x2, y2, _ = proj(*uv1)
        cx = (x0 + x2) * 0.5
        cy = (y0 + y2) * 0.5 - ps["arc"] * height
        r, g, b = ps["color"]
        col_hex = f"#{r:02X}{g:02X}{b:02X}"
        parts.append(
            f'<path d="M {x0:.1f} {y0:.1f} Q {cx:.1f} {cy:.1f} {x2:.1f} {y2:.1f}" '
            f'fill="none" stroke="{col_hex}" stroke-width="6" stroke-linecap="round" filter="url(#passGlow)"/>'
        )
        ang = math.atan2(y2 - cy, x2 - cx)
        ah = 18.0
        ax1, ay1 = x2 - ah * math.cos(ang - 0.48), y2 - ah * math.sin(ang - 0.48)
        ax2, ay2 = x2 - ah * math.cos(ang + 0.48), y2 - ah * math.sin(ang + 0.48)
        parts.append(
            f'<polygon points="{x2:.1f},{y2:.1f} {ax1:.1f},{ay1:.1f} {ax2:.1f},{ay2:.1f}" '
            f'fill="{col_hex}" filter="url(#passGlow)"/>'
        )

    # Player tokens (sorted back-to-front by screen Y)
    projected_players = []
    for p in spec["players"]:
        u, v = _player_pos_at(p, t_sec)
        sx, sy, sc = proj(u, v)
        projected_players.append((sy, sx, sc, p))
    projected_players.sort(key=lambda item: item[0])

    base_r = min(width, height) * 0.025
    for sy, sx, sc, p in projected_players:
        rad = base_r * sc
        r, g, b = p["color"]
        col_hex = f"#{r:02X}{g:02X}{b:02X}"
        num_esc = html.escape(p["number"])
        parts.append(f'<ellipse cx="{sx:.1f}" cy="{sy + rad * 0.55:.1f}" rx="{rad * 1.05:.1f}" ry="{rad * 0.48:.1f}" fill="#000000" fill-opacity="0.45"/>')
        parts.append(f'<circle cx="{sx:.1f}" cy="{sy:.1f}" r="{rad:.1f}" fill="{col_hex}" stroke="#F8FAFC" stroke-width="3"/>')
        parts.append(
            f'<text x="{sx:.1f}" y="{sy + rad * 0.36:.1f}" text-anchor="middle" '
            f'fill="#FFFFFF" font-family="Montserrat, Be Vietnam Pro, sans-serif" font-weight="800" font-size="{rad * 1.02:.1f}">{num_esc}</text>'
        )

    parts.append("</svg>\n")
    out_svg.write_text("\n".join(parts), encoding="utf-8")
    return out_svg


def render_formation_beat(
    formation: dict[str, Any],
    out_mp4: Path,
    *,
    duration_sec: float = DEFAULT_BEAT_CLIP_SEC,
    out_svg: Path | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
) -> dict[str, Any]:
    """Render one (B1) 2.5D Football Tactical Board beat MP4 clip + standalone vector `.svg`."""
    dur_s = max(1.5, float(duration_sec))
    frames = max(2, int(round(dur_s * fps)))
    spec = _normalize_formation_spec(formation, dur_s)

    svg_path = out_svg or out_mp4.with_suffix(".svg")
    export_formation_svg(spec, svg_path, width=width, height=height, t_sec=dur_s * 0.82)

    pitch_base = _build_25d_pitch_base(width, height, title=spec["title"], weather=spec["weather"])
    base_r = min(width, height) * (0.028 if height > width else 0.025)
    font_cache: dict[int, Any] = {}
    f_lbl = _load_font(_FONT_BOLD_CANDIDATES, max(14, int(min(width, height) * 0.018)))

    def get_num_font(px_sz: int) -> Any:
        if px_sz not in font_cache:
            font_cache[px_sz] = _load_font(_FONT_HEAVY_CANDIDATES, px_sz)
        return font_cache[px_sz]

    proc = _open_ffmpeg_rawvideo_writer(out_mp4, width, height, fps)
    assert proc.stdin is not None
    try:
        denom = float(max(1, frames - 1))
        for f_idx in range(frames):
            t_sec = (f_idx / denom) * dur_s
            frame = pitch_base.copy()

            # 1. Glowing pass/shot arrows layer (2x supersampled glow + crisp core)
            glow_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            gdraw = ImageDraw.Draw(glow_layer)
            core_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            cdraw = ImageDraw.Draw(core_layer)

            has_active_arrow = False
            for ps in spec["passes"]:
                if t_sec < ps["at_sec"]:
                    continue
                uv0 = _resolve_endpoint_uv(ps["from"], spec["by_key"], ps["at_sec"])
                uv1 = _resolve_endpoint_uv(ps["to"], spec["by_key"], min(t_sec, ps["at_sec"] + ps["duration_sec"]))
                if not uv0 or not uv1:
                    continue
                has_active_arrow = True
                prog = smoothstep((t_sec - ps["at_sec"]) / ps["duration_sec"])
                if prog <= 0.01:
                    continue

                x0, y0, _ = _project_pitch_25d(uv0[0], uv0[1], width, height)
                x2, y2, sc2 = _project_pitch_25d(uv1[0], uv1[1], width, height)
                ctrl = ((x0 + x2) * 0.5, (y0 + y2) * 0.5 - ps["arc"] * height)

                n_seg = max(6, int(36 * prog))
                pts = [_bezier_quad((x0, y0), ctrl, (x2, y2), (k / 36.0)) for k in range(n_seg + 1)]
                pts[-1] = _bezier_quad((x0, y0), ctrl, (x2, y2), prog)

                r_c, g_c, b_c = ps["color"]
                if len(pts) >= 2:
                    gdraw.line(pts, fill=(r_c, g_c, b_c, 225), width=14, joint="curve")
                    cdraw.line(pts, fill=(r_c, g_c, b_c, 250), width=6, joint="curve")
                    cdraw.line(pts, fill=(255, 252, 230, 240), width=2, joint="curve")

                    tip_x, tip_y = pts[-1]
                    prev_x, prev_y = pts[-2]
                    ang = math.atan2(tip_y - prev_y, tip_x - prev_x)
                    ah = 19.0 * sc2
                    head = [
                        (tip_x + 3.0 * math.cos(ang), tip_y + 3.0 * math.sin(ang)),
                        (tip_x - ah * math.cos(ang - 0.50), tip_y - ah * math.sin(ang - 0.50)),
                        (tip_x - ah * math.cos(ang + 0.50), tip_y - ah * math.sin(ang + 0.50)),
                    ]
                    gdraw.polygon(head, fill=(r_c, g_c, b_c, 235))
                    cdraw.polygon(head, fill=(255, 244, 185, 255))

                    # Expanding target pulse ring on arrival
                    if prog >= 0.92:
                        after = min(1.0, (t_sec - (ps["at_sec"] + ps["duration_sec"] * 0.92)) / 0.65)
                        pr = base_r * sc2 * (1.25 + 0.85 * after)
                        alpha_p = int(210 * (1.0 - after * 0.7))
                        cdraw.ellipse(
                            (x2 - pr, y2 - pr * 0.62, x2 + pr, y2 + pr * 0.62),
                            outline=(r_c, g_c, b_c, alpha_p),
                            width=3,
                        )

            if has_active_arrow:
                bbox_g = glow_layer.getbbox()
                if bbox_g is not None:
                    gx0 = max(0, bbox_g[0] - 20)
                    gy0 = max(0, bbox_g[1] - 20)
                    gx1 = min(width, bbox_g[2] + 20)
                    gy1 = min(height, bbox_g[3] + 20)
                    blurred_sub = glow_layer.crop((gx0, gy0, gx1, gy1)).filter(ImageFilter.GaussianBlur(radius=8))
                    frame.alpha_composite(blurred_sub, (gx0, gy0))
                frame.alpha_composite(core_layer)

            # 2. 2.5D Player jersey discs sorted back-to-front
            tok_layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            tdraw = ImageDraw.Draw(tok_layer)
            proj_list = []
            for p in spec["players"]:
                u, v = _player_pos_at(p, t_sec)
                sx, sy, sc = _project_pitch_25d(u, v, width, height)
                proj_list.append((sy, sx, sc, p))
            proj_list.sort(key=lambda item: item[0])

            for sy, sx, sc, p in proj_list:
                rad = base_r * sc
                # Contact shadow on turf
                tdraw.ellipse(
                    (sx - rad * 1.05, sy + rad * 0.25, sx + rad * 1.05, sy + rad * 1.05),
                    fill=(4, 8, 6, 145),
                )
                # 2.5D cylinder base rim
                r_c, g_c, b_c = p["color"]
                dark_c = (max(0, r_c - 55), max(0, g_c - 55), max(0, b_c - 55), 255)
                tdraw.ellipse((sx - rad, sy - rad + 4, sx + rad, sy + rad + 4), fill=dark_c)
                # Main jersey token face
                tdraw.ellipse(
                    (sx - rad, sy - rad, sx + rad, sy + rad),
                    fill=(r_c, g_c, b_c, 255),
                    outline=(246, 248, 250, 245),
                    width=max(2, int(round(2.8 * sc))),
                )
                f_num = get_num_font(max(13, int(round(rad * 1.02))))
                bb = tdraw.textbbox((0, 0), p["number"], font=f_num)
                tw, th = bb[2] - bb[0], bb[3] - bb[1]
                tdraw.text(
                    (sx - tw / 2.0, sy - th / 2.0 - bb[1] - 1),
                    p["number"],
                    font=f_num,
                    fill=(255, 255, 255, 255),
                )
                if p["label"]:
                    lbb = tdraw.textbbox((0, 0), p["label"], font=f_lbl)
                    lw_t, lh_t = lbb[2] - lbb[0], lbb[3] - lbb[1]
                    lx = sx - lw_t / 2.0
                    ly = sy - rad - lh_t - 12
                    tdraw.rounded_rectangle(
                        (lx - 8, ly - 3, lx + lw_t + 8, ly + lh_t + 5),
                        radius=6,
                        fill=(10, 15, 22, 205),
                        outline=(255, 255, 255, 95),
                        width=1,
                    )
                    tdraw.text((lx, ly - lbb[1]), p["label"], font=f_lbl, fill=(244, 247, 250, 250))

            frame.alpha_composite(tok_layer)

            # Gentle tactical camera push-in (1.000 -> 1.022)
            z = 1.0 + 0.022 * gentle_zoom_ease(f_idx / denom)
            box = subpixel_crop_box(width, height, width, height, z)
            out_rgb = frame.convert("RGB").resize((width, height), Image.Resampling.BICUBIC, box=box)
            proc.stdin.write(out_rgb.tobytes())
    finally:
        _close_ffmpeg_writer(proc)

    return {
        "template": "B1_formation",
        "out_mp4": str(out_mp4),
        "out_svg": str(svg_path),
        "duration_sec": round(dur_s, 3),
        "resolution": f"{width}x{height}",
        "fps": fps,
        "players_count": len(spec["players"]),
        "passes_count": len(spec["passes"]),
        "bytes": out_mp4.stat().st_size,
        "sha256": _sha256_file(out_mp4),
    }


# ============================================================================
# (D_HUD) WHAT-IF 9:16 DYNAMIC HUD + FLOW 24fps -> 30fps CFR NORMALIZER (#6835)
# ============================================================================


def probe_video_stream(path: Path) -> dict[str, Any]:
    """Probe primary video/audio stream metadata via ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        "-show_format",
        str(path),
    ]
    raw = subprocess.check_output(cmd, text=True)
    data = json.loads(raw)
    streams = data.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if vstream is None:
        raise ValueError(f"Không tìm thấy video stream trong {path}")
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur_raw = (data.get("format") or {}).get("duration") or vstream.get("duration") or 0.0
    return {
        "width": int(vstream.get("width") or 0),
        "height": int(vstream.get("height") or 0),
        "codec_name": str(vstream.get("codec_name") or ""),
        "pix_fmt": str(vstream.get("pix_fmt") or ""),
        "r_frame_rate": str(vstream.get("r_frame_rate") or ""),
        "avg_frame_rate": str(vstream.get("avg_frame_rate") or ""),
        "duration_sec": round(float(dur_raw), 3),
        "has_audio": astream is not None,
    }


def normalize_flow_clip_to_30fps(
    src_mp4: Path,
    out_mp4: Path,
    *,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    duration_sec: float | None = None,
    keep_audio: bool = True,
    crf: int = 19,
    preset: str = "veryfast",
) -> dict[str, Any]:
    """Normalize a Google Flow 3D clip (e.g. 24fps) to exact target resolution & 30fps CFR H.264."""
    if not src_mp4.is_file():
        raise FileNotFoundError(f"Không tìm thấy clip Flow nguồn: {src_mp4}")
    info = probe_video_stream(src_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    fps_filter = f"minterpolate=fps={fps}:mi_mode=blend" if info["r_frame_rate"] != f"{fps}/1" else f"fps={fps}"
    vf_parts = [
        f"scale={width}:{height}:force_original_aspect_ratio=increase",
        f"crop={width}:{height}",
        fps_filter,
        "setsar=1",
    ]
    if duration_sec is not None and float(duration_sec) > info["duration_sec"] + 0.05:
        pad_s = float(duration_sec) - info["duration_sec"]
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_s:.3f}")

    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(src_mp4),
        "-map",
        "0:v:0",
    ]
    use_audio = keep_audio and info["has_audio"]
    if use_audio:
        cmd += ["-map", "0:a:0"]
    cmd += [
        "-vf",
        ",".join(vf_parts),
        "-r",
        str(fps),
        "-fps_mode",
        "cfr",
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
    ]
    if use_audio:
        cmd += ["-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k"]
    else:
        cmd += ["-an"]
    if duration_sec is not None:
        cmd += ["-t", f"{max(0.5, float(duration_sec)):.3f}"]
    cmd.append(str(out_mp4))
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    out_info = probe_video_stream(out_mp4)
    return {
        "template": "D_HUD_flow_normalized",
        "source_mp4": str(src_mp4),
        "source_r_frame_rate": info["r_frame_rate"],
        "out_mp4": str(out_mp4),
        "resolution": f"{out_info['width']}x{out_info['height']}",
        "fps": fps,
        "r_frame_rate": out_info["r_frame_rate"],
        "avg_frame_rate": out_info["avg_frame_rate"],
        "pix_fmt": out_info["pix_fmt"],
        "codec_name": out_info["codec_name"],
        "duration_sec": out_info["duration_sec"],
        "has_audio": out_info["has_audio"],
        "bytes": out_mp4.stat().st_size,
        "sha256": _sha256_file(out_mp4),
    }


def infer_primary_hud_motion(hud: dict[str, Any]) -> str:
    """Enforce strictly 1 primary motion per D_HUD beat (spec #6825 section 2.4)."""
    explicit = str(hud.get("primary_motion") or "").strip().lower()
    if not explicit:
        raise ValueError("Block 'hud' bắt buộc khai báo 'primary_motion'")
    if "+" in explicit or "," in explicit:
        raise ValueError(
            f"Mỗi beat D_HUD chỉ được phép có 1 chuyển động chính, nhận được primary_motion={explicit!r}"
        )
    if explicit not in ALLOWED_HUD_MOTIONS:
        raise ValueError(
            f"primary_motion D_HUD không hợp lệ: {explicit!r}. Chỉ chấp nhận {ALLOWED_HUD_MOTIONS}"
        )
    return explicit


def _format_animated_metric(metric_text: str, prog: float) -> str:
    """Animate the first numeric token in `hud_metric` (e.g. '1.670 km/h' -> '835 km/h')."""
    if not metric_text:
        return ""
    m = re.search(r"(\d+(?:[.,]\d+)?)", metric_text)
    if not m:
        return metric_text
    raw_num = m.group(1)
    is_vi_thousands = bool(re.fullmatch(r"\d{1,3}(?:\.\d{3})+", raw_num))
    if is_vi_thousands:
        target = int(raw_num.replace(".", ""))
        cur = int(round(target * prog))
        formatted = f"{cur:,}".replace(",", ".")
    elif "." in raw_num or "," in raw_num:
        sep = "," if "," in raw_num else "."
        dec_places = len(raw_num.split(sep, 1)[1])
        target_f = float(raw_num.replace(",", "."))
        formatted = f"{target_f * prog:.{dec_places}f}".replace(".", sep)
    else:
        target_i = int(raw_num)
        width_z = len(raw_num) if raw_num.startswith("0") and len(raw_num) > 1 else 0
        cur_i = int(round(target_i * prog))
        formatted = f"{cur_i:0{width_z}d}" if width_z else str(cur_i)
    return metric_text[: m.start()] + formatted + metric_text[m.end() :]


def _draw_hud_overlay_layer(
    width: int,
    height: int,
    *,
    hud_label: str,
    hud_metric: str,
    primary_motion: str,
    prog: float,
    t_sec: float,
) -> Image.Image:
    """Draw translucent sci-fi/editorial 9:16 HUD telemetry overlay clearing bottom 22% ASS safe zone."""
    layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)

    cyan = (45, 226, 230, 235)
    cyan_soft = (45, 226, 230, 120)
    amber = (255, 196, 54, 245)
    panel_bg = (9, 16, 28, 188)

    pad_x = int(width * 0.055)
    top_y = int(height * 0.065)
    safe_bot_y = int(height * 0.74)

    # Corner targeting brackets (animated subtle breathing)
    b_len = int(width * 0.055)
    b_inset = int(round(4 * math.sin(t_sec * 4.0)))
    bx0, by0 = pad_x + b_inset, top_y + b_inset
    bx1, by1 = width - pad_x - b_inset, safe_bot_y - b_inset
    bw = 4
    for (cx, cy, dx, dy) in (
        (bx0, by0, 1, 1),
        (bx1, by0, -1, 1),
        (bx0, by1, 1, -1),
        (bx1, by1, -1, -1),
    ):
        draw.line((cx, cy, cx + dx * b_len, cy), fill=cyan, width=bw)
        draw.line((cx, cy, cx, cy + dy * b_len), fill=cyan, width=bw)

    # Top telemetry header pill
    f_lbl = _load_font(_FONT_HEAVY_CANDIDATES, max(26, int(width * 0.036)))
    f_tag = _load_font(_FONT_BOLD_CANDIDATES, max(18, int(width * 0.020)))
    f_metric = _load_font(_FONT_HEAVY_CANDIDATES, max(38, int(width * 0.054)))

    lbl_upper = unicodedata.normalize("NFC", hud_label).strip().upper()
    lbb = draw.textbbox((0, 0), lbl_upper, font=f_lbl)
    lw, lh = lbb[2] - lbb[0], lbb[3] - lbb[1]
    hdr_x0 = pad_x + 16
    hdr_y0 = top_y + 18
    hdr_w = min(width - 2 * hdr_x0, max(lw + 76, int(width * 0.56)))
    hdr_h = lh + 54

    draw.rounded_rectangle(
        (hdr_x0, hdr_y0, hdr_x0 + hdr_w, hdr_y0 + hdr_h),
        radius=12,
        fill=panel_bg,
        outline=cyan,
        width=2,
    )
    # Left glowing accent stripe
    draw.rounded_rectangle(
        (hdr_x0 + 10, hdr_y0 + 10, hdr_x0 + 18, hdr_y0 + hdr_h - 10),
        radius=4,
        fill=amber,
    )
    draw.text((hdr_x0 + 32, hdr_y0 + 8), "TELEMETRY // D-HUD", font=f_tag, fill=cyan)
    draw.text((hdr_x0 + 32, hdr_y0 + 34 - lbb[1]), lbl_upper, font=f_lbl, fill=(246, 250, 255, 255))

    # Animated signal meter bars on top-right
    bar_x0 = width - pad_x - 76
    bar_y0 = hdr_y0 + 14
    for idx in range(5):
        bh = 10 + idx * 6
        active = (prog * 5.0 + 0.4 * math.sin(t_sec * 6.0 + idx)) >= idx
        bcol = cyan if active else (70, 96, 118, 120)
        draw.rectangle(
            (bar_x0 + idx * 12, bar_y0 + 36 - bh, bar_x0 + idx * 12 + 7, bar_y0 + 36),
            fill=bcol,
        )

    # Animated telemetry metric card (upper-mid, clearing bottom ASS zone)
    if hud_metric:
        shown_metric = (
            _format_animated_metric(hud_metric, smoothstep(min(1.0, prog * 1.25)))
            if primary_motion == "hud_counter"
            else hud_metric
        )
        mbb = draw.textbbox((0, 0), shown_metric, font=f_metric)
        mw, mh = mbb[2] - mbb[0], mbb[3] - mbb[1]
        card_w = min(width - 2 * hdr_x0, max(mw + 64, int(width * 0.48)))
        card_h = mh + 52
        card_x0 = hdr_x0
        card_y0 = hdr_y0 + hdr_h + 18
        draw.rounded_rectangle(
            (card_x0, card_y0, card_x0 + card_w, card_y0 + card_h),
            radius=12,
            fill=(11, 20, 34, 198),
            outline=amber,
            width=2,
        )
        draw.text((card_x0 + 28, card_y0 + 16 - mbb[1]), shown_metric, font=f_metric, fill=amber)
        # Progress gauge bar inside metric card
        g_x0 = card_x0 + 28
        g_x1 = card_x0 + card_w - 28
        g_y = card_y0 + card_h - 16
        draw.rounded_rectangle((g_x0, g_y - 4, g_x1, g_y + 4), radius=4, fill=(40, 62, 84, 180))
        fill_x1 = g_x0 + max(8, int((g_x1 - g_x0) * smoothstep(min(1.0, prog * 1.15))))
        draw.rounded_rectangle((g_x0, g_y - 4, fill_x1, g_y + 4), radius=4, fill=cyan)

    # Subtle horizon tick marks on left/right edges
    mid_y = int(height * 0.48)
    for k in range(-3, 4):
        ty = mid_y + k * 34
        tlen = 24 if k == 0 else 12
        draw.line((pad_x, ty, pad_x + tlen, ty), fill=cyan_soft, width=2)
        draw.line((width - pad_x - tlen, ty, width - pad_x, ty), fill=cyan_soft, width=2)

    return layer


def render_d_hud_beat(
    hud: dict[str, Any],
    out_mp4: Path,
    *,
    beat_text: str = "",
    duration_sec: float = DEFAULT_BEAT_CLIP_SEC,
    assets_dir: Path | None = None,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
    crf: int = 19,
    preset: str = "veryfast",
) -> dict[str, Any]:
    """Render one (D_HUD) 9:16 What-If beat MP4 clip (1080x1920@30fps CFR)."""
    dur_s = max(1.5, float(hud.get("clip_duration_sec") or duration_sec))
    source_mode = str(hud.get("source_mode") or "").strip()
    if source_mode not in ALLOWED_HUD_SOURCE_MODES:
        raise ValueError(
            f"source_mode D_HUD không hợp lệ: {source_mode!r}. Chỉ chấp nhận {ALLOWED_HUD_SOURCE_MODES}"
        )
    primary_motion = infer_primary_hud_motion(hud)
    if source_mode == "still_to_hud_motion" and primary_motion == "flow_passthrough":
        raise ValueError("source_mode='still_to_hud_motion' không được dùng primary_motion='flow_passthrough' (M-12)")

    hud_label = unicodedata.normalize("NFC", str(hud.get("hud_label") or "").strip())
    if not hud_label:
        raise ValueError("Block 'hud' bắt buộc có 'hud_label' không rỗng")
    if len(hud_label) > MAX_HUD_LABEL_CHARS:
        raise ValueError(
            f"hud_label vượt quá {MAX_HUD_LABEL_CHARS} ký tự ({len(hud_label)}): {hud_label!r}"
        )
    hud_metric = unicodedata.normalize("NFC", str(hud.get("hud_metric") or "").strip())
    hud_cps = round(len(hud_label) / dur_s, 2)

    raw_asset = str(hud.get("source_asset") or "").strip()
    if not raw_asset:
        raise ValueError("Block 'hud' bắt buộc có 'source_asset'")
    asset_path = Path(raw_asset)
    if not asset_path.is_file() and assets_dir is not None:
        cand = assets_dir / raw_asset
        if not cand.is_file():
            cand = assets_dir / Path(raw_asset).name
        asset_path = cand
    if not asset_path.is_file():
        raise FileNotFoundError(f"Không tìm thấy source_asset cho D_HUD: {raw_asset}")

    expected_sha = str(hud.get("source_asset_sha256") or "").strip().lower()
    if expected_sha:
        actual_sha = _sha256_file(asset_path)
        if actual_sha != expected_sha:
            raise ValueError(f"source_asset SHA-256 mismatch ({asset_path.name}): {actual_sha} != {expected_sha}")

    if source_mode == "flow_3d_clip":
        if primary_motion == "flow_passthrough":
            res = normalize_flow_clip_to_30fps(
                asset_path,
                out_mp4,
                width=width,
                height=height,
                fps=fps,
                duration_sec=hud.get("clip_duration_sec"),
                keep_audio=True,
                crf=crf,
                preset=preset,
            )
            res.update(
                {
                    "template": "D_HUD",
                    "source_mode": source_mode,
                    "primary_motion": primary_motion,
                    "hud_label": hud_label,
                    "hud_metric": hud_metric,
                    "hud_cps": hud_cps,
                }
            )
            return res

        # Normalize Flow 24fps->30fps first, then burn crisp HUD overlay while preserving 30fps CFR
        with tempfile.TemporaryDirectory(prefix="dhud_flow_") as td:
            td_path = Path(td)
            norm_mp4 = td_path / "flow_norm.mp4"
            norm_res = normalize_flow_clip_to_30fps(
                asset_path,
                norm_mp4,
                width=width,
                height=height,
                fps=fps,
                duration_sec=hud.get("clip_duration_sec"),
                keep_audio=True,
                crf=crf,
                preset=preset,
            )
            hud_png = td_path / "hud_overlay.png"
            overlay_img = _draw_hud_overlay_layer(
                width,
                height,
                hud_label=hud_label,
                hud_metric=hud_metric,
                primary_motion=primary_motion,
                prog=1.0,
                t_sec=1.0,
            )
            overlay_img.save(hud_png)
            out_mp4.parent.mkdir(parents=True, exist_ok=True)
            cmd = [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(norm_mp4),
                "-i",
                str(hud_png),
                "-filter_complex",
                f"[0:v][1:v]overlay=0:0:format=auto,fps={fps},format=yuv420p[v]",
                "-map",
                "[v]",
            ]
            if norm_res["has_audio"]:
                cmd += ["-map", "0:a:0", "-c:a", "copy"]
            else:
                cmd += ["-an"]
            cmd += [
                "-r",
                str(fps),
                "-fps_mode",
                "cfr",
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
                str(out_mp4),
            ]
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            out_info = probe_video_stream(out_mp4)
            return {
                "template": "D_HUD",
                "source_mode": source_mode,
                "primary_motion": primary_motion,
                "out_mp4": str(out_mp4),
                "resolution": f"{out_info['width']}x{out_info['height']}",
                "fps": fps,
                "r_frame_rate": out_info["r_frame_rate"],
                "duration_sec": out_info["duration_sec"],
                "has_audio": out_info["has_audio"],
                "hud_label": hud_label,
                "hud_metric": hud_metric,
                "hud_cps": hud_cps,
                "bytes": out_mp4.stat().st_size,
                "sha256": _sha256_file(out_mp4),
            }

    # source_mode == "still_to_hud_motion": 100% code-driven dynamic HUD motion from locked still
    with Image.open(asset_path) as raw_im:
        src_rgb = raw_im.convert("RGB")

    # Pre-scale base image with 12% margin for smooth 2.5D parallax & split_compare
    pad_scale = 1.12
    base_w = int(round(width * pad_scale))
    base_h = int(round(height * pad_scale))
    fit_box = subpixel_crop_box(src_rgb.width, src_rgb.height, base_w, base_h, 1.0)
    base_rgb = src_rgb.resize((base_w, base_h), Image.Resampling.LANCZOS, box=fit_box)

    # Pre-build blueprint/thermal alternate layer for split_compare
    alt_rgb: Image.Image | None = None
    if primary_motion == "split_compare":
        gray = ImageOps.grayscale(base_rgb)
        gray = ImageEnhance.Contrast(gray).enhance(1.45)
        alt_rgb = ImageOps.colorize(gray, black=(8, 22, 40), mid=(28, 130, 175), white=(190, 248, 255))

    # Pre-build subtle dark vignette + top/bottom contrast scrim so HUD text pops
    scrim = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    sdraw = ImageDraw.Draw(scrim)
    for y in range(int(height * 0.28)):
        alpha = int(145 * (1.0 - y / (height * 0.28)))
        sdraw.line((0, y, width, y), fill=(6, 12, 22, alpha))
    for y in range(int(height * 0.74), height):
        alpha = int(165 * ((y - height * 0.74) / (height * 0.26)))
        sdraw.line((0, y, width, y), fill=(6, 12, 22, alpha))

    frames = max(2, int(round(dur_s * fps)))
    proc = _open_ffmpeg_rawvideo_writer(out_mp4, width, height, fps, preset=preset, crf=crf)
    assert proc.stdin is not None
    try:
        denom = float(max(1, frames - 1))
        max_dx = base_w - width
        max_dy = base_h - height
        for f_idx in range(frames):
            frac = f_idx / denom
            t_sec = frac * dur_s
            ease = smoothstep(frac)

            if primary_motion == "parallax_zoom":
                z = 1.0 + 0.08 * gentle_zoom_ease(frac)
                crop_w = width / z
                crop_h = height / z
                ox = (base_w - crop_w) * (0.35 + 0.30 * ease)
                oy = (base_h - crop_h) * (0.55 - 0.16 * ease)
                bg_crop = base_rgb.resize(
                    (width, height),
                    Image.Resampling.BICUBIC,
                    box=(ox, oy, ox + crop_w, oy + crop_h),
                )
            elif primary_motion == "split_compare" and alt_rgb is not None:
                ox = int(round(max_dx * 0.5))
                oy = int(round(max_dy * 0.5))
                bg_crop = base_rgb.crop((ox, oy, ox + width, oy + height)).copy()
                alt_crop = alt_rgb.crop((ox, oy, ox + width, oy + height))
                wipe_x = max(1, min(width - 1, int(round(width * (0.12 + 0.76 * ease)))))
                bg_crop.paste(alt_crop.crop((0, 0, wipe_x, height)), (0, 0))
                wdraw = ImageDraw.Draw(bg_crop)
                wdraw.line((wipe_x, 0, wipe_x, height), fill=(45, 226, 230), width=5)
                wdraw.line((wipe_x - 2, 0, wipe_x - 2, height), fill=(255, 255, 255), width=2)
            else:  # hud_counter
                ox = int(round(max_dx * (0.42 + 0.16 * ease)))
                oy = int(round(max_dy * (0.50 - 0.08 * math.sin(frac * math.pi))))
                bg_crop = base_rgb.crop((ox, oy, ox + width, oy + height))

            frame_rgba = bg_crop.convert("RGBA")
            frame_rgba.alpha_composite(scrim)
            hud_layer = _draw_hud_overlay_layer(
                width,
                height,
                hud_label=hud_label,
                hud_metric=hud_metric,
                primary_motion=primary_motion,
                prog=frac,
                t_sec=t_sec,
            )
            frame_rgba.alpha_composite(hud_layer)
            proc.stdin.write(frame_rgba.convert("RGB").tobytes())
    finally:
        _close_ffmpeg_writer(proc)

    out_info = probe_video_stream(out_mp4)
    return {
        "template": "D_HUD",
        "source_mode": source_mode,
        "primary_motion": primary_motion,
        "out_mp4": str(out_mp4),
        "resolution": f"{out_info['width']}x{out_info['height']}",
        "fps": fps,
        "r_frame_rate": out_info["r_frame_rate"],
        "pix_fmt": out_info["pix_fmt"],
        "codec_name": out_info["codec_name"],
        "duration_sec": out_info["duration_sec"],
        "has_audio": out_info["has_audio"],
        "hud_label": hud_label,
        "hud_metric": hud_metric,
        "hud_cps": hud_cps,
        "bytes": out_mp4.stat().st_size,
        "sha256": _sha256_file(out_mp4),
    }


# ============================================================================
# EPISODE PRE-RENDERER -> SIDECAR `motion_plan.json` (0 changes to render.py)
# ============================================================================



def validate_evidence_links(beat: int, evidence: dict[str, Any]) -> None:
    """Reject sidecar links whose endpoints are missing from the same beat."""
    links = evidence.get("links") or []
    if not links:
        return
    pins = [str(pin["id"]) for pin in (evidence.get("pins") or []) if pin.get("id")]
    pin_ids = set(pins)
    if len(pin_ids) != len(pins):
        raise ValueError(f"Beat {beat:02d}: duplicate evidence pin IDs")
    for link in links:
        source = str(link.get("from") or "")
        target = str(link.get("to") or "")
        if source not in pin_ids or target not in pin_ids or source == target:
            raise ValueError(f"Beat {beat:02d}: invalid local evidence link {source!r} → {target!r}")


def pre_render_episode_motion(
    script_json: Path,
    out_dir: Path,
    *,
    sidecar_spec_json: Path | None = None,
    images_dir: Path | None = None,
    beat_timings_json: Path | None = None,
    stt_json: Path | None = None,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    default_clip_sec: float | None = None,
    max_evidence_beats: int = MAX_EVIDENCE_BEATS_PER_EPISODE,
    max_drift_sec: float = DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC,
) -> dict[str, Any]:
    """Scan `script.json` (and optional `sidecar_spec_json`) for `evidence` (A) and
    `formation` (B1) blocks, pre-render per-beat MP4 clips, and emit `motion_plan.json`
    compatible with `movie_life.render.load_motion_plan()` while preserving CĐ0 SHA-256.
    """
    script_sha_before = _sha256_file(script_json)
    script = json.loads(script_json.read_text(encoding="utf-8"))
    beats = script.get("beats") or []
    if not beats:
        raise ValueError(f"Không tìm thấy danh sách 'beats' trong {script_json}")

    # Optional sidecar overrides/additions so M-01 locked CĐ0 scripts need 0 byte edits
    sidecar_by_beat: dict[int, dict[str, Any]] = {}
    if sidecar_spec_json is not None and sidecar_spec_json.is_file():
        raw_sc = json.loads(sidecar_spec_json.read_text(encoding="utf-8"))
        entries = raw_sc.get("beats") if isinstance(raw_sc, dict) else raw_sc
        for item in entries or []:
            b_no = int(item.get("beat", item.get("id")))
            validate_evidence_links(b_no, item.get("evidence") or {})
            sidecar_by_beat[b_no] = item

    timings_by_beat: dict[int, dict[str, Any]] = {}
    if beat_timings_json is not None and beat_timings_json.is_file():
        for idx, t in enumerate(json.loads(beat_timings_json.read_text(encoding="utf-8")), start=1):
            b_no = int(t.get("beat", idx))
            timings_by_beat[b_no] = t

    stt_words: list[dict[str, Any]] | None = None
    if stt_json is not None and stt_json.is_file():
        raw_stt = json.loads(stt_json.read_text(encoding="utf-8"))
        stt_words = raw_stt.get("words") if isinstance(raw_stt, dict) else raw_stt

    # Collect target motion beats and enforce (A) cap <= max_evidence_beats
    tasks_to_render: list[tuple[int, str, dict[str, Any], dict[str, Any]]] = []
    evidence_count = 0
    for idx, beat in enumerate(beats, start=1):
        b_no = int(beat.get("beat", beat.get("id", idx)))
        sc = sidecar_by_beat.get(b_no, {})
        ev_block = sc.get("evidence") or beat.get("evidence")
        fm_block = sc.get("formation") or beat.get("formation")
        if ev_block and fm_block:
            raise ValueError(f"Beat {b_no} khai báo cả 'evidence' lẫn 'formation' — chỉ chọn 1 template/beat")
        if ev_block:
            evidence_count += 1
            tasks_to_render.append((b_no, "evidence", ev_block, beat))
        elif fm_block:
            tasks_to_render.append((b_no, "formation", fm_block, beat))

    if evidence_count > max_evidence_beats:
        raise ValueError(
            f"Vượt trần (A) Bàn hồ sơ: {evidence_count} beats > tối đa {max_evidence_beats} beat mấu chốt/tập (#3922/#3930)"
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    clips_dir = out_dir / "motion_clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    plan_clips: list[dict[str, Any]] = []
    for b_no, kind, block, beat in tasks_to_render:
        t_info = timings_by_beat.get(b_no)
        if t_info:
            b_start = float(t_info.get("start_sec", 0.0))
            b_dur_nominal = float(t_info.get("duration_sec", DEFAULT_BEAT_CLIP_SEC))
        else:
            b_start = float(beat.get("start_sec", beat.get("t_start", 0.0)))
            b_end = float(beat.get("end_sec", beat.get("t_end", b_start + DEFAULT_BEAT_CLIP_SEC)))
            b_dur_nominal = max(1.5, b_end - b_start)

        clip_dur = (
            float(block["clip_duration_sec"])
            if block.get("clip_duration_sec") is not None
            else (float(default_clip_sec) if default_clip_sec is not None else min(b_dur_nominal, DEFAULT_BEAT_CLIP_SEC))
        )
        beat_text = str(beat.get("narration_display") or beat.get("text") or "")

        if kind == "evidence":
            clip_rel = Path("motion_clips") / f"beat{b_no:02d}_evidence.mp4"
            res = render_evidence_beat(
                block,
                out_dir / clip_rel,
                beat_text=beat_text,
                beat_start_sec=b_start,
                duration_sec=clip_dur,
                images_dir=images_dir,
                stt_words=stt_words,
                width=width,
                height=height,
                fps=fps,
                max_drift_sec=max_drift_sec,
            )
            plan_clips.append(
                {
                    "beat": b_no,
                    "clip": clip_rel.as_posix(),
                    "template": res["template"],
                    "primary_motion": res["primary_motion"],
                    "duration_sec": res["duration_sec"],
                    "sha256": res["sha256"],
                    "sync_gate": res["sync_gate"],
                }
            )
        else:
            clip_rel = Path("motion_clips") / f"beat{b_no:02d}_formation.mp4"
            svg_rel = Path("motion_clips") / f"beat{b_no:02d}_formation.svg"
            res = render_formation_beat(
                block,
                out_dir / clip_rel,
                duration_sec=clip_dur,
                out_svg=out_dir / svg_rel,
                width=width,
                height=height,
                fps=fps,
            )
            plan_clips.append(
                {
                    "beat": b_no,
                    "clip": clip_rel.as_posix(),
                    "svg": svg_rel.as_posix(),
                    "template": res["template"],
                    "duration_sec": res["duration_sec"],
                    "sha256": res["sha256"],
                }
            )

    script_sha_after = _sha256_file(script_json)
    if script_sha_before != script_sha_after:
        raise RuntimeError(f"M-01 violation: script.json SHA-256 changed ({script_sha_before} -> {script_sha_after})")

    plan_payload = {
        "version": 1,
        "generator": "movie_life.motion_templates",
        "containsSyntheticMedia": True,
        "script_sha256": script_sha_after,
        "resolution": f"{width}x{height}",
        "fps": fps,
        "evidence_beats_count": evidence_count,
        "clips": plan_clips,
    }
    plan_path = out_dir / "motion_plan.json"
    plan_path.write_text(json.dumps(plan_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "motion_plan_path": str(plan_path),
        "script_sha256": script_sha_after,
        "clips_rendered": len(plan_clips),
        "evidence_beats_count": evidence_count,
        "clips": plan_clips,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Motion Documentary pre-renderer: (A) Bàn hồ sơ + (B1) Sa bàn 2.5D -> sidecar motion_plan.json"
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ev = sub.add_parser("evidence", help="Render 1 beat (A) Bàn hồ sơ động từ JSON block evidence")
    p_ev.add_argument("--spec-json", type=Path, required=True, help="File JSON chứa block evidence (hoặc inline JSON)")
    p_ev.add_argument("--out-mp4", type=Path, required=True)
    p_ev.add_argument("--beat-text", default="", help="Lời thoại narration_display của beat")
    p_ev.add_argument("--beat-start-sec", type=float, default=0.0)
    p_ev.add_argument("--duration-sec", type=float, default=DEFAULT_BEAT_CLIP_SEC)
    p_ev.add_argument("--images-dir", type=Path, default=None)
    p_ev.add_argument("--stt-json", type=Path, default=None, help="PhoWhisper word-timestamps JSON")
    p_ev.add_argument("--max-drift-sec", type=float, default=DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC)
    p_ev.add_argument("--width", type=int, default=1920)
    p_ev.add_argument("--height", type=int, default=1080)
    p_ev.add_argument("--fps", type=int, default=30)

    p_fm = sub.add_parser("formation", help="Render 1 beat (B1) Sa bàn bóng đá 2.5D (.mp4 + .svg) từ JSON block formation")
    p_fm.add_argument("--spec-json", type=Path, required=True, help="File JSON chứa block formation")
    p_fm.add_argument("--out-mp4", type=Path, required=True)
    p_fm.add_argument("--out-svg", type=Path, default=None)
    p_fm.add_argument("--duration-sec", type=float, default=DEFAULT_BEAT_CLIP_SEC)
    p_fm.add_argument("--width", type=int, default=1920)
    p_fm.add_argument("--height", type=int, default=1080)
    p_fm.add_argument("--fps", type=int, default=30)

    p_hud = sub.add_parser("d-hud", help="Render 1 beat (D_HUD) What-If 9:16 (1080x1920@30fps CFR)")
    p_hud.add_argument("--spec-json", type=Path, required=True, help="File JSON chứa block hud")
    p_hud.add_argument("--out-mp4", type=Path, required=True)
    p_hud.add_argument("--assets-dir", type=Path, default=None)
    p_hud.add_argument("--duration-sec", type=float, default=DEFAULT_BEAT_CLIP_SEC)
    p_hud.add_argument("--width", type=int, default=1080)
    p_hud.add_argument("--height", type=int, default=1920)
    p_hud.add_argument("--fps", type=int, default=30)

    p_nf = sub.add_parser("normalize-flow", help="Chuẩn hóa clip Flow 3D (24fps -> 30fps CFR 1080x1920)")
    p_nf.add_argument("--src-mp4", type=Path, required=True)
    p_nf.add_argument("--out-mp4", type=Path, required=True)
    p_nf.add_argument("--duration-sec", type=float, default=None)
    p_nf.add_argument("--width", type=int, default=1080)
    p_nf.add_argument("--height", type=int, default=1920)
    p_nf.add_argument("--fps", type=int, default=30)
    p_nf.add_argument("--strip-audio", action="store_true")

    p_pl = sub.add_parser("plan", help="Pre-render toàn bộ beat (A)/(B1) của tập và xuất sidecar motion_plan.json")
    p_pl.add_argument("--script-json", type=Path, required=True)
    p_pl.add_argument("--out-dir", type=Path, required=True)
    p_pl.add_argument("--sidecar-spec", type=Path, default=None, help="Sidecar JSON map beat->evidence/formation (giữ nguyên SHA-256 script.json cũ)")
    p_pl.add_argument("--images-dir", type=Path, default=None)
    p_pl.add_argument("--beat-timings", type=Path, default=None)
    p_pl.add_argument("--stt-json", type=Path, default=None)
    p_pl.add_argument("--clip-sec", type=float, default=None, help="Ghi đè thời lượng clip (mặc định 2.8s hoặc thời lượng beat)")
    p_pl.add_argument("--max-evidence-beats", type=int, default=MAX_EVIDENCE_BEATS_PER_EPISODE)
    p_pl.add_argument("--max-drift-sec", type=float, default=DEFAULT_MAX_HIGHLIGHT_DRIFT_SEC)
    p_pl.add_argument("--width", type=int, default=1920)
    p_pl.add_argument("--height", type=int, default=1080)
    p_pl.add_argument("--fps", type=int, default=30)

    args = parser.parse_args()
    if args.cmd == "evidence":
        ev = json.loads(args.spec_json.read_text(encoding="utf-8"))
        if "evidence" in ev and isinstance(ev["evidence"], dict):
            ev = ev["evidence"]
        stt_w = None
        if args.stt_json and args.stt_json.is_file():
            raw_s = json.loads(args.stt_json.read_text(encoding="utf-8"))
            stt_w = raw_s.get("words") if isinstance(raw_s, dict) else raw_s
        rep = render_evidence_beat(
            ev,
            args.out_mp4,
            beat_text=args.beat_text,
            beat_start_sec=args.beat_start_sec,
            duration_sec=args.duration_sec,
            images_dir=args.images_dir,
            stt_words=stt_w,
            width=args.width,
            height=args.height,
            fps=args.fps,
            max_drift_sec=args.max_drift_sec,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "formation":
        fm = json.loads(args.spec_json.read_text(encoding="utf-8"))
        if "formation" in fm and isinstance(fm["formation"], dict):
            fm = fm["formation"]
        rep = render_formation_beat(
            fm,
            args.out_mp4,
            duration_sec=args.duration_sec,
            out_svg=args.out_svg,
            width=args.width,
            height=args.height,
            fps=args.fps,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "d-hud":
        hud = json.loads(args.spec_json.read_text(encoding="utf-8"))
        if "hud" in hud and isinstance(hud["hud"], dict):
            hud = hud["hud"]
        rep = render_d_hud_beat(
            hud,
            args.out_mp4,
            duration_sec=args.duration_sec,
            assets_dir=args.assets_dir,
            width=args.width,
            height=args.height,
            fps=args.fps,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    elif args.cmd == "normalize-flow":
        rep = normalize_flow_clip_to_30fps(
            args.src_mp4,
            args.out_mp4,
            width=args.width,
            height=args.height,
            fps=args.fps,
            duration_sec=args.duration_sec,
            keep_audio=not args.strip_audio,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        rep = pre_render_episode_motion(
            args.script_json,
            args.out_dir,
            sidecar_spec_json=args.sidecar_spec,
            images_dir=args.images_dir,
            beat_timings_json=args.beat_timings,
            stt_json=args.stt_json,
            width=args.width,
            height=args.height,
            fps=args.fps,
            default_clip_sec=args.clip_sec,
            max_evidence_beats=args.max_evidence_beats,
            max_drift_sec=args.max_drift_sec,
        )
        print(json.dumps(rep, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
