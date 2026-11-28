# Checklist Xuất Bản (movie_life)

Chạy đủ checklist này trước khi chuyển video từ `Unlisted` sang `Public`:

## 1. Cổng Bản Quyền & An Toàn Kiếm Tiền
- [ ] Hình ảnh mặc định là stickman / minh họa gốc / stock có bản quyền sạch (CC0 / thương mại).
- [ ] Nếu có clip phim: mỗi đoạn ngắn <= 3.5 giây, không giữ audio gốc kéo dài, luôn đi kèm bình luận phân tích (transformative).
- [ ] Giọng đọc TTS dùng model có license thương mại sạch (KorvaTTS Apache-2.0 / VieNeu v3 Turbo Apache-2.0 — **KHÔNG** dùng Edge-TTS cho video bật kiếm tiền).
- [ ] Nhạc nền & SFX từ YouTube Audio Library / CC0, lưu nguồn vào `artifacts/<ep>/credits.txt`.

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
