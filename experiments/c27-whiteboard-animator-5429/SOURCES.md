# SOURCES.md — C27 whiteboard-animator sample (Hub #5429)

Mẫu nội bộ, $0, không đăng video. Mọi hình dùng trong mẫu này đều có license
sạch (Public Domain / ISC / MIT). KHÔNG dùng nguồn NC / ND / SA, KHÔNG dùng
Storyset bản miễn phí (phải ghi nguồn Freepik).

## Hình nguồn

| File | Nguồn | License | Dùng làm gì |
|---|---|---|---|
| `sources/psf-fan-electric.png` | Wikimedia Commons — `File:Fan (Electric) (PSF).png`, Pearson Scott Foresman, https://commons.wikimedia.org/wiki/File:Fan_(Electric)_(PSF).png | **Public Domain** (`PD-ScottForesman`, `PD-author`) | Bản vẽ quạt bàn 4 cánh, nét đen trắng. Toàn bộ scene dựng từ ảnh này (threshold B/W + resize); 4 bộ phận tách ra thành `part1..4_*.png` |
| `sources/lucide-fan.svg` | Lucide — icon `fan`, https://raw.githubusercontent.com/lucide-icons/lucide/main/icons/fan.svg | **ISC** | Khung cánh quạt (pinwheel 3 cánh); render thành emblem góc trái trên của `scene.png` |
| Nét vẽ tay Rough.js | Rough.js — https://github.com/rough-stuff/rough, `npm install roughjs` | **MIT** | Vòng tròn đánh số ①②③④, gạch dưới tiêu đề — sinh ops JSON rồi vẽ bằng PIL (`gen_rough.js` → `rough_ops.json`); vòng marker tô nền trắng để số đọc được trên nền đen |
| Chữ (DejaVu Sans) | Font hệ thống `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf` | **Bitstream Vera / Arev** (tự do) | Tiêu đề + nhãn 4 bộ phận |

## 4 bộ phận (tách từ bản vẽ PSF, Public Domain)

| # | Bộ phận | File tách | Vùng crop trên ảnh PSF gốc (1825×2134) |
|---|---|---|---|
| 1 | Cánh quạt | `part1_blades.png` | (650,150)–(1650,1350): cụm cánh + trục giữa |
| 2 | Lồng quạt | `part2_cage.png` | (1150,30)–(1825,950): vòng ngoài + nan lồng |
| 3 | Mô-tơ | `part3_motor.png` | (250,500)–(850,1100): vỏ mô-tơ tối màu sau cánh |
| 4 | Công tắc | `part4_switch.png` | (480,1700)–(950,2010): lẫy công tắc mặt trước đế + phích cắm |

Cả 4 bộ phận đều có đủ, đạt chuẩn nhận diện trong mẫu — **không thiếu bộ phận nào**,
không cần phương án dự phòng nhờ editor vẽ mới 4 stills.

## Nguồn đã thử nhưng KHÔNG dùng (ghi lại để khỏi thử lại)

- **OpenClipart** (`openclipart.org/search/json/`): endpoint JSON hiện trả về trang
  HTML (12 KB, không còn JSON) — không lấy được file. Không dùng nguồn nào từ đây.
- **Wikimedia Commons, tìm "electric motor cross section / squirrel cage induction
  motor diagram"**: kết quả toàn sách/PDF quét cũ (Internet Archive), không có sơ đồ
  mô-tơ rời rạc nào license sạch, tiện tách. Vỏ mô-tơ trong bản vẽ PSF đã đủ cho
  mẫu nội bộ nên không trích thêm từ PDF.
- **Wikimedia Commons, tìm "rotary switch diagram"**: kết quả là sơ đồ HAER / bằng
  sáng chế / ký hiệu IEEE 315, không có hình công tắc quạt rời rạc phù hợp.
  Công tắc trong mẫu = lẫy trên đế quạt PSF (crop part4); dòng 4 chú thích
  dùng vòng tròn ④ (icon núm xoay Rough.js cũ đã bỏ theo #5464).
- **IconPark**: không dùng — đường dẫn SVG thử (`packages/iconpark/svg/fan.svg`)
  trả 404; Lucide đã đủ làm khung cánh quạt.
- **Storyset / VideoScribe / Doodly / DrawKit Pro**: không dùng, không mua
  (theo brief #5429).

## Công cụ

| Công cụ | Phiên bản | License | Ghi chú |
|---|---|---|---|
| whiteboard-animator | 0.1.1 (PyPI) | MIT | `pip install whiteboard-animator`; render CPU, không API key |
| Rough.js | 5.x (`npm install roughjs`) | MIT | Thống nhất nét vẽ tay cho marker/underline/núm |
| ffmpeg / ffprobe | hệ thống | GPL/LGPL | Kiểm tra duration, trích still cuối |
