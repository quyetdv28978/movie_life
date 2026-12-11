"""Offline tests of Modal admission, accounting and CPU fallback."""

from __future__ import annotations

import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock
import wave

import pytest

MODAL_DIR = Path(__file__).resolve().parents[1] / "infra/modal"
sys.path.insert(0, str(MODAL_DIR))

import modal_budget as guard
import modal_tts_bridge as bridge
import run_modal_audio as runner
from korva_long_tts import run_chunked_korva


@pytest.fixture(autouse=True)
def enable_modal(monkeypatch):
    monkeypatch.setenv("MODAL_TTS_ENABLED", "1")
    monkeypatch.delenv("MODAL_MONTHLY_CAP_USD", raising=False)


def verified_budget(tmp_path, spent="0"):
    budget = guard.ModalBudget(tmp_path / "ledger.json")
    budget.reconcile(spent, "agy-verified", "test fixture", "tester")
    return budget


@pytest.mark.parametrize("contents", [None, "{", "[]", '{"version": 1, "months": {}}', '{"months": {"2026-12": {"est_usd": 0.0}}}'])
def test_ledger_missing_damaged_invalid_or_unverified_blocks_gpu(tmp_path, contents):
    path = tmp_path / "ledger.json"
    if contents is not None:
        path.write_text(contents, encoding="utf-8")
    remote = Mock()
    with pytest.raises(guard.BudgetError, match="reconcile"):
        guard.ModalBudget(path).call("tts", remote, lambda result: result)
    remote.assert_not_called()
    assert path.exists() == (contents is not None)


def test_month_rollover_requires_reconciliation(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, "_month_key", lambda: "2026-12")
    budget = verified_budget(tmp_path, "1")
    monkeypatch.setattr(guard, "_month_key", lambda: "2027-01")
    remote = Mock()
    with pytest.raises(guard.BudgetError, match="UTC month 2027-01"):
        budget.call("tts", remote, lambda result: result)
    remote.assert_not_called()
    budget.reconcile("0", "modal-billing", "invoice reference", "AGY")
    assert budget.call("tts", lambda: 4, lambda result: result) == (4, 0.016, 0.016)
    ledger = json.loads(budget.path.read_text())
    assert ledger["months"]["2026-12"]["spent_micro_usd"] == 1_000_000
    current = ledger["months"]["2027-01"]["reconciliation"]
    assert current["source"] == "modal-billing"
    assert current["month"] == "2027-01"
    assert current["by"] == "AGY"
    assert current["evidence"] == "invoice reference"
    assert current["at"]


@pytest.mark.parametrize("spent", ["25.00", "24.90"])
def test_cap_blocks_before_remote(tmp_path, spent):
    budget = verified_budget(tmp_path, spent)
    remote = Mock()
    with pytest.raises(guard.BudgetError, match="Monthly budget blocks"):
        budget.call("tts", remote, lambda result: result)
    remote.assert_not_called()


def test_concurrent_call_cannot_spend_another_calls_reservation(tmp_path):
    budget = verified_budget(tmp_path, "24.835")
    reserved = threading.Event()
    release = threading.Event()

    def first_remote():
        reserved.set()
        assert release.wait(5)
        return 4

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(budget.call, "tts", first_remote, lambda result: result)
        try:
            assert reserved.wait(5)
            with pytest.raises(guard.BudgetError, match="in progress"):
                budget.reconcile("0", "modal-usage", "verified usage", "AGY")
            second_remote = Mock()
            second = pool.submit(budget.call, "stt", second_remote, lambda result: result)
            with pytest.raises(guard.BudgetError, match="Monthly budget blocks"):
                second.result(5)
            second_remote.assert_not_called()
        finally:
            release.set()
        assert first.result(5) == (4, 0.016, 24.851)
    entry = json.loads(budget.path.read_text())["months"][guard._month_key()]
    assert entry["pending"] == {}
    assert entry["spent_micro_usd"] == 24_851_000


@pytest.mark.parametrize("failure", [TimeoutError("in doubt"), RuntimeError("remote failed")])
def test_uncertain_remote_call_keeps_reservation_until_reconciled(tmp_path, failure):
    budget = verified_budget(tmp_path, "24.835")
    with pytest.raises(type(failure)):
        budget.call("tts", Mock(side_effect=failure), lambda result: result)
    entry = json.loads(budget.path.read_text())["months"][guard._month_key()]
    assert entry["spent_micro_usd"] == 24_835_000
    assert sum(hold["micro_usd"] for hold in entry["pending"].values()) == guard.RESERVATION_MICRO_USD
    remote = Mock(return_value=4)
    with pytest.raises(guard.BudgetError, match="Monthly budget blocks"):
        budget.call("tts", remote, lambda result: result)
    remote.assert_not_called()
    budget.reconcile("24.835", "modal-usage", "verified usage", "AGY")
    assert budget.call("tts", remote, lambda result: result) == (4, 0.016, 24.851)


def test_reject_small_in_cli_before_remote(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["run_modal_audio.py", "--stt-only-wav", str(tmp_path / "in.wav"),
                                      "--stt-tier", "small"])
    remote = Mock()
    monkeypatch.setattr(runner, "_call_modal", remote)
    with pytest.raises(SystemExit, match="2"):
        runner.main()
    assert "invalid choice: 'small'" in capsys.readouterr().err
    remote.assert_not_called()


