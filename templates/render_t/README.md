# Bộ 4 Template `window.render(t)` `0-Token` — M-13 (`#4511` & `#4505`)

Bộ 4 template HTML5 Canvas 2D (`1920x1080`, thuần deterministic `window.render(t)`, không gọi mạng, không dùng `Date.now()` / `Math.random()` không seed) đúc từ Lemo-Opuscar theo luật **M-13 (`movie_life` v3.1)**: đổi fixture JSON là đổi nội dung tập mới với **0 token LLM**.

| Template (`window.render(t)`) | Nhóm kênh áp dụng | Giọng khóa (M-11) | File HTML | Fixture mẫu 45s |
|---|---|---|---|---|
| `telestrator` | **Bóng Đá Việt** | ZeroTTS · Tiến Đạt (`tiendat`) | `telestrator.html` | `telestrator_fixture.json` |
| `visual-investigation` (`mode`: `visual-investigation` / `halftone-dossier` / `archive-lighttable`) | **Kỳ Án Châu Á** & **Dấu Vết Xưa** | VieNeu · Thanh Bình (`Thanh Bình`) & KorvaTTS · Hữu Đạt (`huu_dat`) | `visual-investigation.html` | `visual-investigation_fixture.json` / `halftone-dossier_fixture.json` |
| `sketchnote` | **Một Ý Đổi Đời** | KorvaTTS · Hữu Đạt (`huu_dat`) | `sketchnote.html` | `sketchnote_fixture.json` |
| `exploded-teardown` (tách lớp isometric + mạch đồng `circuit-board` + nhãn `whiteboard`) | **Mổ Xẻ Thiết Bị** | VieNeu · Hải Đăng (`Hải Đăng`) | `exploded-teardown.html` | `exploded-teardown_fixture.json` |

## 1. Kiểm tra nhanh 5 mốc frame + Seek Determinism

```sh
PYTHONPATH=src python3 -m unittest tests.test_render_t_templates tests.test_opuscar_upgrades
python3 templates/render_t/check_frames.py   # xuất PNG 1920x1080 ra /tmp/render_t_frames + cập nhật TEST_EVIDENCE.md
```

## 2. Trình biên dịch `0-Token` & Render CĐ4 qua Lemo-Opuscar (`render_t_runner.py`)

Từ tập số 2 trở đi, `src/movie_life/tools/render_t_runner.py` tự biên dịch thẳng `script.json` + `phowhisper_stt.json` (hoặc `tts_report.json`) + sidecar thành `(fixture.json, sfx.json)`, gọi `/opt/data/workspace/lemo-opuscar/core/render/video.mjs --fps 30`, trộn giọng M-11 thật với Foley toán học `procedural_sfx.py` (`-16 dB`), chuẩn hóa `-14 LUFS / TP <= -1.0 dBTP` và đốt phụ đề `.ass` (tự tắt thanh caption HTML khi đốt `.ass` để không chồng chữ):

```sh
PYTHONPATH=src python3 -m movie_life.tools.render_t_runner \
  --template visual-investigation \
  --script work/ky_an_chau_a_tap1_truong_tu_cuong_sample/ky_an_chau_a_tap1_truong_tu_cuong_sample_script.json \
  --tts-report work/ky_an_chau_a_tap1_truong_tu_cuong_sample/tts_report.json \
  --sidecar work/ky_an_chau_a_tap1_truong_tu_cuong_sample/evidence_aligned_sidecar.json \
  --assets-dir work/ky_an_chau_a_tap1_truong_tu_cuong_sample/cd1_images \
  --narration-wav work/ky_an_chau_a_tap1_truong_tu_cuong_sample/ky_an_chau_a_tap1_truong_tu_cuong_sample_thanh_binh.wav \
  --ass infra/vps/out/ky_an_chau_a_tap1_truong_tu_cuong_sample/ky_an_chau_a_tap1_truong_tu_cuong_sample_episode.ass \
  --out-mp4 /tmp/kaca_m13_sample.mp4
```

## 3. Hợp đồng trang HTML & Cổng tốc độ đọc (`readcheck`)

- Mỗi trang HTML hỗ trợ đồng thời hợp đồng `check_frames.py` (`window.__renderReady`, `?t=`, `?fixture=`) và hợp đồng `lemo-opuscar` (`window.READY = true`, `window.DUR`, `window.render(t)`, `window.TEXTS(t)`).
- Tham số `?captions=0` tắt thanh phụ đề nội bộ của Canvas khi xuất bản CĐ4 có đốt phụ đề `.ass` chuẩn `<= 44` ký tự/dòng.
- Mọi chữ/nhãn/thẻ trên hình tuân thủ `render.required_reading_seconds` (`cjk/4.5 + latin/15 + 0.45s`, cấm nháy `> 21 CPS`).
- Kho Foley chỉ dùng các preset MIT trong `src/movie_life/tools/procedural_sfx.py` (`pen_scratch`, `marker_stroke`, `dossier_stamp`, `whoosh`, `click`, `clack`, `ding`, `pop`, `thump`, `heartbeat`).

## Mẫu dọc Inkwell Stickman 15 giây (#5947)

Thay nội dung trong `inkwell-stickman_script.json` để dùng lại hành lang, nhân vật IK và hai thẻ A/B. Giữ bốn beat theo thứ tự mở tình huống, phương án A, phương án B, lời mời chọn. Đặt thoại trong 12 giây đầu để ba giây cuối dành cho đồng hồ. `choice.options` chứa hai nhãn ngắn theo thứ tự A/B và `choice.selected` là lựa chọn của nhân vật.

Chạy trong môi trường VPS có Python 3.12, VieNeu v3 Turbo, bộ nhớ đệm CĐ3 PhoWhisper-medium, Lemo-Opuscar và FFmpeg. Dùng job CĐ2–CĐ4 detached qua `infra/vps/run-job.sh` với cùng khóa render của dự án. Đặt `VIENEU_SITE_PACKAGES` thành đường dẫn `site-packages` của venv VieNeu rồi chạy lệnh bên trong job.

```sh
PYTHONPATH="src:${VIENEU_SITE_PACKAGES}" python3.12 \
  templates/render_t/inkwell-stickman_pipeline.py \
  --script templates/render_t/inkwell-stickman_script.json \
  --stage /duong-dan/work/sample_m13_inkwell_stickman_15s \
  --cache /duong-dan/work/_shared_cd34_cache
```

Thư mục staging chứa MP4, phụ đề ASS, mốc từ PhoWhisper, kết quả ffprobe và self-review.
