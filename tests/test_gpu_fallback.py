import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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

    def test_stage_batch_dir_passes_core_subdir_not_whole_repo(self):
        # Regression #13379: prepare_render_core expects the core/ subtree
        # (see run_modal_mix.prepare_render_core call), not the whole
        # explainer-video repo; staging must land at explainer_core/core/
        # so the remote worker finds ./core/render/*.mjs.
        calls = []

        def fake_prepare(source, destination):
            calls.append((source, destination))
            destination.mkdir(parents=True, exist_ok=True)
            (destination / "marker.txt").write_text("core", encoding="utf-8")
            return destination

        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td) / "stage"
            gf._stage_batch_dir(
                stage,
                to_launch,
                {"a.html": b"<html></html>"},
                {"package.json": b"{}"},
                fake_prepare,
            )
            self.assertEqual(calls, [(gf.EXPLAINER_DIR / "core", stage / "explainer_core" / "core")])
            self.assertTrue((stage / "explainer_core" / "core" / "marker.txt").is_file())
            self.assertTrue((stage / "explainer_core" / "package.json").is_file())
            self.assertTrue((stage / "project" / "a.html").is_file())
            manifest = json.loads((stage / "job_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["segments"][0]["seg_id"], "beat01")
            compile((stage / "run_batch_segments.py").read_text(encoding="utf-8"), "run_batch_segments.py", "exec")

    def test_kaggle_submit_dry_run_uses_sys_executable(self):
        # Regression #13399/#13414: render_segments_on_kaggle used
        # sys.executable without importing sys at module level.
        # Dry-run: subprocess is mocked, no Kaggle quota is spent.
        fake_mp4 = b"fake-mp4-kaggle-dry"
        fake_sha = hashlib.sha256(fake_mp4).hexdigest()
        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]
        seen = {}

        def fake_prepare(source, destination):
            seen["prepare"] = (source, destination)
            destination.mkdir(parents=True, exist_ok=True)
            return destination

        def fake_run(cmd, **_kw):
            seen["cmd"] = cmd
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "beat01.mp4").write_bytes(fake_mp4)
            (out_dir / "batch_result.json").write_text(json.dumps({
                "segments": [{"seg_index": 0, "seg_id": "beat01", "mp4_file": "beat01.mp4",
                              "mp4_sha256": fake_sha, "elapsed": 1.0, "renderer": "dry-run"}],
            }), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        with tempfile.TemporaryDirectory() as td:
            kaggle_script = Path(td) / "run_kaggle_job.py"
            kaggle_script.write_text("# dry-run stub\n", encoding="utf-8")
            with mock.patch.object(gf, "KAGGLE_SCRIPT", kaggle_script), \
                    mock.patch.dict(os.environ, {"KAGGLE_API_TOKEN": "dry-run-test-token"}), \
                    mock.patch.object(gf.subprocess, "run", side_effect=fake_run):
                outcomes = gf.render_segments_on_kaggle(
                    ep_id="ep_test",
                    to_launch=to_launch,
                    project_files={"a.html": b"<html></html>"},
                    explainer_extra_files={},
                    prepare_render_core_fn=fake_prepare,
                )
        self.assertEqual(seen["cmd"][0], sys.executable)
        self.assertEqual(seen["prepare"][0], gf.EXPLAINER_DIR / "core")
        self.assertEqual(seen["prepare"][1].name, "core")
        self.assertEqual(seen["prepare"][1].parent.name, "explainer_core")
        self.assertEqual(outcomes[0]["sr"]["mp4_sha256"], fake_sha)

    def test_parse_fallback_order(self):
        self.assertEqual(gf.parse_fallback_order("kaggle,lightning"), ["kaggle", "lightning"])
        self.assertEqual(gf.parse_fallback_order("invalid,lightning,lightning"), ["lightning"])
        self.assertEqual(gf.parse_fallback_order(""), ["lightning", "kaggle"])

    def _load_worker_module(self):
        import types
        src = gf._build_remote_worker_source()
        mod = types.ModuleType("run_batch_segments_test")
        exec(compile(src, "run_batch_segments.py", "exec"), mod.__dict__)
        return mod

    def test_llvmpipe_defect_not_fallback_trigger(self):
        self.assertFalse(
            gf.is_modal_fallback_trigger(
                RuntimeError("Non-NVIDIA/software WebGL renderer blocked: ANGLE (Mesa, llvmpipe)"),
                BudgetError,
            )
        )

    def test_kaggle_synthetic_icd_dry_run_success(self):
        wm = self._load_worker_module()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            runtime_dir = root / "runtime"
            lib_dir = root / "nvidia_lib64"
            egl_dir = root / "egl_vendor.d"
            vk_dir = root / "vk_icd.d"
            for d in (lib_dir, egl_dir, vk_dir):
                d.mkdir(parents=True, exist_ok=True)
            (egl_dir / "50_mesa.json").write_text('{"file_format_version":"1.0.0","ICD":{"library_path":"libEGL_mesa.so.0"}}', encoding="utf-8")
            egl_so = lib_dir / "libEGL_nvidia.so.0"
            glx_so = lib_dir / "libGLX_nvidia.so.0"
            egl_so.write_bytes(b"\x7fELF-egl")
            glx_so.write_bytes(b"\x7fELF-glx")

            calls = []

            def fake_run(cmd, cwd=None, env=None, check=True):
                calls.append((cmd, env))
                if cmd[0] == "nvidia-smi":
                    return subprocess.CompletedProcess(cmd, 0, stdout="Tesla T4, 580.178.04, 15360 MiB\n", stderr="")
                if cmd[0] == "ldd":
                    return subprocess.CompletedProcess(cmd, 0, stdout="\tlibnvidia-glsi.so.580 => /usr/local/nvidia/lib64/libnvidia-glsi.so.580\n", stderr="")
                raise AssertionError(f"Unexpected cmd: {cmd}")

            with mock.patch.object(wm.shutil, "which", return_value="/usr/bin/ldd"):
                env_overlay, info, err = wm._prepare_kaggle_nvidia_icd_env(
                    runtime_dir,
                    "kaggle",
                    base_env={"LD_LIBRARY_PATH": f"{lib_dir}:/usr/local/cuda/lib64:{lib_dir}"},
                    egl_icd_dirs=[egl_dir],
                    vk_icd_dirs=[vk_dir],
                    lib_dirs=[lib_dir],
                    run_cmd=fake_run,
                    verify_ldd=True,
                )

            self.assertIsNone(err)
            self.assertTrue(info["active"])
            self.assertEqual(info["source"], "synthetic")
            self.assertEqual(info["vk_source"], "synthetic")
            synth_egl = runtime_dir / "nvidia_icd" / "10_nvidia.json"
            synth_vk = runtime_dir / "nvidia_icd" / "nvidia_icd.json"
            self.assertEqual(env_overlay["__EGL_VENDOR_LIBRARY_FILENAMES"], str(synth_egl))
            self.assertEqual(env_overlay["VK_ICD_FILENAMES"], str(synth_vk))
            self.assertEqual(env_overlay["LD_LIBRARY_PATH"], f"{lib_dir}:/usr/local/cuda/lib64")
            egl_json = json.loads(synth_egl.read_text(encoding="utf-8"))
            vk_json = json.loads(synth_vk.read_text(encoding="utf-8"))
            self.assertEqual(egl_json["ICD"]["library_path"], str(egl_so))
            self.assertEqual(vk_json["ICD"]["library_path"], str(glx_so))
            self.assertEqual([c[0][0] for c in calls], ["nvidia-smi", "ldd"])

    def test_kaggle_synthetic_icd_aborts_when_gpu_or_lib_missing_or_ldd_broken(self):
        wm = self._load_worker_module()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            empty_egl = root / "empty_egl"
            empty_vk = root / "empty_vk"
            empty_lib = root / "empty_lib"
            nv_lib = root / "nv_lib"
            for d in (empty_egl, empty_vk, empty_lib, nv_lib):
                d.mkdir(parents=True, exist_ok=True)
            (nv_lib / "libEGL_nvidia.so.0").write_bytes(b"\x7fELF-egl")

            # A: nvidia-smi fails
            env_a, info_a, err_a = wm._prepare_kaggle_nvidia_icd_env(
                root / "rt_a",
                "kaggle",
                base_env={},
                egl_icd_dirs=[empty_egl],
                vk_icd_dirs=[empty_vk],
                lib_dirs=[nv_lib],
                run_cmd=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, stdout="", stderr="NVIDIA-SMI has failed"),
            )
            self.assertEqual(env_a, {})
            self.assertFalse(info_a["active"])
            self.assertIn("nvidia-smi failed", err_a)
            self.assertFalse((root / "rt_a" / "nvidia_icd" / "10_nvidia.json").exists())

            # B: GPU present, libEGL_nvidia.so.0 missing
            env_b, info_b, err_b = wm._prepare_kaggle_nvidia_icd_env(
                root / "rt_b",
                "kaggle",
                base_env={},
                egl_icd_dirs=[empty_egl],
                vk_icd_dirs=[empty_vk],
                lib_dirs=[empty_lib],
                run_cmd=lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, stdout="Tesla T4, 580.178.04, 15360 MiB\n", stderr=""),
            )
            self.assertEqual(env_b, {})
            self.assertFalse(info_b["active"])
            self.assertIn("libEGL_nvidia.so.0 not found", err_b)
            self.assertFalse((root / "rt_b" / "nvidia_icd" / "10_nvidia.json").exists())

            # C: ldd reports missing dependency
            def fake_ldd_fail(cmd, **_kw):
                if cmd[0] == "nvidia-smi":
                    return subprocess.CompletedProcess(cmd, 0, stdout="Tesla T4, 580.178.04, 15360 MiB\n", stderr="")
                return subprocess.CompletedProcess(cmd, 0, stdout="\tlibnvidia-glsi.so => not found\n", stderr="")

            with mock.patch.object(wm.shutil, "which", return_value="/usr/bin/ldd"):
                env_c, info_c, err_c = wm._prepare_kaggle_nvidia_icd_env(
                    root / "rt_c",
                    "kaggle",
                    base_env={},
                    egl_icd_dirs=[empty_egl],
                    vk_icd_dirs=[empty_vk],
                    lib_dirs=[nv_lib],
                    run_cmd=fake_ldd_fail,
                    verify_ldd=True,
                )
            self.assertEqual(env_c, {})
            self.assertFalse(info_c["active"])
            self.assertIn("ldd check failed", err_c)
            self.assertIn("not found", err_c)

    def test_kaggle_icd_inactive_on_lightning_mode(self):
        wm = self._load_worker_module()
        with tempfile.TemporaryDirectory() as td:
            env_overlay, info, err = wm._prepare_kaggle_nvidia_icd_env(
                Path(td),
                "lightning",
                run_cmd=lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("nvidia-smi must not run on lightning")),
            )
            self.assertEqual(env_overlay, {})
            self.assertEqual(info, {"active": False, "reason": "mode=lightning"})
            self.assertIsNone(err)

    def test_software_renderer_gate_blocks_mesa_llvmpipe_and_swiftshader_before_manifest(self):
        wm = self._load_worker_module()
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td) / "rt"
            work = Path(td) / "work"
            out = Path(td) / "out"
            rt.mkdir()
            work.mkdir()

            def _mock_probe(renderer_str, vendor_str):
                def _fake_run(cmd, **_kw):
                    if cmd[0] == "node" and "-e" in cmd:
                        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"renderer": renderer_str, "vendor": vendor_str}) + "\n", stderr="")
                    if cmd[0] == "node" and "-v" in cmd:
                        return subprocess.CompletedProcess(cmd, 0, stdout="v20.0.0\n", stderr="")
                    if cmd[0] == "ffmpeg":
                        return subprocess.CompletedProcess(cmd, 0, stdout="ffmpeg version 6.1\n", stderr="")
                    raise AssertionError(f"Unexpected cmd: {cmd}")
                return _fake_run

            with mock.patch.dict(os.environ, {"ALLOW_SWIFTSHADER_FALLBACK": "0"}):
                for bad_renderer, bad_vendor in (
                    ("ANGLE (Mesa, llvmpipe (LLVM 20.1.2 256 bits), OpenGL ES 3.2)", "Google Inc. (Mesa)"),
                    ("ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)", "Google Inc. (Google)"),
                ):
                    with mock.patch.object(wm, "_run", side_effect=_mock_probe(bad_renderer, bad_vendor)):
                        _webgl, _ver, err = wm._probe_gpu_webgl(rt, extra_env={"__EGL_VENDOR_LIBRARY_FILENAMES": "/tmp/10_nvidia.json"}, mode="kaggle")
                    self.assertIsNotNone(err)
                    self.assertIn("Non-NVIDIA/software WebGL renderer blocked", err)

                with mock.patch.object(wm, "_run", side_effect=_mock_probe("ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)", "Google Inc. (NVIDIA Corporation)")):
                    webgl_ok, _ver_ok, err_ok = wm._probe_gpu_webgl(rt, extra_env={"__EGL_VENDOR_LIBRARY_FILENAMES": "/tmp/10_nvidia.json"}, mode="kaggle")
                self.assertIsNone(err_ok)
                self.assertIn("Tesla T4", webgl_ok["renderer"])

            # End-to-end run_batch without job_manifest.json must fail at WebGL gate with rc=2
            with mock.patch.object(wm, "_ensure_node_and_ffmpeg"), \
                    mock.patch.object(wm, "_ensure_explainer_runtime"), \
                    mock.patch.object(wm, "_prepare_kaggle_nvidia_icd_env", return_value=({"__EGL_VENDOR_LIBRARY_FILENAMES": "/tmp/10_nvidia.json"}, {"active": True, "source": "synthetic"}, None)), \
                    mock.patch.object(wm, "_probe_gpu_webgl", return_value=({"renderer": "ANGLE (Mesa, llvmpipe (LLVM 20.1.2 256 bits), OpenGL ES 3.2)", "vendor": "Google Inc. (Mesa)"}, {"node": "v20", "ffmpeg": "ff"}, "Non-NVIDIA/software WebGL renderer blocked on fallback GPU: Mesa llvmpipe")):
                rc = wm.run_batch(work, out, rt, "kaggle")

            self.assertEqual(rc, 2)
            res = json.loads((out / "batch_result.json").read_text(encoding="utf-8"))
            self.assertFalse(res["ok"])
            self.assertIn("Non-NVIDIA/software WebGL renderer blocked", res["error"])
            self.assertEqual(res["nvidia_icd"]["source"], "synthetic")

    def test_embedded_js_syntax_via_node_check(self):
        import re as _re
        wm = self._load_worker_module()
        src = gf._build_remote_worker_source()
        m = _re.search(r'probe_js = r"""\n(.*?)\n"""', src, _re.S)
        self.assertIsNotNone(m, "Could not extract probe_js from generated worker source")
        with tempfile.TemporaryDirectory() as td:
            for name, code in (("probe.mjs", m.group(1)), ("seg_runner.mjs", wm.SEG_RUNNER_JS)):
                p = Path(td) / name
                p.write_text(code, encoding="utf-8")
                chk = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True, check=False)
                self.assertEqual(chk.returncode, 0, f"node --check failed on {name}: {chk.stderr}")

    def test_kaggle_inline_limit_rejects_large_bundle(self):
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td)
            # Incompressible random bytes above INLINE_KAGGLE_PAYLOAD_BYTES
            (stage / "big.bin").write_bytes(os.urandom(gf.INLINE_KAGGLE_PAYLOAD_BYTES + 65536))
            with self.assertRaises(RuntimeError) as ctx:
                gf.build_kaggle_bundle_script(stage)
            self.assertIn("inline", str(ctx.exception).lower())
            self.assertIn("SaveKernel", str(ctx.exception))

    def test_kaggle_url_bootstrap_verifies_sha_and_fails_closed(self):
        import http.server
        import io as _io
        import tarfile as _tarfile
        import threading

        buf = _io.BytesIO()
        worker_code = b"import sys; print('bootstrap_worker_ok'); sys.exit(0)\n"
        with _tarfile.open(fileobj=buf, mode="w:gz") as tf:
            ti = _tarfile.TarInfo("run_batch_segments.py")
            ti.size = len(worker_code)
            tf.addfile(ti, _io.BytesIO(worker_code))
        tar_bytes = buf.getvalue()
        tar_sha = hashlib.sha256(tar_bytes).hexdigest()

        seen_ua = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen_ua.append(self.headers.get("User-Agent"))
                self.send_response(200)
                self.send_header("Content-Length", str(len(tar_bytes)))
                self.end_headers()
                self.wfile.write(tar_bytes)

            def log_message(self, format, *args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}/m20_bundle.tar.gz"
            ok_script = gf.build_kaggle_url_bootstrap_script(url, tar_sha, len(tar_bytes))
            self.assertLess(len(ok_script.encode("utf-8")), 10 * 1024)
            compile(ok_script, "kaggle_url_bootstrap.py", "exec")

            with tempfile.TemporaryDirectory() as td:
                def _sandbox(src: str, name: str) -> str:
                    base = Path(td) / name
                    return (
                        src.replace('Path("/kaggle/working")', f'Path({str(base / "out")!r})')
                        .replace('Path("/tmp/m20_kaggle_work")', f'Path({str(base / "work")!r})')
                        .replace('Path("/tmp/m20_bundle.tar.gz")', f'Path({str(base / "bundle.tar.gz")!r})')
                    )

                sp = Path(td) / "ok.py"
                sp.write_text(_sandbox(ok_script, "ok"), encoding="utf-8")
                proc = subprocess.run([sys.executable, str(sp)], capture_output=True, text=True, check=False)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("bootstrap_worker_ok", proc.stdout)
                self.assertEqual(seen_ua[0], gf.KAGGLE_FETCH_USER_AGENT)

                # SHA-256 mismatch must fail closed with rc=3 and batch_result.json ok=False
                bad_sha_script = gf.build_kaggle_url_bootstrap_script(url, "0" * 64, len(tar_bytes))
                bp = Path(td) / "bad_sha.py"
                bp.write_text(_sandbox(bad_sha_script, "sha"), encoding="utf-8")
                proc_sha = subprocess.run([sys.executable, str(bp)], capture_output=True, text=True, check=False)
                self.assertEqual(proc_sha.returncode, 3)
                br_sha = json.loads((Path(td) / "sha" / "out" / "batch_result.json").read_text(encoding="utf-8"))
                self.assertFalse(br_sha["ok"])
                self.assertIn("SHA-256 mismatch", br_sha["error"])

                # Size mismatch must fail closed with rc=3 and batch_result.json ok=False
                bad_sz_script = gf.build_kaggle_url_bootstrap_script(url, tar_sha, len(tar_bytes) + 1)
                bs = Path(td) / "bad_sz.py"
                bs.write_text(_sandbox(bad_sz_script, "sz"), encoding="utf-8")
                proc_sz = subprocess.run([sys.executable, str(bs)], capture_output=True, text=True, check=False)
                self.assertEqual(proc_sz.returncode, 3)
                br_sz = json.loads((Path(td) / "sz" / "out" / "batch_result.json").read_text(encoding="utf-8"))
                self.assertFalse(br_sz["ok"])
                self.assertIn("size mismatch", br_sz["error"])
        finally:
            srv.shutdown()
            srv.server_close()

    def test_render_segments_on_kaggle_offloads_large_and_cleans_up(self):
        fake_mp4 = b"fake-mp4-large-kaggle"
        fake_sha = hashlib.sha256(fake_mp4).hexdigest()
        big_blob = os.urandom(gf.INLINE_KAGGLE_PAYLOAD_BYTES + 65536)
        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]

        for should_fail in (False, True):
            seen = {"published": 0, "cleaned": [], "script_len": None}

            def fake_prepare(_s, d):
                d.mkdir(parents=True, exist_ok=True)
                return d

            def fake_publish(raw_tar, _td):
                seen["published"] += 1
                return ("https://agents.meldtray.com/previews/deadbeef01234567/m20_bundle.tar.gz", hashlib.sha256(raw_tar).hexdigest(), "deadbeef01234567")

            def fake_cleanup(token):
                seen["cleaned"].append(token)

            def fake_run(cmd, **_kw):
                sp = Path(cmd[cmd.index("--script") + 1])
                seen["script_len"] = sp.stat().st_size
                if should_fail:
                    return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="simulated failure")
                out_dir = Path(cmd[cmd.index("--out-dir") + 1])
                out_dir.mkdir(parents=True, exist_ok=True)
                (out_dir / "beat01.mp4").write_bytes(fake_mp4)
                (out_dir / "batch_result.json").write_text(json.dumps({
                    "segments": [{"seg_index": 0, "seg_id": "beat01", "mp4_file": "beat01.mp4",
                                  "mp4_sha256": fake_sha, "elapsed": 1.0, "renderer": "Tesla T4"}],
                }), encoding="utf-8")
                return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

            with tempfile.TemporaryDirectory() as td:
                ks = Path(td) / "run_kaggle_job.py"
                ks.write_text("# stub\n", encoding="utf-8")
                with mock.patch.object(gf, "KAGGLE_SCRIPT", ks), \
                        mock.patch.dict(os.environ, {"KAGGLE_API_TOKEN": "dry-run-token"}), \
                        mock.patch.object(gf, "_publish_kaggle_bundle", side_effect=fake_publish), \
                        mock.patch.object(gf, "_cleanup_published_bundle", side_effect=fake_cleanup), \
                        mock.patch.object(gf.subprocess, "run", side_effect=fake_run):
                    if should_fail:
                        with self.assertRaises(RuntimeError):
                            gf.render_segments_on_kaggle("ep_big", to_launch, {"a.bin": big_blob}, {}, fake_prepare)
                    else:
                        outcomes = gf.render_segments_on_kaggle("ep_big", to_launch, {"a.bin": big_blob}, {}, fake_prepare)
                        self.assertEqual(outcomes[0]["sr"]["mp4_sha256"], fake_sha)
            self.assertEqual(seen["published"], 1)
            self.assertLess(seen["script_len"], 10 * 1024)
            self.assertEqual(seen["cleaned"], ["deadbeef01234567"])

    def test_render_segments_on_kaggle_small_bundle_stays_inline(self):
        fake_mp4 = b"fake-mp4-small"
        fake_sha = hashlib.sha256(fake_mp4).hexdigest()
        to_launch = [{"idx": 0, "seg_id": "beat01", "call_args": (0, {"id": "beat01", "html": "a.html", "duration": 4.0}, "9:16", 30, False, {}, {})}]
        seen = {"script_text": ""}

        def fake_prepare(_s, d):
            d.mkdir(parents=True, exist_ok=True)
            return d

        def fake_run(cmd, **_kw):
            seen["script_text"] = Path(cmd[cmd.index("--script") + 1]).read_text(encoding="utf-8")
            out_dir = Path(cmd[cmd.index("--out-dir") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "beat01.mp4").write_bytes(fake_mp4)
            (out_dir / "batch_result.json").write_text(json.dumps({
                "segments": [{"seg_index": 0, "seg_id": "beat01", "mp4_file": "beat01.mp4",
                              "mp4_sha256": fake_sha, "elapsed": 1.0, "renderer": "Tesla T4"}],
            }), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        with tempfile.TemporaryDirectory() as td:
            ks = Path(td) / "run_kaggle_job.py"
            ks.write_text("# stub\n", encoding="utf-8")
            with mock.patch.object(gf, "KAGGLE_SCRIPT", ks), \
                    mock.patch.dict(os.environ, {"KAGGLE_API_TOKEN": "dry-run-token"}), \
                    mock.patch.object(gf, "_publish_kaggle_bundle", side_effect=AssertionError("must not publish small bundle")), \
                    mock.patch.object(gf.subprocess, "run", side_effect=fake_run):
                outcomes = gf.render_segments_on_kaggle("ep_small", to_launch, {"a.html": b"<html></html>"}, {}, fake_prepare)
        self.assertIn("PAYLOAD_B64", seen["script_text"])
        self.assertEqual(outcomes[0]["sr"]["mp4_sha256"], fake_sha)


if __name__ == "__main__":
    unittest.main()
