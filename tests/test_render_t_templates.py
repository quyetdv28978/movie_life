"""Tests for M-13 render(t) templates (#4511): telestrator + sketchnote.

Validates fixture schema, PhoWhisper-style word timestamps, the
reading-speed gate (render.required_reading_seconds), SFX cue names
against procedural_sfx.PRESET_BUILDERS (rendering each cue list to a
real WAV), and static determinism guards on the template HTML
(no Date.now(), no Math.random(), no external URLs, no STYLE.md text).
Browser frame capture + seek determinism live in
templates/render_t/check_frames.py (Chromium headless screenshots).
"""

from __future__ import annotations

import json
import tempfile
import unittest
import wave
from pathlib import Path

from movie_life.render import required_reading_seconds
from movie_life.tools.procedural_sfx import PRESET_BUILDERS, render_sfx_timeline_wav

REPO_ROOT = Path(__file__).resolve().parents[1]
TDIR = REPO_ROOT / "templates" / "render_t"


def _load(name: str) -> dict:
    return json.loads((TDIR / name).read_text(encoding="utf-8"))


class TestRenderTFixtures(unittest.TestCase):
    def test_fixture_schema_and_beats(self) -> None:
        cases = {
            "telestrator": ("telestrator_fixture.json", "tiendat", "Bóng Đá Việt"),
            "sketchnote": ("sketchnote_fixture.json", "huu_dat", "Một Ý Đổi Đời"),
        }
        for template, (fname, voice, channel) in cases.items():
            with self.subTest(template=template):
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
        for fname in ("telestrator_fixture.json", "sketchnote_fixture.json"):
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
                    beat_words = [w["word"] for w in words
                                  if w["start"] >= b["start_sec"] - 0.01
                                  and w["end"] <= b["end_sec"] + 0.01]
                    self.assertEqual(" ".join(beat_words), b["narration_display"],
                                     f"words must reconstruct beat {b['id']}")

    def test_reading_speed_gate_beats_labels_nodes(self) -> None:
        """Every on-screen text must stay visible >= required_reading_seconds."""
        tel = _load("telestrator_fixture.json")
        for b in tel["beats"]:
            need = required_reading_seconds(b["narration_display"])
            self.assertGreaterEqual(b["end_sec"] - b["start_sec"], need,
                                    f"telestrator beat {b['id']} too fast: "
                                    f"{b['end_sec'] - b['start_sec']}s < {need}s")
        for lb in tel["cues"]["labels"]:
            need = required_reading_seconds(lb["text"])
            self.assertGreaterEqual(lb["duration_sec"], need, f"label {lb['text']!r}")
        for hl in tel["cues"]["highlights"]:
            need = required_reading_seconds(hl["label"] + " " + hl["stat"])
            self.assertGreaterEqual(hl["duration_sec"], need, f"highlight {hl['label']!r}")
        sk = _load("sketchnote_fixture.json")
        for b in sk["beats"]:
            need = required_reading_seconds(b["narration_display"])
            self.assertGreaterEqual(b["end_sec"] - b["start_sec"], need,
                                    f"sketchnote beat {b['id']} too fast")
        for n in sk["cues"]["nodes"]:
            need = required_reading_seconds(n["title"] + " " + n["text"])
            self.assertGreaterEqual(n["duration_sec"], need, f"node {n['id']}")

    def test_cue_references_resolve(self) -> None:
        tel = _load("telestrator_fixture.json")
        players = {p["id"] for p in tel["cues"]["players"]}
        self.assertEqual(len(players), len(tel["cues"]["players"]))
        for p in tel["cues"]["players"]:
            self.assertTrue(0 <= p["x"] <= 100 and 0 <= p["y"] <= 100)
            self.assertIn(p["team"], ("home", "away"))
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
        for n in sk["cues"]["nodes"]:
            self.assertTrue(0 <= n["x"] <= 100 and 0 <= n["y"] <= 100)

    def test_sfx_cues_use_only_known_presets_and_render(self) -> None:
        for fname in ("telestrator_sfx.json", "sketchnote_sfx.json"):
            with self.subTest(sfx=fname):
                sfx = _load(fname)
                self.assertEqual(sfx["duration_sec"], 45.0)
                self.assertGreater(len(sfx["events"]), 5)
                for ev in sfx["events"]:
                    self.assertIn(ev["type"], PRESET_BUILDERS,
                                  f"unknown SFX preset {ev['type']!r}")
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


class TestRenderTHtmlStatic(unittest.TestCase):
    def test_templates_are_deterministic_and_self_contained(self) -> None:
        for fname in ("telestrator.html", "sketchnote.html"):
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


if __name__ == "__main__":
    unittest.main()
