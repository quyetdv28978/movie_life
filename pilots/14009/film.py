import glob
import json
import struct
import subprocess as sp
import sys
from functools import lru_cache
from math import cos, degrees, pi, sin, tau
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
mint = "#54ead7"
ink = "#081523"
white = "#edf5fc"
gold = "#ffb643"
red = "#ff7057"
Y, X = np.ogrid[:H, :W]
v = np.maximum(0, 1 - ((X - 540) / 790) ** 2 - ((Y - 840) / 980) ** 2)
bg = Image.fromarray(
    np.stack([8 + 12 * v, 18 + 27 * v, 31 + 35 * v], 2).astype("uint8")
)
b = ImageDraw.Draw(bg)
for x in range(12, W, 36):
    for y in range(340, 1400, 36):
        b.point((x, y), "#547187")


@lru_cache(None)
def font(s):
    return ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", s)


def label(x, y, s, size, c=white):
    d.text((x, y), s, font=font(size), anchor="mm", fill=c)


def disc(x, y, r, c, o=None, w=2):
    d.ellipse((x - r, y - r, x + r, y + r), c, o, w)


def pin(x, y, r):
    for f, c in [
        (1, "#07131e"),
        (0.83, "#879aaa"),
        (0.69, "#e5eff3"),
        (0.56, "#526778"),
    ]:
        disc(x, y, r * f, c)
    d.regular_polygon((x, y, r * 0.33), 6, fill=ink)


def smooth(t, a, b):
    u = max(0, min(1, (t - a) / (b - a)))
    return u * u * (3 - 2 * u)


def mesh(n):
    raw = (Path("mesh") / (n + ".glb")).read_bytes()
    k = struct.unpack_from("<I", raw, 12)[0]
    j = json.loads(raw[20 : 20 + k])

    def read(i):
        a = j["accessors"][i]
        return np.frombuffer(
            raw,
            {5126: "<f4", 5123: "<u2", 5125: "<u4"}[a["componentType"]],
            count=a["count"] * (3 if i == 0 else 1),
            offset=28 + k + j["bufferViews"][a["bufferView"]]["byteOffset"],
        ).reshape(-1, 3)

    p = read(0)
    faces = read(2)
    m = Image.new("L", (1000, 1000))
    q = ImageDraw.Draw(m)
    for face in faces:
        q.polygon([tuple(z) for z in (500 + p[face][:, [0, 2]] * [105, -105])], 255)
    m = m.filter(ImageFilter.GaussianBlur(0.65))
    y, x = np.ogrid[:1000, :1000]
    v = 0.69 + 0.16 * np.cos((x + y * 0.5) / 91) + 0.13 * np.sin((x + y) / 39)
    color = {
        "housing": [82, 110, 136],
        "ratchet": [206, 222, 233],
        "spool": [76, 152, 164],
        "pawl": [255, 167, 46],
    }[n]
    im = Image.fromarray(np.clip(v[:, :, None] * color, 0, 255).astype("uint8"))
    im.putalpha(m)
    return im.crop(m.getbbox()), m.getbbox()


parts = {n: mesh(n) for n in ["housing", "ratchet", "spool", "pawl"]}


def part(n, x, y, a=0):
    im, _box = parts[n]
    if a:
        im = im.rotate(-degrees(a), Image.Resampling.BILINEAR, expand=True)
    x, y = round(x - im.width / 2), round(y - im.height / 2)
    mask = im.getchannel("A")
    for h, c in [(12, "#030b12"), (6, "#26394c"), (-2, "#c1d5dd")]:
        pic.paste(c, (x, y + h, x + im.width, y + h + im.height), mask)
    pic.paste(im, (x, y), mask)


def polar(x, y, r, a):
    return x + r * cos(a), y + r * sin(a)


