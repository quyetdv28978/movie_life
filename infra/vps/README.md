# B0b — VPS Isolation Scaffold (`movie_life`)

On-demand Docker isolation (`docker compose --profile job run --rm`), hard resource caps (`--cpus=2.5`, `--memory=4g`), `concurrency=1` via `flock`, `>= 14GB` disk guard, auto-cleanup of `work/<ep>/raw` and `temp`, and `rclone` offload to Drive/R2.

## Pre-installed on VPS (`/opt/data/.local/bin`)
- `yt-dlp`, `rclone`, `uv`, `python3.12`, `ffmpeg` (NO PyTorch/Whisper/ONNX on host)

## One-time setup on VPS host
1. Verify Docker + Compose plugin: `docker info && docker compose version`
2. Configure storage remote (`infra/vps/rclone.conf`, `chmod 600`, gitignored): `rclone config` (create `gdrive` or `r2`)
3. Create `.env` (`chmod 600`, gitignored):
   ```bash
   RCLONE_REMOTE=gdrive:movie_life/out
   RCLONE_CONFIG=/opt/data/workspace/movie_life/infra/vps/rclone.conf
   # Optional: TMDB_API_KEY=... (GEMINI_API_KEY is NOT required under #425/#427 zero-Gemini architecture)
   ```

## Example runs (VPS host)
```bash
# Dry-run lock + disk guard check
./run-job.sh --dry-run ep01 py312-job

# B1 TTS shootout (KorvaTTS / VieNeu v3 Turbo / ZeroTTS inside isolated container)
./run-job.sh b1_korva py312-job bash -lc "pip install -q korvatts && python /repo/benchmarks/b1_tts_shootout.py --provider korva --voices-dir /repo/voices"
./run-job.sh b1_vieneu py312-job bash -lc "pip install -q vieneu==3.7.1 && python /repo/benchmarks/b1_tts_shootout.py --provider vieneu --voices-dir /repo/voices"
./run-job.sh b1_zerotts py312-job bash -lc "pip install -q zerotts && python /repo/benchmarks/b1_tts_shootout.py --provider zerotts --voice maichi --voices-dir /repo/voices"

# B1b PhoWhisper STT benchmark (small -> medium -> large int8)
./run-job.sh b1b_stt py312-job bash -lc "pip install -q faster-whisper jiwer psutil && python /repo/benchmarks/b1b_phowhisper_stt.py --audio /repo/voices/edge-tts/sample_60s_hoaimy.mp3"

# B4 CPU Visuals: still-motion (pure CPU + ffmpeg, no Docker required) & FastSD CPU (OpenVINO in Docker)
# NOTE (3-party decision): Do NOT install or retry HyperFrames on this non-GPU VPS (14.8x-39.5x real-time, WebGL software fallback, 3.22 GB image). Keep render.py + still-motion B4.
uv run --python 3.12 --with still-motion python ../../benchmarks/b4_still_motion.py
./run-job.sh b4_fastsd fastsdcpu bash -lc "apt-get update -qq && apt-get install -y -qq git && git clone --depth 1 https://github.com/rupeshs/fastsdcpu.git /tmp/fastsd && cd /tmp/fastsd && pip install -q -r requirements.txt && python src/app.py --api"

# Offload & clean
RCLONE_REMOTE=gdrive:movie_life/out ./sync-and-clean.sh ep01
```
