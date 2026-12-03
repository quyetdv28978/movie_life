"""Unit tests for benchmarks/kokoro_en_tts.py and English CĐ2 pre-normalize."""

from __future__ import annotations

import math
import struct
import sys
import tempfile
import unittest
import wave
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "benchmarks"))

import kokoro_en_tts  # noqa: E402
from movie_life.render import EN_COMPRESSOR_FILTER, pre_normalize_audio  # noqa: E402


def _make_high_crest_wav(path: Path, seconds: float = 4.0, sr: int = 24000) -> Path:
    """Synthetic speech-like high-crest-factor 24 kHz WAV (low RMS + sharp transients)."""
    n = int(seconds * sr)
    samples = []
    for i in range(n):
        t = i / sr
        body = 0.08 * math.sin(2 * math.pi * 220 * t) + 0.04 * math.sin(2 * math.pi * 440 * t)
        transient = 0.85 if (i % int(0.35 * sr)) < 18 else 0.0
        s = max(-0.98, min(0.98, body + transient))
        samples.append(int(s * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return path


class _FakeKokoro:
    def __init__(self, fail_on_call: int | None = None) -> None:
        self.calls: list[tuple[str, str, float, str]] = []
        self.fail_on_call = fail_on_call

    def create(self, text: str, voice: str, speed: float, lang: str) -> tuple[list[float], int]:
        self.calls.append((text, voice, speed, lang))
        if self.fail_on_call is not None and len(self.calls) == self.fail_on_call:
            raise RuntimeError("simulated mid-run crash")
        sr = 24000
        n = int(0.3 * sr)
        samples = [0.25 * math.sin(2 * math.pi * 300 * i / sr) for i in range(n)]
        return samples, sr


class TestKokoroEnTTS(unittest.TestCase):
    def test_infer_lang(self) -> None:
        self.assertEqual(kokoro_en_tts.infer_lang("bm_george"), "en-gb")
        self.assertEqual(kokoro_en_tts.infer_lang("bf_emma"), "en-gb")
        self.assertEqual(kokoro_en_tts.infer_lang("am_michael"), "en-us")
        self.assertEqual(kokoro_en_tts.infer_lang("bm_george", "en-us"), "en-us")

    def test_chunk_english_preserves_digits_and_max_chars(self) -> None:
        text = (
            "In May 1925, Victor Lustig sold the Eiffel Tower for 70,000 francs. "
            "It weighed 7,300 tons of iron. "
        ) * 8
        chunks = kokoro_en_tts.chunk_english_text(text, max_chars=400)
        self.assertGreaterEqual(len(chunks), 2)
        for ch in chunks:
            self.assertLessEqual(len(ch), 400)
        joined = " ".join(chunks)
        self.assertIn("1925", joined)
        self.assertIn("70,000", joined)
        self.assertIn("7,300", joined)

    def test_checkpoint_resume_and_24khz_wav(self) -> None:
        text = (
            "Sentence one in 1925 Paris. Sentence two about the Eiffel Tower. "
            "Sentence three with Victor Lustig. Sentence four at Hotel de Crillon."
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            out_wav = td_path / "raw_24k.wav"
            ckpt_dir = td_path / "ckpt"
            rep_path = td_path / "report.json"

            # First run fails on chunk 3, leaving chunks 1-2 checkpointed
            fake1 = _FakeKokoro(fail_on_call=3)
            with self.assertRaises(RuntimeError):
                kokoro_en_tts.run_chunked_kokoro(
                    text=text,
                    out_wav=out_wav,
                    voice="bm_george",
                    max_chars=45,
                    checkpoint_dir=ckpt_dir,
                    report_json=rep_path,
                    tts_factory=lambda: fake1,
                )
            self.assertEqual(len(list(ckpt_dir.glob("chunk_*.wav"))), 2)
            self.assertFalse(out_wav.exists())

            # Second run resumes chunks 1-2 and synthesizes only remaining chunks
            fake2 = _FakeKokoro()
            rep = kokoro_en_tts.run_chunked_kokoro(
                text=text,
                out_wav=out_wav,
                voice="bm_george",
                max_chars=45,
                checkpoint_dir=ckpt_dir,
                report_json=rep_path,
                tts_factory=lambda: fake2,
            )
            self.assertEqual(rep["status"], "ok")
            self.assertEqual(rep["lang"], "en-gb")
            self.assertEqual(rep["sample_rate"], 24000)
            self.assertEqual(rep["resumed_chunks"], 2)
            self.assertEqual(rep["synthesized_chunks"], len(fake2.calls))
            self.assertEqual(rep["resumed_chunks"] + rep["synthesized_chunks"], rep["num_chunks"])
            with wave.open(str(out_wav), "rb") as wf:
                self.assertEqual(wf.getframerate(), 24000)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)

    def test_pre_normalize_en_wav_high_crest_factor(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_wav = _make_high_crest_wav(td_path / "high_crest.wav", seconds=4.0)
            norm_wav = td_path / "norm.wav"
            rep_json = td_path / "loudness.json"
            rep = kokoro_en_tts.pre_normalize_en_wav(raw_wav, norm_wav, report_json=rep_json)
            self.assertTrue(rep["pass"])
            self.assertTrue(norm_wav.exists())
            self.assertTrue(rep_json.exists())
            self.assertGreaterEqual(rep["lufs"], -15.0)
            self.assertLessEqual(rep["lufs"], -13.0)
            self.assertLessEqual(rep["true_peak_dbtp"], -1.0)
            self.assertEqual(rep["compressor_filter"], EN_COMPRESSOR_FILTER)

    def test_render_pre_normalize_audio_with_pre_filter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_wav = _make_high_crest_wav(td_path / "high_crest.wav", seconds=4.0)
            out_m4a = td_path / "norm.m4a"
            res = pre_normalize_audio(raw_wav, out_m4a, pre_filter=EN_COMPRESSOR_FILTER)
            self.assertTrue(out_m4a.exists())
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertLessEqual(res["true_peak_dbtp"], -1.0)
            self.assertGreaterEqual(res["loudness_lufs"], -15.0)
            self.assertLessEqual(res["loudness_lufs"], -13.0)


if __name__ == "__main__":
    unittest.main()
