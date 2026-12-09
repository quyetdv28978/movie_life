from __future__ import annotations

import sys
import tempfile
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import vieneu_long_tts as vlt  # noqa: E402


def _write_dummy_wav(path: Path, sr: int = 48000, sec: float = 0.25) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    nframes = int(sr * sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(b"\x10\x00" * nframes)


class _FakeVieneu:
    def __init__(self) -> None:
        self.presets = {
            "Xuân Vĩnh": {"speaker_emb": [0.1], "codes": [1, 2]},
            "Ngọc Linh": {"speaker_emb": [0.2], "codes": [3, 4]},
            "Mỹ Duyên": {"speaker_emb": [0.3], "codes": [5, 6]},
        }
        self.infer_calls: list[tuple[str, object]] = []
        self.added_voices: list[tuple[str, str]] = []

    def list_preset_voices(self) -> list[tuple[str, str]]:
        return [(f"{k} — preset", k) for k in self.presets]

    def get_preset_voice(self, name: str) -> dict[str, object]:
        if name not in self.presets:
            raise ValueError(f"Missing {name}")
        return self.presets[name]

    def add_voice(self, name: str, ref_audio: str, denoise: bool = False, save: bool = True) -> str:
        self.added_voices.append((name, ref_audio))
        self.presets[name] = {"speaker_emb": [0.9], "codes": [7, 8], "ref": ref_audio}
        return name

    def infer(self, text: str, voice: object = None, ref_audio: str | None = None) -> bytes:
        self.infer_calls.append((text, voice if voice is not None else ref_audio))
        return text.encode("utf-8")

    def save(self, audio: bytes, out_path: str) -> None:
        _write_dummy_wav(Path(out_path))


class TestVieneuLongTts(unittest.TestCase):
    def test_four_approved_voices_and_hai_dang_auto_enroll(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vdir = Path(td) / "voices"
            _write_dummy_wav(vdir / "previews" / "vieneu-v3-turbo" / "Hai_ang.wav")
            fake = _FakeVieneu()
            for vname in ("Xuân Vĩnh", "Ngọc Linh", "Mỹ Duyên", "Hải Đăng"):
                resolved = vlt._resolve_vieneu_voice(fake, vname, voices_dir=vdir)
                self.assertIn("speaker_emb", resolved)
            self.assertEqual(len(fake.added_voices), 1)
            self.assertEqual(fake.added_voices[0][0], "Hải Đăng")
            with self.assertRaises(ValueError):
                vlt._resolve_vieneu_voice(fake, "Giọng Không Tồn Tại", voices_dir=vdir)

    def test_sha256_chunk_cache_reuses_unchanged_sentences_when_shifted(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tdir = Path(td)
            out1 = tdir / "ep1.wav"
            ckpt = tdir / "ckpt"
            fake1 = _FakeVieneu()
            r1 = vlt.run_chunked_vieneu(
                text="Câu mở đầu giữ nguyên. Câu thứ hai cũng giữ nguyên.",
                out_wav=out1,
                voice="Xuân Vĩnh",
                max_chars=28,
                checkpoint_dir=ckpt,
                tts_factory=lambda: fake1,
            )
            self.assertEqual(r1["synthesized_chunks"], 2)

            fake2 = _FakeVieneu()
            r2 = vlt.run_chunked_vieneu(
                text="Câu mới chèn lên đầu. Câu mở đầu giữ nguyên. Câu thứ hai cũng giữ nguyên.",
                out_wav=out1,
                voice="Xuân Vĩnh",
                max_chars=28,
                checkpoint_dir=ckpt,
                tts_factory=lambda: fake2,
            )
            self.assertEqual(r2["num_chunks"], 3)
            self.assertEqual(r2["synthesized_chunks"], 1)
            self.assertGreaterEqual(int(r2["cache_hit_chunks"]), 2)
            self.assertEqual(r2["backbone_repo"], vlt.VIENEU_V3_TURBO_BACKBONE_REPO)
            self.assertEqual(r2["description_attribution"], vlt.VIENEU_V3_TURBO_ATTRIBUTION)

    def test_commercial_license_guard_blocks_03b_v2_v4_and_legacy_voices(self) -> None:
        self.assertEqual(
            vlt.assert_commercial_vieneu_guard("Hải Đăng", backbone_repo="pnnbao-ump/VieNeu-TTS-v3-Turbo"),
            "pnnbao-ump/VieNeu-TTS-v3-Turbo",
        )
        for bad_repo in (
            "pnnbao-ump/VieNeu-TTS-0.3B",
            "pnnbao-ump/VieNeu-TTS-0.3B-q4-gguf",
            "pnnbao-ump/VieNeu-TTS-v2",
            "pnnbao-ump/VieNeu-TTS-v4",
            "pnnbao-ump/VieNeu-TTS",
        ):
            with self.assertRaises(ValueError):
                vlt.assert_commercial_vieneu_guard("Thanh Bình", backbone_repo=bad_repo)
        for legacy_voice in ("Binh", "Tuyen", "Vinh", "Doan", "Ly", "Ngoc"):
            with self.assertRaises(ValueError):
                vlt.assert_commercial_vieneu_guard(legacy_voice)


if __name__ == "__main__":
    unittest.main()
