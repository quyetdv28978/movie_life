# Channel Branding Assets (`movie_life`)

Thư mục này chứa logo chuẩn của 2 kênh để pipeline render CĐ4 (`benchmarks/render_long_episode.py` + `src/movie_life/branding.py`) tự động dựng **Intro (3–5s, mặc định 4s)** và **Outro End Card (10–15s, mặc định 12s)** cho mọi video render mới.

## Cấu trúc thư mục

- `dau_vet_xua/` — Kênh tiếng Việt **Dấu Vết Xưa**
  - `dau_vet_xua_logo_1000x1000.png` *(đã trích xuất từ gói branding chính thức v2 của `editor`)*
- `the_nameless_dead/` — Kênh tiếng Anh **The Nameless Dead**
  - Đặt file logo chính thức (con dấu sáp + chìa khóa vàng) từ VM TechLead (`~/workspace/nameless-dead-branding/`) vào `assets/branding/the_nameless_dead/logo.png` (hoặc bất kỳ file `.png`/`.jpg` không chứa chữ `banner` trong tên).
  - Nếu chưa có file PNG chính thức, pipeline tự động vẽ biểu tượng con dấu sáp đỏ + chìa khóa vàng dự phòng (fallback) để không làm gián đoạn render.

## Quy tắc áp dụng (Task #2542)

- Tự động nhận diện kênh từ `script.json` (`channel`, `language`, `series`, `ep_id`) hoặc chỉ định rõ bằng `--channel dau_vet_xua|the_nameless_dead`.
- Mặc định bật intro `4.0s` + outro `12.0s` cho mọi video CĐ4 render mới (tắt tạm bằng `--no-intro-outro`).
- Âm thanh toàn video (kể cả intro/outro + BGM nếu có) đi qua `pre_normalize_audio` giữ chuẩn **−14 LUFS, TP ≤ −1.0 dBTP**.
- Phụ đề `.ass` / `.srt` và mốc cắt Shorts 9:16 tự động dịch `+intro_sec` để khớp 100% với giọng đọc.
