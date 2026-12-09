# TEST_EVIDENCE — 4 M-13 render(t) templates (#4511 & #4505)

Chụp frame thật bằng Chromium headless 1920x1080 qua
`templates/render_t/check_frames.py` (local HTTP server + `?t=` + `?fixture=`).
Bao phủ đủ 4 template M-13 (`telestrator`, `visual-investigation` kèm chế độ `halftone-dossier`, `sketchnote`, `exploded-teardown`).

| template / mode | t (s) | file | sha256 (12 ký tự đầu) | mean | stddev | bytes |
|---|---|---|---|---|---|---|
| telestrator | 0.5 | telestrator_t00.5.png | `5d1a8054285b` | 57.9 | 43.5 | 259243 |
| telestrator | 11.0 | telestrator_t11.0.png | `e1b7d063aa87` | 58.2 | 44.5 | 286810 |
| telestrator | 22.5 | telestrator_t22.5.png | `9278d76bb3f2` | 58.9 | 44.8 | 297710 |
| telestrator | 33.0 | telestrator_t33.0.png | `3a85431a8bd6` | 59.1 | 46.2 | 322979 |
| telestrator | 44.5 | telestrator_t44.5.png | `9f948e45c80a` | 59.1 | 45.6 | 288055 |
| telestrator | 22.5 | telestrator_t22.5_repeat.png | `9278d76bb3f2` | None | None | 297710 |
| visual-investigation | 0.5 | visual-investigation_t00.5.png | `b477a69d58d3` | 49.3 | 71.0 | 204111 |
| visual-investigation | 11.0 | visual-investigation_t11.0.png | `d06a7f6a0ea9` | 50.0 | 70.7 | 216100 |
| visual-investigation | 22.5 | visual-investigation_t22.5.png | `dd7f3104dbb7` | 50.9 | 71.0 | 239089 |
| visual-investigation | 33.0 | visual-investigation_t33.0.png | `2986a4fc8211` | 51.9 | 71.6 | 250209 |
| visual-investigation | 44.5 | visual-investigation_t44.5.png | `43f4caaf9030` | 52.7 | 71.8 | 269811 |
| visual-investigation | 22.5 | visual-investigation_t22.5_repeat.png | `dd7f3104dbb7` | None | None | 239089 |
| halftone-dossier | 0.5 | halftone-dossier_t00.5.png | `0c77843dc895` | 194.8 | 75.6 | 236747 |
| halftone-dossier | 11.0 | halftone-dossier_t11.0.png | `229ac8a7515a` | 192.9 | 76.0 | 253941 |
| halftone-dossier | 22.5 | halftone-dossier_t22.5.png | `65acf02e22d9` | 191.5 | 76.7 | 273300 |
| halftone-dossier | 33.0 | halftone-dossier_t33.0.png | `a7dcb7050401` | 190.7 | 77.1 | 290106 |
| halftone-dossier | 44.5 | halftone-dossier_t44.5.png | `034fed407bf8` | 189.3 | 77.5 | 309975 |
| halftone-dossier | 22.5 | halftone-dossier_t22.5_repeat.png | `65acf02e22d9` | None | None | 273300 |
| sketchnote | 0.5 | sketchnote_t00.5.png | `800764ec7933` | 182.5 | 95.0 | 442231 |
| sketchnote | 11.0 | sketchnote_t11.0.png | `06579afc3c11` | 181.1 | 95.8 | 459060 |
| sketchnote | 22.5 | sketchnote_t22.5.png | `9176208b6edb` | 180.1 | 95.9 | 435551 |
| sketchnote | 33.0 | sketchnote_t33.0.png | `dd433e18e937` | 180.0 | 96.0 | 464181 |
| sketchnote | 44.5 | sketchnote_t44.5.png | `55fddb3c522e` | 180.0 | 95.8 | 439968 |
| sketchnote | 22.5 | sketchnote_t22.5_repeat.png | `9176208b6edb` | None | None | 435551 |
| exploded-teardown | 0.5 | exploded-teardown_t00.5.png | `849289dcd005` | 32.2 | 32.0 | 607637 |
| exploded-teardown | 11.0 | exploded-teardown_t11.0.png | `b7fdef8f0733` | 37.3 | 37.8 | 624603 |
| exploded-teardown | 22.5 | exploded-teardown_t22.5.png | `f7715e084924` | 38.8 | 39.6 | 650042 |
| exploded-teardown | 33.0 | exploded-teardown_t33.0.png | `7b76036a0e5b` | 40.6 | 41.9 | 644160 |
| exploded-teardown | 44.5 | exploded-teardown_t44.5.png | `61b5db423878` | 32.8 | 33.5 | 604745 |
| exploded-teardown | 22.5 | exploded-teardown_t22.5_repeat.png | `f7715e084924` | None | None | 650042 |

Kiểm tra tự động: mỗi frame 1920x1080 không trống (`stddev >= 10`),
5 mốc `t` cho ra 5 frame khác nhau, và chụp lại `t=22.5` khớp SHA-256 tuyệt đối (`seek deterministic`).
