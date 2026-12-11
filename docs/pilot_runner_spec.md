# Spec Runner Pilot Dùng Chung — Gói Clip Động CĐ1 & Sidecar Evidence (`#6825`)

- **Phạm vi:** 3 ứng viên pilot:
  1. `ky_an_chau_a_trieu_tac_hai` (lane `ky_an_chau_a`, Long `16:9`, 40 beat / ~600s, giọng M-11 `VieNeu v3 Turbo · Thanh Bình`)
  2. `flow2_whatif_earth_stops_face_full` (lane `wowfacts`, Short/Vertical `9:16`, 22 beat / ~165s, giọng M-11 `VieNeu v3 Turbo · Hải Đăng`)
  3. `flow2_whatif_earth_stops_face_full60` (lane `wowfacts`, Short/Vertical `9:16`, 8 beat / ~60s, giọng M-11 `VieNeu v3 Turbo · Hải Đăng`)
- **Chính sách áp dụng:** M-01 (khóa SHA-256 raw bytes CĐ0, không sửa script đã khóa), M-03 (`0-Gemini` tuyệt đối), M-04 (job VPS detached `concurrency=1`, `--cpus=2.5 --memory=4g`, đĩa trống `>= 14 GiB`), M-08 (**HOLD Public** — chỉ sync Drive review, cấm đăng Public khi Quyet chưa duyệt), M-11 (khóa giọng theo kênh), M-12 (cấm slideshow ảnh tĩnh Ken Burns thuần), M-16 (**0 intro / 0 outro**).
- **Trạng thái phiên `#6825`:** Chỉ chốt + ghi spec; **KHÔNG tự chạy pilot**.

---

## 1. Phân vai CĐ1 → Pre-render → CĐ2–CĐ4

| Vai | Phần việc thuộc vai | Không làm |
| --- | --- | --- |
| **`editor`** | 1. Tạo & khóa **bộ ảnh tĩnh CĐ1** (`beat01.png..beatNN.png`, kèm `relationship_diagram_m07.png` & `thumbnail_layer1.png` nếu thuộc Kỳ Án) + manifest ảnh tĩnh có SHA-256 từng file.<br>2. Soạn/đối chiếu **sidecar Evidence** (`<ep_id>_evidence_sidecar.json`): map `doc_image`, `doc_source`, `doc_title`, `highlight_text`, `highlight_word_range`, `pins`/`links` (hoặc cấu hình `hud` cho What-If sau khi `research #6811` chốt CĐ0). | **KHÔNG** render `.mp4`, **KHÔNG** chạy job VPS, **KHÔNG** sửa raw bytes CĐ0. |
| **`agy` / `support`** | 1. Xác minh SHA-256 CĐ0 + manifest ảnh tĩnh + sidecar Evidence trên VPS.<br>2. Pre-render **gói clip động CĐ1** (`motion_clips/*.mp4`) từ ảnh tĩnh khóa + sidecar (hoặc ghép clip Flow 3D đã duyệt).<br>3. Đóng gói `work/<ep_id>/incoming/manifest_cd1.json` chuẩn `movie_life.pipeline` (`schema_version: 1`, `kind: "motion_clip"`).<br>4. Chạy job ngầm CĐ2–CĐ4 + `self_review_render` (0 intro/0 outro) → sync Drive review (HOLD Public). | **KHÔNG** đăng Public, **KHÔNG** mạo danh `qc_video` chốt CĐ5 ĐẠT. |

---

## 2. Schema Sidecar Evidence (`<ep_id>_evidence_sidecar.json`)

Thiết kế tương thích đồng thời với:
- `src/movie_life/motion_templates.py` (`pre_render_episode_motion` / `render_evidence_beat`),
- `src/movie_life/tools/render_t_runner.py` (`compile_script_to_render_t` cho `visual-investigation`),
- `src/movie_life/pipeline.py` (yêu cầu mọi sidecar JSON có trường chuỗi `template` không rỗng).

### 2.1. Trường bắt buộc ở cấp root

