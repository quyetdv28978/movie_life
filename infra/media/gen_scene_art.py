#!/usr/bin/env python3
"""Unified Scene Art & Sharp Archival Generator for movie_life (v3.37 — callable by editor & agy).

Backends:
  --backend real    : High-res Wikimedia Commons CC0/CC archival photo (>=1200px) framed cleanly
                      into a sharp 9:16 (or 16:9) documentary plate (blurred dark backdrop + crisp
                      uncropped foreground photo + unsharp mask) so landscape archival photos NEVER blur!
  --backend editor  : Pollinations FLUX (0đ, 0 GPU) with automatic fallback to Kaggle T4 SDXL-Turbo on HTTP 402/429.
  --backend hybrid  : Tries --backend real (when --wiki-query is given), falls back to --backend editor.
  --backend gpu     : Open-source SDXL-Turbo on Kaggle T4 (30h/week free Google GPU).
  --backend gemini  : Google Gemini Image API (requires billed GOOGLE_API_KEY).
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

ENV_FILES = [pathlib.Path("/opt/data/.env"), pathlib.Path("/opt/muse-hub/.env")]
KAGGLE_HOST_CLI = "/opt/data/workspace/movie_life/infra/kaggle/kaggle_host_cli.sh"
KAGGLE_RUNNER = "/opt/data/workspace/movie_life/infra/kaggle/run_kaggle_job.py"
FFMPEG = shutil.which("ffmpeg") or "/usr/local/bin/ffmpeg"
UA_DOC = "MeldTrayDocBot/1.0 (mailto:support@meldtray.com)"


def load_env_key(key: str) -> str:
    if os.environ.get(key):
        return os.environ[key].strip()
    for p in ENV_FILES:
        if not p.exists():
            continue
        for line in p.read_text(errors="ignore").splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def aspect_wh(aspect: str) -> tuple[int, int]:
    if aspect == "16:9":
        return (1344, 768)
    if aspect == "1:1":
        return (1024, 1024)
    return (768, 1344)


def compose_sharp_docu_plate(src_img: pathlib.Path, out_path: pathlib.Path, aspect: str = "9:16") -> None:
    """Frame a landscape/square archival photo into a razor-sharp 1080x1920 (or 1920x1080) plate
    without destructive 3x vertical upscaling:
      - Background: cover-scaled + Gaussian blurred + darkened (cinematic atmosphere)
      - Foreground: full-res original photo fitted cleanly inside 960x1100 (or 1760x960) with subtle
        1px border + light unsharp sharpening so every detail stays crisp!
    """
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if aspect == "9:16":
        W, H, FW, FH, Y_OFF = 1080, 1920, 980, 1060, 290
    else:
        W, H, FW, FH, Y_OFF = 1920, 1080, 1760, 940, 70

    fc = (
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"gblur=sigma=28,eq=brightness=-0.22:saturation=0.75[bg];"
        f"[0:v]scale={FW}:{FH}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"unsharp=5:5:0.85:5:5:0.0,pad=iw+6:ih+6:3:3:color=white@0.28[fg];"
        f"[bg][fg]overlay=(W-w)/2:{Y_OFF},format=yuvj420p"
    )
    subprocess.check_call([
        FFMPEG, "-y", "-v", "error", "-i", str(src_img),
        "-filter_complex", fc, "-frames:v", "1", "-q:v", "2", str(out_path),
    ])


def gen_real_wikimedia(query: str, out_path: pathlib.Path, aspect: str = "9:16", min_width: int = 1200) -> str:
    url = (
        "https://commons.wikimedia.org/w/api.php?action=query&list=search"
        "&srnamespace=6&srlimit=12&format=json&srsearch=" + urllib.parse.quote(query)
    )
    req = urllib.request.Request(url, headers={"User-Agent": UA_DOC})
    data = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    candidates = []
    for item in (data.get("query") or {}).get("search", []):
        title = item.get("title") or ""
        low = title.lower()
        if not low.endswith((".jpg", ".jpeg", ".png")) or any(b in low for b in ("banner", "icon", "logo", "flag_of", "coat_of_arms", "seal_of")):
            continue
        iu = (
            "https://commons.wikimedia.org/w/api.php?action=query&titles="
            + urllib.parse.quote(title)
            + "&prop=imageinfo&iiprop=url|size|mime|extmetadata&iiurlwidth=2000&format=json"
        )
        d2 = json.loads(urllib.request.urlopen(urllib.request.Request(iu, headers={"User-Agent": UA_DOC}), timeout=20).read().decode("utf-8"))
        pg = next(iter((d2.get("query") or {}).get("pages", {}).values()))
        ii = (pg.get("imageinfo") or [{}])[0]
        w = int(ii.get("width") or 0)
        h = int(ii.get("height") or 0)
        if w < min_width or h < 600:
            continue
        # Prefer sharper, larger photos (and avoid extreme ultra-wide panoramic banners > 2.6:1)
        if w / max(1, h) > 2.5:
            continue
        img_url = ii.get("thumburl") if w > 2400 and ii.get("thumburl") else ii.get("url")
        if img_url:
            meta = ii.get("extmetadata") or {}
            lic = (meta.get("LicenseShortName") or {}).get("value", "Wikimedia Commons")
            author = (meta.get("Artist") or {}).get("value", "")
            candidates.append((w * h, title, img_url, w, h, lic, author))

    if not candidates:
        raise RuntimeError(f"No high-res (>={min_width}px) Wikimedia photo found for query={query!r}")

    candidates.sort(reverse=True)
    _, title, img_url, w, h, lic, author = candidates[0]
    raw = urllib.request.urlopen(urllib.request.Request(img_url, headers={"User-Agent": UA_DOC}), timeout=30).read()
    with tempfile.TemporaryDirectory(prefix="wiki_plate_") as td:
        raw_p = pathlib.Path(td) / "raw.jpg"
        raw_p.write_bytes(raw)
        compose_sharp_docu_plate(raw_p, out_path, aspect=aspect)

    # Save TASL provenance sidecar next to image
    prov_p = out_path.with_suffix(".provenance.json")
    prov_p.write_text(json.dumps({
        "source": "Wikimedia Commons",
        "title": title,
        "url": img_url,
        "orig_size": f"{w}x{h}",
        "license": lic,
        "framed_anti_blur": True,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return f"real_wikimedia:{title} ({w}x{h} -> sharp plate {out_path.stat().st_size}B)"


def gen_gpu_kaggle(prompt: str, out_path: pathlib.Path, aspect: str = "9:16", seed: int = 42) -> str:
    sw, sh = (1024, 576) if aspect == "16:9" else ((768, 768) if aspect == "1:1" else (576, 1024))
    slug = f"movie-life-art-{abs(hash((prompt, seed))) % 900000 + 100000}"
    with tempfile.TemporaryDirectory(prefix="kaggle_art_") as td:
        td_p = pathlib.Path(td)
        script = td_p / "gen.py"
        out_dir = td_p / "out"
        out_dir.mkdir()
        script.write_text(
            "import subprocess, sys\n"
            "try:\n"
            "    import diffusers, transformers, accelerate, safetensors\n"
            "except ImportError:\n"
            "    subprocess.check_call([sys.executable, '-m', 'pip', 'install', '-q', 'diffusers', 'transformers', 'accelerate', 'safetensors'])\n"
            "import torch\n"
            "from diffusers import AutoPipelineForText2Image\n"
            "dev = 'cuda' if torch.cuda.is_available() else 'cpu'\n"
            "dt = torch.float16 if dev == 'cuda' else torch.float32\n"
            "pipe = AutoPipelineForText2Image.from_pretrained('stabilityai/sdxl-turbo', torch_dtype=dt, variant='fp16' if dev=='cuda' else None).to(dev)\n"
            f"im = pipe(prompt={prompt!r}, num_inference_steps=4, guidance_scale=0.0, width={sw}, height={sh}, generator=torch.Generator(dev).manual_seed({int(seed)})).images[0]\n"
            "im.save('art.png', format='PNG')\n",
            encoding="utf-8",
        )
        env = dict(os.environ)
        env["KAGGLE_BIN"] = KAGGLE_HOST_CLI
        proc = subprocess.run(
            ["python3", KAGGLE_RUNNER, "--slug", slug, "--script", str(script), "--gpu", "--internet", "--wait", "--out-dir", str(out_dir)],
            env=env, capture_output=True, text=True, timeout=420,
        )
        art = out_dir / "art.png"
        if proc.returncode != 0 or not art.exists():
            raise RuntimeError(f"Kaggle T4 SDXL-Turbo failed: {proc.stderr[-300:] or proc.stdout[-300:]}")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(art.read_bytes())
        return f"gpu_kaggle:sdxl-turbo ({out_path.stat().st_size}B)"


def gen_editor_pollinations(prompt: str, out_path: pathlib.Path, aspect: str = "9:16", seed: int = 42, fallback_gpu: bool = True) -> str:
    w, h = aspect_wh(aspect)
    q = urllib.parse.quote(prompt, safe="")
    last_err = None
    for model in ("flux", "turbo"):
        url = f"https://image.pollinations.ai/prompt/{q}?model={model}&width={w}&height={h}&seed={seed}&nologo=true&enhance=false"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 MeldTrayEditor/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=75) as r:
                raw = r.read()
            if len(raw) >= 15000:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(raw)
                return f"editor_pollinations:{model} ({len(raw)}B)"
            last_err = f"{model}: tiny image ({len(raw)}B)"
        except Exception as e:
            last_err = f"{model}: {e}"
            time.sleep(4)
    if fallback_gpu:
        return gen_gpu_kaggle(prompt, out_path, aspect=aspect, seed=seed)
    raise RuntimeError(f"Pollinations failed: {last_err}")


def gen_gemini(prompt: str, out_path: pathlib.Path, aspect: str = "9:16", model: str = "") -> str:
    api_key = load_env_key("GOOGLE_API_KEY") or load_env_key("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GOOGLE_API_KEY/GEMINI_API_KEY")
    models = [model] if model else ["gemini-3.1-flash-image", "gemini-2.5-flash-image"]
    last_err = None
    for m in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": aspect}},
        }
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                data = json.loads(r.read().decode("utf-8"))
            for cand in data.get("candidates") or []:
                for part in (cand.get("content") or {}).get("parts") or []:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        raw = base64.b64decode(inline["data"])
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_bytes(raw)
                        return f"gemini:{m} ({len(raw)}B)"
            last_err = f"{m}: no image part"
        except Exception as e:
            last_err = f"{m}: {e}"
    raise RuntimeError(f"Gemini image failed: {last_err}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=["hybrid", "real", "editor", "gpu", "gemini"], default="hybrid")
    ap.add_argument("--prompt", default="")
    ap.add_argument("--wiki-query", default="", help="Wikimedia Commons query for real-event archival photos")
    ap.add_argument("--out", required=True)
    ap.add_argument("--aspect", default="9:16", choices=["9:16", "16:9", "1:1"])
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--min-width", type=int, default=1200)
    ap.add_argument("--no-gpu-fallback", action="store_true")
    args = ap.parse_args()

    out_path = pathlib.Path(args.out)
    if args.backend == "real":
        info = gen_real_wikimedia(args.wiki_query or args.prompt, out_path, args.aspect, args.min_width)
    elif args.backend == "hybrid":
        if args.wiki_query:
            try:
                info = gen_real_wikimedia(args.wiki_query, out_path, args.aspect, args.min_width)
            except Exception as e:
                print(f"[hybrid] real archival miss ({e}); falling back to editor AI art...", file=sys.stderr)
                info = gen_editor_pollinations(args.prompt, out_path, args.aspect, args.seed, not args.no_gpu_fallback)
        else:
            info = gen_editor_pollinations(args.prompt, out_path, args.aspect, args.seed, not args.no_gpu_fallback)
    elif args.backend == "editor":
        info = gen_editor_pollinations(args.prompt, out_path, args.aspect, args.seed, not args.no_gpu_fallback)
    elif args.backend == "gpu":
        info = gen_gpu_kaggle(args.prompt, out_path, args.aspect, args.seed)
    else:
        info = gen_gemini(args.prompt, out_path, args.aspect)
    print(f"OK {info} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
