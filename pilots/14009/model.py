import subprocess
from math import cos, sin, tau
from pathlib import Path


def export(name, code):
    Path(name + ".pipe").write_text(name + " = " + code + "\n")
    subprocess.run(
        ["sh", "cli", "eval", "--strict", "--out", "/out/" + name + ".glb"],
        input=Path(name + ".pipe").read_bytes(),
        check=True,
    )


pts = [
    (round(r * cos(a), 4), round(r * sin(a), 4))
    for i in range(18)
    for f, r in [(0, 2.66), (0.09, 3), (0.24, 3), (0.96, 2.66)]
    for a in [(i + f) * tau / 18]
]
export("ratchet", f"extrude2d({pts},-0.14,0.14) | cut(cyl(1.96,1))")
export(
    "spool",
    "revolve([(0.45,-1),(2.35,-1),(2.4,-0.94),(2.4,-0.8),(2.06,-0.8),(2.06,0.8),(2.4,0.8),(2.4,0.94),(2.35,1),(0.45,1),(0.45,-1)],segs=96)",
)
export(
    "pawl",
    "extrude2d([(-1.55,-0.18),(-0.22,-0.22),(0.09,-0.52),(0.28,-0.46),(0.24,0.12),(0.09,0.23),(-1.55,0.22),(-1.72,0.12),(-1.72,-0.08)],-0.13,0.13) | cut(cyl(0.10,1),at=[(-1.48,0,0)])",
)
export(
    "housing",
    "box(7.3,8.6,0.45) | bevel(vertical,0.68,segs=8) | cut(cyl(3.19,1)) | cut(cyl(0.16,1),at=[(-3,-3.65,0),(3,-3.65,0),(-3,3.65,0),(3,3.65,0)])",
)
