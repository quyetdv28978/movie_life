import hashlib
import shutil
import subprocess

import pytest

from movie_life.m20_captions import build_sidecar, burn_locked_ass, require_cps
from movie_life.render import check_ass_reading_speed


CURIE_DIALOGUE = (
    r"Dialogue: 0,0:02:38.78,0:02:41.40,Default,,0,0,0,,"
    r"trạng thái nấu tự nó được duy trì một cách\Nbền bỉ."
)


def test_curie_beat_18_keeps_original_ass_timing_and_cps(tmp_path):
    ass = tmp_path / "captions.ass"
    ass.write_text("[Events]\n" + CURIE_DIALOGUE + "\n", encoding="utf-8")
    plan = {
        "segments": [
            {
                "id": "seg03", "timelineStartSec": 107.72, "timelineEndSec": 161.06,
                "beatMap": [{"beat": 18, "globalStartSec": 152.18, "globalEndSec": 161.06}],
            },
            {"id": "seg04", "timelineStartSec": 161.06, "timelineEndSec": 217.28},
        ]
    }

    sidecar = build_sidecar(ass, plan)
    require_cps(sidecar)
    left, right = (seg["localCues"][0] for seg in sidecar["segments"].values())
    for cue in (left, right):
        assert (cue["cue_id"], cue["beat"]) == (1, 18)
        assert (cue["globalStart"], cue["globalEnd"]) == (158.78, 161.40)
        assert cue["crossesSegmentBoundary"]
        assert cue["end"] - cue["start"] == pytest.approx(2.62)
        assert cue["cps"] == check_ass_reading_speed(ass)["max_cps"] == 19.084

    assert (left["start"], left["end"]) == (51.06, 53.68)
    assert (left["displayStart"], left["displayEnd"]) == (51.06, 53.34)
    assert (right["start"], right["end"]) == (-2.28, 0.34)
    assert (right["displayStart"], right["displayEnd"]) == (0.0, 0.34)
    assert round(len(left["text"]) / (161.04 - 158.78), 2) == 22.12
    assert sidecar["overLimitCueIds"] == []

    plan["subtitleConstraints"] = {"maxCps": 19.0}
    too_fast = build_sidecar(ass, plan)
    assert too_fast["overLimitCueIds"] == [1]
    with pytest.raises(ValueError, match="exceeds 19 CPS"):
        require_cps(too_fast)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires ffmpeg/libass")
def test_locked_ass_burn_stays_visible_through_concat_cut(tmp_path):
    ass = tmp_path / "locked'ass.ass"
    ass.write_text(
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 320\nPlayResY: 180\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,DejaVu Sans,22,&H00FFFFFF,&H00000000,&H00000000,&H00000000,"
        "0,0,0,0,100,100,0,0,1,0,0,2,10,10,10,1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.50,0:00:01.50,Default,,0,0,0,,Qua biên\n",
        encoding="utf-8",
    )

    def ffmpeg(*args):
        return subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", *args], cwd=tmp_path, check=True, capture_output=True
        ).stdout

    if " ass " not in ffmpeg("-filters").decode():
        pytest.skip("requires libass")
    for filename in ("a.mp4", "b.mp4"):
        ffmpeg("-f", "lavfi", "-i", "color=black:s=320x180:r=30:d=1",
               "-c:v", "libx264", "-threads", "1", filename)
    (tmp_path / "concat.txt").write_text("file a.mp4\nfile b.mp4\n")
    ffmpeg("-f", "concat", "-i", "concat.txt", "-c", "copy", "concat.mp4")
    ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000", "-t", "2", "master.wav")

    burn_locked_ass(
        tmp_path / "concat.mp4", tmp_path / "master.wav", ass, tmp_path / "output.mp4",
        ass_sha256=hashlib.sha256(ass.read_bytes()).hexdigest(), fps=30, duration=2,
    )

    frames = ffmpeg(
        "-i", "output.mp4", "-vf", "select='eq(n,14)+eq(n,29)+eq(n,30)+eq(n,45)'",
        "-fps_mode", "passthrough", "-pix_fmt", "gray", "-f", "rawvideo", "-",
    )
    frame_size = 320 * 180
    assert len(frames) == 4 * frame_size
    before, left, right, after = (
        sum(pixel > 120 for pixel in frames[start:start + frame_size])
        for start in range(0, len(frames), frame_size)
    )
    assert before == after == 0
    assert left > 20 and right > 20
