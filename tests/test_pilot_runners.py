"""Short-sample tests for #6835 pilot runners, D_HUD 9:16, Flow 24->30fps, and pre-render CLI."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

from movie_life import motion_templates, pilot_prerender, pipeline, pipeline_runners


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_sample_png(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    w, h = size
    # Deterministic gradient + subtle bands so panning/zooming produces real motion (not a flat solid color)
    small_w, small_h = max(32, w // 16), max(32, h // 16)
    small = Image.new("RGB", (small_w, small_h))
    px = small.load()
    r0, g0, b0 = color
    for y in range(small_h):
        for x in range(small_w):
            dx = int(50 * x / small_w)
            dy = int(50 * y / small_h)
            stripe = 20 if ((x + y) % 6 < 3) else -15
            px[x, y] = (
                max(0, min(255, r0 + dx + stripe)),
                max(0, min(255, g0 + dy - stripe // 2)),
                max(0, min(255, b0 + (dx + dy) // 2)),
            )
    img = small.resize((w, h), Image.Resampling.BICUBIC)
    img.save(path, format="PNG")
    return _sha256_file(path)


def _make_sample_24fps_flow_mp4(path: Path, *, width: int = 1080, height: int = 1920, dur_sec: float = 1.6) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate=24:duration={dur_sec}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=220:sample_rate=44100:duration={dur_sec}",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-shortest",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return _sha256_file(path)


def _make_mock_tts_wav(path: Path, dur_sec: float = 3.2) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=220:sample_rate=44100:duration={dur_sec}",
        "-af",
        "tremolo=f=4:d=0.6,volume=-10dB",
        "-c:a",
        "pcm_s16le",
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)


class PilotRunnersTest(unittest.TestCase):
    def test_pipeline_registers_pilot_lanes(self) -> None:
        self.assertIn("ky_an_chau_a", pipeline.RUNNERS)
        self.assertIn("wowfacts", pipeline.RUNNERS)
        self.assertIs(pipeline.RUNNERS["ky_an_chau_a"], pipeline_runners.run_ky_an_chau_a_episode)
        self.assertIs(pipeline.RUNNERS["wowfacts"], pipeline_runners.run_wowfacts_episode)

    def test_flow_clip_24fps_normalized_to_30fps_cfr(self) -> None:
        with TemporaryDirectory() as td:
            root = Path(td)
            src = root / "flow_24fps.mp4"
            out = root / "flow_30fps.mp4"
            _make_sample_24fps_flow_mp4(src, width=1080, height=1920, dur_sec=1.6)

            src_info = motion_templates.probe_video_stream(src)
            self.assertEqual(src_info["r_frame_rate"], "24/1")

            rep = motion_templates.normalize_flow_clip_to_30fps(src, out, width=1080, height=1920, fps=30)
            self.assertEqual(rep["r_frame_rate"], "30/1")
            self.assertEqual(rep["resolution"], "1080x1920")
            self.assertEqual(rep["pix_fmt"], "yuv420p")
            self.assertEqual(rep["codec_name"], "h264")
            self.assertTrue(rep["has_audio"])

    def test_d_hud_still_modes_and_guards(self) -> None:
        with TemporaryDirectory() as td:
            root = Path(td)
            still = root / "beat01.png"
            still_sha = _make_sample_png(still, (1080, 1920), (24, 52, 86))

            for motion in ("hud_counter", "parallax_zoom", "split_compare"):
                with self.subTest(motion=motion):
                    out = root / f"dhud_{motion}.mp4"
                    rep = motion_templates.render_d_hud_beat(
                        {
                            "source_mode": "still_to_hud_motion",
                            "source_asset": still.name,
                            "source_asset_sha256": still_sha,
                            "primary_motion": motion,
                            "hud_label": "TRÁI ĐẤT NGỪNG QUAY",
                            "hud_metric": "1.670 km/h",
                            "clip_duration_sec": 1.5,
                        },
                        out,
                        assets_dir=root,
                        width=1080,
                        height=1920,
                        fps=30,
                        preset="ultrafast",
                    )
                    self.assertEqual(rep["resolution"], "1080x1920")
                    self.assertEqual(rep["r_frame_rate"], "30/1")
                    self.assertEqual(rep["pix_fmt"], "yuv420p")
                    self.assertEqual(rep["codec_name"], "h264")
                    self.assertFalse(rep["has_audio"])

            # Guard: still_to_hud_motion cannot use flow_passthrough
            with self.assertRaises(ValueError):
                motion_templates.render_d_hud_beat(
                    {
                        "source_mode": "still_to_hud_motion",
                        "source_asset": still.name,
                        "source_asset_sha256": still_sha,
                        "primary_motion": "flow_passthrough",
                        "hud_label": "TEST",
                    },
                    root / "bad.mp4",
                    assets_dir=root,
                )

            # Guard: hud_label > 32 chars rejected
            with self.assertRaises(ValueError):
                motion_templates.render_d_hud_beat(
                    {
                        "source_mode": "still_to_hud_motion",
                        "source_asset": still.name,
                        "source_asset_sha256": still_sha,
                        "primary_motion": "hud_counter",
                        "hud_label": "A" * 33,
                    },
                    root / "bad2.mp4",
                    assets_dir=root,
                )

    def test_prerender_cli_and_pipeline_runner_ky_an_chau_a(self) -> None:
        with TemporaryDirectory() as td:
            repo_root = Path(td)
            ep_id = "ky_an_chau_a_smoke_test"
            ep_dir = repo_root / "work" / ep_id
            incoming = ep_dir / "incoming"
            assets_dir = ep_dir / "cd1_images"
            incoming.mkdir(parents=True)

            img1_sha = _make_sample_png(assets_dir / "beat01.png", (1920, 1080), (48, 36, 28))
            img2_sha = _make_sample_png(assets_dir / "beat02.png", (1920, 1080), (30, 42, 54))

            script = {
                "ep_id": ep_id,
                "lane": "ky_an_chau_a",
                "tts_voice": "VieNeu v3 Turbo · Thanh Bình",
                "beats": [
                    {
                        "beat": 1,
                        "section": "Mở hồ sơ",
                        "start_sec": 0.0,
                        "end_sec": 1.6,
                        "narration_display": "Hồ sơ vụ án mở ra với chứng cứ đầu tiên.",
                        "narration_tts": "Hồ sơ vụ án mở ra với chứng cứ đầu tiên.",
                    },
                    {
                        "beat": 2,
                        "section": "Đối chiếu",
                        "start_sec": 1.6,
                        "end_sec": 3.2,
                        "narration_display": "Hai nhân chứng đưa ra lời khai đối lập nhau.",
                        "narration_tts": "Hai nhân chứng đưa ra lời khai đối lập nhau.",
                    },
                ],
            }
            script_path = ep_dir / f"{ep_id}_script.json"
            script_path.write_text(json.dumps(script, ensure_ascii=False) + "\n", encoding="utf-8")
            script_sha = _sha256_file(script_path)

            still_manifest = incoming / "manifest_cd1_stills.json"
            still_manifest.write_text(json.dumps({"ep_id": ep_id, "items": []}), encoding="utf-8")
            still_manifest_sha = _sha256_file(still_manifest)

            sidecar = {
                "schema_version": 1,
                "ep_id": ep_id,
                "lane": "ky_an_chau_a",
                "template": "A",
                "script_sha256": script_sha,
                "cd1_still_manifest_sha256": still_manifest_sha,
                "resolution": "1920x1080",
                "fps": 30,
                "beats": [
                    {
                        "beat": 1,
                        "section": "Mở hồ sơ",
                        "evidence": {
                            "doc_image": "beat01.png",
                            "doc_image_sha256": img1_sha,
                            "doc_source": "Ảnh minh họa kiểm thử",
                            "doc_title": "HỒ SƠ VỤ ÁN · MỞ ĐẦU",
                            "primary_motion": "highlight",
                            "highlight_text": "chứng cứ đầu tiên",
                            "clip_duration_sec": 1.6,
                        },
                    },
                    {
                        "beat": 2,
                        "section": "Đối chiếu",
                        "evidence": {
                            "doc_image": "beat02.png",
                            "doc_image_sha256": img2_sha,
                            "doc_source": "Ảnh minh họa kiểm thử",
                            "doc_title": "HỒ SƠ VỤ ÁN · ĐỐI CHIẾU",
                            "primary_motion": "red_string",
                            "pins": [
                                {"id": "p1", "x": 0.3, "y": 0.4, "label": "Nhân chứng A"},
                                {"id": "p2", "x": 0.7, "y": 0.4, "label": "Nhân chứng B"},
                            ],
                            "links": [{"from": "p1", "to": "p2"}],
                            "clip_duration_sec": 1.6,
                        },
                    },
                ],
            }
            sidecar_path = incoming / f"{ep_id}_evidence_sidecar.json"
            sidecar_path.write_text(json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            # Run shared pre-render CLI -> motion_clips/beatXX_motion.mp4 + manifest_cd1.json
            rc = pilot_prerender.main(
                [
                    "build",
                    "--script-json",
                    str(script_path),
                    "--sidecar-json",
                    str(sidecar_path),
                    "--out-incoming-dir",
                    str(incoming),
                    "--assets-dir",
                    str(assets_dir),
                    "--still-manifest",
                    str(still_manifest),
                    "--approved-by",
                    "agy",
                    "--approval-task-id",
                    "6835",
                    "--preset",
                    "ultrafast",
                ]
            )
            self.assertEqual(rc, 0)
            manifest_path = incoming / "manifest_cd1.json"
            self.assertTrue(manifest_path.is_file())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["schema_version"], 1)
            self.assertEqual([it["beat_index"] for it in manifest["items"]], [0, 1])
            self.assertEqual([it["kind"] for it in manifest["items"]], ["motion_clip", "motion_clip"])
            self.assertEqual([it["clip"] for it in manifest["items"]], ["motion_clips/beat01_motion.mp4", "motion_clips/beat02_motion.mp4"])

            # Run registered production runner via pipeline.run_episode (mocking only VieNeu TTS)
            def fake_tts(*, ep_id, tts_text, episode_dir, cfg, repo_root):
                wav = episode_dir / f"{ep_id}_{cfg.voice_slug}_raw.wav"
                _make_mock_tts_wav(wav, dur_sec=3.2)
                rep_p = episode_dir / "tts_report.json"
                rep_p.write_text(
                    json.dumps(
                        {
                            "voice": cfg.voice,
                            "chunks": [
                                {"text": script["beats"][0]["narration_tts"], "audio_sec": 1.5, "pause_ms": 100},
                                {"text": script["beats"][1]["narration_tts"], "audio_sec": 1.5, "pause_ms": 100},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return wav, rep_p

            with patch.object(pipeline_runners, "synthesize_tts", side_effect=fake_tts):
                out_mp4 = pipeline.run_episode(ep_id, repo_root, pipeline.RUNNERS)

            self.assertTrue(out_mp4.is_file())
            info = motion_templates.probe_video_stream(out_mp4)
            self.assertEqual((info["width"], info["height"]), (1920, 1080))
            self.assertEqual(info["r_frame_rate"], "30/1")
            report = json.loads((out_mp4.parent / "render_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["intro_sec"], 0.0)
            self.assertEqual(report["outro_sec"], 0.0)

    def test_prerender_cli_and_pipeline_runner_wowfacts_9x16(self) -> None:
        with TemporaryDirectory() as td:
            repo_root = Path(td)
            ep_id = "flow2_whatif_smoke_test"
            ep_dir = repo_root / "work" / ep_id
            incoming = ep_dir / "incoming"
            assets_dir = ep_dir / "cd1_images"
            incoming.mkdir(parents=True)

            flow_sha = _make_sample_24fps_flow_mp4(assets_dir / "flow_clip_01.mp4", width=1080, height=1920, dur_sec=1.6)
            still_sha = _make_sample_png(assets_dir / "beat02.png", (1080, 1920), (16, 40, 72))

            script = {
                "ep_id": ep_id,
                "lane": "wowfacts",
                "tts_voice": "VieNeu v3 Turbo · Hải Đăng",
                "beats": [
                    {
                        "beat": 1,
                        "section": "Hook",
                        "start_sec": 0.0,
                        "end_sec": 1.6,
                        "narration_display": "Điều gì xảy ra nếu Trái Đất ngừng quay?",
                        "narration_tts": "Điều gì xảy ra nếu Trái Đất ngừng quay?",
                    },
                    {
                        "beat": 2,
                        "section": "Quán tính",
                        "start_sec": 1.6,
                        "end_sec": 3.2,
                        "narration_display": "Khí quyển vẫn lao đi với tốc độ cực lớn.",
                        "narration_tts": "Khí quyển vẫn lao đi với tốc độ cực lớn.",
                    },
                ],
            }
            script_path = ep_dir / f"{ep_id}_script.json"
            script_path.write_text(json.dumps(script, ensure_ascii=False) + "\n", encoding="utf-8")
            script_sha = _sha256_file(script_path)

            still_manifest = incoming / "manifest_cd1_stills.json"
            still_manifest.write_text(json.dumps({"ep_id": ep_id, "items": []}), encoding="utf-8")
            still_manifest_sha = _sha256_file(still_manifest)

            sidecar = {
                "schema_version": 1,
                "ep_id": ep_id,
                "lane": "wowfacts",
                "template": "D_HUD",
                "script_sha256": script_sha,
                "cd1_still_manifest_sha256": still_manifest_sha,
                "resolution": "1080x1920",
                "fps": 30,
                "beats": [
                    {
                        "beat": 1,
                        "section": "Hook",
                        "hud": {
                            "source_mode": "flow_3d_clip",
                            "source_asset": "flow_clip_01.mp4",
                            "source_asset_sha256": flow_sha,
                            "primary_motion": "flow_passthrough",
                            "hud_label": "TRÁI ĐẤT DỪNG QUAY",
                            "hud_metric": "T+00:01s",
                            "clip_duration_sec": 1.6,
                        },
                    },
                    {
                        "beat": 2,
                        "section": "Quán tính",
                        "hud": {
                            "source_mode": "still_to_hud_motion",
                            "source_asset": "beat02.png",
                            "source_asset_sha256": still_sha,
                            "primary_motion": "hud_counter",
                            "hud_label": "GIÓ SIÊU THAN XÍCH ĐẠO",
                            "hud_metric": "1.670 km/h",
                            "clip_duration_sec": 1.6,
                        },
                    },
                ],
            }
            sidecar_path = incoming / f"{ep_id}_evidence_sidecar.json"
            sidecar_path.write_text(json.dumps(sidecar, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

            rc = pilot_prerender.main(
                [
                    "build",
                    "--script-json",
                    str(script_path),
                    "--sidecar-json",
                    str(sidecar_path),
                    "--out-incoming-dir",
                    str(incoming),
                    "--assets-dir",
                    str(assets_dir),
                    "--still-manifest",
                    str(still_manifest),
                    "--approved-by",
                    "agy",
                    "--approval-task-id",
                    "6835",
                    "--preset",
                    "ultrafast",
                ]
            )
            self.assertEqual(rc, 0)

            def fake_tts(*, ep_id, tts_text, episode_dir, cfg, repo_root):
                wav = episode_dir / f"{ep_id}_{cfg.voice_slug}_raw.wav"
                _make_mock_tts_wav(wav, dur_sec=3.2)
                rep_p = episode_dir / "tts_report.json"
                rep_p.write_text(
                    json.dumps(
                        {
                            "voice": cfg.voice,
                            "chunks": [
                                {"text": script["beats"][0]["narration_tts"], "audio_sec": 1.5, "pause_ms": 100},
                                {"text": script["beats"][1]["narration_tts"], "audio_sec": 1.5, "pause_ms": 100},
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )
                return wav, rep_p

            with patch.object(pipeline_runners, "synthesize_tts", side_effect=fake_tts):
                out_mp4 = pipeline.run_episode(ep_id, repo_root, pipeline.RUNNERS)

            self.assertTrue(out_mp4.is_file())
            info = motion_templates.probe_video_stream(out_mp4)
            self.assertEqual((info["width"], info["height"]), (1080, 1920))
            self.assertEqual(info["r_frame_rate"], "30/1")
            report = json.loads((out_mp4.parent / "render_report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "pass")
            self.assertEqual(report["intro_sec"], 0.0)
            self.assertEqual(report["outro_sec"], 0.0)


if __name__ == "__main__":
    unittest.main()
