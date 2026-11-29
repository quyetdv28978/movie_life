"""Minimal gopipertts-compatible HTTP shim backed by local KorvaTTS.

Exposes:
- ``GET /api/voices``
- ``GET / POST /api/tts`` (query/form ``text``, ``voice``, ``speed``, ``outputFormat``)
- ``GET /health``

Intended to run inside the B0b Docker container (``py312-job``) where ``korvatts``
and ``ffmpeg`` are installed, so ``srt2speech --backend piper`` can synthesize
with KorvaTTS while keeping its sync/fit/manifest/mux engine.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

DEFAULT_VOICE = "khanh_vy"
SUPPORTED_VOICES = [
    {"key": "khanh_vy", "name": "khanh_vy"},
]


def _atempo_chain(factor: float) -> str:
    parts: list[str] = []
    f = factor
    while f > 2.0:
        parts.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        parts.append("atempo=0.5")
        f /= 0.5
    parts.append(f"atempo={f:.6f}")
    return ",".join(parts)


def make_handler(tts, lock: threading.Lock):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: object) -> None:
            return

        def _send_json(self, code: int, payload: object) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(200, {"status": "ok", "backend": "korvatts"})
                return
            if parsed.path == "/api/voices":
                self._send_json(200, SUPPORTED_VOICES)
                return
            if parsed.path == "/api/tts":
                params = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
                self._handle_tts(params)
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/tts":
                self._send_json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length).decode("utf-8") if length > 0 else ""
            params = {k: v[0] for k, v in parse_qs(parsed.query).items() if v}
            if raw:
                ctype = (self.headers.get("Content-Type") or "").lower()
                if "application/json" in ctype:
                    params.update({k: str(v) for k, v in json.loads(raw).items()})
                else:
                    params.update({k: v[0] for k, v in parse_qs(raw).items() if v})
            self._handle_tts(params)

        def _handle_tts(self, params: dict[str, str]) -> None:
            text = (params.get("text") or "").strip()
            if not text:
                self._send_json(400, {"error": "missing text"})
                return
            voice = params.get("voice") or DEFAULT_VOICE
            try:
                speed = float(params.get("speed") or "1.0")
            except ValueError:
                self._send_json(400, {"error": "invalid speed"})
                return
            speed = max(0.25, min(4.0, speed))

            with tempfile.TemporaryDirectory() as tmp:
                raw_wav = Path(tmp) / "raw.wav"
                out_wav = Path(tmp) / "out.wav"
                with lock:
                    wav, _ = tts.synthesize(text, voice=voice, lang="vi")
                    tts.save_audio(wav, str(raw_wav))
                if abs(speed - 1.0) > 1e-3:
                    subprocess.run(
                        [
                            "ffmpeg", "-y", "-i", str(raw_wav),
                            "-filter:a", _atempo_chain(speed),
                            str(out_wav),
                        ],
                        check=True,
                        capture_output=True,
                    )
                    data = out_wav.read_bytes()
                else:
                    data = raw_wav.read_bytes()

            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="KorvaTTS gopipertts-compatible HTTP shim")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    from korvatts import TTS  # type: ignore[import-not-found]

    tts = TTS()
    server = ThreadingHTTPServer((args.host, args.port), make_handler(tts, threading.Lock()))
    print(f"korva_gopiper_shim listening on http://{args.host}:{args.port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