| Trường | Kiểu | Bắt buộc | Quy tắc |
| --- | --- | :---: | --- |
| `schema_version` | `int` | Có | Chính xác `1`. |
| `ep_id` | `string` | Có | Khớp chính xác `ep_id` trong CĐ0. |
| `lane` | `string` | Có | Slug M-15: `"ky_an_chau_a"` hoặc `"wowfacts"`. |
| `template` | `string` | Có | Chuỗi không rỗng: `"A"` (Bàn Hồ Sơ Động — Kỳ Án) hoặc `"D_HUD"` (What-If HUD 9:16). |
| `script_sha256` | `string` (64 hex) | Có | `sha256sum` raw bytes của `work/<ep_id>/<ep_id>_script.json` (không strip newline). |
| `cd1_still_manifest_sha256` | `string` (64 hex) | Có | `sha256sum` raw bytes của manifest ảnh tĩnh CĐ1 mà `editor` đã khóa. |
| `resolution` | `string` | Có | `"1920x1080"` (`ky_an_chau_a`) hoặc `"1080x1920"` (`wowfacts`). |
| `fps` | `int` | Có | `30`. |
| `beats` | `array<object>` | Có | Mảng cấu hình theo beat (1-based `beat` khớp CĐ0). |

### 2.2. Trường bắt buộc trong mỗi phần tử `beats[]`

| Trường | Kiểu | Bắt buộc | Quy tắc |
| --- | --- | :---: | --- |
| `beat` | `int` (1-based) | Có | Khớp `beats[].beat` trong CĐ0 (`1..40`, `1..22`, hoặc `1..8`). |
| `section` | `string` | Có | Khớp `beats[].section` trong CĐ0. |
| `evidence` | `object` | Có (lane `ky_an_chau_a`) | Block dựng Template A (`render_evidence_beat`). |
| `hud` | `object` | Có (lane `wowfacts`) | Block dựng HUD/chuyển động 9:16 cho What-If (xem mục 2.4). |

### 2.3. Chi tiết block `beats[].evidence` (Template `A` — `ky_an_chau_a`)

| Trường | Kiểu | Bắt buộc | Quy tắc |
| --- | --- | :---: | --- |
| `doc_image` | `string` | Có | Tên file ảnh tĩnh khóa trong `cd1_images/` (VD: `"beat08.png"`). |
| `doc_image_sha256` | `string` (64 hex) | Có | SHA-256 ảnh tĩnh tương ứng trong manifest ảnh tĩnh khóa. |
| `doc_source` | `string` | Có | Nguồn báo/bản án công khai theo M-07 (không bịa). |
| `doc_title` | `string` | Có | Tiêu đề thẻ hồ sơ `<= 46` ký tự (VD: `"HỒ SƠ VỤ ÁN · KHÁM NGHIỆM"`). |
| `primary_motion` | `string` | Có | **Đúng 1 chuyển động chính/beat:** `"highlight"` \| `"red_string"` \| `"slide_in"` (cấm ghép `+` hoặc `,`). |
| `highlight_text` | `string` | Có khi `highlight` | Trích **nguyên văn** từ `narration_display` của beat trong CĐ0 để qua sync gate `\|Δ\| <= 1.0s`. |
| `highlight_word_range` | `[int, int]` | Khuyến nghị | Khoảng chỉ số từ `[start, end]` 0-based inclusive trong `narration_display`. |
| `pins` | `array<object>` | Có khi `red_string` (`>= 2`) | `{ "id": "b08_p1", "x": 500, "y": 450, "label": "..." }` (tọa độ `0..1000` hoặc `0.0..1.0`). |
| `links` | `array<object>` | Có khi `red_string` (`>= 1`) | `{ "from": "b08_p1", "to": "b08_p2", "note": "..." }`. |
| `clip_duration_sec` | `float` | Tùy chọn | Mặc định `2.5` (khớp mẫu duyệt `2.5s`), phần còn lại của beat giữ khung cuối có grain nhẹ. |
| `highlight_start_sec` | `float` | Tùy chọn | Bù thủ công nếu cần chỉnh sync gate Tier-1/Tier-2. |

> **Lưu ý trần beat Template A:** Khi dùng chế độ hybrid `pre_render_episode_motion()` mặc định (`MAX_EVIDENCE_BEATS_PER_EPISODE = 4`), chỉ chọn tối đa 4 beat mấu chốt `red_string`/`highlight`. Khi chạy chế độ full-episode Template A 2 cột (`run_cd234_6727.py`, 40/40 beat) cần truyền `--max-evidence-beats 40` (hoặc gọi trực tiếp `render_evidence_beat` theo từng beat như runner hiện tại) và vẫn giữ đúng 1 `primary_motion` mỗi beat.

