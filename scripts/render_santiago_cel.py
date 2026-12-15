#!/usr/bin/env python3
"""Render the Santiago cel review from the locked CĐ1 and CĐ2/CĐ3 inputs.

Usage: python scripts/render_santiago_cel.py INCOMING AUDIO_DIR OUTPUT
Requires Pillow and FFmpeg. Partial runs write individual review clips and a
report listing beats still held for asset corrections.
"""

import argparse
import hashlib
import json
import math
import subprocess
import tarfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

EP = "sach_vi_santiago_cel_short_01"
SCRIPT_SHA = "7a04544e66aa66b7bf7f2cb3cbc3755c474b4fe1835f8b26cf6dfe16c7e59fd2"
SIZE = (1080, 1920)
FPS = 30
BEAT07_CUT_T_NORM = .27


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_archive(incoming, filename, expected_sha):
    path = incoming / filename
    payload = path.read_bytes()
    require(digest(payload) == expected_sha, f"SHA-256 mismatch: {filename}")
    with tarfile.open(fileobj=BytesIO(payload), mode="r:gz") as archive:
        members = archive.getmembers()
        names = [member.name for member in members]
        require(len(names) == len(set(names)), f"Duplicate members: {filename}")
        require(all(member.isfile() and Path(member.name).name == member.name
                    for member in members), f"Unexpected archive member: {filename}")
        return {name: archive.extractfile(name).read() for name in names}


def asset(data, fragment):
    (payload,) = [payload for name, payload in data.items() if fragment in name]
    return Image.open(BytesIO(payload)).convert("RGBA")


def smooth(start, end, value):
    progress = max(0, min(1, (value - start) / (end - start)))
    return progress * progress * (3 - 2 * progress)


def interpolate(keys, value, eased=False):
    for (left, start), (right, end) in zip(keys, keys[1:]):
        if value <= right:
            fraction = smooth(left, right, value) if eased else (value - left) / (right - left)
            return start + fraction * (end - start)
    return keys[-1][1]


