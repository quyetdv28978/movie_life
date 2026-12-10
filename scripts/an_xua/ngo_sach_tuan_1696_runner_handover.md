# Bàn giao runner Template A Highlight — Dấu Vết Xưa, Khoa thi 1696 (#6028 / #6047)

Quyet duyệt 14:43 10/12: Dấu Vết Xưa dùng Template A Highlight Khoa thi 1696
(`sample_a_highlight_1696_2s5_1080p30.mp4`), giọng Hữu Đạt. Tập đầu tiên:
`ngo_sach_tuan_1696`, Long 16:9, 40 beat × 15s = 600s.

## 1. Đã bàn giao gì

| Hạng mục | Nội dung |
|---|---|
| Sidecar evidence | `scripts/an_xua/ngo_sach_tuan_1696_evidence_sidecar.json` |
| CĐ0 (không sửa, M-01) | `scripts/an_xua/ngo_sach_tuan_1696_script.json` — SHA-256 `a419ac8c043b286b6235f89c72ad51c50f7805dd1bbb5196339b24149b6ba969` |
| Mẫu đã duyệt | `scripts/an_xua/ngo_sach_tuan_1696_sample_script.json` — SHA-256 `10c817c0e23e2028e51176cebc4f9253c97e05503c7abf1010151d04f5d343e4` |
| Giọng | KorvaTTS `huu_dat` |
| Bộ ảnh nền (CĐ1) | Trên VPS: `work/ep1_6027/ngo_sach_tuan_1696/cd1_images/` (quy ước theo `render_t_runner --assets-dir work/<ep_id>/cd1_images`) |
| Công nghệ clip (A) | Render bằng code `motion_templates` (PIL/ffmpeg, **0-Gemini**); KHÔNG dùng ngoại lệ M-03 (đang TẠM DỪNG theo #3105) |

## 2. 4 beat Template A (trần 4 beat/tập, #3922/#3930)

Highlight của mẫu duyệt được **neo lại nguyên văn** theo lời thoại của
script chính (không copy word-range của mẫu — mẫu viết lại lời thoại nên
range cũ sai trên script chính). Pins/links/doc_source giữ nguyên từ mẫu
đã duyệt, id remap theo số beat mới.

| Beat | Mục | Highlight (nguyên văn script chính) | Word-range | Motion |
|---|---|---|---|---|
| 8 | Nhân vật | Ông biên soạn phần sau bộ Đại Việt sử ký toàn thư, Bản kỷ tục biên | [18, 33] | red_string |
| 12 | Gửi gắm | đem hình dáng giấy đóng quyển thi của con mình cho Sách Tuân biết | [13, 26] | red_string |
| 16 | Kỳ thi | lấy những quyển thi bị đánh hỏng của con trai Lê Hy, đưa cho các quan giám khảo, bảo họ phê lấy đỗ | [6, 28] | red_string |
| 25 | Lời phê | tội hai người như nhau, vậy mà chỉ mình Ngô Sách Tuân bị trị | [26, 39] | red_string |

36 beat còn lại dùng visual bed gốc (`build_b4_visual_bed`) + ảnh CĐ1,
không thêm beat (A).

## 3. Lệnh runner (support nối job VPS, concurrency=1)

```sh
# CĐ2 TTS trước (mẫu theo Wave 1 #6035), rồi pre-render motion:
PYTHONPATH=src python3 -m movie_life.motion_templates plan \
  --script-json scripts/an_xua/ngo_sach_tuan_1696_script.json \
  --sidecar-spec scripts/an_xua/ngo_sach_tuan_1696_evidence_sidecar.json \
  --out-dir work/ep1_6027/ngo_sach_tuan_1696/motion_out \
  --images-dir work/ep1_6027/ngo_sach_tuan_1696/cd1_images \
  --stt-json work/ep1_6027/ngo_sach_tuan_1696/phowhisper_stt.json \
  --clip-sec 2.5
```

`--clip-sec 2.5` để khớp đúng mẫu đã duyệt
(`sample_a_highlight_1696_2s5_1080p30.mp4`, 2.5s, 1080p30).
Có `--stt-json` thì sync gate lên Tier-1 PhoWhisper
(`phowhisper_word_timestamps`); không có thì gate Tier-2
(`tts_beat_phrase_fallback`), ngưỡng |Δ| ≤ 1.0s.

`doc_image` trong sidecar là tên file CĐ1 dự kiến (`beat08.png`,
`beat12.png`, `beat16.png`, `beat25.png`); editor đối chiếu file CĐ1
thật trên VPS theo `doc_image_note` (mô tả tranh trong mẫu). Nếu tên
thật khác thì sửa `doc_image` trong sidecar này — KHÔNG sửa script CĐ0
đang khóa M-01. Nếu file ảnh chưa có, `render_evidence_beat` vẫn chạy
(dossier không ảnh), đúng như mẫu đã duyệt.

## 4. Kết quả smoke-test (chạy local 10/12, không ảnh CĐ1, không STT)

- Lệnh: như mục 3 với `--out-dir /tmp/builder_6028_motion_out`
  (không `--images-dir`, không `--stt-json`).
- 4/4 clip render xong: `motion_clips/beat{08,12,16,25}_evidence.mp4`,
  1920×1080@30, 2.5s mỗi clip (~500 KB/clip).
- Sync gate: 4/4 `pass`, Tier-2 fallback, `abs_delta_sec = 0.0`.
- `motion_plan.json`: `evidence_beats_count: 4`,
  `script_sha256` vẫn `a419ac8c…` (CĐ0 không đổi, M-01 giữ).
- SHA-256 clip: beat08 `267b1dc1…`, beat12 `438e2e37…`,
  beat16 `462e6b04…`, beat25 `4994a66d…`.
- Harness: `PYTHONPATH=src python3 -m unittest
  tests.test_motion_templates_and_thumbnail` — **3/3 OK**.

## 5. Việc tiếp theo (không thuộc Builder)

1. Support/AGY: chạy CĐ2 TTS `huu_dat` + pre-render trên VPS theo lệnh
   mục 3 (đợi lock Wave 1 nhả, concurrency=1), rồi CĐ3–CĐ4 theo pipeline
   #6027.
2. Sync Drive riêng (không Public) → QA QC tạm (#6032/#6033) → TechLead
   trình Quyet duyệt từng tập. **Tuyệt đối không đăng Public khi Quyet
   chưa duyệt chính tập đó.**