### 2.4. Chi tiết block `beats[].hud` (Template `D_HUD` — `wowfacts` 9:16)

| Trường | Kiểu | Bắt buộc | Quy tắc |
| --- | --- | :---: | --- |
| `source_mode` | `string` | Có | `"flow_3d_clip"` (clip Flow 3D acc1 đã duyệt) hoặc `"still_to_hud_motion"` (dựng động 2.5D + HUD từ ảnh tĩnh khóa). |
| `source_asset` | `string` | Có | Tên file ảnh tĩnh (`beat01.png`) hoặc clip Flow 3D (`Man_shielding_eyes_...mp4`). |
| `source_asset_sha256` | `string` (64 hex) | Có | SHA-256 của `source_asset`. |
| `primary_motion` | `string` | Có | `"hud_counter"` \| `"parallax_zoom"` \| `"split_compare"` \| `"flow_passthrough"` (đúng 1/beat). |
| `hud_label` | `string` | Có | Nhãn ngắn HUD trên hình (`<= 32` ký tự, đảm bảo tốc độ đọc `<= 21 CPS`). |
| `hud_metric` | `string` | Tùy chọn | Thông số vật lý/đồng hồ (VD: `"1.670 km/h"`, `"T+00:05s"`). |
| `clip_duration_sec` | `float` | Tùy chọn | Nếu bỏ trống, runner lấy theo thời lượng beat thực tế từ CĐ2 `tts_report.json`. |

### 2.5. Ví dụ rút gọn (Template A — `ky_an_chau_a_trieu_tac_hai`)

```json
{
  "schema_version": 1,
  "ep_id": "ky_an_chau_a_trieu_tac_hai",
  "lane": "ky_an_chau_a",
  "template": "A",
  "script_sha256": "ac21928f8c3c8f6c64431d0754107980a0120798cfc5af565387d81f7b5cd9e6",
  "cd1_still_manifest_sha256": "71f884a2dcf8b056876fe5b2b6dee36b6c0b23328990166461b970cb44ef5996",
  "resolution": "1920x1080",
  "fps": 30,
  "beats": [
    {
      "beat": 1,
      "section": "Hook",
      "evidence": {
        "doc_image": "beat01.png",
        "doc_image_sha256": "<64-hex>",
        "doc_source": "Bản án Tòa án Nhân dân Tối cao Hà Nam (2010)",
        "doc_title": "HỒ SƠ VỤ ÁN · NGƯỜI CHẾT TRỞ VỀ",
        "primary_motion": "highlight",
        "highlight_text": "<trích nguyên văn từ narration_display beat 1>",
        "highlight_word_range": [0, 11]
      }
    }
  ]
}
```

---

## 3. Chuẩn Gói Clip Động CĐ1 (`motion_clip`)

Mọi clip trong gói clip động CĐ1 (do `agy`/`support` pre-render từ ảnh tĩnh khóa + sidecar Evidence, hoặc chuẩn hóa từ clip Flow 3D đã duyệt) phải đạt thông số đồng nhất:

