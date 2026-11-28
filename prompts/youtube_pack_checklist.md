# Checklist YouTube Pack cho `movie_life` (Trích xuất từ `youtube-agent-skill`)

> **Phạm vi áp dụng:** Chỉ trích xuất checklist & quy tắc Việt hóa cho luồng `movie_life` (phong cách **Thiết Review**, kịch bản 60s ~200 từ, dọc 9:16). **Không** cài nguyên pack 11 skill và **không** chạy `hookscore.py` / `title.py` bản gốc cho tiếng Việt (regex ASCII chẻ chữ có dấu làm sai số liệu).

---

## 1. Top 5 Công Thức Hook (Phong cách Thiết Review — 60s, ~200 từ)

> Mọi con số/khẳng định trong kịch bản thật **bắt buộc qua factcheck B1c** trước khi dùng. Các ví dụ dưới đây **CHƯA qua B1c**, chỉ minh họa cấu trúc, không dùng nguyên văn.

1. **Contrarian Flip (Lật ngược quan điểm)**
   - *Ví dụ:* "Ai cũng bảo Parasite là phim về giàu và nghèo. Nhưng Bong Joon-ho nói nó là phim về mùi — và mùi mới là thứ chia cắt hai gia đình."
2. **The Teardown (Mổ xẻ)**
   - *Ví dụ:* "Tôi mổ xẻ 6 cảnh đắt nhất của Parasite — và cảnh thứ tư là nơi cả bộ phim lật mặt."
   - *Ràng buộc:* Phải nêu rõ đã mổ xẻ cái gì và bao nhiêu mục.
3. **The Mistake (Sai lầm của người xem)**
   - *Ví dụ:* "Bạn xem Parasite mà chỉ nhớ cú twist cuối thì đã bỏ lỡ nửa bộ phim."
4. **The Statistic (Con số)**
   - *Ví dụ:* "Parasite thu 263 triệu đô từ kinh phí chỉ 11 triệu — nhưng con số đáng sợ nhất lại không nằm ở phòng vé."
5. **The List (Danh sách đếm)**
   - *Ví dụ:* "3 chi tiết Bong Joon-ho giấu trong Parasite mà 90% khán giả xem lần đầu đều bỏ qua."
   - *Ràng buộc:* Số đếm phải chính xác, mỗi mục khác nhau về bản chất.

---

## 2. Nhóm Khá (Dùng được, không vào Top 5)

- **The Question:** Đặt đúng câu hỏi khán giả muốn tìm lời giải.
- **The Comparison:** Đặt 2 phim / 2 cách kể chuyện cạnh nhau để đối chiếu.
- **The Reveal:** Hứa hẹn khung hình/chi tiết bất ngờ — **phải chiếu thật trong 20s đầu**, không cliff giả.
- **The Direct Address:** Khoanh đúng nhóm khán giả mục tiêu ngay câu đầu.
- **The Insider:** Góc nhìn soi chi tiết ẩn mà ít người để ý.

---

## 3. Nhóm Yếu (Không dùng mặc định)

- **The Clock:** Hứa hẹn giới hạn thời gian (hợp video hướng dẫn hơn phê bình phim).
- **I Tried It:** Cần thí nghiệm thật có chi phí/rủi ro.
- **The Stack:** Ghép công cụ theo tên, không hợp review phim.
- **The Origin:** Chỉ dùng tối đa **1 lần/kênh** (kể nguồn gốc chính mình).
- **The Deadline:** Chỉ hợp tập gắn tin tức có mốc ngày tháng kiểm chứng được (ngày ra mắt, ngày rời nền tảng...).
- **The Impossible Claim:** Rủi ro clickbait cao, khó chứng minh kịp trong format 60s.

---

## 4. Nhóm Có Điều Kiện

- **The Superlative:** Phải nêu rõ đã thắng hạng mục/giải thưởng/tiêu chí gì.
- **The Warning:** Chỉ dùng khi cái giá/hệ quả nêu ra thật sự lớn.
- **Before and After:** Cần hình ảnh đối chiếu rõ ràng trước/sau.
- **The Receipt:** Cần screenshot/bằng chứng thật.
  - *Lưu ý bản quyền:* Still phim gốc chịu ràng buộc bản quyền. **Chưa chốt pháp lý** giới hạn "tối đa 1–2 still gắn luận điểm phê bình" (Hub task `#548` không tồn tại; [publish_checklist.md](../docs/publish_checklist.md) hiện chỉ mặc định stickman / minh họa gốc / stock sạch, hoặc clip `<= 3.5s` kèm bình luận transformative). Không tự ý dùng still phim gốc khi chưa có xác nhận pháp lý.

---

