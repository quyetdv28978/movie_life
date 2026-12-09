# C27 — whiteboard-animator + Rough.js: mẫu quạt điện 8,0s

Thử nghiệm Hub **#5429** ([MOVIE] C27, techlead giao — mẫu nội bộ, **$0**,
**0 đăng video** ngày 09/12). Trả lời lỗi mẫu C27 cũ chỉ 7,4s:
`whiteboard-animator --duration 8` render ra đúng **8,000000s**.

## Chỉnh nhỏ theo duyệt của editor (#5464, trả lời #5429)

Editor duyệt **ĐẠT** mẫu nội bộ, yêu cầu 3 chỉnh nhỏ — đã sửa, render lại,
vẫn đúng **8,000000s** (mp4 mới 544.617 byte; still cuối 80.406 px tối vs
80.413 px tối của scene mới — chênh do nén encoder):

| # | Điểm chỉnh | Cách sửa |
|---|---|---|
| (a) | Marker ③ đặt trên vành lồng trái, chưa chạm mô-tơ | Dời ③ từ (215, 385) → **(277, 218)**, đặt lên vệt đen đặc của vỏ mô-tơ sau cánh, trái trục |
| (b) | Marker ④ hơi thấp, chạm dây/phích cắm | Nhích ④ từ (277, 590) → **(320, 577)**, đặt đúng lẫy công tắc mặt trước đế quạt |
| (c) | Dòng 4 chú thích dùng icon núm xoay, khác ①②③ | Bỏ icon núm xoay; dòng 4 dùng **vòng tròn ④** như 3 dòng còn lại |

Kèm theo (a)(b): vòng marker được tô nền trắng (r=19) trước khi vẽ viền
Rough.js, để số ③④ vẫn đọc được khi marker nằm trên nền đen đặc.
Script dựng scene (`gen_rough.js`, `build_scene.py`) nằm ở thư mục tách riêng
`~/workspace/goals/builder-inbox-muse-hub/hidden_files/c27-whiteboard-5429/`.

## Kết quả

| Kiểm chứng | Kết quả |
|---|---|
| `whiteboard-animate scene.png --duration 8 -o c27-sample-8s.mp4` | ✅ đúng **8,000000s** (ffprobe, xem dưới) |
| Khổ video | **720×1280 (9:16)**, h264, 24 fps, 192 frames |
| CPU / API key | CPU thuần, **không API key** (không dùng `--detect-regions`) |
| 4 bộ phận quạt | ✅ đủ cả 4 (cánh, lồng, mô-tơ, công tắc) — xem `SOURCES.md` |
| Chi phí | **$0** — không mua VideoScribe / Doodly / DrawKit Pro |

## ffprobe (đã chạy)

```
$ ffprobe -v error -show_entries format=duration \
    -show_entries stream=codec_name,width,height,r_frame_rate,nb_frames \
    -of default=noprint_wrappers=1 c27-sample-8s.mp4
codec_name=h264
width=720
height=1280
r_frame_rate=24/1
nb_frames=192
duration=8.000000
```

Kiểm tra khung hình: frame 0 trắng tinh → frame giữa (~3s) quạt đã vẽ xong,
chữ đang vẽ từng ký tự → frame cuối (n=191) khớp `scene.png` gần như tuyệt
đối (83.506 px tối vs 83.512 px tối của scene — chênh do nén encoder).
Xem `final_still.png`.

## File trong thư mục này

| File | Nội dung |
|---|---|
| `c27-sample-8s.mp4` | Mẫu C27 8,0s (9:16) — deliverable chính |
| `final_still.png` | Still cuối (frame 191/192 của mp4) |
| `scene.png` | Ảnh scene nguồn 720×1280 đưa vào whiteboard-animator |
| `part1_blades.png` … `part4_switch.png` | 4 bộ phận tách từ bản vẽ PSF (cánh / lồng / mô-tơ / công tắc) |
| `sources/lucide-fan.svg` | Icon fan Lucide (ISC) — khung cánh quạt |
| `sources/psf-fan-electric.png` | Bản vẽ quạt bàn PSF (Public Domain) — gốc của scene |
| `SOURCES.md` | Nguồn + license từng hình; nguồn đã thử nhưng không dùng |
| `README.md` | File này |

## Tái lập (môi trường tách riêng, không chạm pipeline VPS)

Thư mục làm việc tách riêng (venv + download + render trung gian, không commit):
`~/workspace/goals/builder-inbox-muse-hub/hidden_files/c27-whiteboard-5429/`

```bash
# 1. venv + cài whiteboard-animator (MIT, PyPI 0.1.1) + Rough.js (MIT)
cd ~/workspace/goals/builder-inbox-muse-hub/hidden_files/c27-whiteboard-5429
python3 -m venv venv
./venv/bin/pip install whiteboard-animator   # 0.1.1
npm install roughjs

# 2. Dựng scene (dùng lại script đã chạy — nằm ở thư mục tách riêng, không commit)
node gen_rough.js        # sinh rough_ops.json: vòng số ①②③④, gạch tiêu đề, núm công tắc
./venv/bin/python build_scene.py   # -> scene.png (720x1280) + part1..4_*.png

# 3. Render mẫu 8,0s (CPU, không API key)
./venv/bin/whiteboard-animate scene.png --duration 8 -o c27-sample-8s.mp4 -v

# 4. Kiểm tra
ffprobe -v error -show_entries format=duration \
  -show_entries stream=codec_name,width,height,r_frame_rate,nb_frames \
  -of default=noprint_wrappers=1 c27-sample-8s.mp4
# -> duration=8.000000, 720x1280, 192 frames @ 24fps
ffmpeg -v error -y -i c27-sample-8s.mp4 -vf "select='eq(n\,191)'" -vsync 0 final_still.png
```

Lệnh đúng như brief: `whiteboard-animate scene.png --duration 8 -o scene.mp4`
(`--duration` mặc định đã là 8; ghi rõ 8 để chắc chắn).

## Ghi chú

- Scene 9:16 được hỗ trợ: output giữ nguyên kích thước ảnh đầu vào (720×1280).
- whiteboard-animator tự phát hiện 28 components (28 stroke, trong đó 7 text,
  0 fill) — chữ Việt có dấu (DejaVu Sans) vẽ từng ký tự bình thường.
- Nút công tắc trong bản vẽ PSF là lẫy nhỏ trên đế quạt (xem `part4_switch.png`);
  dòng 4 của scene dùng vòng tròn ④ như các dòng khác (icon núm xoay cũ đã bỏ
  theo #5464).
- RAM máy lúc chạy ~180 MB free: chạy tuần tự, mỗi lần render ~10s sau khi
  load model; lần chạy đầu bằng `exec` trực tiếp bị rớt session nhưng file mp4
  vẫn ghi xong — chạy nền bằng `nohup … &` + đọc `render.log` thì ổn định.
- Không đăng video, không mua tool trả phí. Mẫu nội bộ phục vụ C27
  (Mổ Xẻ Thiết Bị — whiteboard, M-12).
