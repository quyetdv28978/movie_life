import ast
from contextlib import nullcontext
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from types import SimpleNamespace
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


def _load_run_modal_mix_stubbed(monkeypatch):
    class _DummyImage:
        def __getattr__(self, _name):
            return lambda *a, **kw: self

    class _DummyApp:
        app_id = "ap-offline-test"

        def function(self, *a, **kw):
            def deco(fn):
                fn.remote = fn
                fn.options = kw
                return fn
            return deco

        def run(self):
            return nullcontext()

    dummy_modal = SimpleNamespace(
        __version__="test-stub",
        Image=SimpleNamespace(from_registry=lambda *a, **kw: _DummyImage()),
        App=lambda *_a, **_kw: _DummyApp(),
        is_local=lambda: False,
        enable_output=nullcontext,
    )
    monkeypatch.setitem(sys.modules, "modal", dummy_modal)
    runner_path = REPO / "infra/modal/run_modal_mix.py"
    spec = importlib.util.spec_from_file_location("run_modal_mix_unified_test", runner_path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_run_modal_mix_unifies_v324_audit_and_locked_ass_burn(tmp_path, monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    monkeypatch.setenv("MODAL_TTS_ENABLED", "1")
    monkeypatch.delenv("MODAL_MONTHLY_CAP_USD", raising=False)

    modal_dir = str(REPO / "infra/modal")
    monkeypatch.syspath_prepend(modal_dir)
    import modal_budget as guard

    ledger_path = tmp_path / "ledger.json"
    guard.ModalBudget(ledger_path).reconcile("1.00", "agy-verified", "unit test", "AGY")
    monkeypatch.setenv("MODAL_USAGE_LEDGER", str(ledger_path))

    ep_dir = tmp_path / "ep_unified"
    audio_dir = ep_dir / "audio"
    audio_dir.mkdir(parents=True)
    (audio_dir / "master.wav").write_bytes(b"RIFFfakewav")
    (audio_dir / "captions.json").write_text('{"stale": true}\n', encoding="utf-8")

    ass_path = audio_dir / "locked.ass"
    ass_path.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.20,0:00:02.40,Default,,0,0,0,,Buồng thang lao xuống\\Nray dẫn.\n"
        "Dialogue: 0,0:00:02.90,0:00:05.60,Default,,0,0,0,,Cáp kéo puli quay theo.\n",
        encoding="utf-8",
    )
    ass_sha = hashlib.sha256(ass_path.read_bytes()).hexdigest()

    for idx, dur in ((1, "2.766667"), (2, "3.2")):
        sdir = ep_dir / "scenes" / f"beat0{idx}"
        sdir.mkdir(parents=True)
        (sdir / "index.html").write_text(
            f"<html><script>\nconst DUR = {dur};\nconst __scale = 24 / DUR;\n</script></html>\n",
            encoding="utf-8",
        )

    plan = {
        "ep_id": "ep_unified",
        "channel": "Mổ Xẻ Thiết Bị",
        "aspect": "9:16",
        "fps": 30,
        "totalDurationSec": 5.966667,
        "masterAudioWav": "audio/master.wav",
        "captionsAss": "audio/locked.ass",
        "outMp4": "out/ep_unified.mp4",
        "cd2Cd3Summary": {"assSha256": ass_sha},
        "segments": [
            {
                "id": "beat01",
                "templateSlug": "engineering-force-diagram",
                "html": "scenes/beat01/index.html",
                "timelineStartSec": 0.0,
                "timelineEndSec": 2.766667,
                "duration": 2.766667,
            },
            {
                "id": "beat02",
                "templateSlug": "engineering-force-diagram",
                "html": "scenes/beat02/index.html",
                "timelineStartSec": 2.766667,
                "timelineEndSec": 5.966667,
                "duration": 3.2,
            },
        ],
    }
    plan_path = ep_dir / "template_plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    monkeypatch.setattr(mix.shutil, "disk_usage", lambda _p: SimpleNamespace(free=50_000_000_000))
    monkeypatch.setattr(sys, "argv", ["run_modal_mix.py", str(plan_path)])

    # Case A: M-20 v3.24 audit must still block forbidden timeline scaling even on a locked ASS plan
    with pytest.raises(RuntimeError, match="M-20 forbids demo timeline scaling"):
        mix.main()

    # Case B: Clean 1:1 HTML passes v3.24 audit AND burns locked ASS once after concat
    for idx, dur in ((1, "2.766667"), (2, "3.2")):
        (ep_dir / "scenes" / f"beat0{idx}" / "index.html").write_text(
            f'<html><script type="module">\nimport * as THREE from "three";\nconst DUR = {dur};\nconst m = new THREE.Mesh();\n// clean 1:1 3D scene\n</script></html>\n',
            encoding="utf-8",
        )

    remote_calls = []

    def fake_remote(idx, seg, aspect, fps, capture_poster, pfiles, _efiles):
        remote_calls.append({
            "idx": idx,
            "id": seg["id"],
            "duration": seg["duration"],
            "project_keys": set(pfiles.keys()),
        })
        mp4_b = f"seg-{seg['id']}".encode()
        return {
            "seg_index": idx,
            "seg_id": seg["id"],
            "mp4_bytes": mp4_b,
            "mp4_sha256": hashlib.sha256(mp4_b).hexdigest(),
            "poster_bytes": None,
            "poster_sha256": None,
            "renderer": "ANGLE (NVIDIA Tesla T4)",
            "webgl": {"renderer": "ANGLE (NVIDIA Tesla T4)"},
            "versions": {"gpu_name": "Tesla T4"},
            "log": f"ok {seg['id']}",
            "elapsed": 12.0,
        }

    burn_calls = []
    monkeypatch.syspath_prepend(str(REPO / "src"))
    import movie_life.m20_captions as m20_captions

    def fake_burn(concat, audio, ass, output, *, ass_sha256, fps, duration):
        burn_calls.append({
            "concat": concat,
            "audio": audio,
            "ass": ass,
            "output": output,
            "ass_sha256": ass_sha256,
            "fps": fps,
            "duration": duration,
        })
        output.write_bytes(b"burned-mp4-bytes")

    def fake_subproc(cmd, **_kw):
        if cmd[0] == "ffmpeg" and "-af" in cmd and "ebur128=peak=true" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="I: -14.0 LUFS\nPeak: -1.2 dBFS\n")
        if cmd[0] == "ffmpeg":
            Path(cmd[-1]).write_bytes(b"concat-silent-bytes")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(mix.remote_render_segment, "remote", fake_remote)
    monkeypatch.setattr(mix, "audit_ab_flicker", lambda *_a, **_kw: {"passed": True, "worst_ab_rgb_amp": 0.1})
    monkeypatch.setattr(mix.subprocess, "run", fake_subproc)
    monkeypatch.setattr(m20_captions, "burn_locked_ass", fake_burn)

    mix.main()

    assert len(remote_calls) == 2
    by_id = {c["id"]: c for c in remote_calls}
    assert by_id["beat01"]["duration"] == pytest.approx(83 / 30)
    assert by_id["beat02"]["duration"] == pytest.approx(96 / 30)
    for call in remote_calls:
        assert "audio/locked.ass" not in call["project_keys"]
        assert "audio/captions.json" not in call["project_keys"]

    assert len(burn_calls) == 1
    assert burn_calls[0]["ass_sha256"] == ass_sha
    assert burn_calls[0]["fps"] == 30
    assert burn_calls[0]["duration"] == pytest.approx(5.966667)

    report = json.loads((ep_dir / "out/render_report.json").read_text(encoding="utf-8"))
    assert report["scene_contract_audit"]["passed"] is True
    assert report["subtitle_source"]["sha256"] == ass_sha
    assert report["subtitle_source"]["mode"] == "single_global_ass_burn_after_concat"


