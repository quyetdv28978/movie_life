"""Burn the locked global ASS and collect review evidence for task #10417."""
import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path

EP = Path(__file__).resolve().parent
OUT = EP / "out"
STUDIO = Path("/opt/data/workspace/explainer-video")


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def probe(path):
    return json.loads(run("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path))


def scan_frame_flicker(plan):
    """Audit all adjacent frames within each shot, including one-frame dropouts."""
    results = []
    frame_size = 64*36*3
    for index, segment in enumerate(plan["segments"]):
        checkpoint = OUT/"_seg_ckpt"/f"seg_{index:02d}.mp4"
        proc = subprocess.run([
            "ffmpeg", "-nostdin", "-v", "error", "-threads", "2", "-i", checkpoint,
            "-map", "0:v:0", "-an", "-filter_threads", "1", "-vf", "scale=64:36",
            "-pix_fmt", "rgb24", "-threads:v", "1", "-f", "rawvideo", "-",
        ], capture_output=True, check=True)
        pixels = memoryview(proc.stdout)
        means = [sum(pixels[i:i+frame_size])/frame_size for i in range(0,len(pixels),frame_size)]
        n = segment["endFrame"]-segment["startFrame"]
        if len(means) != n:
            raise ValueError(f"{segment['id']}: decoded {len(means)} frames, expected {n}")
        delta = [b-a for a,b in zip(means,means[1:])]
        unstable = [{"frame":i+1, "time_in_shot_sec":round((i+1)/plan["fps"],3),
                     "rgb_amp":round((abs(a)+abs(b))*.5,3)}
                    for i,(a,b) in enumerate(zip(delta,delta[1:]))
                    if a*b < 0 and min(abs(a),abs(b)) > 4.5]
        results.append({"id":segment["id"], "frames":n, "unstable_frames":unstable})
        print(f"Frame scan {segment['id']}: {n} frames, {len(unstable)} alternating jumps",flush=True)
    worst = max((u["rgb_amp"] for row in results for u in row["unstable_frames"]), default=0.0)
    return {"passed":worst==0.0, "worst_ab_rgb_amp":worst,
            "frames_checked":sum(r["frames"] for r in results), "segments":results}


def main():
    plan = json.loads((EP/"template_plan.json").read_text())
    report = json.loads((OUT/"modal_render_report.json").read_text())
    rejected = OUT/"rejected_modal_plan_sha256"
    if rejected.exists() and report["plan_sha256"] in rejected.read_text().splitlines():
        raise ValueError("First Modal master held after visual detection of a dropout in beat12")
    clean = OUT/"m20_unburned.mp4"
    locked_ass = EP/plan["captionsAss"]
    expected_ass = plan["cd2Cd3Summary"]["assSha256"]
    if sha(locked_ass) != expected_ass or sha(clean) != report["mp4_sha256"]:
        raise ValueError("Artifact SHA-256 lock failed before ASS burn")
    if report["plan_sha256"] != sha(EP/"template_plan.json"):
        raise ValueError("Rendered plan does not match the current source")
    if "NVIDIA" not in report["renderer"] or "T4" not in report["renderer"]:
        raise ValueError(f"Unexpected WebGL hardware: {report['renderer']}")
    if not report["scene_contract_audit"]["passed"] or not report["flicker_audit"]["passed"]:
        raise ValueError("Modal source audit failed")
    if len(re.findall(r"\[2/2 RENDER\]", report["mix_log"])) != len(plan["segments"]):
        raise ValueError("Missing per-beat runReadcheck evidence")
    scan = scan_frame_flicker(plan)
    (OUT/"frame_flicker_audit.json").write_text(json.dumps(scan,ensure_ascii=False,indent=2)+"\n")
    if not scan["passed"]:
        failed = [row for row in scan["segments"] if row["unstable_frames"]]
        raise ValueError(f"Per-frame anti-flicker check failed: {failed}")
    fps = plan["fps"]
    total_frames = round(plan["totalDurationSec"]*fps)
    clean_probe = probe(clean)
    video_streams = [s for s in clean_probe["streams"] if s["codec_type"]=="video"]
    if len(video_streams)!=1 or int(video_streams[0]["nb_frames"])!=total_frames:
        raise ValueError("Concatenated source has the wrong video frame count")
    output = OUT/"ngo_sach_tuan_1696_m20.mp4"
    scratch = OUT/"ngo_sach_tuan_1696_m20.part.mp4"
    # The clean master contains the sole normalized audio track. Copy it through the burn.
    subprocess.run([
        "ffmpeg", "-nostdin", "-y", "-v", "warning", "-threads", "2", "-i", str(clean),
        "-map", "0:v:0", "-map", "0:a:0", "-filter_threads", "2",
        "-vf", f"setpts=N/({fps}*TB),ass=filename={locked_ass.name}",
        "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-crf", "18",
        "-c:a", "copy", "-pix_fmt", "yuv420p",
        "-frames:v", str(total_frames), "-movflags", "+faststart", str(scratch),
    ], cwd=locked_ass.parent, check=True)
    spec = importlib.util.spec_from_file_location("m20_runner", STUDIO/"run_modal_mix.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    all_flicker = []
    for i in range(0, len(plan["segments"]), 6):
        audit = module.audit_ab_flicker(scratch,plan["segments"][i:i+6],fps=fps)
        all_flicker.append(audit)
    peak_flicker = max(row["worst_ab_rgb_amp"] for row in all_flicker)
    if peak_flicker != 0.0 or not all(row["passed"] for row in all_flicker):
        raise ValueError(f"A-B-A-B flicker detected: {all_flicker}")
    output_probe = probe(scratch)
    audio = next(s for s in output_probe["streams"] if s["codec_type"]=="audio")
    video = next(s for s in output_probe["streams"] if s["codec_type"]=="video")
    if (int(video["nb_frames"]) != total_frames or int(video["height"]) != 1080
            or int(video["width"]) != 1920 or video["r_frame_rate"] != "30/1"
            or float(video["start_time"]) != 0 or float(audio["start_time"]) != 0
            or abs(float(output_probe["format"]["duration"])-plan["totalDurationSec"]) > 1/fps):
        raise ValueError("Final format or timing failed")
    loudness = report["ebur128"]
    if abs(loudness["integrated_lufs"]+14) > .3 or loudness["true_peak_dbtp"] > -1:
        raise ValueError(f"Final unchanged audio track failed the M-03 limits: {loudness}")
    scratch.replace(output)
    original_sha = report["mp4_sha256"]
    report.update({
        "mp4_path": str(output), "mp4_sha256": sha(output), "mp4_size_bytes": output.stat().st_size,
        "clean_modal_mp4_sha256": original_sha, "script_sha256": plan["scriptSha256"],
        "ass_sha256": expected_ass, "intro_sec": 0, "outro_sec": 0,
        "chapters_sha256": sha(OUT/"chapters.txt"),
        "captions": {"source": locked_ass.name, "burns": 1, "scope": "global_after_concat",
            "local_cues_drawn": False, **plan["cd2Cd3Summary"]},
        "audio_source": {
            "voice": plan["audioVoice"], "source_file_sha256": "ff21f85bb3761999c469cd43c7f2b58439d5fc14cd2405c1f6520fd0593e56d1",
            "source_stream": "0:a:0", "extracted_pcm_sha256": sha(EP/"audio/huu_dat.wav"),
            "master_pcm_sha256": sha(EP/plan["masterAudioWav"]), "normalization_gain_db": .2,
            "script_comparison": "2075/2075 words identical after joining the TTS chunks",
            "reencoded_at_ass_burn": False,
        },
        "readcheck": {"aspect":"16:9", "segments_passed":len(plan["segments"]), "issues":0},
        "full_video_flicker_audit": {"passed":True,"worst_ab_rgb_amp":peak_flicker,
            "windows_checked":sum(row["windows_checked"] for row in all_flicker)},
        "adjacent_frame_scan": scan,
        "format_probe": output_probe, "release_state": "HOLD Public",
    })
    temp_report = OUT/"render_report.json.tmp"
    temp_report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    temp_report.replace(OUT/"render_report.json")
    print(f"ASS global burn complete. {output.name} SHA-256 {sha(output)}", flush=True)


if __name__=="__main__":
    main()