class ChestScene:
    def __init__(self, incoming, locked):
        old = read_archive(incoming, f"layers_{EP}_fix9451.tar.gz",
                           "0a1a2b779b2e387e57d81f66b4aae9fd4dfbc321829df564072e999cc22f9dae")
        new = read_archive(incoming, f"layers_{EP}_fix9466.tar.gz",
                           "bc4af099ce28c472a16e3bccf84503c12d63fbab7c2c2493bba9691343413860")
        patch = read_archive(incoming, f"clean_plate_{EP}_fix9513.tar.gz",
                             "2864d5a714f65c9fe03cd1fb1928964724606c5c73f65f8eb5b99c68d1cb6eff")
        self.clean = asset(patch, f"{EP}_beat07_bg_clean_fix9513.png")
        self.locked = locked.convert("RGB")
        require(self.locked.size == self.clean.size == SIZE, "Unexpected beat07 dimensions")
        print("Beat07 clean plate changed bounds:", ImageChops.difference(
            self.locked, self.clean.convert("RGB")).getbbox(), flush=True)

        previous = json.loads(old[f"rig_beat07_{EP}_fix9451.json"])
        self.rig = json.loads(new[f"rig_beat07_{EP}_fix9466.json"])
        require(previous["script_sha256"] == self.rig["script_sha256"] == SCRIPT_SHA,
                "Beat07 rig script SHA mismatch")
        require(previous["hinge_measured_px"]["pivot_axis_endpoints_px"] ==
                self.rig["hinge_axis_shared_canvas_px"], "Beat07 hinge axes disagree")
        require([layer["z"] for layer in self.rig["z_order_all_k"]] == [10, 20, 30, 40, 50],
                "Unexpected beat07 z-order")
        placement = self.rig["placement_1080x1920"]
        self.position = tuple(placement["canvas_top_left_px"])
        self.placed_size = tuple(placement["canvas_placed_size_px"])
        self.back = asset(new, "back_interior")
        self.bridge = asset(new, "rim_hinge_bridge")
        self.front = asset(new, "front_wall")
        self.lids = {1.: asset(old, "chest_lid_layer"), .55: asset(old, "chest_lid_pose_he"),
                     .2: asset(new, "chest_lid_pose_k0200"), .199: asset(new, "chest_lid_pose_k0199"),
                     -.45: asset(old, "chest_lid_pose_mo")}
        hand_full = asset(new, self.rig["hand_1080x1920"]["file"])
        self.hand_position = hand_full.getchannel("A").getbbox()[:2]
        self.hand = hand_full.crop(hand_full.getchannel("A").getbbox())
        shared = self.rig["shared_canvas"]
        width, height = shared["width"], shared["height"]
        require(all(layer.size == (width, height)
                    for layer in (self.back, self.bridge, self.front, *self.lids.values())),
                "A chest layer differs from the shared canvas")
        require((round(width * placement["scale"]), round(height * placement["scale"])) ==
                self.placed_size, "Beat07 placement scale differs from canvas size")
        x, y = self.rig["hinge_axis_shared_canvas_px"][0]
        x1, y1 = self.rig["hinge_axis_shared_canvas_px"][1]
        length = math.hypot(x1 - x, y1 - y)
        self.axis_origin = x, y
        self.normal = -(y1 - y) / length, (x1 - x) / length
        self.lid_keys = [(key["t_norm"], key["k"]) for key in self.rig["lid_transform"]["keyframes_t_norm"]]
        hand_keys = self.rig["hand_1080x1920"]["keyframes_by_k"][::-1]
        self.hand_x = [(key["k"], key["hand_layer_offset_from_closed_px"][0]) for key in hand_keys]
        self.hand_y = [(key["k"], key["hand_layer_offset_from_closed_px"][1]) for key in hand_keys]

    def lid(self, k):
        if k in self.lids:
            return self.lids[k]
        if abs(k) < .002:
            return Image.new("RGBA", self.back.size)
        # Inverse projection from desired k into the closest supplied pose on the same side.
        reference = min((key for key in self.lids if key * k > 0), key=lambda key: abs(key-k))
        nx, ny = self.normal
        x, y = self.axis_origin
        q = reference / k - 1
        cross = q * nx * ny
        dx, dy = q * nx * nx, q * ny * ny
        return self.lids[reference].transform(
            self.back.size, Image.Transform.AFFINE,
            (1+dx, cross, -dx*x-cross*y, cross, 1+dy, -cross*x-dy*y),
            Image.Resampling.BICUBIC)

    def chest(self, k):
        chest = self.back.copy()
        for layer in (self.lid(k), self.bridge, self.front):
            chest.alpha_composite(layer)
        return chest

    def composite(self, k, hand_opacity=1.):
        frame = self.clean.copy()
        frame.alpha_composite(self.chest(k).resize(self.placed_size, Image.Resampling.LANCZOS), self.position)
        if hand_opacity > 0:
            offset = (self.hand_position[0] + round(interpolate(self.hand_x, k)),
                      self.hand_position[1] + round(interpolate(self.hand_y, k)))
            hand = self.hand
            if hand_opacity < 1:
                hand = hand.copy()
                hand.putalpha(hand.getchannel("A").point(lambda pixel: round(pixel * hand_opacity)))
            frame.alpha_composite(hand, offset)
        return frame.convert("RGB")

    def frame(self, t):
        if t < BEAT07_CUT_T_NORM:
            return self.locked.copy()
        k = interpolate(self.lid_keys, t, eased=True)
        return self.composite(k, 1 - smooth(.85, 1., t))


def gate_sheet(scene, output):
    poses = [("Locked PNG", scene.locked), ("Clean plate", scene.clean),
             ("Closed k=1", scene.composite(1.)), ("Ajar k=0.55", scene.composite(.55)),
             ("Open k=-0.45", scene.composite(-.45))]
    size = (350, 345)
    sheet = Image.new("RGB", (size[0] * len(poses), size[1]), "#23252b")
    draw = ImageDraw.Draw(sheet)
    for column, (label, frame) in enumerate(poses):
        crop = frame.crop((230, 1225, 880, 1825))
        crop.thumbnail((size[0] - 12, size[1] - 28), Image.Resampling.LANCZOS)
        x = column * size[0] + 6
        draw.text((x, 5), label, fill="white")
        sheet.paste(crop, (x, 24))
    sheet.save(output / "beat07_gate_fix9513.jpg", quality=94)

    pivot, end = scene.rig["hinge_axis_shared_canvas_px"]
    nx, ny = scene.normal
    alpha = scene.chest(-.45).getchannel("A")
    for fraction in (.25, .50, .75):
        x, y = (a + (b - a) * fraction for a, b in zip(pivot, end))
        require(all(alpha.getpixel((round(x + nx*i), round(y + ny*i))) for i in range(-60, 61)),
                "Transparent gap at the open lid hinge")
    print("Open lid hinge: zero transparent samples on all three 121-pixel normals", flush=True)


