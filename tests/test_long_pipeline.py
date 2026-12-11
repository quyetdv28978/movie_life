"""Tests for long-episode pipeline safety (#1292):
1. korva_long_tts.py disk checkpoint/resume across mid-run SIGKILL.
2. pre_normalize_audio() + render_b2_episode(audio_pre_normalized=True) single-pass video mux.
3. benchmarks/render_long_episode.py generalized CLI end-to-end.
"""

from __future__ import annotations

import json
import math
import os
import random
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave
from pathlib import Path

from PIL import Image

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "benchmarks"))

from movie_life.render import (  # noqa: E402
    _measure_loudness,
    check_motion_smoothness,
    pre_normalize_audio,
    render_b2_episode,
)
from render_long_episode import (  # noqa: E402
    build_cd3_subtitles,
    build_fast_visual_bed,
    compute_beat_timings,
    run_phowhisper_medium_stt,
)


def _make_loud_wav(path: Path, seconds: float = 3.0, sr: int = 24000) -> Path:
    random.seed(11)
    n = int(seconds * sr)
    samples = []
    for i in range(n):
        t = i / sr
        tone = 0.4 * math.sin(2 * math.pi * 440 * t)
        click = 0.85 if i % int(0.4 * sr) < 20 else 0.0
        s = max(-0.98, min(0.98, tone + click))
        samples.append(int(s * 32767))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))
    return path


def _make_test_img(path: Path, color: tuple[int, int, int]) -> Path:
    img = Image.new("RGB", (640, 360), color=color)
    img.save(path, format="PNG")
    return path


class TestLongPipeline(unittest.TestCase):
    def test_korva_tts_checkpoint_resume_after_kill(self) -> None:
        """Kill korva_long_tts.py mid-run (SIGKILL), then re-run and verify resume from checkpoint."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            fake_pkg = td_path / "fake_site"
            fake_pkg.mkdir()
            calls_log = td_path / "synth_calls.log"
            # Fake korvatts module: sleeps 0.35s per chunk so we can kill mid-run cleanly
            (fake_pkg / "korvatts.py").write_text(
                f"""import os, time, wave, struct, math