| Thuộc tính | Chuẩn bắt buộc |
| --- | --- |
| **Container & Codec** | `.mp4` — `H.264 (libx264)`, `-pix_fmt yuv420p`, `-movflags +faststart`, `-crf 18..20`, `-preset medium` hoặc `veryfast` |
| **FPS** | **`30 fps` CFR cố định** (`r_frame_rate = 30/1`; clip Flow 24fps như `Man_shielding_eyes_...mp4` phải chuẩn hóa lên `30fps` trước khi khóa vào gói) |
| **Độ phân giải** | `1920x1080` (16:9) cho `ky_an_chau_a_trieu_tac_hai`; `1080x1920` (9:16) cho `flow2_whatif_earth_stops_face_full` và `_full60` |
| **Độ dài theo beat** | Khớp `beat_spans` thực tế từ CĐ2 `tts_report.json` (tối thiểu `>= 1.5s`). Nếu pre-render trước CĐ2: dùng `end_sec - start_sec` của CĐ0 (hoặc `2.5s` cho phần animation Template A + nối hold có grain `c0s=2` ở CĐ4). |
| **Audio trong clip** | `-an` (không track audio) đối với clip sinh từ ảnh tĩnh/code; chỉ giữ track audio gốc (AAC 44.1kHz stereo) khi là clip Flow 3D có SFX sạch (CĐ4 trộn nền `-18 dB`). |
| **Template chuyển động từ ảnh tĩnh khóa** | - `ky_an_chau_a`: Template A `motion_templates.render_evidence_beat` (`highlight` / `red_string` / `slide_in`, 1 primary motion/beat) hoặc `render_t_runner --template visual-investigation`.<br>- `wowfacts`: Clip Flow 3D acc1 (chuẩn hóa 1080x1920@30fps) hoặc Template `D_HUD` 9:16 (cần làm mới — xem mục 5).<br>- **Cấm** slideshow Ken Burns thuần trên ảnh tĩnh (M-12). |
| **Ai render** | **`agy` / `support`** trên VPS (`concurrency=1`, `--cpus=2.5 --memory=4g`, đĩa `>= 14 GiB`). **`editor` KHÔNG render `.mp4`.** |

---

## 4. Nơi Khóa Trên VPS, Quy Ước Tên File & SHA-256 Từng Gói

### 4.1. Cây thư mục khóa chuẩn trên VPS (`/opt/data/workspace/movie_life/`)

```text
scripts/<lane_dir>/
  <ep_id>_script.json                      # CĐ0 khóa nguồn (Git)
  <ep_id>_evidence_sidecar.json            # Sidecar Evidence khóa nguồn (Git)

work/<ep_id>/
  <ep_id>_script.json                      # Bản staging CĐ0 (SHA-256 khớp 100% repo)
  cd1_images/
    beat01.png .. beatNN.png               # Ảnh tĩnh CĐ1 đã giải nén & xác minh SHA-256
  relationship_diagram_m07.png             # (Chỉ Kỳ Án M-07)
  thumbnail_layer1.png                     # Nền thumbnail Lớp 1 (editor)
  incoming/
    manifest_cd1_stills_<ep_id>.json       # Manifest ảnh tĩnh CĐ1 (editor khóa; VD fix6731)
    <ep_id>_evidence_sidecar.json          # Sidecar Evidence khớp bản Git
    motion_clips/
      beat01_motion.mp4 .. beatNN_motion.mp4  # Clip động CĐ1 (AGY/support pre-render)
    manifest_cd1.json                      # Manifest CĐ1 canonical cho movie_life.pipeline

infra/vps/out/<ep_id>/
  <ep_id>.mp4                              # Thành phẩm CĐ4 (0 intro/0 outro, HOLD Public)
  <ep_id>.ass / <ep_id>.srt                # Phụ đề CĐ3
  <ep_id>_thumbnail.jpg                    # Thumbnail Lớp 2
  render_report.json                       # Báo cáo self_review_render
```

### 4.2. Quy ước `manifest_cd1.json` canonical (khớp `src/movie_life/pipeline.py` & `docs/cd1_manifest.md`)

- Vì cả 3 script ứng viên đều dùng trường `"beat": 1..N` (không có `id`/`beat_id`), mỗi phần tử trong `items[]` của `manifest_cd1.json` **bắt buộc dùng `"beat_index": 0..N-1`** (0-based, đủ 100% số beat: `40`, `22`, `8`).
- Mỗi phần tử khai báo `kind: "motion_clip"`, `clip: "motion_clips/beatXX_motion.mp4"` (đường dẫn tương đối bên trong `incoming/`), `sha256: "<64-hex>"`.
- Bắt buộc đủ: `schema_version: 1`, `ep_id`, `script_sha256`, `lane`, `format`, `status: "approved"`, `approved_by` (`"editor"|"techlead"|"agy"`), `approved_at` (ISO-8601 có múi giờ), `approval_task_id` (int > 0).

### 4.3. Quy ước 5 lớp SHA-256 bắt buộc (raw bytes `sha256sum`, KHÔNG strip newline)

