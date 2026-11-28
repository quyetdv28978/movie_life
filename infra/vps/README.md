# B0b — VPS Isolation Scaffold (`movie_life`)

On-demand Docker isolation (`docker compose --profile job run --rm`), hard resource caps (`--cpus=2.5`, `--memory=4g`), `concurrency=1` via `flock`, `>= 14GB` disk guard, auto-cleanup of `work/<ep>/raw` and `temp`, and `rclone` offload to Drive/R2.

## Pre-installed on VPS (`/opt/data/.local/bin`)
- `yt-dlp`, `rclone`, `uv`, `python3.12`, `ffmpeg` (NO PyTorch/Whisper/ONNX on host)

## One-time setup on VPS host (outside `hermes` container)
1. Verify Docker + Compose plugin: `docker info && docker compose version`
2. Configure storage remote: `rclone config` (create `gdrive` or `r2`)
3. Create `.env` (`chmod 600`):
   ```bash
   GEMINI_API_KEY=...
   TMDB_API_KEY=...
   ```

## Example runs (VPS host)
```bash
# Dry-run lock + disk guard check
./run-job.sh --dry-run ep01 py312-job

# B1 TTS shootout (KorvaTTS / VieNeu v3 Turbo inside isolated container)
./run-job.sh b1_tts py312-job bash -lc "pip install -q onnxruntime huggingface_hub soundfile && python /repo/benchmarks/b1_tts_shootout.py --provider korva"

# B1b PhoWhisper STT benchmark (small -> medium -> large int8)
./run-job.sh b1b_stt py312-job bash -lc "pip install -q faster-whisper jiwer psutil && python /repo/benchmarks/b1b_phowhisper_stt.py --audio /repo/voices/edge-tts/sample_60s_hoaimy.mp3"

# Offload & clean
RCLONE_REMOTE=gdrive:movie_life/out ./sync-and-clean.sh ep01
```
