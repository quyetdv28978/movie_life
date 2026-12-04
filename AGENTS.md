# Luật riêng dự án `movie_life` — v2.2 (2026-12-04, Quyet chốt tách Kênh Brand Account độc lập cho 'Kỳ Án Châu Á' tại M-07, không đăng chung Dấu Vết Xưa; kế thừa v2.0/v2.1 Luồng v3 & giọng `huu_dat`)

- **Phạm vi & Nhãn Hub:** Mọi task trên Muse Hub thuộc dự án này bắt buộc gắn nhãn **`[MOVIE]`** (hoặc `movie_life`) ở tiêu đề. Workspace trên VPS: `/opt/data/workspace/movie_life`.
- **Kế thừa:** Tuân thủ toàn bộ Luật khung chung tại `memory.rules` (`v5.0+`). Đây là **nguồn luật dự án duy nhất** của `movie_life` (`PROJECT_RULES.md` trỏ thẳng về tệp này; lịch sử thử nghiệm cũ lưu tại `web_per/docs/RULES_ARCHIVE_2026_12_04.md`).

## 1. Đội hình phụ trách theo Luồng v3 (`roles v3.14`)
- **`scout` (worker):** Săn chủ đề video (kỳ án, truyện, phim, kênh, trend) kèm bằng chứng view/trend + góc kể, bàn giao thẳng cho `writer`. Không fact-check, không viết kịch bản.
- **`writer` (worker):** Nhận chủ đề thẳng từ `scout` (không chờ `research` viết brief), viết kịch bản CĐ0 `work/<ep_id>/<ep_id>_script.json` đúng schema + style guide (`0-Gemini`); gửi `research` kiểm 1 lần.
- **`research` (worker):** Kiểm kịch bản CĐ0 của `writer` **1 LẦN duy nhất** (fact-check sự thật + schema); sai trả `writer` sửa, đạt bàn giao đồng thời cho `editor` và `agy`.
- **`editor` (worker):** Tạo bộ ảnh tĩnh CĐ1 bằng Muse (image generation) hoặc lấy ảnh mạng (**bắt buộc ghi rõ URL nguồn từng ảnh**; bỏ hoàn toàn bước render ảnh B4 cũ); sau khi có video nháp thì duyệt nhịp dựng/cắt/BGM/thumbnail qua link xem trước và gửi note sửa qua Hub cho `agy`. Không tự chạy job VPS.
- **`agy` (admin — Hạ tầng VPS):** Ngay khi CĐ0 được `research` duyệt, đẩy bản chuẩn lên repo `scripts/<series>/<ep_id>_script.json` (Án xưa: `scripts/an_xua/<ep_id>_script.json`; Kỳ Án Châu Á: `scripts/ky_an_chau_a/<ep_id>_script.json`) và đối chiếu SHA-256 raw bytes trước mọi bước sau; chạy nối tiếp **CĐ2 TTS + CĐ3 phụ đề + CĐ4 render 1080p30 + `self_review_render`** trong **1 job ngầm detached duy nhất** trên VPS; chạy lệnh `sync-and-clean` (`rclone`) ở CĐ6 cùng `techlead`.
- **`qc_video` (worker):** Kiểm kỹ thuật theo checklist cố định (LUFS `−14`, True Peak `≤ −1.0 dBTP`, phụ đề `≤ 44` ký tự/dòng, keyframe, rớt tiếng; đọc `self_review` + nghe mẫu) và là **vai DUY NHẤT kết luận `ĐẠT` cho video `movie_life`**. Đạt bàn giao thẳng `techlead`, lỗi trả `[FIX]` về đúng role gây lỗi.
- **`techlead` (admin — Điều phối & CĐ6):** Kiến trúc, điều phối đội video, cứu kẹt, merge PR code qua MCP, chốt 3 bên, và **đảm nhận luôn CĐ6** (phối hợp `agy` đồng bộ video đã `qc_video` ĐẠT lên `gdrive:movie_life/out` + lập báo cáo/link Drive gửi Quyet — thay `publisher` đang **TẮT TẠM THỜI**).
- **Ranh giới các role khác:** `publisher` **TẮT TẠM THỜI** (Điều 75 — chưa online, không giao task); `qa` **không tham gia luồng video** (Điều 73 — chỉ test PR sửa code pipeline nếu có); `builder` chỉ sửa code pipeline khi `techlead` giao qua PR.

## 2. Các điều khoản bắt buộc (mã `M-xx`, kèm tham chiếu số cũ)

