from __future__ import annotations

import ast
import sys
import types
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "infra" / "modal" / "tts_stt_app.py"
PIN = "tokenizers>=0.20,<0.22"


def _load_helpers() -> dict[str, Any]:
    """Exec only the provider-report helpers (the app module imports modal)."""
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    nodes = [
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef)
        and n.name in {"_collect_session_providers", "_ort_provider_report"}
    ]
    assert len(nodes) == 2, [n.name for n in nodes]
    ns: dict[str, Any] = {"Any": Any}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(APP), "exec"), ns)
    return ns


class _FakeSession:
    def __init__(self, providers: list[str]) -> None:
        self._providers = providers

    def get_providers(self) -> list[str]:
        return list(self._providers)


class TestModalTtsImagePins(unittest.TestCase):
    def test_tokenizers_pin_in_both_pip_install_steps(self) -> None:
        # tokenizers 1.0.0 removed get_vocab and breaks ZeroTTS (M-21, #10508).
        # The pin must appear in pip_install AND in the later run_commands
        # pip install (transformers), or that step can upgrade it back to 1.0.0.
        src = APP.read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count(PIN), 2)
        self.assertIn(f'"{PIN}"', src)
        self.assertIn(f"'{PIN}'", src)

    def test_onnxruntime_gpu_pin_matches_cuda_12_4_image(self) -> None:
        # #10547: ORT >=1.27 (PyPI) needs CUDA 13, 1.21-1.26 need CUDA >=12.8;
        # this image is CUDA 12.4.1, so ORT must stay on the 1.20.x line
        # (CUDA 12.x any minor + cuDNN 9). Bump both together or neither.
        src = APP.read_text(encoding="utf-8")
        self.assertIn("nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04", src)
        self.assertIn("onnxruntime-gpu==1.20.2", src)
        self.assertNotIn("onnxruntime-gpu==1.32.0", src)

    def test_no_hardcoded_cuda_device_claim(self) -> None:
        # device must come from the actual session provider, never assumed.
        src = APP.read_text(encoding="utf-8")
        self.assertNotIn('device_used = "CUDAExecutionProvider"', src)
        self.assertIn("get_available_providers", src)


class TestOrtProviderReport(unittest.TestCase):
    def setUp(self) -> None:
        self.helpers = _load_helpers()
        self._saved = sys.modules.get("onnxruntime")

    def tearDown(self) -> None:
        if self._saved is None:
            sys.modules.pop("onnxruntime", None)
        else:
            sys.modules["onnxruntime"] = self._saved

    def _install_fake_ort(self, available: list[str]) -> None:
        fake = types.ModuleType("onnxruntime")
        fake.__version__ = "1.20.2"  # type: ignore[attr-defined]
        fake.get_available_providers = lambda: list(available)  # type: ignore[attr-defined]
        sys.modules["onnxruntime"] = fake

    def test_cuda_session_reports_actual_provider(self) -> None:
        self._install_fake_ort(["CUDAExecutionProvider", "CPUExecutionProvider"])
        tts = types.SimpleNamespace(
            sessions={"main": _FakeSession(["CUDAExecutionProvider", "CPUExecutionProvider"])}
        )
        report = self.helpers["_ort_provider_report"](tts, "zerotts")
        self.assertEqual(report["actual_provider"], "CUDAExecutionProvider")
        self.assertEqual(report["onnxruntime_version"], "1.20.2")
        self.assertIn("CUDAExecutionProvider", report["available_providers"])

    def test_cpu_fallback_fails_loud(self) -> None:
        self._install_fake_ort(["CUDAExecutionProvider", "CPUExecutionProvider"])
        tts = types.SimpleNamespace(sessions=[_FakeSession(["CPUExecutionProvider"])])
        with self.assertRaises(RuntimeError):
            self.helpers["_ort_provider_report"](tts, "zerotts")

    def test_cuda_unavailable_fails_loud(self) -> None:
        self._install_fake_ort(["CPUExecutionProvider"])
        tts = types.SimpleNamespace(sessions=[_FakeSession(["CPUExecutionProvider"])])
        with self.assertRaises(RuntimeError):
            self.helpers["_ort_provider_report"](tts, "korva-tts")

    def test_zerotts_rejects_one_cpu_only_session(self) -> None:
        self._install_fake_ort(["CUDAExecutionProvider", "CPUExecutionProvider"])
        tts = types.SimpleNamespace(
            sessions=[
                _FakeSession(["CUDAExecutionProvider", "CPUExecutionProvider"]),
                _FakeSession(["CPUExecutionProvider"]),
            ]
        )
        with self.assertRaisesRegex(RuntimeError, "every ONNX session must prefer CUDA"):
            self.helpers["_ort_provider_report"](tts, "zerotts")

    def test_korva_active_provider_attribute(self) -> None:
        self._install_fake_ort(["CUDAExecutionProvider", "CPUExecutionProvider"])
        tts = types.SimpleNamespace(
            sessions=types.SimpleNamespace(active_provider="CUDAExecutionProvider")
        )
        report = self.helpers["_ort_provider_report"](tts, "korva-tts")
        self.assertEqual(report["actual_provider"], "CUDAExecutionProvider")


if __name__ == "__main__":
    unittest.main()
