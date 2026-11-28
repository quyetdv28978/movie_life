"""Unit tests for movie_life thin orchestration layer, fact-check, and movie-narrator wrapper."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from movie_life.factcheck import evaluate_tmdb_coverage, probe_tmdb_vi_coverage
from movie_life.orchestrator import EpisodeOrchestrator, JobQueue
from movie_life.render import (
    format_ass_time,
    render_b2_episode,
    render_b3_shorts,
    self_review_render,
    split_captions,
    write_ass_subtitles,
)
from movie_life.text_norm import assert_no_raw_digits, int_to_vi_words, normalize_vi_numbers
from movie_life.tools.movie_narrator import (
    DEFAULT_GEMINI_MODEL,
    GEMINI_OPENAI_BASE_URL,
    MovieNarratorConfig,
    build_command,
    build_env,
    run_movie_narrator,
)


class TestMVP(unittest.TestCase):
    def test_job_queue_fifo_and_status(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            q = JobQueue(Path(td) / "jobs.db")
            j1 = q.enqueue("ep01", {"movie": "Inception"})
            j2 = q.enqueue("ep02", {"movie": "Parasite"})
            claimed = q.claim_next()
            self.assertIsNotNone(claimed)
            assert claimed is not None
            self.assertEqual(claimed["id"], j1)
            self.assertEqual(claimed["episode_id"], "ep01")
            q.finish(j1, "done")
            claimed2 = q.claim_next()
            assert claimed2 is not None
            self.assertEqual(claimed2["id"], j2)

    def test_orchestrator_saves_artifacts_and_stops_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            orch = EpisodeOrchestrator(Path(td) / "artifacts")

            def s1(stage_dir: Path, ctx: dict) -> dict:
                (stage_dir / "note.txt").write_text("ok", encoding="utf-8")
                return {"title": "Inception"}

            def s2(stage_dir: Path, ctx: dict) -> dict:
                raise ValueError("boom")

            def s3(stage_dir: Path, ctx: dict) -> dict:
                return {"should_not_run": True}

            res = orch.run_episode("ep01", [("factcheck", s1), ("script", s2), ("tts", s3)])
            self.assertEqual([r.status for r in res], ["ok", "failed"])
            self.assertTrue((Path(td) / "artifacts" / "ep01" / "factcheck" / "result.json").exists())
            self.assertTrue((Path(td) / "artifacts" / "ep01" / "pipeline.jsonl").exists())
            self.assertTrue((Path(td) / "artifacts" / "ep01" / "manifest.json").exists())

    def test_tmdb_vi_threshold_rule(self) -> None:
        # 3/5 < 4/5 -> must fall back to en-US + LLM translate/summarize
        items_low = [{"has_vi_overview": i < 3} for i in range(5)]
        low = evaluate_tmdb_coverage(items_low)
        self.assertEqual(low["recommended_strategy"], "en-US + LLM translate/summarize")

        # 4/5 >= 4/5 -> vi-VN direct
        items_ok = [{"has_vi_overview": i < 4} for i in range(5)]
        ok = evaluate_tmdb_coverage(items_ok)
        self.assertEqual(ok["recommended_strategy"], "vi-VN direct")

        # Missing key returns blocked_missing_key cleanly
        blocked = probe_tmdb_vi_coverage([27205], api_key="")
        self.assertEqual(blocked["status"], "blocked_missing_key")

    def test_movie_narrator_wrapper_env_and_dry_run(self) -> None:
        cfg = MovieNarratorConfig(
            video_path=Path("/work/input.mp4"),
            output_dir=Path("/out/ep01"),
            tts_provider="openai",
            tts_base_url="http://127.0.0.1:8090/v1",
        )
        env = build_env(cfg, base_env={"GEMINI_API_KEY": "test-key"})
        self.assertEqual(env["OPENAI_API_KEY"], "test-key")
        self.assertEqual(env["OPENAI_BASE_URL"], GEMINI_OPENAI_BASE_URL)
        self.assertEqual(env["OPENAI_MODEL"], DEFAULT_GEMINI_MODEL)
        self.assertEqual(env["MN_TTS_PROVIDER"], "openai")
        self.assertEqual(env["MN_TTS_BASE_URL"], "http://127.0.0.1:8090/v1")
        cmd = build_command(cfg)
        self.assertIn("--duration", cmd)
        dry = run_movie_narrator(cfg, dry_run=True)
        self.assertTrue(dry["dry_run"])

    def test_supplement_benchmarks_metadata(self) -> None:
        bench_dir = Path(__file__).resolve().parents[1] / "benchmarks"
        sys.path.insert(0, str(bench_dir))
        import b1_tts_shootout  # type: ignore[import-not-found]
        import b1b_phowhisper_stt  # type: ignore[import-not-found]
        import b4_fastsd_cpu  # type: ignore[import-not-found]
        import b4_still_motion  # type: ignore[import-not-found]

        self.assertEqual(
            dict(b1b_phowhisper_stt.MODELS),
            {
                "small": "qbsmlabs/PhoWhisper-small",
                "medium": "qbsmlabs/PhoWhisper-medium",
                "large": "kiendt/PhoWhisper-large-ct2",
            },
        )
        self.assertIn("zerotts", b1_tts_shootout.LICENSE_NOTES)
        self.assertIn("MIT", b1_tts_shootout.LICENSE_NOTES["zerotts"]["license"])
        self.assertEqual(b1_tts_shootout._voice_slug("Minh Quân"), "minh_quan")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Without korvatts/vieneu installed on host, both return clean Docker instructions
            k = b1_tts_shootout.render_korva(td_path)
            v = b1_tts_shootout.render_vieneu(td_path)
            self.assertEqual(k["status"], "requires_docker_onnx_container")
            self.assertIn("korvatts", str(k["instructions"]))
            self.assertEqual(v["status"], "requires_docker_onnx_container")
            self.assertIn("vieneu==3.7.1", str(v["instructions"]))
            # WAV duration fallback works without ffprobe
            import wave

            wav_path = td_path / "t.wav"
            with wave.open(str(wav_path), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 16000)
            self.assertEqual(b1_tts_shootout.probe_duration_sec(wav_path), 1.0)
        self.assertEqual(b4_fastsd_cpu.DEFAULT_MODEL_ID, "IDKiro/sdxs-512-dreamshaper")
        self.assertEqual(b4_fastsd_cpu.LICENSE_AUDIT["recommended_model"], "IDKiro/sdxs-512-dreamshaper")
        self.assertIn("sd-turbo", b4_fastsd_cpu.LICENSE_AUDIT["avoid_for_monetized"])
        with self.assertRaises(ValueError):
            b4_fastsd_cpu.run_fastsd_trial("http://127.0.0.1:8000", Path("/tmp"), model_id="IDKiro/sdxs-512-0.9")
        self.assertEqual(b4_still_motion.VPS_DEFAULT_PRESET, "veryfast")
        self.assertEqual(b4_still_motion.VPS_DEFAULT_TEMP_SCALE_FACTOR, 2)

    def test_render_b2_b3_and_ass(self) -> None:
        self.assertEqual(format_ass_time(0.0), "0:00:00.00")
        self.assertEqual(format_ass_time(65.432), "0:01:05.43")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ass_path = write_ass_subtitles(
                [{"start_sec": 0, "end_sec": 2, "text": "Xin chào Inception", "style": "HookBold"}],
                td_path / "sub.ass",
                play_res=(1920, 1080),
            )
            ass_text = ass_path.read_text(encoding="utf-8")
            self.assertIn("Dialogue: 0,0:00:00.00,0:00:02.00,HookBold", ass_text)

            # Generate tiny 3s test clip + 2s wav and verify B2 + B3 end-to-end
            import subprocess
            import wave

            vid = td_path / "bg.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=15:d=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
                ],
                check=True,
                capture_output=True,
            )
            wav = td_path / "voice.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * 32000)

            b2 = render_b2_episode(vid, wav, td_path / "ep.mp4", ass_path=ass_path)
            self.assertGreater(b2["bytes"], 1000)
            self.assertEqual(b2["resolution"], "1920x1080")

            b3 = render_b3_shorts(
                td_path / "ep.mp4",
                [{"start_sec": 0.0, "end_sec": 1.5, "hook_title": "Hook 1"}],
                td_path / "shorts",
            )
            self.assertEqual(len(b3), 1)
            self.assertEqual(b3[0]["resolution"], "1080x1920")
            self.assertGreater(b3[0]["bytes"], 1000)

            with self.assertRaises(ValueError):
                render_b3_shorts(td_path / "ep.mp4", [{"start_sec": 2.0, "end_sec": 1.0}], td_path / "bad")

    def test_text_norm_and_parasite_tts_guard(self) -> None:
        self.assertEqual(int_to_vi_words(2019), "hai nghìn không trăm mười chín")
        self.assertEqual(int_to_vi_words(2020), "hai nghìn không trăm hai mươi")
        self.assertEqual(int_to_vi_words(105), "một trăm linh năm")
        self.assertEqual(int_to_vi_words(21), "hai mươi mốt")
        self.assertEqual(int_to_vi_words(25), "hai mươi lăm")
        self.assertEqual(
            normalize_vi_numbers("Năm 2019, ngày 20/2 đạt 50% với 4 giải."),
            "Năm hai nghìn không trăm mười chín, ngày hai mươi tháng hai đạt năm mươi phần trăm với bốn giải.",
        )
        assert_no_raw_digits(normalize_vi_numbers("Năm 2019 thắng 4 giải"))
        with self.assertRaises(ValueError):
            assert_no_raw_digits("Năm 2019")

        import json

        script_path = Path(__file__).resolve().parents[1] / "benchmarks/parasite_ep01_script.json"
        spec = json.loads(script_path.read_text(encoding="utf-8"))
        assert_no_raw_digits(spec["full_script_tts"])
        for b in spec["beats"]:
            assert_no_raw_digits(b["narration_tts"])

    def test_split_captions_wrapstyle_and_self_review(self) -> None:
        import math
        import struct
        import subprocess
        import unicodedata
        import wave

        # NFD Vietnamese string must be NFC-normalized before counting chars and never split mid-word
        long_vi = unicodedata.normalize(
            "NFD",
            "Khoảng cách giữa họ chỉ là một con dốc, nhưng Parasite cho thấy nó sâu như vực thẳm. "
            "Năm 2019, Bong Joon-ho kể chuyện nhà Kim chui vào nhà Park bằng những lời nói dối khéo léo.",
        )
        cues_16x9 = split_captions([{"start_sec": 5.0, "end_sec": 19.0, "text": long_vi}], max_chars_per_line=42, max_lines=2)
        self.assertGreaterEqual(len(cues_16x9), 2)
        self.assertEqual(cues_16x9[0]["start_sec"], 5.0)
        self.assertEqual(cues_16x9[-1]["end_sec"], 19.0)
        for c in cues_16x9:
            lines = c["text"].split("\n")
            self.assertLessEqual(len(lines), 2)
            for ln in lines:
                self.assertLessEqual(len(unicodedata.normalize("NFC", ln)), 42)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            ass_16x9 = write_ass_subtitles(
                [{"start_sec": 0.0, "end_sec": 2.0, "text": long_vi, "style": "Default"}],
                td_path / "ep.ass",
                play_res=(1920, 1080),
            )
            txt_16x9 = ass_16x9.read_text(encoding="utf-8")
            self.assertIn("WrapStyle: 0", txt_16x9)
            self.assertIn(",48,", txt_16x9)
            self.assertIn(",120,120,70,1", txt_16x9)

            ass_9x16 = write_ass_subtitles(
                [{"start_sec": 0.0, "end_sec": 2.0, "text": long_vi, "style": "Default"}],
                td_path / "short.ass",
                play_res=(1080, 1920),
            )
            txt_9x16 = ass_9x16.read_text(encoding="utf-8")
            self.assertIn("WrapStyle: 0", txt_9x16)
            self.assertIn(",54,", txt_9x16)
            self.assertIn(",80,80,340,1", txt_9x16)

            # Render a 2s clip with a real 440Hz sine tone so audio volume check passes
            vid = td_path / "bg.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=15:d=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
                ],
                check=True,
                capture_output=True,
            )
            wav = td_path / "tone.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                samples = [int(12000 * math.sin(2 * math.pi * 440 * i / 16000)) for i in range(32000)]
                wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))

            out_mp4 = td_path / "ep.mp4"
            render_b2_episode(vid, wav, out_mp4, ass_path=ass_16x9)
            rev = self_review_render(
                out_mp4,
                expected_resolution="1920x1080",
                expected_duration_sec=2.0,
                ass_path=ass_16x9,
                review_frames_dir=td_path / "frames",
                fail_on_error=True,
            )
            self.assertEqual(rev["status"], "pass")
            self.assertGreaterEqual(len(rev["keyframes"]), 1)

            # Fail-closed check: wrong resolution must raise RuntimeError
            with self.assertRaises(RuntimeError):
                self_review_render(out_mp4, expected_resolution="1080x1920", fail_on_error=True)

            # Fail-closed check: PlayRes mismatch must fail
            with self.assertRaises(RuntimeError):
                self_review_render(out_mp4, expected_resolution="1920x1080", ass_path=ass_9x16, fail_on_error=True)

            # Fail-closed check: overlapping same-style cues must fail
            overlap_ass = td_path / "overlap.ass"
            overlap_ass.write_text(
                "[Script Info]\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                "Dialogue: 0,0:00:00.00,0:00:01.50,Default,,0,0,0,,Câu một.\n"
                "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Câu hai.\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError):
                self_review_render(out_mp4, expected_resolution="1920x1080", ass_path=overlap_ass, fail_on_error=True)

    def test_text_norm_merged_features(self) -> None:
        from movie_life.text_norm import normalize_numbers

        self.assertEqual(normalize_numbers("Gọi 0901 234 567"), "Gọi không chín không một hai ba bốn năm sáu bảy")
        self.assertEqual(normalize_numbers("Lúc 20:30"), "Lúc hai mươi giờ ba mươi phút")
        self.assertEqual(normalize_numbers("Giá 100.000₫ và $19.99"), "Giá một trăm nghìn đồng và mười chín phẩy chín mươi chín đô la")
        self.assertEqual(normalize_numbers("B2 và COVID-19 năm 2019"), "B2 và COVID-19 năm hai nghìn không trăm mười chín")

    def test_align_captions_with_stt(self) -> None:
        from movie_life.render import align_captions_with_stt

        script_spec = {
            "beats": [
                {"t_start": 0, "t_end": 5, "narration_display": "Năm 2019 phim hay."},
            ],
            "cta": "Bình luận nhé.",
        }
        stt_words = [
            {"start": 0.0, "end": 0.3, "word": "năm"},
            {"start": 0.3, "end": 0.6, "word": "hai"},
            {"start": 0.6, "end": 0.9, "word": "nghìn"},
            {"start": 0.9, "end": 1.1, "word": "không"},
            {"start": 1.1, "end": 1.3, "word": "trăm"},
            {"start": 1.3, "end": 1.6, "word": "mười"},
            {"start": 1.6, "end": 1.9, "word": "chín"},
            {"start": 1.9, "end": 2.2, "word": "phim"},
            {"start": 2.2, "end": 2.6, "word": "hay"},
            {"start": 2.8, "end": 3.1, "word": "bình"},
            {"start": 3.1, "end": 3.4, "word": "luận"},
            {"start": 3.4, "end": 3.8, "word": "nhé"},
        ]
        cues, beat_windows = align_captions_with_stt(script_spec, stt_words, audio_dur=3.8)
        self.assertEqual(len(cues), 2)
        self.assertEqual(cues[0]["start_sec"], 0.0)
        self.assertEqual(cues[0]["end_sec"], 2.6)
        self.assertIn("2019", cues[0]["text"])
        self.assertEqual(cues[1]["start_sec"], 2.8)
        self.assertEqual(cues[1]["end_sec"], 3.8)
        self.assertIn("Bình luận", cues[1]["text"])
        self.assertEqual(beat_windows, [(0.0, 2.6)])


if __name__ == "__main__":
    unittest.main()
