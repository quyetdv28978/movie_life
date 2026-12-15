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


def load_fix_bundle(incoming, revision, archive_sha, expected_manifest_sha):
    archive = read_archive(incoming, f"layers_{EP}_{revision}.tar.gz", archive_sha)
    name = f"manifest_layers_{EP}_{revision}.json"
    manifest = (incoming / name).read_bytes()
    manifest_sha = digest(manifest)
    require(manifest == archive[name] and
            manifest_sha == expected_manifest_sha,
            f"{revision} manifest differs from the locked manifest")
    spec = json.loads(manifest)
    require(spec["ep_id"] == EP and spec["script_sha256"] == SCRIPT_SHA,
            f"{revision} episode or script SHA mismatch")
    for item in spec["items"]:
        payload = archive[item["file"]]
        require(len(payload) == item["bytes"] and digest(payload) == item["sha256"],
                f"{revision} asset SHA or size mismatch: {item['file']}")
        if item["width"] is not None:
            with Image.open(BytesIO(payload)) as image:
                require(image.size == (item["width"], item["height"]),
                        f"{revision} image dimensions mismatch: {item['file']}")
    return archive, manifest_sha


def resize_to_height(image, height):
    return image.resize((round(image.width * height / image.height), height),
                        Image.Resampling.LANCZOS)


def resize_to_width(image, width):
    return image.resize((width, round(image.height * width / image.width)),
                        Image.Resampling.LANCZOS)


def reveal_rows(frame, layer, progress, feather):
    # Build the mask in original frame coordinates so footprints stay registered.
    bounds = layer.getchannel("A").getbbox()
    left, top, right, bottom = bounds
    edge = top + progress * (bottom - top + feather)
    rows = Image.new("L", (1, bottom - top))
    rows.putdata([round(255 * max(0, min(1, (edge - y) / feather)))
                  for y in range(top, bottom)])
    tile = layer.crop(bounds)
    tile.putalpha(ImageChops.multiply(tile.getchannel("A"), rows.resize(tile.size)))
    frame.alpha_composite(tile, (left, top))


class Beat01Scene:
    def __init__(self, incoming, fixes):
        layers = read_archive(incoming, f"layers_{EP}_9438.tar.gz",
                              "9b558a66d8f7391978a6a9cac7d7d0617750f7f10c151cc2f33233563e674aaf")
        self.plate = asset(layers, "beat01_bg_clean_9438")
        self.map = asset(layers, "beat01_map_scroll_layer_9438")
        self.grass = asset(layers, "beat01_grass_fg_9438")
        self.rig = resize_to_height(asset(fixes, "beat01_santiago_staff_rig_fix9617_correct_hand"), 950)

    def frame(self, t):
        frame = self.plate.copy()
        map_progress = interpolate([(0, .28), (.35, .70), (.70, 1.)], t)
        reveal_rows(frame, self.map, map_progress, 105)
        bob = round(-10 * math.sin(math.pi * smooth(0, .70, t)))
        drift = round(12 * smooth(.20, .82, t))
        frame.alpha_composite(self.rig, (158 + drift, 550 + bob))
        wind = 2.4 * math.sin(4 * math.pi * t)
        grass = self.grass.rotate(wind, Image.Resampling.BICUBIC, center=(540, 420))
        frame.alpha_composite(grass, (0, 1500))
        scale = 1 + .12 * smooth(.72, 1., t)
        return frame.transform(
            SIZE, Image.Transform.AFFINE,
            (1 / scale, 0, 540 - 540 / scale, 0, 1 / scale,
             (960 - 960 / scale) - 36 * smooth(.72, 1., t)),
            Image.Resampling.BICUBIC,
        ).convert("RGB")


def warp_mesh(image, columns, rows, source_point):
    vertices = {(x, y): source_point(x, y) for y in rows for x in columns}
    left, top = columns[0], rows[0]
    mesh = []
    for y, bottom in zip(rows, rows[1:]):
        for x, right in zip(columns, columns[1:]):
            box = (x - left, y - top, right - left, bottom - top)
            quad = (*vertices[x, y], *vertices[x, bottom],
                    *vertices[right, bottom], *vertices[right, y])
            mesh.append((box, quad))
    return image.transform((columns[-1] - left, rows[-1] - top),
                           Image.Transform.MESH, mesh, Image.Resampling.BICUBIC)


