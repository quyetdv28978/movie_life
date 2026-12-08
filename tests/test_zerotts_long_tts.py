from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import zerotts_long_tts as zlt  # noqa: E402


class _FakeZeroTTS:
    sample_rate = 48000

    def list_voices(self) -> list[str]:
        return ["tiendat", "huuduc", "maichi"]

    def resolve_voice(self, voice: str) -> str:
        if voice not in self.list_voices():
            raise ValueError(voice)
        return f"emb:{voice}"

    def synthesize(self, text: str, voice: object = None) -> list[float]:
        return [0.05] * 12000


class TestZeroTtsLongTts(unittest.TestCase):
    def test_tiendat_and_sha256_chunk_cache(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            out_wav = tdir / "ep.wav"
            ckpt = tdir / "ckpt"
            r1 = zlt.run_chunked_zerotts(
                text="Phút cuối cùng trên sân. Tiếng còi vang lên.",
                out_wav=out_wav,
                voice="tiendat",
                max_chars=26,
                checkpoint_dir=ckpt,
                tts_factory=_FakeZeroTTS,
            )
            self.assertEqual(r1["synthesized_chunks"], 2)

            r2 = zlt.run_chunked_zerotts(
                text="Khán đài nổ tung. Phút cuối cùng trên sân. Tiếng còi vang lên.",
                out_wav=out_wav,
                voice="tiendat",
                max_chars=26,
                checkpoint_dir=ckpt,
                tts_factory=_FakeZeroTTS,
            )
            self.assertEqual(r2["num_chunks"], 3)
            self.assertEqual(r2["synthesized_chunks"], 1)
            self.assertGreaterEqual(int(r2["cache_hit_chunks"]), 2)

            with self.assertRaises(ValueError):
                zlt.run_chunked_zerotts(
                    text="Câu thử lỗi giọng.",
                    out_wav=tdir / "bad.wav",
                    voice="giong_ao",
                    tts_factory=_FakeZeroTTS,
                )


if __name__ == "__main__":
    unittest.main()
