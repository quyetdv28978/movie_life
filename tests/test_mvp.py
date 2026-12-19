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
    CTA_SECONDS,
    DEFAULT_CTA_TEXT,
    TP_LIMITER_FILTER,
    _b3_audio_filter,
    _b3_video_filters,
    _parse_ass_time,
    format_ass_time,
    render_b2_episode,
    render_b3_shorts,
    self_review_render,
    split_captions,
    validate_ass_layout,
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

    def test_render_b3_word_by_word_cta_tp_limiter_framed(self) -> None:
        """#2456: B3 karaoke \\k tags + 6s end CTA + alimiter + framed layout."""
        import re
        import subprocess

        # Pure filter-level checks (no render needed).
        audio_filter = _b3_audio_filter(None, -2.0)
        self.assertIn("loudnorm", audio_filter)
        self.assertIn("alimiter", audio_filter)
        self.assertIn(TP_LIMITER_FILTER, audio_filter)
        retry_filter = _b3_audio_filter(None, -2.5)
        self.assertIn("alimiter=limit=0.7499:", retry_filter)
        framed = ",".join(_b3_video_filters("framed"))
        self.assertIn("gblur", framed)
        self.assertIn("overlay", framed)
        self.assertIn("pad=", framed)
        full_bleed = ",".join(_b3_video_filters("full_bleed"))
        self.assertIn("crop=1080:1920", full_bleed)
        self.assertNotIn("overlay", full_bleed)
        with self.assertRaises(ValueError):
            _b3_video_filters("sideways")

        def _dialogues(ass_path: Path) -> list[dict[str, object]]:
            out: list[dict[str, object]] = []
            for line in ass_path.read_text(encoding="utf-8").splitlines():
                if not line.startswith("Dialogue:"):
                    continue
                parts = line[len("Dialogue:") :].strip().split(",", 9)
                out.append(
                    {
                        "start": _parse_ass_time(parts[1]),
                        "end": _parse_ass_time(parts[2]),
                        "style": parts[3].strip(),
                        "text": parts[9],
                    }
                )
            return out

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            master = td_path / "master.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y",
                    "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=8",
                    "-shortest",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                    str(master),
                ],
                check=True,
                capture_output=True,
            )
            captions = [
                {"start_sec": 0.0, "end_sec": 4.0, "text": "Câu chuyện bắt đầu từ đây.", "style": "Default"},
                {"start_sec": 4.0, "end_sec": 8.0, "text": "Bí mật dần lộ diện rõ ràng.", "style": "Default"},
            ]
            highlights = [
                {"start_sec": 0.0, "end_sec": 8.0, "hook_title": "MỞ ĐẦU\\NGÂY SỐC",
                 "cta_text": "Xem trọn tập ở link ghim"},
                {"start_sec": 0.0, "end_sec": 8.0, "hook_title": "BẢN KHÔNG CTA"},  # -> DEFAULT_CTA_TEXT
            ]
            res = render_b3_shorts(master, highlights, td_path / "shorts", captions)
            self.assertEqual(len(res), 2)
            for item in res:
                self.assertEqual(item["resolution"], "1080x1920")
                self.assertEqual(item["layout"], "framed")
                self.assertEqual(item["true_peak_status"], "pass")
                self.assertLessEqual(item["true_peak_dbtp"], -1.0 + 0.1)
                self.assertAlmostEqual(item["loudness_lufs"], -14.0, delta=1.0)
                self.assertTrue(Path(str(item["out_mp4"])).is_file())
                self.assertGreater(item["bytes"], 1000)

            ass_1 = td_path / "shorts" / "short_01.ass"
            ass_1_text = ass_1.read_text(encoding="utf-8")
            self.assertIn("Style: CTA,", ass_1_text)
            self.assertNotIn(r"\\N", ass_1_text)
            self.assertEqual(validate_ass_layout(ass_1, "1080x1920"), [])
            cues_1 = _dialogues(ass_1)
            karaoke = [c for c in cues_1 if c["style"] == "Default"]
            self.assertEqual(len(karaoke), 2)
            plain_texts = set()
            for cue in karaoke:
                css = [int(x) for x in re.findall(r"\{\\k(\d+)\}", str(cue["text"]))]
                self.assertGreaterEqual(len(css), 2)
                starts, acc = [], 0
                for cs in css:
                    starts.append(acc)
                    acc += cs
                self.assertTrue(all(b > a for a, b in zip(starts, starts[1:])))
                plain_texts.add(re.sub(r"\{[^}]*\}", "", str(cue["text"])))
            self.assertEqual(
                plain_texts, {"Câu chuyện bắt đầu từ đây.", r"Bí mật dần lộ diện rõ\Nràng."}
            )
            cta_1 = [c for c in cues_1 if c["style"] == "CTA"]
            self.assertEqual(len(cta_1), 1)
            self.assertAlmostEqual(float(cta_1[0]["start"]), 8.0 - CTA_SECONDS, places=2)
            self.assertAlmostEqual(float(cta_1[0]["end"]), 8.0, places=2)
            self.assertEqual(cta_1[0]["text"], "Xem trọn tập ở link ghim")
            self.assertEqual(res[0]["cta_text"], "Xem trọn tập ở link ghim")

            # Missing cta_text falls back to DEFAULT_CTA_TEXT (one cue, 2 lines
            # joined with \N by the caption splitter).
            cues_2 = _dialogues(td_path / "shorts" / "short_02.ass")
            cta_2 = [c for c in cues_2 if c["style"] == "CTA"]
            self.assertTrue(cta_2)
            self.assertEqual(
                " ".join(str(c["text"]).replace("\\N", " ") for c in cta_2),
                DEFAULT_CTA_TEXT,
            )
            self.assertEqual(res[1]["cta_text"], DEFAULT_CTA_TEXT)

            # CĐ4's convert_ass_to_srt still works on the karaoke .ass.
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
            from render_long_episode import convert_ass_to_srt

            srt_path = td_path / "shorts" / "short_01.srt"
            convert_ass_to_srt(ass_1, srt_path)
            srt = srt_path.read_text(encoding="utf-8")
            self.assertIn("Câu chuyện bắt đầu từ đây", srt)
            self.assertIn("Xem trọn tập ở link ghim", srt)
            self.assertNotIn("{\\k", srt)

            # full_bleed renders, and an unknown layout fails fast.
            fb = render_b3_shorts(
                master,
                [{"start_sec": 0.0, "end_sec": 2.0, "hook_title": "NGẮN", "cta_text": "CTA ngắn"}],
                td_path / "shorts_fb",
                captions,
                layout="full_bleed",
            )
            self.assertEqual(fb[0]["layout"], "full_bleed")
            self.assertEqual(fb[0]["resolution"], "1080x1920")
            self.assertGreater(fb[0]["bytes"], 1000)
            with self.assertRaises(ValueError):
                render_b3_shorts(master, highlights[:1], td_path / "shorts_bad", captions, layout="sideways")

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
            self.assertEqual(rev["fps"], 30)
            self.assertEqual(rev["probe"]["fps"], 30)
            self.assertIsInstance(rev["sub_max_chars"], int)
            self.assertGreater(rev["sub_max_chars"], 0)
            self.assertEqual(rev["subtitle_check"]["sub_max_chars"], rev["sub_max_chars"])
            self.assertEqual(rev["review_frames_source"], "ass_top5_longest_cue_midpoints")
            self.assertEqual(rev["review_frames"], rev["keyframes"])
            self.assertGreaterEqual(len(rev["review_frames"]), 1)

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
        # All narration cues (including beat 0) must use Default style, never HookBold
        self.assertTrue(all(c["style"] == "Default" for c in cues))

    def test_align_stt_delete_block_bloated_token_redistributed(self) -> None:
        """#3346: STT swallows 13 date words into the next token's span.

        Real case (ky_an_chau_a tap 1, AGY #3344): 'ngay' 312.32 -> 312.54,
        then 13 date words swallowed into '.muc' 312.54 -> 315.98 (3.44s
        for 1 syllable). Before the fix cue 109 collapsed to 0.22s and cue
        110 started early at 312.54. After the fix the bloated span is
        split back out by char count, so both cues last ~3.2s at CPS <= 22.
        """
        from movie_life.render import align_captions_with_stt

        beat_text = (
            "Chưa đầy một năm rưỡi sau vụ Lý Trạch Cự, Cường ra tay lần nữa. "
            "Ngày hai mươi chín tháng chín năm một nghìn chín trăm chín mươi bảy, "
            "mục tiêu là Quách Bính Tương, chủ tịch tập đoàn Sun Hung Kai "
            "Properties, một trong những người giàu nhất Hồng Kông."
        )
        words = beat_text.split()
        i_ngay = words.index("Ngày")
        stt_words = []
        cursor = 312.32 - 0.22 * i_ngay
        for i, w in enumerate(words):
            if i_ngay < i <= i_ngay + 13:
                continue  # STT swallowed the 13 date words
            if i == i_ngay:
                s, e = 312.32, 312.54
            elif i == i_ngay + 14:  # bloated 'muc'
                s, e = 312.54, 315.98
            else:
                s, e = cursor, cursor + 0.22
            stt_words.append({"word": w, "start": round(s, 2), "end": round(e, 2)})
            cursor = e
        spec = {"beats": [{"narration_display": beat_text}]}
        cues, _ = align_captions_with_stt(spec, stt_words, audio_dur=330.0)
        date_cue = next(c for c in cues if c["text"].startswith("Ngày hai mươi chín"))
        muc_cue = next(c for c in cues if c["text"].startswith("mục tiêu"))
        self.assertEqual(date_cue["start_sec"], 312.32)
        self.assertGreater(date_cue["end_sec"], 315.0)  # was 312.54 (0.22s)
        self.assertGreater(date_cue["end_sec"] - date_cue["start_sec"], 3.0)
        self.assertEqual(muc_cue["start_sec"], date_cue["end_sec"])  # was 312.54
        for c in (date_cue, muc_cue):
            dur = c["end_sec"] - c["start_sec"]
            cps = len(c["text"].replace("\n", "")) / dur
            self.assertLessEqual(cps, 22.0, f"CPS too fast: {c}")

    def test_align_stt_delete_block_normal_neighbour_unchanged(self) -> None:
        """#3346: a 'delete' block next to a normal-length STT token is NOT
        redistributed — the old zero-width fill behaviour is preserved."""
        from movie_life.render import align_captions_with_stt

        spec = {
            "beats": [
                {"narration_display": "Ngày hai mươi chín tháng chín."},
                {"narration_display": "Mục tiêu rõ ràng và chắc chắn."},
            ]
        }
        stt_words = [
            {"word": "ngày", "start": 1.0, "end": 1.2},
            {"word": "mục", "start": 1.2, "end": 1.45},
            {"word": "tiêu", "start": 1.45, "end": 1.7},
            {"word": "rõ", "start": 1.7, "end": 1.95},
            {"word": "ràng", "start": 1.95, "end": 2.2},
            {"word": "và", "start": 2.2, "end": 2.35},
            {"word": "chắc", "start": 2.35, "end": 2.48},
            {"word": "chắn", "start": 2.48, "end": 2.56},
        ]
        cues, _ = align_captions_with_stt(spec, stt_words, audio_dur=2.56)
        self.assertEqual(len(cues), 2)
        # Neighbour 'muc' is only 0.25s, so the swallowed date words get no
        # share of its span: cue 1 still ends where 'ngay' ends.
        self.assertEqual(cues[0]["end_sec"], 1.2)
        self.assertEqual(cues[1]["start_sec"], 1.2)

    def test_clause_chunking_compound_words_and_orphan_merge(self) -> None:
        from movie_life.render import _wrap_words_nfc, align_captions_with_stt

        # 1. Compound word 'mỹ thuật' must never be split across lines or cues
        beat3 = "Ki-woo làm gia sư, Ki-jung giả làm giáo viên mỹ thuật, rồi cả nhà thay nhau chiếm chỗ người khác."
        wrapped = _wrap_words_nfc(beat3, 26)
        for ln in wrapped:
            self.assertFalse(ln.endswith(" mỹ"), f"Compound word split at line end: {wrapped}")
            self.assertFalse(ln.startswith("thuật"), f"Compound word split at line start: {wrapped}")
        cues3 = split_captions([{"start_sec": 20.0, "end_sec": 26.0, "text": beat3}], max_chars_per_line=26, max_lines=2)
        for c in cues3:
            plain = c["text"].replace("\n", " ")
            self.assertFalse(plain.endswith(" mỹ"), f"Compound word split across cues: {cues3}")
            self.assertFalse(plain.startswith("thuật"), f"Compound word split across cues: {cues3}")

        # 2. Beat 1 must split at comma without creating orphan 'cao.' cue
        beat1 = "Một nhà sống dưới tầng hầm, một nhà sống trên đồi cao."
        cues1 = split_captions([{"start_sec": 0.0, "end_sec": 3.8, "text": beat1}], max_chars_per_line=26, max_lines=2)
        self.assertEqual(len(cues1), 2)
        self.assertTrue(cues1[0]["text"].replace("\n", " ").endswith("tầng hầm,"))
        self.assertEqual(cues1[1]["text"], "một nhà sống trên đồi cao.")

        # 3. Beat 5 must not cut mid-phrase between 'của' and 'Da-song'
        beat5 = "Mưa ngập căn hầm nhà Kim, nhưng tiệc sinh nhật của Da-song nhà Park vẫn diễn ra dưới nắng đẹp."
        cues5 = split_captions([{"start_sec": 37.0, "end_sec": 42.2, "text": beat5}], max_chars_per_line=26, max_lines=2)
        for c in cues5:
            plain = c["text"].replace("\n", " ")
            self.assertFalse(plain.endswith(" của"), f"Dangling 'của' at cue end: {cues5}")

        # 4. Orphan merge preserves min start / max end STT timing and beat 0 uses Default (white)
        spec = {
            "beats": [
                {"t_start": 0, "t_end": 3, "narration_display": "Một nhà sống dưới tầng hầm, một nhà sống trên đồi cao."},
            ]
        }
        words = [
            {"start": i * 0.25, "end": (i + 1) * 0.25, "word": w}
            for i, w in enumerate(["một", "nhà", "sống", "dưới", "tầng", "hầm", "một", "nhà", "sống", "trên", "đồi", "cao"])
        ]
        aligned, _ = align_captions_with_stt(spec, words, max_chars_per_line=26, max_lines=2, audio_dur=3.0)
        self.assertEqual(len(aligned), 2)
        self.assertEqual(aligned[0]["style"], "Default")
        self.assertEqual(aligned[1]["style"], "Default")
        self.assertEqual(aligned[0]["start_sec"], 0.0)
        self.assertEqual(aligned[-1]["end_sec"], 3.0)

        # 5. Regression #2071: orphan cue at beat start ('Chưa hết.') merged
        # forward into a long sentence must not create a 3-line cue
        # (pilot1 cue #83 was 3 lines [40, 42, 5] at max_chars_per_line=42).
        beat_orphan = "Chưa hết. Ngay sau đó, vợ chồng ông Khôi mua một chiếc xuồng giá một nghìn bốn trăm đồng."
        cues_orphan = split_captions(
            [{"start_sec": 0.0, "end_sec": 6.0, "text": beat_orphan}], max_chars_per_line=42, max_lines=2
        )
        self.assertTrue(cues_orphan)
        joined = " ".join(c["text"].replace("\n", " ") for c in cues_orphan)
        self.assertIn("Chưa hết.", joined)
        self.assertIn("một nghìn bốn trăm đồng.", joined)
        # The split must land on a sentence/clause boundary (after 'đó,'),
        # not a merely balanced cut after 'mua' — the latter trips
        # self_review_render's mid-sentence-cut guard on the next cue.
        self.assertEqual(len(cues_orphan), 2)
        self.assertTrue(cues_orphan[0]["text"].rstrip().endswith(","), f"First cue must end clean: {cues_orphan}")
        self.assertIn("vợ chồng ông Khôi", cues_orphan[1]["text"])
        for c in cues_orphan:
            lines = c["text"].split("\n")
            self.assertLessEqual(len(lines), 2, f"Cue exceeds 2 lines: {cues_orphan}")
            for ln in lines:
                self.assertLessEqual(len(ln), 42, f"Line exceeds 42 chars: {cues_orphan}")

    def test_self_review_subtitle_quality_guards(self) -> None:
        import math
        import struct
        import subprocess
        import wave

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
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
            render_b2_episode(vid, wav, out_mp4, ass_path=None, vertical=True)

            header = (
                "[Script Info]\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
                "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
            )

            # Case 1: 1-token orphan cue ('cao.') must FAIL
            ass_orphan = td_path / "orphan.ass"
            ass_orphan.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.20,Default,,0,0,0,,Một nhà sống trên đồi\n"
                + "Dialogue: 0,0:00:01.20,0:00:02.00,Default,,0,0,0,,cao.\n",
                encoding="utf-8",
            )
            rev_orphan = self_review_render(
                out_mp4, expected_resolution="1080x1920", ass_path=ass_orphan, fail_on_error=False
            )
            self.assertEqual(rev_orphan["status"], "fail")
            self.assertTrue(any("orphan cue" in str(v) for v in rev_orphan["subtitle_check"]["violations"]))

            # Case 2: short cue < 10 chars (2 tokens) must FAIL
            ass_short = td_path / "short.ass"
            ass_short.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Phim này hay lắm.\n"
                + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Rất hay.\n",
                encoding="utf-8",
            )
            rev_short = self_review_render(
                out_mp4, expected_resolution="1080x1920", ass_path=ass_short, fail_on_error=False
            )
            self.assertEqual(rev_short["status"], "fail")
            self.assertTrue(any("< 10" in str(v) for v in rev_short["subtitle_check"]["violations"]))

            # Case 3a: mid-sentence cut splitting compound word ('mỹ' / 'thuật') must FAIL
            ass_mid_compound = td_path / "mid_compound.ass"
            ass_mid_compound.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Ki-jung giả làm giáo viên mỹ\n"
                + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,thuật, rồi cả nhà vào theo.\n",
                encoding="utf-8",
            )
            rev_comp = self_review_render(
                out_mp4, expected_resolution="1080x1920", ass_path=ass_mid_compound, fail_on_error=False
            )
            self.assertEqual(rev_comp["status"], "fail")
            self.assertTrue(any("mỹ thuật" in str(v) for v in rev_comp["subtitle_check"]["violations"]))

            # Case 3b: mid-sentence cut after dangling preposition ('của' / 'Da-song') must FAIL
            ass_mid_dangling = td_path / "mid_dangling.ass"
            ass_mid_dangling.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Mưa ngập hầm,\\Nnhưng tiệc sinh nhật của\n"
                + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,Da-song vẫn diễn ra nắng đẹp.\n",
                encoding="utf-8",
            )
            rev_dang = self_review_render(
                out_mp4, expected_resolution="1080x1920", ass_path=ass_mid_dangling, fail_on_error=False
            )
            self.assertEqual(rev_dang["status"], "fail")
            self.assertTrue(any("dangling word 'của'" in str(v) for v in rev_dang["subtitle_check"]["violations"]))

            # Case 4: clean clause-split cues must PASS
            ass_good = td_path / "good.ass"
            ass_good.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Một nhà sống dưới\\Ntầng hầm,\n"
                + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,một nhà sống trên đồi cao.\n",
                encoding="utf-8",
            )
            rev_good = self_review_render(
                out_mp4, expected_resolution="1080x1920", ass_path=ass_good, fail_on_error=True
            )
            self.assertEqual(rev_good["status"], "pass")

    def test_validate_ass_layout_fail_fast(self) -> None:
        """#2071: validate_ass_layout flags a 3-line cue / overlong line
        without needing a rendered MP4 (fail-fast right after CĐ3)."""
        from movie_life.render import validate_ass_layout

        header = (
            "[Script Info]\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            good = td_path / "good.ass"
            good.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,Một nhà sống dưới\\Ntầng hầm,\n"
                + "Dialogue: 0,0:00:01.00,0:00:02.00,Default,,0,0,0,,một nhà sống trên đồi cao.\n",
                encoding="utf-8",
            )
            self.assertEqual(validate_ass_layout(good, expected_resolution="1920x1080"), [])

            # Exact pilot1 cue #83 shape: 3 lines [40, 42, 5] at 42 chars/line.
            bad = td_path / "bad.ass"
            bad.write_text(
                header
                + "Dialogue: 0,0:04:23.10,0:00:29.42,Default,,0,0,0,,"
                + "Chưa hết. Ngay sau đó, vợ chồng ông Khôi\\Nmua một chiếc xuồng giá một nghìn bốn trăm\\Nđồng.\n",
                encoding="utf-8",
            )
            violations = validate_ass_layout(bad, expected_resolution="1920x1080")
            self.assertEqual(len(violations), 1)
            self.assertEqual(violations[0]["cue"], 1)
            self.assertIn("3 lines > 2", violations[0]["reason"])

            overlong = td_path / "overlong.ass"
            overlong.write_text(
                header
                + "Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,"
                + "Một câu rất dài vượt quá bốn mươi bốn ký tự trên một dòng phụ đề.\n",
                encoding="utf-8",
            )
            violations = validate_ass_layout(overlong, expected_resolution="1920x1080")
            self.assertEqual(len(violations), 1)
            self.assertIn("chars > 44", violations[0]["reason"])

    def test_tts_chunk_anchored_and_sync_gate(self) -> None:
        """#2897: tts_chunk_anchored keeps |Δ| <= 1.0s; drifted .ass fails validate_ass_audio_sync & self_review_render."""
        import json
        import math
        import struct
        import subprocess
        import wave

        from movie_life.render import align_captions_with_tts_chunks, validate_ass_audio_sync

        script_spec = {
            "language": "vi",
            "beats": [
                {
                    "beat": 1,
                    "start_sec": 0.0,
                    "end_sec": 15.0,
                    "narration_display": "Đêm mùa đông năm 1328 trôi rất chậm.",
                    "narration_tts": "Đêm mùa đông năm một nghìn ba trăm hai mươi tám trôi rất chậm.",
                },
                {
                    "beat": 2,
                    "start_sec": 15.0,
                    "end_sec": 30.0,
                    "narration_display": (
                        "Trong ngục tối kinh thành Thăng Long, người giữ ấn đại nguyên soái "
                        "ngồi lặng lẽ nhìn ngọn đèn dầu sắp tắt mà không một lời oán thán."
                    ),
                    "narration_tts": (
                        "Trong ngục tối kinh thành Thăng Long, người giữ ấn đại nguyên soái "
                        "ngồi lặng lẽ nhìn ngọn đèn dầu sắp tắt mà không một lời oán thán."
                    ),
                },
            ],
        }
        # Chunk 1 = beat 1 (3.2s), pause 0.18s, Chunk 2 = beat 2 (9.62s) -> total 13.0s
        tts_report = {
            "provider": "korva-tts",
            "voice": "huu_dat",
            "max_chars": 150,
            "pause_ms": 180,
            "audio_duration_sec": 13.0,
            "chunks": [
                {"index": 1, "chars": 62, "words": 13, "audio_sec": 3.2},
                {"index": 2, "chars": 134, "words": 28, "audio_sec": 9.62},
            ],
        }
        cues, beat_wins = align_captions_with_tts_chunks(script_spec, tts_report, audio_dur=13.0)
        self.assertAlmostEqual(beat_wins[0][1], 3.2, delta=0.1)
        self.assertAlmostEqual(beat_wins[1][1], 13.0, delta=0.1)

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            # Shifted by 4.0s intro: must still PASS sync gate when intro_offset_sec=4.0
            shifted_cues = [
                {**c, "start_sec": round(c["start_sec"] + 4.0, 2), "end_sec": round(c["end_sec"] + 4.0, 2)}
                for c in cues
            ]
            good_ass = write_ass_subtitles(shifted_cues, td_path / "good_shifted.ass", play_res=(1920, 1080), auto_split=False)
            sync_ok = validate_ass_audio_sync(
                good_ass, tts_report=tts_report, script_spec=script_spec, intro_offset_sec=4.0, max_drift_sec=1.0, audio_dur=13.0
            )
            self.assertEqual(sync_ok["status"], "pass", sync_ok)
            self.assertLessEqual(sync_ok["max_abs_delta_sec"], 0.25)

            # Simulate the old uniform 6.5s/beat bug -> chunk 1 ends at 6.5s vs 3.2s (+3.3s > 1.0s)
            drifted_ass = write_ass_subtitles(
                [
                    {"start_sec": 0.0, "end_sec": 6.5, "text": script_spec["beats"][0]["narration_display"], "style": "Default"},
                    {"start_sec": 6.5, "end_sec": 13.0, "text": script_spec["beats"][1]["narration_display"], "style": "Default"},
                ],
                td_path / "drifted.ass",
                play_res=(1920, 1080),
                auto_split=True,
            )
            sync_bad = validate_ass_audio_sync(
                drifted_ass, tts_report=tts_report, script_spec=script_spec, intro_offset_sec=0.0, max_drift_sec=1.0, audio_dur=13.0
            )
            self.assertEqual(sync_bad["status"], "fail")
            self.assertGreater(sync_bad["max_abs_delta_sec"], 3.0)

            # Verify self_review_render raises RuntimeError on drifted_ass
            vid = td_path / "bg.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=15:d=13",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(vid),
                ],
                check=True,
            )
            wav = td_path / "tone.wav"
            with wave.open(str(wav), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(8000)
                samples = [int(10000 * math.sin(2 * math.pi * 440 * i / 8000)) for i in range(8000 * 13)]
                wf.writeframes(struct.pack("<" + "h" * len(samples), *samples))
            out_mp4 = td_path / "ep.mp4"
            render_b2_episode(vid, wav, out_mp4, ass_path=None)
            with self.assertRaises(RuntimeError) as ctx:
                self_review_render(
                    out_mp4,
                    expected_resolution="1920x1080",
                    expected_duration_sec=13.0,
                    ass_path=drifted_ass,
                    tts_report=tts_report,
                    script_spec=script_spec,
                    check_motion=False,
                    fail_on_error=True,
                )
            self.assertIn("ASS audio sync check FAILED", str(ctx.exception))

    def test_singapore_r13587_clause_grouping_and_fail_fast_layout(self) -> None:
        """#13661: validate_ass_layout catches r13587 broken cues; fixed chunking passes cleanly."""
        from movie_life.render import _count_tokens, validate_ass_layout

        header = (
            "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 0\n\n"
            "[V4+ Styles]\n"
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            "Style: Default,DejaVu Sans,54,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,2,2,120,120,520,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        )
        broken_cues = [
            ("0:00:02.46", "0:00:03.02", "Vì đảo quốc"),
            ("0:00:03.02", "0:00:03.68", "này nằm ngay"),
            ("0:00:03.68", "0:00:04.16", "cửa ngõ eo"),
            ("0:00:04.16", "0:00:04.93", "biển Malacca,"),
            ("0:00:04.93", "0:00:05.60", "tuyến hàng hải"),
            ("0:00:05.60", "0:00:06.32", "nối Ấn Độ Dương"),
            ("0:00:06.32", "0:00:06.95", "với Thái Bình"),
            ("0:00:06.95", "0:00:07.24", "Dương."),
        ]
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            bad_ass = td_path / "r13587_broken.ass"
            bad_lines = [
                f"Dialogue: 0,{s},{e},Default,,0,0,0,,{txt}"
                for s, e, txt in broken_cues
            ]
            bad_ass.write_text(header + "\n".join(bad_lines) + "\n", encoding="utf-8")
            bad_violations = validate_ass_layout(bad_ass, expected_resolution="1080x1920")
            reasons = [v["reason"] for v in bad_violations]
            self.assertIn("mid-sentence cut without clause boundary", reasons)
            self.assertIn("orphan cue (1 token)", reasons)

            beats = [
                (0.0, 2.46, "Không dầu mỏ, không đất rộng, sao Singapore giàu?"),
                (2.46, 7.24, "Vì đảo quốc này nằm ngay cửa ngõ eo biển Malacca, tuyến hàng hải nối Ấn Độ Dương với Thái Bình Dương."),
                (7.24, 12.38, "Tàu qua đây cần cảng, kho bãi, tài chính và giấy tờ đúng giờ. Singapore bán tất cả những thứ đó."),
                (12.38, 17.57, "Vị trí chỉ là vé vào cửa. Luật lệ dự đoán được, bộ máy gọn và lao động được đào tạo mới giữ tiền ở lại."),
                (17.57, 22.20, "Thiếu đất, thiếu nước ngọt buộc họ quy hoạch từng mét vuông và đầu tư chất xám thay vì đào tài nguyên."),
                (22.20, 26.12, "Tài nguyên của Singapore là vị trí của nó, và cách họ biến vị trí thành niềm tin."),
            ]
            cues = split_captions(
                [{"start_sec": s, "end_sec": e, "text": t} for s, e, t in beats],
                max_chars_per_line=28,
                max_lines=2,
            )
            good_ass = td_path / "singapore_fixed.ass"
            write_ass_subtitles(
                cues,
                good_ass,
                play_res=(1080, 1920),
                auto_split=False,
                safe_zone="multiplatform",
            )
            self.assertEqual(validate_ass_layout(good_ass, expected_resolution="1080x1920"), [])

            protected_compounds = (
                "cửa ngõ", "eo biển", "ấn độ dương", "thái bình dương",
                "kho bãi", "đúng giờ", "đào tạo", "nước ngọt",
                "quy hoạch", "mét vuông", "chất xám", "tài nguyên",
                "niềm tin", "vị trí",
            )
            for c in cues:
                plain = c["text"].replace("\n", " ")
                self.assertGreater(_count_tokens(plain), 1, f"1-token orphan cue: {c}")
                self.assertFalse(plain.lower().rstrip(".,;:!?").endswith(" buộc"), f"Dangling 'buộc': {c}")
                lines = [ln.strip().lower() for ln in c["text"].split("\n")]
                for idx in range(len(lines) - 1):
                    boundary = f"{lines[idx].split()[-1].strip('.,;:!?')} {lines[idx + 1].split()[0].strip('.,;:!?')}"
                    self.assertNotIn(boundary, protected_compounds, f"Split compound across line: {c}")
            for i in range(len(cues) - 1):
                left = cues[i]["text"].replace("\n", " ").strip().lower()
                right = cues[i + 1]["text"].replace("\n", " ").strip().lower()
                boundary = f"{left.split()[-1].strip('.,;:!?')} {right.split()[0].strip('.,;:!?')}"
                self.assertNotIn(boundary, protected_compounds, f"Split compound across cue: {left} | {right}")

            # Tight-width no-orphan check on Beat 2 and Beat 4 at 19x1
            tight_cues = split_captions(
                [
                    {"start_sec": 2.46, "end_sec": 7.24, "text": beats[1][2]},
                    {"start_sec": 12.38, "end_sec": 17.57, "text": beats[3][2]},
                ],
                max_chars_per_line=19,
                max_lines=1,
            )
            for c in tight_cues:
                self.assertGreater(_count_tokens(c["text"]), 1, f"1-token orphan at 19x1: {c}")
                self.assertNotIn(c["text"].strip(), ("Dương.", "được,", "đào"), f"Known orphan returned: {c}")


if __name__ == "__main__":
    unittest.main()
