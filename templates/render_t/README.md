# render(t) templates — M-13 (#4511)

Hai template `window.render(t)` 0-token, đúc theo M-13: đổi fixture là đổi
nội dung, không sửa code template. Mỗi template là **một file HTML tự chứa**
(Canvas 2D, 1920x1080, không phụ thuộc ngoài, không gọi mạng), nhận fixture
JSON qua `?fixture=` và thời gian qua `?t=`.

| Template | Kênh | Giọng (M-11) | File | Fixture mẫu 45s |
|---|---|---|---|---|
| `telestrator` | Bóng Đá Việt | ZeroTTS · Tiến Đạt (`tiendat`) | `telestrator.html` | `telestrator_fixture.json` |
| `sketchnote` | Một Ý Đổi Đời | KorvaTTS · Hữu Đạt (`huu_dat`) | `sketchnote.html` | `sketchnote_fixture.json` |

Không chạm các template của AGY (#4505): `visual-investigation`,
`halftone-dossier`, `archive-lighttable`, `exploded-teardown`.

## Chạy thử fixture

```sh
# từ gốc repo movie_life
python3 -m http.server 8123 &
# mở trình duyệt:
# http://127.0.0.1:8123/templates/render_t/telestrator.html?t=22.5
# http://127.0.0.1:8123/templates/render_t/sketchnote.html?t=22.5
```

Chụp 5 frame + kiểm seek deterministic (Chromium headless):

```sh
python3 templates/render_t/check_frames.py   # frame PNG ra /tmp/render_t_frames
```

Kết quả chạy xem `TEST_EVIDENCE.md` (bảng sha256 + pixel stats).

## Schema fixture (chung cả 2 template)

```json
{
  "template": "telestrator",
  "title": "Tiêu đề hiện trên thanh đầu",
  "channel": "Bóng Đá Việt",
  "voice": "tiendat",
  "duration_sec": 45.0,
  "sample": true,
  "beats": [
    {"id": "b1", "section": "Mở đầu", "start_sec": 0, "end_sec": 9,
     "narration_display": "Câu thoại tiếng Việt có dấu đầy đủ.",
     "narration_tts": "Câu thoại tiếng Việt có dấu đầy đủ."}
  ],
  "word_timestamps": [
    {"word": "Câu", "start": 0.2, "end": 0.55}
  ],
  "cues": { "...theo từng template..." }
}
```

Quy ước bắt buộc (test trong `tests/test_render_t_templates.py` kiểm):

- `beats` liền mạch từ 0 tới `duration_sec`; `word_timestamps` đơn điệu tăng,
  nằm trong beat, và nối lại đúng `narration_display` từng beat (dạng
  PhoWhisper `word/start/end`).
- Mọi chữ hiện trên hình phải ở đủ lâu theo cổng tốc độ đọc
  (`render.required_reading_seconds`, công thức `latin/15 + 0.45s`, ngưỡng
  `> 21 CPS` là lỗi): beat 9s cho ~100 ký tự, nhãn/node theo `duration_sec`
  của chính nó.
- Giọng khóa theo M-11: telestrator `tiendat`, sketchnote `huu_dat`.

### Cues riêng telestrator

```json
"cues": {
  "freeze_label": {"text": "ĐÓNG BĂNG KHUNG HÌNH", "at_sec": 0.0, "duration_sec": 45.0},
  "players": [{"id": "X3", "name": "Tuấn Anh", "number": 8, "team": "home", "x": 42, "y": 50}],
  "passes": [{"from": "X3", "to": "X5", "at_sec": 18.0, "duration_sec": 2.5, "label": "Chuyền xuyên tuyến"}],
  "highlights": [{"player": "X4", "at_sec": 9.0, "duration_sec": 9.0, "label": "Quốc Bảo · số 10", "stat": "Chuyền chính xác 92%"}],
  "labels": [{"text": "Phản công 3 chạm", "at_sec": 18.0, "duration_sec": 9.0, "x": 50, "y": 81}]
}
```

- `players`: `x/y` 0–100 trên sa bàn; `team` `home` (xanh) / `away` (đỏ).
- `passes`: mũi tên cong Bézier vẽ dần theo `t`, bóng chạy theo đầu mũi tên,
  nhãn hiện trong lúc chuyền + 3s sau.
- `highlights`: vòng vàng khóa cầu thủ (nhịp đập là hàm sin thuần của `t`),
  nhãn tên + số liệu.
- Sa bàn là freeze-frame tĩnh; mọi chuyển động chỉ là chú thích vẽ thêm.

### Cues riêng sketchnote

```json
"cues": {
  "title": {"text": "Bắt đầu nhỏ, đều đặn mỗi ngày", "at_sec": 0.0, "duration_sec": 45.0},
  "nodes": [{"id": "n1", "title": "1 · Bắt đầu nhỏ", "text": "Chỉ cần 10 phút...",
             "x": 20, "y": 62, "at_sec": 9.0, "duration_sec": 36.0}],
  "edges": [{"from": "n0", "to": "n1", "at_sec": 9.0, "duration_sec": 2.0}]
}
```

- `nodes`: `x/y` 0–100 trên trang giấy; khung vẽ tay vẽ dần (nét marker),
  chữ hiện sau khi khung vẽ xong; node `n0` là ý chính ở giữa-trên.
- `edges`: mũi tên cong nối các node, vẽ dần theo `t`.

## SFX cue (timeline Foley)

`telestrator_sfx.json` / `sketchnote_sfx.json`: danh sách
`{t, type, gain?, duration?, pan?}` — **chỉ dùng tên preset có sẵn** trong
`src/movie_life/tools/procedural_sfx.py` (`PRESET_BUILDERS`: `click`,
`clack`, `whoosh`, `thump`, `ding`, `pop`, `heartbeat`, `pen_scratch`,
`marker_stroke`, `dossier_stamp`). Render WAV thật bằng:

```python
from movie_life.tools.procedural_sfx import render_sfx_timeline_wav
render_sfx_timeline_wav(events, total_duration_sec=45.0, out_wav=Path("foley.wav"))
# -> 48kHz stereo PCM16, test kiểm events_rendered + độ dài trong test_render_t_templates.py
```

## Tính deterministic của `window.render(t)`

- Cùng `t` cho cùng frame: mọi chuyển động là hàm thuần của `t`
  (nội suy, `sin(t)`, PRNG seed cố định `mulberry32`); **không**
  `Date.now()`, không random không seed, không timer.
- Seek được bất kỳ `t`: gọi `window.render(t)` trực tiếp sau khi fixture tải
  xong (`window.__renderReady === true`, lỗi tải fixture ghi vào
  `window.__renderError`).
- Kiểm chứng: `check_frames.py` chụp lại `t=22.5` hai lần, yêu cầu SHA-256
  của PNG giống hệt nhau.

## Render MP4 trên VPS (dành cho AGY, #4505)

Template chỉ đúc khung hình; AGY tích hợp vào render VPS (khung
`window.render(t)` frame-by-frame, giọng thật CĐ2 + SFX timeline trên +
`qc_video` ĐẠT + Drive Preview). Builder không render MP4 mẫu bằng giọng
thật và không đăng YouTube. Font: template dùng stack
`"Be Vietnam Pro", "DejaVu Sans", sans-serif` — máy render nên cài
Be Vietnam Pro từ `assets/fonts/` để chữ khớp thiết kế (nếu không sẽ
fallback sang DejaVu Sans, dấu tiếng Việt vẫn đúng).

## Đã test / chưa test

Xem `TEST_EVIDENCE.md` (tự sinh lại bởi `check_frames.py` mỗi lần chạy).