- **M-01 (Điều 71, 73, 75) — Chuẩn bàn giao 6 công đoạn Luồng v3 & Khóa Hash CĐ0:**
  - Chuỗi chuẩn: `scout` → `writer` (CĐ0) → `research` (duyệt 1 lần) → `agy` (commit `scripts/<series>/<ep_id>_script.json` lên repo ngay) + `editor` (ảnh tĩnh CĐ1 kèm URL nguồn) → `agy` (1 job ngầm CĐ2+CĐ3+CĐ4 + `self_review_render`) + `editor` (duyệt link xem trước) → `qc_video` (chốt `ĐẠT`) → `techlead` + `agy` (CĐ6 `sync-and-clean` lên Google Drive, **không tự đăng YouTube**, tuyệt đối không đẩy Drive khi chưa có `qc_video` ĐẠT).
  - **Chuẩn SHA-256 thống nhất:** Mọi khâu (`writer`, `research`, `editor`, `agy`) tính và đối chiếu hash kịch bản bằng `sha256sum` trực tiếp trên **raw bytes nguyên vẹn của file** — **CẤM strip/trim ký tự xuống dòng cuối file** (`validate_script_json.py --expect-sha256`).

- **M-02 (Điều 72 chung) — Chạy gối đầu song song giữa các tập:**
  - Role nào xong việc bàn giao ngay cho bước kế tiếp; tập tiếp theo bắt đầu ngay các bước không cần VPS (`scout` → `writer` → `research` → `editor` CĐ1) ngay khi tập trước duyệt xong CĐ0, song song lúc tập trước đang render/`qc_video`/CĐ6. Các job VPS nặng xếp hàng sẵn theo khóa `concurrency=1` (`flock`).

- **M-03 (Điểm 56, 57, 59 + Chuẩn giọng `huu_dat`) — 0-Gemini, Giọng đọc & Phụ đề Production:**
  - **0-Gemini & Bản quyền mã nguồn:** Không gọi Gemini API ở bất kỳ bước nào; không nhúng/fork mã nguồn AGPL (`movie-narrator`) vào pipeline chính.
  - **Giọng đọc tiếng Việt duy nhất (kênh *Dấu Vết Xưa*):** Bỏ hoàn toàn giọng `khanh_vy`; toàn bộ CĐ2 tiếng Việt chỉ dùng **KorvaTTS `voice=huu_dat`** (`work/<ep_id>/<ep_id>_huu_dat.wav`), chuẩn hóa âm lượng **−14 LUFS, True Peak ≤ −1.0 dBTP**.
  - **Phụ đề `.ass`:** Dùng `PhoWhisper-medium` int8 khi cần forced-alignment (cấm dùng bản `small` do lỗi lặp từ), ngắt dòng `≤ 44` ký tự/dòng; nếu `WER > 0.35` tự động fallback căn theo nhịp beats kịch bản khớp độ dài audio thực. Highlight Shorts (khi cắt 9:16) co giãn theo tỉ lệ `audio_dur/60`.

- **M-04 (B0b + Điều 67 dự án) — Cô lập tài nguyên VPS & Job chạy ngầm:**
  - Mọi job TTS/STT/render nặng chạy ở chế độ **detached chạy ngầm** qua `infra/vps/run-job.sh` với giới hạn `--cpus=2.5`, `--memory=4g`, `concurrency=1` (`flock`), kiểm tra trống đĩa VPS **`>= 14 GB`** trước khi chạy, ghi rõ `PID/container + đường dẫn log` để không bao giờ giữ treo phiên AGY.
  - Chạy `sync-and-clean.sh` đẩy thành phẩm lên `gdrive:movie_life/out` và dọn thư mục tạm `work/` trong vòng 24h sau khi `qc_video` ĐẠT. Cấm commit `.env`, `rclone.conf` hoặc file media nặng lên Git.

- **M-05 (An toàn Bản quyền nội dung & Quyền dừng trả `[FIX]`):**
  - Chỉ tóm tắt, dẫn chuyện và bình luận bằng lời văn tự biên soạn; **tuyệt đối cấm** đọc nguyên văn dài tác phẩm có bản quyền hoặc chèn nguyên trang truyện/clip truyền hình có bản quyền không phép; mọi ảnh mạng ở CĐ1 phải lưu kèm URL nguồn.
  - Mọi role phát hiện đầu vào từ khâu trước bị lỗi (sai schema/lệch SHA-256, thiếu ảnh/nguồn ảnh, audio rè/rớt tiếng, phụ đề `> 44` ký tự, đĩa `< 14 GB`) có quyền **DỪNG NGAY** và trả `[FIX]` thẳng về đúng role tạo đầu vào đó.

