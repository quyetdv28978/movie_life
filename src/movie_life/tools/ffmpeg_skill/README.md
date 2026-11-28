# ffmpeg-skill `check.py` — vendored (chỉ lấy check + phụ thuộc tối thiểu)

## Nguồn

- Upstream: https://github.com/kajisho5/ffmpeg-skill
- Tag cố định: **v4.26.1** (commit `9d7cd9d53984e9f1746cea638ccaff2e52a1fa47`)
- Giấy phép: **MIT** — xem `LICENSE-ffmpeg-skill` (Copyright (c) 2026 kajisho5)
- `contract_version`: **2.0** (theo upstream `docs/design-decisions.md`:
  "`contract_version` is `2.0`")

## Lấy gì, không lấy gì

Lấy (vendored nguyên văn, không sửa):

| File | Vai trò |
| --- | --- |
| `check.py` | Pre-delivery compliance check: duration, frame size/aspect, fps, codec, pixel format, colour, file size, loudness, true peak theo bảng platform |
| `_platforms.py` | Bảng platform duy nhất (youtube/shorts/reels/tiktok/…): `lufs -14 ± 2`, `tp -1.0 dBTP (+0.1 dB tolerance)` cho youtube |
| `_common/` (toàn bộ package) | Thư viện dùng chung của `check.py` (`probe`, `emit`, `runner`, …). `_common/__init__.py` là facade re-export toàn bộ graph — tách lẻ từng module sẽ fork upstream, nên vendor nguyên package. Đây vẫn là "tối thiểu": không lấy `export.py`, review page, `loudness.py`, demo, test, Node, MCP server |

Không lấy / không đổi:

- `export.py`, review page, các script khác của skill.
- Không cài Node. Không thay `render.py` (trừ sửa loudnorm ở #627),
  không đụng PhoWhisper B1b / Điều 57.

## Cách dùng

CLI giữ đúng upstream:

```bash
python3 check.py <mp4> --platform youtube|reels [--content]
```

- Mặc định fast (không `--content`, ~1–2 s): kiểm tra spec + loudness/true peak.
- `--content` (bản final trước phát hành): thêm black/frozen/silence/
  dropout/flash/first-frame từ các pass decode thêm — chậm hơn, chỉ chạy
  1 lần trên bản final.
- Exit code 1 khi có row FAIL; xem bảng PASS/WARN/FAIL in ra.

Wrapper Python (gọi sau `self_review_render`):

```python
from movie_life.tools.ffmpeg_skill import check_delivery, review_with_check

report = check_delivery(mp4_path)                                   # fast, youtube
report = check_delivery(mp4_path, platform="reels", content=True)   # final
both = review_with_check(mp4_path, "1920x1080")                    # review + check
```

`report["status"]` là `"pass"` / `"fail"` / `"error"`; `report["checks"]`
giữ toàn bộ rows upstream, `report["check"]` giữ nguyên document JSON.
WARN (ví dụ: thiếu subtitle track vì phụ đề ASS đã burn-in) không làm
fail delivery — chỉ FAIL mới fail.

## Lưu ý bảo mật — CVE-2026-8461 ("PixelSmash")

Upstream `doctor` cảnh báo **CVE-2026-8461** (MagicYUV decoder heap
out-of-bounds write, **CVSS 8.8**), đã fix ở ffmpeg **8.0.3 / 8.1.2 / 9.0**
(không có bản fix cho 7.x/6.x). VM hiện tại dùng ffmpeg **8.1.2** nên đã
có fix. Pipeline này **không decode nguồn MagicYUV lạ** (chỉ decode
mp4/wav do chính pipeline sinh ra) nên rủi ro thấp. Khi nâng base image /
Docker B0b: kiểm tra `ffmpeg -version` >= 8.1.2 (hoặc 9.0) trước khi chạy,
và không đưa file MagicYUV không rõ nguồn vào pipeline.
