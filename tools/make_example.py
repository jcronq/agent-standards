#!/usr/bin/env python3
"""Draws and builds Nub, the small robot in aimigo/example. Standard library only, always the same result.

    python tools/make_example.py [folder]      default: aimigo/example

The pictures in references/ were made from the finished body with Blender, see recipe.json there. They are
not made here, and neither is avatar.json.
"""
from __future__ import annotations

import io
import json
import math
import random
import struct
import sys
import zipfile
import zlib
from pathlib import Path
from typing import Any, Callable

import aimigo
import aivox

Vec = tuple[float, float, float]
COLORS = {"shell": "#e8e4d8", "accent": "#e0703a", "dark": "#22262e", "glow": "#5fd4c4"}


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def png(width: int, height: int, rows: list[list[tuple[int, int, int, int]]], texts: dict[str, str] | None = None) -> bytes:
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))
    raw = b"".join(b"\0" + b"".join(bytes(p) for p in row) for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + b"".join(chunk(b"tEXt", k.encode() + b"\0" + v.encode("latin-1")) for k, v in (texts or {}).items())
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


# ---- the 3D body: metres, y is up, looks along +z, stands on the origin, arms out (T-pose)

#: name, VRM's name, parent, position
BONES: list[tuple[str, str | None, str | None, Vec]] = [
    ("Hips", "hips", None, (0, .36, 0)),
    ("Spine", "spine", "Hips", (0, .44, 0)),
    ("Chest", "chest", "Spine", (0, .54, 0)),
    ("Neck", "neck", "Chest", (0, .65, 0)),
    ("Head", "head", "Neck", (0, .70, 0)),
    ("Antenna", None, "Head", (0, .96, 0)),
    ("AntennaTip", None, "Antenna", (0, 1.05, 0)),
]
for _side, _x in (("Left", 1), ("Right", -1)):
    BONES += [
        (f"{_side}UpperArm", f"{_side.lower()}UpperArm", "Chest", (.13 * _x, .59, 0)),
        (f"{_side}LowerArm", f"{_side.lower()}LowerArm", f"{_side}UpperArm", (.24 * _x, .59, 0)),
        (f"{_side}Hand", f"{_side.lower()}Hand", f"{_side}LowerArm", (.35 * _x, .59, 0)),
        (f"{_side}UpperLeg", f"{_side.lower()}UpperLeg", "Hips", (.07 * _x, .34, 0)),
        (f"{_side}LowerLeg", f"{_side.lower()}LowerLeg", f"{_side}UpperLeg", (.07 * _x, .20, 0)),
        (f"{_side}Foot", f"{_side.lower()}Foot", f"{_side}LowerLeg", (.07 * _x, .06, 0)),
    ]
INDEX = {b[0]: i for i, b in enumerate(BONES)}
Weights = Callable[[Vec], dict[str, float]]


class Mesh:
    def __init__(self) -> None:
        self.at: list[Vec] = []
        self.normal: list[Vec] = []
        self.uv: list[tuple[float, float]] = []
        self.weights: list[dict[str, float]] = []
        self.faces: list[int] = []

    def grid(self, rows: int, columns: int, point: Callable[[float, float], tuple[Vec, Vec]], weights: Weights) -> None:
        first = len(self.at)
        for i in range(rows + 1):
            for j in range(columns + 1):
                p, n = point(i / rows, j / columns)
                size = math.sqrt(sum(c * c for c in n)) or 1
                self.at.append(p)
                self.normal.append((n[0] / size, n[1] / size, n[2] / size))
                self.uv.append((j / columns, i / rows))
                self.weights.append(weights(p))
        for i in range(rows):
            for j in range(columns):
                a = first + i * (columns + 1) + j
                b = a + columns + 1
                self.faces += [a, b, a + 1, a + 1, b, b + 1]

    def ball(self, c: Vec, r: Vec, weights: Weights, rows: int = 12, columns: int = 20) -> None:
        def point(v: float, u: float) -> tuple[Vec, Vec]:
            a, b = v * math.pi, u * 2 * math.pi
            n = (math.sin(a) * math.sin(b), math.cos(a), math.sin(a) * math.cos(b))
            return ((c[0] + r[0] * n[0], c[1] + r[1] * n[1], c[2] + r[2] * n[2]),
                    (n[0] / r[0], n[1] / r[1], n[2] / r[2]))
        self.grid(rows, columns, point, weights)

    def tube(self, a: Vec, b: Vec, radius: float, weights: Weights, rows: int = 10, columns: int = 12) -> None:
        sideways = abs(b[0] - a[0]) > abs(b[1] - a[1])
        sign = 1 if (b[0] < a[0] if sideways else b[1] < a[1]) else -1

        def point(v: float, u: float) -> tuple[Vec, Vec]:
            w = u * 2 * math.pi
            s, c = math.sin(w) * sign, math.cos(w)
            n = (0, s, -c) if sideways else (s, 0, c)
            m = [a[i] + (b[i] - a[i]) * v + radius * n[i] for i in range(3)]
            return (m[0], m[1], m[2]), n
        self.grid(rows, columns, point, weights)


def only(bone: str) -> Weights:
    return lambda p: {bone: 1.0}


def blend(first: str, second: str, axis: int, at: float, soft: float) -> Weights:
    """Goes from one bone to the other around a joint, so the arm bends and doesn't break."""
    def weights(p: Vec) -> dict[str, float]:
        t = min(1.0, max(0.0, (p[axis] - at) / (2 * soft) + .5))
        return {k: v for k, v in ((first, 1 - t), (second, t)) if v > 0}
    return weights


def body() -> tuple[dict[str, Mesh], Mesh, dict[str, list[Vec]]]:
    shell, accent, glow, face = Mesh(), Mesh(), Mesh(), Mesh()
    shell.ball((0, .48, 0), (.13, .16, .10), blend("Hips", "Chest", 1, .47, .08))
    shell.ball((0, .83, 0), (.18, .145, .14), only("Head"), 16, 28)
    for side, x in (("Left", 1), ("Right", -1)):
        arm = blend(f"{side}UpperArm", f"{side}LowerArm", 0, .24 * x, .035 * x)
        leg = blend(f"{side}LowerLeg", f"{side}UpperLeg", 1, .20, .03)
        accent.tube((.10 * x, .59, 0), (.34 * x, .59, 0), .028, arm)
        accent.tube((.07 * x, .36, 0), (.07 * x, .06, 0), .034, leg)
        accent.ball((.10 * x, .59, 0), (.034, .034, .034), only(f"{side}UpperArm"))
        shell.ball((.37 * x, .59, 0), (.045, .038, .04), only(f"{side}Hand"))
        shell.ball((.07 * x, .04, .025), (.055, .04, .08), only(f"{side}Foot"))
    accent.tube((0, .70, 0), (0, .62, 0), .05, only("Neck"), 2)
    accent.tube((0, 1.05, 0), (0, .96, 0), .008, blend("Head", "Antenna", 1, .97, .01))
    glow.ball((0, 1.07, 0), (.025, .025, .025), only("AntennaTip"))
    badge = Mesh()
    badge.grid(1, 1, lambda v, u: ((-.04 + .08 * u, .55 - .08 * v, .106), (0, 0, 1)), only("Chest"))

    eyes = [(.065, .85, .118), (-.065, .85, .118)]
    for eye in eyes:
        face.ball(eye, (.024, .034, .018), only("Head"))
    ends = len(face.at)
    mouth = (0, .775, .119)
    face.ball(mouth, (.036, .007, .016), only("Head"), 10, 24)

    def morph(eye: tuple[float, float], lips: tuple[float, float], smile: float = 0) -> list[Vec]:
        out: list[Vec] = []
        for i, (x, y, z) in enumerate(face.at):
            if i < ends:
                c = eyes[0] if x > 0 else eyes[1]
                out.append(((x - c[0]) * (eye[0] - 1), (y - c[1]) * (eye[1] - 1), 0))
            else:
                u = x / .036
                out.append((x * (lips[0] - 1), (y - mouth[1]) * (lips[1] - 1) + smile * (u * u - .3), 0))
        return out
    morphs = {"Happy": morph((1.1, .5), (1.5, 1.1), .022), "Surprised": morph((1.15, 1.25), (.5, 3.4)),
              "Sad": morph((1, .8), (1.1, 1), -.016), "Blink": morph((1.05, .07), (1, 1)),
              "MouthOpen": morph((1, 1), (.8, 3))}
    return {"Shell": shell, "Accent": accent, "Glow": glow, "Badge": badge}, face, morphs


def turn_z(degrees: float) -> tuple[float, float, float, float]:
    return (0, 0, math.sin(math.radians(degrees) / 2), math.cos(math.radians(degrees) / 2))


#: seconds, and for each bone the angle around z
IDLE = ([0, 1, 2], {"LeftUpperArm": [-68, -72, -68], "RightUpperArm": [68, 72, 68], "Head": [-1.5, 1.5, -1.5]})
WAVE = ([0, .3, .5, .7, .9, 1.1, 1.3, 1.6],
        {"LeftUpperArm": [-68] * 8, "RightUpperArm": [68, -35, -35, -35, -35, -35, -35, 68],
         "RightLowerArm": [0, -70, -25, -70, -25, -70, -25, 0], "Head": [0, 6, 6, 6, 6, 6, 6, 0]})


class Gltf:
    def __init__(self) -> None:
        self.bin = bytearray()
        self.doc: dict[str, Any] = {"asset": {"version": "2.0", "generator": "make_example.py"}, "scene": 0,
                                    "bufferViews": [], "accessors": []}

    def view(self, data: bytes) -> int:
        self.bin += bytes(-len(self.bin) % 4)
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.bin), "byteLength": len(data)})
        self.bin += data
        return len(self.doc["bufferViews"]) - 1

    def accessor(self, rows: list[Any], kind: str, code: str = "f", limits: bool = False) -> int:
        flat = [v for row in rows for v in (row if isinstance(row, tuple) else (row,))]
        data = struct.pack(f"<{len(flat)}{code}", *flat)
        a: dict[str, Any] = {"bufferView": self.view(data), "count": len(rows), "type": kind,
                             "componentType": {"f": 5126, "H": 5123, "I": 5125}[code]}
        if limits:
            n = len(flat) // len(rows)
            back = struct.unpack(f"<{len(flat)}{code}", data)
            a["min"] = [min(back[i::n]) for i in range(n)]
            a["max"] = [max(back[i::n]) for i in range(n)]
        self.doc["accessors"].append(a)
        return len(self.doc["accessors"]) - 1

    def skeleton(self) -> None:
        where = {b[0]: b[3] for b in BONES}
        nodes: list[dict[str, Any]] = []
        for name, _, parent, at in BONES:
            p = where[parent] if parent else (0, 0, 0)
            node: dict[str, Any] = {"name": name, "translation": [round(at[i] - p[i], 6) for i in range(3)]}
            if children := [INDEX[b[0]] for b in BONES if b[2] == name]:
                node["children"] = children
            nodes.append(node)
        self.doc["nodes"] = nodes
        self.doc["scenes"] = [{"nodes": [0]}]

    def clip(self, name: str, movement: tuple[list[float], dict[str, list[float]]]) -> None:
        times = self.accessor(movement[0], "SCALAR", limits=True)
        samplers, channels = [], []
        for bone, angles in movement[1].items():
            channels.append({"sampler": len(samplers), "target": {"node": INDEX[bone], "path": "rotation"}})
            samplers.append({"input": times, "output": self.accessor([turn_z(a) for a in angles], "VEC4")})
        self.doc.setdefault("animations", []).append({"name": name, "samplers": samplers, "channels": channels})

    def primitive(self, mesh: Mesh, material: int) -> dict[str, Any]:
        joints, weights = [], []
        for w in mesh.weights:
            pairs = [(INDEX[k], v) for k, v in w.items()] + [(0, 0.0)] * (4 - len(w))
            joints.append(tuple(p[0] for p in pairs))
            weights.append(tuple(p[1] for p in pairs))
        return {"material": material, "indices": self.accessor(mesh.faces, "SCALAR", "I"), "attributes": {
            "POSITION": self.accessor(mesh.at, "VEC3", limits=True), "NORMAL": self.accessor(mesh.normal, "VEC3"),
            "TEXCOORD_0": self.accessor(mesh.uv, "VEC2"), "JOINTS_0": self.accessor(joints, "VEC4", "H"),
            "WEIGHTS_0": self.accessor(weights, "VEC4")}}

    def file(self) -> bytes:
        self.doc["buffers"] = [{"byteLength": len(self.bin) + -len(self.bin) % 4}]
        return aimigo.write_glb(self.doc, bytes(self.bin))


