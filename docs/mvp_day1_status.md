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
| **still-motion** (`v0.1.2`, MIT, pure CPU + `ffmpeg`) | **LIVE PASS** (VPS default tuned) | Rendered 5s `1920x1080@30fps` H.264 Ken Burns clip (`ease-in-out`) on 4 vCPU VPS: upstream default (`temp_scale_factor=4`, `preset=medium`) took **52.99s**, peak RSS **789.7 MB** (1.32 MB MP4) — **author's `<4s` claim does NOT hold on 4 vCPU VPS** (verified on PyPI; 8K internal `zoompan` bottleneck). **VPS default in `benchmarks/b4_still_motion.py` is now locked to `temp_scale_factor=2`, `preset=veryfast`** (**16.41s/clip 5s**, peak RSS **422.5 MB**, 1.08 MB MP4 — 3.2x faster, ~3.3 min for 12×5s clips). Report: `benchmarks/b4_still_motion_report.json`. |
| **ZeroTTS** (`v0.1.5`, MIT code+weights; MOSS codec Apache-2.0) | **Ready for B0b Docker host** (blocked on host Docker daemon) | Integrated as `--provider zerotts` (default voice `maichi`) in `benchmarks/b1_tts_shootout.py` + `infra/vps/README.md`. Depends on `onnxruntime>=1.17.0` + ~900 MB fp32 weights; per B0b isolation rule (no ONNX on host), runs inside `py312-job` container once host Docker is verified (`#387`), saving `voices/zerotts/sample_60s_maichi.wav`. Voice cloning encoder is not public (8 presets only). |
| **FastSD CPU** (`rupeshs/fastsdcpu`, MIT, OpenVINO) | **Ready for B0b Docker host** (blocked on `#387` host Docker daemon) | Configured default model **`IDKiro/sdxs-512-dreamshaper`** (`FASTSD_MODEL_ID` in `infra/vps/docker-compose.yml` + `DEFAULT_MODEL_ID` in `benchmarks/b4_fastsd_cpu.py`; Teacher DM = `dreamshaper-8-lcm`, Offline DM = `dreamshaper-8`, community build recommended by author — better quality & faster). **CẤM dùng `IDKiro/sdxs-512-0.9` cho video monetize:** Teacher DM = `stabilityai/sd-turbo` (**Stability AI Non-Commercial Research License**; model card khuyến cáo tránh rủi ro thương mại/bản quyền và chuyển sang bản DreamShaper; bị chặn cứng trong `b4_fastsd_cpu.py`). Sẽ chạy thử live với `IDKiro/sdxs-512-dreamshaper` ngay khi Docker host (`#387`) sẵn sàng. |
| **Cabin-asr-vi-zipformer-offline-r3** (Apache-2.0, int8 79.3 MB) | **Note only (NO trial now)** | Recorded as lightweight CPU STT fallback only (RTF ~0.02), but outputs UPPERCASE without punctuation and spells out numbers (needs subtitle post-processing) and trails PhoWhisper-large on standard speech. **PhoWhisper remains primary B1b pick**; only benchmark Cabin-ASR if STT becomes a real bottleneck. |

## 4. Verified Tooling & New Findings (`#403` / `#374`)
- **PhoWhisper CT2 (`B1b`):** `faster-whisper` only loads pre-converted CTranslate2 repos containing `model.bin` (no auto-convert from raw `vinai/PhoWhisper-*` transformers models). Updated `benchmarks/b1b_phowhisper_stt.py` to verified CT2 repos: `qbsmlabs/PhoWhisper-small` (BSD-3-Clause), `qbsmlabs/PhoWhisper-medium` (BSD-3-Clause), and `kiendt/PhoWhisper-large-ct2` (MIT; alternatives `qbsmlabs/PhoWhisper-large` BSD-3-Clause / `qnaug/phowhisper-large-ctranslate2` Apache-2.0), run in order `small -> medium -> large` (`int8`, `word_timestamps=True`; `large` ~3 GB RAM only runs if `small`/`medium` pass).
- **PeakCut (`B3`) — 2 mandatory adjustments:**
  1. **Gemini API key is required** (README: *"A working AI key is needed: without one, no clips are made"* — no loudness-only fallback for normal clips).
  2. **No built-in Vietnamese STT** (default STT is English Parakeet + Arabic only) — requires adding a PhoWhisper ASR backend before PeakCut can process Vietnamese videos (not drop-in).
- **Verified pinned installs (inside B0b `py312-job` container, never on host):** `korvatts` (0.1.3, Apache-2.0), `vieneu==3.7.1` (Apache-2.0; ban 0.3B CC BY-NC), `zerotts` (0.1.5, MIT), `faster-whisper` (1.2.1, MIT), `movie-narrator==1.4.2` (AGPL-3.0 external tool only), `mpt` (1.3.11, MIT), `edge-tts` (7.3.1, non-commercial baseline only). Live execution of B1 shootout -> B1b -> B2a/B2b -> B3 remains gated on `#387` (VPS host Docker + `GEMINI_API_KEY`).
- **Changelog evaluation (`#412` / `#411`, keep current pins):**
  - `vieneu==3.7.1` vs `3.8.5` (19/11/2026): **keep `3.7.1` as B1 baseline** (no SDK changelog, author has updated weights in-place without notes; preset voices 23 -> 25 by 3.8.3). When running live B1, test `3.8.5` in a separate venv side-by-side before upgrading.
  - `movie-narrator==1.4.2` vs `1.7.0` (16/09/2026): **keep `1.4.2` for B2 Day-1** (`1.7.0` is internal refactor with zero behavior change, `CONTRACT_VERSION=(1,3,0)`; `1.5.x` features don't affect 60s VPS B2; `1.6.0` release notes unverified — check `CHANGELOG.md` before any post-Day-1 upgrade).

## 5. Architecture Decision (`#424` — Zero Gemini API, Muse-Driven B2 & B3)
- **B2 (`movie-narrator` CLI audit & split):** Verified `movie-narrator==1.4.2` wheel (`cli.py` + `pipeline/`): `mn create` does **not** accept `--script` (that flag only exists on debug command `mn align`), and `preflight.py` / `research.py` / `script.py` / `translate.py` all call `get_llm_client`. Therefore **B2 is decoupled from `movie-narrator`**:
  - **New B2 flow:** `B1c` (Wikipedia/Wikidata `factcheck_json`) -> AGY posts Hub task to `research` Muse using `prompts/script_review_60s.md` -> `research` returns structured Vietnamese 60s JSON script (`hook`, `beats[]`, `full_script`, `cta`) -> `B1` local TTS (KorvaTTS / VieNeu) -> `B1b` PhoWhisper timestamps (`.ass`) -> thin `movie_life` layer + `ffmpeg` (+ `still-motion`/B4 visuals) renders final video.
  - `movie-narrator` is demoted to an optional reference tool only (off MVP critical path; zero AGPL-3.0 coupling).
- **B3 (Highlight selection — Option 3a chosen):** Replaced PeakCut (which requires BYOK LLM key *and* lacks Vietnamese STT out of the box) with **PhoWhisper local transcript (`B1b`) -> Hub task to `research` Muse** to pick top-3 highlight timestamp windows (`[{start_sec, end_sec, hook_title, reason}]`) -> `ffmpeg` cuts 3 vertical 9:16 Shorts + burns `.ass` subtitles.
- **`GEMINI_API_KEY` dropped:** No longer required for B2 or B3; removed from Quyet's `#387` checklist (remains optional in `infra/vps/docker-compose.yml` only if running legacy reference tools).
