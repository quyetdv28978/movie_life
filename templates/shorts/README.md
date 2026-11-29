# Shorts packaging template — HTML/Playwright + ffmpeg (#808, per #806)

Đường đóng gói **chính** cho video dọc movie_life (AGY chốt hướng, TechLead
kiểm tra chéo Điều 58). Đầu vào: danh sách cảnh + audio thuyết minh +
`narration_display` + timing PhoWhisper-medium. Đầu ra: video dọc **1080x1920**.

## Chạy thử (Parasite mẫu)

```bash
cd <repo>
PYTHONPATH=src python3 -m movie_life.template \
  --scenes templates/shorts/parasite_sample_scenes.json \
  --audio ../movie_life/voices/korva-tts/sample_60s_khanh_vy.wav \
  --script ../movie_life/benchmarks/parasite_ep01_script.json \
  --out /tmp/parasite_template_test.mp4 \
  --work-dir /tmp/movie_template_work --review
```

* `--audio`: giọng **KorvaTTS khóa cứng**. Không có fallback edge-tts ở bất
  cứ đâu trong template này.
* `--music`: file nhạc nền **CC0** (tùy chọn). Khi có, nhạc bị duck xuống
  -18 dB dưới giọng đọc rồi mới loudnorm.
* `--stt-words`: word timestamps JSON của PhoWhisper-medium (B1b). Khi có và
  WER ước lượng ≤ 0,35 thì phụ đề căn theo timing STT thật; ngược lại fallback
  về beats kịch bản đã scale theo độ dài audio thật (Rule 59b).
* `--work-dir`: giữ lại frames/clips/ASS để QA kiểm tra (`--keep-frames`
  giữ cả PNG từng cảnh).

## Pipeline

1. `validate_scenes`: nhịp cảnh 2,5–4,0 s/cảnh, liên tục từ 0, không khe hở.
2. Hai lớp HTML 1080x1920 cho mỗi cảnh (`scene.html`): lớp nền (ảnh +
   color grade + vignette + scrims) và lớp UI trong suốt (progress bar +
   tiêu đề hook trong 3 s đầu + nhãn cảnh + time label). Chụp bằng
   Playwright nếu có, nếu không dùng headless Chromium `--screenshot`
   (cùng HTML, cùng kết quả).
3. Mỗi ảnh nền thành clip Ken Burns (ffmpeg zoompan, đổi chiều xen kẽ),
   rồi composite lớp UI tĩnh lên trên (overlay SAU zoompan) — UI không bao
   giờ bị zoom cắt (#826), nối các clip bằng concat demuxer.
4. Trộn narration + nhạc nền, loudnorm **-14 LUFS**, true peak ≤ **-1,0 dBTP**
   (guard đo lại file đã encode, cùng helper với `render.py` B2/B3).
5. Burn phụ đề ASS từ `narration_display` (không bao giờ lấy text STT),
   tối đa 2 dòng/cue, 26 ký tự/dòng ở khổ dọc — cùng guard chống tràn khung
   của lỗi phụ đề Parasite #461 (`render.self_review_render`).
6. `--review`: cổng tự kiểm tra sau render (ffprobe + âm lượng + ASS +
   keyframe giữa cue dài nhất).

## Quy tắc (brief #808)

* **lumreels CHỈ là lớp đóng gói tùy chọn sau này** — khi research xác nhận
  license + bằng chứng trial. Template này KHÔNG tích hợp lumreels.
* **KHÔNG render puppet 3D (RicksClips)** làm visual chính.
* **KHÔNG đụng container #793** (`parasite-short-render`) đang sửa phụ đề.
* Font: Be Vietnam Pro (phụ đề + UI) / Montserrat Bold (tiêu đề hook),
  vendored ở `templates/shorts/fonts/` (OFL-1.1). Cài vào fontconfig để
  libass burn được: `cp templates/shorts/fonts/*.ttf ~/.local/share/fonts/`
  rồi `fc-cache -f`.
* Ảnh `sample:*` trong scene list là placeholder gradient (ghi rõ SAMPLE),
  đứng chỗ cho ảnh B4 FastSD thật — không phải visual production.

## Định dạng scene list

```json
{"episode_id": "ep_parasite_60s", "hook_title": "Hai nhà, một con dốc",
 "scenes": [{"start_sec": 0.0, "end_sec": 3.16,
             "image": "sample:beat1", "label": "Bán hầm vs biệt thự",
             "grade": "teal"}]}
```

`image` là đường dẫn file thật, hoặc `sample:<key>` để sinh placeholder.
`grade` là `teal` hoặc `amber`. Research gửi danh sách cảnh thật thay cho
file mẫu này khi xong (task song song).
