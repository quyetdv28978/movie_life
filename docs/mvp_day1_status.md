# MVP Day 1 — Build & Measurement Report (`movie_life`)

## 1. Completed & Verified
| Stage | Status | Measured Result / Artifacts |
|---|---|---|
| **B0b** VPS Isolation | Done (scaffold verified) | `infra/vps/` (`docker-compose.yml`, `run-job.sh`, `sync-and-clean.sh`): `--cpus=2.5`, `mem_limit=4g`, `concurrency=1` (`flock`), `>=14GB` disk guard (`43GB` free verified via `--dry-run`), auto-cleanup, `rclone` offload. Tools on VPS: `yt-dlp 2026.11.23`, `rclone v1.76.0`, `uv 0.13.5`, `python3.12.15`, `ffmpeg`. Zero PyTorch/Whisper/ONNX on host. |
| **B1** TTS Shootout | **LIVE PASS** (KorvaTTS & VieNeu v3 Turbo + Edge baseline) | Rendered 60s Vietnamese *Inception* review script (`voices/sample_script_60s.txt`, with English names *Inception*, *Christopher Nolan*, *Dom Cobb*, *Leonardo DiCaprio*, *Hans Zimmer*):<br>- **KorvaTTS** (`khanh_vy`, Apache-2.0, ONNX CPU ~99M): **63.20s** audio, load 39.99s, synth **195.30s**, RTF **3.090**, peak RSS **959.3 MB** (`voices/korva-tts/sample_60s_khanh_vy.wav`, 5.57 MB).<br>- **VieNeu v3 Turbo** (`vieneu==3.7.1`, `Minh Quân`, Apache-2.0, ONNX CPU 48kHz): **54.28s** audio, load 58.04s, synth **203.35s**, RTF **3.746**, peak RSS **2732.9 MB** (`voices/vieneu-v3-turbo/sample_60s_minh_quan.wav`, 5.21 MB).<br>- **Edge-TTS** (unofficial/non-commercial baseline only): `HoaiMy` 59.69s (RTF 1.203), `NamMinh` 59.86s (RTF 0.952).<br>-> **KorvaTTS uses 2.85× less RAM and is faster on VPS CPU**; Quyet listens to both WAVs to pick the channel's primary voice. Reports: `voices/shootout_korva.json`, `voices/shootout_vieneu.json`, `voices/shootout_edge.json`. |
| **B1b** PhoWhisper STT (`faster-whisper` CT2 `int8`) | **LIVE PASS** (`small` & `medium`; `medium` locked) | Benchmarked on `voices/edge-tts/sample_60s_hoaimy.mp3` (59.69s) inside B0b container (`--cpus=2.5`, `mem_limit=4g`):<br>- **PhoWhisper-small** (`qbsmlabs/PhoWhisper-small`, `int8`): elapsed **359.43s**, RTF **6.022**, WER **0.6395** (63.95% — too noisy), peak RSS **2227.8 MB**.<br>- **PhoWhisper-medium** (`qbsmlabs/PhoWhisper-medium`, `int8`): elapsed **484.27s**, RTF **8.113**, WER **0.1803** (18.03%; residual errors mainly English loanwords like *Inception*/*Christopher Nolan*), peak RSS **4071.2 MB** (hits 4 GB cap -> `large` skipped to avoid OOM).<br>-> **`PhoWhisper-medium` int8 is locked as VPS B1b pick** (with B1c entity glossary post-processing for English movie/person names). Report: `benchmarks/b1b_phowhisper_report.json`. |
| **B1c** Fact-Check | Wikipedia + Wikidata live PASS; TMDB needs key | 5/5 movies (*Inception*, *Parasite*, *Interstellar*, *The Shawshank Redemption*, *Spirited Away*) resolved QID + IMDb + TMDB IDs + English extracts; 4/5 have `label_vi` on Wikidata (`The Shawshank Redemption` missing `vi`). Full output in `benchmarks/b1c_factcheck_report.json`. |
| **B2b** `MN_TTS_PROVIDER` check | Research verified + wrapper built | `zcbacxc/movie-narrator` (AGPL-3.0, **not forked**) supports `MN_TTS_PROVIDER` (`edge`, `openai`, `mimo` + plugin). Wrapper `src/movie_life/tools/movie_narrator.py` supports plugging KorvaTTS/VieNeu via `MN_TTS_PROVIDER=openai` + local OpenAI-compatible `/v1/audio/speech` shim without touching AGPL source. |
| **B2 + B3** Thin-Layer Live Smoke (Zero-Gemini) | **LIVE PASS** + `rclone` offload verified | Implemented `src/movie_life/render.py` (`render_b2_episode`, `render_b3_shorts`, `write_ass_subtitles`) and ran `benchmarks/b2_b3_live_smoke.py` on real KorvaTTS 60s *Inception* audio + synthetic bed (`ffmpeg` + `libass` + `DejaVu Sans`):<br>- **B2**: `b2_episode_60s.mp4` (**63.87s**, `1920x1080`, 31.18 MB) rendered in **77.46s**.<br>- **B3**: 3× vertical `1080x1920` Shorts (`short_01.mp4` 18s / 4.17 MB, `short_02.mp4` 15s / 3.49 MB, `short_03.mp4` 18s / 4.23 MB) with `HookBold` + shifted Vietnamese `.ass` rendered in **64.93s** total.<br>- **Offload**: `infra/vps/sync-and-clean.sh ep_inception_smoke` synced **44.77 MiB** -> `gdrive:movie_life/out/ep_inception_smoke` and cleaned local VPS disk. Report: `benchmarks/b2_b3_live_report.json`. Hub task `#429` dispatched to `research` Muse for first Muse-authored episode (*Parasite*). |
| **Item 7** Thin Repo Layer | Done & 6/6 unit tests PASS | `src/movie_life/` (SQLite FIFO `JobQueue`, `EpisodeOrchestrator` with per-stage artifacts + JSONL logs, `factcheck.py`, `render.py`, `tools/movie_narrator.py`), `prompts/`, `templates/` (stickman, `.ass` subtitles, thumbnail, audio bed), `docs/` (publish checklist, post-publish metrics tracker), `tests/test_mvp.py`. |

## 2. Environment Status & Remaining Optional Items
1. **Docker Daemon + Compose (RESOLVED):** `/var/run/docker.sock` mounted; Docker `29.1.3` verified live for B1 & B1b runs.
2. **`rclone` remote (RESOLVED):** `infra/vps/rclone.conf` (`chmod 600`, gitignored) configured with `gdrive:` remote + `infra/vps/.env` (`RCLONE_REMOTE`, `RCLONE_CONFIG`).
3. **`GEMINI_API_KEY` (DROPPED — `#425`/`#427`):** No longer needed for B2 or B3 under the Zero-Gemini Muse-driven architecture.
4. **`TMDB_API_KEY` (optional):** Only needed if Vietnamese TMDB `/3/movie/{id}?language=vi-VN` lookup is desired in B1c (currently defaults cleanly to Wikipedia/Wikidata `en-US` + Muse Vietnamese scriptwriting).
5. **Source movie clip for official B2/B3 video:** `benchmarks/b3_shorts_compare.py --make-test-clip` / `still-motion` provide clean copyright-safe clips for pipeline smoke-testing; Quyet supplies real source footage for official transformative review videos.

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

## 6. Kết luận 3 bên: DỪNG thí điểm HyperFrames trên VPS (Điều 58 & 66)
- **Trạng thái:** **DỪNG** — **KHÔNG** tích hợp HyperFrames vào pipeline `movie_life` và **không thử lại trên VPS**.
- **Căn cứ benchmark thực tế (Docker B0b, `9:16` `1080x1920@30fps`):**
  - Scene 1 (5,0s): **74,14s** (`14,8x` real-time), RAM đỉnh **1,27 GB**.
  - Scene 2 (5,0s): **197,57s** (`39,5x` real-time), RAM đỉnh **2,05 GB**.
  - 1 Short 6 scene ước tính mất **7,5–20 phút**; Docker image **3,22 GB**.
  - VPS không có GPU (WebGL fallback software), RAM host **7934 MB < 8192 MB** nên HyperFrames tự ép **Low-memory profile**.
- **Đối chiếu upstream (`0.9.70 -> 0.9.104`):** `v0.9.70` (19/11/2026) chỉ cải thiện compile-time, `v0.9.72` sửa worker kẹt dưới CPU quota, `v0.9.101` đọc đúng CPU quota từ cgroup — không có mục nào tăng tốc render CPU/không GPU; nút thắt của VPS không được chạm tới.
- **Quyết định pipeline:** Giữ `src/movie_life/render.py` + `still-motion` B4 cho Shorts/B3. HyperFrames chỉ xem xét lại khi có GPU (máy Windows của Quyet hoặc VPS có GPU) — **không mua/thuê GPU** cho việc này.
- **Ghi chú công cụ liên quan đã chốt cùng đợt:**
  - **SFX (`myinstants.com`):** ToS chỉ cho `personal, noncommercial use`, cấm phân phối/khai thác thương mại — **KHÔNG** dùng cho kênh bật kiếm tiền; chỉ dùng nguồn có license thương mại rõ ràng (xem `docs/publish_checklist.md`).
  - **OmniVoice (cổng `8123`):** Là custom wrapper, không tương thích PyPI `omnivoice-server` (mặc định `8880`, `POST /v1/audio/speech`) — **giữ KorvaTTS** làm TTS chính.

## 7. Vendor `srt2speech` v1.8.1 & Thử nghiệm bọc KorvaTTS qua API `gopipertts` (2026-11-29)
- **Quyết định vai trò & bản quyền:**
  - **Chấp nhận `srt2speech` v1.8.1** làm công cụ **PHỤ TRỢ** cho pipeline `movie_life` (bản nháp nhanh kiểm tra timing/sync, B-roll/dub thử, lớp sync/mux `hybrid`/`overflow`/`precise` + manifest + mux). **Không** thay thế giọng chính (vẫn là KorvaTTS / VieNeu).
  - **Vendor & Pin (`src/movie_life/tools/srt2speech/`):** Pin cứng đúng **`1.8.1`**, kèm nguyên bản **`LICENSE` (MIT, `Copyright (c) 2026 nbr23`)** và `pyproject.toml` từ sdist (do PyPI JSON không ghi field `license` và upstream `github.com/nbr23/srt2speech` trả **404** nên không còn upstream theo dõi; `gopipertts` trả 200).
  - **Quy định giọng Piper (`gopipertts`):** Chỉ dùng **`vi_VN-vais1000-medium`** (**CC BY 4.0**, dùng thương mại được). **CẤM `vivos-x_low`** (**CC BY-NC-SA 4.0**, phi thương mại) cho video kiếm tiền; **KHÔNG dùng `25hours_single-low`** (license **Unknown**).
  - **Trial Piper Parasite (đã chốt):** **20.47s** trọn gói, **7/7** cue khớp, `dubbed.mp4` mux chuẩn.
- **Thử nghiệm bọc KorvaTTS qua API `gopipertts` (`src/movie_life/tools/korva_gopiper_shim.py`):**
  - **Kết quả:** **PASS** trong container Docker B0b (`python:3.12-slim`, `--cpus=2.5`, `--memory=4g`) với kịch bản *Parasite* 7 cue (`voice=khanh_vy`, `--strategy hybrid`, `--speed 1.0`).
  - **Số đo thực tế:**
    - Load model KorvaTTS trên shim: **39s** (cài gói container `130s`).
    - `--chunk-by cue --chunks`: **401s** (`6m41s`), **7/7** cue xuất WAV + `manifest.json` (`2,695` bytes; `audio_ms` từng cue: `3547/3000`, `16212/17000`, `6411/6000`, `10557/10000`, `5862/6000`, `14964/15000`, `3271/3000`).
    - `generate` track (`track_korva.wav`): **373s** (`6m13s`), **62.70s** (`2,765,114` bytes, `pcm_s16le 22050Hz mono`).
    - `mux` (`dubbed_korva.mp4`): **1.7s**, **62.70s** (`5,909,943` bytes, `h264 1080x1920` + `aac 22050Hz mono`).
  - **Kết luận production:** Bọc được KorvaTTS qua `/api/tts` để dùng làm đường production (giọng chính KorvaTTS + engine sync/fit/manifest/mux của `srt2speech`). Trên CPU VPS, mỗi lượt `generate` 7 cue tốn ~6–7 phút (RTF ~3.1x + `hybrid` re-synth cue tràn), nên production chỉ chạy 1 lượt `generate` và giữ `srt2speech` + Piper `vi_VN-vais1000-medium` cho bản nháp nhanh.

## 8. Chốt 3 bên (`#760` / `#762` / `#764`) — Hủy sinh ảnh SDXL/FLUX, SANA-Video 2.0 & Qwen3-TTS local (2026-11-29)
Theo kết luận 3 bên (Điều 58 + 66; `research` báo facts `#760`, AGY đề xuất `#762`, TechLead kiểm chứng độc lập và chốt `#764`):

1. **B4 — HỦY quyết định `#560` (HẾT HIỆU LỰC):**
   - **Lý do:** Tiền đề sai — máy Windows của Quyet chỉ có Intel UHD tích hợp, không có VRAM rời để chạy SDXL/FLUX local.
   - **Phương án chính:** Ảnh stock Pexels/CC0 + FastSD DreamShaper (`IDKiro/sdxs-512-dreamshaper`) trên VPS CPU + `still-motion` (đã PASS live: `still-motion` **16,41s/clip 5s**; FastSD đã cấu hình DreamShaper, **cấm** model `IDKiro/sdxs-512-0.9`).
   - **Vòng A/B SDXL/FLUX:** Tạm hoãn vô thời hạn — chỉ làm khi có GPU. Thuê GPU cloud theo giờ tốn chi phí nên **KHÔNG tự thuê**, phải hỏi Quyet trước khi có nhu cầu.
2. **SANA-Video 2.0 — HỦY cài local:**
   - Yêu cầu 16–24 GB VRAM (không khả thi trên hạ tầng hiện tại). Chỉ giữ demo Hugging Face làm B-roll nền (khớp quyết định 28/11: giữ lại, không đầu tư thêm).
3. **Qwen3-TTS 1.7B — KHÔNG test trên máy Quyet:**
   - **Production:** Giữ **KorvaTTS + `srt2speech`** trên VPS CPU (trial *Parasite* PASS, PR `#7` đã merge).
   - **Benchmark (nếu cần):** Chỉ thử bản **0.6B** trên CPU VPS, không ưu tiên; **không thuê GPU** cho việc này.
4. **Các kênh khác:** `iTube` / `iCast` / `iContent` không bị ảnh hưởng, tiếp tục chạy như cũ.
5. **Checklist:** Đã rà soát `docs/publish_checklist.md` và repo `movie_life` — không còn bước cài SANA local hay SDXL/FLUX local nào trong checklist.
