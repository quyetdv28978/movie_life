"""Capture real browser frames for the M-13 render(t) templates (#4511).

Serves the repo over a local HTTP server, screenshots each template with
headless Chromium at 5 time points (start / mid-beat / end + beat
transitions), verifies every PNG is 1920x1080 and non-blank, verifies
frames at different t differ, and verifies seek determinism by
screenshotting the same t twice and requiring identical SHA-256 bytes.

Usage:
    python3 templates/render_t/check_frames.py [--out DIR] [--keep-server]

Frames are written to --out (default /tmp/render_t_frames) and are NOT
committed; templates/render_t/TEST_EVIDENCE.md records the run table
(sha256, size, pixel stats) as committed evidence. Re-run to regenerate.
Stdlib + Pillow only; Chromium from ~/.cache/ms-playwright if present.
"""

from __future__ import annotations

import argparse
import hashlib
import http.server
import os
import socketserver
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TDIR = REPO_ROOT / "templates" / "render_t"
CHROME_CANDIDATES = [
    Path.home() / ".cache/ms-playwright/chromium-1255/chrome-linux64/chrome",
    Path.home() / ".cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell",
]
TIMES = [0.5, 11.0, 22.5, 33.0, 44.5]
TEMPLATES = ["telestrator", "sketchnote"]


def find_chrome() -> str:
    for c in CHROME_CANDIDATES:
        if c.is_file():
            return str(c)
    for name in ("chromium", "chromium-browser", "google-chrome"):
        for d in os.environ.get("PATH", "").split(os.pathsep):
            p = Path(d) / name
            if p.is_file():
                return str(p)
    raise FileNotFoundError("No Chromium binary found (checked ms-playwright cache + PATH)")


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def png_stats(p: Path) -> dict:
    from PIL import Image, ImageStat

    with Image.open(p) as im:
        assert im.size == (1920, 1080), f"{p}: unexpected size {im.size}"
        gray = im.convert("L")
        st = ImageStat.Stat(gray)
        return {"size": im.size, "mean": round(st.mean[0], 1), "stddev": round(st.stddev[0], 1)}


def screenshot(chrome: str, url: str, out: Path) -> None:
    cmd = [
        chrome, "--headless", "--disable-gpu", "--no-sandbox",
        "--hide-scrollbars", "--force-device-scale-factor=1",
        "--window-size=1920,1080", "--virtual-time-budget=8000",
        f"--screenshot={out}", url,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"screenshot failed for {url}\nstdout={r.stdout}\nstderr={r.stderr[-2000:]}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="/tmp/render_t_frames")
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    chrome = find_chrome()
    print(f"chrome: {chrome}")

    handler = partial(http.server.SimpleHTTPRequestHandler, directory=str(REPO_ROOT))
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        rows: list[dict] = []
        failures: list[str] = []
        for tpl in TEMPLATES:
            hashes: dict[float, str] = {}
            for t in TIMES:
                url = (f"http://127.0.0.1:{port}/templates/render_t/{tpl}.html"
                       f"?t={t}&fixture={tpl}_fixture.json")
                out = out_dir / f"{tpl}_t{t:04.1f}.png"
                try:
                    screenshot(chrome, url, out)
                    st = png_stats(out)
                    h = sha256_file(out)
                    hashes[t] = h
                    rows.append({"template": tpl, "t": t, "file": out.name,
                                 "sha256": h, "mean": st["mean"], "stddev": st["stddev"],
                                 "bytes": out.stat().st_size})
                    print(f"  {tpl} t={t:5.1f}  sha={h[:12]}  mean={st['mean']}  stddev={st['stddev']}  bytes={out.stat().st_size}")
                    if st["stddev"] < 10:
                        failures.append(f"{tpl} t={t}: frame looks blank (stddev {st['stddev']})")
                except Exception as e:  # noqa: BLE001
                    failures.append(f"{tpl} t={t}: {e}")
            # determinism: same t twice -> identical bytes
            t = 22.5
            url = (f"http://127.0.0.1:{port}/templates/render_t/{tpl}.html"
                   f"?t={t}&fixture={tpl}_fixture.json")
            again = out_dir / f"{tpl}_t{t:04.1f}_repeat.png"
            try:
                screenshot(chrome, url, again)
                h2 = sha256_file(again)
                same = h2 == hashes.get(t)
                print(f"  {tpl} determinism t={t}: repeat sha={h2[:12]} identical={same}")
                rows.append({"template": tpl, "t": t, "file": again.name,
                             "sha256": h2, "mean": None, "stddev": None,
                             "bytes": again.stat().st_size, "repeat": True})
                if not same:
                    failures.append(f"{tpl}: seek render({t}) not deterministic (hash differs on repeat)")
            except Exception as e:  # noqa: BLE001
                failures.append(f"{tpl} repeat t={t}: {e}")
            # frames at different t must differ
            distinct = len(set(hashes.values()))
            if len(hashes) == len(TIMES) and distinct < len(TIMES):
                failures.append(f"{tpl}: only {distinct}/{len(TIMES)} distinct frames")
        httpd.shutdown()

    evidence = TDIR / "TEST_EVIDENCE.md"
    lines = [
        "# TEST_EVIDENCE — render(t) templates telestrator + sketchnote (#4511)",
        "",
        "Chụp frame thật bằng Chromium headless 1920x1080 qua",
        "`templates/render_t/check_frames.py` (local HTTP server + `?t=` +",
        "`?fixture=`). Frame PNG không commit; chạy lại script để tái tạo.",
        "",
        "| template | t (s) | file | sha256 (12 ký tự đầu) | mean | stddev | bytes |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        lines.append(f"| {r['template']} | {r['t']} | {r['file']} | `{r['sha256'][:12]}` | "
                     f"{r['mean']} | {r['stddev']} | {r['bytes']} |")
    lines += [
        "",
        "Kiểm tra trong script: mỗi frame 1920x1080 và không trống (stddev >= 10),",
        "5 mốc t cho ra 5 frame khác nhau, chụp lại t=22.5 cho byte giống hệt",
        "(seek deterministic).",
        "",
        "## Đã test / chưa test",
        "",
        "- ĐÃ TEST: schema fixture + word_timestamps khớp narration, cổng tốc độ",
        "  đọc (required_reading_seconds), SFX render WAV thật 48kHz stereo,",
        "  kiểm tra tĩnh HTML (không Date.now/Math.random/URL ngoài), chụp 5 frame",
        "  mỗi template + kiểm seek lặp lại giống hệt (xem bảng trên).",
        "- CHƯA TEST (thuộc AGY/techlead sau PR qua QA): render MP4 30-60s bằng",
        "  giọng thật (ZeroTTS tiendat / KorvaTTS huu_dat) + qc_video ĐẠT + Drive",
        "  Preview; builder không đăng YouTube. Chưa kiểm bằng mắt người trên",
        "  màn hình thật ngoài Chromium headless (font Be Vietnam Pro có thể",
        "  fallback sang DejaVu Sans nếu máy render chưa cài font).",
        "",
    ]
    evidence.write_text("\n".join(lines), encoding="utf-8")
    print(f"evidence: {evidence}")
    if failures:
        print("FAILURES:")
        for f in failures:
            print(" -", f)
        return 1
    print("ALL FRAME CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
