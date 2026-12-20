# Một Ý Đổi Đời • sach_vi Shorts

Chạy riêng theo mã tập, không thay bộ dựng mặc định của các kênh. Nhân vật kính tròn áo cam trong phòng sách xuyên suốt, dọc 1080×1920 ở 60 fps. Chỉ chèn bảng ở những đoạn lời cần minh họa. HOLD Public.

## Đầu vào từng tập

Tạo `episodes/<ep_id>.json` theo cấu trúc của `episodes/sapiens.json`. Dùng mã chữ thường, số, gạch ngang hoặc gạch dưới. Mỗi tập có thư mục master riêng gồm `<tên>-60fps.mp4` chứa AAC đã duyệt, `huu_dat.wav` KorvaTTS Hữu Đạt mono PCM16 44100 Hz cho khẩu hình và `sync.json` của chính WAV đó. Xác nhận giọng ở CĐ2 trước khi khóa hash. Lấy SHA-256 nguyên file bằng `sha256sum`, riêng aac_sha256 lấy phần sau dấu bằng của `ffmpeg -v error -i <master.mp4> -map 0:a:0 -c:a copy -f hash -`.

Sync chứa rate, wav_sha256, cuts (khung đầu mỗi cảnh và khung kết thúc loại trừ), cue_frames (khung đầu từng cue) và captions (mảng dòng mỗi cue). Khai báo lại cuts trong config để đối chiếu. Không dùng lại âm thanh hay lịch cảnh Sapiens. Mỗi cảnh có một cặp [hình, nhãn] trong beats. Chọn money, network, bridge cho bảng và book, elephant, company, question, answer cho cảnh thường. Điền title, author, footer theo sách. Có thể bỏ moves và wrap. Nếu cần, moves đổi cặp khung cũ/mới bên trong cảnh, wrap ngắt lại dòng theo chỉ số cue từ 0, giữ nguyên lời. Giới hạn 21 ký tự/giây, 28 ký tự/dòng, hai dòng/cue.

## Kiểm tra

Python 3.12 với Pillow 10.2, DejaVu, Node 24, FFmpeg và ffprobe. Dùng [Lemo-Opuscar 439b98a](https://github.com/lemomo-ai/lemo-opuscar/tree/439b98af08b04400f8fd8a8dd19cd773c0c96532) ngoài repo. Công cụ kiểm hash wb.js và lib.js trước khi gọi Node.

```bash
dir=experiments/sapiens_ink
python3.12 -B -m unittest discover -s "$dir"
python3.12 -B "$dir/verify.py" sapiens work/m40_review_v1/host60_v2/13777 "$preview"
```

Thư mục preview chứa plan.json và Sapiens-ink-1080p60.mp4 SHA-256 `6d40b3e3e1c7ef4fb52539a40770830db19cd1457fa2881430c96c78dddfbb58`. Chỉ đối chiếu mẫu, không dựng lại.

Với tập mới, truyền lệnh sau cho runner theo M-04, dùng thư mục đầu ra chưa tồn tại trong work/. Kiểm tra lại plan, AAC, khung hình và PTS trước khi bàn giao QC.

```bash
python3.12 -B "$dir/run.py" "$ep_id" "$master" "$out" --lemo /opt/data/workspace/lemo-opuscar
python3.12 -B "$dir/verify.py" "$ep_id" "$master" "$out"
```
