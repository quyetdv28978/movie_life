"""Tests for all 4 M-13 render(t) templates (#4511 & #4505) and 0-token compiler.

Covers:
  - telestrator (Bóng Đá Việt · tiendat)
  - visual-investigation (Kỳ Án Châu Á · Thanh Bình) & halftone-dossier (Dấu Vết Xưa · huu_dat)
  - sketchnote (Một Ý Đổi Đời · huu_dat)
  - exploded-teardown (Mổ Xẻ Thiết Bị · Hải Đăng)
  - movie_life.tools.render_t_runner.compile_script_to_render_t 0-token compiler
"""

from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path

from movie_life.render import required_reading_seconds
from movie_life.tools.procedural_sfx import PRESET_BUILDERS, render_sfx_timeline_wav
from movie_life.tools.render_t_runner import compile_script_to_render_t, stage_lemo_demo

REPO_ROOT = Path(__file__).resolve().parents[1]
TDIR = REPO_ROOT / "templates" / "render_t"

ALL_FIXTURES = (
    "telestrator_fixture.json",
    "visual-investigation_fixture.json",
    "halftone-dossier_fixture.json",
    "sketchnote_fixture.json",
    "exploded-teardown_fixture.json",
)
ALL_SFX = (
    "telestrator_sfx.json",
    "visual-investigation_sfx.json",
    "halftone-dossier_sfx.json",
    "sketchnote_sfx.json",
    "exploded-teardown_sfx.json",
)
ALL_HTML = (
    "telestrator.html",
    "visual-investigation.html",
    "sketchnote.html",
    "exploded-teardown.html",
)


def _load(name: str) -> dict:
    return json.loads((TDIR / name).read_text(encoding="utf-8"))