class Beat02Scene:
    # Head centers in the locked plate, ordered front to back.
    SHEEP = ((644, 1057), (816, 1064), (704, 976), (887, 990),
             (789, 920), (992, 943), (920, 900))

    def __init__(self, fixes):
        self.plate = asset(fixes, "beat02_bg_clean_fix9617")
        pose = resize_to_height(asset(fixes, "beat02_santiago_staff_rig_fix9617"), 1120)
        self.rig = pose.crop((0, 0, pose.width, pose.height + 16))
        require(self.plate.size == SIZE and self.plate.getchannel("A").getextrema() == (255, 255),
                "Beat02 requires an opaque full-frame plate")

    def background(self, t):
        plate = self.plate.copy()

        def sheep_point(x, y):
            offset = sum(
                math.sin(math.tau * (5 * t + index * .31))
                * (1 - smooth(0, 1, math.hypot((x - cx) / 58, (y - cy) / 54)))
                for index, (cx, cy) in enumerate(self.SHEEP)
            )
            return x, y - 8 * offset

        sheep = warp_mesh(self.plate, tuple(range(576, 1073, 16)),
                          tuple(range(832, 1137, 16)), sheep_point)
        plate.paste(sheep, (576, 832))

        def plate_point(x, y):
            # Crop overscan at every depth so the pan never exposes a frame edge.
            travel = 9 + 93 * smooth(1080, 1920, y)
            return 103 + .90 * x - t * travel, 92 + .90 * y

        return warp_mesh(plate, (0, SIZE[0]), (0, 1080, 1260, 1440, 1620, 1800, 1920),
                         plate_point)

    def stepping_rig(self, phase, bob):
        feet = []
        for center, offset in ((222, 0), (532, .5)):
            stride = (phase + offset) % 1
            if stride < .5:
                shift, lift = -9 + 36 * stride, 0
            else:
                swing = 2 * stride - 1
                shift = 9 - 18 * smooth(0, 1, swing)
                lift = 32 * math.sin(math.pi * swing)
            feet.append((center, shift, bob - lift))

        def leg_point(x, y):
            dx, dy = 0, 0
            for center, shift, rise in feet:
                weight = (1 - smooth(95, 155, abs(x - center))) * smooth(928, 1050, y)
                dx += shift * weight
                dy += rise * weight
            return x - dx, y - dy

        rig = self.rig.copy()
        columns = (*range(0, rig.width, 24), rig.width)
        # Start below the staff tip to keep the locked silhouette intact.
        rows = tuple(range(928, rig.height + 1, 16))
        lower_legs = warp_mesh(self.rig, columns, rows, leg_point)
        rig.paste(lower_legs, (0, 928))
        return rig

    def frame(self, t):
        phase = 6.5 * t
        bob = round(12 * math.sin(math.tau * phase) ** 2)
        frame = self.background(t)
        frame.alpha_composite(self.stepping_rig(phase, bob), (148 - round(10 * t), 650 - bob))
        return frame.convert("RGB")


class Beat03Scene:
    def __init__(self, fixes):
        self.plate = asset(fixes, "beat03_bg_clean_fix9557")
        self.footprints = asset(fixes, "beat03_footprints_layer_fix9557")
        self.pouch = resize_to_width(asset(fixes, "beat03_coin_pouch_layer_fix9557"), 230)
        self.rig = resize_to_height(asset(fixes, "beat03_santiago_staff_rig_fix9557"), 860)
        require(self.plate.size == self.footprints.size == SIZE and
                self.plate.getchannel("A").getextrema() == (255, 255),
                "Beat03 requires an opaque plate and registered full-frame footprints")

    def frame(self, t):
        frame = self.plate.copy()
        reveal_rows(frame, self.footprints, smooth(.02, .28, t), 55)
        if t > .43:
            fall = smooth(.43, .52, t)
            bounce = interpolate([(.52, 0), (.56, -8), (.60, 0)], max(t, .52), eased=True)
            pouch = self.pouch
            if fall < 1:
                pouch = pouch.copy()
                pouch.putalpha(pouch.getchannel("A").point(lambda alpha: round(alpha * fall)))
            frame.alpha_composite(pouch, (430, 1534 + round(26 * fall + bounce)))

        step = smooth(.72, 1., t)
        rig = self.rig.rotate(-2 * step, Image.Resampling.BICUBIC, center=(220, 805))
        frame.alpha_composite(rig, (70 + round(34 * step),
                                    740 + round(10 * step - 7 * math.sin(math.pi * step))))
        return frame.convert("RGB")