def _make_stub_explainer_root(tmp_path: Path) -> Path:
    eroot = tmp_path / "explainer-video"
    (eroot / "core/runtime").mkdir(parents=True)
    (eroot / "core/render").mkdir(parents=True)
    (eroot / "core/runtime/stage.js").write_text(
        "const __evPreservePatched = true; const gl = { preserveDrawingBuffer: true };\n",
        encoding="utf-8",
    )
    (eroot / "core/render/render-video.mjs").write_text(
        "const __evPreservePatched = true; requestAnimationFrame(() => {});\n",
        encoding="utf-8",
    )
    # 3D dark dossier template
    lem = eroot / "styles/lemmino-noir-dossier"
    (lem / "demo").mkdir(parents=True)
    (lem / "style.json").write_text(
        json.dumps({"id": "lemmino-noir-dossier", "palette": ["#101010", "#EAE9E5", "#D83D43"]}),
        encoding="utf-8",
    )
    (lem / "demo/index.html").write_text(
        '<!doctype html><script type="module">\n'
        'import * as THREE from "three";\n'
        'const st = new ExplainerStage({ id: "lemmino-noir-dossier", bg: "#101010", duration: 24 });\n'
        'const building = new THREE.Mesh(new THREE.BoxGeometry(1, 2, 1), new THREE.MeshStandardMaterial());\n'
        'const secretVaultLine = "The Landing at George Yard 1888";\n'
        '</script>\n',
        encoding="utf-8",
    )
    # 2D white doodle template
    doodle = eroot / "styles/casually-minimal-doodle"
    (doodle / "demo").mkdir(parents=True)
    (doodle / "style.json").write_text(
        json.dumps({"id": "casually-minimal-doodle", "palette": ["#FFFFFF", "#000000", "#79C9FF"]}),
        encoding="utf-8",
    )
    (doodle / "demo/index.html").write_text(
        '<!doctype html><script type="importmap">{"imports":{"three":"/node_modules/three/build/three.module.js"}}</script>\n'
        '<script type="module">\n'
        'const st = new ExplainerStage({ id: "casually-minimal-doodle", bg: "#FFFFFF", duration: 24 });\n'
        'const c = st.ctx; c.fillRect(0, 0, 100, 100);\n'
        '</script>\n',
        encoding="utf-8",
    )
    return eroot


