import ast
import json
from pathlib import Path
import re
import shutil
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[1]
STT_APP = REPO / "infra/modal/tts_stt_app.py"
AUDIT_CASES = json.loads(
    (REPO / "tests/fixtures/modal_stt_audit_11520.json").read_text(encoding="utf-8")
)


@pytest.fixture
def filter_stt_words():
    # Load the pure helper without requiring the Modal SDK in the unit environment.
    tree = ast.parse(STT_APP.read_text(encoding="utf-8"))
    helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "_filter_stt_words")
    namespace = {"Any": Any}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(STT_APP), "exec"), namespace)
    return namespace["_filter_stt_words"]


@pytest.fixture
def reconcile(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "infra/modal"))
    from prepare_cd23 import reconcile_stt

    return reconcile_stt


def test_tts_stt_app_enables_vad_and_anti_hallucination() -> None:
    src = STT_APP.read_text(encoding="utf-8")
    assert '"vad_filter": True' in src
    assert '"condition_on_previous_text": False' in src
    assert '"no_speech_threshold": 0.6' in src
    assert "areverse,silenceremove" in src
    assert "no_speech_prob" in src


def test_run_modal_mix_has_v324_pacing_and_demo_copy_gates() -> None:
    src = (REPO / "infra/modal/run_modal_mix.py").read_text(encoding="utf-8")
    assert "M-20 v3.24 HARD GATE 1" in src
    assert "M-20 v3.24 HARD GATE 2" in src
    assert "crude rewrite forbidden by M-20" not in src
    assert re.search(r"overlap\s*>\s*0\.50", src)


def test_render_core_uses_explainer_stage_viewport_without_changing_upstream(tmp_path) -> None:
    runner = REPO / "infra/modal/run_modal_mix.py"
    tree = ast.parse(runner.read_text(encoding="utf-8"))
    helper = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
                  and node.name == "prepare_render_core")
    module = Path("runtime/physical-world.js")
    namespace = {"Path": Path, "shutil": shutil, "PHYSICAL_WORLD_MODULE": module}
    exec(compile(ast.Module(body=[helper], type_ignores=[]), str(runner), "exec"), namespace)

    source = tmp_path / "upstream"
    original = source / module
    original.parent.mkdir(parents=True)
    lookup = "const W = st.w || st.width || 1920;\nconst H = st.h || st.height || 1080;\n"
    original.write_text(lookup * 2, encoding="utf-8")

    staged = namespace["prepare_render_core"](source, tmp_path / "render")
    result = (staged / module).read_text(encoding="utf-8")
    assert result.count("st.w || st.width || st.W || 1920") == 2
    assert result.count("st.h || st.height || st.H || 1080") == 2
    assert original.read_text(encoding="utf-8") == lookup * 2


def test_reconcile_stt_rejects_tail_missing_and_out_of_bounds_words(reconcile) -> None:
    reference = "Họp hay nhắn tin?"
    words = [
        {"word": token, "start": i * 0.2, "end": (i + 1) * 0.2}
        for i, token in enumerate(("họp", "hay", "nhắn", "tin."))
    ]
    assert reconcile({"words": words}, reference, 0.9)["timeline_reconciled"]

    tail = {"word": "thừa", "start": 0.81, "end": 0.89}
    out_of_bounds = {**words[-1], "end": 1.0}
    for invalid in (words + [tail], words[:-1], words[:-1] + [out_of_bounds]):
        report = reconcile({"words": invalid}, reference, 0.9)
        assert not report["timeline_reconciled"]
        assert report["words"] == invalid