class TestRenderTFixtures(unittest.TestCase):
    def test_fixture_schema_and_beats(self) -> None:
        cases = {
            "telestrator_fixture.json": ("telestrator", "tiendat", "Bóng Đá Việt"),
            "visual-investigation_fixture.json": ("visual-investigation", "Thanh Bình", "Kỳ Án Châu Á"),
            "halftone-dossier_fixture.json": ("visual-investigation", "huu_dat", "Dấu Vết Xưa"),
            "sketchnote_fixture.json": ("sketchnote", "huu_dat", "Một Ý Đổi Đời"),
            "exploded-teardown_fixture.json": ("exploded-teardown", "Hải Đăng", "Mổ Xẻ Thiết Bị"),
        }
        for fname, (template, voice, channel) in cases.items():
            with self.subTest(fixture=fname):
                fx = _load(fname)
                self.assertEqual(fx["template"], template)
                self.assertEqual(fx["voice"], voice, "M-11 voice lock")
                self.assertEqual(fx["channel"], channel)
                self.assertEqual(fx["duration_sec"], 45.0)
                self.assertTrue(fx.get("sample"), "fixture must be labelled sample")
                beats = fx["beats"]
                self.assertEqual(len(beats), 5)
                expect = 0.0
                for b in beats:
                    self.assertAlmostEqual(b["start_sec"], expect)
                    self.assertGreater(b["end_sec"], b["start_sec"])
                    self.assertTrue(b["narration_display"].strip())
                    self.assertEqual(b["narration_tts"], b["narration_display"])
                    expect = b["end_sec"]
                self.assertAlmostEqual(expect, fx["duration_sec"])

    def test_word_timestamps_reconstruct_narration(self) -> None:
        for fname in ALL_FIXTURES:
            with self.subTest(fixture=fname):
                fx = _load(fname)
                words = fx["word_timestamps"]
                self.assertGreater(len(words), 50)
                prev_end = 0.0
                for w in words:
                    self.assertLessEqual(w["start"], w["end"])
                    self.assertGreaterEqual(w["start"], prev_end - 1e-9)
                    self.assertLessEqual(w["end"], fx["duration_sec"])
                    prev_end = w["end"]
                for b in fx["beats"]:
                    beat_words = [
                        w["word"]
                        for w in words
                        if w["start"] >= b["start_sec"] - 0.01 and w["end"] <= b["end_sec"] + 0.01
                    ]
                    self.assertEqual(
                        " ".join(beat_words),
                        b["narration_display"],
                        f"{fname}: words must reconstruct beat {b['id']}",
                    )

    def test_reading_speed_gate_across_all_templates(self) -> None:
        """Every on-screen text across all 5 fixtures must stay visible >= required_reading_seconds."""
        for fname in ALL_FIXTURES:
            fx = _load(fname)
            for b in fx["beats"]:
                need = required_reading_seconds(b["narration_display"])
                self.assertGreaterEqual(
                    b["end_sec"] - b["start_sec"],
                    need,
                    f"{fname} beat {b['id']} too fast: {b['end_sec'] - b['start_sec']}s < {need}s",
                )

        tel = _load("telestrator_fixture.json")
        for lb in tel["cues"]["labels"]:
            self.assertGreaterEqual(lb["duration_sec"], required_reading_seconds(lb["text"]))
        for hl in tel["cues"]["highlights"]:
            self.assertGreaterEqual(hl["duration_sec"], required_reading_seconds(hl["label"] + " " + hl["stat"]))

        sk = _load("sketchnote_fixture.json")
        for n in sk["cues"]["nodes"]:
            self.assertGreaterEqual(n["duration_sec"], required_reading_seconds(n["title"] + " " + n["text"]))

        for inv_name in ("visual-investigation_fixture.json", "halftone-dossier_fixture.json"):
            inv = _load(inv_name)
            for pin in inv["cues"]["pins"]:
                self.assertGreaterEqual(pin["duration_sec"], required_reading_seconds(pin["label"]))
            for fd in inv["cues"]["findings"]:
                self.assertGreaterEqual(fd["duration_sec"], required_reading_seconds(fd["text"]))
            for st in inv["cues"]["stamps"]:
                self.assertGreaterEqual(st["duration_sec"], required_reading_seconds(st["text"]))

        et = _load("exploded-teardown_fixture.json")
        for co in et["cues"]["callouts"]:
            self.assertGreaterEqual(co["duration_sec"], required_reading_seconds(co["name"] + " " + co["spec"]))
        for dm in et["cues"]["dimensions"]:
            self.assertGreaterEqual(dm["duration_sec"], required_reading_seconds(dm["text"]))

    def test_cue_references_resolve(self) -> None:
        tel = _load("telestrator_fixture.json")
        players = {p["id"] for p in tel["cues"]["players"]}
        self.assertEqual(len(players), len(tel["cues"]["players"]))
        for ps in tel["cues"]["passes"]:
            self.assertIn(ps["from"], players)
            self.assertIn(ps["to"], players)
            self.assertNotEqual(ps["from"], ps["to"])
        for hl in tel["cues"]["highlights"]:
            self.assertIn(hl["player"], players)

        sk = _load("sketchnote_fixture.json")
        nodes = {n["id"] for n in sk["cues"]["nodes"]}
        for e in sk["cues"]["edges"]:
            self.assertIn(e["from"], nodes)
            self.assertIn(e["to"], nodes)
            self.assertNotEqual(e["from"], e["to"])

        for inv_name in ("visual-investigation_fixture.json", "halftone-dossier_fixture.json"):
            inv = _load(inv_name)
            pins = {p["id"] for p in inv["cues"]["pins"]}
            self.assertEqual(len(pins), len(inv["cues"]["pins"]))
            for lk in inv["cues"]["links"]:
                self.assertIn(lk["from"], pins)
                self.assertIn(lk["to"], pins)
                self.assertNotEqual(lk["from"], lk["to"])
            self.assertEqual(len(inv["cues"]["documents"]), len(inv["beats"]))

        et = _load("exploded-teardown_fixture.json")
        layers = {ly["id"] for ly in et["cues"]["layers"]}
        self.assertGreaterEqual(len(layers), 4)
        for co in et["cues"]["callouts"]:
            self.assertIn(co["layer"], layers)

    def test_sfx_cues_use_only_known_presets_and_render(self) -> None:
        for fname in ALL_SFX:
            with self.subTest(sfx=fname):
                sfx = _load(fname)
                self.assertEqual(sfx["duration_sec"], 45.0)
                self.assertGreaterEqual(len(sfx["events"]), 5)
                for ev in sfx["events"]:
                    self.assertIn(ev["type"], PRESET_BUILDERS, f"unknown SFX preset {ev['type']!r}")
                    self.assertTrue(0 <= ev["t"] < sfx["duration_sec"])
                with tempfile.TemporaryDirectory() as td:
                    out_wav = Path(td) / "foley.wav"
                    rep = render_sfx_timeline_wav(
                        events=sfx["events"],
                        total_duration_sec=sfx["duration_sec"],
                        out_wav=out_wav,
                    )
                    self.assertEqual(rep["events_rendered"], len(sfx["events"]))
                    with wave.open(str(out_wav), "rb") as wf:
                        self.assertEqual(wf.getnchannels(), 2)
                        self.assertEqual(wf.getframerate(), 48000)
                        self.assertAlmostEqual(wf.getnframes() / 48000.0, 45.0, places=2)


