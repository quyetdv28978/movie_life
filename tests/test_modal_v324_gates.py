from pathlib import Path
import re

REPO = Path(__file__).resolve().parents[1]


def test_tts_stt_app_enables_vad_and_anti_hallucination() -> None:
    src = (REPO / "infra/modal/tts_stt_app.py").read_text(encoding="utf-8")
    assert "vad_filter=True" in src
    assert "condition_on_previous_text=False" in src
    assert "no_speech_threshold=0.6" in src
    assert "no_speech_prob" in src


def test_run_modal_mix_has_v324_pacing_and_demo_copy_gates() -> None:
    src = (REPO / "infra/modal/run_modal_mix.py").read_text(encoding="utf-8")
    assert "M-20 v3.24 HARD GATE 1" in src
    assert "M-20 v3.24 HARD GATE 2" in src
    assert "crude rewrite forbidden by M-20" not in src
    assert re.search(r"overlap\s*>\s*0\.50", src)
