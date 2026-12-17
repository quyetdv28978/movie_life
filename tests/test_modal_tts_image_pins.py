from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "infra" / "modal" / "tts_stt_app.py"
PIN = "tokenizers>=0.20,<0.22"


class TestModalTtsImagePins(unittest.TestCase):
    def test_tokenizers_pin_in_both_pip_install_steps(self) -> None:
        # tokenizers 1.0.0 removed get_vocab and breaks ZeroTTS (M-21, #10508).
        # The pin must appear in pip_install AND in the later run_commands
        # pip install (transformers), or that step can upgrade it back to 1.0.0.
        src = APP.read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count(PIN), 2)
        self.assertIn(f'"{PIN}"', src)
        self.assertIn(f"'{PIN}'", src)


if __name__ == "__main__":
    unittest.main()