HELD_BEATS = {
    1: "Character and staff matte carries sky, grass and map pixels.",
    2: "Staff arm matte carries sheep and grass; movement exposes damaged path.",
    3: "Hair matte carries sand; footprints and pouch are merged into the plate.",
    5: "Matte carries lit sand; shadow and footprints remain merged into the plate.",
    6: "Digging hands intersect the sand mound; motion exposes smeared background.",
    8: "Pointing arm matte carries grass and exposes damaged path.",
    9: "Hair matte carries sky; movement exposes smeared hills and grass.",
}


def load_pushup(incoming):
    """Apply the #9556 lock before accepting any replacement for beat04."""
    archive = read_archive(incoming, f"layers_{EP}_fix9445.tar.gz",
                           "c83d769fc87d4d9f2697210108cf8853f5bdf84cef8fd706221f8ee14378bd95")
    name = f"manifest_layers_{EP}_fix9445.json"
    manifest = (incoming / name).read_bytes()
    require(manifest == archive[name] and
            digest(manifest) == "99cedb1e951ef06a0e4a25dbe849e220d3c64287ebfdf7f19055fc6cf9e6fb8c",
            "Beat04 fix9445 manifest differs from the locked manifest")
    spec = json.loads(manifest)
    require(spec["script_sha256"] == SCRIPT_SHA, "Beat04 fix9445 script SHA mismatch")
    for item in spec["items"]:
        payload = archive[item["file"]]
        require(len(payload) == item["bytes"] and digest(payload) == item["sha256"],
                f"Beat04 fix9445 asset SHA or size mismatch: {item['file']}")
    filename = f"{EP}_beat04_pose_pushup_fix9445.png"
    image = asset(archive, filename)
    item = next(item for item in spec["items"] if item["file"] == filename)
    require(image.size == (item["width"], item["height"]) and
            image.getchannel("A").getbbox() == tuple(item["alpha_bbox"]),
            "Beat04 fix9445 pose geometry differs from its manifest")
    return image, digest(archive[filename])


