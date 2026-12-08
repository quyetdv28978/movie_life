# TEST_EVIDENCE — 4 M-13 render(t) templates (#4511 & #4505)

Chụp frame thật bằng Chromium headless 1920x1080 qua
`templates/render_t/check_frames.py` (local HTTP server + `?t=` + `?fixture=`).
Bao phủ đủ 4 template M-13 (`telestrator`, `visual-investigation` kèm chế độ `halftone-dossier`, `sketchnote`, `exploded-teardown`).

| template / mode | t (s) | file | sha256 (12 ký tự đầu) | mean | stddev | bytes |
|---|---|---|---|---|---|---|
| telestrator | 0.5 | telestrator_t00.5.png | `046009070326` | 61.2 | 44.9 | 130095 |
| telestrator | 11.0 | telestrator_t11.0.png | `0b9432652a94` | 61.3 | 46.4 | 160512 |
| telestrator | 22.5 | telestrator_t22.5.png | `33d2ca2dcc41` | 62.5 | 47.1 | 177505 |
| telestrator | 33.0 | telestrator_t33.0.png | `6a146d2f2cd7` | 62.9 | 48.4 | 200183 |
| telestrator | 44.5 | telestrator_t44.5.png | `d4dcda2a9ffa` | 62.4 | 46.7 | 174197 |
| telestrator | 22.5 | telestrator_t22.5_repeat.png | `33d2ca2dcc41` | None | None | 177505 |
| visual-investigation | 0.5 | visual-investigation_t00.5.png | `1a1c287e59c1` | 49.3 | 71.0 | 204130 |
| visual-investigation | 11.0 | visual-investigation_t11.0.png | `7ca1d238c1ee` | 50.0 | 70.7 | 216246 |
| visual-investigation | 22.5 | visual-investigation_t22.5.png | `fb3b21187de1` | 50.9 | 71.0 | 238077 |
| visual-investigation | 33.0 | visual-investigation_t33.0.png | `989e9361229a` | 51.9 | 71.6 | 250342 |
| visual-investigation | 44.5 | visual-investigation_t44.5.png | `620f83135b21` | 52.6 | 71.8 | 269048 |
| visual-investigation | 22.5 | visual-investigation_t22.5_repeat.png | `fb3b21187de1` | None | None | 238077 |
| halftone-dossier | 0.5 | halftone-dossier_t00.5.png | `6122b9f9b5cf` | 194.8 | 75.6 | 236717 |
| halftone-dossier | 11.0 | halftone-dossier_t11.0.png | `59add06364d5` | 192.9 | 76.0 | 254147 |
| halftone-dossier | 22.5 | halftone-dossier_t22.5.png | `290042ffd512` | 191.5 | 76.7 | 273750 |
| halftone-dossier | 33.0 | halftone-dossier_t33.0.png | `3c0104c97615` | 190.7 | 77.0 | 290339 |
| halftone-dossier | 44.5 | halftone-dossier_t44.5.png | `7a5f5fe6845b` | 189.3 | 77.5 | 309300 |
| halftone-dossier | 22.5 | halftone-dossier_t22.5_repeat.png | `290042ffd512` | None | None | 273750 |
| sketchnote | 0.5 | sketchnote_t00.5.png | `f1f0cb64150c` | 240.6 | 23.8 | 70791 |
| sketchnote | 11.0 | sketchnote_t11.0.png | `f43d958fde5b` | 238.1 | 33.9 | 111930 |
| sketchnote | 22.5 | sketchnote_t22.5.png | `a7f8a3e629d1` | 236.7 | 37.9 | 136220 |
| sketchnote | 33.0 | sketchnote_t33.0.png | `b17f0f49c33f` | 235.6 | 40.8 | 157141 |
| sketchnote | 44.5 | sketchnote_t44.5.png | `1162da6e7bbe` | 235.9 | 37.9 | 161812 |
| sketchnote | 22.5 | sketchnote_t22.5_repeat.png | `a7f8a3e629d1` | None | None | 136220 |
| exploded-teardown | 0.5 | exploded-teardown_t00.5.png | `849289dcd005` | 32.2 | 32.0 | 607637 |
| exploded-teardown | 11.0 | exploded-teardown_t11.0.png | `b7fdef8f0733` | 37.3 | 37.8 | 624603 |
| exploded-teardown | 22.5 | exploded-teardown_t22.5.png | `f7715e084924` | 38.8 | 39.6 | 650042 |
| exploded-teardown | 33.0 | exploded-teardown_t33.0.png | `7b76036a0e5b` | 40.6 | 41.9 | 644160 |
| exploded-teardown | 44.5 | exploded-teardown_t44.5.png | `61b5db423878` | 32.8 | 33.5 | 604745 |
| exploded-teardown | 22.5 | exploded-teardown_t22.5_repeat.png | `f7715e084924` | None | None | 650042 |

Kiểm tra tự động: mỗi frame 1920x1080 không trống (`stddev >= 10`),
5 mốc `t` cho ra 5 frame khác nhau, và chụp lại `t=22.5` khớp SHA-256 tuyệt đối (`seek deterministic`).
