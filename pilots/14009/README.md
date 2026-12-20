# Mổ Xẻ Thiết Bị · Thử nghiệm bộ thu dây #14009

Bản thử nội bộ, HOLD Public. Không nối vào pipeline. Chỉ dùng cho tập này.

## Đối chiếu thiết kế

- [US3938755A, hình 1–4](https://patents.google.com/patent/US3938755A/en) mô tả con lắc lệch khi xe giảm tốc, đẩy chốt vào bánh cóc trên cuộn dây.
- [How Seatbelts Work, All Tech Automotive](https://www.alltechautomotive.com/blog/how-seatbelts-work) mô tả hai cách kích hoạt, gồm đối trọng quay và lò xo. Phim rút gọn đường truyền lực từ ly hợp tới khóa. Vành cố định và đối trọng minh họa nguyên lý, không thể hiện đủ khâu liên kết của một mã ELR cụ thể. Không dùng làm bản vẽ chế tạo.
- Kịch bản tham khảo scripts/moxe/moxe_day_an_toan_tu_khoa_short_01_script.json, SHA-256 raw 1f1799cacb6162142e9f406d23971fcd08e83b33a47a1940ae4daedca3805318.
- Giọng đọc VieNeu-TTS v3 Turbo · Hải Đăng, [Apache-2.0](https://github.com/pnnbao97/VieNeu-TTS). WAV gốc e223022cca88d3a3cc46efe984b53674b72ace07ffdd7f816f79706518637366. Giữ tốc độ 1×, tách nhịp phụ đề từ ASS có sẵn. Không có xác nhận ASR độc lập.

## Sculta và giới hạn

[Sculta 0.4.8-dev](https://github.com/wrong-nebula/sculta/tree/bdf85539a2b458ba50e2acd92ec8a15d3bbc048b) GPL-3.0-or-later. Rà đường thực thi bin/sculta.mjs, lib/index.mjs và lib/edge.mjs, dùng WASM có sẵn của repo. Chỉ chạy eval --strict qua stdin trong Docker tắt mạng, không gọi Blender, MCP hoặc API. Không đưa mã hay binary Sculta vào dự án. Không kiểm toán toàn bộ Rust hoặc tái biên dịch WASM.

Bốn GLB độc lập đều WT=ok, NM=0, B=0. Số tam giác của vỏ, cuộn, chốt, bánh cóc lần lượt là 800, 960, 164, 416. Cần khép kín biên dạng revolve để giữ lỗ trục. Sculta tạo được hình học tách rời. Phim chiếu trực giao tam giác GLB lên mặt cắt, tô vật liệu và dựng chuyển động bằng Python. Dây, con lắc, lò xo, đối trọng và vành trong được vẽ bổ sung. Không mô phỏng tiếp xúc vật lý hay quay camera 3D tự do.

## Tái lập trong thư mục thử trống

1. Chép các tệp ở đây vào thư mục thử. Tạo mesh/, đặt checkout Sculta đúng commit ở sc/ và trỏ NODE_BINARY tới Node 24 trên Docker host. Dùng image vps-py312-job. Chạy python model.py để xuất GLB.
2. Chép WAV *_hai_dang.wav và ASS của tập dưới tên base.ass. Chạy python caps.py.
3. Dùng infra/vps/run-job.sh với service py312-job, mount riêng thư mục thử làm cwd, Python 3.12, Pillow 13.0.0, NumPy 2.5.5, DejaVu Sans, FFmpeg libass/x264. Chạy python film.py check để xem tám khung, sau đó python film.py để xuất MP4. Giới hạn 2,5 CPU, 4 GB, một job mỗi lần. Không commit media.
