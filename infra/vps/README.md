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
./run-job.sh b1_vieneu py312-job bash -lc "pip install -q 'vieneu>=3.8.7' && python /repo/benchmarks/b1_tts_shootout.py --provider vieneu --voices-dir /repo/voices"
# Commercial guard: ONLY pnnbao-ump/VieNeu-TTS-v3-Turbo (Apache-2.0, voices_v3_turbo.json) is allowed.
# STRICTLY FORBIDDEN in commercial pipeline: VieNeu-TTS-0.3B / v1 / v2 (CC BY-NC 4.0, voices.json) and v4 (proprietary).
./run-job.sh b1_zerotts py312-job bash -lc "pip install -q zerotts && python /repo/benchmarks/b1_tts_shootout.py --provider zerotts --voice maichi --voices-dir /repo/voices"

# B1b PhoWhisper STT benchmark (small -> medium -> large int8)
./run-job.sh b1b_stt py312-job bash -lc "pip install -q faster-whisper jiwer psutil && python /repo/benchmarks/b1b_phowhisper_stt.py --audio /repo/voices/edge-tts/sample_60s_hoaimy.mp3"

# Visuals: editor provides CĐ1 still images (B4 FastSD CPU removed per Điều 71)
# NOTE (3-party decision): Do NOT install or retry HyperFrames on this non-GPU VPS (14.8x-39.5x real-time, WebGL software fallback, 3.22 GB image). Keep render.py + Pillow Ken Burns.

# Offload & clean (chuẩn thư mục Drive: Dự án / Tập / 4 thư mục con)
RCLONE_REMOTE=gdrive:movie_life/out ./sync-and-clean.sh an_xua_tap3_... \
  --project "Án xưa Việt Nam" \
  --episode-dir "Tập 03 - <Tên tập>"

# Kiểm tra phân loại trước khi đẩy (--dry-run, không sửa đĩa/Drive)
RCLONE_REMOTE=gdrive:movie_life/out ./sync-and-clean.sh ep01 --project "Án xưa Việt Nam" --episode-dir "Tập 03 - Demo" --dry-run
```

## Cấu trúc thư mục Google Drive chuẩn (`gdrive:movie_life/out`)
```
gdrive:movie_life/out/
└── <Tên dự án>/                       # VD: "Án xưa Việt Nam", "Lệ Chi Viên"
    └── <Tên tập>/                     # VD: "Tập 01 - Trần Quốc Chẩn"
        ├── 01_Video_MP4/              # File .mp4 thành phẩm (tập chính, shorts)
        ├── 02_Phu_De/                 # File phụ đề (.ass, .srt, .vtt, bản dịch)
        ├── 03_Kich_Ban_Code/          # Kịch bản (*_script.json), metadata, manifest, báo cáo JSON, script/code
        └── 04_Anh_Review/             # cd1_images/, thumbnails/, review_frames/, ảnh minh họa
```

## Hàng đợi Modal CĐ2+CĐ3 (M-04)

AGY hoặc Support nhập job từ checkout chứa mã hàng đợi. Luôn đặt
`--root` là workspace VPS chính để các phiên dùng cùng kho biên nhận.
Ví dụ dưới đây dùng runner CĐ2+CĐ3 dành cho plan 16:9 KorvaTTS huu_dat.

```sh
root=/opt/data/workspace/movie_life
queue="$root/infra/vps/cd23-queue.py"
runner="$root/infra/modal/prepare_cd23.py"
script="$root/scripts/sach_vi/<ep_id>_script.json"
python3 "$queue" --root "$root" enqueue <ep_id> <sha256_raw> \
  --script "$script" --kind long --duration <giay> \
  --runner "$runner" --runner-arg "$script" --runner-arg <sha256_raw>
python3 "$queue" --root "$root" status
python3 "$queue" --root "$root" status cd23-000001
```

Nếu có thời điểm phiếu giao việc đã sẵn sàng được xác minh, truyền
`--ready-at <ISO8601 có múi giờ>`. Biên nhận lưu thời điểm này vào
`ready` và `queued_at`, còn `recorded_at` lưu lúc ghi nhận thực tế.
Khi bỏ cờ, ba mốc lấy theo lúc enqueue. Kho SQLite và log nằm trong
`work/_m04_cd23/`. `position` tính tại thời điểm đọc. `pid` là PID Docker
client và chỉ xuất hiện khi launch. Enqueue lại cùng tập, SHA và công đoạn
trả biên nhận cũ, kể cả job đã thất bại.

Dispatcher khởi động detached khi có enqueue. Sau khi VPS hoặc phiên Hermes
khởi động lại, chạy `python3 "$queue" --root "$root" start` để đọc tiếp kho cũ.
Dispatcher dùng khóa nặng của `run-job.sh`, kiểm đĩa trống >14 GiB trên ổ
chứa `work/` và gọi container giới hạn 2,5 CPU, 4 GiB RAM. Tuyến Docker
dùng image Hermes đã cài trên VPS và mount riêng thư mục Modal Python cùng
tệp cấu hình Modal ở chế độ chỉ đọc. Runner phải được đặt trong workspace.
Job bị ngắt cần đối chiếu log, container và Modal trước khi xử lý tiếp.