from pathlib import Path
CALLS = Path({str(calls_log)!r})
class TTS:
    def synthesize(self, text, voice="khanh_vy", lang="vi"):
        with CALLS.open("a", encoding="utf-8") as f:
            f.write(text + "\\n")
        time.sleep(0.35)
        sr = 24000
        n = int(0.4 * sr)
        samples = [int(0.2 * 32767 * math.sin(2 * math.pi * 330 * i / sr)) for i in range(n)]
        return samples, sr
    def save_audio(self, wav, path):
        with wave.open(path, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(24000)
            wf.writeframes(struct.pack("<" + "h" * len(wav), *wav))
""",
                encoding="utf-8",
            )

            txt = td_path / "input.txt"
            txt.write_text(
                "Câu một ngắn gọn. Câu hai tiếp theo. Câu ba ở giữa. Câu bốn gần cuối. Câu năm kết thúc.",
                encoding="utf-8",
            )
            out_wav = td_path / "out.wav"
            ckpt_dir = td_path / "ckpt"
            report_json = td_path / "report.json"

            env = os.environ.copy()
            env["PYTHONPATH"] = f"{fake_pkg}:{REPO / 'src'}"
            cmd = [
                sys.executable,
                str(REPO / "benchmarks/korva_long_tts.py"),
                "--text-file",
                str(txt),
                "--out-wav",
                str(out_wav),
                "--checkpoint-dir",
                str(ckpt_dir),
                "--report-json",
                str(report_json),
                "--max-chars",
                "25",
            ]

            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            # Wait until at least 2 chunks are checkpointed on disk, then SIGKILL
            deadline = time.monotonic() + 10.0
            while time.monotonic() < deadline:
                done_chunks = list(ckpt_dir.glob("chunk_*.wav"))
                if len(done_chunks) >= 2:
                    break
                time.sleep(0.1)
            proc.send_signal(signal.SIGKILL)
            proc.wait(timeout=5)

            saved_before_resume = sorted(p.name for p in ckpt_dir.glob("chunk_*.wav"))
            self.assertGreaterEqual(len(saved_before_resume), 2)
            self.assertFalse(out_wav.exists())

            # Re-run: must resume from saved checkpoints and only synthesize remaining chunks
            res = subprocess.run(cmd, env=env, check=True, capture_output=True, text=True)
            self.assertIn("RESUMED from checkpoint", res.stdout)
            report = json.loads(report_json.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "ok")
            self.assertGreaterEqual(report["resumed_chunks"], 2)
            self.assertEqual(report["resumed_chunks"] + report["synthesized_chunks"], report["num_chunks"])
            self.assertTrue(out_wav.exists())
            self.assertGreater(report["audio_duration_sec"], 1.5)

    def test_pre_normalize_and_single_pass_mux(self) -> None:
        """pre_normalize_audio outputs -14 LUFS / TP <= -1.0 dBTP .m4a; render_b2_episode muxes with 0 TP retries."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wav = _make_loud_wav(td_path / "hot.wav", seconds=3.0)
            norm_m4a = td_path / "norm.m4a"
            norm_res = pre_normalize_audio(wav, norm_m4a)
            self.assertTrue(norm_m4a.exists())
            self.assertEqual(norm_res["true_peak_status"], "pass")
            self.assertLessEqual(norm_res["true_peak_dbtp"], -1.0)

            bg_mp4 = td_path / "bg.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "color=c=black:s=320x180:r=15:d=3",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(bg_mp4),
                ],
                check=True,
                capture_output=True,
            )
            out_mp4 = td_path / "ep.mp4"
            res = render_b2_episode(bg_mp4, norm_m4a, out_mp4, audio_pre_normalized=True)
            self.assertEqual(res["tp_rounds"], 0)
            self.assertEqual(res["true_peak_status"], "pass")
            self.assertTrue(res["audio_pre_normalized"])
            m = _measure_loudness(out_mp4)
            self.assertLessEqual(m["tp"], -1.0)

    def test_render_long_episode_cli_e2e(self) -> None:
        """Generalized render_long_episode.py CLI renders 4-beat script + audio + images to 1080p MP4."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            img_dir = td_path / "imgs"
            img_dir.mkdir()
            _make_test_img(img_dir / "img_01.png", (30, 60, 120))
            _make_test_img(img_dir / "img_02.png", (120, 40, 60))
            wav = _make_loud_wav(td_path / "narration.wav", seconds=4.0)
            script = {
                "title": "Test Long Episode",
                "episode": "test_long_ep",
                "beats": [
                    {"beat": 1, "narration_display": "Beat 1 năm 2025.", "narration_tts": "Beat một năm hai nghìn không trăm hai mươi lăm.", "visual_prompt": "Original illustration, scene 1, no text."},
                    {"beat": 2, "narration_display": "Beat 2 phân tích.", "narration_tts": "Beat hai phân tích.", "visual_prompt": "Original illustration, scene 2, no text."},
                    {"beat": 3, "narration_display": "Beat 3 cao trào.", "narration_tts": "Beat ba cao trào.", "visual_prompt": "Original illustration, scene 3, no text."},
                    {"beat": 4, "narration_display": "Đăng ký kênh nhé.", "narration_tts": "Đăng ký kênh nhé.", "visual_prompt": "Original illustration, scene 4, no text."},
                ],
            }
            script_path = td_path / "script.json"
            script_path.write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
            out_mp4 = td_path / "out.mp4"
            work_dir = td_path / "work"

            subprocess.run(
                [
                    sys.executable,
                    str(REPO / "benchmarks/render_long_episode.py"),
                    "--script-json", str(script_path),
                    "--audio", str(wav),
                    "--images-dir", str(img_dir),
                    "--out-mp4", str(out_mp4),
                    "--work-dir", str(work_dir),
                    "--width", "640",
                    "--height", "360",
                    "--fps", "15",
                    "--skip-self-review",
                    "--intro-sec", "4",
                    "--outro-sec", "12",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertTrue(out_mp4.exists())
            rep = json.loads((work_dir / "render_report.json").read_text(encoding="utf-8"))
            self.assertEqual(rep["beat_cuts_count"], 4)
            self.assertFalse(rep["branding"]["enabled"])
            self.assertEqual(rep["total_duration_sec"], 4.0)
            self.assertFalse((work_dir / "endscreen_cta.png").exists())
            self.assertEqual(rep["pre_normalize"]["true_peak_status"], "pass")
            self.assertEqual(rep["render"]["true_peak_status"], "pass")

    def test_pillow_subpixel_bed_smooth_and_jitter_detected(self) -> None:
        """Pillow sub-pixel bed passes motion smoothness check; legacy zoompan jitter fails it."""
        from PIL import ImageDraw

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            im = Image.new("RGB", (640, 426), color=(30, 35, 45))
            dr = ImageDraw.Draw(im)
            for x in range(0, 640, 8):
                dr.line([(x, 0), (x, 426)], fill=((x * 7) % 180 + 40, (x * 5) % 160 + 40, 120), width=2)
            for y in range(0, 426, 8):
                dr.line([(0, y), (640, y)], fill=(120, (y * 7) % 180 + 40, (y * 3) % 160 + 40), width=2)
            img_path = td_path / "textured.png"
            im.save(img_path, format="PNG")

            smooth_mp4 = td_path / "smooth.mp4"
            bed_res = build_fast_visual_bed(
                [img_path],
                [4.0],
                smooth_mp4,
                width=640,
                height=360,
                fps=30,
                static_last_beat=False,
            )
            self.assertEqual(bed_res["engine"], "pillow-subpixel-bicubic")
            smooth_chk = check_motion_smoothness(smooth_mp4, width=640, height=360)
            self.assertEqual(smooth_chk["status"], "pass", smooth_chk)
            self.assertEqual(smooth_chk["jitter_windows_count"], 0)

            # Replicate the old low-prescale zoompan stair-stepping jitter
            jitter_mp4 = td_path / "jitter.mp4"
            vf = (
                "scale=747:420:force_original_aspect_ratio=increase,crop=747:420,"
                "zoompan=z='1+0.12*on/120':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=120:s=640x360:fps=30"
            )
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-i", str(img_path),
                    "-t", "4.0", "-vf", vf,
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20", "-pix_fmt", "yuv420p",
                    str(jitter_mp4),
                ],
                check=True,
                capture_output=True,
            )
            jitter_chk = check_motion_smoothness(jitter_mp4, width=640, height=360)
            self.assertEqual(jitter_chk["status"], "fail", jitter_chk)
            self.assertGreaterEqual(jitter_chk["jitter_windows_count"], 1)

    def test_convert_ass_to_srt_collapses_word_by_word(self) -> None:
        """convert_ass_to_srt strips ASS tags and merges consecutive word-by-word cues."""
        from render_long_episode import convert_ass_to_srt

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ass_path = td_path / "sample.ass"
            ass_path.write_text(
                "[Events]\n"
                "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                "Dialogue: 0,0:00:00.00,0:00:00.50,Default,,0,0,0,,{\\c&H00FFFF&}Xin{\\c&HFFFFFF&} chào mọi người\n"
                "Dialogue: 0,0:00:00.50,0:00:01.00,Default,,0,0,0,,Xin {\\c&H00FFFF&}chào{\\c&HFFFFFF&} mọi người\n"
                "Dialogue: 0,0:00:01.20,0:00:02.50,Default,,0,0,0,,Dòng một\\NDòng hai\n",
                encoding="utf-8",
            )
            srt_path = td_path / "sample.srt"
            convert_ass_to_srt(ass_path, srt_path)
            content = srt_path.read_text(encoding="utf-8")
            self.assertIn("00:00:00,000 --> 00:00:01,000\nXin chào mọi người", content)
            self.assertIn("00:00:01,200 --> 00:00:02,500\nDòng một\nDòng hai", content)
            self.assertNotIn("{\\c", content)

    def test_render_long_episode_with_shorts_candidates_and_srt(self) -> None:
        """CĐ4 CLI exports .srt and cuts 2 Shorts from clean visual_bed.mp4 when shorts_candidates present."""
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wav = _make_loud_wav(td_path / "narration.wav", seconds=6.0)
            img_dir = td_path / "imgs"
            img_dir.mkdir()
            for idx, col in enumerate(((40, 60, 120), (120, 50, 70), (50, 110, 80), (90, 80, 40)), start=1):
                _make_test_img(img_dir / f"img_{idx:02d}.png", col)
            script = {
                "title": "Test Episode With Shorts",
                "episode": "test_ep_shorts",
                "language": "vi",
                "beats": [
                    {"beat": 1, "start_sec": 0.0, "end_sec": 1.5, "narration_display": "Câu mở đầu cực gắt.", "narration_tts": "Câu mở đầu cực gắt."},
                    {"beat": 2, "start_sec": 1.5, "end_sec": 3.0, "narration_display": "Bí mật bắt đầu lộ diện.", "narration_tts": "Bí mật bắt đầu lộ diện."},
                    {"beat": 3, "start_sec": 3.0, "end_sec": 4.5, "narration_display": "Cú ngoặt không ai ngờ tới.", "narration_tts": "Cú ngoặt không ai ngờ tới."},
                    {"beat": 4, "start_sec": 4.5, "end_sec": 6.0, "narration_display": "Đăng ký kênh để xem tiếp.", "narration_tts": "Đăng ký kênh để xem tiếp."},
                ],
                "shorts_candidates": [
                    {
                        "start_beat": 1,
                        "end_beat": 2,
                        "hook_title": "BÍ MẬT MỞ ĐẦU",
                        "cta_text": "Xem trọn tập dài ở link ghim",
                    },
                    {
                        "start_beat": 3,
                        "end_beat": 4,
                        "hook_title": "CÚ NGOẶT CHẤN ĐỘNG",
                        "cta_text": "Bấm link tập dài dưới bình luận",
                    },
                ],
            }
            script_path = td_path / "script.json"
            script_path.write_text(json.dumps(script, ensure_ascii=False), encoding="utf-8")
            out_mp4 = td_path / "out" / "test_ep_shorts_episode.mp4"
            work_dir = td_path / "work"

            subprocess.run(
                [
                    sys.executable,
                    str(REPO / "benchmarks/render_long_episode.py"),
                    "--script-json", str(script_path),
                    "--audio", str(wav),
                    "--images-dir", str(img_dir),
                    "--out-mp4", str(out_mp4),
                    "--work-dir", str(work_dir),
                    "--width", "640",
                    "--height", "360",
                    "--fps", "15",
                    "--skip-self-review",
                ],
                check=True,
                capture_output=True,
                text=True,
            )
            self.assertTrue(out_mp4.exists())
            out_srt = out_mp4.parent / "test_ep_shorts_episode.srt"
            self.assertTrue(out_srt.exists())
            self.assertIn("Câu mở đầu cực gắt.", out_srt.read_text(encoding="utf-8"))
            self.assertFalse((work_dir / "clean_master.mp4").exists())

            rep = json.loads((work_dir / "render_report.json").read_text(encoding="utf-8"))
            self.assertEqual(len(rep["shorts"]), 2)
            for s in rep["shorts"]:
                self.assertTrue(Path(s["out_mp4"]).is_file())
                self.assertEqual(s["resolution"], "1080x1920")
                self.assertEqual(s["true_peak_status"], "pass")
                self.assertTrue(s.get("srt_file") and Path(s["srt_file"]).is_file())

    def test_cd3_tier1_stt_and_wer_fallback_to_tts_chunks(self) -> None:
        """#2897: nominal 15s grid ignored; STT <=0.35 WER uses word alignment, >0.35 falls back to tts_chunk_anchored."""
        beats = [
            {"beat": 1, "start_sec": 0.0, "end_sec": 15.0, "narration_display": "Câu ngắn mở đầu.", "narration_tts": "Câu ngắn mở đầu."},
            {
                "beat": 2,
                "start_sec": 15.0,
                "end_sec": 30.0,
                "narration_display": "Câu thứ hai dài gấp nhiều lần câu mở đầu để kiểm chứng trọng số số từ thật sự.",
                "narration_tts": "Câu thứ hai dài gấp nhiều lần câu mở đầu để kiểm chứng trọng số số từ thật sự.",
            },
        ]
        # Must NOT split 20.0s into 10.0s + 10.0s despite equal 15s nominal start_sec/end_sec
        timings = compute_beat_timings(beats, audio_duration_sec=20.0)
        self.assertLess(timings[0]["duration_sec"], 5.0)
        self.assertGreater(timings[1]["duration_sec"], 15.0)

        with self.assertRaises(ValueError):
            run_phowhisper_medium_stt(Path("dummy.wav"), {"beats": beats}, model_id="qbsmlabs/PhoWhisper-small")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            wav = _make_loud_wav(td_path / "narration.wav", seconds=10.0)
            script = {"episode": "test_cd3", "language": "vi", "beats": beats}
            tts_rep = {
                "provider": "korva-tts",
                "voice": "huu_dat",
                "max_chars": 40,
                "pause_ms": 180,
                "audio_duration_sec": 10.0,
                "chunks": [
                    {"index": 1, "chars": 16, "words": 4, "audio_sec": 2.0},
                    {"index": 2, "chars": 78, "words": 19, "audio_sec": 7.82},
                ],
            }

            # 1) Tier 1: Good STT (WER = 0.0 <= 0.35) -> phowhisper_medium_word_aligned
            all_words = "Câu ngắn mở đầu Câu thứ hai dài gấp nhiều lần câu mở đầu để kiểm chứng trọng số số từ thật sự".split()
            stt_good = td_path / "stt_good.json"
            stt_words = []
            for idx_w, w in enumerate(all_words):
                s = round(idx_w * (2.0 / 4), 3) if idx_w < 4 else round(2.18 + (idx_w - 4) * (7.82 / 19), 3)
                e = round((idx_w + 1) * (2.0 / 4), 3) if idx_w < 4 else round(2.18 + (idx_w - 3) * (7.82 / 19), 3)
                stt_words.append({"word": w.lower(), "start": s, "end": e})
            stt_good.write_text(json.dumps({"wer": 0.0, "words": stt_words}, ensure_ascii=False), encoding="utf-8")

            res1 = build_cd3_subtitles(
                script=script,
                audio_path=wav,
                out_ass=td_path / "t1.ass",
                work_dir=td_path,
                tts_report=tts_rep,
                stt_json=stt_good,
                intro_sec=4.0,
            )
            self.assertEqual(res1["timing_method"], "phowhisper_medium_word_aligned")
            self.assertEqual(res1["sync_check"]["status"], "pass")
            self.assertLessEqual(res1["sync_check"]["max_abs_delta_sec"], 1.0)

            # 2) Tier 2 fallback: High WER (0.52 > 0.35) -> tts_chunk_anchored
            stt_bad = td_path / "stt_bad.json"
            stt_bad.write_text(json.dumps({"wer": 0.52, "words": stt_words[:3]}, ensure_ascii=False), encoding="utf-8")
            res2 = build_cd3_subtitles(
                script=script,
                audio_path=wav,
                out_ass=td_path / "t2.ass",
                work_dir=td_path,
                tts_report=tts_rep,
                stt_json=stt_bad,
                intro_sec=4.0,
            )
            self.assertEqual(res2["timing_method"], "tts_chunk_anchored")
            self.assertEqual(res2["sync_check"]["status"], "pass")
            self.assertLessEqual(res2["sync_check"]["max_abs_delta_sec"], 0.25)

    def test_sync_and_clean_retains_cd1_images_on_drive(self) -> None:
        """#2897: sync-and-clean.sh stages work/<ep>/cd1_images into 04_Anh_Review/cd1_images before cleaning work/."""
        rclone_bin = Path("/opt/data/.local/bin/rclone")
        if not rclone_bin.is_file():
            self.skipTest("rclone binary not installed in test environment")

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ep = "an_xua_tap99_test"
            out_root = td_path / "out"
            work_root = td_path / "vps_work"
            repo_work_root = td_path / "repo_work"
            remote_root = td_path / "drive_out"

            (out_root / ep).mkdir(parents=True)
            (out_root / ep / f"{ep}_episode.mp4").write_bytes(b"mp4data")
            (out_root / ep / f"{ep}.ass").write_text("[Script Info]\n", encoding="utf-8")
            (repo_work_root / ep / "cd1_images").mkdir(parents=True)
            _make_test_img(repo_work_root / ep / "cd1_images" / "img_01.png", (20, 40, 60))
            (repo_work_root / ep / "beat_map.json").write_text("[1, 1]", encoding="utf-8")
            (repo_work_root / ep / "manifest_cd1.json").write_text('{"images":[]}', encoding="utf-8")

            env = os.environ.copy()
            env.update(
                {
                    "RCLONE_REMOTE": str(remote_root),
                    "RCLONE_BIN": str(rclone_bin),
                    "OUT_ROOT": str(out_root),
                    "WORK_ROOT": str(work_root),
                    "REPO_WORK_ROOT": str(repo_work_root),
                }
            )
            subprocess.run(
                ["bash", str(REPO / "infra/vps/sync-and-clean.sh"), ep, "--project", "Án xưa Việt Nam", "--episode-dir", "Tập 99"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            dest = remote_root / "Án xưa Việt Nam" / "Tập 99"
            self.assertTrue((dest / "04_Anh_Review" / "cd1_images" / "img_01.png").is_file())
            self.assertTrue((dest / "03_Kich_Ban_Code" / "beat_map.json").is_file())
            self.assertTrue((dest / "03_Kich_Ban_Code" / "manifest_cd1.json").is_file())
            self.assertFalse((repo_work_root / ep).exists())

    def test_sync_and_clean_keeps_local_bundle_on_remote_hash_mismatch(self) -> None:
        rclone_bin = Path("/opt/data/.local/bin/rclone")
        if not rclone_bin.is_file():
            self.skipTest("rclone binary not installed in test environment")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ep = "an_xua_bad_remote_test"
            out = root / "out" / ep
            out.mkdir(parents=True)
            local = out / f"{ep}.mp4"
            local.write_bytes(b"approved bytes")
            fake = root / "rclone"
            fake.write_text(
                f'#!/bin/bash\nif [[ "$1" == cat ]]; then printf "corrupt bytes"; else exec "{rclone_bin}" "$@"; fi\n',
                encoding="utf-8",
            )
            fake.chmod(0o700)
            work = root / "work" / ep
            work.mkdir(parents=True)
            env = {
                **os.environ, "RCLONE_REMOTE": str(root / "remote"), "RCLONE_BIN": str(fake),
                "OUT_ROOT": str(out.parent), "WORK_ROOT": str(work.parent),
                "REPO_WORK_ROOT": str(root / "repo_work"),
            }
            check = subprocess.run(
                ["bash", str(REPO / "infra/vps/sync-and-clean.sh"), ep],
                env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(check.returncode, 0)
            self.assertIn("SHA-256 nguồn/đích không khớp", check.stderr)
            self.assertEqual((out / "01_Video_MP4" / local.name).read_bytes(), b"approved bytes")
            self.assertTrue(work.is_dir())


if __name__ == "__main__":
    unittest.main()
