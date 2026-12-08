# TEST_EVIDENCE — render(t) templates telestrator + sketchnote (#4511)

Chụp frame thật bằng Chromium headless 1920x1080 qua
`templates/render_t/check_frames.py` (local HTTP server + `?t=` +
`?fixture=`). Frame PNG không commit; chạy lại script để tái tạo.

| template | t (s) | file | sha256 (12 ký tự đầu) | mean | stddev | bytes |
|---|---|---|---|---|---|---|
| telestrator | 0.5 | telestrator_t00.5.png | `046009070326` | 61.2 | 44.9 | 130095 |
| telestrator | 11.0 | telestrator_t11.0.png | `0b9432652a94` | 61.3 | 46.4 | 160512 |
| telestrator | 22.5 | telestrator_t22.5.png | `33d2ca2dcc41` | 62.5 | 47.1 | 177505 |
| telestrator | 33.0 | telestrator_t33.0.png | `6a146d2f2cd7` | 62.9 | 48.4 | 200183 |
| telestrator | 44.5 | telestrator_t44.5.png | `d4dcda2a9ffa` | 62.4 | 46.7 | 174197 |
| telestrator | 22.5 | telestrator_t22.5_repeat.png | `33d2ca2dcc41` | None | None | 177505 |
| sketchnote | 0.5 | sketchnote_t00.5.png | `f1f0cb64150c` | 240.6 | 23.8 | 70791 |
| sketchnote | 11.0 | sketchnote_t11.0.png | `f43d958fde5b` | 238.1 | 33.9 | 111930 |
| sketchnote | 22.5 | sketchnote_t22.5.png | `a7f8a3e629d1` | 236.7 | 37.9 | 136220 |
| sketchnote | 33.0 | sketchnote_t33.0.png | `b17f0f49c33f` | 235.6 | 40.8 | 157141 |
| sketchnote | 44.5 | sketchnote_t44.5.png | `1162da6e7bbe` | 235.9 | 37.9 | 161812 |
| sketchnote | 22.5 | sketchnote_t22.5_repeat.png | `a7f8a3e629d1` | None | None | 136220 |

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
