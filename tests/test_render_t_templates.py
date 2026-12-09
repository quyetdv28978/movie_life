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
from movie_life.tools.render_t_runner import _word_truncate, compile_script_to_render_t, stage_lemo_demo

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

    def test_visual_investigation_pin_separation_word_wrap_and_longform_cap(self) -> None:
        """Regression #4679: clustered anchors must separate cleanly, excerpts never cut mid-word, and >5 beats cap active nodes."""
        clustered_script = {
            "ep_id": "kaca_reg_4679",
            "title": "Kiểm tra tách nhãn Bàn Hồ Sơ",
            "duration_sec": 96.0,
            "beats": [
                {
                    "section": "Phần 1 — Mở đầu",
                    "title": f"Mục chứng cứ {i + 1}",
                    "start_sec": i * 12,
                    "end_sec": (i + 1) * 12,
                    "narration_display": (
                        "Kẻ bắt cóc không giấu mặt lâu. Hắn là Trương Tử Cường, người báo chí Hồng Kông "
                        "gọi bằng biệt danh Đại phú hào. Hắn không trốn. Hắn đến tận dinh thự nhà họ Lý "
                        "để mặc cả, với thuốc nổ quấn quanh người."
                    ),
                    "narration_tts": (
                        "Kẻ bắt cóc không giấu mặt lâu. Hắn là Trương Tử Cường, người báo chí Hồng Kông "
                        "gọi bằng biệt danh Đại phú hào. Hắn không trốn. Hắn đến tận dinh thự nhà họ Lý "
                        "để mặc cả, với thuốc nổ quấn quanh người."
                    ),
                }
                for i in range(8)
            ],
        }
        # Deliberately cluster every beat's primary anchor around (495, 290)
        clustered_sidecar = {
            "beats": [
                {
                    "beat": i + 1,
                    "cd1_pin_anchors_1000": [{"x": 490 + i * 3, "y": 282 + i * 4, "label": f"Đầu mối số {i + 1}"}],
                }
                for i in range(8)
            ]
        }
        fx, _ = compile_script_to_render_t(
            clustered_script,
            "visual-investigation",
            duration_sec=96.0,
            sidecar=clustered_sidecar,
        )
        pins = fx["cues"]["pins"]
        self.assertEqual(len(pins), 8)
        for t_probe in (5.0, 29.5, 33.0, 38.0, 42.0, 65.0, 90.0):
            active = [
                p for p in pins if p["at_sec"] <= t_probe <= p["at_sec"] + p["duration_sec"]
            ]
            self.assertLessEqual(len(active), 4, f"too many simultaneous pins at t={t_probe}: {len(active)}")
            for idx_a, pa in enumerate(active):
                for pb in active[idx_a + 1 :]:
                    dist_px = (((pa["x"] - pb["x"]) * 10.68) ** 2 + ((pa["y"] - pb["y"]) * 7.26) ** 2) ** 0.5
                    self.assertGreaterEqual(
                        dist_px,
                        200.0,
                        f"co-visible pins {pa['id']} & {pb['id']} too close ({dist_px:.1f}px) at t={t_probe}",
                    )

        for doc in fx["cues"]["documents"]:
            ex = doc["excerpt"]
            self.assertFalse(ex.endswith(" v"), f"mid-word cut in excerpt: {ex!r}")
            self.assertFalse(ex.endswith(" lờ"), f"mid-word cut in excerpt: {ex!r}")
            self.assertTrue(
                ex.endswith((".", "!", "?", "…")),
                f"excerpt should end cleanly at sentence or word ellipsis: {ex!r}",
            )

        s4 = (
            "Câu hỏi của tập này không phải hắn đã lấy bao nhiêu tiền. Câu hỏi là vì sao một kẻ bắt cóc "
            "tin rằng mình không thể bị tử hình, và cái giá của niềm tin ấy là gì. Để trả lời, phải bắt đầu từ con người hắn."
        )
        t4 = _word_truncate(s4, 168)
        self.assertNotIn("Để trả lờ", t4)
        self.assertTrue(t4.endswith("là gì."))

    def test_telestrator_formation_compilation_and_no_midphrase_cut(self) -> None:
        """Regression #4683: telestrator compiler honors CĐ0 beats[].formation, runs, and full section labels."""
        phut94_path = REPO_ROOT / "scripts" / "bong_da_vi" / "bong_da_vi_phut94_sample_script.json"
        script = json.loads(phut94_path.read_text(encoding="utf-8"))
        fx, sfx = compile_script_to_render_t(script, "telestrator", duration_sec=35.84)
        cues = fx["cues"]
        self.assertEqual(cues["home_color"], "#C81D25")
        self.assertEqual(cues["away_color"], "#1E3A5F")
        by_id = {p["id"]: p for p in cues["players"]}
        self.assertIn("12", by_id)
        self.assertIn("9", by_id)
        self.assertEqual(by_id["12"]["name"], "Minh Phương")
        self.assertEqual(by_id["9"]["name"], "Công Vinh")
        self.assertTrue(by_id["9"].get("runs"), "Công Vinh #9 should carry tactical header run from formation.to_x/to_y")
        self.assertGreaterEqual(len(cues["passes"]), 4)
        for ps in cues["passes"]:
            self.assertIn(ps["from"], by_id)
            self.assertIn(ps["to"], by_id)
            if ps.get("label"):
                self.assertNotEqual(ps["label"], "Bàn thắng vàng Công")
                self.assertNotEqual(ps["label"], "Vỡ òa sau bốn")
        hl_labels = [hl["label"] for hl in cues["highlights"]]
        self.assertIn("Bàn thắng vàng Công Vinh", hl_labels)
        for hl in cues["highlights"]:
            self.assertGreaterEqual(hl["duration_sec"], required_reading_seconds(hl["label"] + " " + hl["stat"]))
        for ev in sfx["events"]:
            self.assertIn(ev["type"], PRESET_BUILDERS)

    def test_sketchnote_argument_map_compilation_stagger_and_readcheck(self) -> None:
        """Regression #4692: sketchnote compiler honors CĐ0 beats[].argument_map, staggers nodes, and avoids mid-phrase cuts."""
        sach_path = REPO_ROOT / "scripts" / "sach_vi" / "sach_vi_nha_gia_kim_sample_script.json"
        script = json.loads(sach_path.read_text(encoding="utf-8"))
        fx, sfx = compile_script_to_render_t(script, "sketchnote", duration_sec=57.48)
        self.assertEqual(fx["voice"], "huu_dat")
        cues = fx["cues"]
        nodes = cues["nodes"]
        edges = cues["edges"]
        spreads = cues["spreads"]
        self.assertGreaterEqual(len(nodes), 12, "4 beats x 3 argument_map nodes (+ cross-beat bridges)")
        self.assertGreaterEqual(len(edges), 8)
        self.assertEqual(len(spreads), 4)

        node_by_id = {n["id"]: n for n in nodes}
        for e in edges:
            self.assertIn(e["from"], node_by_id)
            self.assertIn(e["to"], node_by_id)
            self.assertNotEqual(e["from"], e["to"])

        # Every node must respect required_reading_seconds and never retain old mid-clause truncations
        for n in nodes:
            need = required_reading_seconds(f"{n['title']} {n['text']}")
            self.assertGreaterEqual(
                n["duration_sec"],
                need,
                f"node {n['id']} hold {n['duration_sec']}s < required {need}s",
            )
            self.assertNotEqual(n["text"], "Nhưng ngành sách self-help sau này đã")
            self.assertNotEqual(n["text"], "Đến lúc đưa verdict, theo chuẩn của")

        # Each beat must stagger node draw-ons across time and keep active co-visible cards <= 4
        for b in fx["beats"]:
            b_nodes = [n for n in nodes if n.get("beat_id") == b["id"] and n.get("kind") != "bridge"]
            self.assertGreaterEqual(len(b_nodes), 3)
            starts = [n["at_sec"] for n in b_nodes]
            self.assertEqual(starts, sorted(starts))
            self.assertGreater(starts[-1] - starts[0], 3.0, f"beat {b['id']} nodes should unfold progressively")
            mid_t = (b["start_sec"] + b["end_sec"]) / 2.0
            co_vis = [n for n in nodes if n["at_sec"] <= mid_t < n["at_sec"] + n["duration_sec"]]
            self.assertLessEqual(len(co_vis), 4)

        for ev in sfx["events"]:
            self.assertIn(ev["type"], PRESET_BUILDERS)


if __name__ == "__main__":
    unittest.main()
