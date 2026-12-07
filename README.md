# Movie Life — Automated Video & Shorts Studio (Cập nhật: 2026-12-07)

Dây chuyền sản xuất video dài (1080p) và YouTube Shorts (9:16) tự động theo **Luồng v3**, chạy trên VPS kết hợp dàn bot chuyên môn trên Muse Hub.

## 1. Luồng sản xuất v3 (`Scout` → `Writer` → `Research` → `Editor` → `AGY` → `QC Video` → `CĐ6`)

1. **CĐ0 — Kịch bản (`scripts/` & `src/movie_life/validate_script_json.py`):**
   - `Scout` săn đề tài kèm bằng chứng xu hướng → `Writer` viết `script.json` (có `beats[].section`, `shorts_candidates`, `proper_names_for_pronunciation_glossary`) → `Research` kiểm nguồn & schema 1 lần.
2. **CĐ1 — Ảnh tĩnh (`Editor`):**
   - Chuẩn bị bộ ảnh theo từng beat (ghi rõ nguồn URL kiểm tra bản quyền).
3. **CĐ2 — Giọng đọc & Phiên âm trước TTS (`benchmarks/korva_long_tts.py` & `src/movie_life/text_norm.py`):**
   - Tách riêng luồng chữ đọc TTS qua `normalize_vi_tts()` + `assets/pronounce_dict.json` (`DNA` → `đi en ây`, `FBI` → `ép bi ai`, hỗ trợ trường `"tts"` trong `proper_names_for_pronunciation_glossary`), giữ nguyên chữ gốc đẹp trên phụ đề `.ass`.
   - Tự động kích `acompressor` khi crest factor cao và chuẩn hóa `-14 LUFS` / `TP <= -1.0 dBTP`.
4. **CĐ3 & CĐ4 — Căn chỉnh STT, Dựng Ken Burns & Tự kiểm (`benchmarks/render_long_episode.py` & `src/movie_life/render.py`):**
   - Căn từng từ bằng `PhoWhisper-medium` (khớp đồng bộ với `normalize_vi_tts`), xuất `.ass` (`<= 44` ký tự/dòng) & `.srt`.
   - Tự xuất mục lục **YouTube Chapters (`<stem>_chapters.txt`)** bắt đầu từ `00:00` dựa trên `beats[].section` và cắt kèm Shorts 9:16 từ `shorts_candidates`.
   - `self_review_render()` kiểm tra codec, âm lượng, độ trôi phụ đề, độ mượt chuyển động, trích 5 frame kiểm tra và đo độ phủ lời bình (`narr_share` & `max_silent_gap_sec`, đã trừ intro/outro).
5. **CĐ5 & CĐ6 — Duyệt Kỹ thuật & Phát hành (`QC Video` → `Techlead` / `AGY`):**
   - `QC Video` chốt ĐẠT → đồng bộ gói chuẩn cuối lên Google Drive (`rclone`) và đẩy video lên YouTube ở chế độ **Riêng tư (`private`)** kèm thumbnail (tự nén `< 2 MB` JPEG) + `--chapters` qua `/opt/data/scripts/upload_youtube.py`.

## 2. Chạy kiểm thử

```bash
PYTHONPATH=src:benchmarks /opt/hermes/.venv/bin/python -m unittest discover -s tests
```

Quy tắc chi tiết từng vai trò xem tại [AGENTS.md](./AGENTS.md) và [PROJECT_RULES.md](./PROJECT_RULES.md).