def linear(color: str) -> list[float]:
    return [round((c / 255 / 12.92) if c / 255 <= .04045 else ((c / 255 + .055) / 1.055) ** 2.4, 5)
            for c in rgb(color)] + [1]


def badge_picture() -> bytes:
    """A small heart. The 3D body has a picture in it, to see that pictures arrive."""
    def dot(x: int, y: int) -> tuple[int, int, int, int]:
        u, v = (x - 31.5) / 24, (34 - y) / 24
        inside = (u * u + v * v - .6) ** 3 - u * u * v ** 3 < 0
        return (*rgb(COLORS["glow" if inside else "dark"]), 255)
    return png(64, 64, [[dot(x, y) for x in range(64)] for y in range(64)])


def model(vrm: bool) -> bytes:
    g = Gltf()
    g.skeleton()
    parts, face, morphs = body()
    g.doc["materials"] = [
        {"name": name, "pbrMetallicRoughness": {"baseColorFactor": linear(COLORS[c]), "metallicFactor": 0,
                                                "roughnessFactor": .55}}
        for name, c in (("Shell", "shell"), ("Accent", "accent"), ("Glow", "glow"), ("Face", "dark"))]
    g.doc["images"] = [{"name": "badge", "mimeType": "image/png", "bufferView": g.view(badge_picture())}]
    g.doc["textures"] = [{"source": 0}]
    g.doc["materials"].append({"name": "Badge", "pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                                          "metallicFactor": 0, "roughnessFactor": .5}})
    number = {"Shell": 0, "Accent": 1, "Glow": 2, "Badge": 4}
    dark = g.primitive(face, 3)
    dark["targets"] = [{"POSITION": g.accessor(m, "VEC3", limits=True)} for m in morphs.values()]
    g.doc["meshes"] = [{"name": "Body", "primitives": [g.primitive(m, number[k]) for k, m in parts.items()]},
                       {"name": "Face", "primitives": [dark], "weights": [0] * len(morphs),
                        "extras": {"targetNames": list(morphs)}}]
    back = [(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -x, -y, -z, 1) for _, _, _, (x, y, z) in BONES]
    g.doc["skins"] = [{"name": "Nub", "joints": list(range(len(BONES))), "skeleton": 0,
                       "inverseBindMatrices": g.accessor(back, "MAT4")}]
    first = len(g.doc["nodes"])
    g.doc["nodes"] += [{"name": "Body", "mesh": 0, "skin": 0}, {"name": "Face", "mesh": 1, "skin": 0}]
    g.doc["scenes"][0]["nodes"] += [first, first + 1]
    if not vrm:
        g.clip("Idle", IDLE)
        g.clip("Wave", WAVE)
        return g.file()

    def bind(name: str) -> dict[str, Any]:
        return {"morphTargetBinds": [{"node": first + 1, "index": list(morphs).index(name), "weight": 1}]}
    g.doc["extensionsUsed"] = ["VRMC_vrm", "VRMC_springBone"]
    g.doc["extensions"] = {
        "VRMC_vrm": {
            "specVersion": "1.0",
            "meta": {"name": "Nub", "version": "1.0.0", "authors": ["agent-standards"],
                     "licenseUrl": "https://vrm.dev/licenses/1.0/", "avatarPermission": "everyone",
                     "commercialUsage": "corporation", "creditNotation": "unnecessary", "allowRedistribution": True,
                     "modification": "allowModificationRedistribution"},
            "humanoid": {"humanBones": {b[1]: {"node": INDEX[b[0]]} for b in BONES if b[1]}},
            "expressions": {"preset": {"happy": bind("Happy"), "surprised": bind("Surprised"), "sad": bind("Sad"),
                                       "blink": bind("Blink"), "aa": bind("MouthOpen")}}},
        "VRMC_springBone": {"specVersion": "1.0", "springs": [{"name": "Antenna", "joints": [
            {"node": INDEX["Antenna"], "hitRadius": .02, "stiffness": 1.5, "gravityPower": 0, "dragForce": .3},
            {"node": INDEX["AntennaTip"]}]}]}}
    return g.file()


def vrm_animation(name: str, movement: tuple[list[float], dict[str, list[float]]]) -> bytes:
    g = Gltf()
    g.skeleton()
    g.clip(name, movement)
    g.doc["extensionsUsed"] = ["VRMC_vrm_animation"]
    g.doc["extensions"] = {"VRMC_vrm_animation": {"specVersion": "1.0", "humanoid": {
        "humanBones": {b[1]: {"node": INDEX[b[0]]} for b in BONES if b[1]}}}}
    return g.file()


# ---- the sprites: 48 x 56 pixels, drawn with ellipses and bars

CELL = (48, 56)


class Sheet:
    def __init__(self, columns: int, count: int) -> None:
        self.columns, rows = columns, -(-count // columns)
        self.width, self.height = CELL[0] * columns, CELL[1] * rows
        self.dots = [[(0, 0, 0, 0)] * self.width for _ in range(self.height)]
        self.ox = self.oy = 0

    def cell(self, n: int) -> None:
        self.ox, self.oy = CELL[0] * (n % self.columns), CELL[1] * (n // self.columns)

    def dot(self, x: int, y: int, color: str) -> None:
        if 0 <= x < CELL[0] and 0 <= y < CELL[1]:
            self.dots[self.oy + y][self.ox + x] = (*rgb(color), 255)

    def oval(self, cx: float, cy: float, rx: float, ry: float, color: str, edge: str | None = None) -> None:
        for y in range(CELL[1]):
            for x in range(CELL[0]):
                d = math.hypot((x + .5 - cx) / rx, (y + .5 - cy) / ry)
                if d <= 1:
                    self.dot(x, y, color)
                elif edge and math.hypot((x + .5 - cx) / (rx + 1), (y + .5 - cy) / (ry + 1)) <= 1:
                    self.dot(x, y, edge)

    def line(self, x0: float, y0: float, x1: float, y1: float, size: int, color: str) -> None:
        steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        for i in range(steps + 1):
            x, y = x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps
            for dx in range(size):
                for dy in range(size):
                    self.dot(math.floor(x - size / 2 + dx + .5), math.floor(y - size / 2 + dy + .5), color)

    def file(self) -> bytes:
        return png(self.width, self.height, self.dots)


def sprites() -> dict[str, bytes]:
    shell, accent, dark, glow = COLORS["shell"], COLORS["accent"], COLORS["dark"], COLORS["glow"]
    s = Sheet(4, 11)

    def figure(n: int, head: tuple[int, int], left: tuple[float, float], right: tuple[float, float],
               feet: tuple[tuple[int, int], tuple[int, int]] = ((19, 52), (29, 52)), profile: int = 0) -> None:
        """left and right as the viewer sees them. Hands are where the arms end."""
        s.cell(n)
        hx, hy = 24 + head[0], 17 + head[1]
        for fx, fy in feet:
            s.line(fx, 42, fx, fy - 2, 3, accent)
            s.oval(fx + profile * 1.5, fy, 4, 2.4, shell, dark)
        s.line(hx, hy - 9, hx, hy - 14, 1, accent)
        s.oval(hx, hy - 14, 2, 2, glow, dark)
        s.oval(24, 37, 8.5, 8, shell, dark)
        s.oval(24 + 3 * profile, 37, 3, 3, glow)
        for x, hand in ((16, left), (32, right)):
            s.line(x, 34, *hand, 3, accent)
            s.oval(*hand, 2.5, 2.5, shell, dark)
        s.oval(hx, hy, 13, 10, shell, dark)
        if profile:  # seen from the side, so the face belongs to the picture
            s.oval(hx + 7 * profile, hy - 1, 1.6, 3, dark)
            s.line(hx + 7 * profile, hy + 5, hx + 10 * profile, hy + 5, 1, dark)
    down = ((11, 42), (37, 42))
    figure(0, (0, 0), *down)
    figure(1, (0, 1), (11, 43), (37, 43))
    figure(2, (3, 1), *down)                       # listening: head to one side
    figure(3, (-1, 0), (11, 42), (30, 28))         # thinking: hand at the chin
    figure(4, (1, 0), (11, 42), (31, 28))
    figure(5, (0, 0), (6, 20), (37, 42))           # waving with its right hand
    figure(6, (0, 0), (3, 25), (37, 42))
    figure(7, (1, 0), (17, 43), (31, 40), ((17, 52), (31, 51)), 1)
    figure(8, (1, 1), (21, 43), (27, 43), ((23, 52), (26, 50)), 1)
    figure(9, (-1, 0), (17, 40), (31, 43), ((17, 51), (31, 52)), -1)
    figure(10, (-1, 1), (21, 43), (27, 43), ((22, 50), (25, 52)), -1)

    eyes = Sheet(4, 8)
    for n in range(8):
        eyes.cell(n)
        for x in (19, 29):
            if n == 1:
                eyes.line(x - 2, 16, x + 2, 16, 1, dark)
            elif n == 2:
                for dx, dy in ((-2, 1), (-1, 0), (0, -1), (1, 0), (2, 1)):
                    eyes.dot(x + dx, 15 + dy, dark)
            elif n == 3:
                eyes.oval(x + .5, 16, 2.6, 4, dark)
            else:
                # the robot's left is to the right in the picture
                dx, dy = {4: (2, 0), 5: (-2, 0), 6: (0, -2), 7: (0, 2)}.get(n, (0, 0))
                eyes.oval(x + .5 + dx, 16 + dy, 1.9, 3, dark)
    mouth = Sheet(3, 6)
    for n, (kind, a, b) in enumerate((("line", 3, 0), ("smile", 4, 2), ("oval", 2, 2.6), ("oval", 2.6, 1.9),
                                      ("oval", 4, 1.2), ("smile", 3, -2))):
        mouth.cell(n)
        if kind == "oval":
            mouth.oval(24.5, 22.5, a, b, dark)
        else:
            for dx in range(-int(a), int(a) + 1):
                mouth.dot(24 + dx, round((23 if b > 0 else 21) - b * (dx / a) ** 2) if b else 22, dark)
    return {"body": s.file(), "eyes": eyes.file(), "mouth": mouth.file()}


# ---- the recipe: two first ideas, as an image program would leave them behind

IDEAS = {
    1: (7, "a small friendly robot with a round head, one antenna, orange arms, flat colours, front view", True),
    2: (8, "a small friendly robot with a square head, two antennas, blue arms, flat colours, front view", False),
}
NEGATIVE = "text, letters, people, photo"


def graph(number: int) -> dict[str, Any]:
    """A workflow in the form ComfyUI calls API format."""
    seed, prompt, _ = IDEAS[number]
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "example-image-model.safetensors"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["1", 1]}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": 256, "height": 256, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {
            "seed": seed, "steps": 20, "cfg": 4.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
            "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "idea", "images": ["6", 0]}},
    }


def idea(number: int) -> bytes:
    """Stands in for a picture from an image model. No model was used: the seed moves things a little."""
    seed, _, good = IDEAS[number]
    r = random.Random(seed)
    arms = COLORS["accent"] if good else "#3a6fe0"
    wide, high = 62 + r.randint(-4, 4), 50 + r.randint(-4, 4)

    def dot(x: int, y: int) -> tuple[int, int, int, int]:
        def oval(cx: float, cy: float, rx: float, ry: float, power: float = 2) -> bool:
            return abs((x - cx) / rx) ** power + abs((y - cy) / ry) ** power <= 1
        for cx in ((106, 150) if oval(128, 92, 400, 400) else ()):
            if oval(cx, 90, 8, 12):
                return (*rgb(COLORS["dark"]), 255)
        if oval(128, 114, 14, 3):
            return (*rgb(COLORS["dark"]), 255)
        if oval(128, 92, wide, high, 2 if good else 8):
            return (*rgb(COLORS["shell"]), 255)
        if oval(128, 180, 42, 40):
            return (*rgb(COLORS["glow" if oval(128, 176, 12, 12) else "shell"]), 255)
        if any(oval(cx, 30, 7, 7) for cx in ((128,) if good else (100, 156))):
            return (*rgb(COLORS["glow"]), 255)
        if oval(128, 160, 86, 9) or any(oval(cx, 220, 10, 22) for cx in (110, 146)):
            return (*rgb(arms), 255)
        return (246, 244, 238, 255)
    text = json.dumps(graph(number))
    return png(256, 256, [[dot(x, y) for x in range(256)] for y in range(256)], {"prompt": text})


def main(folder: Path) -> None:
    files = {
        "bodies/nub.glb": model(vrm=False),
        "bodies/nub.vrm": model(vrm=True),
        "bodies/idle.vrma": vrm_animation("Idle", IDLE),
        "bodies/wave.vrma": vrm_animation("Wave", WAVE),
        **{f"sprites/{k}.png": v for k, v in sprites().items()},
        **{f"recipe/idea-{n}.png": idea(n) for n in IDEAS},
        **{f"recipe/idea-{n}.json": (json.dumps(graph(n), indent=2) + "\n").encode() for n in IDEAS},
    }
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (folder / "voice").mkdir(exist_ok=True)
    aivox.pack(aimigo._TEXTS.parent / "aivox/example", folder / "voice/sample.aivox")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else aimigo._TEXTS / "example")
