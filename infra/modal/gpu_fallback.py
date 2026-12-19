"""3-Tier M-18 GPU Fallback Router: Modal T4 -> Lightning AI Studio -> Kaggle T4 (Google).

Invoked automatically by `run_modal_mix.py` when Modal hits its monthly `$25` `BudgetError`
or reports billing/quota/auth exhaustion (never on scene/Readcheck/M-20 gate defects).
Can also be selected explicitly via `--backend lightning` or `--backend kaggle`.
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
from typing import Callable
import urllib.request

MOVIE_LIFE_ROOT = Path("/opt/data/workspace/movie_life")
EXPLAINER_DIR = Path("/opt/data/workspace/explainer-video")
LIGHTNING_SCRIPT = MOVIE_LIFE_ROOT / "infra/lightning/run_lightning_render.sh"
_REL_KAGGLE_SCRIPT = Path(__file__).resolve().parents[1] / "kaggle" / "run_kaggle_job.py"
KAGGLE_SCRIPT = _REL_KAGGLE_SCRIPT if _REL_KAGGLE_SCRIPT.is_file() else (MOVIE_LIFE_ROOT / "infra/kaggle/run_kaggle_job.py")
MAX_KAGGLE_PAYLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety limit for staged tar.gz bundle
INLINE_KAGGLE_PAYLOAD_BYTES = 512 * 1024  # 512 KB raw tar.gz (~683 KB b64) safe for Kaggle SaveKernel source
PUBLISH_PREVIEW_BIN = Path(os.environ.get("MUSE_PUBLISH_PREVIEW_BIN", "/opt/data/.local/bin/publish-preview"))
PREVIEWS_ROOT = Path(os.environ.get("MUSE_PREVIEWS_DIR", "/opt/data/previews"))
KAGGLE_FETCH_USER_AGENT = "movie-life-kaggle-fetcher/1.0"

_INFRA_EXHAUSTION_PATTERNS = (
    "budgeterror",
    "monthly budget blocks",
    "modal disabled by modal_tts_enabled",
    "payment required",
    "http 402",
    "status 402",
    "insufficient credit",
    "credits exhausted",
    "out of credits",
    "billing",
    "quota exceeded",
    "rate limit",
    "http 429",
    "unauthenticated",
    "invalid token",
    "token not found",
    "service unavailable",
    "resource_exhausted",
    "permission_denied",
)

_NON_FALLBACK_DEFECT_PATTERNS = (
    "readcheck failed",
    "m-20 hard gate",
    "fail-loud",
    "swiftshader",
    "llvmpipe",
    "locked cđ3 ass",
    "syntaxerror",
    "referenceerror",
    "typeerror",
)


def is_modal_fallback_trigger(exc: BaseException, budget_error_cls: type[BaseException] | None = None) -> bool:
    """Return True only for Modal budget/credit/quota/infra exhaustion, NEVER for scene defects."""
    if budget_error_cls is not None and isinstance(exc, budget_error_cls):
        return True
    msg = f"{type(exc).__name__}: {exc}".lower()
    if any(bad in msg for bad in _NON_FALLBACK_DEFECT_PATTERNS):
        return False
    return any(tok in msg for tok in _INFRA_EXHAUSTION_PATTERNS)


def parse_fallback_order(raw: str | None = None) -> list[str]:
    text = raw if raw is not None else os.environ.get("M20_GPU_FALLBACK_ORDER", "lightning,kaggle")
    valid = {"lightning", "kaggle"}
    order: list[str] = []
    for part in text.split(","):
        p = part.strip().lower()
        if p in valid and p not in order:
            order.append(p)
    return order or ["lightning", "kaggle"]


def _build_remote_worker_source() -> str:
    """Standalone remote batch segment renderer executed inside Lightning Studio or Kaggle T4."""
    return textwrap.dedent(
        '''#!/usr/bin/env python3
"""Remote M-20 batch segment renderer for Lightning AI Studio / Kaggle T4 GPU."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def _run(cmd, cwd=None, env=None, check=True):
    return subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, check=check)


def _ensure_node_and_ffmpeg():
    if not shutil.which("node"):
        _run(["bash", "-lc", "curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && apt-get install -y -qq nodejs"], check=True)
    if not shutil.which("ffmpeg"):
        _run(["bash", "-lc", "apt-get update -qq && apt-get install -y -qq ffmpeg"], check=True)


