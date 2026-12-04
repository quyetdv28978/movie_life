"""Unit & end-to-end smoke tests for channel intro/outro branding in CĐ4."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "benchmarks"))

from movie_life.branding import (  # noqa: E402
    build_intro_card,
    build_outro_card,
    detect_channel,
    pad_audio_for_intro_outro,
    render_branded_card_clip,
    resolve_channel_logo,
    shift_ass_timestamps,
)
from movie_life.render import (  # noqa: E402
    CTA_MARGIN_V_MULTIPLATFORM,
    MARGIN_LR_MULTIPLATFORM,
    SUB_MARGIN_V_MULTIPLATFORM,
    check_motion_smoothness,
    probe_media_duration,
    write_ass_subtitles,
)
from render_long_episode import (  # noqa: E402
    parse_ass_cues,
    resolve_shorts_highlights,
    run_long_episode_render,
    write_shorts_post_pack,
)


def _make_sine_wav(path: Path, duration_sec: float = 6.0) -> Path:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}:sample_rate=44100",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    return path


def test_detect_channel_auto_and_explicit():
    assert detect_channel({"language": "English (en-GB)", "series": "pilot_en"}) == "the_nameless_dead"
    assert detect_channel({"ep_id": "heist_en1_antwerp"}) == "the_nameless_dead"
    assert detect_channel({"channel": "The Nameless Dead"}) == "the_nameless_dead"
    assert detect_channel({"language": "vi", "series": "an_xua"}) == "dau_vet_xua"
    assert detect_channel({"ep_id": "ngo_sach_tuan_1696"}) == "dau_vet_xua"
    assert detect_channel({}, explicit_channel="tnd") == "the_nameless_dead"
    assert detect_channel({}, explicit_channel="dvx") == "dau_vet_xua"
    assert detect_channel({"language": "en", "series": "the_origin_plate"}) == "the_origin_plate"
    assert detect_channel({"language": "en-US", "ep_id": "origin_plate_pilot1_hot_dog"}) == "the_origin_plate"
    assert detect_channel({"channel": "The Origin Plate"}) == "the_origin_plate"
    assert detect_channel({"channel": "@originplate"}) == "the_origin_plate"
    assert detect_channel({"series": "Food History", "ep_id": "food_en_pilot1_hot_dog"}) == "the_origin_plate"
    assert detect_channel({}, explicit_channel="top") == "the_origin_plate"
    assert detect_channel({}, explicit_channel="@originplate") == "the_origin_plate"


def test_build_intro_and_outro_cards_both_channels(tmp_path: Path):
    # Dấu Vết Xưa should pick up the extracted official logo in assets/branding/dau_vet_xua/
    dvx_logo = resolve_channel_logo("dau_vet_xua")
    assert dvx_logo is not None and dvx_logo.is_file()

    dvx_intro = tmp_path / "dvx_intro.png"
    dvx_outro = tmp_path / "dvx_outro.png"
    meta_i = build_intro_card("dau_vet_xua", dvx_intro)
    meta_o = build_outro_card("dau_vet_xua", dvx_outro, next_episode_title="Vụ án Lê Văn Thịnh 1096")
    assert meta_i["used_official_logo"] is True
    assert meta_o["used_official_logo"] is True
    assert Image.open(dvx_intro).size == (1920, 1080)
    assert Image.open(dvx_outro).size == (1920, 1080)

    # The Nameless Dead: works cleanly with fallback emblem AND picks up dropped-in PNG
    empty_branding = tmp_path / "empty_branding"
    empty_branding.mkdir()
    tnd_intro_fb = tmp_path / "tnd_intro_fb.png"
    tnd_outro_fb = tmp_path / "tnd_outro_fb.png"
    meta_fb = build_intro_card("the_nameless_dead", tnd_intro_fb, branding_dir=empty_branding)
    build_outro_card("the_nameless_dead", tnd_outro_fb, branding_dir=empty_branding)
    assert meta_fb["used_official_logo"] is False
    assert Image.open(tnd_intro_fb).size == (1920, 1080)
    assert Image.open(tnd_outro_fb).size == (1920, 1080)

    # Drop a custom logo PNG into branding_dir/the_nameless_dead/
    custom_dir = empty_branding / "the_nameless_dead"
    custom_dir.mkdir()
    custom_logo = custom_dir / "wax_seal_gold_key.png"
    Image.new("RGBA", (800, 800), (120, 20, 30, 255)).save(custom_logo)
    meta_custom = build_intro_card("the_nameless_dead", tmp_path / "tnd_intro_custom.png", branding_dir=empty_branding)
    assert meta_custom["used_official_logo"] is True
    assert meta_custom["logo_source"] == str(custom_logo)


def test_pad_audio_and_shift_ass(tmp_path: Path):
    src_wav = _make_sine_wav(tmp_path / "src.wav", duration_sec=3.0)
    padded_wav = pad_audio_for_intro_outro(src_wav, tmp_path / "padded.wav", intro_sec=4.0, outro_sec=10.0)
    dur = probe_media_duration(padded_wav)
    assert dur is not None and abs(dur - 17.0) < 0.15

    ass_in = tmp_path / "in.ass"
    ass_in.write_text(
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,Hello world\n",
        encoding="utf-8",
    )
    ass_out = shift_ass_timestamps(ass_in, tmp_path / "out.ass", offset_sec=4.0)
    text = ass_out.read_text(encoding="utf-8")
    assert "0:00:05.00,0:00:07.50" in text


def _make_textured_test_image(path: Path, base_rgb: tuple[int, int, int]) -> None:
    """Create a 1280x720 crisp geometric test image so sub-pixel Ken Burns motion is measurable at CRF 23."""
    from PIL import ImageDraw

    w, h = 1280, 720
    im = Image.new("RGB", (w, h), base_rgb)
    draw = ImageDraw.Draw(im)
    r0, g0, b0 = base_rgb
    for x in range(0, w, 24):
        col = (min(255, r0 + 80), min(255, g0 + 60), min(255, b0 + 40))
        draw.line((x, 0, x, h), fill=col, width=2)
    for y in range(0, h, 24):
        col = (min(255, r0 + 40), min(255, g0 + 80), min(255, b0 + 70))
        draw.line((0, y, w, y), fill=col, width=2)
    for r in range(40, 320, 32):
        draw.ellipse((w // 2 - r, h // 2 - r, w // 2 + r, h // 2 + r), outline=(220, 190, 120), width=3)
    im.save(path)


def test_end_to_end_cd4_with_intro_outro(tmp_path: Path):
    images_dir = tmp_path / "images"
    images_dir.mkdir()
    _make_textured_test_image(images_dir / "img_01.png", (35, 45, 65))
    _make_textured_test_image(images_dir / "img_02.png", (65, 40, 35))

    script_path = tmp_path / "sample_en_script.json"
    script_path.write_text(
        json.dumps(
            {
                "ep_id": "smoke_en_intro_outro",
                "series": "pilot_en",
                "language": "English (en-GB)",
                "title": "Smoke Test Case",
                "beats": [
                    {"beat": 1, "duration_sec": 3.0, "narration_display": "In nineteen twenty five, a strange letter arrived."},
                    {"beat": 2, "duration_sec": 3.0, "narration_display": "The archive kept the truth hidden for decades."},
                ],
            }
        ),
        encoding="utf-8",
    )

    wav = _make_sine_wav(tmp_path / "voice.wav", duration_sec=6.0)
    out_mp4 = tmp_path / "out" / "smoke_en.mp4"
    report = run_long_episode_render(
        script_json=script_path,
        audio_path=wav,
        images_dir=images_dir,
        out_mp4=out_mp4,
        work_dir=tmp_path / "work",
        width=1920,
        height=1080,
        fps=30,
        intro_sec=4.0,
        outro_sec=12.0,
        render_shorts=False,
    )

    assert report["branding"]["channel"] == "the_nameless_dead"
    assert report["branding"]["enabled"] is True
    assert report["branding"]["intro_sec"] == 4.0
    assert report["branding"]["outro_sec"] == 12.0
    assert report["self_review"]["status"] == "pass"

    actual_dur = probe_media_duration(out_mp4)
    assert actual_dur is not None and abs(actual_dur - 22.0) <= 1.0

    # Loudness & True Peak compliance across whole video (including intro/outro)
    tp = report["pre_normalize"].get("true_peak_dbtp")
    lufs = report["pre_normalize"].get("loudness_lufs")
    assert tp is not None and tp <= -0.9
    assert lufs is not None and -16.0 <= lufs <= -12.0

    # Subtitles shifted by +4.0s so intro has no subtitles
    cues = parse_ass_cues(tmp_path / "work" / "smoke_en.ass")
    assert cues and cues[0]["start_sec"] >= 3.95


def test_render_branded_card_clip_smooth_motion(tmp_path: Path):
    intro_png = tmp_path / "intro.png"
    build_intro_card("dau_vet_xua", intro_png, width=1280, height=720)
    clip_mp4 = render_branded_card_clip(
        intro_png,
        tmp_path / "intro.mp4",
        duration_sec=4.0,
        width=1280,
        height=720,
        fps=30,
    )
    dur = probe_media_duration(clip_mp4)
    assert dur is not None and abs(dur - 4.0) <= 0.15
    smooth = check_motion_smoothness(clip_mp4, duration_sec=dur, width=1280, height=720)
    assert smooth["status"] == "pass", f"Expected smooth intro clip, got: {smooth}"


def test_origin_plate_multiplatform_shorts_safe_zone_and_post_pack(tmp_path: Path):
    # Branding cards work for the_origin_plate without an official logo yet
    intro_png = tmp_path / "top_intro.png"
    outro_png = tmp_path / "top_outro.png"
    meta_i = build_intro_card("the_origin_plate", intro_png, branding_dir=tmp_path / "empty")
    meta_o = build_outro_card("the_origin_plate", outro_png, branding_dir=tmp_path / "empty")
    assert meta_i["channel"] == "the_origin_plate"
    assert meta_o["channel"] == "the_origin_plate"
    assert Image.open(intro_png).size == (1920, 1080)
    assert Image.open(outro_png).size == (1920, 1080)

    # Multi-platform 9:16 ASS safe-zone lifts Default/CTA above TikTok & FB Reels UI
    ass_mp = tmp_path / "short_mp.ass"
    write_ass_subtitles(
        [
            {"start_sec": 0.0, "end_sec": 3.0, "text": "Hot dog origin story", "style": "Default"},
            {"start_sec": 3.0, "end_sec": 6.0, "text": "Full story on The Origin Plate", "style": "CTA"},
        ],
        ass_mp,
        play_res=(1080, 1920),
        karaoke=True,
        safe_zone="multiplatform",
    )
    ass_txt = ass_mp.read_text(encoding="utf-8")
    assert f",{MARGIN_LR_MULTIPLATFORM},{MARGIN_LR_MULTIPLATFORM},{SUB_MARGIN_V_MULTIPLATFORM},1" in ass_txt
    assert f",{MARGIN_LR_MULTIPLATFORM},{MARGIN_LR_MULTIPLATFORM},{CTA_MARGIN_V_MULTIPLATFORM},1" in ass_txt

    # Neutral CTA + post_pack.txt separates TikTok/FB Reels (no #Shorts) from YouTube Shorts (#Shorts)
    script = {
        "channel": "the_origin_plate",
        "language": "en-US",
        "title": "Why Is It Called a Hot Dog?",
        "shorts_candidates": [
            {"start_beat": 1, "end_beat": 2, "hook_title": "Why is it called a Hot Dog?"},
        ],
    }
    timings = [
        {"beat": 1, "start_sec": 0.0, "end_sec": 20.0},
        {"beat": 2, "start_sec": 20.0, "end_sec": 42.0},
    ]
    highlights = resolve_shorts_highlights(script, timings, max_shorts=6)
    assert len(highlights) == 1
    assert highlights[0]["cta_text"] == "Full story on The Origin Plate"
    assert "youtube" not in highlights[0]["cta_text"].lower()

    post_pack = write_shorts_post_pack(
        [
            {
                "index": 1,
                "out_mp4": str(tmp_path / "short_01.mp4"),
                "duration_sec": 42.0,
                "hook_title": highlights[0]["hook_title"],
                "cta_text": highlights[0]["cta_text"],
            }
        ],
        script,
        tmp_path / "post_pack.txt",
        channel_key="the_origin_plate",
    )
    pack_txt = post_pack.read_text(encoding="utf-8")
    assert "TikTok Web Studio" in pack_txt
    assert "@originplate" in pack_txt
    assert "https://www.tiktok.com/@originplate" in pack_txt
    assert "Meta Business Suite" in pack_txt
    assert "11:00-13:00 EST" in pack_txt
    tt_section = pack_txt.split("[TikTok / Facebook Reels]")[1].split("[YouTube Shorts]")[0]
    yt_section = pack_txt.split("[YouTube Shorts]")[1]
    assert "#Shorts" not in tt_section
    assert "#OriginPlate" in tt_section
    assert "#TheOriginPlate" in tt_section
    assert "#Shorts" in yt_section
