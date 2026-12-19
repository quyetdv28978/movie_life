#!/opt/agy-runtime/.local/share/uv/tools/modal/bin/python
"""
run_modal_mix.py — GPU-First M-18 Modal T4 Renderer for M-20 Multi-Template explainer-video

Usage:
    /opt/agy-runtime/.local/share/uv/tools/modal/bin/python \
        /opt/data/workspace/explainer-video/run_modal_mix.py <path/to/template_plan.json>

    /opt/agy-runtime/.local/share/uv/tools/modal/bin/python \
        /opt/data/workspace/explainer-video/run_modal_mix.py --probe-only [--out-json <probe.json>]

Offloads `mix_segments.mjs` (readcheck QA + 1080p30 Three.js 3D segment renders
+ seamless FFmpeg stitch + -14 LUFS master audio mux) onto a Modal NVIDIA T4 GPU container
under the shared fail-closed $25/month `ModalBudget` ledger (`infra/modal/modal_budget.py`).

Guarantees (#9875/#9876/#9878/#9881):
- Pins `playwright@1.65.2` + Chrome for Testing `159.0.8154.6` matching `playwright-core@1.65.2`.
- Top-level `@app.function` (`serialized=False`) so local Python 3.14 and remote Python 3.11
  interoperate without `cloudpickle` Python minor-version mismatch.
- Zero silent SwiftShader/llvmpipe fallback: fails loud before rendering if WebGL `UNMASKED_RENDERER_WEBGL`
  does not report hardware `NVIDIA`.
- Writes `renderer` + `versions` + `webgl` into `render_report.json` for every episode.
"""
from __future__ import annotations

import argparse
import concurrent.futures
from contextlib import contextmanager
import datetime as dt
from decimal import ROUND_CEILING, Decimal
import fcntl
import hashlib
import json
import math
import os
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from pathlib import Path

# Auto-resolve shared AGY Modal config on VPS when invoked by worker roles with different HOME
if (
    not os.environ.get("MODAL_TOKEN_ID")
    and not os.environ.get("MODAL_CONFIG_PATH")
    and not (Path.home() / ".modal.toml").is_file()
    and Path("/opt/agy-runtime/.modal.toml").is_file()
):
    os.environ["MODAL_CONFIG_PATH"] = "/opt/agy-runtime/.modal.toml"

import modal  # noqa: E402

EXPLAINER_ROOT = Path("/opt/data/workspace/explainer-video")
MOVIE_LIFE_ROOT = Path("/opt/data/workspace/movie_life")
CPP3D_RENDER_HOOK = Path("/opt/data/workspace/cpp-3d-styles/render_hook.py")
PINNED_PLAYWRIGHT_CLI = "1.65.2"
REMOTE_TIMEOUT_SEC = 1800
SEGMENT_TIMEOUT_SEC = 600
SEGMENT_RESERVE_MULT = 4.5
SEGMENT_RESERVE_BASE_SEC = 90.0
PARALLEL_SEGMENT_THRESHOLD_SEC = 60.0
PHYSICAL_WORLD_MODULE = "runtime/physical-world.js"


def prepare_render_core(source: Path, destination: Path) -> Path:
    """Adapt the upstream physical-world runtime without mutating the shared checkout."""
    shutil.copytree(source, destination)
    module = destination / PHYSICAL_WORLD_MODULE
    text = module.read_text(encoding="utf-8")
    for legacy, stage_dimension in (
        ("st.w || st.width || 1920", "st.w || st.width || st.W || 1920"),
        ("st.h || st.height || 1080", "st.h || st.height || st.H || 1080"),
    ):
        text = text.replace(legacy, stage_dimension)
    module.write_text(text, encoding="utf-8")
    return destination

BASE_IMAGE = (
    modal.Image.from_registry("nvidia/opengl:1.2-glvnd-runtime-ubuntu22.04", add_python="3.11")
    .apt_install(
        "curl", "ca-certificates", "gnupg", "ffmpeg",
        "fonts-dejavu", "fonts-dejavu-core", "fonts-dejavu-extra",
        "fonts-noto-core", "fonts-liberation",
        "libnss3", "libnspr4", "libatk1.0-0", "libatk-bridge2.0-0",
        "libcups2", "libdrm2", "libxkbcommon0", "libxcomposite1",
        "libxdamage1", "libxfixes3", "libxrandr2", "libgbm1",
        "libpango-1.0-0", "libcairo2", "libasound2", "libegl1", "libgl1", "libgles2",
    )
    .run_commands(
        "curl -fsSL https://deb.nodesource.com/setup_20.x | bash -",
        "apt-get install -y nodejs",
        "pip install --no-cache-dir numpy pillow scipy",
        f"npx --yes playwright@{PINNED_PLAYWRIGHT_CLI} install chromium",
    )
    .env({
        "PLAYWRIGHT_BROWSERS_PATH": "/root/.cache/ms-playwright",
        "PYTHON_BIN": "python3",
        "NVIDIA_DRIVER_CAPABILITIES": "compute,utility,graphics,video",
    })
)

RENDER_CORE = EXPLAINER_ROOT / "core"

if modal.is_local():
    _render_core_temp = tempfile.TemporaryDirectory(prefix="movie-life-render-core-")
    RENDER_CORE = prepare_render_core(EXPLAINER_ROOT / "core", Path(_render_core_temp.name) / "core")
    BASE_IMAGE = (
        BASE_IMAGE
        .add_local_file(EXPLAINER_ROOT / "package.json", "/explainer/package.json")
        .add_local_file(EXPLAINER_ROOT / "mix_segments.mjs", "/explainer/mix_segments.mjs")
        .add_local_dir(RENDER_CORE, "/explainer/core")
        .add_local_dir(EXPLAINER_ROOT / "node_modules", "/explainer/node_modules")
    )

app = modal.App("movie-life-m20-mix")


