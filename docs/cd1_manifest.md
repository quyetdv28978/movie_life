# Manifest CĐ1 cho AUTO-RENDER

Đặt một manifest `work/<ep_id>/incoming/manifest_cd1.json` cho toàn tập sau khi
CĐ1 được duyệt trên Muse Hub. Editor hoặc support tổng hợp manifest sau khi các
batch đã được kiểm. Dispatcher chỉ đọc tệp canonical.

[Xem ví dụ manifest trong fixture kiểm thử](../tests/fixtures/cd1_manifest.json).
Khi bàn giao thật, điền SHA-256 của từng file thay cho giá trị mẫu.

| Trường | Giá trị |
| --- | --- |
| `schema_version` | Số nguyên `1`. |
| `ep_id` | Khớp `--ep-id` và `ep_id` của script CĐ0. |
| `script_sha256` | Kết quả `sha256sum` trực tiếp trên `work/<ep_id>/<ep_id>_script.json`, kể cả xuống dòng cuối file. |
| `lane` | Slug chuẩn M-15, khớp tiền tố mã tập. |
| `format` | Tên kiểu dựng động M-12 đã duyệt cho tập. |
| `status` | Chính xác `approved`. |
| `approved_by` | `editor`, `techlead` hoặc `agy`. |
| `approved_at` | ISO-8601 có múi giờ, ví dụ `2026-12-10T17:00:00+00:00`. |
| `approval_task_id` | Số nguyên dương của phiếu Hub duyệt hoặc bàn giao gói. |
| `items` | Mảng gồm đúng một mục cho mỗi beat của script. |

Mục tương ứng với beat có `id` hoặc `beat_id` dùng `beat_id`, giữ nguyên kiểu
dữ liệu của mã. Các beat còn lại dùng `beat_index` bằng vị trí trong mảng
`beats`, tính từ 0. Nhiều script hiện tại, ví dụ `an_xua_tap6_le_van_duyet`,
dùng trường `beat` đếm từ 1. Beat đầu của các script này dùng `beat_index: 0`.

| `kind` | Asset chính | Kiểm tra |
| --- | --- | --- |
| `motion_clip` | `clip`, đường dẫn đến `.mp4`, `.webm` hoặc `.mov` | File tồn tại, có dữ liệu và khớp `sha256`. |
| `motion_sidecar` | `sidecar`, đường dẫn đến `.json` | File tồn tại, khớp `sha256` và chứa trường chuỗi `template` có nội dung. |

Mỗi mục khai một asset chính. Đường dẫn tính từ `incoming/` và nằm trong thư
mục đó. Ảnh tĩnh có thể làm tư liệu tham chiếu của sidecar nhưng không được
dùng làm asset chính. Tên `format` chỉ mô tả kiểu dựng. Việc duyệt và kiểm
asset theo đúng kiểu M-12 thuộc về người duyệt gói và runner của lane.

Registry CĐ2–CĐ4 vòng đầu chưa có runner production. Manifest hợp lệ vẫn
nhận lỗi `unsupported lane / runner missing: <lane>` cho đến khi lane có
runner đáp ứng giọng M-11, phụ đề, dựng động M-12 và self-review.
