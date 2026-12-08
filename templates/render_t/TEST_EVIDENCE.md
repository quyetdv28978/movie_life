# TEST_EVIDENCE — render(t) templates telestrator + sketchnote (#4511)

Chụp frame thật bằng Chromium headless 1920x1080 qua
`templates/render_t/check_frames.py` (local HTTP server + `?t=` +
`?fixture=`). Frame PNG không commit; chạy lại script để tái tạo.

| template | t (s) | file | sha256 (12 ký tự đầu) | mean | stddev | bytes |
|---|---|---|---|---|---|---|
| telestrator | 0.5 | telestrator_t00.5.png | `3d28ceb2506d` | 61.2 | 44.9 | 130222 |
| telestrator | 11.0 | telestrator_t11.0.png | `9f2842a129fa` | 61.3 | 46.4 | 159518 |
| telestrator | 22.5 | telestrator_t22.5.png | `3e3f84ecd191` | 62.4 | 47.0 | 177184 |
| telestrator | 33.0 | telestrator_t33.0.png | `aeb3ccd9f038` | 62.9 | 48.4 | 200264 |
| telestrator | 44.5 | telestrator_t44.5.png | `c2229b1d4e56` | 62.4 | 46.7 | 174329 |
| telestrator | 22.5 | telestrator_t22.5_repeat.png | `3e3f84ecd191` | None | None | 177184 |
| sketchnote | 0.5 | sketchnote_t00.5.png | `ecc007056b3c` | 240.6 | 23.8 | 70837 |
| sketchnote | 11.0 | sketchnote_t11.0.png | `737ff346f18b` | 238.1 | 33.9 | 112041 |
| sketchnote | 22.5 | sketchnote_t22.5.png | `a912ba23bbed` | 236.7 | 37.9 | 136303 |
| sketchnote | 33.0 | sketchnote_t33.0.png | `de0c52d9a0f1` | 235.6 | 40.8 | 157451 |
| sketchnote | 44.5 | sketchnote_t44.5.png | `87d15036068a` | 235.9 | 37.9 | 161772 |
| sketchnote | 22.5 | sketchnote_t22.5_repeat.png | `a912ba23bbed` | None | None | 136303 |

Kiểm tra trong script: mỗi frame 1920x1080 và không trống (stddev >= 10),
5 mốc t cho ra 5 frame khác nhau, chụp lại t=22.5 cho byte giống hệt
(seek deterministic).

## Đã test / chưa test

- ĐÃ TEST: schema fixture + word_timestamps khớp narration, cổng tốc độ
  đọc (required_reading_seconds), SFX render WAV thật 48kHz stereo,
  kiểm tra tĩnh HTML (không Date.now/Math.random/URL ngoài), chụp 5 frame
  mỗi template + kiểm seek lặp lại giống hệt (xem bảng trên).
- CHƯA TEST (thuộc AGY/techlead sau PR qua QA): render MP4 30-60s bằng
  giọng thật (ZeroTTS tiendat / KorvaTTS huu_dat) + qc_video ĐẠT + Drive
  Preview; builder không đăng YouTube. Chưa kiểm bằng mắt người trên
  màn hình thật ngoài Chromium headless (font Be Vietnam Pro có thể
  fallback sang DejaVu Sans nếu máy render chưa cài font).
