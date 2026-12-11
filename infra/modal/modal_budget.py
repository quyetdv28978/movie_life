"""Fail-closed monthly Modal budget, shared by all VPS audio callers."""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import tempfile
import uuid
from contextlib import contextmanager
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

MAX_MONTHLY_USD = Decimal("25.00")
MICRO_USD = 1_000_000
T4_MICRO_USD_PER_SEC = 250  # Includes estimated CPU and RAM cost.
REMOTE_TIMEOUT_SEC = 600
OVERHEAD_SEC = 60  # Allow for container startup/idle billing.
RESERVATION_MICRO_USD = (REMOTE_TIMEOUT_SEC + OVERHEAD_SEC) * T4_MICRO_USD_PER_SEC
RECONCILIATION_SOURCES = ("modal-usage", "modal-billing", "agy-verified")


class BudgetError(RuntimeError):
    """Modal cannot be called safely under the local budget."""


def modal_enabled() -> bool:
    return os.environ.get("MODAL_TTS_ENABLED", "1").strip().lower() not in {"0", "false", "no"}


def _month_key() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")


def _decimal(value: str | int | float | Decimal) -> Decimal:
    try:
        amount = Decimal(str(value))
    except InvalidOperation as exc:
        raise BudgetError("Invalid budget amount") from exc
    if not amount.is_finite() or amount < 0:
        raise BudgetError("Budget and usage amounts must be finite and nonnegative")
    return amount


def _nonnegative_int(amount: object) -> bool:
    return type(amount) is int and amount >= 0


@contextmanager
def _lock(path: Path, mode: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as lock:
        fcntl.flock(lock, mode)
        yield


def _read_ledger(path: Path) -> dict:
    try:
        ledger = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(ledger, dict) or ledger.get("version") != 1 or not isinstance(ledger.get("months"), dict):
            raise ValueError("invalid ledger schema")
        return ledger
    except (OSError, ValueError) as exc:
        raise BudgetError(f"Ledger missing, unreadable or invalid at {path}; reconcile verified usage first") from exc


def _read_month(ledger: dict, month: str) -> dict:
    entry = ledger["months"].get(month)
    if not isinstance(entry, dict):
        raise BudgetError(f"Ledger has no verified usage for UTC month {month}; reconcile first")
    verified = entry.get("reconciliation")
    pending = entry.get("pending")
    if (
        not isinstance(verified, dict)
        or verified.get("source") not in RECONCILIATION_SOURCES
        or any(not isinstance(verified.get(key), str) or not verified[key].strip()
               for key in ("evidence", "by", "at"))
        or verified.get("month") != month
        or not _nonnegative_int(entry.get("spent_micro_usd"))
        or not isinstance(pending, dict)
        or any(not isinstance(hold, dict)
               or hold.get("micro_usd") != RESERVATION_MICRO_USD
               or not isinstance(hold.get("action"), str)
               for hold in pending.values())
    ):
        raise BudgetError(f"Ledger entry for {month} has invalid schema; reconcile verified usage first")
    return entry


def _write_ledger(path: Path, ledger: dict) -> None:
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as output:
            temp_path = Path(output.name)
            json.dump(ledger, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp_path, path)
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


class ModalBudget:
    def __init__(self, path: Path, cap_usd: str | Decimal = MAX_MONTHLY_USD):
        self.path = path.resolve()
        cap = _decimal(cap_usd)
        if cap > MAX_MONTHLY_USD:
            raise BudgetError(f"Budget cap cannot exceed {MAX_MONTHLY_USD} USD")
        self.cap = int(cap * MICRO_USD)
        self.ledger_lock = self.path.with_name(self.path.name + ".lock")
        self.calls_lock = self.path.with_name(self.path.name + ".calls.lock")

    def reconcile(self, spent_usd: str, source: str, evidence: str, operator: str) -> None:
        """Replace current-month estimates with explicitly attested usage."""
        if source not in RECONCILIATION_SOURCES or not evidence.strip() or not operator.strip():
            raise BudgetError("Reconciliation requires a trusted source, evidence reference and operator")
        spent = int((_decimal(spent_usd) * MICRO_USD).to_integral_value(rounding=ROUND_CEILING))
        try:
            with _lock(self.calls_lock, fcntl.LOCK_EX | fcntl.LOCK_NB), _lock(self.ledger_lock, fcntl.LOCK_EX):
                month = _month_key()
                try:
                    ledger = _read_ledger(self.path)
                except BudgetError:
                    ledger = {"version": 1, "months": {}}
                ledger["months"][month] = {
                    "spent_micro_usd": spent,
                    "pending": {},
                    "reconciliation": {
                        "source": source, "evidence": evidence.strip(), "by": operator.strip(),
                        "at": dt.datetime.now(dt.timezone.utc).isoformat(), "month": month,
                    },
                }
                _write_ledger(self.path, ledger)
        except BlockingIOError as exc:
            raise BudgetError("Modal call in progress; reconcile after verifying all charges and timeouts") from exc

    def call(self, action: str, remote, get_gpu_seconds):
        """Reserve before any remote call and retain the hold on uncertain results."""
        if not modal_enabled():
            raise BudgetError("Modal disabled by MODAL_TTS_ENABLED")
        with _lock(self.calls_lock, fcntl.LOCK_SH):
            month = _month_key()
            reservation_id = uuid.uuid4().hex
            with _lock(self.ledger_lock, fcntl.LOCK_EX):
                ledger = _read_ledger(self.path)
                entry = _read_month(ledger, month)
                committed = entry["spent_micro_usd"] + len(entry["pending"]) * RESERVATION_MICRO_USD
                if committed + RESERVATION_MICRO_USD > self.cap:
                    raise BudgetError(f"Monthly budget blocks {action} ({committed / MICRO_USD:.6f} USD committed)")
                entry["pending"][reservation_id] = {"action": action, "micro_usd": RESERVATION_MICRO_USD}
                _write_ledger(self.path, ledger)

            result = remote()
            gpu_seconds = _decimal(get_gpu_seconds(result))
            if gpu_seconds > REMOTE_TIMEOUT_SEC:
                raise BudgetError("Reported duration exceeds the reserved timeout; reconcile Modal usage")
            charge = int(((gpu_seconds + OVERHEAD_SEC) * T4_MICRO_USD_PER_SEC).to_integral_value(rounding=ROUND_CEILING))

            with _lock(self.ledger_lock, fcntl.LOCK_EX):
                ledger = _read_ledger(self.path)
                entry = _read_month(ledger, month)
                if reservation_id not in entry["pending"]:
                    raise BudgetError("Reservation disappeared before settlement; reconcile Modal usage")
                del entry["pending"][reservation_id]
                entry["spent_micro_usd"] += charge
                _write_ledger(self.path, ledger)
                return result, charge / MICRO_USD, entry["spent_micro_usd"] / MICRO_USD
