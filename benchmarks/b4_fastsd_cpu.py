#!/usr/bin/env python3
"""B4 Visual Trial: FastSD CPU (OpenVINO SDXS-512 / LCM) benchmark client.

Calls a locally running FastSD CPU B0b Docker container over HTTP to render
movie-review illustration images (512x512, optional EDSR 2x upscale) and
records latency and output size. Keeps heavy OpenVINO/diffusers deps strictly
inside Docker (never installed on VPS host).
"""

from __future__ import annotations

import argparse
import base64
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

SAMPLE_PROMPTS = [
    "minimalist dark cinema poster, spinning metallic top on wooden table, moody blue amber lighting, clean illustration",
    "dramatic stylized movie review background, rainy neon city street at night, cinematic atmosphere, no text",
]

DEFAULT_MODEL_ID = "IDKiro/sdxs-512-dreamshaper"
BANNED_MODELS = frozenset({"IDKiro/sdxs-512-0.9"})

LICENSE_AUDIT = {
    "tool_repo": "rupeshs/fastsdcpu",
    "tool_license": "MIT",
    "recommended_model": DEFAULT_MODEL_ID,
    "recommended_model_license": "OpenRAIL++ (Teacher DM = dreamshaper-8-lcm, Offline DM = dreamshaper-8; community build recommended by author)",
    "avoid_for_monetized": "IDKiro/sdxs-512-0.9 (BANNED for monetized video: Teacher DM = stabilityai/sd-turbo, Stability AI Non-Commercial Research License)",
}


def run_fastsd_trial(
    api_url: str,
    out_dir: Path,
    model_id: str = DEFAULT_MODEL_ID,
    steps: int = 1,
    width: int = 512,
    height: int = 512,
) -> dict[str, object]:
    if model_id in BANNED_MODELS:
        raise ValueError(f"Model {model_id!r} is banned for monetized video (SD Turbo Non-Commercial Research License). Use {DEFAULT_MODEL_ID!r}.")
    out_dir.mkdir(parents=True, exist_ok=True)
    items: list[dict[str, object]] = []
    for idx, prompt in enumerate(SAMPLE_PROMPTS, start=1):
        payload = json.dumps(
            {
                "prompt": prompt,
                "lcm_model_id": model_id,
                "inference_steps": steps,
                "image_width": width,
                "image_height": height,
                "guidance_scale": 0.0 if steps == 1 else 1.0,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{api_url.rstrip('/')}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        t0 = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {
                "tool": "fastsdcpu",
                "status": "requires_docker_openvino_container",
                "error": str(exc),
                "instructions": (
                    "Start FastSD CPU inside B0b Docker on VPS host: "
                    "./infra/vps/run-job.sh b4_fastsd fastsdcpu ... then re-run benchmarks/b4_fastsd_cpu.py"
                ),
                **LICENSE_AUDIT,
            }

        elapsed = round(time.monotonic() - t0, 2)
        images = data.get("images") or []
        saved = None
        size_bytes = 0
        if images:
            raw = base64.b64decode(images[0].split(",")[-1])
            img_path = out_dir / f"sample_{idx}_{width}x{height}.png"
            img_path.write_bytes(raw)
            saved = str(img_path)
            size_bytes = len(raw)

        items.append(
            {
                "index": idx,
                "prompt": prompt,
                "latency_sec": elapsed,
                "file": saved,
                "bytes": size_bytes,
            }
        )

    return {
        "tool": "fastsdcpu",
        "status": "ok",
        "api_url": api_url,
        "model_id": model_id,
        "steps": steps,
        "resolution": f"{width}x{height}",
        "results": items,
        **LICENSE_AUDIT,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="B4 FastSD CPU benchmark client")
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--model-id", default=DEFAULT_MODEL_ID)
    parser.add_argument("--out-dir", type=Path, default=Path("infra/vps/out/fastsd_trial"))
    parser.add_argument("--steps", type=int, default=1)
    parser.add_argument("--report", type=Path, default=Path("benchmarks/b4_fastsd_cpu_report.json"))
    args = parser.parse_args()

    result = run_fastsd_trial(args.api_url, args.out_dir, model_id=args.model_id, steps=args.steps)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
