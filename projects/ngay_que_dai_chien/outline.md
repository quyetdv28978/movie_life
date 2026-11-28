# Ngày Que Đại Chiến (`ngay_que_dai_chien`)

- **Quyết định chốt 3 bên:** Hub `#550` / `#557` / `#565` / `#566` / `#568` / `#569` (2026-11-28, Điều 58).
- **Thể loại:** Animation 2D stick-figure combat không lời (KHÔNG dùng pipeline thuyết minh Parasite B1/B1b/B2/phụ đề).
- **Nhân vật:** **Que Vàng** vs **Que Đỏ** (bối cảnh sa mạc đá hoàng hôn, cột đá cổ đổ nát).
- **Engine chính (CHỐT):** Tự code 2D skeletal animation bằng **Python + PyCairo + Pillow (PIL) + FFmpeg**, chạy thuần CPU trong Docker B0b (`2.5 CPU / 4GB RAM`, không GPU).
  - Yêu cầu kỹ thuật: `1920x1080` (1080p), `30 fps`, keyframe pose interpolation, hit-stop, smear frame, impact flash, camera shake, bụi/mảnh đá bay.
  - Minh bạch chất lượng: đạt phong cách stick-fight stylized gọn mượt, không mô phỏng 100% vẽ tay từng frame như Jhanzou.
  - **Không dùng:** `kaomei/stickman-video-director`, `SyedBahjat/claude-stickman-shorts` (chưa xác minh), AI video local. `Canvas/SVG + HyperFrames` chỉ là phương án dự phòng cho shot motion graphics HTML phức tạp (theo chốt `#558`/`#561`).

## Dàn ý bản đầy đủ 5–6 phút (Beat 0–5, đã sửa cờ bản quyền)

| Beat | Thời gian dự kiến | Nội dung chính | Ghi chú bản quyền |
|---|---|---|---|
| **Beat 0** | 0:00–0:25 | **Chạm mặt:** Sa mạc hoàng hôn, gió cát thổi ngang, Que Vàng và Que Đỏ đối diện nhau, trống taiko dồn nhịp. | Gốc |
| **Beat 1** | 0:25–1:30 | **Đấu tay không mở màn:** Khởi đầu cận chiến tốc độ vừa → nhanh, thăm dò thế đánh. | Gốc |
| **Beat 2 (SỬA)** | 1:30–3:00 | **Phá địa hình / sập cột đá:** Đấm hụt làm nứt đất thành rãnh sâu, hất đối thủ văng trúng cột đá khiến cột gãy đổ, bụi đá mù mịt, hai bên đổi thế trận tận dụng địa hình vỡ. | **BỎ HẲN** đòn "bẻ gãy kiếm bằng tay không" |
| **Beat 3** | 3:00–4:20 | **Bùng aura:** Hai bên tích tụ nội lực, ánh sáng/aura bùng lên xé màn bụi cát. | Gốc |
| **Beat 4 (SỬA)** | 4:20–5:10 | **Cận chiến xuyên bão cát & đọ lực phá vành đá:** Giao tranh tốc độ cao xuyên cơn bão cát, đòn đọ lực tạo sóng xung kích phá sập vành đá đấu trường; nhạc chuyển từ taiko sang metal đúng cao trào. | **BỎ HẲN** "phân thân vây đánh" / 1-vs-nhiều |
| **Beat 5** | 5:10–6:00 | **Kết hòa:** Cả hai kiệt sức cùng ngã xuống giữa đấu trường đổ nát, màn hình tối dần, hiện dòng `TO BE CONTINUED...`. | Gốc |

## Phạm vi Pilot 60–90 giây (Làm trước để duyệt)

- **Mục tiêu:** Kiểm chứng phần combat khó nhất (va chạm, phá địa hình, sập cột đá, bụi đá, hit-stop, smear, impact flash, camera shake) trước khi scale lên bản full 5–6 phút.
- **Cấu trúc Pilot (~75 giây, xem chi tiết tại `storyboard_pilot.json`):**
  1. **Beat 0 (ngắn, 0:00–0:14):** Chạm mặt sa mạc hoàng hôn, gió cát, vào thế thủ.
  2. **Beat 2 mới (0:14–1:04):** Cận chiến phá địa hình — đấm hụt nứt đất thành rãnh, phản đòn hất văng vào cột đá, cột đá gãy sập, bụi đá mù mịt, lao tiếp trên mảng đá vỡ.
  3. **Kết mở (1:04–1:15):** Đòn đối kích cuối, hai võ sĩ trụ thế giữa đống đổ nát, hiện `TO BE CONTINUED...`.
- **Cửa duyệt:** Builder code → AGY review/merge & render Docker B0b trên VPS → offload Drive → QA test độc lập (Điều 62) → TechLead duyệt → báo Quyet duyệt đạt mới mở rộng full 5–6 phút.

## Lưu trữ & Pháp lý Audio

- **Repo Git (`movie_life`):** `projects/ngay_que_dai_chien/` — chỉ lưu code, outline, storyboard JSON, `audio_plan.json`; **KHÔNG commit media nặng** (`.mp4`, `.wav`, `.mp3`, frame PNG).
- **Output VPS:** `/opt/data/workspace/movie_life/infra/vps/out/ngay_que_dai_chien/`
- **Offload Google Drive:** `gdrive:movie_life/out/ngay_que_dai_chien/`
- **Nguồn nhạc/SFX hợp lệ (TechLead duyệt pháp lý #569):**
  - **YouTube Audio Library** (ưu tiên nhất, đã clear Content ID; track CC-BY ghi credit trong mô tả).
  - **Mixkit Free License** (thương mại, không cần ghi nguồn; kiểm tra nhãn Restricted từng asset).
  - **Pixabay Content License** (thương mại; bắt buộc lưu link tải + license certificate làm bằng chứng).
  - **Freesound** (CHỈ dùng `CC0` / `CC-BY`; **LOẠI** `CC-BY-NC`).
  - **CẤM:** dùng track của video mẫu (RWBY, Wadaiko Matsuriza...), bán/phân phối lại file gốc.
  - **Chuẩn xuất âm thanh:** loudnorm `-14 LUFS` / `-1.5 dBTP`. Phải chốt đủ track + link + license trong `audio_plan.json` **trước** khi render bản pilot nộp duyệt.