1. **`script_sha256`:** SHA-256 của `<ep_id>_script.json`.
   - `ky_an_chau_a_trieu_tac_hai`: `ac21928f8c3c8f6c64431d0754107980a0120798cfc5af565387d81f7b5cd9e6`
   - `flow2_whatif_earth_stops_face_full`: `caab1fcb21fff2cc264fd36b5c7ca43d8feca476bd435d40cb0bbc270280695f` *(chờ `research #6811` xác nhận/khóa)*
   - `flow2_whatif_earth_stops_face_full60`: `025f52db488707707f10c04cc9875992c4052b3a54f2da3a452e881e36f2d941` *(chờ `research #6811` xác nhận/khóa)*
2. **`still_manifest_sha256`:** SHA-256 manifest ảnh tĩnh CĐ1 + SHA-256 từng `beatXX.png`.
   - `ky_an_chau_a_trieu_tac_hai` (`manifest_cd1_total_ky_an_chau_a_trieu_tac_hai_fix6731.json`): `71f884a2dcf8b056876fe5b2b6dee36b6c0b23328990166461b970cb44ef5996` (40/40 beat + 2 ảnh phụ = 42 ảnh, đã có sẵn trên VPS).
3. **`sidecar_sha256`:** SHA-256 của `<ep_id>_evidence_sidecar.json` (báo trên Hub khi bàn giao).
4. **`motion_clip_sha256`:** SHA-256 từng file `motion_clips/beatXX_motion.mp4` ghi trực tiếp trong `manifest_cd1.json -> items[].sha256`.
5. **`manifest_cd1_sha256`:** SHA-256 của `work/<ep_id>/incoming/manifest_cd1.json` (khóa cuối trước khi gọi runner).

---

## 5. Đối Chiếu Runner Hiện Có Trên VPS — ĐÃ CÓ SẴN vs PHẢI LÀM MỚI

### 5.1. Phần ĐÃ CÓ SẴN trên VPS / repo

| Thành phần | Vị trí | Trạng thái thực tế |
| --- | --- | --- |
| Worker `0-token` + khóa `concurrency=1` + guard đĩa `>= 14 GiB` | `/opt/data/scripts/zero_token_render_worker.py`, `infra/vps/run-job.sh` | Đã chạy ổn định; gọi `python -m movie_life.pipeline --ep-id <ep_id>`. |
| Validator CĐ0 + `manifest_cd1.json` fail-closed | `src/movie_life/pipeline.py` | Đã có kiểm tra `ep_id`, `lane`, M-11 `voice`, `script_sha256`, `status: approved`, chặn ảnh tĩnh làm asset chính, kiểm SHA-256 từng `motion_clip`/`motion_sidecar`. |
| Pre-renderer Template A (Bàn Hồ Sơ Động) | `src/movie_life/motion_templates.py` | Đã có `render_evidence_beat()` (`highlight`/`red_string`/`slide_in`, `1920x1080` hoặc `1080x1920` @30fps, sync gate `\|Δ\| <= 1.0s`) và `pre_render_episode_motion()`. |
| Renderer HTML5 Canvas `visual-investigation` (M-13) | `src/movie_life/tools/render_t_runner.py` + `/opt/data/workspace/lemo-opuscar/core/render/video.mjs` | Đã có cho `1920x1080@30fps` + Foley `procedural_sfx.py` + đốt `.ass`. |
| Runner chuyên biệt `ky_an_chau_a_trieu_tac_hai` | `work/ky_an_chau_a_trieu_tac_hai/run_cd234_6727.py` | Đã có trọn luồng CĐ2 (`VieNeu Thanh Bình`) + CĐ3 (`.ass`/`.srt`) + CĐ4 (`build_template_a_beat_clip` 40/40 beat) + Thumbnail L2 + `self_review_render` + 0 intro/outro M-16. |
| CĐ2 TTS, CĐ3 Subtitles, CĐ4 Mux & `self_review_render` | `benchmarks/vieneu_long_tts.py`, `src/movie_life/render.py`, `src/movie_life/branding.py` | Đã có đủ cho cả `Thanh Bình` và `Hải Đăng`, chuẩn `-14 LUFS / TP <= -1.0 dBTP`, `<= 44` ký tự/dòng. |
| Dữ liệu sẵn có của 3 ứng viên trên VPS | `work/ky_an_chau_a_trieu_tac_hai/`, `work/flow2_whatif_earth_stops_face_full60/` | - `ky_an_chau_a_trieu_tac_hai`: Đủ CĐ0 + 40/40 PNG trong `cd1_images/` + diagram + thumb L1 + manifest `fix6731` (`71f884a2...5996`).<br>- `_full60`: Có CĐ0 + 1/8 clip Flow 3D tái sử dụng (`Man_shielding_eyes_...mp4`, 1080x1920@24fps).<br>- `_full`: Mới có CĐ0 trong repo, **chưa có** thư mục `work/flow2_whatif_earth_stops_face_full/`. |