def sha256_file(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def utc_now() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _probe_nvidia_webgl_in_container() -> tuple[dict, dict, str | None]:
    """Probe headless Chromium WebGL + GPU/runtime versions; return (webgl_info, versions, error_or_none)."""
    probe_js = """
import fs from 'node:fs';
import { findChromeExecutable, launchHeadlessBrowser } from './core/render/browser.mjs';
const pwPkg = JSON.parse(fs.readFileSync('./node_modules/playwright-core/package.json', 'utf-8'));
const executable = findChromeExecutable();
const b = await launchHeadlessBrowser();
const chromiumVersion = b.version();
const p = await b.newPage();
const glInfo = await p.evaluate(() => {
  const c = document.createElement('canvas');
  const gl = c.getContext('webgl2') || c.getContext('webgl');
  if (!gl) return { ok: false, renderer: 'none', vendor: 'none', gl_version: 'none' };
  const ext = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    ok: true,
    renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
    vendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
    gl_version: gl.getParameter(gl.VERSION),
    shading_language_version: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
  };
});
await b.close();
console.log(JSON.stringify({
  ...glInfo,
  chromium: chromiumVersion,
  executable,
  playwright_core: pwPkg.version,
  node: process.version,
}));
"""
    env = {**os.environ, "EXPLAINER_GPU": "1"}
    probe = subprocess.run(
        ["node", "--input-type=module", "-e", probe_js],
        cwd="/explainer",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    smi = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"],
        capture_output=True,
        text=True,
        check=False,
    )
    gpu_name, driver_ver = None, None
    if smi.returncode == 0 and smi.stdout.strip():
        parts = [x.strip() for x in smi.stdout.strip().splitlines()[0].split(",", 1)]
        gpu_name = parts[0] if parts else None
        driver_ver = parts[1] if len(parts) > 1 else None

    webgl_info: dict = {"ok": False, "renderer": "probe_failed"}
    if probe.returncode == 0 and probe.stdout.strip():
        try:
            webgl_info = json.loads(probe.stdout.strip().splitlines()[-1])
        except Exception:
            webgl_info = {"ok": False, "renderer": f"json_parse_error:{probe.stdout[-300:]}"}

    versions = {
        "playwright_core": webgl_info.get("playwright_core"),
        "playwright_cli_pinned": PINNED_PLAYWRIGHT_CLI,
        "chromium": webgl_info.get("chromium"),
        "chromium_executable": webgl_info.get("executable"),
        "node": webgl_info.get("node"),
        "remote_python": platform.python_version(),
        "gpu_name": gpu_name,
        "nvidia_driver": driver_ver,
    }

    renderer_str = str(webgl_info.get("renderer", ""))
    renderer_low = renderer_str.lower()
    if (
        probe.returncode != 0
        or not webgl_info.get("ok")
        or "nvidia" not in renderer_low
        or "swiftshader" in renderer_low
        or "llvmpipe" in renderer_low
    ):
        diag = subprocess.run(
            [
                "bash",
                "-lc",
                "nvidia-smi -L || true; ls -1 /usr/share/glvnd/egl_vendor.d/ 2>&1 || true; "
                "ldconfig -p | grep -E 'nvidia|EGL' || true; ls -1 /root/.cache/ms-playwright/ 2>&1 || true",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        err = (
            f"FAIL-LOUD M-18/M-20 GPU GATE: WebGL renderer does NOT report hardware NVIDIA "
            f"(SwiftShader/software fallback is forbidden). "
            f"probe_rc={probe.returncode}, webgl={webgl_info}, versions={versions}\n"
            f"PROBE_STDERR:\n{probe.stderr[-2500:]}\nDIAG:\n{diag.stdout}\n{diag.stderr}"
        )
        return webgl_info, versions, err

    return webgl_info, versions, None


@app.function(
    image=BASE_IMAGE,
    gpu="T4",
    cpu=2.0,
    memory=4096,
    timeout=180,
    max_containers=1,
)
def remote_probe() -> dict:
    t0 = time.monotonic()
    try:
        webgl_info, versions, err = _probe_nvidia_webgl_in_container()
        elapsed = time.monotonic() - t0
        if err:
            return {"error": err, "webgl": webgl_info, "versions": versions, "elapsed": elapsed}
        return {
            "ok": True,
            "renderer": webgl_info["renderer"],
            "webgl": webgl_info,
            "versions": versions,
            "elapsed": elapsed,
        }
    except Exception:
        return {"error": traceback.format_exc(), "elapsed": time.monotonic() - t0}


@app.function(
    image=BASE_IMAGE,
    gpu="T4",
    cpu=4.0,
    memory=8192,
    timeout=REMOTE_TIMEOUT_SEC,
    max_containers=1,
)
def remote_render(
    rel_plan_name: str,
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
) -> dict:
    t0 = time.monotonic()
    try:
        # 1. Fail-loud hardware NVIDIA T4 WebGL gate (zero silent SwiftShader fallback)
        webgl_info, versions, err = _probe_nvidia_webgl_in_container()
        print(f"[M-18 GPU PROBE] webgl={webgl_info} versions={versions}", flush=True)
        if err:
            return {"error": err, "webgl": webgl_info, "versions": versions, "elapsed": time.monotonic() - t0}

        # 2. Materialize referenced styles & clean /project workspace
        project_root = Path("/project")
        if project_root.exists():
            shutil.rmtree(project_root)
        project_root.mkdir(parents=True, exist_ok=True)

        explainer_dir = Path("/explainer")
        for rel, data in explainer_extra_files.items():
            dst = explainer_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

        for rel, data in project_files.items():
            dst = project_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

        # 3. Run mix_segments.mjs with EXPLAINER_GPU=1 enforced
        env = {**os.environ, "EXPLAINER_GPU": "1"}
        plan_file = project_root / rel_plan_name
        p_data = json.loads(plan_file.read_text(encoding="utf-8"))
        proc = subprocess.run(
            ["node", "/explainer/mix_segments.mjs", str(plan_file)],
            cwd="/explainer",
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return {
                "error": f"mix_segments.mjs failed ({proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}",
                "webgl": webgl_info,
                "versions": versions,
                "elapsed": time.monotonic() - t0,
            }

        out_mp4 = (plan_file.parent / p_data.get("outMp4", "out/mixed_master.mp4")).resolve()
        out_poster = (plan_file.parent / p_data["outPoster"]).resolve() if p_data.get("outPoster") else None

        ebur = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(out_mp4), "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stderr
        i_m = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", ebur)
        tp_m = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", ebur)

        mp4_bytes = out_mp4.read_bytes()
        mp4_sha = hashlib.sha256(mp4_bytes).hexdigest()
        files = {out_mp4.name: mp4_bytes}
        poster_sha = None
        if out_poster and out_poster.is_file():
            p_bytes = out_poster.read_bytes()
            poster_sha = hashlib.sha256(p_bytes).hexdigest()
            files[out_poster.name] = p_bytes

        return {
            "files": files,
            "mp4_name": out_mp4.name,
            "mp4_sha256": mp4_sha,
            "mp4_size_bytes": len(mp4_bytes),
            "poster_name": out_poster.name if out_poster and out_poster.is_file() else None,
            "poster_sha256": poster_sha,
            "renderer": webgl_info["renderer"],
            "webgl": webgl_info,
            "versions": versions,
            "ebur128": {
                "integrated_lufs": float(i_m[-1]) if i_m else None,
                "true_peak_dbtp": float(tp_m[-1]) if tp_m else None,
            },
            "mix_log": proc.stdout[-4000:],
            "elapsed": time.monotonic() - t0,
        }
    except Exception:
        return {"error": traceback.format_exc(), "elapsed": time.monotonic() - t0}


@app.function(
    image=BASE_IMAGE,
    gpu="T4",
    cpu=4.0,
    memory=8192,
    timeout=SEGMENT_TIMEOUT_SEC,
    max_containers=6,
)
def remote_render_segment(
    seg_index: int,
    seg: dict,
    aspect: str,
    fps: int,
    capture_poster: bool,
    project_files: dict[str, bytes],
    explainer_extra_files: dict[str, bytes],
) -> dict:
    """Render a single M-20 segment in parallel on its own Modal NVIDIA T4 GPU container."""
    t0 = time.monotonic()
    try:
        webgl_info, versions, err = _probe_nvidia_webgl_in_container()
        print(f"[M-18 SEG {seg_index:02d} GPU PROBE] seg={seg.get('id')} webgl={webgl_info}", flush=True)
        if err:
            return {
                "seg_index": seg_index,
                "seg_id": seg.get("id"),
                "error": err,
                "webgl": webgl_info,
                "versions": versions,
                "elapsed": time.monotonic() - t0,
            }

        project_root = Path("/project")
        if project_root.exists():
            shutil.rmtree(project_root)
        project_root.mkdir(parents=True, exist_ok=True)

        explainer_dir = Path("/explainer")
        for rel, data in explainer_extra_files.items():
            dst = explainer_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

        for rel, data in project_files.items():
            dst = project_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)

        seg_runner_js = """
import path from 'node:path';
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
        out_seg_mp4 = project_root / "out" / f"seg_{seg_index:02d}.mp4"
        out_poster = (project_root / "out" / "poster.webp") if capture_poster else None
        cfg_payload = json.dumps({
            "id": seg["id"],
            "templateSlug": seg.get("templateSlug", ""),
            "segHtml": str((project_root / seg["html"]).resolve()),
            "aspect": aspect,
            "fps": int(fps),
            "duration": float(seg["duration"]),
            "startTime": float(seg.get("startTime", 0.0)),
            "outMp4": str(out_seg_mp4),
            "outPoster": str(out_poster) if out_poster else None,
        })
        env = {**os.environ, "EXPLAINER_GPU": "1"}
        proc = subprocess.run(
            ["node", "--input-type=module", "-e", seg_runner_js, cfg_payload],
            cwd="/explainer",
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return {
                "seg_index": seg_index,
                "seg_id": seg.get("id"),
                "error": (
                    f"Segment {seg.get('id')} render failed ({proc.returncode}):\n"
                    f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
                ),
                "webgl": webgl_info,
                "versions": versions,
                "elapsed": time.monotonic() - t0,
            }

        mp4_bytes = out_seg_mp4.read_bytes()
        poster_bytes = out_poster.read_bytes() if (out_poster and out_poster.is_file()) else None
        return {
            "seg_index": seg_index,
            "seg_id": seg.get("id"),
            "mp4_bytes": mp4_bytes,
            "mp4_sha256": hashlib.sha256(mp4_bytes).hexdigest(),
            "poster_bytes": poster_bytes,
            "poster_sha256": hashlib.sha256(poster_bytes).hexdigest() if poster_bytes else None,
            "renderer": webgl_info["renderer"],
            "webgl": webgl_info,
            "versions": versions,
            "log": proc.stdout[-2000:],
            "elapsed": time.monotonic() - t0,
        }
    except Exception:
        return {
            "seg_index": seg_index,
            "seg_id": seg.get("id"),
            "error": traceback.format_exc(),
            "elapsed": time.monotonic() - t0,
        }


def _is_m21_mp4_segment(seg: dict) -> bool:
    """Return True iff `seg` is an M-21 pre-rendered / C++ 3D Styles hook MP4 segment (no scene HTML)."""
    return not seg.get("html") and bool(seg.get("mp4") or seg.get("cpp3d"))


def _m21_rel_mp4_path(seg_index: int, seg: dict) -> str:
    if seg.get("mp4"):
        return str(seg["mp4"])
    cpp = seg.get("cpp3d") or {}
    sid = seg.get("id") or f"seg{seg_index + 1:02d}"
    return f"hooks/{sid}_cpp3d_{cpp.get('style', 'hook')}.mp4"


def _ensure_m21_raw_mp4(base_dir: Path, seg_index: int, seg: dict) -> Path:
    rel_mp4 = _m21_rel_mp4_path(seg_index, seg)
    src_mp4 = (base_dir / rel_mp4).resolve()
    if src_mp4.is_file():
        return src_mp4
    cpp = seg.get("cpp3d") or {}
    if not cpp.get("style") or not CPP3D_RENDER_HOOK.is_file():
        raise FileNotFoundError(f"M-21 missing pre-rendered hook MP4 for {seg.get('id')}: {src_mp4}")
    dur = float(seg.get("duration") or (float(cpp.get("frames", 96)) / 24.0))
    frames = int(cpp.get("frames") or round(dur * 24))
    cmd = [
        sys.executable,
        str(CPP3D_RENDER_HOOK),
        "--style", str(cpp["style"]),
        "--start", str(int(cpp.get("start", 0))),
        "--frames", str(frames),
        "--width", str(int(cpp.get("width", 1024))),
        "--workers", str(int(cpp.get("workers", 4))),
        "--out", str(src_mp4),
    ]
    if cpp.get("scale"):
        cmd.extend(["--scale", str(cpp["scale"])])
    print(f"[M-21 CPP3D RENDER] {seg.get('id')} style=#{cpp['style']} frames={frames} -> {src_mp4}", flush=True)
    subprocess.run(cmd, check=True)
    return src_mp4


def _normalize_m21_segment_bytes(
    src_mp4: Path,
    aspect: str,
    fps: int,
    duration: float,
    capture_poster: bool,
) -> tuple[bytes, bytes | None]:
    norm_aspect = "9:16" if str(aspect).replace("x", ":") == "9:16" else "16:9"
    base_w, base_h = (1080, 1920) if norm_aspect == "9:16" else (1920, 1080)
    vf = (
        f"scale={base_w}:{base_h}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={base_w}:{base_h},setsar=1,fps={int(fps)}"
    )
    timescale = 15360 if int(fps) == 30 else int(fps) * 512
    with tempfile.TemporaryDirectory(prefix="m21_norm_") as td:
        td_path = Path(td)
        out_seg = td_path / "norm.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src_mp4), "-an",
                "-vf", vf,
                "-t", f"{duration:.3f}",
                "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                "-profile:v", "high", "-level", "4.0", "-pix_fmt", "yuv420p",
                "-video_track_timescale", str(timescale),
                "-movflags", "+faststart", str(out_seg),
            ],
            check=True,
        )
        poster_bytes: bytes | None = None
        if capture_poster:
            out_p = td_path / "poster.webp"
            p_ts = min(duration * 0.5, max(0.0, duration - 0.1))
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", f"{p_ts:.3f}", "-i", str(out_seg),
                    "-frames:v", "1", "-vf", "scale=960:-2", str(out_p),
                ],
                check=True,
            )
            if out_p.is_file():
                poster_bytes = out_p.read_bytes()
        return out_seg.read_bytes(), poster_bytes


_THREE_USAGE_RE = re.compile(
    r"import\s+\*\s+as\s+THREE|import\s+\{[^}]*\}\s+from\s+['\"]three['\"]|\bnew\s+THREE\.|createPhysicalWorld|three-helpers|/core/runtime/cinema\.js"
)
_THREE_SCENE_BODY_RE = re.compile(
    r"\bnew\s+THREE\.(?:Mesh|Group|Points|Line|LineSegments|ShaderMaterial|InstancedMesh|WebGLRenderer|Scene|PerspectiveCamera|OrthographicCamera)\b|createPhysicalWorld|createCinema|/core/runtime/(?:cinema|physical-world|three-helpers)\.js"
)
_STAGE_BG_RE = re.compile(
    r"new\s+ExplainerStage\s*\(\s*\{.{0,600}?\bbg\s*:\s*['\"](#[0-9a-fA-F]{3,6})['\"]",
    re.S,
)


def _hex_luminance(hex_color: str) -> float | None:
    if not isinstance(hex_color, str):
        return None
    raw = hex_color.strip().lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    if len(raw) != 6:
        return None
    try:
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return None
    return 0.299 * r + 0.587 * g + 0.114 * b


def _extract_stage_bg(html_text: str) -> str | None:
    match = _STAGE_BG_RE.search(html_text)
    return match.group(1) if match else None


def audit_m20_scene_contracts(plan_path: Path, plan: dict) -> dict:
    """Static pre-render gate enforcing M-20 production locks before spending Modal T4 GPU credits:
    1. Engine anti-flicker core patch intact (`__evPreservePatched` + `requestAnimationFrame`).
    2. Each segment HTML preserves `minPreservedLines` (blocks crude BoxGeometry rewrites).
    3. Any explicit `PerspectiveCamera(fov, aspect, near, far)` or `camera.near` / `camera.far` keeps `far / near <= 25000`.
    4. Any `forbiddenSourceLiterals` declared in `vietnameseDataMapping` are absent from the adapted HTML.
    """
    stage_js = (EXPLAINER_ROOT / "core/runtime/stage.js").read_text(encoding="utf-8")
    rv_mjs = (EXPLAINER_ROOT / "core/render/render-video.mjs").read_text(encoding="utf-8")
    if "__evPreservePatched" not in stage_js or "preserveDrawingBuffer: true" not in stage_js:
        raise RuntimeError("M-20 CORE PATCH MISSING: core/runtime/stage.js lost __evPreservePatched / preserveDrawingBuffer!")
    if "requestAnimationFrame" not in rv_mjs or "__evPreservePatched" not in rv_mjs:
        raise RuntimeError("M-20 CORE PATCH MISSING: core/render/render-video.mjs lost requestAnimationFrame flush!")

    base_dir = plan_path.parent
    norm_aspect = "9:16" if str(plan.get("aspect", "16:9")).replace("x", ":") == "9:16" else "16:9"
    seg_audits: list[dict] = []
    violations: list[str] = []
    cpp3d_total_sec = 0.0

    for seg_idx, seg in enumerate(plan.get("segments", [])):
        sid = seg.get("id", "seg")
        slug = seg.get("templateSlug", "")
        if _is_m21_mp4_segment(seg):
            cpp = seg.get("cpp3d") or {}
            dur = float(seg.get("duration") or (float(cpp.get("frames", 0)) / 24.0 if cpp.get("frames") else 0.0))
            if not (0.0 < dur <= 6.05):
                violations.append(f"{sid}: M-21 C++ 3D shot duration must be 3-6s (<=144 frames @ 24fps), got {dur}s")
            if cpp.get("frames") is not None:
                start_f = int(cpp.get("start", 0))
                frames_f = int(cpp["frames"])
                if start_f < 0 or frames_f < 1 or frames_f > 144 or start_f + frames_f > 144:
                    violations.append(
                        f"{sid}: M-21 cpp3d start={start_f}, frames={frames_f} must stay within 0..143 (max 144 frames)"
                    )
            cpp3d_total_sec += max(0.0, dur)
            rel_mp4 = _m21_rel_mp4_path(seg_idx, seg)
            src_mp4 = (base_dir / rel_mp4).resolve()
            if not src_mp4.is_file() and not (cpp.get("style") and CPP3D_RENDER_HOOK.is_file()):
                violations.append(f"{sid}: missing M-21 hook MP4 {src_mp4} (and render_hook.py/style unavailable)")
            seg_audits.append({
                "id": sid,
                "templateSlug": slug or f"cpp-3d-style-{cpp.get('style', 'hook')}",
                "kind": "cpp3d_hook",
                "duration_sec": round(dur, 3),
                "mp4": rel_mp4,
            })
            continue

        if slug in (plan.get("forbiddenAsciiVectorSlugs") or []):
            violations.append(f"{sid}: uses forbidden ASCII-vector templateSlug '{slug}'")
        seg_html = (base_dir / seg["html"]).resolve()
        if not seg_html.is_file():
            violations.append(f"{sid}: missing scene HTML {seg_html}")
            continue
        txt = seg_html.read_text(encoding="utf-8")
        line_count = len(txt.splitlines())
        min_lines = int(seg.get("minPreservedLines") or 0)
        # M-20 v3.24 HARD GATE 1: Forbid 24s-to-beat time compression (const __scale = 24 / dur)
        seg_dur = float(seg.get("duration") or 0.0)
        if re.search(r"\b__scale\b|\b(?:timeScale|tScale)\s*=\s*24(?:\.0+)?\s*/", txt):
            violations.append(f"{sid} ({slug}): M-20 forbids demo timeline scaling (1:1 pacing required)")
        durations = {"render duration": seg_dur}
        if "timelineStartSec" in seg and "timelineEndSec" in seg:
            durations["planned beat window"] = float(seg["timelineEndSec"]) - float(seg["timelineStartSec"])
        declared_duration = re.search(r"\bconst\s+DUR\s*=\s*(\d+(?:\.\d+)?)\s*;", txt)
        if declared_duration:
            durations["scene DUR"] = float(declared_duration[1])
        if not all(math.isfinite(value) and value > 0 and abs(value - seg_dur) <= 0.001
                   for value in durations.values()):
            violations.append(f"{sid} ({slug}): M-20 requires equal scene and beat durations: {durations}")
        # M-20 v3.24 HARD GATE 2: Forbid copying >50% of stock English demo HTML verbatim
        if slug:
            for demo_rel in (f"styles/{slug}/demo/index.html", f"docs/demos/{slug}/index.html"):
                demo_fp = EXPLAINER_ROOT / demo_rel
                if demo_fp.is_file():
                    demo_lines = {ln.strip() for ln in demo_fp.read_text(encoding="utf-8", errors="ignore").splitlines() if len(ln.strip()) >= 12}
                    cur_lines = {ln.strip() for ln in txt.splitlines() if len(ln.strip()) >= 12}
                    if cur_lines and demo_lines:
                        overlap = len(cur_lines & demo_lines) / max(1, len(cur_lines))
                        if overlap > 0.50:
                            violations.append(
                                f"{sid} ({slug}): M-20 v3.24 forbids copying {overlap*100:.1f}% (>50%) of stock demo {demo_rel}; build bespoke scene matching Vietnamese script"
                            )
                    break

        # M-20 v3.25 HARD GATE 3: Enforce template style fidelity (prevent 3D->flat-2D & palette downgrades)
        demo_uses_three: bool | None = None
        scene_uses_three = bool(_THREE_USAGE_RE.search(txt) and _THREE_SCENE_BODY_RE.search(txt))
        pal0: str | None = None
        stage_bg = _extract_stage_bg(txt)
        if slug:
            style_demo_fp = EXPLAINER_ROOT / f"styles/{slug}/demo/index.html"
            if style_demo_fp.is_file():
                style_demo_txt = style_demo_fp.read_text(encoding="utf-8", errors="ignore")
                demo_uses_three = bool(_THREE_USAGE_RE.search(style_demo_txt))
                if demo_uses_three and not scene_uses_three:
                    violations.append(
                        f"{sid} ({slug}): M-20 v3.25 forbids downgrading 3D Three.js template '{slug}' to flat 2D Canvas; "
                        f"render with Three.js + template lighting/materials (see styles/{slug}/STYLE.md)"
                    )
            style_json_fp = EXPLAINER_ROOT / f"styles/{slug}/style.json"
            if style_json_fp.is_file():
                try:
                    style_meta = json.loads(style_json_fp.read_text(encoding="utf-8", errors="ignore"))
                except json.JSONDecodeError:
                    style_meta = {}
                palette = style_meta.get("palette") or []
                pal0 = palette[0] if palette and isinstance(palette[0], str) else None
                pal_lum = _hex_luminance(pal0) if pal0 else None
                bg_lum = _hex_luminance(stage_bg) if stage_bg else None
                if pal_lum is not None and bg_lum is not None:
                    if pal_lum < 90 and bg_lum > 180:
                        violations.append(
                            f"{sid} ({slug}): M-20 v3.25 style palette mismatch — dark template '{slug}' ({pal0}) "
                            f"cannot use light background ({stage_bg}); follow styles/{slug}/style.json"
                        )
                    elif pal_lum > 210 and bg_lum < 50:
                        violations.append(
                            f"{sid} ({slug}): M-20 v3.25 style palette mismatch — light template '{slug}' ({pal0}) "
                            f"cannot use dark background ({stage_bg}); follow styles/{slug}/style.json"
                        )

        # Check explicit PerspectiveCamera(fov, aspect, near, far) numeric ratios
        max_ratio = 0.0
        for m in re.finditer(
            r"PerspectiveCamera\(\s*[^,]+,\s*[^,]+,\s*([0-9]*\.?[0-9]+)\s*,\s*([0-9]*\.?[0-9]+)\s*\)",
            txt,
        ):
            near_v = float(m.group(1))
            far_v = float(m.group(2))
            if near_v <= 0 or (far_v / near_v) > 25000.0:
                violations.append(
                    f"{sid} ({slug}): PerspectiveCamera near={near_v}, far={far_v} -> far/near={far_v / max(near_v, 1e-9):.0f} > 25000 (Z-fighting risk)"
                )
            else:
                max_ratio = max(max_ratio, far_v / near_v)

        near_assigns = [float(x) for x in re.findall(r"camera\.near\s*=\s*([0-9]*\.?[0-9]+)", txt)]
        far_assigns = [float(x) for x in re.findall(r"camera\.far\s*=\s*([0-9]*\.?[0-9]+)", txt)]
        if near_assigns and far_assigns:
            min_near = min(near_assigns)
            max_far = max(far_assigns)
            if min_near <= 0 or (max_far / min_near) > 25000.0:
                violations.append(
                    f"{sid} ({slug}): camera.near={min_near}, camera.far={max_far} -> far/near={max_far / max(min_near, 1e-9):.0f} > 25000"
                )
            else:
                max_ratio = max(max_ratio, max_far / min_near)

        vmap = seg.get("vietnameseDataMapping") or {}
        for lit in vmap.get("forbiddenSourceLiterals") or []:
            if lit and lit in txt:
                violations.append(f"{sid} ({slug}): unreplaced demo literal '{lit}' still present in {seg['html']}")

        seg_audits.append({
            "id": sid,
            "templateSlug": slug,
            "line_count": line_count,
            "min_preserved_lines": min_lines,
            "max_camera_far_near_ratio": round(max_ratio, 1),
            "template_requires_three": demo_uses_three,
            "scene_uses_three": scene_uses_three,
            "template_bg_hex": pal0,
            "scene_bg_hex": stage_bg,
        })

    max_cpp3d_sec = 6.05 if norm_aspect == "9:16" else 12.1
    if cpp3d_total_sec > max_cpp3d_sec:
        violations.append(
            f"M-21 total C++ 3D duration {cpp3d_total_sec:.2f}s exceeds {6 if norm_aspect == '9:16' else 12}s episode cap"
        )

    if violations:
        raise RuntimeError("FAIL-LOUD M-20 SCENE CONTRACT GATE:\n  - " + "\n  - ".join(violations))

    return {"passed": True, "core_antiflicker_verified": True, "segments": seg_audits}


def audit_ab_flicker(mp4_path: Path, segments: list[dict], fps: int = 30) -> dict:
    """Pure-stdlib detector for adjacent-frame A-B-A-B WebGL backbuffer/Z-fighting color oscillation."""
    probe_dur = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", str(mp4_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    dur = float(probe_dur or 0.0)
    sample_starts: list[float] = []
    for seg in segments:
        s0 = float(seg.get("timelineStartSec", 0.0))
        sd = float(seg.get("duration", 10.0))
        for frac in (0.18, 0.52, 0.82):
            ts = s0 + sd * frac
            if 0.2 <= ts <= max(0.3, dur - 0.6):
                sample_starts.append(round(ts, 3))
    if not sample_starts and dur > 1.0:
        sample_starts = [round(dur * 0.25, 3), round(dur * 0.65, 3)]

    w, h = 64, 36
    frame_bytes = w * h * 3
    worst_ab_amp = 0.0
    flagged_windows: list[dict] = []
    for ts in sample_starts[:18]:
        raw = subprocess.run(
            [
                "ffmpeg", "-hide_banner", "-loglevel", "error",
                "-ss", f"{ts:.3f}", "-i", str(mp4_path),
                "-frames:v", "8", "-vf", f"scale={w}:{h}",
                "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
            ],
            capture_output=True,
            check=True,
        ).stdout
        n_frames = len(raw) // frame_bytes
        if n_frames < 5:
            continue
        mv = memoryview(raw)
        frame_lumas = [
            sum(mv[f * frame_bytes : (f + 1) * frame_bytes]) / float(frame_bytes)
            for f in range(n_frames)
        ]
        luma_diff = [frame_lumas[i + 1] - frame_lumas[i] for i in range(n_frames - 1)]
        # Count strict alternating high-amplitude jumps (+A, -A, +A, -A) characteristic of EGL buffer swap / Z-fighting
        alt_amps = []
        for i in range(len(luma_diff) - 1):
            if luma_diff[i] * luma_diff[i + 1] < 0 and min(abs(luma_diff[i]), abs(luma_diff[i + 1])) > 4.5:
                alt_amps.append((abs(luma_diff[i]) + abs(luma_diff[i + 1])) * 0.5)
        max_amp = max(alt_amps) if alt_amps else 0.0
        if max_amp > worst_ab_amp:
            worst_ab_amp = max_amp
        if len(alt_amps) >= 3:
            flagged_windows.append({"t_sec": ts, "alternating_jumps": len(alt_amps), "mean_rgb_amp": round(max_amp, 2)})

    return {
        "passed": len(flagged_windows) == 0,
        "windows_checked": min(18, len(sample_starts)),
        "worst_ab_rgb_amp": round(worst_ab_amp, 3),
        "flagged_windows": flagged_windows,
    }


EXCLUDED_PAYLOAD_DIRS = frozenset({".modal311", "__pycache__"})
EXCLUDED_PAYLOAD_SUFFIXES = (".log", ".mp4")


def _is_allowed_payload_file(fp: Path, root_dir: Path) -> bool:
    """Return True iff `fp` is a real asset file and not `*.log`/`.mp4` or under `.modal311`/`__pycache__`."""
    try:
        rel_parts = fp.relative_to(root_dir).parts
    except ValueError:
        rel_parts = fp.parts
    if any(part in EXCLUDED_PAYLOAD_DIRS for part in rel_parts):
        return False
    if any(part in EXCLUDED_PAYLOAD_DIRS for part in fp.parts):
        return False
    if not fp.is_file():
        return False
    try:
        if any(part in EXCLUDED_PAYLOAD_DIRS for part in fp.resolve().parts):
            return False
    except OSError:
        return False
    if fp.name.lower().endswith(EXCLUDED_PAYLOAD_SUFFIXES):
        return False
    return True


def _collect_filtered_tree(scan_dir: Path, root_dir: Path) -> dict[str, bytes]:
    """Recursively collect allowed payload files under `scan_dir`, pruning `.modal311` and `__pycache__`."""
    collected: dict[str, bytes] = {}
    try:
        scan_rel_parts = scan_dir.relative_to(root_dir).parts
    except ValueError:
        scan_rel_parts = scan_dir.parts
    if any(part in EXCLUDED_PAYLOAD_DIRS for part in scan_rel_parts):
        return collected

    for current_root, dirs, files in os.walk(scan_dir, topdown=True, followlinks=False):
        dirs[:] = [d for d in sorted(dirs) if d not in EXCLUDED_PAYLOAD_DIRS]
        cur_path = Path(current_root)
        for fname in sorted(files):
            if fname in EXCLUDED_PAYLOAD_DIRS:
                continue
            fp = cur_path / fname
            if _is_allowed_payload_file(fp, root_dir):
                rel = fp.relative_to(root_dir).as_posix()
                collected[rel] = fp.read_bytes()
    return collected


def _collect_episode_payload(
    plan_path: Path,
    plan: dict,
    *,
    explainer_root: Path | None = None,
    include_master_wav: bool = True,
) -> tuple[dict[str, bytes], dict[str, bytes]]:
    base_dir = plan_path.parent
    styles_base = explainer_root if explainer_root is not None else EXPLAINER_ROOT
    project_files: dict[str, bytes] = {}
    if _is_allowed_payload_file(plan_path, base_dir):
        project_files[plan_path.name] = plan_path.read_bytes()

    scenes_dir = base_dir / "scenes"
    has_html_segments = any(bool(s.get("html")) for s in plan.get("segments", []))
    if scenes_dir.is_dir():
        project_files.update(_collect_filtered_tree(scenes_dir, base_dir))
    elif has_html_segments:
        raise FileNotFoundError(f"Missing scenes directory: {scenes_dir}")

    if include_master_wav:
        for seg_idx, seg in enumerate(plan.get("segments", [])):
            if _is_m21_mp4_segment(seg):
                raw_mp4 = _ensure_m21_raw_mp4(base_dir, seg_idx, seg)
                rel_mp4 = Path(_m21_rel_mp4_path(seg_idx, seg)).as_posix()
                project_files[rel_mp4] = raw_mp4.read_bytes()

    if include_master_wav:
        master_rel = plan.get("masterAudioWav", "audio/master_30s.wav")
        master_candidate = base_dir / master_rel
        if _is_allowed_payload_file(master_candidate, base_dir):
            project_files[Path(master_rel).as_posix()] = master_candidate.resolve().read_bytes()

    audio_dir = base_dir / "audio"
    if audio_dir.is_dir():
        for af in sorted(audio_dir.iterdir()):
            if af.suffix.lower() in (".json", ".ass", ".srt", ".txt") and _is_allowed_payload_file(af, base_dir):
                project_files[af.relative_to(base_dir).as_posix()] = af.read_bytes()

    cap_custom = plan.get("captionsJson")
    if cap_custom:
        cap_p = base_dir / cap_custom
        if _is_allowed_payload_file(cap_p, base_dir):
            project_files[Path(cap_custom).as_posix()] = cap_p.read_bytes()

    explainer_extra: dict[str, bytes] = {}
    slugs = sorted({seg["templateSlug"] for seg in plan.get("segments", []) if seg.get("templateSlug")})
    for slug in slugs:
        style_src = styles_base / "styles" / slug
        if style_src.is_dir():
            explainer_extra.update(_collect_filtered_tree(style_src, styles_base))

    return project_files, explainer_extra


def _load_modal_budget_guard():
    modal_dir = str(MOVIE_LIFE_ROOT / "infra/modal")
    if modal_dir not in sys.path:
        sys.path.insert(0, modal_dir)
    import modal_budget as guard  # noqa: E402

    return guard


def compute_segment_reserve_sec(duration_sec: float, timeout_cap_sec: int = SEGMENT_TIMEOUT_SEC) -> int:
    """Per-container GPU reserve: min(600, ceil(4.5 * duration_i + 90)) (#10084/#10090)."""
    raw = math.ceil(SEGMENT_RESERVE_MULT * max(0.0, float(duration_sec)) + SEGMENT_RESERVE_BASE_SEC)
    return min(int(timeout_cap_sec), max(1, raw))


def _write_bytes_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _effective_hold_micro_usd(hold: dict, default_micro_usd: int) -> int:
    rm = hold.get("reserve_micro_usd")
    if type(rm) is int and rm >= 0:
        return rm
    mu = hold.get("micro_usd")
    return mu if (type(mu) is int and mu >= 0) else default_micro_usd


class M20BudgetCoordinator:
    """Atomic multi-container ModalBudget coordinator sharing movie_life's fail-closed ledger (#10084/#10090)."""

    def __init__(self, ledger_path: Path, cap_usd: str | Decimal | None = None):
        self.guard = _load_modal_budget_guard()
        cap_val = cap_usd if cap_usd is not None else os.environ.get("MODAL_MONTHLY_CAP_USD", self.guard.MAX_MONTHLY_USD)
        self.budget = self.guard.ModalBudget(ledger_path, cap_val)
        self._thread_lock = threading.Lock()

    @contextmanager
    def hold_calls_lock(self):
        with self.guard._lock(self.budget.calls_lock, fcntl.LOCK_SH):
            yield

    def read_month_spent_usd(self) -> float:
        g = self.guard
        with self._thread_lock, g._lock(self.budget.ledger_lock, fcntl.LOCK_SH):
            ledger = g._read_ledger(self.budget.path)
            entry = g._read_month(ledger, g._month_key())
            return entry["spent_micro_usd"] / g.MICRO_USD

    def reserve_batch(self, specs: list[dict]) -> dict[str, dict]:
        """Atomically reserve all uncached container slots before launching any Modal container."""
        g = self.guard
        if not specs:
            return {}
        if not g.modal_enabled():
            raise g.BudgetError("Modal disabled by MODAL_TTS_ENABLED")

        with self._thread_lock, g._lock(self.budget.ledger_lock, fcntl.LOCK_EX):
            month = g._month_key()
            ledger = g._read_ledger(self.budget.path)
            entry = g._read_month(ledger, month)
            pending = entry["pending"]
            settled = entry.get("settled") if isinstance(entry.get("settled"), dict) else {}

            committed_micro = entry["spent_micro_usd"] + sum(
                _effective_hold_micro_usd(h, g.RESERVATION_MICRO_USD) for h in pending.values()
            )

            planned: list[dict] = []
            seen_idem: dict[str, dict] = {}
            for spec in specs:
                seg_key = str(spec["seg_key"])
                idem_key = str(spec["idempotency_key"])
                reserve_sec = int(spec["reserve_sec"])
                if reserve_sec <= 0:
                    raise g.BudgetError(f"Invalid reserve_sec={reserve_sec} for {seg_key}")
                reserve_micro = (reserve_sec + g.OVERHEAD_SEC) * g.T4_MICRO_USD_PER_SEC

                if idem_key in seen_idem:
                    dup = dict(seen_idem[idem_key], seg_key=seg_key, additional_micro=0, create_hold=False)
                    planned.append(dup)
                    continue

                if idem_key in settled:
                    rec = {
                        "seg_key": seg_key,
                        "action": str(spec["action"]),
                        "idempotency_key": idem_key,
                        "month": month,
                        "reservation_id": None,
                        "reserve_sec": reserve_sec,
                        "reserve_micro_usd": reserve_micro,
                        "additional_micro": 0,
                        "already_settled": True,
                        "create_hold": False,
                    }
                    planned.append(rec)
                    seen_idem[idem_key] = rec
                    continue

                existing_rid = next(
                    (rid for rid, h in pending.items() if isinstance(h, dict) and h.get("idempotency_key") == idem_key),
                    None,
                )
                if existing_rid is not None:
                    rec = {
                        "seg_key": seg_key,
                        "action": str(spec["action"]),
                        "idempotency_key": idem_key,
                        "month": month,
                        "reservation_id": existing_rid,
                        "reserve_sec": reserve_sec,
                        "reserve_micro_usd": reserve_micro,
                        "additional_micro": 0,
                        "already_settled": False,
                        "create_hold": False,
                    }
                else:
                    rec = {
                        "seg_key": seg_key,
                        "action": str(spec["action"]),
                        "idempotency_key": idem_key,
                        "month": month,
                        "reservation_id": uuid.uuid4().hex,
                        "reserve_sec": reserve_sec,
                        "reserve_micro_usd": reserve_micro,
                        "additional_micro": reserve_micro,
                        "already_settled": False,
                        "create_hold": True,
                    }
                planned.append(rec)
                seen_idem[idem_key] = rec

            additional_total = sum(p["additional_micro"] for p in planned)
            if committed_micro + additional_total > self.budget.cap:
                raise g.BudgetError(
                    f"Monthly budget blocks atomic M-20 batch ({len(specs)} container(s)): "
                    f"committed={committed_micro / g.MICRO_USD:.6f} USD + "
                    f"reserve={additional_total / g.MICRO_USD:.6f} USD > "
                    f"cap={self.budget.cap / g.MICRO_USD:.2f} USD"
                )

            wrote = False
            for p in planned:
                if p["create_hold"]:
                    # Keep micro_usd == RESERVATION_MICRO_USD so concurrent modal_budget._read_month readers stay valid.
                    pending[p["reservation_id"]] = {
                        "action": p["action"],
                        "micro_usd": g.RESERVATION_MICRO_USD,
                        "reserve_sec": p["reserve_sec"],
                        "reserve_micro_usd": p["reserve_micro_usd"],
                        "idempotency_key": p["idempotency_key"],
                    }
                    wrote = True
            if wrote:
                g._write_ledger(self.budget.path, ledger)

            return {p["seg_key"]: p for p in planned}

    def settle_one(self, reservation: dict, actual_gpu_seconds: float | Decimal) -> dict:
        """Settle actual GPU elapsed seconds, release unused reserve immediately, and never discard valid MP4s on overrun."""
        g = self.guard
        gpu_sec = max(Decimal("0"), g._decimal(actual_gpu_seconds))
        reserve_sec = int(reservation["reserve_sec"])
        idem_key = str(reservation["idempotency_key"])
        rid = reservation.get("reservation_id")
        month = str(reservation.get("month") or g._month_key())

        with self._thread_lock, g._lock(self.budget.ledger_lock, fcntl.LOCK_EX):
            ledger = g._read_ledger(self.budget.path)
            entry = g._read_month(ledger, month)
            pending = entry["pending"]
            settled = entry.get("settled")
            if not isinstance(settled, dict):
                settled = {}
                entry["settled"] = settled

            warnings: list[str] = []
            dirty = False

            # Remove matching pending holds (by reservation_id or idempotency_key)
            to_pop = [
                k for k, h in pending.items()
                if k == rid or (isinstance(h, dict) and h.get("idempotency_key") == idem_key)
            ]
            for k in to_pop:
                del pending[k]
                dirty = True

            if idem_key in settled:
                prev = settled[idem_key]
                charge_micro = int(prev.get("charge_micro_usd", 0))
                if dirty:
                    g._write_ledger(self.budget.path, ledger)
            else:
                if not to_pop and not reservation.get("already_settled"):
                    warnings.append(
                        f"{reservation['seg_key']} ({idem_key}): pending hold missing at settlement; actual charge still recorded"
                    )
                charge_micro = int(
                    ((gpu_sec + g.OVERHEAD_SEC) * g.T4_MICRO_USD_PER_SEC).to_integral_value(rounding=ROUND_CEILING)
                )
                entry["spent_micro_usd"] += charge_micro
                settled[idem_key] = {
                    "action": reservation["action"],
                    "charge_micro_usd": charge_micro,
                    "elapsed_sec": float(gpu_sec),
                    "reserve_sec": reserve_sec,
                    "at": utc_now(),
                }
                g._write_ledger(self.budget.path, ledger)

            overrun = float(gpu_sec) > float(reserve_sec)
            if overrun:
                warnings.append(
                    f"{reservation['seg_key']} ({idem_key}): actual GPU elapsed {float(gpu_sec):.2f}s "
                    f"exceeded reserve {reserve_sec}s; valid output preserved and actual usage settled"
                )
            if entry["spent_micro_usd"] > self.budget.cap:
                warnings.append(
                    f"Monthly settled spend {entry['spent_micro_usd'] / g.MICRO_USD:.6f} USD exceeded cap "
                    f"{self.budget.cap / g.MICRO_USD:.2f} USD after {reservation['seg_key']}; "
                    f"current output preserved, subsequent launches blocked"
                )

            return {
                "charge_micro_usd": charge_micro,
                "charge_usd": charge_micro / g.MICRO_USD,
                "month_spent_usd": entry["spent_micro_usd"] / g.MICRO_USD,
                "elapsed_gpu_sec": float(gpu_sec),
                "reserve_gpu_sec": reserve_sec,
                "reserve_usd": reservation["reserve_micro_usd"] / g.MICRO_USD,
                "overrun": overrun,
                "warnings": warnings,
            }


_REF_TEXT_EXTS = frozenset({".html", ".htm", ".js", ".mjs", ".cjs", ".css", ".json", ".svg"})
_LOCAL_REF_RE = re.compile(
    r"""(?:["'`]([^"'`\n\r<>${}]+?)["'`]|url\(\s*([^)"'\s]+)\s*\))"""
)


def _norm_rel_posix(path_str: str) -> str:
    norm = posixpath.normpath(Path(path_str).as_posix())
    return "" if norm == "." else norm


def _ancestor_dirs(rel_posix: str) -> set[str]:
    out: set[str] = set()
    cur = posixpath.dirname(rel_posix)
    while cur and cur != ".":
        out.add(cur)
        nxt = posixpath.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    return out


def _extract_raw_refs(rel_posix: str, data: bytes, cache: dict[str, list[str]]) -> list[str]:
    if rel_posix in cache:
        return cache[rel_posix]
    ext = posixpath.splitext(rel_posix)[1].lower()
    if ext not in _REF_TEXT_EXTS:
        cache[rel_posix] = []
        return []
    txt = data.decode("utf-8", errors="ignore")
    refs: list[str] = []
    for m in _LOCAL_REF_RE.finditer(txt):
        raw = (m.group(1) or m.group(2) or "").strip()
        if not raw or len(raw) > 512:
            continue
        lower = raw.lower()
        if lower.startswith(("http://", "https://", "data:", "blob:", "mailto:", "javascript:", "#")):
            continue
        cleaned = raw.split("?", 1)[0].split("#", 1)[0].strip()
        if cleaned:
            refs.append(cleaned)
    cache[rel_posix] = refs
    return refs


def _collect_segment_local_refs(
    seg_html_rel: str,
    project_files: dict[str, bytes],
    skip_rels: set[str],
    raw_ref_cache: dict[str, list[str]],
) -> set[str]:
    """Transitively collect project_files paths referenced by a segment HTML and its local JS/CSS/JSON modules."""
    if seg_html_rel not in project_files:
        return set()
    html_dir = posixpath.dirname(seg_html_rel)
    visited: set[str] = {seg_html_rel}
    queue: list[str] = [seg_html_rel]
    while queue:
        cur = queue.pop()
        cur_bytes = project_files.get(cur)
        if cur_bytes is None:
            continue
        cur_dir = posixpath.dirname(cur)
        for raw in _extract_raw_refs(cur, cur_bytes, raw_ref_cache):
            candidates: list[str] = []
            if raw.startswith("/"):
                candidates.append(_norm_rel_posix(raw.lstrip("/")))
            else:
                if cur_dir:
                    candidates.append(_norm_rel_posix(posixpath.join(cur_dir, raw)))
                if html_dir and html_dir != cur_dir:
                    candidates.append(_norm_rel_posix(posixpath.join(html_dir, raw)))
                candidates.append(_norm_rel_posix(raw))
            for cand in candidates:
                if (
                    not cand
                    or cand.startswith("..")
                    or cand in visited
                    or cand in skip_rels
                    or cand not in project_files
                ):
                    continue
                visited.add(cand)
                if posixpath.splitext(cand)[1].lower() in _REF_TEXT_EXTS:
                    queue.append(cand)
                break
    return visited


def compute_segment_input_sha256(
    seg_index: int,
    seg: dict,
    all_segments: list[dict],
    aspect: str,
    fps: int,
    capture_poster: bool,
    plan_name: str,
    project_files: dict[str, bytes],
    seg_extra: dict[str, bytes],
) -> str:
    """Compute a segment-scoped input digest so fixing 1 segment HTML/cues reuses all unaffected checkpoints."""
    seg_id = str(seg.get("id") or f"seg{seg_index + 1:02d}")
    seg_html_rel = _norm_rel_posix(seg["html"])
    seg_dir = posixpath.dirname(seg_html_rel)
    seg_ancestors = _ancestor_dirs(seg_html_rel)

    other_seg_dirs: set[str] = set()
    other_seg_htmls: set[str] = set()
    all_seg_htmls: set[str] = {seg_html_rel}
    seg_dir_is_shared = False
    for j, other in enumerate(all_segments):
        if j == seg_index or not other.get("html"):
            continue
        oh = _norm_rel_posix(other["html"])
        all_seg_htmls.add(oh)
        if oh != seg_html_rel:
            other_seg_htmls.add(oh)
        od = posixpath.dirname(oh)
        if od == seg_dir:
            seg_dir_is_shared = True
        if od not in ("", ".", "scenes") and od not in seg_ancestors:
            other_seg_dirs.add(od)

    raw_ref_cache: dict[str, list[str]] = {}
    my_refs = _collect_segment_local_refs(
        seg_html_rel,
        project_files,
        skip_rels={plan_name} | other_seg_htmls,
        raw_ref_cache=raw_ref_cache,
    )
    other_refs: set[str] = set()
    for j, other in enumerate(all_segments):
        if j == seg_index or not other.get("html"):
            continue
        oh = _norm_rel_posix(other["html"])
        if oh == seg_html_rel:
            continue
        other_refs.update(
            _collect_segment_local_refs(
                oh,
                project_files,
                skip_rels={plan_name} | (all_seg_htmls - {oh}),
                raw_ref_cache=raw_ref_cache,
            )
        )
    other_only_refs = other_refs - my_refs

    h = hashlib.sha256()
    spec_meta = {
        "id": seg_id,
        "templateSlug": seg.get("templateSlug", ""),
        "html": seg_html_rel,
        "duration": float(seg["duration"]),
        "startTime": float(seg.get("startTime", 0.0)),
        "aspect": aspect,
        "fps": int(fps),
        "capture_poster": bool(capture_poster),
    }
    h.update(json.dumps(spec_meta, sort_keys=True, ensure_ascii=False).encode("utf-8"))

    for rel in sorted(project_files):
        if rel == plan_name or rel in other_seg_htmls:
            continue
        if rel.startswith("audio/") and rel.endswith((".ass", ".srt", "_report.json", "_chapters.txt")):
            continue
        if rel != seg_html_rel and not rel.startswith("audio/"):
            in_exclusive_own_dir = (
                bool(seg_dir)
                and seg_dir not in (".", "scenes")
                and not seg_dir_is_shared
                and rel.startswith(seg_dir + "/")
            )
            if rel in other_only_refs and not in_exclusive_own_dir:
                continue
            if rel not in my_refs and any(rel.startswith(od + "/") for od in other_seg_dirs):
                continue
        data = project_files[rel]
        if rel.endswith("captions.json"):
            try:
                cap_obj = json.loads(data.decode("utf-8"))
                if isinstance(cap_obj, dict) and isinstance(cap_obj.get("segments"), dict) and seg_id in cap_obj["segments"]:
                    data = json.dumps(cap_obj["segments"][seg_id], sort_keys=True, ensure_ascii=False).encode("utf-8")
            except Exception:
                pass
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())

    for rel in sorted(seg_extra):
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(seg_extra[rel]).digest())

    return h.hexdigest()


def _resolve_segment_attempt(ckpt_dir: Path, seg_index: int, seg_id: str, input_sha256: str, lock: threading.Lock) -> int:
    attempts_path = ckpt_dir / "attempts.json"
    with lock:
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(attempts_path.read_text(encoding="utf-8")) if attempts_path.is_file() else {}
        except Exception:
            data = {}
        rec = data.get(seg_id) if isinstance(data.get(seg_id), dict) else {"attempt": 1, "input_sha256": None}
        attempt = max(1, int(rec.get("attempt", 1)))
        prev_sha = rec.get("input_sha256")

        meta_path = ckpt_dir / f"seg_{seg_index:02d}.json"
        if meta_path.is_file():
            try:
                prev_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if prev_meta.get("input_sha256") and prev_meta.get("input_sha256") != input_sha256:
                    attempt = max(attempt, int(prev_meta.get("attempt", 1)) + 1)
            except Exception:
                pass
        if prev_sha and prev_sha != input_sha256 and rec.get("settled"):
            attempt += 1

        data[seg_id] = {"attempt": attempt, "input_sha256": input_sha256, "settled": False}
        _write_bytes_atomic(attempts_path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))
        return attempt


def _update_segment_attempt_state(
    ckpt_dir: Path,
    seg_id: str,
    *,
    next_attempt: int | None = None,
    settled: bool | None = None,
    lock: threading.Lock,
) -> None:
    attempts_path = ckpt_dir / "attempts.json"
    with lock:
        ckpt_dir.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads(attempts_path.read_text(encoding="utf-8")) if attempts_path.is_file() else {}
        except Exception:
            data = {}
        rec = data.get(seg_id) if isinstance(data.get(seg_id), dict) else {"attempt": 1, "input_sha256": None}
        if next_attempt is not None:
            rec["attempt"] = max(int(rec.get("attempt", 1)), int(next_attempt))
        if settled is not None:
            rec["settled"] = bool(settled)
        data[seg_id] = rec
        _write_bytes_atomic(attempts_path, (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def _save_segment_checkpoint(
    ckpt_dir: Path,
    seg_index: int,
    seg_id: str,
    sr: dict,
    *,
    input_sha256: str,
    capture_poster: bool,
    attempt: int,
    idempotency_key: str,
    reserve_sec: int,
) -> tuple[Path, Path | None]:
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    mp4_bytes = sr["mp4_bytes"]
    actual_sha = hashlib.sha256(mp4_bytes).hexdigest()
    if actual_sha != sr.get("mp4_sha256"):
        raise RuntimeError(f"SHA-256 mismatch on downloaded segment {seg_id}!")
    mp4_path = ckpt_dir / f"seg_{seg_index:02d}.mp4"
    _write_bytes_atomic(mp4_path, mp4_bytes)

    poster_path: Path | None = None
    poster_sha: str | None = None
    if capture_poster and sr.get("poster_bytes"):
        p_bytes = sr["poster_bytes"]
        poster_sha = hashlib.sha256(p_bytes).hexdigest()
        if sr.get("poster_sha256") and poster_sha != sr["poster_sha256"]:
            raise RuntimeError(f"Poster SHA-256 mismatch on downloaded segment {seg_id}!")
        poster_path = ckpt_dir / f"seg_{seg_index:02d}_poster.webp"
        _write_bytes_atomic(poster_path, p_bytes)

    meta = {
        "seg_index": seg_index,
        "seg_id": seg_id,
        "input_sha256": input_sha256,
        "mp4_sha256": actual_sha,
        "poster_sha256": poster_sha,
        "has_poster": poster_path is not None,
        "renderer": sr.get("renderer"),
        "webgl": sr.get("webgl") or {},
        "versions": sr.get("versions") or {},
        "log": sr.get("log", ""),
        "elapsed": float(sr.get("elapsed", 0.0)),
        "attempt": attempt,
        "idempotency_key": idempotency_key,
        "reserve_sec": reserve_sec,
        "saved_at": utc_now(),
    }
    _write_bytes_atomic(
        ckpt_dir / f"seg_{seg_index:02d}.json",
        (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    return mp4_path, poster_path


def _load_segment_checkpoint(
    ckpt_dir: Path,
    seg_index: int,
    seg_id: str,
    input_sha256: str,
    capture_poster: bool,
) -> dict | None:
    meta_path = ckpt_dir / f"seg_{seg_index:02d}.json"
    mp4_path = ckpt_dir / f"seg_{seg_index:02d}.mp4"
    if not (meta_path.is_file() and mp4_path.is_file()):
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    if meta.get("seg_id") != seg_id or meta.get("input_sha256") != input_sha256:
        return None
    if sha256_file(mp4_path) != meta.get("mp4_sha256"):
        return None

    poster_path: Path | None = None
    if capture_poster:
        cand_poster = ckpt_dir / f"seg_{seg_index:02d}_poster.webp"
        if not cand_poster.is_file() or sha256_file(cand_poster) != meta.get("poster_sha256"):
            return None
        poster_path = cand_poster

    return {
        "seg_index": seg_index,
        "seg_id": seg_id,
        "mp4_path": mp4_path,
        "mp4_sha256": meta["mp4_sha256"],
        "poster_path": poster_path,
        "poster_sha256": meta.get("poster_sha256"),
        "renderer": meta.get("renderer"),
        "webgl": meta.get("webgl") or {},
        "versions": meta.get("versions") or {},
        "log": meta.get("log", ""),
        "attempt": int(meta.get("attempt", 1)),
        "idempotency_key": meta.get("idempotency_key"),
        "cached_checkpoint": True,
    }


def main() -> None:
    guard = _load_modal_budget_guard()

    parser = argparse.ArgumentParser(description="GPU-First M-18 Modal T4 Renderer & NVIDIA WebGL Probe for M-20")
    parser.add_argument("plan_path", nargs="?", help="Path to episode template_plan.json")
    parser.add_argument("--probe-only", action="store_true", help="Run 1 hardware NVIDIA T4 WebGL probe and exit")
    parser.add_argument("--out-json", type=Path, help="Optional JSON output path for --probe-only")
    parser.add_argument("--parallel-segments", action="store_true", help="Force parallel per-segment Modal T4 rendering")
    parser.add_argument("--serial-single", action="store_true", help="Force single-container serial rendering")
    parser.add_argument("--allow-flicker-warn", action="store_true", help="Record flicker warning instead of raising")
    parser.add_argument("--no-segment-cache", action="store_true", help="Ignore existing _seg_ckpt checkpoints")
    parser.add_argument("--attempt", type=int, help="Explicit attempt number for reservation idempotency key")
    parser.add_argument(
        "--backend",
        choices=["auto", "modal", "lightning", "kaggle"],
        default=os.environ.get("M20_GPU_BACKEND", "auto"),
        help="GPU backend: auto (Modal -> Lightning AI -> Kaggle T4), modal, lightning, or kaggle",
    )
    parser.add_argument(
        "--fallback-order",
        default=os.environ.get("M20_GPU_FALLBACK_ORDER", "lightning,kaggle"),
        help="Comma-separated fallback order when Modal hits cap/exhaustion (default: lightning,kaggle)",
    )
    parser.add_argument(
        "--no-gpu-fallback",
        action="store_true",
        help="Disable automatic Modal -> Lightning AI -> Kaggle fallback on BudgetError/quota exhaustion",
    )
    args = parser.parse_args()

    ledger_path = Path(
        os.environ.get("MODAL_USAGE_LEDGER", str(MOVIE_LIFE_ROOT / "work/_shared_cd34_cache/modal_usage_ledger.json"))
    )
    coordinator = M20BudgetCoordinator(ledger_path)
    budget = coordinator.budget
    local_meta = {
        "modal_client": getattr(modal, "__version__", "unknown"),
        "local_python": platform.python_version(),
    }

    if args.probe_only:
        queued_at = utc_now()
        wall_t0 = time.monotonic()

        def submit_probe():
            with modal.enable_output(), app.run():
                res = remote_probe.remote()
                res["app_id"] = app.app_id
                return res

        print("[M-18 MODAL T4 PROBE] Verifying headless Chromium NVIDIA WebGL renderer...", flush=True)
        res, charge_usd, month_usd = budget.call("m20:webgl_probe", submit_probe, lambda r: r["elapsed"])
        if "error" in res:
            raise RuntimeError(res["error"])

        versions = {**(res.get("versions") or {}), **local_meta}
        probe_report = {
            "ok": True,
            "renderer": res["renderer"],
            "versions": versions,
            "webgl": res["webgl"],
            "modal_app_id": res.get("app_id"),
            "modal_remote_sec": round(res["elapsed"], 2),
            "wall_sec": round(time.monotonic() - wall_t0, 2),
            "estimated_usd": round(charge_usd, 6),
            "month_estimated_usd": round(month_usd, 6),
            "queued_at": queued_at,
            "ended_at": utc_now(),
        }
        if args.out_json:
            args.out_json.parent.mkdir(parents=True, exist_ok=True)
            args.out_json.write_text(json.dumps(probe_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(probe_report, ensure_ascii=False, indent=2), flush=True)
        return

    if not args.plan_path:
        parser.error("Provide <path/to/template_plan.json> or --probe-only")

    plan_path = Path(args.plan_path).resolve()
    if shutil.disk_usage(plan_path.parent).free < 14_000_000_000:
        raise RuntimeError("VPS free disk below 14 GB (M-04 guard)")

    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    plan_sha256 = sha256_file(plan_path)
    ep_id = plan.get("ep_id", plan_path.parent.name)
    scene_contract_audit = audit_m20_scene_contracts(plan_path, plan)
    segments = plan.get("segments", [])
    total_dur = float(
        plan.get("totalDurationSec")
        or sum(float(s.get("duration", 0.0)) for s in segments)
        or 30.0
    )
    use_parallel = (
        args.parallel_segments
        or args.backend in ("lightning", "kaggle")
        or (not args.serial_single and total_dur > PARALLEL_SEGMENT_THRESHOLD_SEC and len(segments) >= 2)
    )
    subtitle_source = None
    ass_path = None
    if plan.get("captionsAss"):
        src_dir = str(MOVIE_LIFE_ROOT / "src")
        if src_dir not in sys.path:
            sys.path.insert(0, src_dir)
        from movie_life.m20_captions import build_sidecar, burn_locked_ass, require_cps

        if args.serial_single:
            parser.error("--serial-single is unavailable for a locked ASS plan")
        ass_path = (plan_path.parent / plan["captionsAss"]).resolve()
        if not plan.get("masterAudioWav") or not (plan_path.parent / plan["masterAudioWav"]).is_file():
            raise RuntimeError("Locked ASS rendering requires the continuous master WAV")
        captions = build_sidecar(ass_path, plan)
        require_cps(captions)
        subtitle_source = {
            "filename": plan["captionsAss"],
            "sha256": captions["assSha256"],
            "mode": "single_global_ass_burn_after_concat",
            "max_cps": captions["maxObservedCps"],
            "max_cps_limit": captions["maxCpsLimit"],
        }
        use_parallel = True

    project_files, explainer_extra_files = _collect_episode_payload(
        plan_path, plan, include_master_wav=not use_parallel
    )
    if ass_path is not None:
        caption_assets = {
            plan["captionsAss"],
            Path(plan["captionsAss"]).as_posix(),
            plan.get("captionsJson", "audio/captions.json"),
            Path(plan.get("captionsJson", "audio/captions.json")).as_posix(),
            "audio/captions.json",
            "audio/captions_30s.json",
        }
        project_files = {name: data for name, data in project_files.items() if name not in caption_assets}

    physical_world = (RENDER_CORE / PHYSICAL_WORLD_MODULE).read_bytes()
    queued_at = utc_now()
    wall_t0 = time.monotonic()
    out_mp4_target = (plan_path.parent / plan.get("outMp4", "out/mixed_master.mp4")).resolve()
    out_mp4_target.parent.mkdir(parents=True, exist_ok=True)
    poster_target = None
    segment_budget_rows: list[dict] = []
    budget_warnings: list[str] = []
    reused_checkpoint_segments: list[str] = []
    active_gpu_backend = "modal"
    fallback_events: list[dict] = []

    if use_parallel:
        aspect = plan.get("aspect", "16:9")
        fps = int(plan.get("fps", 30))
        mid_idx = len(segments) // 2
        ckpt_dir = out_mp4_target.parent / "_seg_ckpt"
        attempt_lock = threading.Lock()

        assembled_by_idx: dict[int, dict] = {}
        budget_row_by_idx: dict[int, dict] = {}
        to_launch: list[dict] = []

        for idx, seg in enumerate(segments):
            if ass_path is not None:
                start_frame = math.floor(Decimal(str(seg["timelineStartSec"])) * fps + Decimal("0.5"))
                end_frame = math.floor(Decimal(str(seg["timelineEndSec"])) * fps + Decimal("0.5"))
                if end_frame <= start_frame:
                    raise ValueError(f"M-20 segment has no frames: {seg['id']}")
                seg = {**seg, "duration": (end_frame - start_frame) / fps}
            seg_id = str(seg.get("id") or f"seg{idx + 1:02d}")
            dur_sec = float(seg.get("duration", 0.0))
            capture_poster = bool(plan.get("outPoster") and idx == mid_idx)
            slug = seg.get("templateSlug", "")
            if _is_m21_mp4_segment(seg):
                t_m21 = time.monotonic()
                raw_mp4 = _ensure_m21_raw_mp4(plan_path.parent, idx, seg)
                m21_meta = json.dumps(
                    {
                        "id": seg_id,
                        "kind": "cpp3d_hook",
                        "raw_sha256": sha256_file(raw_mp4),
                        "duration": dur_sec,
                        "aspect": aspect,
                        "fps": int(fps),
                        "capture_poster": capture_poster,
                    },
                    sort_keys=True,
                ).encode("utf-8")
                input_sha = hashlib.sha256(m21_meta).hexdigest()
                cached = (
                    None
                    if args.no_segment_cache
                    else _load_segment_checkpoint(ckpt_dir, idx, seg_id, input_sha, capture_poster)
                )
                if cached is not None:
                    assembled_by_idx[idx] = cached
                    reused_checkpoint_segments.append(seg_id)
                else:
                    norm_bytes, poster_bytes = _normalize_m21_segment_bytes(
                        raw_mp4, aspect, fps, dur_sec, capture_poster
                    )
                    sr_local = {
                        "mp4_bytes": norm_bytes,
                        "mp4_sha256": hashlib.sha256(norm_bytes).hexdigest(),
                        "poster_bytes": poster_bytes,
                        "poster_sha256": hashlib.sha256(poster_bytes).hexdigest() if poster_bytes else None,
                        "renderer": "cpp-3d-styles/local-cpu",
                        "webgl": {},
                        "versions": {},
                        "log": f"[M-21 CPP3D LOCAL] {seg_id} ({dur_sec}s -> {aspect}@{fps}fps)",
                        "elapsed": round(time.monotonic() - t_m21, 3),
                    }
                    ckpt_mp4, ckpt_poster = _save_segment_checkpoint(
                        ckpt_dir,
                        idx,
                        seg_id,
                        sr_local,
                        input_sha256=input_sha,
                        capture_poster=capture_poster,
                        attempt=1,
                        idempotency_key=f"{ep_id}:{seg_id}:local",
                        reserve_sec=0,
                    )
                    assembled_by_idx[idx] = {
                        "seg_index": idx,
                        "seg_id": seg_id,
                        "mp4_path": ckpt_mp4,
                        "mp4_sha256": sr_local["mp4_sha256"],
                        "poster_path": ckpt_poster,
                        "poster_sha256": sr_local["poster_sha256"],
                        "renderer": sr_local["renderer"],
                        "webgl": {},
                        "versions": {},
                        "log": sr_local["log"],
                        "cached_checkpoint": False,
                    }
                budget_row_by_idx[idx] = {
                    "seg_index": idx,
                    "seg_id": seg_id,
                    "duration_sec": dur_sec,
                    "attempt": 1,
                    "idempotency_key": f"{ep_id}:{seg_id}:local",
                    "cached_checkpoint": cached is not None,
                    "reserve_gpu_sec": 0,
                    "reserve_usd": 0.0,
                    "elapsed_gpu_sec": 0.0,
                    "charge_usd": 0.0,
                    "overrun": False,
                }
                continue

            seg_extra = {
                k: v for k, v in explainer_extra_files.items() if k.startswith(f"styles/{slug}/")
            }
            input_sha = compute_segment_input_sha256(
                idx, seg, segments, aspect, fps, capture_poster,
                plan_path.name, project_files,
                {**seg_extra, f"core/{PHYSICAL_WORLD_MODULE}": physical_world},
            )
            cached = (
                None
                if args.no_segment_cache
                else _load_segment_checkpoint(ckpt_dir, idx, seg_id, input_sha, capture_poster)
            )
            if cached is not None:
                assembled_by_idx[idx] = cached
                reused_checkpoint_segments.append(seg_id)
                budget_row_by_idx[idx] = {
                    "seg_index": idx,
                    "seg_id": seg_id,
                    "duration_sec": dur_sec,
                    "attempt": cached["attempt"],
                    "idempotency_key": cached.get("idempotency_key") or f"{ep_id}:{seg_id}:attempt{cached['attempt']}",
                    "cached_checkpoint": True,
                    "reserve_gpu_sec": 0,
                    "reserve_usd": 0.0,
                    "elapsed_gpu_sec": 0.0,
                    "charge_usd": 0.0,
                    "overrun": False,
                }
                continue

            attempt = (
                int(args.attempt)
                if args.attempt is not None
                else _resolve_segment_attempt(ckpt_dir, idx, seg_id, input_sha, attempt_lock)
            )
            reserve_sec = compute_segment_reserve_sec(dur_sec, SEGMENT_TIMEOUT_SEC)
            idem_key = f"{ep_id}:{seg_id}:attempt{attempt}"
            to_launch.append({
                "idx": idx,
                "seg": seg,
                "seg_id": seg_id,
                "dur_sec": dur_sec,
                "capture_poster": capture_poster,
                "input_sha256": input_sha,
                "attempt": attempt,
                "reserve_sec": reserve_sec,
                "idempotency_key": idem_key,
                "action": f"m20:{ep_id}:{seg_id}:a{attempt}",
                "call_args": (idx, seg, aspect, fps, capture_poster, project_files, seg_extra),
            })

        modal_app_id = None
        charge_usd = 0.0
        total_gpu_sec = 0.0
        total_reserved_sec = sum(item["reserve_sec"] for item in to_launch)
        total_reserved_usd = sum(
            ((item["reserve_sec"] + guard.OVERHEAD_SEC) * guard.T4_MICRO_USD_PER_SEC) / guard.MICRO_USD
            for item in to_launch
        )

        if to_launch:
            modal_dir = str(MOVIE_LIFE_ROOT / "infra/modal")
            if modal_dir not in sys.path:
                sys.path.insert(0, modal_dir)
            import gpu_fallback as gpu_fb

            def _run_fallback_chain(chain: list[str], reason: str) -> list[dict]:
                nonlocal active_gpu_backend, total_reserved_sec, total_reserved_usd
                provider, fb_raw, evs = gpu_fb.render_segments_with_fallback(
                    ep_id=ep_id,
                    to_launch=to_launch,
                    project_files=project_files,
                    explainer_extra_files=explainer_extra_files,
                    prepare_render_core_fn=prepare_render_core,
                    chain=chain,
                    trigger_reason=reason,
                )
                active_gpu_backend = provider
                fallback_events.extend(evs)
                total_reserved_sec = 0
                total_reserved_usd = 0.0
                wrapped: list[dict] = []
                for row in fb_raw:
                    item = row["item"]
                    seg_id = item["seg_id"]
                    sr = row.get("sr") or {}
                    err_msg = row.get("error")
                    ckpt_mp4 = None
                    ckpt_poster = None
                    if not err_msg and sr.get("mp4_bytes"):
                        try:
                            ckpt_mp4, ckpt_poster = _save_segment_checkpoint(
                                ckpt_dir,
                                item["idx"],
                                seg_id,
                                sr,
                                input_sha256=item["input_sha256"],
                                capture_poster=item["capture_poster"],
                                attempt=item["attempt"],
                                idempotency_key=f"{item['idempotency_key']}:{provider}",
                                reserve_sec=0,
                            )
                            _update_segment_attempt_state(ckpt_dir, seg_id, settled=True, lock=attempt_lock)
                        except Exception as exc:
                            err_msg = str(exc)
                    wrapped.append({
                        "item": item,
                        "sr": sr,
                        "ckpt_mp4": ckpt_mp4,
                        "ckpt_poster": ckpt_poster,
                        "settlement": {
                            "charge_usd": 0.0,
                            "elapsed_gpu_sec": float(sr.get("elapsed") or 0.0),
                            "month_spent_usd": 0.0,
                            "warnings": [],
                            "overrun": False,
                        },
                        "error": err_msg,
                    })
                return wrapped

            if args.backend in ("lightning", "kaggle"):
                outcomes = _run_fallback_chain([args.backend], f"explicit --backend {args.backend}")
            else:
                specs = [
                    {
                        "seg_key": item["seg_id"],
                        "action": item["action"],
                        "idempotency_key": item["idempotency_key"],
                        "reserve_sec": item["reserve_sec"],
                    }
                    for item in to_launch
                ]
                try:
                    with coordinator.hold_calls_lock():
                        reservations = coordinator.reserve_batch(specs)
                        print(
                            f"[M-18 MODAL T4 PARALLEL] Atomically reserved {len(to_launch)}/{len(segments)} container(s) "
                            f"({total_reserved_sec}s GPU = ${total_reserved_usd:.4f}; {len(reused_checkpoint_segments)} cached) "
                            f"for {ep_id} ({total_dur:.2f}s, {aspect}, plan_sha={plan_sha256[:12]})...",
                            flush=True,
                        )

                        def render_one(item: dict) -> dict:
                            seg_id = item["seg_id"]
                            res_hold = reservations[seg_id]
                            try:
                                sr = remote_render_segment.remote(*item["call_args"])
                            except BaseException as exc:
                                _update_segment_attempt_state(
                                    ckpt_dir, seg_id, next_attempt=item["attempt"] + 1, settled=False, lock=attempt_lock
                                )
                                return {
                                    "item": item,
                                    "error": f"Modal remote exception on {seg_id}: {exc}",
                                    "settlement": None,
                                }

                            ckpt_mp4: Path | None = None
                            ckpt_poster: Path | None = None
                            save_err: str | None = None
                            if "error" not in sr and sr.get("mp4_bytes"):
                                try:
                                    ckpt_mp4, ckpt_poster = _save_segment_checkpoint(
                                        ckpt_dir,
                                        item["idx"],
                                        seg_id,
                                        sr,
                                        input_sha256=item["input_sha256"],
                                        capture_poster=item["capture_poster"],
                                        attempt=item["attempt"],
                                        idempotency_key=item["idempotency_key"],
                                        reserve_sec=item["reserve_sec"],
                                    )
                                except Exception as exc:
                                    save_err = str(exc)

                            settlement = None
                            if sr.get("elapsed") is not None:
                                settlement = coordinator.settle_one(res_hold, sr["elapsed"])

                            err_msg = sr.get("error") or save_err
                            if err_msg:
                                _update_segment_attempt_state(
                                    ckpt_dir, seg_id, next_attempt=item["attempt"] + 1, settled=False, lock=attempt_lock
                                )
                            else:
                                _update_segment_attempt_state(ckpt_dir, seg_id, settled=True, lock=attempt_lock)

                            print(
                                f"[M-20 RESULT] {seg_id} attempt={item['attempt']} reserve={item['reserve_sec']}s "
                                f"gpu_sec={float(sr.get('elapsed') or 0.0):.2f}s "
                                f"charge=${(settlement['charge_usd'] if settlement else 0.0):.4f} "
                                f"renderer={sr.get('renderer')} err={err_msg or ''}",
                                flush=True,
                            )
                            return {
                                "item": item,
                                "sr": sr,
                                "ckpt_mp4": ckpt_mp4,
                                "ckpt_poster": ckpt_poster,
                                "settlement": settlement,
                                "error": err_msg,
                            }

                        with modal.enable_output(), app.run():
                            with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(to_launch))) as pool:
                                futures = [pool.submit(render_one, item) for item in to_launch]
                                outcomes = [f.result() for f in futures]
                            modal_app_id = app.app_id
                except BaseException as exc:
                    if (
                        args.backend == "auto"
                        and not args.no_gpu_fallback
                        and gpu_fb.is_modal_fallback_trigger(exc, guard.BudgetError)
                    ):
                        reason = f"{type(exc).__name__}: {exc}"
                        print(f"[M-18 GPU FALLBACK] Modal unavailable ({reason}); switching to {args.fallback_order}...", flush=True)
                        outcomes = _run_fallback_chain(gpu_fb.parse_fallback_order(args.fallback_order), reason)
                    else:
                        raise

            failures: list[str] = []
            month_usd = 0.0
            for out in outcomes:
                item = out["item"]
                idx = item["idx"]
                st = out["settlement"]
                if st is not None:
                    charge_usd += st["charge_usd"]
                    total_gpu_sec += st["elapsed_gpu_sec"]
                    month_usd = st["month_spent_usd"]
                    budget_warnings.extend(st["warnings"])
                budget_row_by_idx[idx] = {
                    "seg_index": idx,
                    "seg_id": item["seg_id"],
                    "duration_sec": item["dur_sec"],
                    "attempt": item["attempt"],
                    "idempotency_key": item["idempotency_key"],
                    "cached_checkpoint": False,
                    "reserve_gpu_sec": item["reserve_sec"],
                    "reserve_usd": round(
                        ((item["reserve_sec"] + guard.OVERHEAD_SEC) * guard.T4_MICRO_USD_PER_SEC) / guard.MICRO_USD, 6
                    ),
                    "elapsed_gpu_sec": round(st["elapsed_gpu_sec"], 3) if st else None,
                    "charge_usd": round(st["charge_usd"], 6) if st else None,
                    "overrun": bool(st["overrun"]) if st else False,
                }
                if out["error"]:
                    failures.append(f"{item['seg_id']}: {out['error']}")
                else:
                    sr = out["sr"]
                    assembled_by_idx[idx] = {
                        "seg_index": idx,
                        "seg_id": item["seg_id"],
                        "mp4_path": out["ckpt_mp4"],
                        "mp4_sha256": sr["mp4_sha256"],
                        "poster_path": out["ckpt_poster"],
                        "poster_sha256": sr.get("poster_sha256"),
                        "renderer": sr.get("renderer"),
                        "webgl": sr.get("webgl") or {},
                        "versions": sr.get("versions") or {},
                        "log": sr.get("log", ""),
                        "cached_checkpoint": False,
                    }

            if failures:
                raise RuntimeError(
                    f"{len(failures)}/{len(segments)} segment(s) failed "
                    f"({len(assembled_by_idx)} valid segment checkpoint(s) preserved in {ckpt_dir}):\n"
                    + "\n".join(failures)
                )
            if month_usd == 0.0:
                try:
                    month_usd = coordinator.read_month_spent_usd()
                except Exception:
                    month_usd = 0.0
        else:
            print(
                f"[M-18 MODAL T4 PARALLEL] Reusing all {len(segments)} verified segment checkpoints from {ckpt_dir} "
                f"(0 new GPU containers launched).",
                flush=True,
            )
            try:
                month_usd = coordinator.read_month_spent_usd()
            except Exception:
                month_usd = 0.0

        seg_results = [assembled_by_idx[i] for i in range(len(segments))]
        segment_budget_rows = [budget_row_by_idx[i] for i in range(len(segments))]

        tmp_seg_dir = out_mp4_target.parent / "_seg_tmp"
        if tmp_seg_dir.exists():
            shutil.rmtree(tmp_seg_dir)
        tmp_seg_dir.mkdir(parents=True, exist_ok=True)
        seg_mp4_paths: list[Path] = []
        poster_sha = None
        for sr in seg_results:
            sp = Path(sr["mp4_path"])
            if sha256_file(sp) != sr["mp4_sha256"]:
                raise RuntimeError(f"SHA-256 mismatch on checkpointed segment {sr['seg_id']}!")
            seg_mp4_paths.append(sp)
            if sr.get("poster_path") and plan.get("outPoster"):
                poster_target = (plan_path.parent / plan["outPoster"]).resolve()
                poster_target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(sr["poster_path"], poster_target)
                poster_sha = sr.get("poster_sha256")

        concat_txt = tmp_seg_dir / "concat.txt"
        concat_txt.write_text(
            "\n".join(f"file '{str(p).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in seg_mp4_paths) + "\n",
            encoding="utf-8",
        )
        concat_silent = tmp_seg_dir / "concat_silent.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(concat_silent)],
            check=True,
        )
        audio_wav = (plan_path.parent / plan["masterAudioWav"]).resolve() if plan.get("masterAudioWav") else None
        tmp_mp4 = out_mp4_target.with_suffix(".mp4.part")
        if ass_path is not None:
            burn_locked_ass(
                concat_silent, audio_wav, ass_path, tmp_mp4,
                ass_sha256=subtitle_source["sha256"], fps=fps, duration=total_dur,
            )
        elif audio_wav and audio_wav.is_file():
            subprocess.run(
                [
                    "ffmpeg", "-y", "-i", str(concat_silent), "-i", str(audio_wav),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-af", "apad=pad_dur=0.15", "-t", f"{total_dur:.3f}",
                    "-movflags", "+faststart", "-f", "mp4", str(tmp_mp4),
                ],
                check=True,
            )
        else:
            shutil.copy2(concat_silent, tmp_mp4)
        tmp_mp4.replace(out_mp4_target)
        shutil.rmtree(tmp_seg_dir, ignore_errors=True)

        ebur = subprocess.run(
            ["ffmpeg", "-hide_banner", "-nostats", "-i", str(out_mp4_target), "-af", "ebur128=peak=true", "-f", "null", "-"],
            capture_output=True,
            text=True,
            check=True,
        ).stderr
        i_m = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", ebur)
        tp_m = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", ebur)
        first_sr = next(
            (sr for sr in seg_results if (sr.get("webgl") or {}).get("renderer")),
            next((sr for sr in seg_results if sr.get("renderer")), seg_results[0]),
        )
        result = {
            "mp4_sha256": sha256_file(out_mp4_target),
            "mp4_size_bytes": out_mp4_target.stat().st_size,
            "poster_sha256": poster_sha,
            "ebur128": {
                "integrated_lufs": float(i_m[-1]) if i_m else None,
                "true_peak_dbtp": float(tp_m[-1]) if tp_m else None,
            },
            "renderer": first_sr.get("renderer"),
            "versions": first_sr.get("versions") or {},
            "webgl": first_sr.get("webgl") or {},
            "app_id": modal_app_id,
            "elapsed": total_gpu_sec,
            "mix_log": "\n".join(sr.get("log", "").strip() for sr in seg_results),
            "render_mode": (
                f"modal_t4_parallel_{len(seg_results)}_containers"
                if active_gpu_backend == "modal"
                else f"{active_gpu_backend}_t4_fallback_{len(seg_results)}_segments"
            ),
        }
    else:
        attempt = int(args.attempt) if args.attempt is not None else 1
        reserve_sec = compute_segment_reserve_sec(total_dur, REMOTE_TIMEOUT_SEC)
        idem_key = f"{ep_id}:single:attempt{attempt}"
        total_reserved_sec = reserve_sec
        total_reserved_usd = ((reserve_sec + guard.OVERHEAD_SEC) * guard.T4_MICRO_USD_PER_SEC) / guard.MICRO_USD
        spec = {
            "seg_key": "single",
            "action": f"m20:{ep_id}:single:a{attempt}",
            "idempotency_key": idem_key,
            "reserve_sec": reserve_sec,
        }

        def submit_render():
            with modal.enable_output(), app.run():
                res = remote_render.remote(plan_path.name, project_files, explainer_extra_files)
                res["app_id"] = app.app_id
                return res

        modal_dir = str(MOVIE_LIFE_ROOT / "infra/modal")
        if modal_dir not in sys.path:
            sys.path.insert(0, modal_dir)
        import gpu_fallback as gpu_fb

        try:
            with coordinator.hold_calls_lock():
                reservations = coordinator.reserve_batch([spec])
                print(
                    f"[M-18 MODAL T4] Submitting {ep_id} ({plan.get('aspect')}, reserve={reserve_sec}s, "
                    f"plan_sha={plan_sha256[:12]}) via guarded ModalBudget...",
                    flush=True,
                )
                result = submit_render()
        except BaseException as exc:
            if args.backend == "auto" and not args.no_gpu_fallback and gpu_fb.is_modal_fallback_trigger(exc, guard.BudgetError):
                print(f"[M-18 GPU FALLBACK] Serial Modal unavailable ({exc}); rerouting to {args.fallback_order}...", flush=True)
                re_cmd = [
                    sys.executable, str(Path(__file__).resolve()), str(plan_path),
                    "--parallel-segments",
                    "--backend", gpu_fb.parse_fallback_order(args.fallback_order)[0],
                    "--fallback-order", args.fallback_order,
                ]
                if args.allow_flicker_warn:
                    re_cmd.append("--allow-flicker-warn")
                if args.no_segment_cache:
                    re_cmd.append("--no-segment-cache")
                subprocess.run(re_cmd, check=True)
                return
            raise
        with coordinator.hold_calls_lock():
            if "error" not in result and result.get("files"):
                mp4_payload = result["files"][result["mp4_name"]]
                tmp_mp4 = out_mp4_target.with_suffix(".mp4.part")
                tmp_mp4.write_bytes(mp4_payload)
                if sha256_file(tmp_mp4) != result["mp4_sha256"]:
                    raise RuntimeError("SHA-256 mismatch on downloaded Modal MP4!")
                tmp_mp4.replace(out_mp4_target)

                if result.get("poster_name") and plan.get("outPoster"):
                    poster_target = (plan_path.parent / plan["outPoster"]).resolve()
                    poster_target.parent.mkdir(parents=True, exist_ok=True)
                    poster_target.write_bytes(result["files"][result["poster_name"]])

            settlement = None
            if result.get("elapsed") is not None:
                settlement = coordinator.settle_one(reservations["single"], result["elapsed"])

        if settlement is not None:
            charge_usd = settlement["charge_usd"]
            month_usd = settlement["month_spent_usd"]
            budget_warnings.extend(settlement["warnings"])
            segment_budget_rows = [{
                "seg_index": 0,
                "seg_id": "single",
                "duration_sec": total_dur,
                "attempt": attempt,
                "idempotency_key": idem_key,
                "cached_checkpoint": False,
                "reserve_gpu_sec": reserve_sec,
                "reserve_usd": round(total_reserved_usd, 6),
                "elapsed_gpu_sec": round(settlement["elapsed_gpu_sec"], 3),
                "charge_usd": round(charge_usd, 6),
                "overrun": settlement["overrun"],
            }]
        else:
            charge_usd = 0.0
            month_usd = coordinator.read_month_spent_usd()

        if "error" in result:
            raise RuntimeError(result["error"])
        result["render_mode"] = "modal_t4_single_container"

    flicker_audit = audit_ab_flicker(out_mp4_target, segments, fps=int(plan.get("fps", 30)))
    if not flicker_audit["passed"] and not args.allow_flicker_warn:
        raise RuntimeError(
            f"FAIL-LOUD M-20 ANTI-FLICKER GATE: Adjacent-frame A-B-A-B color oscillation detected in {out_mp4_target}: "
            f"{flicker_audit}"
        )

    versions = {**(result.get("versions") or {}), **local_meta}
    budget_summary = {
        "cap_usd": round(budget.cap / guard.MICRO_USD, 2),
        "total_reserved_gpu_sec": total_reserved_sec,
        "total_reserved_usd": round(total_reserved_usd, 6),
        "total_elapsed_gpu_sec": round(float(result["elapsed"]), 3),
        "total_charge_usd": round(charge_usd, 6),
        "month_spent_usd": round(month_usd, 6),
        "reused_checkpoint_segments": reused_checkpoint_segments,
        "overrun_warnings": budget_warnings,
    }
    report = {
        "ep_id": ep_id,
        "channel": plan.get("channel"),
        "aspect": plan.get("aspect"),
        "fps": plan.get("fps", 30),
        "duration_sec": total_dur,
        "render_mode": result.get("render_mode"),
        "gpu_backend": active_gpu_backend,
        "fallback_events": fallback_events,
        "plan_sha256": plan_sha256,
        "physical_world_sha256": hashlib.sha256(physical_world).hexdigest(),
        "templates_mixed": [
            s.get("templateSlug") or f"cpp-3d-style-{(s.get('cpp3d') or {}).get('style', 'hook')}"
            for s in plan["segments"]
        ],
        "mp4_path": str(out_mp4_target),
        "mp4_sha256": result["mp4_sha256"],
        "mp4_size_bytes": result["mp4_size_bytes"],
        "poster_path": str(poster_target) if poster_target else None,
        "poster_sha256": result.get("poster_sha256"),
        "ebur128": result["ebur128"],
        "scene_contract_audit": scene_contract_audit,
        **({"subtitle_source": subtitle_source} if subtitle_source else {}),
        "flicker_audit": flicker_audit,
        "renderer": result.get("renderer") or result["webgl"].get("renderer"),
        "versions": versions,
        "webgl": result["webgl"],
        "modal_app_id": result.get("app_id"),
        "modal_remote_sec": round(result["elapsed"], 2),
        "wall_sec": round(time.monotonic() - wall_t0, 2),
        "estimated_usd": round(charge_usd, 6),
        "month_estimated_usd": round(month_usd, 6),
        "segment_budget": segment_budget_rows,
        "budget_summary": budget_summary,
        "budget_warnings": budget_warnings,
        "queued_at": queued_at,
        "ended_at": utc_now(),
        "mix_log": result.get("mix_log", ""),
    }
    rep_path = out_mp4_target.parent / "render_report.json"
    rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"[M-18 DONE] {out_mp4_target} | SHA-256={result['mp4_sha256']} | "
        f"LUFS={result['ebur128']} | flicker_pass={flicker_audit['passed']} (max_amp={flicker_audit['worst_ab_rgb_amp']}) | "
        f"renderer={report['renderer']} | Modal={result['elapsed']:.1f}s (${charge_usd:.4f})",
        flush=True,
    )


if __name__ == "__main__":
    main()