@pytest.mark.parametrize(("episode", "expected_wer"), [
    ("ky_an_chau_a_300_trieu_yen_short_01", 0.032),
    ("ky_an_chau_a_sonobudoyo_short_01", 0.0877),
    ("ky_an_chau_a_glico_morinaga_short_01", 0.0708),
])
def test_reconcile_stt_audit_cases(episode, expected_wer, filter_stt_words, reconcile):
    case = AUDIT_CASES[episode]
    words = [{"word": token, "start": start, "end": end} for token, start, end in case["words"]]
    kept, removed = filter_stt_words(words, case["trimmed_duration_sec"])
    tail = case["tail_inserted_tokens"]
    if tail:
        assert len(tail) == 17
        junk = words[-len(tail):]
        assert [word["word"].rstrip(".") for word in junk] == tail
        assert junk[0]["start"] == 26.14
        assert junk[0]["start"] > case["tail_silence_start_sec"]
        assert junk[-1]["end"] == 26.18
        assert removed == {
            "removed_tail_word_count": 17,
            "removed_nonpositive_duration_word_count": 16,
        }
        assert kept == words[:-len(tail)]
        assert kept[-1] == {"word": "mình.", "start": 25.96, "end": 26.14}
        raw = reconcile({"words": words}, case["narration"], case["wav_duration_sec"])
        assert not raw["timeline_reconciled"]
        assert raw["reconciliation"]["tail_junk_word_count"] == 17
        assert raw["reconciliation"]["zero_duration_word_count"] == 16
    else:
        assert kept == words
        assert not any(removed.values())
        assert expected_wer == case["audit_wer"]
    report = reconcile({"words": kept}, case["narration"], case["wav_duration_sec"])
    assert report["timeline_reconciled"], report["reconciliation"]
    assert report["reconciliation"] == {
        "reference_word_count": case["reference_word_count"],
        "heard_word_count": len(kept),
        "wer": expected_wer,
        "wer_limit": 0.15,
        "timestamps_valid": True,
        "tail_junk_word_count": 0,
        "zero_duration_word_count": 0,
    }


def test_filter_stt_words_drops_nonpositive_and_dense_tail(filter_stt_words):
    first = {"word": "thật", "start": 0.5, "end": 0.8}
    last = {"word": "cuối", "start": 0.9, "end": 0.98}
    invalid = {"word": "lỗi", "start": 0.85, "end": 0.84}
    dense = [{"word": "rác", "start": start, "end": start + 0.02}
             for start in (0.98, 1.0, 1.02, 1.04)]
    kept, removed = filter_stt_words([first, invalid, last, *dense], 1.1)
    assert kept == [first, last]
    assert removed["removed_tail_word_count"] == 4
    assert removed["removed_nonpositive_duration_word_count"] == 1


def test_reconcile_stt_wer_and_tail_are_independent_gates(reconcile):
    reference = " ".join(["tòa"] + ["án"] * 18 + ["xong"])
    tokens = reference.split()
    words = [{"word": token, "start": i / 5, "end": (i + 1) / 5}
             for i, token in enumerate(tokens)]
    words[0]["word"] = "toà"
    assert reconcile({"words": words}, reference, 4.5)["reconciliation"]["wer"] == 0
    for i in range(1, 4):
        words[i]["word"] = "sai"
    at_limit = reconcile({"words": words}, reference, 4.5)
    assert at_limit["timeline_reconciled"]
    assert at_limit["reconciliation"]["wer"] == 0.15

    words[4]["word"] = "sai"
    high_wer = reconcile({"words": words}, reference, 4.5)
    assert not high_wer["timeline_reconciled"]
    assert high_wer["reconciliation"]["wer"] == 0.2
    assert high_wer["reconciliation"]["tail_junk_word_count"] == 0
    assert high_wer["reconciliation"]["timestamps_valid"]

    words[1:5] = [{**word, "word": "án"} for word in words[1:5]]
    tail = {"word": "thừa", "start": 4.0, "end": 4.2}
    with_tail = reconcile({"words": [*words, tail]}, reference, 4.5)
    assert not with_tail["timeline_reconciled"]
    assert with_tail["reconciliation"]["wer"] == 0.05
    assert with_tail["reconciliation"]["tail_junk_word_count"] == 1
    assert with_tail["reconciliation"]["timestamps_valid"]

    words[-1]["end"] = words[-1]["start"]
    zero_duration = reconcile({"words": words}, reference, 4.5)
    assert not zero_duration["timeline_reconciled"]
    assert zero_duration["reconciliation"]["wer"] == 0
    assert zero_duration["reconciliation"]["zero_duration_word_count"] == 1
