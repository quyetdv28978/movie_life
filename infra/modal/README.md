# Phụ đề M-20

Sau khi khóa ASS CĐ3, generator gọi `movie_life.m20_captions.build_sidecar(ass_path, plan)` rồi `require_cps(sidecar)`. Gộp kết quả vào báo cáo hiện tại để thay mảng `segments` và giữ metadata CĐ2/CĐ3. Có thể tạo lại JSON từ gói đã khóa bằng lệnh sau ở gốc repo.

```sh
PYTHONPATH=src python3 -m movie_life.m20_captions /path/to/template_plan.json
```

`cue_id` là thứ tự dòng Dialogue trong ASS. Trong `localCues`, `start/end` tính từ đầu đoạn và giữ đủ thời lượng gốc, `globalStart/globalEnd` là mốc ASS, `displayStart/displayEnd` nằm trong khoảng hiển thị của đoạn. Cue vắt biên có cùng ID và CPS ở cả hai đoạn. Báo cáo áp dụng `subtitleConstraints.maxCps` cho ASS, mặc định 21 CPS.

`run_modal_mix.py` nằm ở checkout `explainer-video` trên VPS. Sau khi merge PR, triển khai bản vá vào bản sao runner dành cho các lượt mới, bằng lệnh sau trong thư mục chứa bản sao runner.

```sh
git apply --check /opt/data/workspace/movie_life/infra/modal/m20-locked-ass.patch
git apply /opt/data/workspace/movie_life/infra/modal/m20-locked-ass.patch
```

Plan sản xuất khai báo `captionsAss`, `masterAudioWav` và các mốc `timelineStartSec/timelineEndSec`. Scene chỉ chứa hình và nhãn nội dung. Runner dựng các đoạn theo biên frame chung, nối hình rồi burn ASS một lần khi mux WAV. `render_report.json` ghi SHA ASS và CPS gốc.
