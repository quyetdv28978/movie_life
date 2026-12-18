import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "infra/modal"))

import gpu_fallback as gf  # noqa: E402
from modal_budget import BudgetError  # noqa: E402


class TestGpuFallback(unittest.TestCase):
    def test_trigger_only_on_budget_or_infra_exhaustion(self):
        self.assertTrue(gf.is_modal_fallback_trigger(BudgetError("Monthly budget blocks m20"), BudgetError))
        self.assertTrue(gf.is_modal_fallback_trigger(RuntimeError("HTTP 402 Payment Required: out of credits"), BudgetError))
        self.assertTrue(gf.is_modal_fallback_trigger(RuntimeError("Modal quota exceeded (429)"), BudgetError))
        # Must NEVER mask scene/QA defects
        self.assertFalse(gf.is_modal_fallback_trigger(RuntimeError("Readcheck failed on beat01: overlap"), BudgetError))
        self.assertFalse(gf.is_modal_fallback_trigger(RuntimeError("FAIL-LOUD M-20 HARD GATE 3: palette mismatch"), BudgetError))
        self.assertFalse(gf.is_modal_fallback_trigger(RuntimeError("SwiftShader software WebGL blocked"), BudgetError))
        self.assertFalse(gf.is_modal_fallback_trigger(ValueError("Invalid segment duration"), BudgetError))

    def test_cascade_lightning_success(self):
        fake_mp4 = b"fake-mp4-bytes-lightning"
        fake_sha = hashlib.sha256(fake_mp4).hexdigest()
        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]

        def ok_lightning(*_a, **_kw):
            return [{"item": to_launch[0], "sr": {"mp4_bytes": fake_mp4, "mp4_sha256": fake_sha, "elapsed": 12.3, "renderer": "NVIDIA T4 Lightning"}, "error": None}]

        def fail_kaggle(*_a, **_kw):
            raise AssertionError("Kaggle must not be called when Lightning succeeds")

        provider, outcomes, events = gf.render_segments_with_fallback(
            ep_id="ep_test",
            to_launch=to_launch,
            project_files={},
            explainer_extra_files={},
            prepare_render_core_fn=lambda s, d: d,
            chain=["lightning", "kaggle"],
            trigger_reason="BudgetError: cap reached",
            runners={"lightning": ok_lightning, "kaggle": fail_kaggle},
        )
        self.assertEqual(provider, "lightning")
        self.assertEqual(len(outcomes), 1)
        self.assertEqual(outcomes[0]["sr"]["mp4_sha256"], fake_sha)
        self.assertEqual([e["tier"] for e in events], ["modal", "lightning"])
        self.assertEqual(events[1]["status"], "ok")

    def test_cascade_lightning_fail_to_kaggle(self):
        fake_mp4 = b"fake-mp4-bytes-kaggle"
        fake_sha = hashlib.sha256(fake_mp4).hexdigest()
        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]

        def fail_lightning(*_a, **_kw):
            raise RuntimeError("Lightning Studio out of credits")

        def ok_kaggle(*_a, **_kw):
            return [{"item": to_launch[0], "sr": {"mp4_bytes": fake_mp4, "mp4_sha256": fake_sha, "elapsed": 45.0, "renderer": "NVIDIA T4 Kaggle"}, "error": None}]

        provider, outcomes, events = gf.render_segments_with_fallback(
            ep_id="ep_test",
            to_launch=to_launch,
            project_files={},
            explainer_extra_files={},
            prepare_render_core_fn=lambda s, d: d,
            chain=["lightning", "kaggle"],
            trigger_reason="BudgetError: cap reached",
            runners={"lightning": fail_lightning, "kaggle": ok_kaggle},
        )
        self.assertEqual(provider, "kaggle")
        self.assertEqual(outcomes[0]["sr"]["mp4_sha256"], fake_sha)
        self.assertEqual([(e["tier"], e["status"]) for e in events], [
            ("modal", "fallback_triggered"),
            ("lightning", "failed"),
            ("kaggle", "ok"),
        ])

    def test_all_tiers_fail_raises_clear_error(self):
        with self.assertRaises(RuntimeError) as ctx:
            gf.render_segments_with_fallback(
                ep_id="ep_test",
                to_launch=[],
                project_files={},
                explainer_extra_files={},
                prepare_render_core_fn=lambda s, d: d,
                chain=["lightning", "kaggle"],
                trigger_reason="BudgetError",
                runners={
                    "lightning": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("L down")),
                    "kaggle": lambda *a, **k: (_ for _ in ()).throw(RuntimeError("K down")),
                },
            )
        self.assertIn("lightning: RuntimeError: L down", str(ctx.exception))
        self.assertIn("kaggle: RuntimeError: K down", str(ctx.exception))

    def test_kaggle_bundle_script_compiles(self):
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td)
            (stage / "job_manifest.json").write_text('{"segments":[]}', encoding="utf-8")
            (stage / "run_batch_segments.py").write_text(gf._build_remote_worker_source(), encoding="utf-8")
            script_src = gf.build_kaggle_bundle_script(stage)
            compile(script_src, "kaggle_m20_main.py", "exec")
            compile(gf._build_remote_worker_source(), "run_batch_segments.py", "exec")

    def test_parse_fallback_order(self):
        self.assertEqual(gf.parse_fallback_order("kaggle,lightning"), ["kaggle", "lightning"])
        self.assertEqual(gf.parse_fallback_order("invalid,lightning,lightning"), ["lightning"])
        self.assertEqual(gf.parse_fallback_order(""), ["lightning", "kaggle"])


if __name__ == "__main__":
    unittest.main()