@pytest.mark.parametrize("blocked_by", ["missing", "cap", "disabled"])
def test_direct_tts_routes_to_cpu_before_remote(tmp_path, monkeypatch, blocked_by):
    budget = verified_budget(tmp_path, "25.00")
    if blocked_by == "missing":
        budget.path.unlink()
    if blocked_by == "disabled":
        budget.reconcile("0", "modal-usage", "verified usage", "AGY")
        monkeypatch.setenv("MODAL_TTS_ENABLED", "0")
    audio = tmp_path / "out.wav"
    monkeypatch.setattr(sys, "argv", ["run_modal_audio.py", "--ledger", str(budget.path),
                                      "--provider", "korva-tts", "--voice", "huu_dat",
                                      "--text", "Xin chào.", "--out-wav", str(audio)])
    monkeypatch.setattr(runner, "_run_local_cpu_tts", Mock(side_effect=lambda *_: audio.write_bytes(b"offline")))
    remote = Mock()
    monkeypatch.setattr(runner, "_call_modal", remote)
    runner.main()
    assert audio.read_bytes() == b"offline"
    runner._run_local_cpu_tts.assert_called_once()
    remote.assert_not_called()


class OfflineCPU:
    def synthesize(self, text, *, voice, lang):
        return b"\x00" * 3200, None

    def save_audio(self, frames, path):
        with wave.open(path, "wb") as output:
            output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            output.writeframes(frames)


@pytest.mark.parametrize("condition", ["cap", "remote_error", "timeout", "disabled"])
def test_korva_bridge_cpu_fallback(tmp_path, monkeypatch, condition):
    monkeypatch.setitem(sys.modules, "korvatts", SimpleNamespace(TTS=OfflineCPU))
    monkeypatch.setattr(bridge, "_find_modal_python", lambda: Path(sys.executable))
    run = Mock(return_value=SimpleNamespace(returncode=2 if condition == "cap" else 1))
    if condition == "timeout":
        run.side_effect = subprocess.TimeoutExpired("offline", 660)
    elif condition == "disabled":
        monkeypatch.setenv("MODAL_TTS_ENABLED", "0")
    monkeypatch.setattr(bridge.subprocess, "run", run)
    out = tmp_path / "cpu.wav"
    run_chunked_korva("Xin chào.", out, voice="huu_dat")
    with wave.open(str(out), "rb") as audio:
        assert audio.getnframes() == 1600
    if condition == "disabled":
        run.assert_not_called()
    else:
        run.assert_called_once()
        request_path = Path(run.call_args.args[0][-1])
        assert not request_path.exists()


def test_cpu_fallback_disables_modal_bridge_and_passes_report_path(tmp_path, monkeypatch):
    output = tmp_path / "out.wav"
    report = tmp_path / "tts_report.json"
    run = Mock()
    monkeypatch.setattr(runner.subprocess, "run", run)
    runner._run_local_cpu_tts("korva-tts", "huu_dat", "Xin chào.", output, report, 260, 180)
    assert run.call_args.args[0][-2:] == ["--report-json", str(report)]
    assert run.call_args.kwargs["env"]["MODAL_TTS_ENABLED"] == "0"
    assert not output.with_suffix(".fallback_input.txt").exists()


def test_cli_reconciliation_requires_evidence_and_cannot_raise_cap(tmp_path, monkeypatch, capsys):
    ledger = tmp_path / "ledger.json"
    base = ["run_modal_audio.py", "--ledger", str(ledger), "--reconcile-spent-usd", "2.5"]
    monkeypatch.setattr(sys, "argv", base)
    with pytest.raises(SystemExit, match="2"):
        runner.main()
    assert "requires source, evidence and operator" in capsys.readouterr().err
    assert not ledger.exists()
    verified = [*base, "--reconcile-source", "modal-billing", "--reconcile-evidence", "verified test invoice",
                "--reconciled-by", "AGY"]
    monkeypatch.setattr(sys, "argv", [*verified, "--cap-usd", "25.01"])
    with pytest.raises(SystemExit, match="2"):
        runner.main()
    assert "cannot exceed 25.00" in capsys.readouterr().err
    assert not ledger.exists()
    monkeypatch.setattr(sys, "argv", verified)
    runner.main()
    entry = json.loads(ledger.read_text())["months"][guard._month_key()]
    assert entry["spent_micro_usd"] == 2_500_000


def test_stt_uses_verified_budget_and_routes_remote_timeout_to_cpu(tmp_path, monkeypatch):
    budget = verified_budget(tmp_path, "24.835")
    audio = tmp_path / "in.wav"
    audio.write_bytes(b"offline")
    monkeypatch.setattr(sys, "argv", ["run_modal_audio.py", "--ledger", str(budget.path),
                                      "--stt-only-wav", str(audio)])
    remote = Mock(side_effect=TimeoutError("offline"))
    fallback = Mock()
    monkeypatch.setattr(runner, "_call_modal", remote)
    monkeypatch.setattr(runner, "_run_local_cpu_stt", fallback)
    runner.main()
    remote.assert_called_once_with("transcribe_phowhisper", wav_bytes=b"offline", tier="medium")
    fallback.assert_called_once_with(audio, "medium", None)
    entry = json.loads(budget.path.read_text())["months"][guard._month_key()]
    assert len(entry["pending"]) == 1
