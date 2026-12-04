# Checklist Xuất Bản (movie_life)

Chạy đủ checklist này trước khi chuyển video từ `Unlisted` sang `Public`:

## 1. Cổng Bản Quyền & An Toàn Kiếm Tiền
- [ ] Hình ảnh mặc định là stickman / minh họa gốc / stock có bản quyền sạch (CC0 / thương mại).
- [ ] Nếu có clip phim: mỗi đoạn ngắn <= 3.5 giây, không giữ audio gốc kéo dài, luôn đi kèm bình luận phân tích (transformative).
- [ ] Giọng đọc TTS dùng model có license thương mại sạch (KorvaTTS Apache-2.0 / VieNeu v3 Turbo Apache-2.0 — **KHÔNG** dùng Edge-TTS cho video bật kiếm tiền). Nếu dùng `srt2speech` + Piper (`gopipertts`) cho nháp/B-roll, chỉ dùng `vi_VN-vais1000-medium` (CC BY 4.0); **CẤM** `vivos-x_low` (CC BY-NC-SA 4.0) và **KHÔNG** dùng `25hours_single-low` (Unknown).
- [ ] Nhạc nền & SFX từ nguồn có license thương mại rõ ràng (YouTube Audio Library / CC0), lưu nguồn vào `artifacts/<ep>/credits.txt` (**KHÔNG** dùng `myinstants.com` vì ToS chỉ cho `personal, noncommercial use`, cấm phân phối/khai thác thương mại).
- [ ] **Nếu có dùng MiniMax H3 (đã kiểm chứng `LICENSE` ngày 02/08/2026):**
  - **Applicable Territory (Vùng áp dụng):** Toàn cầu **trừ Mỹ, EU, Anh (UK), và Hàn Quốc**.
  - **Điều V.4 + A.1:** Cấm dùng hoặc hiển thị cả **Works** lẫn **Output** ngoài Applicable Territory — **KHÔNG** dùng H3 cho video/kênh phát hành công khai nhắm tới Mỹ/EU/Anh/Hàn Quốc hoặc phân phối toàn cầu không giới hạn vùng.
  - **Điều A.12:** Bắt buộc ghi chú AI (AI disclosure) khi phát hành công khai.
  - **Điều IV.1:** Doanh thu > 20 triệu USD/năm cần xin phép bằng văn bản.
  - **Điều IV.2:** Hiển thị `'MiniMax H3'` trên sản phẩm thương mại.

## 2. Độ Chính Xác Nội Dung (Fact-Check)
- [ ] Đã chạy `factcheck_plot` đối chiếu Wikipedia + Wikidata (+ TMDB nếu có).
- [ ] Tên phim, năm phát hành, đạo diễn, tên nhân vật đúng chính tả.
- [ ] Không spoil đoạn kết vô duyên nếu là phim trinh thám/twist.

## 3. Chất Lượng Kỹ Thuật & Checklist CĐ5 (`qc_video`)
- [ ] Âm lượng voiceover `−14 LUFS` (`±1.0 LU`), `True Peak ≤ −1.0 dBTP`, không rè/clip/rớt tiếng; nhạc nền (nếu có) duck chuẩn.
- [ ] Phụ đề `.ass`: `WrapStyle: 0`, tối đa `2` dòng/cue, `≤ 44` ký tự/dòng (`16:9`) / `≤ 28` ký tự/dòng (`9:16`), safe margin Shorts không bị che bởi UI.
- [ ] Gate tự động `self_review_render`: `sync_check.status == "pass"` — đối chiếu `.ass` với `tts_report.json` chunks (hoặc STT anchors), độ lệch `|Δ| = |t_sub − t_voice| ≤ 1,0s` ở mọi chunk (nếu `|Δ| > 1,0s` thì FAIL ngay).
- [ ] **Nghe kiểm khớp chữ–tiếng bắt buộc (`qc_video` — quyết `#2897`):** Nghe trực tiếp và kiểm tra khớp chữ burn-in với giọng đọc thật tại **tối thiểu 4 mốc `30s`, `150s`, `300s`, `450s`** (hoặc mốc sát cuối tập nếu thời lượng `< 450s`). Phát hiện bất kỳ mốc nào **lệch `> 1,0s`** phải **DỪNG NGAY và trả `[FIX]`** về `agy` (CĐ3/CĐ4), tuyệt đối không kết luận `ĐẠT`.
- [ ] 3 giây đầu (sau intro kênh nếu có) có hook rõ ràng cả hình lẫn tiếng; keyframe/chuyển động mượt (`motion_check == "pass"`).
- [ ] Đã kiểm tra `Copyright Check` của YouTube Studio ở chế độ `Unlisted` -> 0 cảnh báo.

## 4. Dọn Dẹp VPS (B0b) & Lưu Trữ CĐ6
- [ ] Thành phẩm đã đồng bộ lên Drive/R2 (`sync-and-clean.sh <ep>`), giữ nguyên thư mục ảnh gốc `04_Anh_Review/cd1_images/` trên Drive để tái render khi cần.
- [ ] Thư mục tạm `work/<ep>` trên VPS đã xóa, dung lượng trống VPS `>= 14 GB`.
