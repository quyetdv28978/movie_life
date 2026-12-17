"""Create the 40-beat review sheet, poster and comparisons across ASS boundaries."""
import hashlib
import io
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from movie_life.render import _parse_ass_dialogues

EP = Path(__file__).resolve().parent
OUT = EP/"out"
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
VIDEO = OUT/"ngo_sach_tuan_1696_m20.mp4"
CLEAN = OUT/"m20_unburned.mp4"


def shot(video, timestamp, width=384):
    png = subprocess.check_output([
        "ffmpeg","-nostdin","-v","error","-threads","2","-ss",f"{timestamp:.6f}",
        "-i",str(video),"-an","-frames:v","1","-filter_threads","1",
        "-vf",f"scale={width}:-2", "-c:v","png","-threads","1","-f","image2pipe","-",
    ])
    return Image.open(io.BytesIO(png)).convert("RGB")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def text(draw, xy, label, size=16):
    draw.text(xy, label, font=ImageFont.truetype(FONT,size), fill="#f4e2c6")


def main():
    plan = json.loads((EP/"template_plan.json").read_text())
    report_path = OUT/"render_report.json"
    report = json.loads(report_path.read_text())
    if sha(VIDEO) != report["mp4_sha256"]:
        raise ValueError("Preview MP4 SHA mismatch")
    _, cues, _ = _parse_ass_dialogues(EP/plan["captionsAss"])
    grid = Image.new("RGB",(5*388,8*252),"#231b17")
    draw = ImageDraw.Draw(grid)
    samples = []
    for i, segment in enumerate(plan["segments"]):
        start,end = segment["timelineStartSec"],segment["timelineEndSec"]
        candidates = [max(0,min(c["end_sec"],end)-max(c["start_sec"],start)) for c in cues]
        idx = max(range(len(candidates)), key=lambda j:candidates[j])
        cue = cues[idx]
        t = round((max(cue["start_sec"],start)+min(cue["end_sec"],end))*15)/30
        image = shot(VIDEO,t)
        x,y=(i%5)*388,(i//5)*252
        grid.paste(image,(x+2,y+2))
        text(draw,(x+10,y+220),f"{i+1:02d}  ·  {t:06.2f}s")
        samples.append({"beat":i+1,"time_sec":t,"cue":idx+1,"template":segment["templateSlug"]})
    contact = OUT/"ngo_sach_tuan_contact_40.jpg"
    grid.save(contact,quality=90,subsampling=0)
    poster = OUT/"ngo_sach_tuan_poster.jpg"
    segment=plan["segments"][15]
    shot(CLEAN,segment["timelineStartSec"]+.72*segment["duration"],1920).save(poster,quality=94)
    edges=[]
    for row in plan["segments"][1:]:
        boundary=row["timelineStartSec"]
        for index,cue in enumerate(cues,1):
            if min(boundary-cue["start_sec"],cue["end_sec"]-boundary)>.105:
                edges.append((boundary,index))
                break
    picks = [edges[j] for j in sorted({round(i*(len(edges)-1)/4) for i in range(5)})] if edges else []
    compare = Image.new("RGB",(4*388, max(1,len(picks))*244),"#231b17")
    draw = ImageDraw.Draw(compare)
    for i,(boundary,cue) in enumerate(picks):
        for j,(file,delta,label) in enumerate(((CLEAN,-.07,"Master sạch"),(CLEAN,.07,"Master sạch"),
                                                (VIDEO,-.07,"ASS đã burn"),(VIDEO,.07,"ASS đã burn"))):
            t=boundary+delta
            compare.paste(shot(file,t),(j*388+2,i*244+2))
            text(draw,(j*388+8,i*244+217),f"{label} · cue {cue} · {t:.2f}s")
    comparison=OUT/"ngo_sach_tuan_ass_boundaries.jpg"
    compare.save(comparison,quality=90,subsampling=0)
    report["poster_path"] = str(poster)
    report["poster_sha256"] = sha(poster)
    report["contact_sheet"] = {"sha256":sha(contact),"frames":len(samples),"samples":samples}
    report["caption_boundary_sheet"]={"sha256":sha(comparison),
        "sampled_crossings":[{"cut_sec":t,"cue":i} for t,i in picks]}
    temp=report_path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    temp.replace(report_path)


if __name__ == "__main__":
    main()