### 5.2. Phần PHẢI LÀM MỚI / SỬA TRƯỚC KHI CHẠY PILOT

| # | Hạng mục thiếu / lệch | Chi tiết kỹ thuật & tác động | Ai phụ trách đề xuất |
| --- | --- | --- | --- |
| 1 | **Đăng ký `RUNNERS` trong `src/movie_life/pipeline.py`** | `RUNNERS: dict[str, Runner] = {}` hiện đang **rỗng**. Gọi `movie_life.pipeline` / `[AUTO-RENDER]` cho `ky_an_chau_a` hoặc `wowfacts` sẽ fail ngay với `unsupported lane / runner missing`. Cần nối runner production đọc `manifest_cd1.json` → CĐ2 M-11 → CĐ3 → CĐ4 ghép `motion_clips` (0 intro/outro M-16) → `self_review_render`. | `builder` / `agy` (PR code) |
| 2 | **Lệch trường `voice` M-11 trong 2 CĐ0 What-If** | Cả `flow2_whatif_earth_stops_face_full_script.json` và `_full60_script.json` hiện đang ghi `"voice": "KorvaTTS huu_dat"`, trong khi M-11 & `pipeline.py` (`LANE_VOICES["wowfacts"]`) khóa cứng **`VieNeu v3 Turbo · Hải Đăng`**. Cần `research #6811` + `techlead` chốt cập nhật `voice` về `VieNeu Hải Đăng` khi khóa CĐ0 (nếu không `pipeline.py` sẽ fail-closed ngay ở `_validate_script()`). | `research` (`#6811`) + `techlead` |
| 3 | **Template động `D_HUD` 9:16 cho `wowfacts`** | `motion_templates.py` mới có `(A) evidence` & `(B1) formation`; `render_t_runner.py` mới hỗ trợ `1920x1080` ngang. Chưa có renderer code-driven `1080x1920@30fps` cho HUD `D` từ ảnh tĩnh khóa + bộ chuẩn hóa 24fps→30fps cho clip Flow 3D tái sử dụng. *(Bỏ qua nếu What-If dùng 100% clip Flow 3D acc1, nhưng vẫn cần bước normalize 30fps).* | `builder` / `agy` (PR code) |
| 4 | **Tiện ích pre-render + đóng gói `manifest_cd1.json`** | Chưa có CLI chung đọc `manifest_cd1_stills` + `<ep_id>_evidence_sidecar.json` → render `motion_clips/beatXX_motion.mp4` → xuất `work/<ep_id>/incoming/manifest_cd1.json` có đủ `beat_index` + `sha256`. | `builder` / `agy` (PR code) |
| 5 | **Cập nhật `run_cd234_6727.py` (nếu dùng làm runner tạm cho Triệu Tác Hải)** | Hiện hardcode `EXPECTED_MANIFEST_SHA` là `fix6720` (`7f2207cd...`) thay vì `fix6731` (`71f884a2...5996`), và tự sinh `highlight_text` bằng `pick_highlight_phrase()` thay vì đọc `ky_an_chau_a_trieu_tac_hai_evidence_sidecar.json`. | `agy` / `support` |
| 6 | **Tài sản còn thiếu của 3 ứng viên** | - `ky_an_chau_a_trieu_tac_hai`: Thiếu `evidence_sidecar.json` + gói `motion_clips/*.mp4` + `manifest_cd1.json`.<br>- `flow2_whatif_earth_stops_face_full` & `_full60`: Chờ `research #6811` chốt CĐ0 (kèm xử lý lệch `voice` M-11 & khác biệt `full` 22 beat vs `full60` 8 beat) → `editor` tạo ảnh tĩnh + sidecar → `agy`/`support` pre-render clip động. | `research` → `editor` → `agy`/`support` |
