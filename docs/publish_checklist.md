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

## 3. Chất Lượng Kỹ Thuật
- [ ] Âm lượng voiceover ~ -14 LUFS, không rè/clip, nhạc nền duck -22 dB.
- [ ] Phụ đề khớp tiếng, không bị che bởi UI YouTube Shorts (safe margin dưới >= 360px).
- [ ] 3 giây đầu có hook rõ ràng (cả hình lẫn tiếng).
- [ ] Đã kiểm tra `Copyright Check` của YouTube Studio ở chế độ `Unlisted` -> 0 cảnh báo.

## 4. Dọn Dẹp VPS (B0b)
- [ ] Thành phẩm đã đồng bộ lên Drive/R2 (`sync-and-clean.sh <ep>`).
- [ ] Thư mục `work/<ep>` đã xóa, dung lượng trống VPS >= 14GB.