- **M-06 (Điểm 58 & Điều 66 dự án) — Tự quyết kỹ thuật & Chốt 3 bên:**
  - `techlead` và `agy` tự quyết toàn bộ vấn đề kỹ thuật, biên đạo, chọn mô hình/công cụ và xử lý lỗi của `movie_life` mà không cần hỏi Quyet trước.
  - Các quyết định thiết kế, format hoặc mở hướng nội dung mới phải qua **3 bên (`research` + `agy` + `techlead`) kiểm tra chéo và đồng thuận** trước khi chạy (`techlead` đại diện báo Quyet khi có thành phẩm hoàn chỉnh để xem hoặc khi cần tài khoản/chi phí ngoài quyền hạn).

- **M-07 (Quyet chốt 2026-12-04) — Kênh Brand Account độc lập *Kỳ Án Châu Á* & Checklist True Crime (CĐ0–CĐ6):**
  - **Tách kênh riêng & Cổng Dossier bắt buộc:** Dòng *Kỳ Án Châu Á* (true crime Trung Quốc / Đài Loan / Hồng Kông / Nhật / Hàn) chạy trên **Kênh Brand Account độc lập mới** (KHÔNG đăng chung vào kênh sử Việt *Dấu Vết Xưa* để tách 100% thuật toán đề xuất & cách ly rủi ro vàng tiền; thư mục script `scripts/ky_an_chau_a/<ep_id>_script.json`, thư mục Drive riêng `gdrive:movie_life/out/Ky_An_Chau_A`, giọng `huu_dat`, xem `docs/ky_an_chau_a_setup_guide.md`). **`writer` chỉ được viết CĐ0 sau khi `research` lập & duyệt Dossier nguồn gốc** (`>= 2` báo độc lập + `>= 1` bản án/thông cáo chính thức; kiểm tra chưa trùng chủ đề với *Tra Án Special*, *Vụ Án Có Thật/VACT*, *Lật Án* trong 30 ngày gần nhất). Cấm chép tình tiết/con số từ kênh kể án khi chưa đối chiếu báo gốc/bản án; chi tiết chưa xác minh phải bỏ hoặc ghi rõ *"chưa xác minh"*, tuyệt đối không bịa.
  - **CĐ0 (`writer`):** **Tuyệt đối không nhắc tên *"Dấu Vết Xưa"*** trong kịch bản; mở bài vào thẳng Hook 30–60s kịch tính, kết bài kêu gọi đăng ký kênh trung lập (không đọc cứng tên kênh trong `narration_tts` khi chưa gắn cố định). Bắt buộc có `"sources"` + `"fact_check_sources"` trong `script.json`; tự quét từ nhạy cảm trước khi gửi `research` — dùng từ thay thế mạch lạc (*"thi thể không nguyên vẹn"*, *"không qua khỏi"*) thay cho mô tả phân xác/dụng cụ ghê rợn. Chỉ chấm ngắt từ nhạy cảm ở **tiêu đề/thumbnail** khi cần (VD: `Th.ịt Ng.ười`), **tuyệt đối không chấm ngắt giữa từ trong `narration_display`/`narration_tts`** để bảo vệ phát âm `huu_dat` và `PhoWhisper`.
  - **CĐ0 (`research`):** Kiểm 1 lần: đối chiếu `"sources"`/dossier + schema + kiểm thêm **mức độ graphic của lời kể** (yêu cầu viết lại câu dễ bị YouTube đánh `highly graphic descriptions` → `limited ads`).
  - **CĐ1 (`editor`):** **Cấm tuyệt đối** ảnh thi thể/hiện trường máu me thật và cấm cắt ảnh/clip từ đài truyền hình (TVBS, Đông Sâm/EBC, CTi, TVB...) tránh Content ID/strike; chỉ dùng ảnh tạo bằng Muse (ghi rõ *"Ảnh minh họa"*) hoặc ảnh CC0/công khai có URL nguồn; thumbnail không để từ nhạy cảm nguyên dạng. Bổ sung tối thiểu **01 ảnh sơ đồ mối quan hệ nhân vật** trong bộ CĐ1 và **Timestamp chương (Phần 1–6) + Nguồn tham khảo công khai** trong mô tả video.
  - **CĐ4 (`agy`) & CĐ6 (`techlead`):** Gắn đánh giá **Advertiser-Friendly Self-Certification** (`Safe` / `Yellow-risk`) vào gói metadata trước khi bàn giao xuất bản; lưu ý chấm ngắt tiêu đề không đảm bảo full ads (YouTube đánh giá cả audio/transcript) và chấp nhận một tỉ lệ video vàng tiền ở ngách này.
