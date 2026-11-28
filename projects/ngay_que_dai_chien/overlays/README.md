# Hand-Drawn Overlay Assets (`overlays/`)

Engine `ngay_que_dai_chien` hỗ trợ chồng lớp **PNG RGBA 1920x1080** vẽ tay (smear, impact frame đen-trắng, sóng xung kích, bụi mực...) trực tiếp lên khung hình Cairo trước bước fade-to-black và title card.

> **Lưu ý Git:** `.gitignore` của dự án chặn `*.png` để không đẩy media nặng lên repo. **KHÔNG commit file `.png`**. Chỉ commit `manifest.json` và mã nguồn sinh overlay (`engine/handdrawn_fx.py`). Các file PNG procedural được sinh deterministic theo seed ngay trước lúc render.

## 1. Quy ước thư mục & đặt tên

```text
overlays/
  README.md
  S07/
    manifest.json
    frame_01946.png   # (không commit lên git)
    frame_01950.png   # (không commit lên git)
    ...
```

- **Độ phân giải chuẩn:** `1920x1080`, định dạng **PNG 32-bit RGBA** (nền trong suốt `alpha=0` ở vùng muốn giữ hình nhân vật Cairo bên dưới; nền đặc `alpha=255` cho impact frame đen-trắng).
- **FPS:** `30 fps` (khớp `storyboard_pilot.json`).
- **Đánh số frame (`frame_indexing`):**
  - `"absolute"` (mặc định): tên file theo số frame tuyệt đối của pilot (`frame_<abs_idx:05d>.png`, ví dụ `S07` bắt đầu ở `64.0s` = `frame_01920.png`).
  - `"relative"`: tên file tính từ `0` (`frame_00000.png`, `frame_00001.png`, ...), engine tự cộng `start_frame` trong `manifest.json`.
- **Cờ `replace_flash`:** đặt `"replace_flash": true` cho các impact frame đen-trắng để tắt lớp flash trắng mặc định (`0.72 * state.flash`) khỏi đè mờ nét mực.

## 2. Hướng dẫn cho họa sĩ vẽ tay (Tahoma2D / Blender Grease Pencil)

1. Tạo project canvas **1920x1080**, **30 fps**, nền trong suốt (**Transparent / Film -> Transparent** trong Blender).
2. Vẽ các keyframe FX (smear lưỡi liềm, impact frame âm bản, tia sét/sóng xung kích) theo đúng mốc thời gian của shot (ví dụ `S07`: `64.0s–69.5s`, va chạm ở `65.0s` = frame `1950`, hit-stop 6 frame `1950..1955`).
3. Xuất chuỗi ảnh **PNG RGBA** (chỉ cần xuất các frame có nét vẽ, không cần xuất frame trống):
   - **Tahoma2D:** `File -> Output Settings -> File Format: png`, bật alpha, prefix `frame_`, padding 5 chữ số.
   - **Blender Grease Pencil:** `Output Properties -> PNG + RGBA`, đặt Output path `.../overlays/<SHOT_ID>/frame_#####`.
4. Thả các file `.png` vào `overlays/<SHOT_ID>/` và tạo/cập nhật `manifest.json` (có thể liệt kê `replace_flash: true` cho các frame impact). Engine sẽ tự động phát hiện cả các file `frame_NNNNN.png` không liệt kê trong `frames`.

## 3. Sinh overlay procedural & Render

Sinh bộ overlay S07 (18 keyframe: 4 smear + 6 impact + 8 shockwave) ra thư mục làm việc:

```bash
python3 -m engine.handdrawn_fx --shot S07 --out-dir /tmp/s07_overlays/S07 --seed 2026
```

Render kèm overlay bằng `render_pilot.py`:

```bash
python3 render_pilot.py \
  --out /tmp/s07_test.mp4 \
  --start 64.0 --end 69.5 \
  --synth-audio \
  --overlays-dir /tmp/s07_overlays \
  --check
```

Hoặc để `render_pilot.py` tự sinh overlay S07 ngay trước khi render:

```bash
python3 render_pilot.py \
  --out /tmp/s07_test.mp4 \
  --start 64.0 --end 69.5 \
  --synth-audio \
  --overlays-dir /tmp/s07_overlays \
  --generate-overlays \
  --check
```

Khi chạy qua `./render_pilot.sh` trên VPS B0b, script đã tự gắn `--overlays-dir /tmp/ngay_que_overlays --generate-overlays` (nằm trong container tạm `--rm`, tự dọn sạch sau khi render xong và không vướng quyền `root` trên host). Để dùng bộ overlay vẽ tay riêng, truyền `--overlays-dir <đường_dẫn>` vào `./render_pilot.sh`.