class Beat04Scene:
    def __init__(self, incoming, locked):
        clean_archive = read_archive(
            incoming, f"clean_plate_{EP}_fix9541.tar.gz",
            "0ce8371a5b889c98b2991519c0d5749c423b4c9128f07cb0eb17610897b5ce2c",
        )
        manifest_name = f"manifest_clean_plate_{EP}_fix9541.json"
        manifest = (incoming / manifest_name).read_bytes()
        require(
            manifest == clean_archive[manifest_name] and
            digest(manifest) == "a7342706b80503ccbbb446cbf5a534080e603c8891666c83aba9c60a5633e6ca",
            "Beat04 fix9541 manifest differs from the locked manifest",
        )
        spec = json.loads(manifest)
        require(spec["script_sha256"] == SCRIPT_SHA and
                spec["source_png_sha256"] == digest(locked),
                "Beat04 fix9541 does not match the locked CĐ0/CĐ1")
        for item in spec["items"]:
            payload = clean_archive[item["file"]]
            require(len(payload) == item["bytes"] and digest(payload) == item["sha256"],
                    f"Beat04 fix9541 asset SHA or size mismatch: {item['file']}")

        plate_name = f"{EP}_beat04_bg_clean_fix9541.png"
        self.plate_sha = digest(clean_archive[plate_name])
        self.plate = asset(clean_archive, plate_name)
        self.seated = Image.open(BytesIO(locked)).convert("RGBA")
        require(self.plate.size == SIZE and self.seated.size == SIZE and
                self.plate.getchannel("A").getextrema() == (255, 255),
                "Beat04 requires an opaque, full-frame clean plate")

        pushup, self.pushup_sha = load_pushup(incoming)
        layers = read_archive(incoming, f"layers_{EP}_9438.tar.gz",
                              "9b558a66d8f7391978a6a9cac7d7d0617750f7f10c151cc2f33233563e674aaf")
        self.standing_sha = digest(layers[f"{EP}_beat04_pose_standing_9438.png"])
        standing = asset(layers, "beat04_pose_standing_9438")
        self.pushup = self.fit_pose(pushup, 760)
        self.standing = self.fit_pose(standing, 1335)

    @staticmethod
    def fit_pose(image, height):
        pose = image.crop(image.getchannel("A").getbbox())
        return pose.resize((round(pose.width * height / pose.height), height),
                           Image.Resampling.LANCZOS)

    def frame(self, t):
        if t < .82:
            frame = self.seated.copy()
        else:
            frame = self.plate.copy()
            if t < .94:
                pose = self.pushup
                settle = smooth(.82, .94, t)
                foot_x, foot_y = 431 + round(9 * settle), 1661 - round(7 * settle)
            else:
                pose = self.standing
                settle = smooth(.94, 1, t)
                foot_x, foot_y = 344 + round(6 * settle), 1661 - round(3 * settle)
            # The poses include the satchel. The staff stays on the mat.
            frame.alpha_composite(pose, (foot_x - pose.width // 2, foot_y - pose.height))

        # Add two light wisps over the steam already painted above the cup.
        steam = Image.new("RGBA", (105, 120))
        draw = ImageDraw.Draw(steam)
        for phase in (0, .5):
            age = (2 * t + phase) % 1
            bottom = 111 - 61 * age
            points = [
                (54 + 8 * math.sin(.27 * step + 5 * age), bottom - 2 * step)
                for step in range(17)
            ]
            opacity = round(92 * math.sin(math.pi * age))
            draw.line(points, fill=(255, 246, 217, opacity), width=3)
        frame.alpha_composite(steam, (768, 1430))
        return frame.convert("RGB")


def load_schedule(incoming, audio_dir):
    require(digest((incoming / f"{EP}_script.json").read_bytes()) == SCRIPT_SHA,
            "Locked CĐ0 script SHA-256 mismatch")
    source = read_archive(incoming, f"cd1_{EP}_9361.tar.gz",
                          "aaa6a677be550282a22ce72bc79e7fcb5647ac63e58ff2e3e4269f8de47e1317")
    bundle = read_archive(incoming, f"layers_{EP}_9438.tar.gz",
                          "9b558a66d8f7391978a6a9cac7d7d0617750f7f10c151cc2f33233563e674aaf")
    sidecar = json.loads(bundle[f"motion_sidecar_{EP}_9438_v2.json"])
    require(sidecar["version"] == 2 and sidecar["locked_inputs"]["script_sha256"] == SCRIPT_SHA,
            "Unexpected sidecar version or CĐ0 lock")
    canvas = sidecar["canvas"]
    require((canvas["width"], canvas["height"], canvas["fps"]) == (*SIZE, FPS),
            "Unexpected sidecar canvas or frame rate")
    beats = sidecar["beats"]
    timings = json.loads((audio_dir / "beat_timings.json").read_bytes())
    require([beat["beat"] for beat in beats] == [timing["beat"] for timing in timings]
            == list(range(1, 10)), "Expected nine ordered sidecar beats and audio timings")
    previous_end = 0
    for beat, timing in zip(beats, timings):
        require(digest(source[beat["source_png"]]) == beat["source_png_sha256"],
                f"Locked PNG SHA-256 mismatch at beat {beat['beat']}")
        start = round(timing["start_sec"] * FPS)
        end = round(timing["end_sec"] * FPS)
        require(start == previous_end and end > start and
                timing["text"] == beat["narration_display"],
                f"Invalid CĐ2/CĐ3 timing at beat {beat['beat']}")
        previous_end = end
        yield beat, timing, end - start, source[beat["source_png"]]


def add_dust(frame, t):
    overlay = Image.new("RGBA", frame.size)
    draw = ImageDraw.Draw(overlay)
    for index in range(22):
        life = (t * (1.15 + (index % 3) * .17) + index * .379) % 1
        x = 425 + (index * 59) % 430 + math.sin(index + life * 2) * 15
        y = 1650 - life * (85 + (index * 29) % 165)
        radius = 1.2 + (index % 3) * .65
        opacity = round(math.sin(life * math.pi) ** 2 * (28 + (index % 5) * 10))
        draw.ellipse((x-radius, y-radius, x+radius, y+radius), fill=(255, 223, 153, opacity))
    return Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")


def render_clip(draw_frame, count, audio, start, destination):
    staged = destination.with_suffix(".tmp.mp4")
    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
        "-pixel_format", "rgb24", "-video_size", f"{SIZE[0]}x{SIZE[1]}",
        "-framerate", str(FPS), "-i", "-", "-ss", str(start), "-i", str(audio),
        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-threads", "2",
        "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "160k", "-t", str(count / FPS),
        "-movflags", "+faststart", str(staged),
    ]
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE) as process:
            with process.stdin:
                last_pose = max(1, ((count - 1) // 2) * 2)
                for index in range(0, count, 2):
                    data = draw_frame(index / last_pose).tobytes()
                    process.stdin.write(data)
                    if index + 1 < count:
                        process.stdin.write(data)
            if process.wait() != 0:
                raise subprocess.CalledProcessError(process.returncode, command)
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)


def review_sheet(rows, output):
    width, height = 216, 384
    row_height = height + 29
    sheet = Image.new("RGB", (width * 3, row_height * len(rows)), "#23252b")
    draw = ImageDraw.Draw(sheet)
    for row, (beat, images) in enumerate(rows):
        top = row * row_height
        if not images:
            draw.text((8, top + 8), f"Beat {beat:02d}  -  HOLD / matte or clean plate",
                      fill="white")
            continue
        for column, (label, frame) in enumerate(images):
            left = width * column
            draw.text((left + 8, top + 8), f"Beat {beat:02d} / {label}", fill="white")
            sheet.paste(frame.resize((width, height), Image.Resampling.LANCZOS),
                        (left, top + 29))
    sheet.save(output, quality=93)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("incoming", type=Path)
    parser.add_argument("audio_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    schedule = list(load_schedule(args.incoming, args.audio_dir))
    args.output.mkdir(parents=True, exist_ok=True)
    audio = args.audio_dir / f"{EP}_huu_dat_mixmaster.wav"
    report = {"hold_public": True, "script_sha256": SCRIPT_SHA, "beats": []}
    rows = []
    for beat, timing, count, payload in schedule:
        number = beat["beat"]
        entry = {"beat": number, "start_sec": timing["start_sec"], "frames": count}
        report["beats"].append(entry)
        if number in HELD_BEATS:
            entry.update(status="held", reason=HELD_BEATS[number])
            rows.append((number, []))
            continue

        if number == 4:
            scene = Beat04Scene(args.incoming, payload)
            draw_frame = scene.frame
            samples = (("seated", 0), ("push-up", .87), ("standing", 1))
            entry.update(
                status="editor_review",
                reason="Clean plate and three poses assembled; editor visual review pending.",
                clean_plate_sha256=scene.plate_sha,
                locked_pushup_sha256=scene.pushup_sha,
                standing_sha256=scene.standing_sha,
                pose_cuts_t_norm=[.82, .94],
                staff="on mat throughout",
            )
        else:
            chest_scene = ChestScene(args.incoming, Image.open(BytesIO(payload)))
            gate_sheet(chest_scene, args.output)

            def draw_frame(t):
                return add_dust(chest_scene.frame(t), t)

            samples = (("start", 0), ("middle", .5), ("end", 1))
            entry.update(
                status="held",
                reason="Hard cut from locked PNG to replacement chest/hand pending visual review.",
                cut_t_norm=BEAT07_CUT_T_NORM,
            )

        destination = args.output / f"beat{number:02d}_preview.mp4"
        render_clip(draw_frame, count, audio, timing["start_sec"], destination)
        rows.append((number, [(label, draw_frame(t)) for label, t in samples]))
        entry.update(clip=destination.name, sha256=digest(destination.read_bytes()))

    review_sheet(rows, args.output / "contact_sheet.jpg")
    review_sheet([row for row in rows if row[1]], args.output / "rendered_contact_sheet.jpg")
    report["complete_preview"] = False
    report_path = args.output / "review_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(report_path, flush=True)


if __name__ == "__main__":
    main()
