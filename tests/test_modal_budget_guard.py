"""Unit tests for Modal free-tier budget guard & monthly ledger rollover."""

from __future__ import annotations

import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "infra/modal/run_modal_audio.py"
spec = importlib.util.spec_from_file_location("run_modal_audio", MODULE_PATH)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def test_monthly_budget_cap_blocks_when_exceeded(tmp_path: Path) -> None:
    ledger = tmp_path / "ledger.json"
    allowed, spent = mod.can_use_modal(ledger, cap_usd=25.0, month="2026-12")
    assert allowed is True
    assert spent == 0.0

    # Simulate heavy GPU usage exceeding $25.00 cap
    call_usd, month_usd = mod.record_monthly_spend(ledger, gpu_sec=100_000.0, action="tts:vieneu", month="2026-12")
    assert call_usd == 25.0
    assert month_usd == 25.0

    allowed_after, spent_after = mod.can_use_modal(ledger, cap_usd=25.0, month="2026-12")
    assert allowed_after is False
    assert spent_after >= 25.0

    # Next month resets cleanly to $0.00
    allowed_next, spent_next = mod.can_use_modal(ledger, cap_usd=25.0, month="2027-01")
    assert allowed_next is True
    assert spent_next == 0.0