HELD_BEATS = {
    5: "Running rig received in fix9617; clean plate still pending.",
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
    timing_payload = (audio_dir / "beat_timings.json").read_bytes()
    require(digest(timing_payload) ==
            "99a725b435678b8c16d3f16938647f448263f0961c6e4a4e60881caac3aa281e",
            "Locked CĐ2/CĐ3 review timing SHA mismatch")
    timings = json.loads(timing_payload)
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


def render_clip(draw_frame, count, audio, start, destination, hook=None, fonts_dir=None):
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
    if hook is not None:
        # FFmpeg receives the ASS as a local relative path for filter parsing.
        command[1:1] = ["-filter_threads", "1"]
        command[-1:-1] = ["-vf", f"ass={hook.name}:fontsdir={fonts_dir}"]
    working_dir = hook.parent if hook is not None else None
    try:
        with subprocess.Popen(command, stdin=subprocess.PIPE, cwd=working_dir) as process:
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


def sample_clip(clip, count):
    indices = (0, count // 2, count - 1)
    selection = "+".join(f"eq(n,{index})" for index in indices)
    pixels = subprocess.check_output([
        "ffmpeg", "-v", "error", "-threads", "2", "-i", str(clip),
        "-vf", f"select='{selection}',scale=216:384", "-fps_mode", "passthrough",
        "-threads", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ])
    frame_size = 216 * 384 * 3
    require(len(pixels) == frame_size * len(indices), f"Missing review frames in {clip}")
    labels = ("start", "middle", "end")
    return [
        (label, Image.frombytes("RGB", (216, 384), pixels[offset:offset + frame_size]))
        for label, offset in zip(labels, range(0, len(pixels), frame_size))
    ]


def review_sheet(rows, output):
    width, height = 216, 384
    row_height = height + 29
    sheet = Image.new("RGB", (width * 3, row_height * len(rows)), "#23252b")
    draw = ImageDraw.Draw(sheet)
    for row, (beat, images) in enumerate(rows):
        top = row * row_height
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
    parser.add_argument("--fonts-dir", type=Path,
                        default=Path(__file__).resolve().parents[1] / "assets" / "fonts")
    args = parser.parse_args()
    fonts_dir = args.fonts_dir.resolve()
    require((fonts_dir / "BeVietnamPro-Bold.ttf").is_file(), "Missing Be Vietnam Pro Bold font")
    args.audio_dir = args.audio_dir.resolve()
    args.output = args.output.resolve()
    fix9557, manifest_9557_sha = load_fix_bundle(
        args.incoming, "fix9557",
        "1092eeeb01ec8679cde80d2afc5d8bbf4f598f41433e96454dab54dd0896ceaf",
        "5a75394c12e880d888775214d3d5204ce19a6c719029944549308a52a13f45ff",
    )
    fix9617, manifest_9617_sha = load_fix_bundle(
        args.incoming, "fix9617",
        "41164aef46078127937745fab01246f12e8d43c6ad4cd52371405e64892699e9",
        "6f5b6827179a3540a9cccdeeeb6284ef51b0a0f04b0891ef3759a11898c50e33",
    )
    schedule = list(load_schedule(args.incoming, args.audio_dir))
    args.output.mkdir(parents=True, exist_ok=True)
    audio = args.audio_dir / f"{EP}_huu_dat_mixmaster.wav"
    hook = args.audio_dir.parent / "hook_lop2.ass"
    require(digest(hook.read_bytes()) ==
            "59b1f19e35d38742222a568635ce101d6329f59edf0fe1fdc29daaadf4691be5",
            "Locked hook ASS SHA mismatch")
    require(digest(audio.read_bytes()) ==
            "688670fa9d3a8440f7ece9b8bbe65ee2cfd52c6d8929fa98fc577d91ed62d824",
            "Locked CĐ2 review audio SHA mismatch")
    report = {"hold_public": True, "script_sha256": SCRIPT_SHA,
              "fix9557_manifest_sha256": manifest_9557_sha,
              "fix9617_manifest_sha256": manifest_9617_sha, "beats": []}
    rows = []
    for beat, timing, count, payload in schedule:
        number = beat["beat"]
        entry = {"beat": number, "start_sec": timing["start_sec"], "frames": count}
        report["beats"].append(entry)
        if number in HELD_BEATS:
            entry.update(status="held", reason=HELD_BEATS[number])
            reference = Image.open(BytesIO(payload)).convert("RGB")
            rows.append((number, [("HOLD / locked reference", reference)]))
            continue

        if number in (1, 2):
            scene = Beat01Scene(args.incoming, fix9617) if number == 1 else Beat02Scene(fix9617)
            draw_frame = scene.frame
            entry.update(
                status="editor_review",
                reason=("Correct staff side with the #9438 background, map and foreground grass."
                        if number == 1 else
                        "On-twos steps with the locked upper rig, staggered sheep bobs and depth-based plate parallax."),
                fix9617_assets={
                    name: digest(data) for name, data in fix9617.items()
                    if name.startswith(f"{EP}_beat{number:02d}_")
                },
            )
        elif number == 3:
            draw_frame = Beat03Scene(fix9557).frame
            entry.update(
                status="editor_review",
                reason="Clean plate with independent character, footprint reveal and pouch drop.",
                fix9557_assets={
                    name: digest(data) for name, data in fix9557.items()
                    if name.startswith(f"{EP}_beat03_")
                },
            )
        elif number == 4:
            scene = Beat04Scene(args.incoming, payload)
            draw_frame = scene.frame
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

            entry.update(
                status="held",
                reason="Hard cut from locked PNG to replacement chest/hand pending visual review.",
                cut_t_norm=BEAT07_CUT_T_NORM,
            )

        destination = args.output / f"beat{number:02d}_preview.mp4"
        render_clip(draw_frame, count, audio, timing["start_sec"], destination,
                    hook=hook if number == 1 else None, fonts_dir=fonts_dir)
        rows.append((number, sample_clip(destination, count)))
        entry.update(clip=destination.name, sha256=digest(destination.read_bytes()),
                     sampled_frame_indices=[0, count // 2, count - 1])

    review_sheet(rows, args.output / "contact_sheet.jpg")
    review_sheet([row for row in rows if row[0] not in HELD_BEATS], args.output / "rendered_contact_sheet.jpg")
    report["complete_preview"] = False
    report_path = args.output / "review_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(report_path, flush=True)


if __name__ == "__main__":
    main()
