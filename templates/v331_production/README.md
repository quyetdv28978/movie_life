# `v331_production` — Bộ Template Chuẩn 3 Làn Hình Ảnh (`M-20 v3.29`)

Áp dụng từ **2026-12-18** theo chốt của Quyet sau khi nghiệm thu `que_van_phong_v331_glb.mp4` và `an_xua_v331_toon25d.mp4`.

## 1. Phân làn chuẩn theo kênh
| Làn | Kênh áp dụng | Chuẩn kỹ thuật | Tham chiếu Golden |
| :--- | :--- | :--- | :--- |
| **Làn A — Code 3D thuần** | *Mổ Xẻ Thiết Bị*, *Quy Mô Vũ Trụ*, *Địa Kinh Tế*, *Một Ý Đổi Đời* | `Three.js` PBR/Shaders/GLSL chuẩn `M-20 v3.25 HARD GATE 3` (`THREE=1`, đúng palette `STYLE.md`). | `work/moxe_governor_thang_may_short_01/scenes/v329_3d/`, `work/quy_mo_vu_tru_anh_sang_short_01/scenes/v329_3d/`, `work/sach_vi_tu_duy_nhanh_cham_short_01/scenes/v329_vector/` |
| **Làn B — 3D `.glb` CC0 + `OutlineEffect` + 2D Đầu Tròn** | *Quê Văn Phòng* & các kênh đời sống/xã hội hiện đại | Dùng `world_street_glb.js` + model `.glb` CC0 thật từ `/opt/data/workspace/movie_life/assets/glb_cc0/` (`460` model Kenney: `city_commercial`, `city_suburban`, `nature_kit`, `car_kit`) + `OutlineEffect` nét đen + camera bay 1 mạch + nhân vật 2D Đầu Tròn Billboard + phụ đề 2–3 chữ. **Cấm dựng nhà/cây bằng `BoxGeometry`/`ConeGeometry` + `EdgesGeometry` thô.** | `work/que_van_phong_luong_ve_short_01/scenes/v331_glb/` |
| **Làn C — 2.5D Tranh Nền Cel-Shaded + 2D Chibi (hoặc 2.5D Hybrid LEMMiNO)** | *Dấu Vết Xưa*, *Kỳ Án Châu Á*, *Hồ Sơ Dị Vật* | Dùng `stage_toon25d.js` + tranh nền cel-shaded/minh họa **KHÔNG người, KHÔNG chữ** (`beat01..06.jpg`) làm parallax 2.5D + nhân vật 2D chibi/đầu tròn bằng code + phụ đề 2–3 chữ (hoặc 2.5D tranh tư liệu LEMMiNO `v329_hybrid`). **Cấm tự nặn kiến trúc/người bằng khối hộp 3D "Lego".** | `work/an_xua_le_van_duyet_short_01/scenes/v331_toon25d/` (chibi 2.5D) & `scenes/v329_hybrid/` (LEMMiNO) |

## 2. Importmap chuẩn trên OVH & Modal
`/opt/data/workspace/explainer-video/node_modules/three/examples/jsm/` đã có sẵn `GLTFLoader.js` và `OutlineEffect.js`. Trong mỗi `beatXX/index.html`, khai báo:
```html
<script type="importmap">
{"imports":{"three":"/node_modules/three/build/three.module.js","three/addons/":"/node_modules/three/examples/jsm/"}}
</script>
```
- Copy các file `.glb` cần dùng vào `work/<ep_id>/scenes/<variant>/models/` để `run_modal_mix.py` (`_collect_episode_payload`) tự đóng gói lên Modal T4.
- Dùng `templateSlug: "clean-vector-explainer"` cho Làn B (`v331_glb`) và Làn C (`v331_toon25d`) để vượt chuẩn `M-20 v3.25 HARD GATE 3` với bầu trời/bối cảnh sáng rõ.

## 3. Phụ đề 2–3 chữ/nhịp (`make_viral_2w_ass.py`)
```bash
python3 /opt/data/workspace/movie_life/templates/v331_production/make_viral_2w_ass.py \
  --in-ass  work/<ep_id>/audio/<ep_id>.ass \
  --out-ass work/<ep_id>/cd4_<variant>/captions_2w.ass \
  --plan-json work/<ep_id>/template_plan_<variant>.json
```
Script tự tách cue thành 2–3 chữ/nhịp (`DejaVu Sans Bold 80px`, viền đen 7px, `MarginV=330`) và cập nhật luôn SHA-256 phụ đề trong `template_plan_*.json` để qua cổng `m20_captions.py`.
