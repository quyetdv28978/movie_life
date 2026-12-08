"""Tests for task #3930: Motion templates (A) Investigation Desk + (B1) 2.5D Football Pitch
+ 2-layer Hybrid YouTube Thumbnail tool (sidecar integration with 0 changes to core render.py).
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from movie_life.branding import (  # noqa: E402
    THUMBNAIL_MAX_BYTES,
    build_hybrid_thumbnail,
    check_m07_thumbnail_text,
)
from movie_life.motion_templates import (  # noqa: E402
    infer_primary_evidence_motion,
    pre_render_episode_motion,
    render_evidence_beat,
    render_formation_beat,
    resolve_highlight_timing_and_gate,
)
from movie_life.render import (  # noqa: E402
    build_b4_visual_bed,
    check_motion_smoothness,
    load_motion_plan,
    probe_media_streams,
)


def _make_layer1_subject_art(path: Path, subject_on_right: bool = True) -> Path:
    """Create a 1920x1080 Layer-1 editorial portrait (subject on one side, dark negative space on other)."""
    w, h = 1920, 1080
    im = Image.new("RGB", (w, h), (18, 20, 28))
    draw = ImageDraw.Draw(im)
    sx = int(w * 0.72) if subject_on_right else int(w * 0.28)
    # Rim-lit close-up subject silhouette + rich detail on subject side
    draw.ellipse((sx - 340, 90, sx + 340, 980), fill=(185, 132, 86), outline=(255, 224, 150), width=10)
    for r in range(60, 300, 36):
        draw.arc((sx - r, 420 - r, sx + r, 420 + r), 0, 360, fill=(75, 42, 30), width=5)
    im.save(path, format="PNG")
    return path


class TestMotionTemplatesAndThumbnail(unittest.TestCase):
    def test_template_a_highlight_sync_gate_and_single_motion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            doc_img = _make_layer1_subject_art(tmp_path / "doc01.png")
            beat_text = "Đêm hôm ấy một trăm lạng vàng đã bí mật đổi chủ trong dinh quan."
            stt_words = [
                {"word": "Đêm", "start": 10.00, "end": 10.22},
                {"word": "hôm", "start": 10.22, "end": 10.42},
                {"word": "ấy", "start": 10.42, "end": 10.62},
                {"word": "một", "start": 10.65, "end": 10.85},
                {"word": "trăm", "start": 10.85, "end": 11.10},
                {"word": "lạng", "start": 11.10, "end": 11.35},
                {"word": "vàng", "start": 11.35, "end": 11.68},
            ]

            # 1. Valid Tier-1 PhoWhisper highlight sync (|Δ| = 0.0s <= 1.0s)
            ev = {
                "doc_image": doc_img.name,
                "highlight_text": "một trăm lạng vàng",
                "highlight_word_range": [3, 6],
                "pins": [{"id": "p1", "x": 0.5, "y": 0.16}],
                "links": [],
            }
            out_mp4 = tmp_path / "beat_a_highlight.mp4"
            rep = render_evidence_beat(
                ev,
                out_mp4,
                beat_text=beat_text,
                beat_start_sec=10.0,
                duration_sec=2.8,
                images_dir=tmp_path,
                stt_words=stt_words,
            )
            self.assertEqual(rep["primary_motion"], "highlight")
            self.assertEqual(rep["sync_gate"]["status"], "pass")
            self.assertEqual(rep["sync_gate"]["anchor_source"], "phowhisper_word_timestamps")
            self.assertLessEqual(rep["sync_gate"]["abs_delta_sec"], 1.0)
            streams = probe_media_streams(out_mp4)
            self.assertEqual(streams["video"]["width"], 1920)
            self.assertEqual(streams["video"]["height"], 1080)
            self.assertEqual(streams["fps"], 30)
            smooth = check_motion_smoothness(out_mp4, width=1920, height=1080)
            self.assertEqual(smooth["status"], "pass")

            # 2. Drift > 1.0s MUST fail sync gate
            with self.assertRaisesRegex(ValueError, "Gate sync highlight FAILED"):
                resolve_highlight_timing_and_gate(
                    beat_text=beat_text,
                    beat_start_sec=10.0,
                    beat_duration_sec=2.8,
                    highlight_text="một trăm lạng vàng",
                    highlight_word_range=[3, 6],
                    stt_words=stt_words,
                    explicit_highlight_start_sec=2.20,
                )

            # 3. Multiple simultaneous primary motions MUST be rejected
            with self.assertRaisesRegex(ValueError, "1 chuyển động chính"):
                infer_primary_evidence_motion({"primary_motion": "highlight+red_string"})

            # 4. Red-string motion mode when pins + links are supplied (+ #4073 card #02 title clearance & 0..1000 coords)
            ev_red = {
                "doc_image": doc_img.name,
                "pins": [
                    {"id": "nst", "x": 230, "y": 360, "label": "Ngô Sách Tuân (Tiến sĩ, Khảo quan)"},
                    {"id": "tt", "x": 500, "y": 220, "label": "Phủ Tể tướng đương triều"},
                    {"id": "quyen", "x": 770, "y": 380, "label": "Quyển thi trường Bính Tý 1696"},
                ],
                "links": [{"from": "tt", "to": "nst"}, {"from": "nst", "to": "quyen"}],
            }
            out_red = tmp_path / "beat_a_redstring.mp4"
            rep_red = render_evidence_beat(ev_red, out_red, duration_sec=2.0, fps=15, images_dir=tmp_path)
            self.assertEqual(rep_red["primary_motion"], "red_string")
            self.assertGreater(out_red.stat().st_size, 15_000)

            import subprocess

            last_png = tmp_path / "red_last.png"
            subprocess.run(
                ["ffmpeg", "-y", "-sseof", "-0.15", "-i", str(out_red), "-frames:v", "1", "-update", "1", str(last_png)],
                check=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with Image.open(last_png) as lf:
                rgb_lf = lf.convert("RGB")
                # Card #02 title ("Phủ Tể tướng đương triều") sits in y=359..389 inside the red-free corridor (y=306..400):
                # verify full title ink span (>280px wide) is present in y=358..395 AND 0 crimson thread pixels enter it.
                ink_xs: list[int] = []
                crimson_overlap = 0
                for yy in range(358, 396):
                    for xx in range(745, 1135):
                        r, g, b = rgb_lf.getpixel((xx, yy))
                        if r < 65 and g < 60 and b < 55:
                            ink_xs.append(xx)
                        if r > 140 and g < 55 and b < 55:
                            crimson_overlap += 1
                self.assertGreater(len(ink_xs), 350, "Card #02 title dark ink must render inside the clear corridor")
                self.assertGreater(max(ink_xs) - min(ink_xs), 280, "Full Card #02 title width from 'Phủ' to 'triều' must be intact")
                self.assertEqual(crimson_overlap, 0, "Crimson thread must not cross Card #02 title text (#4073)")

    def test_template_b1_25d_pitch_and_sidecar_splice_without_touching_render_py(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            still_1 = _make_layer1_subject_art(tmp_path / "b01.png")
            still_2 = _make_layer1_subject_art(tmp_path / "b02.png", subject_on_right=False)
            still_3 = _make_layer1_subject_art(tmp_path / "b03.png")

            script_path = tmp_path / "sample_script.json"
            script_obj = {
                "ep_id": "bong_da_sample",
                "beats": [
                    {"beat": 1, "start_sec": 0.0, "end_sec": 2.5, "narration_display": "Phút chín mươi tư tại sân vận động."},
                    {"beat": 2, "start_sec": 2.5, "end_sec": 5.3, "narration_display": "Quang Hải tung đường chuyền xé toang hàng thủ."},
                    {"beat": 3, "start_sec": 5.3, "end_sec": 8.0, "narration_display": "Bàn thắng ấn định chiến thắng lịch sử."},
                ],
            }
            script_path.write_text(json.dumps(script_obj, ensure_ascii=False, indent=2), encoding="utf-8")
            sha_before = hashlib.sha256(script_path.read_bytes()).hexdigest()

            sidecar_path = tmp_path / "motion_spec.json"
            sidecar_path.write_text(
                json.dumps(
                    {
                        "beats": [
                            {
                                "beat": 2,
                                "formation": {
                                    "title": "PHÚT 94 — SÂN MỸ ĐÌNH",
                                    "weather": "snow",
                                    "players": [
                                        {"id": "19", "number": 19, "team": "home", "x": 64, "y": 30, "label": "Quang Hải"},
                                        {"id": "22", "number": 22, "team": "home", "x": 80, "y": 50, "to_x": 88, "to_y": 48, "label": "Tiến Linh"},
                                        {"id": "d4", "number": 4, "team": "away", "x": 82, "y": 40},
                                    ],
                                    "passes": [
                                        {"from": "19", "to": "22", "at_sec": 0.40, "duration_sec": 1.05, "arc": 0.08},
                                    ],
                                },
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            plan_res = pre_render_episode_motion(
                script_path,
                tmp_path / "motion_out",
                sidecar_spec_json=sidecar_path,
                images_dir=tmp_path,
            )
            self.assertEqual(hashlib.sha256(script_path.read_bytes()).hexdigest(), sha_before)
            self.assertEqual(plan_res["clips_rendered"], 1)
            svg_file = tmp_path / "motion_out" / plan_res["clips"][0]["svg"]
            self.assertTrue(svg_file.is_file())
            self.assertIn("<svg", svg_file.read_text(encoding="utf-8"))

            loaded_plan = load_motion_plan(Path(plan_res["motion_plan_path"]))
            self.assertEqual(set(loaded_plan.keys()), {2})
            bed_out = tmp_path / "spliced_bed.mp4"
            bed_res = build_b4_visual_bed([still_1, still_2, still_3], [2.5, 2.8, 2.5], bed_out, motion_plan=loaded_plan)
            self.assertEqual(bed_res["hybrid_clips"], 1)
            self.assertTrue(bed_out.is_file())

            over_cap_script = tmp_path / "over_cap.json"
            over_cap_script.write_text(
                json.dumps(
                    {
                        "beats": [
                            {"beat": i, "narration_display": "Bằng chứng mật", "evidence": {"highlight_text": "Bằng chứng"}}
                            for i in range(1, 6)
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "Vượt trần"):
                pre_render_episode_motion(over_cap_script, tmp_path / "over_out")

    def test_hybrid_thumbnail_2_layer_gates_and_m07(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            bg = _make_layer1_subject_art(tmp_path / "layer1.png", subject_on_right=True)
            out_jpg = tmp_path / "thumb_1280x720.jpg"

            rep = build_hybrid_thumbnail(
                bg_image=bg,
                hook_text="ÁN OAN 100 LẠNG",
                out_path=out_jpg,
                font_family="bevietnam",
                accent="yellow",
                stamp_text="HỒ SƠ MẬT",
                focus_circle=(0.72, 0.42, 0.14),
                is_true_crime=True,
            )
            self.assertEqual(rep["resolution"], "1280x720")
            self.assertLess(rep["bytes"], THUMBNAIL_MAX_BYTES)
            self.assertEqual(rep["text_side"], "left")
            self.assertTrue(rep["bottom_right_15pct_clear"])
            self.assertEqual(rep["gate_160x90"]["status"], "pass")
            with Image.open(out_jpg) as im_main:
                self.assertEqual(im_main.size, (1280, 720))
            self.assertTrue(Path(rep["gate_160x90"]["preview_path"]).is_file())
            with Image.open(rep["gate_160x90"]["preview_path"]) as im_prev:
                self.assertEqual(im_prev.size, (160, 90))

            bg_left_subj = _make_layer1_subject_art(tmp_path / "layer1_left.png", subject_on_right=False)
            rep_right = build_hybrid_thumbnail(
                bg_image=bg_left_subj,
                hook_text="BÍ MẬT PHÚT 94",
                out_path=tmp_path / "thumb_right.png",
                font_family="anton",
                accent="red",
                text_side="right",
                stamp_text="PHÚT 94",
                is_true_crime=False,
            )
            self.assertTrue(rep_right["bottom_right_15pct_clear"])
            self.assertLessEqual(rep_right["hook_bbox_1280x720"][3], int(720 * 0.79))
            self.assertEqual(rep_right["gate_160x90"]["status"], "pass")

            with self.assertRaisesRegex(ValueError, "từ 2 đến 4 từ"):
                build_hybrid_thumbnail(bg, "ĐÂY LÀ TIÊU ĐỀ QUÁ DÀI Năm Sáu", tmp_path / "bad_len.jpg")

            with self.assertRaisesRegex(ValueError, "Vi phạm M-07"):
                build_hybrid_thumbnail(bg, "VỤ ÁN PHÂN XÁC", tmp_path / "bad_m07.jpg", is_true_crime=True)
            masked_ok = check_m07_thumbnail_text("BÍ ẨN TH.ỊT NG.ƯỜI", is_true_crime=True)
            self.assertEqual(masked_ok["status"], "pass")

            with self.assertRaisesRegex(ValueError, "15% góc dưới bên phải"):
                build_hybrid_thumbnail(
                    bg,
                    "HỒ SƠ LẠNH",
                    tmp_path / "bad_br.jpg",
                    focus_circle=(0.90, 0.88, 0.08),
                )


if __name__ == "__main__":
    unittest.main()