def frame(t):
    global pic, d
    pic = bg.copy()
    d = ImageDraw.Draw(pic)
    e = smooth(t, 6.1, 7.5) - smooth(t, 11.4, 13.5)
    late = t >= 29.25
    lock = (
        smooth(t, 2.63, 2.94)
        if t < 6.1
        else smooth(t, 24.6, 26.3)
        if not late
        else smooth(t, 40, 42.5)
    )
    if t < 6.1:
        a = 0.8 * (min(t, 2.3) - 2.3) + 1.45 * (smooth(t, 2.3, 2.94) - 1)
    elif not late:
        a = 0.76 * (min(t, 26.3) - 26.3)
    else:
        a = 0.78 * (min(t, 39.55) - 39.55) + 3.5 * (smooth(t, 39.55, 42.5) - 1)
    _phase, title = next(
        (i, s)
        for i, s in reversed(
            list(
                enumerate(
                    [
                        "Kéo dây từ từ",
                        "Giật mạnh",
                        "Tách lớp bộ thu",
                        "Hai cách kích hoạt",
                        "Con lắc quán tính",
                        "Khi xe phanh gấp",
                        "Chốt chặn cuộn dây",
                        "Cảm biến trên trục",
                        "Đối trọng và lò xo",
                        "Kéo chậm",
                        "Giật dây thật nhanh",
                        "Đối trọng ăn khớp",
                    ]
                )
            )
        )
        if t
        >= [0, 2.3, 6.1, 13.55, 16.5, 21.25, 26.2, 29.25, 32.8, 37.1, 39.55, 42.5][i]
    )
    c = red if lock > 0.85 else mint
    label(540, 132, "M Ổ   X Ẻ   T H I Ế T   B Ị     /     C Ơ   K H Í", 27, mint)
    label(540, 239, title, 68)
    x = 540
    y = 805
    part("housing", x, y + round(92 * e))
    for i in [-1, 1]:
        for j in [-1, 1]:
            pin(x + 315 * i, y + 92 * e + 383 * j, 27)
    # Belt exits tangentially on the left, with woven edges and moving stitches.
    sy = y - 150 * e
    d.rounded_rectangle((233, 335, 340, sy + 48), 12, "#06131c")
    for i in range(241, 336, 5):
        d.line((i, 340, i, sy + 32), "#315a6a", 3)
    for k in range(340 + int(-a * 245) % 26, int(sy + 18), 26):
        for i in [248, 328]:
            d.line((i, k, i, k + 13), mint, 3)
    for k in [407, 451]:
        d.line([(266, k), (288, k - 20), (310, k)], c, 7)
    part("spool", x, sy, a)
    disc(x, sy, 226, "#122935", "#6da9b2", 6)
    for r in range(136, 225, 8):
        disc(x, sy, r, None, "#426575", 3)
    d.line([polar(x, sy, 42 + i * 0.068, a + i * 0.019) for i in range(1300)], mint, 6)
    if not late:
        ry = y + 155 * e
        part("ratchet", x, ry, a + 0.115)
        for i in range(6):
            u = a + i * pi / 3
            xx, yy = polar(x, ry, 252, u)
            disc(xx, yy, 23, "#1a3446", "#e8f2fb", 3)
            disc(xx, yy, 14, ink)
        pin(x, ry, 63)
        # Lever pivot, cam and pendulum.
        swing = 0.78 * smooth(t, 21.35, 24.8) if t >= 6.1 else 0
        px, py = 385, 1168 + 54 * e
        bx, by = polar(px, py, 167, pi / 2 - swing)
        d.line((px, py, bx, by), "#09131e", 28)
        d.line((px, py, bx, by), "#b1c5d3", 14)
        for r, col in [(51, ink), (45, gold), (33, "#c9791e"), (26, gold)]:
            disc(bx, by, r, col)
        ang = -0.40 * lock
        part(
            "pawl",
            px + 79 * cos(ang) - 15 * sin(ang),
            py + 79 * sin(ang) + 15 * cos(ang),
            ang,
        )
        pin(px, py, 22)
        if lock > 0.9:
            disc(551, 1089, 51 + 8 * sin(t * 6), None, red, 5)
        if e > 0.65:
            for yy, s in [(491, "Cuộn dây"), (961, "Bánh cóc"), (1340, "Vỏ")]:
                d.rounded_rectangle((682, yy - 27, 918, yy + 27), 14, ink)
                label(800, yy, s, 31, mint)
        elif t >= 16.5:
            label(776, 1306, "CON LẮC", 30, gold)
            d.line((bx + 55, by, 645, 1306), gold, 3)
    else:
        disc(x, y, 333, "#435971", "#bed2de", 5)
        disc(x, y, 306, ink)
        for i in range(18):
            u = i * tau / 18 + 0.07
            d.polygon(
                [
                    polar(x, y, r, u + f)
                    for r, f in [(312, 0), (275, 0.012), (275, 0.075), (312, 0.33)]
                ],
                "#bacdda",
            )
        disc(x, y, 245, "#224559", "#86acba", 7)
        for i in range(3):
            u = a + i * tau / 3
            pin(*polar(x, y, 184, u), 23)
        u = a - 0.78
        px, py = polar(x, y, 145, u)
        z = u + 1.52 - 0.57 * lock
        bx, by = polar(px, py, 157, z)
        qx, qy = polar(x, y, 86, u + 1.46)
        d.line(
            [
                (
                    qx + (bx - qx) * i / 44 + sin(i * pi / 2) * 12 * sin(u),
                    qy + (by - qy) * i / 44 + -sin(i * pi / 2) * 12 * cos(u),
                )
                for i in range(45)
            ],
            white,
            5,
        )
        d.line((px, py, bx, by), ink, 47)
        d.line((px, py, bx, by), gold, 35)
        pin(px, py, 26)
        disc(bx, by, 39, gold, ink, 5)
        pin(bx, by, 19)
        pin(x, y, 59)
        label(540, 1320, "VÀNH RĂNG CỐ ĐỊNH", 29, white)
        if lock > 0.97:
            disc(bx, by, 57 + 6 * sin(7 * t), None, red, 5)
    status = "ĐÃ KHÓA" if lock > 0.94 else "TÁCH LỚP" if e > 0.1 else "ĐANG QUAY"
    d.rounded_rectangle((352, 1440, 728, 1515), 36, "#102b39", c, 2)
    label(540, 1476, status, 34, c)
    d.line((140, 1790, 940, 1790), "#334757", 6)
    d.line((140, 1790, 140 + 800 * t / 46.56, 1790), mint, 6)
    return pic


if len(sys.argv) > 1:
    out = Image.new("RGB", (1080, 960))
    for i, t in enumerate([1, 4, 9, 19, 25, 28, 37, 44]):
        out.paste(frame(t).resize((270, 480)), (i % 4 * 270, i // 4 * 480))
    out.save("check.jpg")
else:
    p = sp.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "1080x1920",
            "-r",
            "30",
            "-i",
            "-",
            "-i",
            glob.glob("*hai*.wav")[0],
            "-vf",
            "ass=sub.ass",
            "-af",
            "volume=1.05dB,alimiter=limit=0.82:level=false:latency=true",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-threads",
            "3",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            "pilot14009.mp4",
        ],
        stdin=sp.PIPE,
    )
    for i in range(1397):
        p.stdin.write(frame(i / 30).tobytes())
    p.stdin.close()
    sys.exit(p.wait())
