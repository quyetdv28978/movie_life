#!/usr/bin/env python3
"""Push, monitor, and fetch outputs from a Kaggle GPU/CPU kernel job (0-cost 30h T4/week).

Usage:
  python3 infra/kaggle/run_kaggle_job.py \
    --username <kaggle_username> \
    --slug movie-life-render-smoke \
    --script infra/kaggle/smoke_nvenc.py \
    --gpu --internet --wait --out-dir /tmp/kaggle_out
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KAGGLE_BIN = os.environ.get("KAGGLE_BIN", "/opt/data/.venvs/cinematic-venv/bin/kaggle")
DEFAULT_TOKEN_FILE = Path("/opt/data/.kaggle/access_token")
DEFAULT_USERNAME_FILE = Path("/opt/data/.kaggle/username")


def _load_env() -> dict[str, str]:
    env = dict(os.environ)
    if not env.get("KAGGLE_API_TOKEN") and DEFAULT_TOKEN_FILE.is_file():
        env["KAGGLE_API_TOKEN"] = DEFAULT_TOKEN_FILE.read_text(encoding="utf-8").strip()
    if not env.get("KAGGLE_API_TOKEN"):
        raise SystemExit("Missing KAGGLE_API_TOKEN env var or /opt/data/.kaggle/access_token")
    return env


def _run(cmd: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, env=env, capture_output=True, text=True, check=False)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--username", default=os.environ.get("KAGGLE_USERNAME", ""), help="Kaggle username (handle)")
    ap.add_argument("--slug", required=True, help="Kernel slug (lowercase, hyphens)")
    ap.add_argument("--script", type=Path, required=True, help="Python script to execute on Kaggle")
    ap.add_argument("--title", default="", help="Optional kernel display title")
    ap.add_argument("--gpu", action="store_true", help="Enable NVIDIA T4 GPU accelerator")
    ap.add_argument("--internet", action="store_true", help="Enable internet access inside kernel")
    ap.add_argument("--wait", action="store_true", help="Poll until kernel completes or errors")
    ap.add_argument("--poll-sec", type=int, default=15)
    ap.add_argument("--timeout-sec", type=int, default=1800)
    ap.add_argument("--out-dir", type=Path, default=None, help="Download kernel outputs here when complete")
    args = ap.parse_args()

    if not args.username and DEFAULT_USERNAME_FILE.is_file():
        args.username = DEFAULT_USERNAME_FILE.read_text(encoding="utf-8").strip()
    if not args.username:
        raise SystemExit("Pass --username <kaggle_username>, set KAGGLE_USERNAME, or create /opt/data/.kaggle/username")
    if not args.script.is_file():
        raise SystemExit(f"Script not found: {args.script}")

    env = _load_env()
    kernel_id = f"{args.username.strip()}/{args.slug.strip()}"
    title = args.title.strip() or args.slug.replace("-", " ").title()

    with tempfile.TemporaryDirectory(prefix="kaggle_push_") as td:
        stage = Path(td)
        code_file = "main.py"
        shutil.copy2(args.script, stage / code_file)
        meta = {
            "id": kernel_id,
            "title": title,
            "code_file": code_file,
            "language": "python",
            "kernel_type": "script",
            "is_private": True,
            "enable_gpu": bool(args.gpu),
            "enable_tpu": False,
            "enable_internet": bool(args.internet),
            "dataset_sources": [],
            "competition_sources": [],
            "kernel_sources": [],
            "model_sources": [],
        }
        (stage / "kernel-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

        push = _run([KAGGLE_BIN, "kernels", "push", "-p", str(stage)], env)
        print(push.stdout.strip())
        combined = (push.stdout + "\n" + push.stderr).lower()
        if push.returncode != 0 or "kernel push error" in combined or "error:" in combined:
            script_bytes = (stage / code_file).stat().st_size if (stage / code_file).is_file() else -1
            print(
                f"[kaggle_push_diag] kernel_id={kernel_id} title={title!r} script_bytes={script_bytes}",
                file=sys.stderr,
            )
            if push.stderr.strip():
                print(push.stderr.strip(), file=sys.stderr)
            return push.returncode or 1

    if not args.wait:
        return 0

    t0 = time.monotonic()
    last_status = ""
    while time.monotonic() - t0 < args.timeout_sec:
        st = _run([KAGGLE_BIN, "kernels", "status", kernel_id], env)
        line = (st.stdout or st.stderr).strip()
        if line != last_status:
            print(f"[{int(time.monotonic() - t0)}s] {line}", flush=True)
            last_status = line
        low = line.lower()
        if "complete" in low:
            if args.out_dir is not None:
                args.out_dir.mkdir(parents=True, exist_ok=True)
                out = _run([KAGGLE_BIN, "kernels", "output", kernel_id, "-p", str(args.out_dir)], env)
                print(out.stdout.strip())
                if out.returncode != 0:
                    print(out.stderr.strip(), file=sys.stderr)
                    return out.returncode
            return 0
        if "error" in low or "cancel" in low:
            return 1
        time.sleep(max(5, args.poll_sec))

    print(f"Timed out waiting for {kernel_id} after {args.timeout_sec}s", file=sys.stderr)
    return 124


if __name__ == "__main__":
    sys.exit(main())
