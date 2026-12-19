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
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
from typing import Callable

MOVIE_LIFE_ROOT = Path("/opt/data/workspace/movie_life")
EXPLAINER_DIR = Path("/opt/data/workspace/explainer-video")
LIGHTNING_SCRIPT = MOVIE_LIFE_ROOT / "infra/lightning/run_lightning_render.sh"
KAGGLE_SCRIPT = MOVIE_LIFE_ROOT / "infra/kaggle/run_kaggle_job.py"
MAX_KAGGLE_PAYLOAD_BYTES = 25 * 1024 * 1024  # 25 MB safety limit for inline tar.gz in script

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


def _probe_gpu_webgl(runtime_dir: Path) -> tuple[dict, dict, str | None]:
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
    env = {**os.environ, "EXPLAINER_GPU": "1"}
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
    allow_sw = os.environ.get("ALLOW_SWIFTSHADER_FALLBACK", "0") == "1"
    err = None
    if not allow_sw and ("swiftshader" in renderer.lower() or "llvmpipe" in renderer.lower() or renderer in ("", "UNKNOWN", "NO_WEBGL")):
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

    webgl, versions, probe_err = _probe_gpu_webgl(runtime_dir)
    print(f"[gpu_fallback:{mode}] WebGL probe: {webgl}", flush=True)
    if probe_err:
        (out_dir / "batch_result.json").write_text(
            json.dumps({"ok": False, "mode": mode, "error": probe_err, "webgl": webgl, "versions": versions}, indent=2),
            encoding="utf-8",
        )
        print(probe_err, file=sys.stderr)
        return 2

    manifest = json.loads((work_dir / "job_manifest.json").read_text(encoding="utf-8"))
    project_root = work_dir / "project"
    env = {**os.environ, "EXPLAINER_GPU": "1"}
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
                "log": proc.stdout[-2000:],
                "elapsed": elapsed,
            })

    summary = {
        "ok": not any_err,
        "mode": mode,
        "elapsed": round(time.monotonic() - t_all, 3),
        "webgl": webgl,
        "versions": versions,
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
    args = ap.parse_args()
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


def build_kaggle_bundle_script(stage_dir: Path) -> str:
    """Pack staged project + core + worker into a single self-contained Kaggle GPU script."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", compresslevel=6) as tf:
        for p in sorted(stage_dir.rglob("*")):
            if p.is_file():
                tf.add(p, arcname=str(p.relative_to(stage_dir)))
    raw_tar = buf.getvalue()
    if len(raw_tar) > MAX_KAGGLE_PAYLOAD_BYTES:
        raise RuntimeError(
            f"Kaggle bundle payload {len(raw_tar) / (1024 * 1024):.1f} MB exceeds {MAX_KAGGLE_PAYLOAD_BYTES // (1024 * 1024)} MB inline limit"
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

        kaggle_main = Path(td) / "kaggle_m20_main.py"
        kaggle_main.write_text(build_kaggle_bundle_script(stage_dir), encoding="utf-8")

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
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.stdout.strip():
            print(proc.stdout[-2000:], flush=True)
        if proc.returncode != 0:
            raise RuntimeError(f"Kaggle T4 render failed (rc={proc.returncode}): {proc.stderr[-1500:] or proc.stdout[-1000:]}")
        return _parse_batch_outputs(out_dir, to_launch, "kaggle")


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
