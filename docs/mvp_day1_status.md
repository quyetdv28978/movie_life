# MVP Day 1 — Build & Measurement Report (`movie_life`)

## 1. Completed & Verified
| Stage | Status | Measured Result / Artifacts |
|---|---|---|
| **B0b** VPS Isolation | Done (scaffold verified) | `infra/vps/` (`docker-compose.yml`, `run-job.sh`, `sync-and-clean.sh`): `--cpus=2.5`, `mem_limit=4g`, `concurrency=1` (`flock`), `>=14GB` disk guard (`43GB` free verified via `--dry-run`), auto-cleanup, `rclone` offload. Tools on VPS: `yt-dlp 2026.11.23`, `rclone v1.76.0`, `uv 0.13.5`, `python3.12.15`, `ffmpeg`. Zero PyTorch/Whisper/ONNX on host. |
| **B1** TTS Shootout (Baseline) | Edge-TTS done; Korva/VieNeu ready for Docker host | Rendered 60s Vietnamese review script (with English movie/person names *Inception*, *Christopher Nolan*, *Dom Cobb*, *Leonardo DiCaprio*, *Hans Zimmer*) -> `voices/edge-tts/sample_60s_hoaimy.mp3` (**59.69s**, synth **71.83s**, RTF **1.203**, 350 KB) & `sample_60s_namminh.mp3` (**59.86s**, synth **57.01s**, RTF **0.952**, 351 KB). License verified: KorvaTTS (`dogenthq/KorvaTTS`) = **Apache-2.0**, VieNeu v3 Turbo (`pnnbao-ump/VieNeu-TTS-v3-Turbo`) = **Apache-2.0** (v4 proprietary), Edge-TTS = unofficial/non-commercial baseline only. |
| **B1c** Fact-Check | Wikipedia + Wikidata live PASS; TMDB needs key | 5/5 movies (*Inception*, *Parasite*, *Interstellar*, *The Shawshank Redemption*, *Spirited Away*) resolved QID + IMDb + TMDB IDs + English extracts; 4/5 have `label_vi` on Wikidata (`The Shawshank Redemption` missing `vi`). Full output in `benchmarks/b1c_factcheck_report.json`. |
| **B2b** `MN_TTS_PROVIDER` check | Research verified + wrapper built | `zcbacxc/movie-narrator` (AGPL-3.0, **not forked**) supports `MN_TTS_PROVIDER` (`edge`, `openai`, `mimo` + plugin). Wrapper `src/movie_life/tools/movie_narrator.py` supports plugging KorvaTTS/VieNeu via `MN_TTS_PROVIDER=openai` + local OpenAI-compatible `/v1/audio/speech` shim without touching AGPL source. |
| **Item 7** Thin Repo Layer | Done & 4/4 unit tests PASS | `src/movie_life/` (SQLite FIFO `JobQueue`, `EpisodeOrchestrator` with per-stage artifacts + JSONL logs, `factcheck.py`, `tools/movie_narrator.py`), `prompts/`, `templates/` (stickman, `.ass` subtitles, thumbnail, audio bed), `docs/` (publish checklist, post-publish metrics tracker), `tests/test_mvp.py`. |

## 2. Blocked Items & What Is Needed
1. **Docker Daemon on VPS Host (`/var/run/docker.sock` not mounted inside `hermes` container):**
   - Blocks live execution of **B1 (KorvaTTS, VieNeu v3 Turbo ONNX CPU)**, **B1b (PhoWhisper small/medium/large int8)**, **B2a/B2b (`movie-narrator` container)**, and **B3 (PeakCut vs MoneyPrinterTurbo)**.
   - Unblock: run the commands in `infra/vps/README.md` directly on the VPS host (outside `hermes`), or mount Docker runner access.
2. **`GEMINI_API_KEY` not accessible from VPS:**
   - Repo `git@github.com:quyetdv28978/movie_life.git` was completely empty on clone (key is likely stored as a GitHub Actions Secret, which cannot be read from VPS).
   - Unblock: place `GEMINI_API_KEY` in `infra/vps/.env` (`chmod 600`) on VPS host.
3. **`TMDB_API_KEY` not set:**
   - Blocks live `/3/movie/{id}?language=vi-VN` 5-movie check in B1c (currently defaults safely to `en-US + LLM translate/summarize`).
   - Unblock: add `TMDB_API_KEY` to `infra/vps/.env` and re-run `benchmarks/b1c_factcheck_probe.py`.
4. **`rclone` remote not configured (`rclone listremotes` empty):**
   - Unblock: run `rclone config` once on VPS host to create `gdrive` or `r2`.
5. **Source movie clip for official B2/B3 video:**
   - `benchmarks/b3_shorts_compare.py --make-test-clip` generates a clean synthetic clip for pipeline smoke-testing; Quyet needs to supply real source footage for official transformative review videos.

## 3. Supplement Trial (`#384`) — 3 New Candidates + STT Note
| Candidate | Status | Measured Result / License & Blocker |
|---|---|---|
| **still-motion** (`v0.1.2`, MIT, pure CPU + `ffmpeg`) | **LIVE PASS** (with VPS tuning note) | Rendered 5s `1920x1080@30fps` H.264 Ken Burns clip (`ease-in-out`) on 4 vCPU VPS: default (`temp_scale_factor=4`, `preset=medium`) took **52.99s**, peak RSS **789.7 MB** (1.32 MB MP4) — **does NOT meet author's `<4s` claim** (8K internal `zoompan` bottleneck). Tuned (`temp_scale_factor=2`, `preset=veryfast`) dropped to **16.41s**, peak RSS **422.5 MB** (1.08 MB MP4) — 3.2x faster and practical for VPS (~3.3 min for 12×5s clips). Report: `benchmarks/b4_still_motion_report.json`. |
| **ZeroTTS** (`v0.1.5`, MIT code+weights; MOSS codec Apache-2.0) | **Ready for B0b Docker host** (blocked on host Docker daemon) | Integrated as `--provider zerotts` (default voice `maichi`) in `benchmarks/b1_tts_shootout.py` + `infra/vps/README.md`. Depends on `onnxruntime>=1.17.0` + ~900 MB fp32 weights; per B0b isolation rule (no ONNX on host), runs inside `py312-job` container once host Docker is verified (`#387`), saving `voices/zerotts/sample_60s_maichi.wav`. Voice cloning encoder is not public (8 presets only). |
| **FastSD CPU** (`rupeshs/fastsdcpu`, MIT, OpenVINO) | **Ready for B0b Docker host** (blocked on host Docker daemon) | Added `fastsdcpu` on-demand service (`--cpus=2.5`, `mem_limit=4g`) in `infra/vps/docker-compose.yml` + benchmark client `benchmarks/b4_fastsd_cpu.py`. **License finding (verified on HF model cards):** `IDKiro/sdxs-512-0.9` is OpenRAIL++ but distilled from `stabilityai/sd-turbo` (**Non-Commercial Research License** — do NOT use for monetized YouTube); use `IDKiro/sdxs-512-dreamshaper` (OpenRAIL++, distilled from `Lykon/dreamshaper-8-lcm` OpenRAIL-M) instead, and verify model card before monetization. |
| **Cabin-asr-vi-zipformer-offline-r3** (Apache-2.0, int8 79.3 MB) | **Note only (NO trial now)** | Recorded as lightweight CPU STT fallback only (RTF ~0.02), but outputs UPPERCASE without punctuation and spells out numbers (needs subtitle post-processing) and trails PhoWhisper-large on standard speech. **PhoWhisper remains primary B1b pick**; only benchmark Cabin-ASR if STT becomes a real bottleneck. |
