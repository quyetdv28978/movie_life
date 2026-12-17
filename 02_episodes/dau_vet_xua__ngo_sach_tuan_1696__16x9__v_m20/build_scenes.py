"""Build the isolated Ngô Sách Tuân M-20 plan from the approved script and ASS."""
import difflib
import hashlib
import json
import math
import re
from pathlib import Path

from movie_life.render import _parse_ass_dialogues, check_ass_reading_speed

EP = Path(__file__).resolve().parent
ROOT = Path("/opt/data/workspace/movie_life")
STUDIO = ROOT.parent / "explainer-video"
SCRIPT = ROOT / "scripts/an_xua/ngo_sach_tuan_1696_script.json"
ASS = EP / "audio/ngo_sach_tuan_1696.ass"
LOCK_SCRIPT = "a419ac8c043b286b6235f89c72ad51c50f7805dd1bbb5196339b24149b6ba969"
LOCK_ASS = "ee85640e1908066c2fe4eb1ecc1fcdb1ba2ef51ef5158851ab11ca8909a1f187"
TEMPLATES = {
    "room": ("fern-3d-crime-room", "Seven Seconds in Room B (Director's Cut)"),
    "map": ("ancient-civ-mapboard", "Who Were the Philistines?"),
    "board": ("magnates-corkboard", "Inside the $3.42 Billion Midnight Ledger Trail"),
    "dossier": ("lemmino-noir-dossier", "The Landing at George Yard"),
    "ink": ("mindset-minimal-ink", "The Noise Subtraction Principle"),
}
FPS = 30
MASTER_FRAMES = 18372


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def words(text):
    return text.replace(r"\N", " ").split()


def align_beat_frames(beats, dialogues):
    """Locate the first CĐ0 word of each beat in the verified global ASS."""
    audio_words, times = [], []
    for cue in dialogues:
        tokens = words(cue["text"])
        for i, token in enumerate(tokens):
            audio_words.append(token)
            start, end = cue["start_sec"], cue["end_sec"]
            times.append(start + (end - start) * i / len(tokens))
    expected = [word for beat in beats for word in words(beat["narration_display"])]
    if expected != audio_words:
        raise ValueError("Locked ASS differs from CĐ0 display text")
    offset, frames = 0, []
    for beat in beats:
        frames.append(round(times[offset] * FPS))
        offset += len(words(beat["narration_display"]))
    return [0, *frames[1:], MASTER_FRAMES]


def make_scene(source, scene_type, original_title, shot):
    script = source[:source.index("</script>", source.index("script type=\"module\""))]
    script = script.replace('<html lang="en">', '<html lang="vi">')
    script = re.sub(r"<title>[^<]+</title>", f"<title>{shot['title']}</title>", script, count=1)
    script = script.replace(original_title, shot["title"])
    # Retain the original drawing functions and set production data before they initialize.
    marker = 'import { ExplainerStage } from "/core/runtime/stage.js";'
    script = script.replace(marker, marker + "\nconst SHOT = " + json.dumps(shot, ensure_ascii=False) + ";")
    script = re.sub(r'\bduration:\s*24(?:\.0)?\b', 'duration: SHOT.duration', script)
    script = script.replace('const duration = 24;', 'const duration = SHOT.duration;')
    if scene_type == "room":
        script = script.replace('stencil("B"', 'stencil(" "')
    elif scene_type == "board":
        script = script.replace(
            "  renderer.render(screen, ortho);",
            "  renderer.render(screen, ortho);\n  if (st.captureMode) renderer.getContext().finish();",
        )
        script = script.replace('const serif = \'Georgia, "Times New Roman", serif\';', 'const serif = \'"DejaVu Serif", serif\';')
        start = script.index("const ledgers =")
        end = script.index("const primary =", start)
        script = script[:start] + """const ledgers = Array.from({length: 5}, (_,i) => plate(caseCard(i,720,920)));
const indexCards = Array.from({length: 10}, (_,i) => plate(caseCard(i,760,395)));
const leads = [
  [plate(caseCard(0)), 3.65, 3.35, 0.083],
  [annotated(caseCard(1), reveal(8.05, 8.96), (g,p) => circleMark(g, 495, 460, 287, 72, p)), 3.62, 3.37, -0.055],
  [plate(caseCard(2)), 4.57, 2.88, 0.046],
  [plate(caseCard(3)), 3.61, 3.4, -0.078],
];
""" + script[end:]
        start = script.index("const exhibits =")
        end = script.index("const sides =", start)
        script = script[:start] + "const exhibits = Array.from({length:5}, (_,i) => plate(caseCard(i+2,640,720)));\n" + script[end:]
    elif scene_type == "ink":
        script = script.replace('bell(0, h, 1.35, 0.3*oscillation + 0.16*(1-drop));',
                                'book(0, h+14, .51, .15*Math.abs(oscillation));')
    original_start = script.rfind("stage.start(")
    if original_start == -1:
        raise ValueError(f"Cannot locate frame function of {scene_type}")
    # Keep the original inert entry point for source comparison and audited reuse of helpers.
    script = script[:original_start] + "const originalScene = " + script[original_start:].replace(
        "stage.start(", "(", 1
    )
    return "\n".join((script.rstrip(), (EP/"adapters/shared.js").read_text().rstrip(),
        (EP/f"adapters/{scene_type}.js").read_text().rstrip(), "</script>", "</body>", "</html>", ""))


