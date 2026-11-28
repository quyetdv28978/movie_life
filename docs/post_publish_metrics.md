# Bộ Đo Sau Đăng (Post-Publish Metrics — B6/B7)

Ghi số liệu từ YouTube Studio vào [metrics_tracker.csv](./metrics_tracker.csv) ở 3 mốc: **24h**, **72h**, và **7 ngày**.

## Chỉ số cốt lõi
- **Viewed vs. Swiped Away (%)** (Shorts): mục tiêu MVP >= 65% xem tiếp.
- **3s Retention (%)**: mục tiêu >= 75% (nếu thấp -> sửa hook 3 giây đầu).
- **Avg Percentage Viewed (%)**: mục tiêu Shorts >= 85% (video 60s).
- **CTR (%)** (video dài): mục tiêu >= 5%.
- **Comment / 1000 views**: đo sức hút câu hỏi CTA cuối video.
- **Copyright / Monetization status**: `clean` | `claim` | `limited`.

## Quy tắc hành động
- 3s Retention < 65% -> viết lại hook & cảnh mở đầu stickman.
- Rơi mạnh giữa video (15–35s) -> cắt nhịp câu dài, thêm biến chuyển hình ảnh mỗi 3–4 giây.
- Bất kỳ `claim` nào -> rà lại clip/nhạc, tuyệt đối không nhân bản công thức đó.