def _ensure_explainer_runtime(runtime_dir: Path, explainer_core_src: Path, mode: str) -> None:
    runtime_dir.mkdir(parents=True, exist_ok=True)
    for item in explainer_core_src.iterdir():
        dst = runtime_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dst, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dst)

    nm = runtime_dir / "node_modules"
    pw_ready = (nm / "playwright-core").is_dir() or (nm / "playwright").is_dir()
    three_ready = (nm / "three").is_dir()
    if not (pw_ready and three_ready):
        pkg_json = runtime_dir / "package.json"
        if not pkg_json.is_file():
            pkg_json.write_text(
                json.dumps(
                    {
                        "name": "explainer-gpu-runtime",
                        "private": True,
                        "type": "module",
                        "dependencies": {
                            "playwright": "1.65.2",
                            "three": "^0.172.0",
                        },
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        print(f"[gpu_fallback:{mode}] Installing Node deps (three + playwright) in {runtime_dir}...", flush=True)
        _run(["npm", "install", "--no-audit", "--no-fund", "--omit=dev"], cwd=str(runtime_dir), check=True)

    pw_cache = Path.home() / ".cache" / "ms-playwright"
    if not pw_cache.is_dir() or not any(pw_cache.glob("chromium*")):
        print(f"[gpu_fallback:{mode}] Installing Playwright Chromium...", flush=True)
        _run(["npx", "playwright", "install", "chromium"], cwd=str(runtime_dir), check=True)
        if os.geteuid() == 0:
            _run(["npx", "playwright", "install-deps", "chromium"], cwd=str(runtime_dir), check=False)


DEFAULT_EGL_ICD_DIRS = (
    Path("/usr/share/glvnd/egl_vendor.d"),
    Path("/etc/glvnd/egl_vendor.d"),
)
DEFAULT_VK_ICD_DIRS = (
    Path("/usr/share/vulkan/icd.d"),
    Path("/etc/vulkan/icd.d"),
)
DEFAULT_NVIDIA_LIB_DIRS = (
    Path("/usr/local/nvidia/lib64"),
    Path("/usr/lib/x86_64-linux-gnu"),
    Path("/usr/lib64"),
    Path("/lib/x86_64-linux-gnu"),
)
_SOFTWARE_RENDERER_TOKENS = ("swiftshader", "llvmpipe", "softpipe", "lavapipe")


def _dedupe_ld_library_path(prepend_dir: str, current: str) -> str:
    parts = []
    for raw in [prepend_dir, *(current.split(":") if current else [])]:
        p = raw.strip()
        if p and p not in parts:
            parts.append(p)
    return ":".join(parts)


def _validate_icd_json(icd_path: Path, expected_lib: Path | None = None) -> tuple[bool, str]:
    if not icd_path.is_file():
        return False, f"ICD file missing: {icd_path}"
    try:
        data = json.loads(icd_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, f"Invalid JSON in {icd_path}: {type(exc).__name__}: {exc}"
    if not isinstance(data, dict):
        return False, f"ICD root must be a JSON object: {icd_path}"
    ffv = data.get("file_format_version")
    icd = data.get("ICD")
    if not isinstance(ffv, str) or not ffv.strip():
        return False, f"ICD missing file_format_version string: {icd_path}"
    if not isinstance(icd, dict):
        return False, f"ICD missing ICD object: {icd_path}"
    lib_path = icd.get("library_path")
    if not isinstance(lib_path, str) or not lib_path.strip():
        return False, f"ICD missing library_path string: {icd_path}"
    lp = Path(lib_path)
    if lp.is_absolute():
        if not lp.is_file() or lp.stat().st_size <= 0:
            return False, f"ICD library_path missing or empty: {lp}"
        if expected_lib is not None:
            if str(lp) != str(expected_lib) and lp.resolve() != expected_lib.resolve():
                return False, f"ICD library_path {lp} does not match expected {expected_lib}"
    elif expected_lib is not None:
        return False, f"Expected absolute ICD library_path {expected_lib}, got {lib_path}"
    return True, "ok"


def _find_valid_system_nvidia_icd(search_dirs: list[Path]) -> Path | None:
    for d in search_dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_file() and p.suffix == ".json" and "nvidia" in p.name.lower():
                ok, _ = _validate_icd_json(p)
                if ok:
                    return p
    return None


def _find_nvidia_library(lib_name: str, search_dirs: list[Path]) -> Path | None:
    for d in search_dirs:
        cand = d / lib_name
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
        except OSError:
            continue
    return None


def _prepare_kaggle_nvidia_icd_env(
    runtime_dir: Path,
    mode: str,
    *,
    base_env: dict[str, str] | None = None,
    egl_icd_dirs: list[Path] | None = None,
    vk_icd_dirs: list[Path] | None = None,
    lib_dirs: list[Path] | None = None,
    run_cmd=_run,
    verify_ldd: bool = True,
) -> tuple[dict[str, str], dict, str | None]:
    """Detect real NVIDIA GPU on Kaggle and synthesize EGL/Vulkan ICD JSONs when system dirs omit them.

    Never weakens software-renderer gates: aborts loudly if GPU, libEGL_nvidia.so.0, ldd deps, or ICD JSON are invalid.
    """
    if mode != "kaggle":
        return {}, {"active": False, "reason": f"mode={mode}"}, None

    env_src = dict(os.environ if base_env is None else base_env)
    info: dict = {
        "active": False,
        "mode": mode,
        "gpu": None,
        "source": None,
        "egl_icd_json": None,
        "egl_lib": None,
        "vk_source": None,
        "vk_icd_json": None,
        "glx_lib": None,
        "ld_library_path": None,
        "env_keys": [],
    }

    try:
        smi = run_cmd(
            ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
            check=False,
        )
    except Exception as exc:
        return {}, info, f"Kaggle mode requires real NVIDIA GPU, but nvidia-smi failed ({type(exc).__name__}: {exc})"

    gpu_lines = [ln.strip() for ln in (smi.stdout or "").splitlines() if ln.strip()]
    if smi.returncode != 0 or not gpu_lines:
        detail = (smi.stderr or smi.stdout or "").strip()[:300]
        return {}, info, f"Kaggle mode requires real NVIDIA GPU, but nvidia-smi failed/returned no GPU (rc={smi.returncode}): {detail}"

    gpu_summary = "; ".join(gpu_lines)
    info["gpu"] = gpu_summary
    print(f"[gpu_fallback:kaggle] NVIDIA GPU detected: {gpu_summary}", flush=True)

    cand_dirs: list[Path] = []
    seen_dirs: set[str] = set()
    initial_dirs = list(lib_dirs) if lib_dirs is not None else list(DEFAULT_NVIDIA_LIB_DIRS)
    env_ld_dirs = [Path(p.strip()) for p in env_src.get("LD_LIBRARY_PATH", "").split(":") if p.strip()]
    for d in [*initial_dirs, *env_ld_dirs]:
        key = str(d)
        if key not in seen_dirs:
            seen_dirs.add(key)
            cand_dirs.append(d)

    egl_dirs = list(DEFAULT_EGL_ICD_DIRS) if egl_icd_dirs is None else list(egl_icd_dirs)
    vk_dirs = list(DEFAULT_VK_ICD_DIRS) if vk_icd_dirs is None else list(vk_icd_dirs)
    egl_so = _find_nvidia_library("libEGL_nvidia.so.0", cand_dirs)
    glx_so = _find_nvidia_library("libGLX_nvidia.so.0", cand_dirs)
    info["egl_lib"] = str(egl_so) if egl_so else None
    info["glx_lib"] = str(glx_so) if glx_so else None

    env_overlay: dict[str, str] = {}
    icd_dir = runtime_dir / "nvidia_icd"

    sys_egl = _find_valid_system_nvidia_icd(egl_dirs)
    if sys_egl is not None:
        info["source"] = "system"
        info["egl_icd_json"] = str(sys_egl)
        if egl_so is not None:
            nv_ld = _dedupe_ld_library_path(str(egl_so.parent), env_src.get("LD_LIBRARY_PATH", ""))
            env_overlay["LD_LIBRARY_PATH"] = nv_ld
            info["ld_library_path"] = nv_ld
    else:
        if egl_so is None:
            searched = [str(d) for d in cand_dirs]
            return (
                {},
                info,
                f"Kaggle NVIDIA GPU detected ({gpu_summary}) but libEGL_nvidia.so.0 not found in {searched}; aborting without weakening software-renderer gate",
            )
        nv_ld = _dedupe_ld_library_path(str(egl_so.parent), env_src.get("LD_LIBRARY_PATH", ""))
        info["ld_library_path"] = nv_ld
        if verify_ldd and shutil.which("ldd"):
            try:
                ldd_proc = run_cmd(["ldd", str(egl_so)], env={**env_src, "LD_LIBRARY_PATH": nv_ld}, check=False)
            except Exception as exc:
                return {}, info, f"ldd verification failed for {egl_so} ({type(exc).__name__}: {exc}); aborting"
            ldd_out = (ldd_proc.stdout or "")
            if ldd_proc.returncode != 0 or "not found" in ldd_out.lower():
                missing = [ln.strip() for ln in ldd_out.splitlines() if "not found" in ln.lower()]
                detail = "; ".join(missing) or (ldd_proc.stderr or ldd_out).strip()[:300]
                return {}, info, f"ldd check failed for {egl_so} (rc={ldd_proc.returncode}): {detail}; aborting"

        icd_dir.mkdir(parents=True, exist_ok=True)
        synth_egl = icd_dir / "10_nvidia.json"
        synth_egl.write_text(
            json.dumps(
                {
                    "file_format_version": "1.0.0",
                    "ICD": {"library_path": str(egl_so)},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        ok, reason = _validate_icd_json(synth_egl, expected_lib=egl_so)
        if not ok:
            return {}, info, f"Generated synthetic NVIDIA EGL ICD invalid: {reason}"
        info["source"] = "synthetic"
        info["egl_icd_json"] = str(synth_egl)
        env_overlay["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(synth_egl)
        env_overlay["LD_LIBRARY_PATH"] = nv_ld

    sys_vk = _find_valid_system_nvidia_icd(vk_dirs)
    if sys_vk is not None:
        info["vk_source"] = "system"
        info["vk_icd_json"] = str(sys_vk)
    elif glx_so is not None:
        icd_dir.mkdir(parents=True, exist_ok=True)
        synth_vk = icd_dir / "nvidia_icd.json"
        synth_vk.write_text(
            json.dumps(
                {
                    "file_format_version": "1.0.0",
                    "ICD": {"library_path": str(glx_so), "api_version": "1.3.289"},
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        ok, reason = _validate_icd_json(synth_vk, expected_lib=glx_so)
        if not ok:
            return {}, info, f"Generated synthetic NVIDIA Vulkan ICD invalid: {reason}"
        info["vk_source"] = "synthetic"
        info["vk_icd_json"] = str(synth_vk)
        env_overlay["VK_ICD_FILENAMES"] = str(synth_vk)
        if "LD_LIBRARY_PATH" not in env_overlay:
            nv_ld = _dedupe_ld_library_path(str(glx_so.parent), env_src.get("LD_LIBRARY_PATH", ""))
            env_overlay["LD_LIBRARY_PATH"] = nv_ld
            info["ld_library_path"] = nv_ld

    info["active"] = True
    info["env_keys"] = sorted(env_overlay.keys())
    print(
        f"[gpu_fallback:kaggle] NVIDIA ICD env applied (source={info['source']}, vk_source={info['vk_source']}): "
        f"__EGL_VENDOR_LIBRARY_FILENAMES={env_overlay.get('__EGL_VENDOR_LIBRARY_FILENAMES', info.get('egl_icd_json'))} "
        f"VK_ICD_FILENAMES={env_overlay.get('VK_ICD_FILENAMES', info.get('vk_icd_json'))} "
        f"LD_LIBRARY_PATH={env_overlay.get('LD_LIBRARY_PATH', '')}",
        flush=True,
    )
    return env_overlay, info, None


def _probe_gpu_webgl(runtime_dir: Path, extra_env: dict[str, str] | None = None, mode: str = "lightning") -> tuple[dict, dict, str | None]:
    probe_js = r"""
import { launchHeadlessBrowser } from './core/render/browser.mjs';
const browser = await launchHeadlessBrowser();
try {
  const page = await browser.newPage();
  const info = await page.evaluate(() => {
    const c = document.createElement('canvas');
    const gl = c.getContext('webgl2') || c.getContext('webgl');
    if (!gl) return { renderer: 'NO_WEBGL', vendor: '' };
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    return {
      renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
      vendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    };
  });
  console.log(JSON.stringify(info));
} finally {
  await browser.close();
}
"""
    env = {**os.environ, **(extra_env or {}), "EXPLAINER_GPU": "1"}
    proc = _run(["node", "--input-type=module", "-e", probe_js], cwd=str(runtime_dir), env=env, check=False)
    webgl = {"renderer": "UNKNOWN", "vendor": ""}
    if proc.returncode == 0:
        for line in reversed(proc.stdout.strip().splitlines()):
            if line.strip().startswith("{"):
                try:
                    webgl = json.loads(line.strip())
                    break
                except Exception:
                    pass
    renderer = str(webgl.get("renderer") or "")
    renderer_low = renderer.lower()
    allow_sw = os.environ.get("ALLOW_SWIFTSHADER_FALLBACK", "0") == "1"
    err = None
    is_sw = (
        any(tok in renderer_low for tok in _SOFTWARE_RENDERER_TOKENS)
        or renderer in ("", "UNKNOWN", "NO_WEBGL")
        or (mode == "kaggle" and "mesa" in renderer_low)
    )
    if not allow_sw and is_sw:
        err = f"Non-NVIDIA/software WebGL renderer blocked on fallback GPU: {webgl} (stderr={proc.stderr[-400:]})"
    versions = {
        "node": _run(["node", "-v"], check=False).stdout.strip(),
        "ffmpeg": (_run(["ffmpeg", "-version"], check=False).stdout.splitlines() or [""])[0],
    }
    return webgl, versions, err


SEG_RUNNER_JS = r"""
import { launchHeadlessBrowser } from './core/render/browser.mjs';
import { runReadcheck } from './core/render/readcheck.mjs';
import { renderExplainer } from './core/render/render-video.mjs';

const cfg = JSON.parse(process.argv[1]);
const browser = await launchHeadlessBrowser();
try {
  console.log(`[1/2 READCHECK] ${cfg.id} (${cfg.templateSlug}) -> ${cfg.aspect}`);
  const rc = await runReadcheck({ target: cfg.segHtml, aspects: [cfg.aspect], samples: 7, browserInstance: browser });
  if (!rc.passed) {
    throw new Error(`Readcheck failed on ${cfg.id}: ${JSON.stringify(rc.aspects[cfg.aspect].issues)}`);
  }
  console.log(`[2/2 RENDER] ${cfg.id} (${cfg.duration}s @ ${cfg.fps}fps)`);
  await renderExplainer({
    target: cfg.segHtml,
    aspect: cfg.aspect,
    fps: cfg.fps,
    duration: Number(cfg.duration),
    startTime: Number(cfg.startTime || 0),
    scale: 1,
    outMp4: cfg.outMp4,
    outPoster: cfg.outPoster || null,
    audioPath: null,
    browserInstance: browser,
  });
} finally {
  await browser.close();
}
"""


def run_batch(work_dir: Path, out_dir: Path, runtime_dir: Path, mode: str) -> int:
    t_all = time.monotonic()
    out_dir.mkdir(parents=True, exist_ok=True)
    _ensure_node_and_ffmpeg()
    _ensure_explainer_runtime(runtime_dir, work_dir / "explainer_core", mode)

    icd_env, icd_info, icd_err = _prepare_kaggle_nvidia_icd_env(runtime_dir, mode)
    if icd_err:
        (out_dir / "batch_result.json").write_text(
            json.dumps({"ok": False, "mode": mode, "error": icd_err, "nvidia_icd": icd_info}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(icd_err, file=sys.stderr)
        return 2

    webgl, versions, probe_err = _probe_gpu_webgl(runtime_dir, extra_env=icd_env, mode=mode)
    print(f"[gpu_fallback:{mode}] WebGL probe: {webgl}", flush=True)
    if probe_err:
        (out_dir / "batch_result.json").write_text(
            json.dumps(
                {"ok": False, "mode": mode, "error": probe_err, "webgl": webgl, "versions": versions, "nvidia_icd": icd_info},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(probe_err, file=sys.stderr)
        return 2

    manifest = json.loads((work_dir / "job_manifest.json").read_text(encoding="utf-8"))
    project_root = work_dir / "project"
    env = {**os.environ, **icd_env, "EXPLAINER_GPU": "1", "PYTHON_BIN": os.environ.get("PYTHON_BIN") or sys.executable}
    results = []
    any_err = False

    for seg in manifest["segments"]:
        t0 = time.monotonic()
        idx = int(seg["seg_index"])
        seg_id = seg["seg_id"]
        out_mp4 = out_dir / f"seg_{idx:02d}.mp4"
        out_poster = (out_dir / f"poster_{idx:02d}.webp") if seg.get("capture_poster") else None
        cfg = {
            "id": seg_id,
            "templateSlug": seg.get("templateSlug", ""),
            "segHtml": str((project_root / seg["html"]).resolve()),
            "aspect": seg["aspect"],
            "fps": int(seg["fps"]),
            "duration": float(seg["duration"]),
            "startTime": float(seg.get("startTime", 0.0)),
            "outMp4": str(out_mp4),
            "outPoster": str(out_poster) if out_poster else None,
        }
        proc = _run(["node", "--input-type=module", "-e", SEG_RUNNER_JS, json.dumps(cfg)], cwd=str(runtime_dir), env=env, check=False)
        elapsed = round(time.monotonic() - t0, 3)
        if proc.returncode != 0 or not out_mp4.is_file():
            any_err = True
            results.append({
                "seg_index": idx,
                "seg_id": seg_id,
                "error": f"Segment {seg_id} failed ({proc.returncode}):\\nSTDOUT:\\n{proc.stdout[-1500:]}\\nSTDERR:\\n{proc.stderr[-1500:]}",
                "nvidia_icd": icd_info,
                "elapsed": elapsed,
            })
        else:
            mp4_sha = hashlib.sha256(out_mp4.read_bytes()).hexdigest()
            poster_name = out_poster.name if (out_poster and out_poster.is_file()) else None
            poster_sha = hashlib.sha256(out_poster.read_bytes()).hexdigest() if poster_name else None
            results.append({
                "seg_index": idx,
                "seg_id": seg_id,
                "mp4_file": out_mp4.name,
                "mp4_sha256": mp4_sha,
                "poster_file": poster_name,
                "poster_sha256": poster_sha,
                "renderer": webgl.get("renderer"),
                "webgl": webgl,
                "versions": versions,
                "nvidia_icd": icd_info,
                "log": proc.stdout[-2000:],
                "elapsed": elapsed,
            })

    summary = {
        "ok": not any_err,
        "mode": mode,
        "elapsed": round(time.monotonic() - t_all, 3),
        "webgl": webgl,
        "versions": versions,
        "nvidia_icd": icd_info,
        "segments": results,
    }
    (out_dir / "batch_result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if not any_err else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="lightning", choices=["lightning", "kaggle"])
    ap.add_argument("--work-dir", type=Path, default=Path("."))
    ap.add_argument("--out-dir", type=Path, default=Path("./out"))
    ap.add_argument("--runtime-dir", type=Path, default=Path.home() / "explainer-runtime")
    ap.add_argument("--dry-run-icd", action="store_true", help="Only detect GPU and synthesize/validate NVIDIA ICD env")
    args = ap.parse_args()
    if args.dry_run_icd:
        env_overlay, icd_info, icd_err = _prepare_kaggle_nvidia_icd_env(args.runtime_dir.resolve(), args.mode)
        print(json.dumps({"ok": icd_err is None, "error": icd_err, "env": env_overlay, "nvidia_icd": icd_info}, ensure_ascii=False, indent=2))
        return 0 if icd_err is None else 2
    return run_batch(args.work_dir.resolve(), args.out_dir.resolve(), args.runtime_dir.resolve(), args.mode)


if __name__ == "__main__":
    sys.exit(main())
'''
    ).lstrip()


def _stage_batch_dir(
    stage_dir: Path,
    to_launch: list[dict],
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
    prepare_render_core_fn: Callable[[Path, Path], Path],
) -> None:
    """Populate staging tree with job_manifest.json, project/, explainer_core/, and run_batch_segments.py."""
    proj_dir = stage_dir / "project"
    proj_dir.mkdir(parents=True, exist_ok=True)
    for rel, data in project_files.items():
        dst = proj_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)

    core_dir = stage_dir / "explainer_core"
    prepare_render_core_fn(EXPLAINER_DIR / "core", core_dir / "core")
    for rel, data in explainer_extra_files.items():
        dst = core_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)

    manifest_segs = []
    for item in to_launch:
        idx, seg, aspect, fps, capture_poster, _pf, _se = item["call_args"]
        manifest_segs.append({
            "seg_index": idx,
            "seg_id": item["seg_id"],
            "templateSlug": seg.get("templateSlug", ""),
            "html": seg["html"],
            "aspect": aspect,
            "fps": int(fps),
            "duration": float(seg["duration"]),
            "startTime": float(seg.get("startTime", 0.0)),
            "capture_poster": bool(capture_poster),
        })
    (stage_dir / "job_manifest.json").write_text(
        json.dumps({"segments": manifest_segs}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    worker_py = stage_dir / "run_batch_segments.py"
    worker_py.write_text(_build_remote_worker_source(), encoding="utf-8")
    os.chmod(worker_py, 0o755)


def _parse_batch_outputs(out_dir: Path, to_launch: list[dict], provider: str) -> list[dict]:
    res_json = out_dir / "batch_result.json"
    if not res_json.is_file():
        raise RuntimeError(f"[{provider}] Missing batch_result.json in {out_dir}")
    data = json.loads(res_json.read_text(encoding="utf-8"))
    if data.get("error"):
        raise RuntimeError(f"[{provider}] Remote GPU error: {data['error']}")
    by_idx = {int(s["seg_index"]): s for s in data.get("segments", [])}
    outcomes: list[dict] = []
    for item in to_launch:
        idx = item["idx"]
        row = by_idx.get(idx)
        if not row:
            outcomes.append({"item": item, "sr": None, "error": f"[{provider}] Missing result for {item['seg_id']}"})
            continue
        if row.get("error"):
            outcomes.append({"item": item, "sr": row, "error": row["error"]})
            continue
        mp4_p = out_dir / row["mp4_file"]
        if not mp4_p.is_file():
            outcomes.append({"item": item, "sr": row, "error": f"[{provider}] Missing output MP4 {mp4_p}"})
            continue
        mp4_bytes = mp4_p.read_bytes()
        if hashlib.sha256(mp4_bytes).hexdigest() != row["mp4_sha256"]:
            outcomes.append({"item": item, "sr": row, "error": f"[{provider}] SHA-256 mismatch on {mp4_p.name}"})
            continue
        poster_bytes = None
        if row.get("poster_file"):
            pp = out_dir / row["poster_file"]
            if pp.is_file():
                poster_bytes = pp.read_bytes()
        sr = {
            "seg_index": idx,
            "seg_id": item["seg_id"],
            "mp4_bytes": mp4_bytes,
            "mp4_sha256": row["mp4_sha256"],
            "poster_bytes": poster_bytes,
            "poster_sha256": row.get("poster_sha256"),
            "renderer": row.get("renderer") or f"{provider}-gpu",
            "webgl": row.get("webgl") or data.get("webgl") or {},
            "versions": row.get("versions") or data.get("versions") or {},
            "nvidia_icd": row.get("nvidia_icd") or data.get("nvidia_icd") or {},
            "log": row.get("log", ""),
            "elapsed": float(row.get("elapsed") or 0.0),
        }
        outcomes.append({"item": item, "sr": sr, "error": None})
    return outcomes


def render_segments_on_lightning(
    ep_id: str,
    to_launch: list[dict],
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
    prepare_render_core_fn: Callable[[Path, Path], Path],
) -> list[dict]:
    """Tier 2 GPU fallback: render segments on Lightning AI Studio (auto start/stop T4)."""
    if not LIGHTNING_SCRIPT.is_file():
        raise RuntimeError(f"Lightning runner missing: {LIGHTNING_SCRIPT}")
    login_json = Path(os.environ.get("LIGHTNING_LOGIN_PATH", "/opt/data/.lightning/login.json"))
    if not login_json.is_file() and not os.environ.get("LIGHTNING_API_KEY"):
        raise RuntimeError(f"Lightning credentials missing ({login_json})")

    with tempfile.TemporaryDirectory(prefix=f"m20_lightning_{ep_id[:20]}_") as td:
        stage_dir = Path(td) / "stage"
        out_dir = Path(td) / "out"
        stage_dir.mkdir(parents=True, exist_ok=True)
        _stage_batch_dir(stage_dir, to_launch, project_files, explainer_extra_files, prepare_render_core_fn)

        env = {
            **os.environ,
            "LIGHTNING_MACHINE": os.environ.get("LIGHTNING_GPU_MACHINE", os.environ.get("LIGHTNING_MACHINE", "T4")),
            "LIGHTNING_KEEP_RUNNING": os.environ.get("LIGHTNING_KEEP_RUNNING", "0"),
        }
        cmd = [
            "bash",
            str(LIGHTNING_SCRIPT),
            str(stage_dir),
            "python3 run_batch_segments.py --mode lightning --work-dir . --out-dir ./out --runtime-dir $HOME/explainer-runtime",
            str(out_dir),
        ]
        print(f"[M-18 FALLBACK -> LIGHTNING AI] Launching {len(to_launch)} segment(s) for {ep_id} (machine={env['LIGHTNING_MACHINE']})...", flush=True)
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)
        if proc.stdout.strip():
            print(proc.stdout[-2000:], flush=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Lightning AI render failed (rc={proc.returncode}): {proc.stderr[-1500:] or proc.stdout[-1000:]}")
        return _parse_batch_outputs(out_dir, to_launch, "lightning")


def _pack_stage_tar_gz(stage_dir: Path) -> bytes:
    """Compress staged project + core + worker into a tar.gz payload and enforce safety cap."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for p in sorted(stage_dir.rglob("*")):
            if p.is_file():
                tf.add(p, arcname=str(p.relative_to(stage_dir)))
    raw_tar = buf.getvalue()
    if len(raw_tar) > MAX_KAGGLE_PAYLOAD_BYTES:
        raise RuntimeError(
            f"Kaggle bundle payload {len(raw_tar) / (1024 * 1024):.1f} MB exceeds {MAX_KAGGLE_PAYLOAD_BYTES // (1024 * 1024)} MB limit"
        )
    return raw_tar


def _publish_kaggle_bundle(raw_tar: bytes, td: Path, *, ttl_hours: int = 6) -> tuple[str, str, str]:
    """Host tar.gz via publish-preview and verify HTTP 200 reachability before pushing to Kaggle."""
    if not PUBLISH_PREVIEW_BIN.is_file():
        raise RuntimeError(f"publish-preview binary missing: {PUBLISH_PREVIEW_BIN}")
    bundle_path = td / "m20_bundle.tar.gz"
    bundle_path.write_bytes(raw_tar)
    expected_sha = hashlib.sha256(raw_tar).hexdigest()

    proc = subprocess.run(
        [str(PUBLISH_PREVIEW_BIN), "--json", "--ttl-hours", str(ttl_hours), str(bundle_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"publish-preview failed (rc={proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    payload = json.loads(proc.stdout)
    files = payload.get("files") or []
    if not files or files[0].get("sha256") != expected_sha:
        raise RuntimeError(f"publish-preview SHA mismatch: {files[:1]} vs {expected_sha}")
    url = str(files[0]["url"])
    token = str(payload.get("token") or "")

    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": KAGGLE_FETCH_USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = getattr(resp, "status", resp.getcode())
            if status != 200:
                raise RuntimeError(f"Pre-flight HEAD returned HTTP {status} for {url}")
    except Exception as exc:
        _cleanup_published_bundle(token)
        raise RuntimeError(f"Pre-flight HEAD failed for Kaggle bundle {url}: {type(exc).__name__}: {exc}") from exc

    return url, expected_sha, token


def _cleanup_published_bundle(token: str | None) -> None:
    """Remove temporary preview directory after Kaggle finishes (guarded by strict hex token check)."""
    if not token or not re.fullmatch(r"[0-9a-f]{16,64}", token):
        return
    target = PREVIEWS_ROOT / token
    if target.is_dir():
        shutil.rmtree(target, ignore_errors=True)


def build_kaggle_url_bootstrap_script(bundle_url: str, bundle_sha256: str, bundle_size: int) -> str:
    """Emit a tiny (~2.5 KB) Kaggle script that fetches, verifies SHA-256 fail-closed, and runs the bundle."""
    return textwrap.dedent(
        f"""#!/usr/bin/env python3
# Auto-generated M-20 Kaggle T4 GPU bootstrap renderer (external bundle, SHA-256 fail-closed).
import hashlib, json, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path, PurePosixPath

BUNDLE_URL = {bundle_url!r}
EXPECTED_SHA256 = {bundle_sha256!r}
EXPECTED_SIZE = {int(bundle_size)!r}
USER_AGENT = {KAGGLE_FETCH_USER_AGENT!r}

WORK = Path("/tmp/m20_kaggle_work")
WORK.mkdir(parents=True, exist_ok=True)
OUT = Path("/kaggle/working")
OUT.mkdir(parents=True, exist_ok=True)
BUNDLE_FILE = Path("/tmp/m20_bundle.tar.gz")


def _fail(msg: str, rc: int = 3) -> None:
    (OUT / "batch_result.json").write_text(
        json.dumps({{"ok": False, "mode": "kaggle", "error": msg}}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(msg, file=sys.stderr, flush=True)
    sys.exit(rc)


def _download_bundle() -> bytes:
    last_err = ""
    backoffs = (0, 3, 6, 12)
    for attempt, delay in enumerate(backoffs, start=1):
        if delay:
            time.sleep(delay)
        try:
            req = urllib.request.Request(
                BUNDLE_URL,
                headers={{"User-Agent": USER_AGENT, "Accept": "*/*"}},
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.read()
        except Exception as exc:
            last_err = f"urllib attempt {{attempt}}/{{len(backoffs)}}: {{type(exc).__name__}}: {{exc}}"
        if shutil.which("curl"):
            proc = subprocess.run(
                ["curl", "-fsSL", "--retry", "2", "--max-time", "60", "-A", USER_AGENT, "-o", str(BUNDLE_FILE), BUNDLE_URL],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0 and BUNDLE_FILE.is_file():
                return BUNDLE_FILE.read_bytes()
            last_err += f" | curl rc={{proc.returncode}}: {{proc.stderr.strip()[:200]}}"
    _fail(f"Failed to download Kaggle bundle from {{BUNDLE_URL}}: {{last_err}}")


raw = _download_bundle()
actual_size = len(raw)
actual_sha = hashlib.sha256(raw).hexdigest()
if actual_size != EXPECTED_SIZE:
    _fail(f"Bundle size mismatch (fail-closed): actual={{actual_size}} expected={{EXPECTED_SIZE}}")
if actual_sha != EXPECTED_SHA256:
    _fail(f"Bundle SHA-256 mismatch (fail-closed): actual={{actual_sha}} expected={{EXPECTED_SHA256}}")

BUNDLE_FILE.write_bytes(raw)
with tarfile.open(BUNDLE_FILE, mode="r:gz") as tf:
    members = tf.getmembers()
    for m in members:
        p = PurePosixPath(m.name)
        if p.is_absolute() or ".." in p.parts or m.issym() or m.islnk():
            _fail(f"Unsafe tar entry rejected (fail-closed): {{m.name!r}}")
    tf.extractall(WORK, members=members)

rc = subprocess.call([
    sys.executable, str(WORK / "run_batch_segments.py"),
    "--mode", "kaggle",
    "--work-dir", str(WORK),
    "--out-dir", str(OUT),
    "--runtime-dir", "/tmp/explainer-runtime",
])
sys.exit(rc)
"""
    )


def build_kaggle_bundle_script(
    stage_dir: Path,
    *,
    external_bundle: tuple[str, str, int] | None = None,
) -> str:
    """Pack staged project + core + worker into a Kaggle GPU script (inline if <=512KB, else URL bootstrap)."""
    if external_bundle is not None:
        return build_kaggle_url_bootstrap_script(*external_bundle)
    raw_tar = _pack_stage_tar_gz(stage_dir)
    if len(raw_tar) > INLINE_KAGGLE_PAYLOAD_BYTES:
        raise RuntimeError(
            f"Kaggle bundle payload {len(raw_tar)} bytes exceeds {INLINE_KAGGLE_PAYLOAD_BYTES} bytes inline "
            f"SaveKernel script limit; use external_bundle transport (publish-preview URL + SHA-256)."
        )
    b64 = base64.b64encode(raw_tar).decode("ascii")
    return textwrap.dedent(
        f"""#!/usr/bin/env python3
# Auto-generated self-contained M-20 Kaggle T4 GPU renderer.
import base64, io, subprocess, sys, tarfile
from pathlib import Path

WORK = Path("/tmp/m20_kaggle_work")
WORK.mkdir(parents=True, exist_ok=True)
OUT = Path("/kaggle/working")
OUT.mkdir(parents=True, exist_ok=True)

PAYLOAD_B64 = {b64!r}
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(PAYLOAD_B64)), mode="r:gz") as tf:
    tf.extractall(WORK)

rc = subprocess.call([
    sys.executable, str(WORK / "run_batch_segments.py"),
    "--mode", "kaggle",
    "--work-dir", str(WORK),
    "--out-dir", str(OUT),
    "--runtime-dir", "/tmp/explainer-runtime",
])
sys.exit(rc)
"""
    )


def _copy_kaggle_artifacts(out_dir: Path, slug: str) -> None:
    art_raw = os.environ.get("M20_KAGGLE_ARTIFACT_DIR", "").strip()
    if not art_raw:
        return
    art_dir = Path(art_raw)
    art_dir.mkdir(parents=True, exist_ok=True)
    for p in sorted(out_dir.iterdir()) if out_dir.is_dir() else []:
        if p.is_file() and (p.name == "batch_result.json" or p.suffix in (".log", ".mp4")):
            shutil.copy2(p, art_dir / p.name)
    (art_dir / "kaggle_slug.txt").write_text(f"{slug}\n", encoding="utf-8")


def render_segments_on_kaggle(
    ep_id: str,
    to_launch: list[dict],
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
    prepare_render_core_fn: Callable[[Path, Path], Path],
) -> list[dict]:
    """Tier 3 GPU fallback: render segments on Google/Kaggle T4 GPU (30h/week free)."""
    if not KAGGLE_SCRIPT.is_file():
        raise RuntimeError(f"Kaggle runner missing: {KAGGLE_SCRIPT}")
    token_file = Path("/opt/data/.kaggle/access_token")
    if not token_file.is_file() and not os.environ.get("KAGGLE_API_TOKEN"):
        raise RuntimeError(f"Kaggle credentials missing ({token_file})")

    slug_base = re.sub(r"[^a-z0-9]+", "-", ep_id.lower()).strip("-")[:32] or "ep"
    slug = f"m20-{slug_base}-{int(time.time()) % 10000}"

    with tempfile.TemporaryDirectory(prefix=f"m20_kaggle_{slug_base}_") as td:
        stage_dir = Path(td) / "stage"
        out_dir = Path(td) / "out"
        stage_dir.mkdir(parents=True, exist_ok=True)
        _stage_batch_dir(stage_dir, to_launch, project_files, explainer_extra_files, prepare_render_core_fn)

        raw_tar = _pack_stage_tar_gz(stage_dir)
        kaggle_main = Path(td) / "kaggle_m20_main.py"
        preview_token: str | None = None
        if len(raw_tar) > INLINE_KAGGLE_PAYLOAD_BYTES:
            bundle_url, bundle_sha, preview_token = _publish_kaggle_bundle(raw_tar, Path(td))
            script_src = build_kaggle_url_bootstrap_script(bundle_url, bundle_sha, len(raw_tar))
            print(
                f"[M-18 FALLBACK -> KAGGLE T4] Offloaded bundle tar.gz ({len(raw_tar)}B, sha256={bundle_sha[:12]}...) "
                f"via publish-preview; bootstrap script={len(script_src)}B",
                flush=True,
            )
        else:
            script_src = build_kaggle_bundle_script(stage_dir)
        kaggle_main.write_text(script_src, encoding="utf-8")

        cmd = [
            sys.executable,
            str(KAGGLE_SCRIPT),
            "--slug", slug,
            "--script", str(kaggle_main),
            "--gpu",
            "--internet",
            "--wait",
            "--out-dir", str(out_dir),
        ]
        print(f"[M-18 FALLBACK -> KAGGLE T4 (GOOGLE)] Pushing kernel {slug} ({len(to_launch)} segment(s))...", flush=True)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.stdout.strip():
                print(proc.stdout[-2000:], flush=True)
            _copy_kaggle_artifacts(out_dir, slug)
        finally:
            _cleanup_published_bundle(preview_token)
        if proc.returncode != 0:
            raise RuntimeError(f"Kaggle T4 render failed (rc={proc.returncode}, slug={slug}): {proc.stderr[-1500:] or proc.stdout[-1000:]}")
        outcomes = _parse_batch_outputs(out_dir, to_launch, "kaggle")
        if outcomes and outcomes[0].get("sr"):
            sr0 = outcomes[0]["sr"]
            print(
                f"[M-18 KAGGLE T4] slug={slug} webgl={sr0.get('webgl')} nvidia_icd={sr0.get('nvidia_icd')}",
                flush=True,
            )
        return outcomes


def render_segments_with_fallback(
    ep_id: str,
    to_launch: list[dict],
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
    prepare_render_core_fn: Callable[[Path, Path], Path],
    chain: list[str] | None = None,
    trigger_reason: str = "",
    runners: dict[str, Callable] | None = None,
) -> tuple[str, list[dict], list[dict]]:
    """Try fallback GPU tiers in order (default: lightning -> kaggle). Returns (provider, outcomes, events)."""
    order = chain if chain is not None else parse_fallback_order()
    dispatch = runners or {
        "lightning": render_segments_on_lightning,
        "kaggle": render_segments_on_kaggle,
    }
    events: list[dict] = []
    if trigger_reason:
        events.append({"tier": "modal", "status": "fallback_triggered", "reason": trigger_reason[:400]})

    tier_errors: list[str] = []
    for tier in order:
        fn = dispatch.get(tier)
        if fn is None:
            continue
        t0 = time.monotonic()
        try:
            outcomes = fn(ep_id, to_launch, project_files, explainer_extra_files, prepare_render_core_fn)
            events.append({"tier": tier, "status": "ok", "elapsed_sec": round(time.monotonic() - t0, 2)})
            return tier, outcomes, events
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            events.append({"tier": tier, "status": "failed", "elapsed_sec": round(time.monotonic() - t0, 2), "error": err_msg[:400]})
            tier_errors.append(f"{tier}: {err_msg}")
            print(f"[M-18 GPU FALLBACK] Tier '{tier}' failed ({err_msg[:220]}); trying next tier...", flush=True)

    raise RuntimeError(
        "All GPU fallback tiers exhausted"
        + (f" (trigger={trigger_reason})" if trigger_reason else "")
        + ":\n"
        + "\n".join(tier_errors)
    )