## 5. Quy Tắc Hook & 5 Tiêu Chí Chấm Tay (Bắt buộc)

- **Độ dài & nhịp:** Câu mở đầu **~15–20 từ**. Ý chính phải xuất hiện trong **0–3s đầu** (theo [script_review_60s.md](./script_review_60s.md)), câu mở hoàn chỉnh gọn trong **~5–8s**.
- **3 việc hook phải làm:**
  1. Xác nhận đúng chủ đề/tiêu đề video.
  2. Mở một câu hỏi chưa đóng được ngay.
  3. Chứng minh video có payoff (không tóm tắt suông — hook chỉ tóm tắt sẽ bị rò retention).
- **Factcheck:** Mọi số liệu và khẳng định đều phải qua **B1c** trước khi đưa vào kịch bản.
- **5 tiêu chí chấm tay** (lấy tên từ `hookscore.py`, bỏ regex tiếng Anh):
  1. `SPECIFICITY` — Có con số, tên riêng hoặc chi tiết cụ thể thay cho tính từ chung chung.
  2. `ADDRESS` — Gọi trực diện người xem ("bạn", "nếu bạn từng...") ở ngay phần mở đầu.
  3. `STAKES` — Cho thấy cái giá hoặc điều khán giả sẽ bỏ lỡ nếu lướt qua.
  4. `CURIOSITY` — Cắt bỏ phần tự trả lời, giữ lại khoảng trống tò mò.
  5. `BREVITY` — Đọc to gọn trong một hơi (~15–20 từ; biên 9–24 từ).
- **Không dùng điểm số làm cổng PASS/FAIL:** `hookscore.py` chỉ là **heuristic, không phải predictor** — điểm thấp là tín hiệu xem lại câu chữ, điểm cao không bảo đảm view.

---

## 6. YT-Package (Tiêu đề + Thumbnail — B6)

- Ghép đôi **title + thumbnail** thành một cụm: **không lặp chữ** giữa tiêu đề và chữ trên ảnh.
- Chữ trên thumbnail (hoặc cover): **`<= 3` từ**, tối đa **2 từ IN HOA**.
- Độ dài tiêu đề: **desktop ~55–60 ký tự**, **mobile ~38–40 ký tự**.
- **Shorts dọc 9:16:** Ưu tiên cover / on-screen text **`<= 3–4` từ**, không lặp tiêu đề.
- Quy tắc `no-number` (hạn chế nhồi số vào tiêu đề) chỉ là khuyến khích, **không phạt cứng**.

---

## 7. YT-Shorts (Bổ sung prompt B3, không thay B3/ffmpeg)

- Giữ đủ **3 tiêu chí chọn đoạn highlight**:
  1. Mở ý trọn vẹn.
  2. Có bước ngoặt / cao trào.
  3. Kết câu chốt rõ ràng.
- Thêm **on-screen text 2s đầu** khác lời thoại + thiết kế **loop point** mượt ở cuối đoạn.
- **BỎ** bước crop `16:9 -> 9:16` (video `movie_life` xuất sẵn dọc 9:16).
- Độ dài mỗi highlight scale theo tỉ lệ `audio_dur / 60` (~15–20s/short, theo Điều 59).

---

## 8. YT-Retention (B6/B7 — Chỉ dùng sau khi có video `Live` / `Unlisted`)

- Khi chạy `retention.py` đọc CSV từ YouTube Studio, **bắt buộc truyền `--duration 60`** (mặc định `HOOK LEAK` 30s tương đương nửa video 60s, bị sai ngưỡng).
- Đối chiếu theo [post_publish_metrics.md](../docs/post_publish_metrics.md):
  - **3s Retention `>= 75%`** (dưới 65% sửa hook & cảnh mở đầu).
  - Rà **slide vùng 15–35s** để cắt nhịp câu dài / thêm biến chuyển hình ảnh.
  - Theo dõi kèm **Viewed vs. Swiped Away `>= 65%`** (chỉ số này không có trong CSV retention).

---

## 9. YT-Viral (`research` quét đối thủ)

- Chỉ đọc **public listing** (không đăng nhập, không chạm credentials).
- Xếp hạng outlier theo **bội số trên median lượt xem của chính kênh đó**, yêu cầu **`>= 4` video/kênh**, chạy `swipe.py --min 2.0`.
- `classify()` chỉ khớp regex tiếng Anh → tiêu đề tiếng Việt bắt buộc **phân loại TAY** theo bảng 21 công thức ở mục 1–4.
- **Lưu ý diễn giải:** Nhãn công thức chỉ là nhận định về cách đặt chữ trong tiêu đề, **KHÔNG phải nguyên nhân video viral** — khi báo cáo **không viết** *"video X viral nhờ công thức Y"*.
