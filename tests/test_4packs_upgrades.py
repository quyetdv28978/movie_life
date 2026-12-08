"""Unit & integration tests for Package 1 (STT timeline sync, 9:16 safe-zone, slideshow_risk)
and Package 3 (KorvaTTS SHA-256 chunk cache + EPUB/TXT book chapter ingest)."""

from __future__ import annotations

import importlib.util
import math
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from movie_life.render import (
    check_ass_safe_zone,
    check_motion_smoothness,
    prepare_stt_timeline_wav,
    probe_media_streams,
    self_review_render,
    validate_ass_layout,
    write_ass_subtitles,
)
from movie_life.tools.book_ingest import extract_book_chapters


def _load_korva_module():
    spec = importlib.util.spec_from_file_location("korva_long_tts", REPO / "benchmarks/korva_long_tts.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_sine_wav(path: Path, seconds: float = 1.2, sr: int = 24000, freq: float = 440.0) -> Path:
    n = int(seconds * sr)
    samples = [int(0.25 * 32767 * math.sin(2 * math.pi * freq * i / sr)) for i in range(n)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack("<" + "h" * n, *samples))
    return path


class TestPackage1And3Upgrades(unittest.TestCase):
    def test_prepare_stt_timeline_wav_reconciles_to_16k_mono(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            src = _make_sine_wav(Path(td) / "src_24k.wav", seconds=1.5, sr=24000)
            out_wav, reconciled = prepare_stt_timeline_wav(src)
            try:
                self.assertTrue(reconciled)
                self.assertTrue(out_wav.exists())
                probe = probe_media_streams(out_wav)
                self.assertEqual(int(probe["audio"]["sample_rate"]), 16000)
                self.assertEqual(probe["audio"]["channels"], 1)
                self.assertAlmostEqual(probe["duration_sec"], 1.5, delta=0.1)
            finally:
                if out_wav != src:
                    out_wav.unlink(missing_ok=True)

    def test_ass_9x16_safe_zone_standard_multiplatform_and_collision(self) -> None:
        segs = [{"start_sec": 0.2, "end_sec": 2.4, "text": "Một phát hiện bất ngờ trong hồ sơ cũ."}]
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            std_ass = write_ass_subtitles(segs, td_p / "std.ass", play_res=(1080, 1920), safe_zone="standard")
            sz_std = check_ass_safe_zone(std_ass, "1080x1920")
            self.assertEqual(sz_std["status"], "pass")
            self.assertTrue(sz_std["yt_shorts_ready"])
            self.assertFalse(sz_std["tiktok_reels_ready"])
            self.assertTrue(sz_std["warnings"])

            mp_ass = write_ass_subtitles(segs, td_p / "mp.ass", play_res=(1080, 1920), safe_zone="multiplatform")
            sz_mp = check_ass_safe_zone(mp_ass, "1080x1920")
            self.assertEqual(sz_mp["status"], "pass")
            self.assertTrue(sz_mp["yt_shorts_ready"])
            self.assertTrue(sz_mp["tiktok_reels_ready"])
            self.assertEqual(sz_mp["warnings"], [])

            bad_ass = td_p / "bad.ass"
            bad_ass.write_text(
                std_ass.read_text(encoding="utf-8").replace(",80,80,340,1", ",80,80,40,1"),
                encoding="utf-8",
            )
            sz_bad = check_ass_safe_zone(bad_ass, "1080x1920")
            self.assertEqual(sz_bad["status"], "fail")
            viols = validate_ass_layout(bad_ass, expected_resolution="1080x1920")
            self.assertTrue(any("9:16 safe-zone" in v["reason"] for v in viols))

    def test_slideshow_risk_high_on_static_vs_low_on_moving(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            static_mp4 = td_p / "static.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=navy:s=320x180:r=15:d=2.5",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(static_mp4),
                ],
                check=True,
            )
            m_static = check_motion_smoothness(static_mp4, width=320, height=180)
            self.assertEqual(m_static["slideshow_risk"], "high")
            rev = self_review_render(static_mp4, expected_resolution="320x180")
            self.assertEqual(rev["slideshow_risk"], "high")
            self.assertTrue(any("slideshow" in w.lower() for w in rev["warnings"]))

            moving_mp4 = td_p / "moving.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc=size=320x180:rate=15:duration=2.5",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    str(moving_mp4),
                ],
                check=True,
            )
            m_moving = check_motion_smoothness(moving_mp4, width=320, height=180)
            self.assertEqual(m_moving["slideshow_risk"], "low")

    def test_korva_sha256_chunk_cache_reuses_unchanged_sentences_on_edit(self) -> None:
        korva = _load_korva_module()
        synth_calls: list[str] = []

        class FakeTTS:
            def synthesize(self, text: str, voice: str = "huu_dat", lang: str = "vi"):
                synth_calls.append(text)
                sr = 24000
                n = int(0.3 * sr)
                samples = [int(0.2 * 32767 * math.sin(2 * math.pi * 350 * i / sr)) for i in range(n)]
                return samples, sr

            def save_audio(self, wav, path: str) -> None:
                with wave.open(path, "wb") as wf:
                    wf.setnchannels(1)
                    wf.setsampwidth(2)
                    wf.setframerate(24000)
                    wf.writeframes(struct.pack("<" + "h" * len(wav), *wav))

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            ckpt = td_p / "ckpt"
            out_wav = td_p / "ep.wav"

            v1 = "Câu mở đầu giữ nguyên. Câu thứ hai bản nháp cũ. Câu thứ ba không đổi. Câu kết thúc tập phim."
            r1 = korva.run_chunked_korva(
                text=v1,
                out_wav=out_wav,
                voice="huu_dat",
                max_chars=28,
                checkpoint_dir=ckpt,
                tts_factory=FakeTTS,
            )
            self.assertEqual(r1["num_chunks"], 4)
            self.assertEqual(r1["synthesized_chunks"], 4)
            self.assertEqual(len(synth_calls), 4)

            synth_calls.clear()
            v2 = (
                "Câu dẫn mới thêm đầu. "
                "Câu mở đầu giữ nguyên. "
                "Câu thứ hai bản sửa mới. "
                "Câu thứ ba không đổi. "
                "Câu kết thúc tập phim."
            )
            r2 = korva.run_chunked_korva(
                text=v2,
                out_wav=out_wav,
                voice="huu_dat",
                max_chars=28,
                checkpoint_dir=ckpt,
                tts_factory=FakeTTS,
            )
            self.assertEqual(r2["num_chunks"], 5)
            self.assertEqual(r2["synthesized_chunks"], 2)
            self.assertEqual(r2["cache_hit_chunks"], 3)
            self.assertEqual(len(synth_calls), 2)

    def test_epub_and_txt_book_chapter_ingest(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            epub_file = td_p / "nha_gia_kim_demo.epub"
            with zipfile.ZipFile(epub_file, "w") as zf:
                zf.writestr("mimetype", "application/epub+zip")
                zf.writestr(
                    "META-INF/container.xml",
                    """<?xml version="1.0"?>
                    <container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                      <rootfiles>
                        <rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>
                      </rootfiles>
                    </container>""",
                )
                zf.writestr(
                    "OEBPS/content.opf",
                    """<?xml version="1.0" encoding="utf-8"?>
                    <package xmlns="http://www.idpf.org/2007/opf" version="2.0">
                      <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
                        <dc:title>Nhà Giả Kim</dc:title>
                        <dc:creator>Paulo Coelho</dc:creator>
                        <dc:language>vi</dc:language>
                      </metadata>
                      <manifest>
                        <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
                        <item id="c1" href="ch1.xhtml" media-type="application/xhtml+xml"/>
                        <item id="c2" href="ch2.xhtml" media-type="application/xhtml+xml"/>
                      </manifest>
                      <spine toc="ncx">
                        <itemref idref="c1"/>
                        <itemref idref="c2"/>
                      </spine>
                    </package>""",
                )
                zf.writestr(
                    "OEBPS/toc.ncx",
                    """<?xml version="1.0" encoding="utf-8"?>
                    <ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
                      <navMap>
                        <navPoint id="n1"><navLabel><text>Phần 1: Giấc mơ bên ngôi nhà thờ cổ</text></navLabel><content src="ch1.xhtml"/></navPoint>
                        <navPoint id="n2"><navLabel><text>Phần 2: Hành trình qua sa mạc</text></navLabel><content src="ch2.xhtml"/></navPoint>
                      </navMap>
                    </ncx>""",
                )
                zf.writestr(
                    "OEBPS/ch1.xhtml",
                    "<html><body><h1>Phần 1</h1><p>"
                    + ("Chàng chăn cừu Santiago thức dậy lúc bình minh và suy ngẫm về kho báu. " * 4)
                    + "</p></body></html>",
                )
                zf.writestr(
                    "OEBPS/ch2.xhtml",
                    "<html><body><h1>Phần 2</h1><p>"
                    + ("Khi bạn khao khát một điều gì đó, cả vũ trụ sẽ hợp lực giúp bạn đạt được nó. " * 4)
                    + "</p></body></html>",
                )

            out_dir = td_p / "chapters_out"
            res = extract_book_chapters(epub_file, out_dir=out_dir, max_chunk_chars=150)
            self.assertTrue(res["ok"])
            self.assertEqual(res["title"], "Nhà Giả Kim")
            self.assertEqual(res["author"], "Paulo Coelho")
            self.assertEqual(res["chapter_count"], 2)
            self.assertEqual(res["chapters"][0]["title"], "Phần 1: Giấc mơ bên ngôi nhà thờ cổ")
            self.assertGreaterEqual(res["chapters"][0]["tts_chunks_count"], 2)
            self.assertTrue(Path(res["index_json"]).is_file())
            self.assertTrue(Path(res["chapters"][1]["file"]).is_file())


if __name__ == "__main__":
    unittest.main()
