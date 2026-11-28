# Ngày Que Đại Chiến — Pilot 75s (Engine 2D Skeletal)

Pilot 60–90s (75s, 1920x1080, 30 fps, H.264 + AAC, loudnorm −14 LUFS /
−1.5 dBTP) cho phim animation 2D stick-figure combat không lời: Que Vàng
vs Que Đỏ, sa mạc hoàng hôn. Engine tự code bằng **Python + PyCairo +
Pillow + FFmpeg**, chạy thuần CPU trong Docker B0b (2.5 CPU / 4GB RAM,
không GPU). Quyết định chốt 3 bên: Hub #550/#557/#565/#566/#568/#569.

## Cấu trúc

| File | Vai trò |
|---|---|
| `storyboard_pilot.json` | 7 shot, 75s, camera + effects từng shot (scaffold #569) |
| `audio_plan.json` | Slot BGM/SFX + license (đang `PENDING_TRACK_LOCK`) |
| `engine/rig.py` | Skeletal rig: 12 khớp, 16 pose, nội suy smoothstep |
| `engine/choreography.py` | Đạo diễn: storyboard → trạng thái từng frame (hit-stop, nứt đất, sập cột, shockwave, title) |
| `engine/scene.py` | Vẽ Cairo: trời hoàng hôn, cột đá, bụi cát, võ sĩ, smear, flash, rung máy |
| `engine/audio.py` | Mix nhạc thật (gate) + tổng hợp nhạc smoke test |
| `engine/render.py` | Vòng lặp frame → ffmpeg, ffprobe kiểm tra chuẩn pilot |
| `render_pilot.py` | CLI render |
| `tests/test_engine.py` | Unit test + smoke test render 2s thật |
| `Dockerfile` / `render_pilot.sh` | Chạy full pilot trên VPS B0b bằng 1 lệnh |

## Chạy thử (local)

```bash
pip install -r requirements.txt   # pycairo, Pillow, numpy (cần libcairo2 hệ thống)
python3 -m unittest tests.test_engine -v   # unit + smoke render 2s
python3 render_pilot.py --out out/smoke.mp4 --synth-audio \
    --start 14 --end 17 --width 640 --height 360 --check
```

## Render full pilot (AGY, trên VPS)

```bash
./render_pilot.sh
# -> infra/vps/out/ngay_que_dai_chien/pilot_ngay_que_dai_chien.mp4
```

Yêu cầu trước khi chạy: track nhạc/SFX đã chốt đủ link + license trong
`audio_plan.json` (Research/AGY) và file đặt trong
`infra/vps/work/ngay_que_dai_chien/audio_assets/` theo tên slot
(`bgm_taiko_intro.wav`, ...). Thiếu file nào render **dừng ngay ở audio
gate** — không bao giờ nộp bản pilot câm.

`--synth-audio` chỉ tạo nhạc trống/gió tổng hợp nhẹ để smoke test kỹ thuật,
không phải bản nộp duyệt.

## Hiệu ứng đã có

- Skeletal rig nhiều khớp (đầu/thân/vai/khuỷu/tay/hông/gối/chân), nội suy
  pose mượt giữa keyframe; xoay toàn thân cho backflip / spinning kick.
- Hit-stop (đóng băng choreography vài frame khi trúng đòn), smear frame
  (bóng ma 2 frame trước, alpha thấp), impact flash, camera shake theo shot.
- Nứt đất thành rãnh sau cú đấm hụt (S03), cột đá phải nứt → gãy sập
  (S04–S05), bụi cát 4 mức + mảnh đá vỡ bay theo đạn đạo.
- Kết mở: đối kích cuối, shockwave ring, fade to black, `TO BE CONTINUED...`.

## Bản quyền

- TUYỆT ĐỐI KHÔNG có đòn "bẻ gãy kiếm bằng tay không" hay "phân thân hàng
  loạt vây đánh" (đã bỏ khỏi outline + storyboard; có test kiểm tra).
- Không commit media nặng (`.mp4/.wav/.mp3`, frame PNG) lên Git
  (xem `.gitignore`).
- Không dùng `Canvas/SVG + HyperFrames`, `stickman-video-director`,
  `claude-stickman-shorts` làm engine chính.
- Nhạc/SFX chỉ dùng nguồn đã duyệt (YouTube Audio Library, Mixkit, Pixabay,
  Freesound CC0/CC-BY); cấm track video mẫu và CC-BY-NC.

## Giới hạn đã biết

- Full render 75s ở 1080p chưa chạy trong ca này — AGY chạy qua Docker B0b
  sau khi merge (ước tính vài phút, đo tốc độ frame trong smoke test).
- Audio thật đang `PENDING_TRACK_LOCK` (Research chốt link/license song song);
  bản render nộp duyệt yêu cầu đủ track thương mại hợp lệ.