def main():
    script_bytes = SCRIPT.read_bytes()
    if digest(script_bytes) != LOCK_SCRIPT or len(script_bytes) != 83213:
        raise ValueError("CĐ0 raw bytes failed the provenance lock")
    if digest(ASS.read_bytes()) != LOCK_ASS:
        raise ValueError("CĐ3 ASS failed the provenance lock")
    script = json.loads(script_bytes)
    beats = script["beats"]
    tts = json.loads((EP/"audio/tts_report_for_render.json").read_text())
    if tts["provider"] != "korva-tts" or tts["voice"] != "huu_dat":
        raise ValueError("CĐ2 requires KorvaTTS huu_dat")
    if [w for b in beats for w in words(b["narration_tts"])] != [
        w for chunk in tts["chunks"] for w in words(chunk["text"])
    ]:
        raise ValueError("CĐ2 text differs from CĐ0")
    _, dialogues, _ = _parse_ass_dialogues(ASS)
    speed = check_ass_reading_speed(ASS, max_cps=21)
    if len(dialogues) != 171 or speed["max_cps"] > 21:
        raise ValueError("CĐ3 ASS reading speed failed")
    lines = [words for cue in dialogues for words in cue["text"].split(r"\N")]
    if max(map(len, lines)) > 44 or max(cue["text"].count(r"\N") for cue in dialogues) > 1:
        raise ValueError("CĐ3 ASS line length or line count failed")
    frames = align_beat_frames(beats, dialogues)
    design = [line.split("\t") for line in (EP/"beat_design.tsv").read_text().splitlines()]
    if len(beats) != len(design) or len(beats) != 40:
        raise ValueError("Expected 40 planned beats")
    segments = []
    for i, (ordinal, scene_type, title, left, right, visual) in enumerate(design):
        if int(ordinal) != beats[i]["beat"]:
            raise ValueError(f"Beat mismatch in design row {ordinal}")
        slug, demo_title = TEMPLATES[scene_type]
        source_rel = f"styles/{slug}/demo/index.html"
        source_path = STUDIO/source_rel
        source = source_path.read_text()
        start, end = frames[i:i+2]
        duration = (end-start)/FPS
        shot = {"beat": i+1, "title": title, "left": left, "right": right,
            "duration": duration, "mode": "balance" if 24 <= i+1 <= 27 else "book"}
        sid = f"beat{ordinal}"
        rel = f"scenes/{sid}/index.html"
        html = make_scene(source, scene_type, demo_title, shot)
        original_lines = source.splitlines()
        kept = sum(block.size for block in difflib.SequenceMatcher(
            None, original_lines, html.splitlines(), autojunk=False).get_matching_blocks())
        minimum = math.ceil(.85*len(original_lines))
        if kept < minimum:
            raise ValueError(f"{sid} preserved only {kept} original lines ({minimum} required)")
        (EP/rel).parent.mkdir(parents=True, exist_ok=True)
        (EP/rel).write_text(html)
        segments.append({
            "id": sid, "templateSlug": slug, "html": rel, "duration": duration, "aspect": "16:9",
            "timelineStartSec": start/FPS, "timelineEndSec": end/FPS,
            "startFrame": start, "endFrame": end, "templateSource": source_rel,
            "templateSha256": digest(source_path.read_bytes()), "sourceLines": len(original_lines),
            "adaptedSceneSha256": digest(html.encode("utf-8")),
            "preservedSourceLines": kept, "minPreservedLines": minimum,
            "beatMap": [{"beat": i+1, "globalStartSec": start/FPS, "globalEndSec": end/FPS}],
            "vietnameseDataMapping": {**shot, "visual": visual, "forbiddenSourceLiterals": [demo_title]},
        })
    write_json(EP/"template_plan.json", {
        "ep_id": script["ep_id"], "task_id": 10417, "channel": "Dấu Vết Xưa",
        "aspect": "16:9", "fps": FPS, "totalDurationSec": MASTER_FRAMES/FPS,
        "scriptSha256": LOCK_SCRIPT, "audioVoice": "KorvaTTS · huu_dat",
        "masterAudioWav": "audio/huu_dat_master.wav", "captionsAss": "audio/ngo_sach_tuan_1696.ass",
        "outMp4": "out/m20_unburned.mp4", "outPoster": "out/modal_poster.webp",
        "introSec": 0, "outroSec": 0, "localCuesDrawn": False,
        "subtitleConstraints": {"maxCps": 21, "maxCharsPerLine": 44, "maxLines": 2},
        "cd2Cd3Summary": {"assSha256": LOCK_ASS, "cues": len(dialogues), "maxCps": speed["max_cps"]},
        "segments": segments,
    })


if __name__ == "__main__":
    main()