class TestRenderTHtmlStaticAndCompiler(unittest.TestCase):
    def test_templates_are_deterministic_and_self_contained(self) -> None:
        for fname in ALL_HTML:
            with self.subTest(template=fname):
                src = (TDIR / fname).read_text(encoding="utf-8")
                self.assertIn("window.render", src)
                self.assertIn("1920", src)
                self.assertIn("1080", src)
                self.assertNotIn("Date.now", src, "render(t) must not read wall clock")
                self.assertNotIn("Math.random", src, "use seeded PRNG only")
                self.assertNotIn("http://", src)
                self.assertNotIn("https://", src)
                self.assertNotIn("STYLE.md", src, "never copy CC BY-NC STYLE.md text")
                self.assertNotIn("setInterval", src)
                self.assertNotIn("setTimeout", src)

    def test_zero_token_compiler_and_lemo_stager_across_all_4_templates(self) -> None:
        sample_script = {
            "ep_id": "m13_unit_probe",
            "title": "Kiểm chứng bộ biên dịch không tốn token",
            "duration_sec": 36.0,
            "beats": [
                {
                    "section": "Mở hồ sơ",
                    "start_sec": 0,
                    "end_sec": 12,
                    "narration_display": "Chỉ cần đặt mặt thẻ đúng cỡ, hệ thống tự dựng khung hình chuẩn xác mà không tốn thêm token.",
                    "narration_tts": "Chỉ cần đặt mặt thẻ đúng cỡ, hệ thống tự dựng khung hình chuẩn xác mà không tốn thêm token.",
                },
                {
                    "section": "Phân tích mạch",
                    "start_sec": 12,
                    "end_sec": 24,
                    "narration_display": "Cẩn thận giữ nhẹ tay, vẽ mẫu lớn ở đây để kiểm tra đầy đủ dấu tiếng Việt trên khung hình.",
                    "narration_tts": "Cẩn thận giữ nhẹ tay, vẽ mẫu lớn ở đây để kiểm tra đầy đủ dấu tiếng Việt trên khung hình.",
                },
                {
                    "section": "Khép kết luận",
                    "start_sec": 24,
                    "end_sec": 36,
                    "narration_display": "Mọi nhãn chữ và âm thanh bút vẽ đều khớp nhịp lời đọc từ tập thứ hai trở đi.",
                    "narration_tts": "Mọi nhãn chữ và âm thanh bút vẽ đều khớp nhịp lời đọc từ tập thứ hai trở đi.",
                },
            ],
        }
        for tpl in ("telestrator", "visual-investigation", "halftone-dossier", "sketchnote", "exploded-teardown"):
            with self.subTest(template=tpl):
                fx, sfx = compile_script_to_render_t(sample_script, tpl, duration_sec=36.0)
                self.assertEqual(fx["duration_sec"], 36.0)
                self.assertEqual(len(fx["beats"]), 3)
                for b in fx["beats"]:
                    words = [
                        w["word"]
                        for w in fx["word_timestamps"]
                        if w["start"] >= b["start_sec"] - 0.01 and w["end"] <= b["end_sec"] + 0.01
                    ]
                    self.assertEqual(" ".join(words), b["narration_display"])
                for ev in sfx["events"]:
                    self.assertIn(ev["type"], PRESET_BUILDERS)
                with tempfile.TemporaryDirectory() as td:
                    idx_html = stage_lemo_demo(tpl, fx, Path(td), templates_dir=TDIR, show_captions=False)
                    self.assertTrue(idx_html.is_file())
                    self.assertTrue((Path(td) / "fixture.json").is_file())


if __name__ == "__main__":
    unittest.main()