def test_v325_blocks_3d_template_downgraded_to_flat_2d_and_light_bg(tmp_path, monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    eroot = _make_stub_explainer_root(tmp_path)
    monkeypatch.setattr(mix, "EXPLAINER_ROOT", eroot)

    ep_dir = tmp_path / "ep_bad"
    (ep_dir / "scenes/beat01").mkdir(parents=True)
    (ep_dir / "scenes/beat01/index.html").write_text(
        '<!doctype html><script type="module">\n'
        'import { ExplainerStage } from "/core/runtime/stage.js";\n'
        'const DUR = 4.5;\n'
        'const stage = new ExplainerStage({ id: "ep_bad", duration: DUR, bg: "#fbf6e9" });\n'
        'const c = stage.ctx; c.arc(100, 100, 40, 0, Math.PI * 2);\n'
        '</script>\n',
        encoding="utf-8",
    )
    plan = {
        "ep_id": "ep_bad",
        "aspect": "9:16",
        "segments": [
            {
                "id": "beat01",
                "templateSlug": "lemmino-noir-dossier",
                "html": "scenes/beat01/index.html",
                "duration": 4.5,
            }
        ],
    }
    plan_path = ep_dir / "template_plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    with pytest.raises(RuntimeError) as exc:
        mix.audit_m20_scene_contracts(plan_path, plan)
    msg = str(exc.value)
    assert "M-20 v3.25 forbids downgrading 3D Three.js template" in msg
    assert "M-20 v3.25 style palette mismatch" in msg


def test_v325_allows_bespoke_3d_scene_matching_template_and_2d_doodle_template(tmp_path, monkeypatch) -> None:
    mix = _load_run_modal_mix_stubbed(monkeypatch)
    eroot = _make_stub_explainer_root(tmp_path)
    monkeypatch.setattr(mix, "EXPLAINER_ROOT", eroot)

    ep_dir = tmp_path / "ep_ok"
    (ep_dir / "scenes/beat01").mkdir(parents=True)
    (ep_dir / "scenes/beat02").mkdir(parents=True)
    (ep_dir / "scenes/beat01/index.html").write_text(
        '<!doctype html><script type="module">\n'
        'import * as THREE from "three";\n'
        'import { ExplainerStage } from "/core/runtime/stage.js";\n'
        'const DUR = 5.0;\n'
        'const stage = new ExplainerStage({ id: "ep_ok", duration: DUR, bg: "#101010" });\n'
        'const tomb = new THREE.Mesh(new THREE.BoxGeometry(2, 1, 3), new THREE.MeshStandardMaterial({ color: "#D83D43" }));\n'
        'const caption = "Lang mo Le Van Duyet 1835";\n'
        '</script>\n',
        encoding="utf-8",
    )
    (ep_dir / "scenes/beat02/index.html").write_text(
        '<!doctype html><script type="module">\n'
        'import { ExplainerStage } from "/core/runtime/stage.js";\n'
        'const DUR = 3.0;\n'
        'const stage = new ExplainerStage({ id: "ep_ok", duration: DUR, bg: "#FFFFFF" });\n'
        'const sprite = "que_van_phong_sprite";\n'
        '</script>\n',
        encoding="utf-8",
    )
    plan = {
        "ep_id": "ep_ok",
        "aspect": "9:16",
        "segments": [
            {"id": "beat01", "templateSlug": "lemmino-noir-dossier", "html": "scenes/beat01/index.html", "duration": 5.0},
            {"id": "beat02", "templateSlug": "casually-minimal-doodle", "html": "scenes/beat02/index.html", "duration": 3.0},
        ],
    }
    plan_path = ep_dir / "template_plan.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")

    audit = mix.audit_m20_scene_contracts(plan_path, plan)
    assert audit["passed"] is True
    assert audit["segments"][0]["template_requires_three"] is True
    assert audit["segments"][0]["scene_uses_three"] is True
    assert audit["segments"][0]["template_bg_hex"] == "#101010"
    assert audit["segments"][0]["scene_bg_hex"] == "#101010"
    assert audit["segments"][1]["template_requires_three"] is False
    assert audit["segments"][1]["scene_uses_three"] is False
