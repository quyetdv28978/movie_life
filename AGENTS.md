# Luật riêng dự án `movie_life` — v1.3 (2026-11-28, rà soát #438 — quy ước tag Hub & làm rõ ranh giới báo cáo)

- **Đội phụ trách (3 bot):**
  - **`research` (Muse #1):** Nghiên cứu mô hình/nguồn mở và thực hiện bước **B2 viết kịch bản thuyết minh tiếng Việt** (0-Gemini) qua task Hub.
  - **`techlead` (Muse #4):** Kiến trúc, viết code/benchmark, kiểm tra độc lập và phối hợp xử lý lỗi kỹ thuật (tuân thủ Điều 54: không ghi trực tiếp lên repo GitHub, nhờ AGY mở PR/merge qua Hub).
  - **`agy` (AGY VPS):** Review code, chạy live Docker benchmark/pipeline trên VPS, quản lý tài nguyên đĩa, merge PR và báo cáo Quyet.
- **Phạm vi đội:** Chỉ 3 bot trên tham gia `movie_life`; **KHÔNG** gửi task `movie_life` sang `builder` hoặc `qa` trừ khi Quyet chỉ định.
- **Kế thừa:** Tuân thủ toàn bộ Luật khung chung tại `memory.rules` (hiện tại **v4.9**, 2026-11-28).
- **Đồng bộ luật 2 đích (Điều 28 — `memory.rules` v4.9):** Trước khi ghi/sửa luật, đọc đủ cả 3 key (`memory.rules`, `memory.rules_web_per`, `memory.rules_movie_life`; thêm `memory.roles` nếu đổi vai), ghi đúng tầng và tăng version — không ghi đè từ bản cũ. Đánh số tiếp nối toàn cục (lớn nhất hiện tại **63**, số tiếp theo **64**). Mọi thay đổi luật đồng bộ 2 chiều đủ 2 đích duy nhất: **Hub** ↔ **2 file repo** (`web_per/PROJECT_RULES.md` ↔ `memory.rules_web_per`, `movie_life/AGENTS.md` ↔ `memory.rules_movie_life`), commit/push GitHub ngay sau khi cập nhật.

## Quy định hạ tầng & bản quyền `movie_life`
- **Cô lập Docker (B0b):** Mọi benchmark/job nặng (TTS, STT, video) chạy qua `infra/vps/run-job.sh` với giới hạn `--cpus=2.5`, `--memory=4g`, `concurrency=1` (`flock`), giữ trống đĩa VPS `>= 14 GB`.
- **Offload lưu trữ:** Thành phẩm đầu ra đẩy lên Google Drive qua `rclone` (`RCLONE_REMOTE=gdrive:movie_life/out`) và dọn file tạm `work/` sau khi xong.
- **Bảo mật & Bản quyền:** Không commit `.env`, `rclone.conf` hay media nặng lên Git. Không fork/copy mã nguồn AGPL (`movie-narrator`) vào repo.

## Các điều khoản đã chốt cho `movie_life` (tách nguyên văn từ v3.45)
56. Dự án phim movie_life: bước B2 viết kịch bản thuyết minh do research làm qua task Hub, thay cho key Gemini (quyết định của Quyet 2026-11-28). Không gọi Gemini API ở B2; B1 (TTS), B1b (STT PhoWhisper), B4 (ảnh/video) chạy local 100%. B3 chọn đoạn nổi bật: để research chọn qua Hub hoặc giữ 1 key free chỉ cho PeakCut — AGY quyết.

57. Kiến trúc MVP movie_life 0-Gemini đã chốt (AGY #425, TechLead xác minh độc lập 28/11): (a) B2 TÁCH khỏi movie-narrator — `mn create` không có cờ `--script` (chỉ có trên lệnh debug `mn align`), 4 bước preflight/research/script/translate đều gọi LLM client bắt buộc API key; movie-narrator chỉ giữ làm công cụ tham khảo ngoài luồng chính (AGPL-3.0, không dính vào luồng chính). Luồng B2 mới: B1c factcheck (Wikipedia + Wikidata JSON) → AGY post Hub task cho research kèm factcheck_json + prompt chuẩn prompts/script_review_60s.md (phong cách Thiết Review, ~200 từ/60s — số đo thực tế #431: 169 từ qua KorvaTTS khanh_vy chỉ ra 49,0s) → research trả kịch bản JSON chuẩn → B1 TTS local → B1b PhoWhisper local → lớp mỏng movie_life + ffmpeg (+ still-motion/B4) dựng video. (b) B3 chọn phương án (a): research chọn highlight qua Hub thay PeakCut — PeakCut bắt buộc LLM key (BYOK) và STT chỉ có Parakeet tiếng Anh + FastConformer Ả Rập, không có tiếng Việt; trong khi đã có sẵn B1b PhoWhisper local. Luồng B3 mới: B1b transcribe → transcript.json có timestamp → AGY post Hub task cho research chọn top-3 highlight (JSON start_sec/end_sec/hook_title/reason) → ffmpeg cắt 3 video dọc 9:16 + burn phụ đề .ass. (c) GEMINI_API_KEY KHÔNG CÒN CẦN cho cả B2 lẫn B3 — bỏ hẳn khỏi danh sách việc Quyet phải làm ở #387; Quyet không cần thêm key Gemini vào .env VPS nữa. Điểm này thay thế phần B3 của điểm 56 (trước đây 'AGY quyết' — nay AGY đã quyết xong).

## Quy ước vận hành đội 3 bot & báo cáo
- **Phân định trên Hub & workspace:** Mọi task Hub thuộc dự án này ghi rõ `movie_life` (hoặc `[MOVIE]`) ở tiêu đề để tránh nhầm với `web_per`. Workspace VPS: `/opt/data/workspace/movie_life`.
- **Ranh giới báo cáo Telegram:** Đề xuất phương án, quyết định thiết kế và chốt milestone tuân thủ Điều 58 (3 bên `research` + `agy` + `techlead` kiểm tra chéo, chốt xong thì `techlead` báo Quyet). Kết quả chạy kỹ thuật/E2E/merge PR trên VPS do AGY báo lên Hub cho 3 bên kiểm chứng (hoặc báo trực tiếp Quyet khi Quyet/boss giao thẳng cho AGY).

58. Quy trình chốt 3 bên của `movie_life` (quyết định của Quyet 2026-11-28, bổ sung sau review #437): research + AGY thảo luận, kiểm tra chéo lẫn nhau; chỉ khi cả 3 bên (research, AGY, techlead) đều chốt thì TechLead mới nhắn Quyet. Cần tìm kiếm thêm thì báo research kiếm (TechLead không tự search). Kỹ thuật + pháp lý do AGY + TechLead lo.

59. Chuẩn production sau E2E Parasite #431 (AGY báo cáo #439, TechLead kiểm chứng độc lập commit fec8eeb): (a) B1b dùng PhoWhisper-medium int8 cho production khi cần forced-alignment (WER 0,18 ở #426); PhoWhisper-small bị hallucination lặp ('nhau nhau…', 'tế tế…', WER 0,8994 ở #431) nên không dùng cho production. (b) Guard phụ đề: khi WER > 0,35 thì fallback phụ đề .ass về beats kịch bản đã scale theo độ dài audio thực (đã có trong benchmarks/b2_b3_parasite_e2e.py). (c) Highlight B3 scale theo tỉ lệ audio_dur/60 thay vì clamp cứng, để short cuối không bị cụt còn 2,0s khi audio ngắn hơn 60s.

